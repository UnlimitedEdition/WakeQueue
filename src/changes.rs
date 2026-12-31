//! Detection of committed changes to selected repository paths.
//!
//! Only commits are compared: the working tree and the index are ignored.
//! Git runs without a shell, with the same scrubbed environment and
//! `core.fsmonitor=false` setting used by the verifier.

use crate::model::validate_revision;
use anyhow::{bail, ensure, Context, Result};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

const IN_SCOPE_ENV: &[&str] = &[
    "PATH",
    "HOME",
    "USERPROFILE",
    "SystemRoot",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TMP",
    "TEMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "CARGO_TARGET_DIR",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
];

fn scoped_env(command: &mut Command) {
    command.env_clear();
    for key in IN_SCOPE_ENV {
        if let Some(value) = std::env::var_os(key) {
            command.env(key, value);
        }
    }
}

pub(crate) fn git_output(cwd: &Path, args: &[&str]) -> Result<Output> {
    let mut command = Command::new("git");
    scoped_env(&mut command);
    command
        .args(["-c", "core.fsmonitor=false", "-C"])
        .arg(cwd)
        .args(args)
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    command.output().context("cannot invoke Git")
}

/// Accepts a relative, non-empty path without `..` components or NUL bytes.
/// A trailing slash is removed so that `dir/` and `dir` select the same entries.
fn normalize_path(path: &str) -> Result<&str> {
    ensure!(!path.is_empty(), "path must not be empty");
    ensure!(!path.contains('\0'), "path must not contain NUL: {path:?}");
    ensure!(
        !path.starts_with(['/', '\\']) && !Path::new(path).has_root(),
        "path must be relative: {path:?}"
    );
    ensure!(
        !path.split(['/', '\\']).any(|part| part == ".."),
        "path must not contain '..': {path:?}"
    );
    let trimmed = path.trim_end_matches('/');
    ensure!(
        !trimmed.is_empty(),
        "path must name a file or directory: {path:?}"
    );
    ensure!(
        !path.contains('\\'),
        "path must use '/' as separator: {path:?}"
    );
    ensure!(
        !trimmed
            .split('/')
            .any(|part| part.is_empty() || part == "."),
        "path must not contain '.' or empty components: {path:?}"
    );
    Ok(trimmed)
}

pub(crate) fn repository_root(repo: &Path) -> Result<PathBuf> {
    let output = git_output(repo, &["rev-parse", "--show-toplevel"])?;
    ensure!(
        output.status.success(),
        "{} is not inside a Git repository",
        repo.display()
    );
    let text = String::from_utf8(output.stdout).context("repository root is not valid UTF-8")?;
    Ok(PathBuf::from(text.trim_end_matches(['\r', '\n'])))
}

/// Returns the full commit ID for `revision`, or `None` when it is not present.
pub(crate) fn resolve_commit(root: &Path, revision: &str) -> Result<Option<String>> {
    let spec = format!("{revision}^{{commit}}");
    let output = git_output(root, &["rev-parse", "--verify", "--quiet", &spec])?;
    if !output.status.success() {
        return Ok(None);
    }
    let id = String::from_utf8(output.stdout)
        .context("Git output was not UTF-8")?
        .trim()
        .to_owned();
    validate_revision(&id)?;
    Ok(Some(id))
}

/// A changed entry matches a wanted path when it is that path or lies below it.
/// Comparison happens on raw bytes, so non-UTF-8 names cannot cause a panic.
fn path_matches(changed: &[u8], wanted: &[u8]) -> bool {
    changed == wanted || changed.strip_prefix(wanted).and_then(|rest| rest.first()) == Some(&b'/')
}

