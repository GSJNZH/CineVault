//! CineVault · Rust single-file launcher (v0.6+).
//!
//! The real cryptography / container / local HTTP service lives in the Python
//! backend (`CineVault/core.py`, `CineVault/app.py`). During the build that
//! backend is frozen by PyInstaller in **onedir** mode and packed into a ZIP
//! bundle embedded into this binary with `include_bytes!`. At run time:
//!   1. the bundle is extracted **once per app version** into the per-user app
//!      directory (`%LOCALAPPDATA%\CineVault\runtime\<version>\`), with a
//!      `.ready` marker so later launches skip extraction entirely;
//!   2. `CINEVAULT_DATA` points at the persistent per-user data directory so
//!      replacing/upgrading `cinevault.exe` never touches the signing key;
//!   3. the backend is spawned **without any console window**
//!      (`CREATE_NO_WINDOW`); it serves the UI on 127.0.0.1 and opens its
//!      native WebView2 window (closing that window exits the app).
//!
//! The launcher itself is a GUI-subsystem executable (`windows_subsystem =
//! "windows"`), so double-clicking it never flashes a console window. When
//! started from an existing terminal (CLI flags like `--version` / `--help` /
//! `--no-browser`), it attaches to the parent console (or uses the inherited
//! pipe) so text output still works.
//!
//! ASCII-only console output on purpose: no dependency on the terminal code page.

#![windows_subsystem = "windows"]

use std::env;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{self, Command, Stdio};

const BUNDLE: &[u8] = include_bytes!("../runtime/bundle.zip");
const APP_VERSION: &str = env!("CARGO_PKG_VERSION");
const RUNTIME_EXE: &str = "CineVault.exe";
const READY_MARKER: &str = ".ready";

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

fn sayln(text: &str) {
    let mut out = std::io::stdout();
    let _ = out.write_all(text.as_bytes());
    let _ = out.write_all(b"\n");
    let _ = out.flush();
}

fn sayerr(text: &str) {
    let mut err = std::io::stderr();
    let _ = err.write_all(text.as_bytes());
    let _ = err.write_all(b"\n");
    let _ = err.flush();
}

fn stamp() -> String {
    // Version + bundle length identifies the exact extracted payload.
    format!("{APP_VERSION}:{}", BUNDLE.len())
}

fn rd_u16(b: &[u8], at: usize) -> Option<u16> {
    b.get(at..at + 2).map(|s| u16::from_le_bytes([s[0], s[1]]))
}

fn rd_u32(b: &[u8], at: usize) -> Option<u32> {
    b.get(at..at + 4).map(|s| u32::from_le_bytes([s[0], s[1], s[2], s[3]]))
}

/// (name, method, compressed_size, uncompressed_size, local_header_offset)
type ZipEntry = (String, u16, usize, usize, usize);

