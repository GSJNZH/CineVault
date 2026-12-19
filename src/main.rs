//! CineVault · Rust single-file launcher.
//!
//! The real cryptography / container / local HTTP service lives in the Python
//! backend (`CineVault/core.py`, `CineVault/app.py`). During the build that
//! backend is frozen by PyInstaller into `runtime/CineVault.exe` and embedded
//! into this binary with `include_bytes!`. At run time the launcher:
//!   1. extracts the embedded runtime once into the per-user app directory,
//!   2. points `CINEVAULT_DATA` at a persistent per-user data directory so
//!      replacing/upgrading `cinevault.exe` never touches the signing key,
//!   3. starts the backend (which serves the UI on 127.0.0.1 and opens the browser).
//!
//! ASCII-only console output on purpose: no dependency on the terminal code page.

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{self, Command};

const PAYLOAD: &[u8] = include_bytes!("../runtime/CineVault.exe");
const APP_VERSION: &str = env!("CARGO_PKG_VERSION");

fn app_root() -> PathBuf {
    if let Ok(v) = env::var("CINEVAULT_HOME") {
        if !v.trim().is_empty() {
            return PathBuf::from(v);
        }
    }
    #[cfg(windows)]
    if let Ok(v) = env::var("LOCALAPPDATA") {
        if !v.trim().is_empty() {
            return PathBuf::from(v).join("CineVault");
        }
    }
    if let Ok(v) = env::var("HOME") {
        if !v.trim().is_empty() {
            return PathBuf::from(v).join(".local").join("share").join("cinevault");
        }
    }
    env::temp_dir().join("CineVault")
}

fn runtime_exe_name() -> &'static str {
    if cfg!(windows) {
        "CineVault.exe"
    } else {
        "CineVault"
    }
}

/// Write (or reuse) the embedded runtime exe. Returns the path to execute.
fn ensure_runtime(root: &Path) -> Result<PathBuf, String> {
    let dir = root.join("runtime").join(APP_VERSION);
    fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let target = dir.join(runtime_exe_name());

    if let Ok(meta) = fs::metadata(&target) {
        if meta.is_file() && meta.len() == PAYLOAD.len() as u64 {
            return Ok(target);
        }
    }

    let tmp = dir.join(format!("{}.tmp-{}", runtime_exe_name(), process::id()));
    fs::write(&tmp, PAYLOAD).map_err(|e| format!("cannot write {}: {e}", tmp.display()))?;

    if target.exists() {
        // In use by another instance or read-only: fall back to a unique copy.
        if fs::remove_file(&target).is_err() {
            let alt = dir.join(format!("CineVault-{}.exe", process::id()));
            fs::rename(&tmp, &alt).map_err(|e| format!("cannot move runtime: {e}"))?;
            return Ok(alt);
        }
    }
    match fs::rename(&tmp, &target) {
        Ok(()) => Ok(target),
        Err(_) => {
            let alt = dir.join(format!("CineVault-{}.exe", process::id()));
            fs::rename(&tmp, &alt).map_err(|e| format!("cannot move runtime: {e}"))?;
            Ok(alt)
        }
    }
}

fn print_help() {
    println!("cinevault {APP_VERSION} - Rust single-file launcher for the CineVault local app");
    println!();
    println!("USAGE:");
    println!("  cinevault [--no-browser] [--new]");
    println!();
    println!("OPTIONS:");
    println!("  --no-browser   start the local service only; visit the printed 127.0.0.1 URL yourself");
    println!("  --new          force a fresh local service instance (used by tests)");
    println!("  -V, --version  print launcher version");
    println!("  -h, --help     print this help");
    println!();
    println!("Data (signing key, recent list) is stored in:");
    println!("  %LOCALAPPDATA%\\CineVault\\data   (override with CINEVAULT_HOME / CINEVAULT_DATA)");
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.iter().any(|a| a == "-h" || a == "--help") {
        print_help();
        return;
    }
    if args.iter().any(|a| a == "-V" || a == "--version") {
        println!("cinevault {APP_VERSION}");
        return;
    }

    let root = app_root();
    let runtime = match ensure_runtime(&root) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("[cinevault] failed to prepare runtime: {e}");
            process::exit(1);
        }
    };

    // Persistent data directory, independent of the extracted runtime directory.
    let data_dir = env::var_os("CINEVAULT_DATA")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join("data"));
    if let Err(e) = fs::create_dir_all(&data_dir) {
        eprintln!("[cinevault] cannot create data directory {}: {e}", data_dir.display());
        process::exit(1);
    }

    println!("====================================================");
    println!("  CineVault {APP_VERSION} - Rust single-file launcher");
    println!("  Data dir : {}", data_dir.display());
    println!("  Close this window or press Ctrl+C to quit.");
    println!("====================================================");

    let status = Command::new(&runtime)
        .args(&args)
        .env("CINEVAULT_DATA", &data_dir)
        .env("PYTHONUTF8", "1")
        .status();

    match status {
        Ok(s) => process::exit(s.code().unwrap_or(1)),
        Err(e) => {
            eprintln!("[cinevault] failed to start backend {}: {e}", runtime.display());
            process::exit(1);
        }
    }
}