/// Returns the entries of `paths` (files or directories) whose contents differ
/// between `base_revision` and the committed `HEAD` of the repository.
///
/// `repo` may be any directory inside a checkout; `paths` are relative to the
/// checkout root. Pathspecs are literal, so `*` names only a file called `*`.
/// The result is sorted and contains no duplicates.
pub fn changed_paths(repo: &Path, base_revision: &str, paths: &[String]) -> Result<Vec<String>> {
    validate_revision(base_revision)?;
    ensure!(!paths.is_empty(), "at least one path is required");
    let wanted = paths
        .iter()
        .map(|path| normalize_path(path))
        .collect::<Result<Vec<_>>>()?;
    ensure!(
        repo.is_dir(),
        "repository directory {} does not exist",
        repo.display()
    );

    let root = repository_root(repo)?;
    let head = resolve_commit(&root, "HEAD")?.context("repository has no committed HEAD")?;
    let base = resolve_commit(&root, base_revision)?.with_context(|| {
        format!("base revision {base_revision} is not present in this repository")
    })?;

    // A path that exists on neither side is a typo, not an unchanged file.
    for path in &wanted {
        let mut found = false;
        for commit in [&base, &head] {
            let spec = format!("{commit}:{path}");
            found |= git_output(&root, &["cat-file", "-e", &spec])?
                .status
                .success();
        }
        ensure!(
            found,
            "path {path:?} exists neither at the base revision nor at HEAD"
        );
    }

    let mut args = vec![
        "--literal-pathspecs",
        "diff",
        "--name-only",
        "-z",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        base.as_str(),
        head.as_str(),
        "--",
    ];
    args.extend(wanted.iter().copied());
    let output = git_output(&root, &args)?;
    if !output.status.success() {
        bail!(
            "git diff between {base_revision} and HEAD failed (exit {:?})",
            output.status.code()
        );
    }

    let mut matched = BTreeSet::new();
    for changed in output.stdout.split(|byte| *byte == 0) {
        if changed.is_empty() {
            continue;
        }
        for wanted_path in &wanted {
            if path_matches(changed, wanted_path.as_bytes()) {
                matched.insert(*wanted_path);
            }
        }
    }
    Ok(matched.into_iter().map(str::to_owned).collect())
}

#[cfg(test)]
mod tests {
    use super::changed_paths;
    use std::fs;
    use std::path::Path;
    use std::process::Command;
    use tempfile::TempDir;