/// Minimal ZIP central-directory reader (only what `scripts/pack_runtime.py` emits:
/// stored or deflated entries, no ZIP64, no encryption).
fn read_zip_entries(data: &[u8]) -> Result<Vec<ZipEntry>, String> {
    if data.len() < 22 {
        return Err("embedded bundle too small".into());
    }
    let min = data.len().saturating_sub(22 + 0xFFFF);
    let mut eocd = None;
    for i in (min..=data.len() - 22).rev() {
        if &data[i..i + 4] == b"PK\x05\x06" {
            let comment = rd_u16(data, i + 20).unwrap_or(0) as usize;
            if i + 22 + comment == data.len() {
                eocd = Some(i);
                break;
            }
        }
    }
    let eocd = eocd.ok_or_else(|| "no end-of-central-directory record in embedded bundle".to_string())?;
    let total = rd_u16(data, eocd + 10).ok_or("bad central directory")? as usize;
    let cd_size = rd_u32(data, eocd + 12).ok_or("bad central directory")? as usize;
    let cd_off = rd_u32(data, eocd + 16).ok_or("bad central directory")? as usize;
    if total == 0xFFFF || cd_size == 0xFFFF_FFFF || cd_off == 0xFFFF_FFFF {
        return Err("ZIP64 bundles are not supported".into());
    }
    if cd_off.checked_add(cd_size).map_or(true, |end| end > data.len()) {
        return Err("corrupt central directory offset".into());
    }
    let mut entries = Vec::with_capacity(total);
    let mut p = cd_off;
    for _ in 0..total {
        if data.get(p..p + 4) != Some(&b"PK\x01\x02"[..]) {
            return Err("corrupt central directory entry".into());
        }
        let method = rd_u16(data, p + 10).ok_or("bad entry")?;
        let comp = rd_u32(data, p + 20).ok_or("bad entry")? as usize;
        let uncomp = rd_u32(data, p + 24).ok_or("bad entry")? as usize;
        let nlen = rd_u16(data, p + 28).ok_or("bad entry")? as usize;
        let elen = rd_u16(data, p + 30).ok_or("bad entry")? as usize;
        let clen = rd_u16(data, p + 32).ok_or("bad entry")? as usize;
        let local = rd_u32(data, p + 42).ok_or("bad entry")? as usize;
        let name_bytes = data.get(p + 46..p + 46 + nlen).ok_or("bad entry name")?;
        let name = String::from_utf8(name_bytes.to_vec())
            .map_err(|_| "bundle entry name is not UTF-8".to_string())?;
        entries.push((name, method, comp, uncomp, local));
        p += 46 + nlen + elen + clen;
    }
    Ok(entries)
}

/// Reject absolute paths, drive letters, backslashes and `..` components.
fn safe_rel(name: &str) -> Result<PathBuf, String> {
    let mut out = PathBuf::new();
    for part in name.split('/') {
        if part.is_empty() || part == "." {
            continue;
        }
        if part == ".." || part.contains('\\') || part.contains(':') {
            return Err(format!("unsafe path in embedded bundle: {name}"));
        }
        out.push(part);
    }
    if out.as_os_str().is_empty() {
        return Err(format!("empty path in embedded bundle: {name}"));
    }
    Ok(out)
}

fn extract_bundle(dest: &Path) -> Result<(), String> {
    let entries = read_zip_entries(BUNDLE)?;
    for (name, method, comp, uncomp, local) in entries {
        let rel = safe_rel(&name)?;
        let out_path = dest.join(rel);
        if name.ends_with('/') {
            fs::create_dir_all(&out_path)
                .map_err(|e| format!("cannot create {}: {e}", out_path.display()))?;
            continue;
        }
        if BUNDLE.get(local..local + 4) != Some(&b"PK\x03\x04"[..]) {
            return Err(format!("corrupt local header for {name}"));
        }
        let nlen = rd_u16(BUNDLE, local + 26).ok_or("bad local header")? as usize;
        let elen = rd_u16(BUNDLE, local + 28).ok_or("bad local header")? as usize;
        let start = local + 30 + nlen + elen;
        let raw = BUNDLE
            .get(start..start + comp)
            .ok_or_else(|| format!("truncated data for {name}"))?;
        let plain: Vec<u8> = match method {
            0 => raw.to_vec(),
            8 => {
                let data = miniz_oxide::inflate::decompress_to_vec_with_limit(raw, uncomp)
                    .map_err(|e| format!("deflate error in {name}: {e:?}"))?;
                if data.len() != uncomp {
                    return Err(format!("size mismatch for {name}"));
                }
                data
            }
            other => return Err(format!("unsupported compression method {other} for {name}")),
        };
        if let Some(parent) = out_path.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
        }
        fs::write(&out_path, plain).map_err(|e| format!("cannot write {}: {e}", out_path.display()))?;
    }
    Ok(())
}

