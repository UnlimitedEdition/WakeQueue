#!/usr/bin/env python3
"""Test the host and package a native or explicitly cross-compiled binary. No publishing."""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
from pathlib import Path
import subprocess
import tarfile
import tempfile
import zipfile


def bundle(out_dir, name, files, windows):
    """Create a stable archive for identical input bytes; remove no source files."""
    ext = ".zip" if windows else ".tar.gz"
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / (name + ext)
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        staged = Path(tmp) / archive.name
        if windows:
            with zipfile.ZipFile(staged, "w") as z:
                for dest, data, executable in sorted(files):
                    info = zipfile.ZipInfo(name + "/" + dest, (1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = ((0o100755 if executable else 0o100644) << 16)
                    z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        else:
            with staged.open("wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb",
                                                        mtime=0) as gz, \
                    tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for dest, data, executable in sorted(files):
                    info = tarfile.TarInfo(name + "/" + dest)
                    info.size = len(data)
                    info.mode = 0o755 if executable else 0o644
                    info.mtime = 0
                    tar.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        sidecar = Path(tmp) / (archive.name + ".sha256")
        sidecar.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
        staged.replace(archive)
        sidecar.replace(out_dir / sidecar.name)
    return archive, digest


def license_files(metadata, root, rust_docs):
    """Retain upstream notices for the selected target build graph and Rust's stdlib."""
    files = []
    index = ["Third-party notices", "", "Resolved target build graph, including build tools.",
             "Registry package declarations and associated license files follow.", ""]
    stems = ("license", "licence", "copying", "unlicense", "notice", "copyright")
    for pkg in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        directory = Path(pkg["manifest_path"]).resolve().parent
        if directory == root:
            continue
        names = {p for p in directory.iterdir() if p.name.lower().startswith(stems)}
        if pkg.get("license_file"):
            names.add(directory / pkg["license_file"])
        paths = set()
        for p in names:
            if p.is_dir() and not p.is_symlink():
                paths.update(i for i in p.rglob("*") if i.is_file())
            elif p.is_file():
                paths.add(p)
        if not paths:
            raise ValueError("upstream license text unavailable: " + pkg["name"])
        crate = f'{pkg["name"]}-{pkg["version"]}'
        index.append(f'{crate} | {pkg.get("license") or "license file"} | '
                     f'{pkg.get("repository") or pkg.get("source") or "[path package]"}')
        for p in sorted(paths):
            if not p.resolve().is_relative_to(directory):
                raise ValueError("license path outside crate: " + pkg["name"])
            dest = f"licenses/{crate}/{p.relative_to(directory).as_posix()}"
            files.append((dest, p.read_bytes(), False))
    # Preserve upstream bytes from known Rust toolchain layouts. The legacy
    # plaintext index references the two top-level license texts explicitly.
    # Missing/empty/symlink records must not become a successful package.
    def notice_file(path):
        return not path.is_symlink() and path.is_file() and path.stat().st_size > 0

    std = None
    for name in ("COPYRIGHT-library.html", "COPYRIGHT.html", "COPYRIGHT"):
        candidate = rust_docs / name
        if candidate.exists() or candidate.is_symlink():
            if not notice_file(candidate):
                raise ValueError("invalid Rust standard-library copyright record")
            std = candidate
            break
    if std is None:
        raise ValueError("Rust standard-library copyright record missing from toolchain")
    rust_notices = {std.name: std}
    for name in ("LICENSE-APACHE", "LICENSE-MIT"):
        path = rust_docs / name
        if notice_file(path):
            rust_notices[name] = path
        elif std.name == "COPYRIGHT":
            raise ValueError("Rust legacy license text missing from toolchain")
        elif path.exists() or path.is_symlink():
            raise ValueError("invalid Rust top-level license text")
    license_directory = rust_docs / "licenses"
    if license_directory.is_symlink():
        raise ValueError("linked Rust notice directory")
    if license_directory.exists() and not license_directory.is_dir():
        raise ValueError("invalid Rust notice directory")
    for path in sorted(license_directory.glob("*")):
        if not notice_file(path):
            raise ValueError("invalid or unsupported Rust notice directory entry")
        # Keep the upstream subdirectory so equal basenames never hide
        # distinct notices and relative links in the index remain useful.
        rust_notices["licenses/" + path.name] = path
    files.extend(("licenses/rust/" + name, path.read_bytes(), False)
                 for name, path in sorted(rust_notices.items()))
    index += ["", "Rust standard-library attribution: licenses/rust/" + std.name,
              "WakeQueue's own license: LICENSE", ""]
    files.append(("THIRD-PARTY-NOTICES.txt", "\n".join(index).encode(), False))
    return files


def lab_content(root):
    """Bundle only reviewed, named files; no private run or local candidate directory."""
    lab = root / "lab"
    checked = json.loads((lab / "manifest.json").read_text(encoding="utf-8"))["files"]
    allowed = {"protocol.py", "wqlab.py"}
    for key in checked:
        if key not in allowed and not re.fullmatch(r"v1/[a-z0-9-]+/(TASK\.md|cases\.json|starter\.py)", key):
            raise ValueError("unexpected lab manifest path")
    named = sorted(set(checked) | {"manifest.json", "README.md", "queue_card.py",
                                   "test_wqlab.py", "evidence/starter-v1.json"})
    for leaf in ("README.md", "metadata.json", "grade.json", "prompt.txt",
                 "solution.py", "answers.jsonl"):
        named.append("evidence/pilot-catalog-row/" + leaf)
    entries = []
    for name in named:
        path = lab / name
        if not path.resolve().is_relative_to(lab.resolve()) or path.is_symlink():
            raise ValueError("lab source must be inside the checkout")
        data = path.read_bytes()
        if name in checked and hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() != checked[name]:
            raise ValueError("packaged lab file mismatches frozen manifest: " + name)
        entries.append(("lab/" + name, data, False))
    return entries


def release_environment(root, target):
    """Normalize local build paths without altering source, notices or authors."""
    env = os.environ.copy()
    flags = (env["CARGO_ENCODED_RUSTFLAGS"].split("\x1f")
             if env.get("CARGO_ENCODED_RUSTFLAGS") else env.get("RUSTFLAGS", "").split())
    paths = [(root, "/src/wakequeue"),
             (Path(env.get("CARGO_HOME", Path.home() / ".cargo")), "/cargo"),
             (Path(env.get("RUSTUP_HOME", Path.home() / ".rustup")), "/rustup")]
    for path, dest in paths:
        flags.append(f"--remap-path-prefix={path.resolve()}={dest}")
    if target.endswith("-windows-gnullvm"):
        # LLD's PE timestamp is otherwise the wall clock at link time.
        flags.append("-Clink-arg=-Wl,--no-insert-timestamp")
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    env.pop("RUSTFLAGS", None)
    env["CARGO_PROFILE_RELEASE_STRIP"] = "symbols"
    return env


def binary_readme(executable, version):
    prefix = ".\\" if executable.endswith(".exe") else "./"
    call = prefix + executable
    return f"""# WakeQueue {version}

This is a ready-to-run command-line tool and offline review desk. No account or
model key is required. Extract the whole archive, then open a terminal in the
extracted directory.

```text
{call} --help
{call} --queue examples/demo/queue.json report --model demo-model-v2 --date 2026-12-31 --out report.json
```

Compare the two recorded illustrative candidates with:

```text
{call} --queue examples/demo/queue.json compare --baseline demo-model-v1 --candidate demo-model-v2 --date 2026-12-31 --include-demo
```

Open `dashboard/index.html` in a browser. Import the new `report.json` or open
the supplied `examples/demo/report.json`. The sample queue is illustrative. The `lab/` directory contains eight runnable
practice tasks and their original receipts. See [the lab guide](lab/README.md)
for the optional Python 3.10+ checks.

**Start your own queue** (from the extracted directory, with a fresh
`.wakequeue` directory, or pass `--queue` to use a different path):

```text
{call} init
{call} add --file examples/task.json
{call} record retry-parser --file examples/attempt.json
{call} list
```

Run `{call} --help` for all commands. The binary is not a sandbox. Never run
test commands or code that you do not trust. Ordinary reporting does not run
task commands or contact remote services.

The development evidence index and its review records are included. Some
review records reference the complete source checkout (including Python
adapters); the native archive is a binary bundle, not that source tree.

- [Full instructions, source and experiments](https://github.com/UnlimitedEdition/WakeQueue)
- [Decision policy](https://github.com/UnlimitedEdition/WakeQueue/blob/main/docs/decision-policy.md)
- [Security model](https://github.com/UnlimitedEdition/WakeQueue/blob/main/docs/security-model.md)

See `PACKAGE.json` for platform, compiler, source digest and file checksums.
WakeQueue is MIT-licensed; bundled third-party license texts are retained under
`licenses/`. These archives are not code-signed. Compare SHA-256 with a digest
obtained separately from a trusted source; the bundled manifest alone cannot
establish publisher identity.
""".encode()


def source_digests(root):
    """Freeze compiler inputs before packaging; never attest to a mixed build."""
    inputs = [root / "Cargo.toml", root / "Cargo.lock", *sorted((root / "src").rglob("*.rs"))]
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in inputs}


def build_package(out_dir, requested_target=None, toolchain_notices=None, test_target=False):
    root = Path(__file__).resolve().parent.parent
    inputs = source_digests(root)
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"],
        cwd=root))
    package = next(p for p in metadata["packages"] if p["name"] == "wakequeue")
    version = package["version"]
    host = next(line.split(": ", 1)[1] for line in subprocess.check_output(
        ["rustc", "-vV"], cwd=root, text=True).splitlines() if line.startswith("host: "))
    target = requested_target or host
    if not re.fullmatch(r"[A-Za-z0-9_]+(-[A-Za-z0-9_.]+){2,4}", target):
        raise ValueError("invalid target triple")
    subprocess.run(["cargo", "test", "--locked", "--all-targets", "--target", host],
                   cwd=root, check=True)
    subprocess.run(["cargo", "build", "--locked", "--release", "--bin", "wakequeue",
                    "--target", host], cwd=root, check=True, env=release_environment(root, host))
    if target != host:
        if not toolchain_notices:
            raise ValueError("cross builds require --toolchain-notices from the linker distribution")
        # No foreign execution unless the operator explicitly requests a runnable target.
        args = ["cargo", "test", "--locked", "--all-targets", "--target", target]
        if not test_target:
            args.append("--no-run")
        subprocess.run(args, cwd=root, check=True)
        subprocess.run(["cargo", "build", "--locked", "--release", "--bin", "wakequeue",
                        "--target", target], cwd=root, check=True, env=release_environment(root, target))
    windows = "windows" in target
    executable = "wakequeue.exe" if windows else "wakequeue"
    release = Path(metadata["target_directory"])
    binary = release / target / "release" / executable
    host_bin = release / host / "release" / ("wakequeue.exe" if "windows" in host else "wakequeue")
    tested_bin = binary if test_target or target == host else host_bin
    subprocess.run([str(tested_bin), "--help"], cwd=root, check=True,
                   stdout=subprocess.DEVNULL)
    # All shipped files are enumerated (never sweep in state, keys or local runs).
    files = [(executable, binary.read_bytes(), True)]
    files.append(("README.md", binary_readme(executable, version), False))
    for path in ("LICENSE", "examples/task.json", "examples/attempt.json",
                 "examples/attempt-passed.json"):
        files.append((path, (root / path).read_bytes(), False))
    queue = "examples/demo/queue.json"
    with tempfile.TemporaryDirectory() as td:
        report = Path(td) / "report.json"
        subprocess.run([str(tested_bin), "--queue", str(root / queue), "report",
                        "--model", "demo-model-v2", "--date", "2026-12-31",
                        "--out", str(report)], cwd=td, check=True)
        if not isinstance(json.loads(report.read_text(encoding="utf-8")), dict):
            raise ValueError("unexpected report format")
        comparison = subprocess.check_output([str(tested_bin), "--queue", str(root / queue),
                "compare", "--baseline", "demo-model-v1", "--candidate", "demo-model-v2",
                "--date", "2026-12-31", "--include-demo", "--json"], cwd=td)
        if not json.loads(comparison)["generated_for"]["include_demo"]:
            raise ValueError("expected an explicitly illustrative comparison")
        files += [(queue, (root / queue).read_bytes(), False),
                  ("examples/demo/report.json", report.read_bytes(), False),
                  ("examples/demo/comparison.json", comparison, False)]
    # Include the offline viewer so unpacking the archive is useful without Rust.
    for path in ("dashboard/index.html", "dashboard/styles.css", "dashboard/app.js",
                 "dashboard/sample-data.js", "dashboard/sample-report.json", "dashboard/sample-queue.json",
                 "dashboard/checks/index.html", "dashboard/checks/styles.css",
                 "dashboard/checks/app.js", "dashboard/checks/summary.js",
                 "examples/check-run.json", "schemas/check-run.schema.json",
                 "examples/dependency-manifest.json", "schemas/dependency-manifest.schema.json", "docs/dependency-graph.md",
                 "examples/evidence-freshness.json", "schemas/evidence-freshness.schema.json",
                 "docs/evidence-freshness.md", "docs/native-windows-alpha2.md", "docs/native-windows-alpha10.md",
                 "examples/performance-manifest.json", "schemas/performance-manifest.schema.json", "docs/performance-revisions.md",
                 "examples/review-evidence.json", "schemas/review-evidence.schema.json", "docs/review-evidence.md",
                 "examples/retry-bindings.json", "examples/retry-queue.json", "examples/retry-freshness.json", "examples/retry-dependencies.json", "schemas/retry-bindings.schema.json", "docs/retry-recommendations.md",
                 "examples/budget-manifest.json", "schemas/budget-manifest.schema.json", "docs/budget-simulation.md",
                 "examples/debt-triage.json", "schemas/debt-triage.schema.json", "docs/debt-triage.md",
                 "docs/check-evidence.md", "docs/check-comparison.md", "docs/development-plan.md", "docs/development-catalog.csv",
                 "docs/development-evidence-index.csv", "docs/performance.md", "docs/benchmarks/alpha12-paired.json",
                 "docs/development-evidence-w1.md", "docs/development-evidence-w2-prep.md",
                 "docs/development-evidence-alpha3.md", "docs/development-evidence-alpha4.md",
                 "docs/development-evidence-alpha5.md", "docs/development-evidence-alpha6.md",
                 "docs/development-evidence-alpha7.md", "docs/development-evidence-alpha8.md",
                 "docs/development-evidence-alpha9.md", "docs/development-evidence-alpha10.md", "docs/development-evidence-alpha11.md", "docs/development-evidence-alpha12.md", "docs/development-evidence-alpha13.md",
                 "docs/decisions/0001-import-only-check-evidence.md", "docs/decisions/0002-import-only-check-boundary.md",
                 "assets/logo.svg", "assets/banner.svg", "assets/review-desk.png",
                 "schemas/queue.schema.json", "schemas/attempt.schema.json",
                 "schemas/task.schema.json", "schemas/report.schema.json",
                 "schemas/comparison.schema.json", "docs/decision-policy.md",
                 "docs/security-model.md", "docs/architecture.md", "SECURITY.md",
                 "docs/experiment-protocol.md", "docs/github-integration.md"):
        files.append((path, (root / path).read_bytes(), False))
    files.extend(lab_content(root))
    files.append(("QUICKSTART.txt", (
        "1. Run the included wakequeue executable with --help.\n"
        "2. Open dashboard/index.html in a browser.\n"
        "3. Import examples/demo/report.json to inspect illustrative evidence.\n"
        "4. See README.md to freeze and evaluate your own tasks.\n"
        "No account, server or credential is required.\n"
    ).encode(), False))
    graph = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--format-version", "1", "--filter-platform",
         target], cwd=root))
    sysroot = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    files.extend(license_files(graph, root, sysroot / "share/doc/rust"))
    if toolchain_notices:
        source = toolchain_notices.resolve(strict=True)
        notices = sorted(source.rglob("*"))
        if not any(p.is_file() for p in notices):
            raise ValueError("empty toolchain notice directory")
        for p in notices:
            if p.is_symlink():
                raise ValueError("linked file in supplied notice directory")
            if p.is_file():
                if p.stat().st_size > 16 * 1024 * 1024:
                    raise ValueError("unexpectedly large third-party notice")
                files.append(("licenses/linker/" + p.relative_to(source).as_posix(),
                              p.read_bytes(), False))
    if source_digests(root) != inputs:
        raise ValueError("compiler inputs changed during packaging; start again from a stable checkout")
    manifest = {
        "package": "wakequeue", "version": version, "target": target,
        "build_host": host, "cross_compiled": target != host,
        "tested_via_this_packager": target == host or test_target,
        "build_inputs": inputs,
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "lockfile_sha256": hashlib.sha256((root / "Cargo.lock").read_bytes()).hexdigest(),
        "files": {dest: hashlib.sha256(data).hexdigest() for dest, data, _ in files},
    }
    files.append(("PACKAGE.json", (json.dumps(manifest, sort_keys=True, indent=2)
                                   + "\n").encode(), False))
    return bundle(out_dir or (Path(metadata["target_directory"]) / "dist"),
                  f"wakequeue-{version}-{target}", files, windows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, help="output directory (default: target/dist)")
    ap.add_argument("--target", help="optional Rust cross target (compile-only when not native)")
    ap.add_argument("--toolchain-notices", type=Path,
                    help="upstream notices for extra runtime/linker code, required for cross builds")
    ap.add_argument("--test-target", action="store_true",
                    help="execute target tests and the packaged binary (requires native compatibility)")
    opts = ap.parse_args()
    a, sha = build_package(opts.out, opts.target, opts.toolchain_notices, opts.test_target)
    print(f"{a}\nsha256 {sha}")