    fn git(cwd: &Path, args: &[&str]) -> String {
        let output = Command::new("git")
            .arg("-C")
            .arg(cwd)
            .args([
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
            ])
            .args(args)
            .output()
            .expect("git must be installed for these tests");
        assert!(
            output.status.success(),
            "git {args:?} failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        String::from_utf8(output.stdout).expect("git output must be UTF-8")
    }

    fn write(repo: &Path, name: &str, contents: &str) {
        let path = repo.join(name);
        fs::create_dir_all(path.parent().expect("test paths have a parent")).unwrap();
        fs::write(path, contents).unwrap();
    }

    fn commit_all(repo: &Path, message: &str) -> String {
        git(repo, &["add", "-A"]);
        git(repo, &["commit", "-q", "-m", message]);
        git(repo, &["rev-parse", "HEAD"]).trim().to_owned()
    }

    fn fixture() -> (TempDir, String) {
        let dir = TempDir::new().unwrap();
        git(dir.path(), &["init", "-q"]);
        write(dir.path(), "a.txt", "a\n");
        write(dir.path(), "b.txt", "b\n");
        write(dir.path(), "gone.txt", "g\n");
        write(dir.path(), "dir/inner.txt", "i\n");
        write(dir.path(), "dir/other.txt", "o\n");
        write(dir.path(), "sub/a.txt", "s\n");
        #[cfg(unix)]
        {
            write(dir.path(), "*", "star\n");
            write(dir.path(), "a1.txt", "one\n");
        }
        let base = commit_all(dir.path(), "base");
        (dir, base)
    }

    fn paths(items: &[&str]) -> Vec<String> {
        items.iter().map(|item| (*item).to_owned()).collect()
    }

    #[test]
    fn changes_reports_modified_committed_file() {
        let (dir, base) = fixture();
        write(dir.path(), "a.txt", "changed\n");
        commit_all(dir.path(), "change a");
        let result = changed_paths(dir.path(), &base, &paths(&["a.txt", "b.txt"])).unwrap();
        assert_eq!(result, vec!["a.txt"]);
    }

    #[test]
    fn changes_ignores_unchanged_and_uncommitted_files() {
        let (dir, base) = fixture();
        write(dir.path(), "a.txt", "changed but not committed\n");
        let result = changed_paths(dir.path(), &base, &paths(&["a.txt", "b.txt"])).unwrap();
        assert!(result.is_empty());
    }

    #[test]
    fn changes_reports_deleted_file() {
        let (dir, base) = fixture();
        fs::remove_file(dir.path().join("gone.txt")).unwrap();
        commit_all(dir.path(), "delete gone");
        let result = changed_paths(dir.path(), &base, &paths(&["gone.txt"])).unwrap();
        assert_eq!(result, vec!["gone.txt"]);
    }

    #[test]
    fn changes_matches_directory_entries_and_normalizes_trailing_slash() {
        let (dir, base) = fixture();
        write(dir.path(), "dir/inner.txt", "changed\n");
        commit_all(dir.path(), "change dir");
        let result = changed_paths(dir.path(), &base, &paths(&["dir/", "b.txt"])).unwrap();
        assert_eq!(result, vec!["dir"]);
        let other = changed_paths(dir.path(), &base, &paths(&["di"]));
        assert!(other.is_err(), "a partial component must not match");
    }

    #[cfg(unix)]
    #[test]
    fn changes_treats_pathspecs_literally() {
        let (dir, base) = fixture();
        write(dir.path(), "*", "changed star\n");
        write(dir.path(), "a1.txt", "changed one\n");
        commit_all(dir.path(), "change star and a1");
        assert_eq!(
            changed_paths(dir.path(), &base, &paths(&["*"])).unwrap(),
            vec!["*"]
        );
        assert_eq!(
            changed_paths(dir.path(), &base, &paths(&["a1.txt"])).unwrap(),
            vec!["a1.txt"]
        );
        assert!(changed_paths(dir.path(), &base, &paths(&["a*"])).is_err());
    }

    #[test]
    fn changes_rejects_unknown_revision() {
        let (dir, _base) = fixture();
        let missing = "0".repeat(40);
        let error = changed_paths(dir.path(), &missing, &paths(&["a.txt"])).unwrap_err();
        assert!(error.to_string().contains("is not present"), "{error}");
        let malformed = changed_paths(dir.path(), "main", &paths(&["a.txt"])).unwrap_err();
        assert!(
            malformed.to_string().contains("full lowercase"),
            "{malformed}"
        );
    }

    #[test]
    fn changes_rejects_non_repository() {
        let dir = TempDir::new().unwrap();
        let base = "0".repeat(40);
        let error = changed_paths(dir.path(), &base, &paths(&["a.txt"])).unwrap_err();
        assert!(
            error.to_string().contains("not inside a Git repository"),
            "{error}"
        );
    }

    #[test]
    fn changes_rejects_bad_paths_and_empty_list() {
        let (dir, base) = fixture();
        for bad in ["", "/etc/passwd", "../outside", "dir/../a.txt", "a\0b", "/"] {
            let result = changed_paths(dir.path(), &base, &paths(&[bad]));
            assert!(result.is_err(), "path {bad:?} must be rejected");
        }
        assert!(changed_paths(dir.path(), &base, &[]).is_err());
    }

    #[test]
    fn changes_resolves_paths_from_root_when_repo_is_subfolder() {
        let (dir, base) = fixture();
        write(dir.path(), "sub/a.txt", "changed\n");
        commit_all(dir.path(), "change sub");
        let subfolder = dir.path().join("sub");
        let result = changed_paths(&subfolder, &base, &paths(&["sub/a.txt"])).unwrap();
        assert_eq!(result, vec!["sub/a.txt"]);
        let relative = changed_paths(&subfolder, &base, &paths(&["a.txt"])).unwrap();
        assert!(relative.is_empty());
    }

    #[cfg(unix)]
    #[test]
    fn changes_handles_non_utf8_names_without_panicking() {
        use std::ffi::OsStr;
        use std::os::unix::ffi::OsStrExt;
        let (dir, base) = fixture();
        let odd = dir.path().join(OsStr::from_bytes(b"bad\xff.txt"));
        fs::write(odd, "odd\n").unwrap();
        write(dir.path(), "a.txt", "changed\n");
        commit_all(dir.path(), "odd name and change a");
        let result = changed_paths(dir.path(), &base, &paths(&["a.txt", "b.txt"])).unwrap();
        assert_eq!(result, vec!["a.txt"]);
    }

    #[test]
    fn rejects_paths_that_would_silently_match_nothing() {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR"));
        let base = "0".repeat(40);
        for path in [
            "./src",
            "src/./main.rs",
            "src//main.rs",
            "src\\main.rs",
            ".",
        ] {
            let error = changed_paths(repo, &base, &[path.to_string()]).unwrap_err();
            assert!(
                error.to_string().starts_with("path must"),
                "{path}: {error}"
            );
        }
    }

    #[test]
    fn unknown_path_is_an_error() {
        let repo = Path::new(env!("CARGO_MANIFEST_DIR"));
        let head = super::git_output(repo, &["rev-parse", "HEAD"]).unwrap();
        let head = String::from_utf8(head.stdout).unwrap().trim().to_string();
        let error = changed_paths(repo, &head, &["src/no-such-file.rs".to_string()]).unwrap_err();
        assert!(error.to_string().contains("exists neither"), "{error}");
    }
}