/// Ensure the embedded onedir runtime is extracted for this app version.
/// Returns the path of the backend executable inside the extracted directory.
fn ensure_runtime(root: &Path) -> Result<PathBuf, String> {
    let base = root.join("runtime");
    let dir = base.join(APP_VERSION);
    let target = dir.join(RUNTIME_EXE);
    let ready = dir.join(READY_MARKER);
    let want = stamp();

    // Warm path: already extracted and complete -> no disk writes at all.
    if target.is_file() && fs::read_to_string(&ready).map(|s| s.trim() == want).unwrap_or(false) {
        return Ok(target);
    }

    fs::create_dir_all(&base).map_err(|e| format!("cannot create {}: {e}", base.display()))?;

    // Extract into a temporary sibling directory, then move it into place atomically,
    // so a crash or killed process never leaves a half-extracted runtime marked ready.
    let tmp = base.join(format!("{APP_VERSION}.tmp-{}", process::id()));
    let _ = fs::remove_dir_all(&tmp);
    fs::create_dir_all(&tmp).map_err(|e| format!("cannot create {}: {e}", tmp.display()))?;
    if let Err(e) = extract_bundle(&tmp) {
        let _ = fs::remove_dir_all(&tmp);
        return Err(e);
    }
    fs::write(tmp.join(READY_MARKER), &want)
        .map_err(|e| format!("cannot finalize runtime: {e}"))?;

    // Replace an older/incomplete extraction (ignore failures from files in use).
    let _ = fs::remove_dir_all(&dir);
    match fs::rename(&tmp, &dir) {
        Ok(()) => Ok(target),
        Err(_) => {
            // Another instance may have populated it meanwhile; use it if valid.
            if target.is_file() && fs::read_to_string(&ready).map(|s| s.trim() == want).unwrap_or(false) {
                let _ = fs::remove_dir_all(&tmp);
                return Ok(target);
            }
            // Extremely unlikely fallback: run from the unique temp directory.
            Ok(tmp.join(RUNTIME_EXE))
        }
    }
}

fn print_help() {
    sayln(&format!("cinevault {APP_VERSION} - Rust single-file launcher for the CineVault local app"));
    sayln("");
    sayln("USAGE:");
    sayln("  cinevault [--no-browser] [--new]");
    sayln("  cinevault --extract <video.mp4>");
    sayln("");
    sayln("OPTIONS:");
    sayln("  --extract <file> extract the sealed items of a film into the film's own folder,");
    sayln("                   silently (no window); used by the Explorer right-click menu");
    sayln("  --no-browser   start the local service only; visit the printed 127.0.0.1 URL yourself");
    sayln("  --browser      force the system browser instead of the native window");
    sayln("  --new          force a fresh local service instance (used by tests)");
    sayln("  -V, --version  print launcher version");
    sayln("  -h, --help     print this help");
    sayln("");
    sayln("Data (signing key, recent list) is stored in:");
    sayln("  %LOCALAPPDATA%\\CineVault\\data   (override with CINEVAULT_HOME / CINEVAULT_DATA)");
}

#[cfg(windows)]
mod win {
    use core::ffi::c_void;

