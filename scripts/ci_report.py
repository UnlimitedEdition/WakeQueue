#!/usr/bin/env python3
"""Generate a report from caller-owned data without running caller-owned code."""

import datetime
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile

MAX_QUEUE_BYTES = 8 * 1024 * 1024
MAX_REPORT_BYTES = 32 * 1024 * 1024


def stage_queue(workspace, relative, output):
    """Copy a bounded regular file; walk each component without following links."""
    parts = relative.split("/")
    if (not relative or PurePosixPath(relative).is_absolute() or len(relative) > 1024
            or "\\" in relative or any(not p or p in (".", "..", ".git") for p in parts)
            or any(ord(c) < 32 or ord(c) == 127 for c in relative)
            or not parts[-1].endswith(".json")):
        raise ValueError("queue must be a relative .json file inside the checkout")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(workspace, flags)
    try:
        for name in parts[:-1]:
            next_fd = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = next_fd
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
                     | os.O_CLOEXEC, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("queue is not a regular, single-link file")
        if info.st_size > MAX_QUEUE_BYTES:
            raise ValueError("queue exceeds the 8 MiB action limit")
        data = source.read(MAX_QUEUE_BYTES + 1)
    if len(data) > MAX_QUEUE_BYTES:
        raise ValueError("queue exceeds the 8 MiB action limit")
    output.write_bytes(data)


def validate_options(model, date):
    if not model or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+._:/@-]{0,159}", model):
        raise ValueError("model must be a short identifier, not an option or a command")
    if date:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date, re.ASCII):
            raise ValueError("date must use YYYY-MM-DD")
        datetime.date.fromisoformat(date)


def report_argv(binary, queue, output, model, date):
    args = [str(binary), "--queue", str(queue), "report"]
    args += ["--model", model]
    if date:
        args += ["--date", date]
    return args + ["--out", str(output)]


def main():
    if sys.platform != "linux":
        raise ValueError("the report action supports Linux runners only")
    workspace = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner_tmp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    source = Path(__file__).resolve().parent.parent
    if runner_tmp.is_relative_to(workspace):
        raise ValueError("runner temporary directory must be outside the checkout")
    model = os.environ.get("WQ_INPUT_MODEL", "")
    date = os.environ.get("WQ_INPUT_DATE", "")
    validate_options(model, date)
    if not (source / "Cargo.lock").is_file():
        raise ValueError("trusted action source is missing its dependency lockfile")
    # Separate neutral build directory: Cargo must not discover the caller's
    # .cargo/config.toml. The report subprocess only receives its staged input.
    with tempfile.TemporaryDirectory(prefix="wakequeue-build-", dir=runner_tmp) as work:
        work = Path(work)
        queue = work / "queue.json"
        stage_queue(workspace, os.environ["WQ_INPUT_QUEUE"], queue)
        env = {k: os.environ[k] for k in
               ("PATH", "LANG", "LC_ALL", "SSL_CERT_FILE",
                "SSL_CERT_DIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
                "https_proxy", "http_proxy", "no_proxy") if k in os.environ}
        # Preserve access to the installed compiler, not the caller's Git or
        # Cargo credentials/configuration. Building may fetch locked crates.
        env["RUSTUP_HOME"] = os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup"))
        home = work / "home"
        home.mkdir(mode=0o700)
        env["HOME"] = str(home)
        env["CARGO_HOME"] = str(work / "cargo")
        env["CARGO_TARGET_DIR"] = str(work / "target")
        env["CARGO_TERM_COLOR"] = "never"
        subprocess.run(["cargo", "build", "--release", "--locked", "--bin", "wakequeue",
                        "--manifest-path", str(source / "Cargo.toml")],
                       cwd=work, env=env, timeout=600, check=True)
        report = work / "report.json"
        args = report_argv(work / "target/release/wakequeue", queue, report, model, date)
        # Queue data and errors can be sensitive; never echo them to workflow logs.
        try:
            subprocess.run(args, cwd=work, env={"PATH": env["PATH"], "TZ": "UTC"},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=30, check=True)
        except subprocess.CalledProcessError as exc:
            raise ValueError("WakeQueue rejected the input; validate the queue locally") from exc
        if not report.is_file() or report.stat().st_size > MAX_REPORT_BYTES:
            raise ValueError("missing or oversized report")
        body = report.read_bytes()
        if not isinstance(json.loads(body), dict):
            raise ValueError("report is not a JSON object")
    output_dir = Path(tempfile.mkdtemp(prefix="wakequeue-report-", dir=runner_tmp))
    output = output_dir / "report.json"
    output.write_bytes(body)
    if any(ch in str(output) for ch in "\n\r"):
        raise ValueError("runner output path cannot contain newlines")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        handle.write(f"report={output}\n")
    print("WakeQueue report generated. No files were published.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        # Raise no filenames, environment contents or untrusted queue data.
        print(f"Report generation failed ({type(exc).__name__}). Check the inputs "
              "and Rust toolchain; reproduce with the CLI for details.", file=sys.stderr)
        sys.exit(1)
