param(
    [switch]$IncludeDefaultShell,
    [switch]$SkipTests,
    [string]$Python = ""  # interpreter to use (e.g. python in CI); empty = prefer py -3
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
# Chinese test output on non-Chinese consoles (e.g. GitHub Actions cp1252)
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# Version consistency: Cargo.toml version must match CineVault/app.py APP_VERSION
$cargoVer = ([regex]::Match((Get-Content -Raw "Cargo.toml"), '(?m)^version = "([^"]+)"')).Groups[1].Value
$appFile = Join-Path $Root "CineVault\app.py"
$appSrc = Get-Content -Raw $appFile
if (-not $cargoVer -or $appSrc -notmatch ('APP_VERSION\s*=\s*"' + [regex]::Escape($cargoVer) + '"')) {
    throw "Version mismatch: Cargo.toml=$cargoVer vs CineVault/app.py APP_VERSION"
}

$PyExe = $Python
$PyPrefix = @()
if (-not $PyExe) {
    $PyExe = "py"
    $PyPrefix = @("-3")
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        $PyExe = "python"
        $PyPrefix = @()
    }
}

function Invoke-Py {
    param([string[]]$PyArgs)
    $all = @($PyExe) + $PyPrefix + $PyArgs
    $exe = $all[0]
    $rest = @()
    if ($all.Length -gt 1) { $rest = $all[1..($all.Length - 1)] }
    & $exe @rest
    if ($LASTEXITCODE -ne 0) { throw ("Python failed ({0}): {1}" -f $LASTEXITCODE, ($PyArgs -join " ")) }
}

if (-not (Test-Path "CineVault\vendor\cryptography\__init__.py") -or -not (Test-Path "CineVault\vendor\webview\__init__.py")) {
    Write-Host "[1/4] Installing runtime dependency into CineVault\vendor ..."
    Invoke-Py @("-m", "pip", "install", "--disable-pip-version-check", "--target", "CineVault\vendor", "-r", "requirements.txt")
}

Write-Host "[1/4] Ensuring build tools (PyInstaller) ..."
Invoke-Py @("-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements-dev.txt")

if (-not $SkipTests) {
    Write-Host "[2/4] Running core self-tests ..."
    Invoke-Py @("tests\selftest.py")
}

Write-Host "[3/4] Freezing Python backend (onedir) and packing runtime bundle ..."
$PyRoot = Join-Path $Root "build\pyi"
$PyWork = Join-Path $PyRoot "work"
$PyDist = Join-Path $PyRoot "dist"
$WebDir = Join-Path $Root "CineVault\web"
$AssetsDir = Join-Path $Root "CineVault\assets"
$AppEntry = Join-Path $Root "CineVault\app.py"
$pyi = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
    "--name", "CineVault",
    "--distpath", $PyDist,
    "--workpath", $PyWork,
    "--specpath", $PyWork,
    "--paths", (Join-Path $Root "CineVault\vendor"),
    "--collect-submodules", "cryptography",
    "--collect-all", "webview",
    "--hidden-import", "clr",
    "--hidden-import", "clr_loader",
    "--hidden-import", "webview.platforms.edgechromium",
    "--hidden-import", "tkinter",
    "--hidden-import", "tkinter.filedialog",
    "--add-data", ($WebDir + ";web")
)
if ($IncludeDefaultShell -and (Test-Path "CineVault\assets\default_shell.mp4")) {
    $pyi += @("--add-data", ($AssetsDir + ";assets"))
}
$pyi += $AppEntry
Invoke-Py $pyi

$PyOutDir = Join-Path $PyDist "CineVault"
if (-not (Test-Path (Join-Path $PyOutDir "CineVault.exe"))) {
    throw "PyInstaller did not produce build\pyi\dist\CineVault\CineVault.exe"
}
# onedir backend: no per-launch extraction (warm window < 1s); extracted once by launcher
$Bundle = Join-Path $Root "runtime\bundle.zip"
Invoke-Py @((Join-Path $Root "scripts\pack_runtime.py"), $PyOutDir, $Bundle)
if (-not (Test-Path $Bundle)) {
    throw "runtime\bundle.zip was not created"
}
# Remove old onefile artifact if present
Remove-Item -Force (Join-Path $Root "runtime\CineVault.exe") -ErrorAction SilentlyContinue

Write-Host "[4/4] Building Rust single-file executable ..."
$builtExe = "target\release\cinevault.exe"
& cargo build --release --manifest-path Cargo.toml
$msvcOk = ($LASTEXITCODE -eq 0)
if (-not $msvcOk) {
    Write-Host "MSVC linker unavailable or build failed; trying x86_64-pc-windows-gnu fallback ..."
    $sysroot = (& rustc --print sysroot).Trim()
    $gnuDir = Join-Path $sysroot "lib\rustlib\x86_64-pc-windows-gnu"
    $sc = Join-Path $gnuDir "bin\self-contained"
    $scl = Join-Path $gnuDir "lib\self-contained"
    $gcc = Join-Path $sc "x86_64-w64-mingw32-gcc.exe"
    if ((Test-Path $gcc) -and (Test-Path (Join-Path $scl "crt2.o"))) {
        $crt = Join-Path $Root "build\crt"
        New-Item -ItemType Directory -Force -Path $crt | Out-Null
        $emptyRs = Join-Path $crt "empty.rs"
        [System.IO.File]::WriteAllText($emptyRs, "#![no_std]`n")
        $crtBegin = Join-Path $crt "crtbegin.o"
        & rustc --target x86_64-pc-windows-gnu --crate-type=lib --emit=obj -C panic=abort -o $crtBegin $emptyRs
        if ($LASTEXITCODE -eq 0) {
            Copy-Item -Force $crtBegin (Join-Path $crt "crtend.o")
            Copy-Item -Force (Join-Path $scl "crt2.o") (Join-Path $crt "crt2.o")
            $oldPath = $env:PATH
            $env:PATH = "$sc;$oldPath"
            $env:CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER = $gcc
            $env:CARGO_TARGET_X86_64_PC_WINDOWS_GNU_RUSTFLAGS = "-L native=$scl -C link-arg=-B$crt\"
            & cargo build --release --manifest-path Cargo.toml --target x86_64-pc-windows-gnu
            $gnuOk = ($LASTEXITCODE -eq 0)
            $env:PATH = $oldPath
            if ($gnuOk) {
                $builtExe = "target\x86_64-pc-windows-gnu\release\cinevault.exe"
                $msvcOk = $true
            }
        }
    }
}
if (-not $msvcOk) { throw "cargo build failed (install Visual Studio C++ Build Tools for the MSVC target, or rustup target add x86_64-pc-windows-gnu)" }

New-Item -ItemType Directory -Force -Path "dist" | Out-Null
Copy-Item -Force $builtExe "dist\cinevault.exe"
$mb = [math]::Round((Get-Item "dist\cinevault.exe").Length / 1MB, 1)
Write-Host ("Built dist\cinevault.exe ({0} MB)" -f $mb)