    #[link(name = "kernel32")]
    extern "system" {
        fn AttachConsole(pid: u32) -> i32;
        fn GetStdHandle(n: i32) -> isize;
        fn SetStdHandle(n: i32, h: isize) -> i32;
        fn CreateFileW(
            name: *const u16,
            access: u32,
            share: u32,
            sa: *mut c_void,
            disp: u32,
            flags: u32,
            template: isize,
        ) -> isize;
    }
    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(hwnd: isize, text: *const u16, caption: *const u16, utype: u32) -> i32;
    }

    const INVALID_HANDLE: isize = -1;

    /// A GUI-subsystem binary has no console of its own. When launched from a
    /// terminal we either inherited a pipe/handle (works as-is) or need to
    /// attach to the parent console and bind stdout/stderr to CONOUT$.
    pub fn attach_parent_console() {
        unsafe {
            let out = GetStdHandle(-11); // STD_OUTPUT_HANDLE
            if out == 0 || out == INVALID_HANDLE {
                if AttachConsole(0xFFFF_FFFF) != 0 {
                    let name: Vec<u16> = "CONOUT$".encode_utf16().chain(std::iter::once(0)).collect();
                    let h = CreateFileW(name.as_ptr(), 0xC000_0000, 3, std::ptr::null_mut(), 3, 0, 0);
                    if h != INVALID_HANDLE && h != 0 {
                        SetStdHandle(-11, h);
                        SetStdHandle(-12, h);
                    }
                }
            }
        }
    }

    pub fn error_box(text: &str, caption: &str) {
        let t: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
        let c: Vec<u16> = caption.encode_utf16().chain(std::iter::once(0)).collect();
        unsafe {
            MessageBoxW(0, t.as_ptr(), c.as_ptr(), 0x10); // MB_ICONERROR
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let extract_mode = args.iter().any(|a| a == "--extract");
    let cli_mode = args.iter().any(|a| {
        matches!(
            a.as_str(),
            "--no-browser" | "--help" | "-h" | "--version" | "-V" | "--browser" | "--console" | "--new"
        )
    });
    if cli_mode {
        #[cfg(windows)]
        win::attach_parent_console();
    }
    if args.iter().any(|a| a == "-h" || a == "--help") {
        print_help();
        return;
    }
    if args.iter().any(|a| a == "-V" || a == "--version") {
        sayln(&format!("cinevault {APP_VERSION}"));
        return;
    }

    let root = app_root();
    let runtime = match ensure_runtime(&root) {
        Ok(p) => p,
        Err(e) => {
            #[cfg(windows)]
            win::error_box(&format!("Failed to prepare CineVault runtime:\n{e}"), "CineVault");
            sayerr(&format!("[cinevault] failed to prepare runtime: {e}"));
            process::exit(1);
        }
    };

    // Persistent data directory, independent of the extracted runtime directory.
    let data_dir = env::var_os("CINEVAULT_DATA")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join("data"));
    if let Err(e) = fs::create_dir_all(&data_dir) {
        #[cfg(windows)]
        win::error_box(
            &format!("Cannot create data directory {}:\n{e}", data_dir.display()),
            "CineVault",
        );
        process::exit(1);
    }

    if cli_mode {
        sayln("====================================================");
        sayln(&format!("  CineVault {APP_VERSION} - Rust single-file launcher"));
        sayln(&format!("  Data dir : {}", data_dir.display()));
        sayln("  Close this window or press Ctrl+C to quit.");
        sayln("====================================================");
    }

    let mut cmd = Command::new(&runtime);
    cmd.args(&args)
        .env("CINEVAULT_DATA", &data_dir)
        .env("PYTHONUTF8", "1");
    // Tell the backend which launcher (this exe) the Explorer right-click verb should call.
    if let Ok(exe) = env::current_exe() {
        cmd.env("CINEVAULT_LAUNCHER", exe);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // Never give the console-subsystem backend a console window of its own.
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    if !cli_mode {
        cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    }
    let status = cmd.status();

    match status {
        Ok(s) if s.success() => process::exit(0),
        Ok(s) => {
            let code = s.code().unwrap_or(1);
            if cli_mode {
                sayerr(&format!("[cinevault] backend exited with code {code}"));
            } else if !extract_mode {
                // --extract reports its own errors with a message box from the backend.
                #[cfg(windows)]
                win::error_box(
                    &format!(
                        "CineVault backend exited with code {code}.\nLog: {}",
                        data_dir.join("logs").join("error.log").display()
                    ),
                    "CineVault",
                );
            }
            process::exit(code);
        }
        Err(e) => {
            if cli_mode {
                sayerr(&format!("[cinevault] failed to start backend {}: {e}", runtime.display()));
            } else if !extract_mode {
                #[cfg(windows)]
                win::error_box(&format!("Failed to start CineVault backend: {e}"), "CineVault");
            }
            process::exit(1);
        }
    }
}
