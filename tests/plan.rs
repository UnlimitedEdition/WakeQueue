use std::fs;
use std::path::Path;
use std::process::{Command, Output};

fn git(dir: &Path, args: &[&str]) {
    let status = Command::new("git")
        .arg("-C")
        .arg(dir)
        .args([
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
        ])
        .args(args)
        .status()
        .unwrap();
    assert!(status.success(), "git {args:?}");
}

fn write(dir: &Path, name: &str, text: &str) {
    let path = dir.join(name);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

fn commit(dir: &Path, message: &str) {
    git(dir, &["add", "-A"]);
    git(dir, &["commit", "-qm", message]);
}

fn run(dir: &Path, args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_wakequeue"))
        .current_dir(dir)
        .args(args)
        .output()
        .unwrap()
}

const PLAN: &str = "# Plan\n\
- [ ] Rework `src/app.rs:12` error handling\n\
- [ ] Tidy `Button.tsx`\n\
\x20 and keep `npm run build` green\n\
- [ ] Review `docs` wording\n\
- [ ] Faster startup\n\
- [ ] Rename `mod.rs`\n\
- [x] Already done `src/app.rs`\n\
```\n\
- [ ] example inside a code block `src/app.rs`\n\
```\n";

fn repository() -> tempfile::TempDir {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    git(root, &["init", "-q"]);
    write(root, "src/app.rs", "one\n");
    write(root, "src/a/mod.rs", "one\n");
    write(root, "src/b/mod.rs", "one\n");
    write(root, "web/ui/Button.tsx", "one\n");
    write(root, "docs/guide.md", "one\n");
    write(root, "PLAN.md", PLAN);
    commit(root, "start");
    write(root, "src/app.rs", "two\n");
    commit(root, "handle errors");
    write(root, "web/ui/Button.tsx", "two\n");
    commit(root, "restyle button");
    dir
}

fn items(dir: &Path, args: &[&str]) -> Vec<serde_json::Value> {
    let output = run(dir, args);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let value: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    value["items"].as_array().unwrap().clone()
}

#[test]
fn reports_each_open_item_against_the_commit_that_wrote_it() {
    let dir = repository();
    let found = items(dir.path(), &["plan", "PLAN.md", "--json"]);
    let status: Vec<_> = found
        .iter()
        .map(|item| {
            (
                item["line"].as_u64().unwrap(),
                item["status"].as_str().unwrap(),
            )
        })
        .collect();
    assert_eq!(
        status,
        [
            (2, "changed"),
            (3, "changed"),
            (5, "unchanged"),
            (6, "no_files"),
            (7, "no_files"),
        ]
    );
    assert_eq!(found[0]["commits"], 1);
    assert_eq!(found[0]["latest"]["subject"], "handle errors");
    assert_eq!(found[1]["paths"][0], "web/ui/Button.tsx");
    assert_eq!(found[4]["ambiguous"][0], "mod.rs");
}

#[test]
fn text_output_summarizes_and_lists_changed_items_first() {
    let dir = repository();
    let output = run(dir.path(), &["plan", "PLAN.md"]);
    assert!(output.status.success());
    let text = String::from_utf8(output.stdout).unwrap();
    assert!(
        text.contains("5 open items: 2 changed, 1 unchanged, 2 without files"),
        "{text}"
    );
    assert!(text.find("handle errors").unwrap() < text.find("Review `docs`").unwrap());
}

#[test]
fn since_overrides_the_blame_commit() {
    let dir = repository();
    let found = items(
        dir.path(),
        &["plan", "PLAN.md", "--since", "HEAD", "--json"],
    );
    assert!(found.iter().all(|item| item["status"] != "changed"));
}

#[test]
fn works_from_a_subdirectory_and_with_an_uncommitted_item() {
    let dir = repository();
    let root = dir.path();
    let mut text = PLAN.to_owned();
    text.push_str("- [ ] New idea for `src/app.rs`\n");
    write(root, "PLAN.md", &text);
    let found = items(&root.join("src"), &["plan", "../PLAN.md", "--json"]);
    assert_eq!(found.last().unwrap()["status"], "uncommitted");
}

#[test]
fn rejects_a_plan_outside_a_repository_and_an_unknown_revision() {
    let dir = tempfile::tempdir().unwrap();
    write(dir.path(), "PLAN.md", "- [ ] item\n");
    assert!(!run(dir.path(), &["plan", "PLAN.md"]).status.success());
    let repo = repository();
    assert!(!run(repo.path(), &["plan", "PLAN.md", "--since", "nope"])
        .status
        .success());
}
