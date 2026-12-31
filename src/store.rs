//! Bounded JSON import and atomic local queue writes.
use crate::model::{Queue, MAX_JSON_BYTES};
use anyhow::{bail, ensure, Context, Result};
use serde::{de::DeserializeOwned, Serialize};
use std::ffi::OsString;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

fn parent(path: &Path) -> &Path {
    path.parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."))
}

pub fn read_json<T: DeserializeOwned>(path: &Path) -> Result<T> {
    let metadata =
        fs::symlink_metadata(path).with_context(|| format!("cannot read {}", path.display()))?;
    ensure!(
        metadata.file_type().is_file(),
        "{} must be a regular file, not a symlink or special file",
        path.display()
    );
    ensure!(
        metadata.len() <= MAX_JSON_BYTES,
        "{} exceeds the JSON size limit",
        path.display()
    );
    let file = File::open(path).with_context(|| format!("cannot open {}", path.display()))?;
    let mut bytes = Vec::new();
    file.take(MAX_JSON_BYTES + 1)
        .read_to_end(&mut bytes)
        .with_context(|| format!("cannot read {}", path.display()))?;
    ensure!(
        bytes.len() as u64 <= MAX_JSON_BYTES,
        "{} exceeds the JSON size limit",
        path.display()
    );
    serde_json::from_slice(&bytes).with_context(|| format!("invalid JSON in {}", path.display()))
}

pub fn json_bytes<T: Serialize>(value: &T) -> Result<Vec<u8>> {
    json_bytes_with_limit(value, MAX_JSON_BYTES)
}

pub fn json_bytes_with_limit<T: Serialize>(value: &T, limit: u64) -> Result<Vec<u8>> {
    let mut bytes = serde_json::to_vec_pretty(value).context("cannot serialize JSON")?;
    bytes.push(b'\n');
    if bytes.len() as u64 > limit {
        // Formatting whitespace must not prevent a valid compact queue/report
        // from being exported or saved.
        bytes = serde_json::to_vec(value).context("cannot serialize compact JSON")?;
        bytes.push(b'\n');
    }
    ensure!(
        bytes.len() as u64 <= limit,
        "serialized JSON exceeds size limit"
    );
    Ok(bytes)
}

pub fn write_atomic(path: &Path, bytes: &[u8]) -> Result<()> {
    write_atomic_with_limit(path, bytes, MAX_JSON_BYTES)
}

pub fn write_atomic_with_limit(path: &Path, bytes: &[u8], limit: u64) -> Result<()> {
    ensure!(bytes.len() as u64 <= limit, "output exceeds size limit");
    if let Ok(metadata) = fs::symlink_metadata(path) {
        ensure!(
            metadata.file_type().is_file(),
            "{} is not a regular file",
            path.display()
        );
    }
    fs::create_dir_all(parent(path))
        .with_context(|| format!("cannot create directory {}", parent(path).display()))?;
    let mut temp = tempfile::NamedTempFile::new_in(parent(path))
        .with_context(|| format!("cannot create temporary file beside {}", path.display()))?;
    temp.write_all(bytes).context("writing temporary file")?;
    temp.as_file()
        .sync_all()
        .context("syncing temporary file")?;
    temp.persist(path)
        .with_context(|| format!("cannot replace {}", path.display()))?;
    // Durability of the directory entry cannot be guaranteed on every filesystem.
    // On Unix, best-effort directory sync for power-loss resilience.
    #[cfg(unix)]
    {
        let _ = File::open(parent(path)).and_then(|dir| dir.sync_all());
    }
    Ok(())
}

/// Avoid overwriting the active queue via the report export option.
pub fn reject_queue_output(queue: &Path, output: &Path) -> Result<()> {
    let lock = lock_path(queue)?;
    if let (Ok(lock_dir), Ok(output_dir)) = (
        fs::canonicalize(parent(&lock)),
        fs::canonicalize(parent(output)),
    ) {
        ensure!(
            lock_dir != output_dir || lock.file_name() != output.file_name(),
            "report output must not replace the active queue lock"
        );
    }
    if let (Ok(a), Ok(b)) = (fs::canonicalize(queue), fs::canonicalize(output)) {
        ensure!(a != b, "report output must not replace the active queue");
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            if let (Ok(a), Ok(b)) = (fs::metadata(a), fs::metadata(b)) {
                ensure!(
                    (a.dev(), a.ino()) != (b.dev(), b.ino()),
                    "report output must not replace the active queue"
                );
            }
        }
    }
    Ok(())
}

fn lock_path(path: &Path) -> Result<PathBuf> {
    let filename = path.file_name().context("queue path must name a file")?;
    let mut lock_filename = OsString::from(filename);
    lock_filename.push(".lock");
    Ok(parent(path).join(lock_filename))
}

/// Early refusal for an obviously busy queue. This does not reserve the lock;
/// a later race can still require preserving a receipt without attaching it.
pub fn check_writer_lock(path: &Path) -> Result<()> {
    let lock = lock_path(path)?;
    match fs::symlink_metadata(&lock) {
        Ok(_) => bail!(
            "queue lock exists: {}. A writer may be active. No verification command was started.",
            lock.display()
        ),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(error) => {
            Err(error).with_context(|| format!("cannot inspect queue lock {}", lock.display()))
        }
    }
}

struct QueueLock {
    path: PathBuf,
}

impl QueueLock {
    fn acquire(path: &Path) -> Result<Self> {
        fs::create_dir_all(parent(path))
            .with_context(|| format!("cannot create {}", parent(path).display()))?;
        let lock_path = lock_path(path)?;
        let mut file = match OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&lock_path)
        {
            Ok(file) => file,
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                bail!("queue lock exists: {}. Another writer may be active. If a previous process crashed, confirm no writer is running before removing that lock.", lock_path.display());
            }
            Err(e) => {
                return Err(e)
                    .with_context(|| format!("cannot acquire queue lock {}", lock_path.display()))
            }
        };
        let lock = Self { path: lock_path };
        writeln!(file, "pid={}", std::process::id()).context("cannot initialize queue lock")?;
        Ok(lock)
    }
}

impl Drop for QueueLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

pub fn load(path: &Path) -> Result<Queue> {
    let queue: Queue = read_json(path)?;
    queue.validate()?;
    Ok(queue)
}

pub fn init(path: &Path) -> Result<()> {
    let _lock = QueueLock::acquire(path)?;
    match fs::symlink_metadata(path) {
        Ok(_) => bail!("queue already exists: {}", path.display()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(e).with_context(|| format!("cannot inspect {}", path.display())),
    }
    write_atomic(path, &json_bytes(&Queue::default())?)
}

pub fn mutate<T>(path: &Path, change: impl FnOnce(&mut Queue) -> Result<T>) -> Result<T> {
    let _lock = QueueLock::acquire(path)?;
    let mut queue = load(path)?;
    let result = change(&mut queue)?;
    queue.validate()?;
    write_atomic(path, &json_bytes(&queue)?)?;
    Ok(result)
}
