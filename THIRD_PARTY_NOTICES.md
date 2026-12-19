# Third-Party Notices

CineVault's original source code is licensed under the MIT License (see `LICENSE`).
The prebuilt single-file release additionally embeds the following third-party
components, which remain under their own licenses:

| Component | Version | License | Used for |
| --- | --- | --- | --- |
| [cryptography](https://github.com/pyca/cryptography) | 51.0.1 | Apache-2.0 OR BSD-3-Clause | AES-256-GCM, scrypt, HKDF, X25519, Ed25519, ML-KEM-768, ML-DSA-65 |
| [PyInstaller](https://pyinstaller.org/) | 6.22.3 | GPL-2.0-or-later with PyInstaller bootloader exception | Freezing the Python backend into `runtime/CineVault.exe` |
| [CPython](https://www.python.org/) | 3.13.x | Python Software Foundation License 2.0 | Bundled Python runtime inside the frozen backend |
| [cffi](https://cffi.readthedocs.io/) / [pycparser](https://github.com/eliben/pycparser) | bundled by cryptography | MIT / BSD-3-Clause | Transitive dependencies of `cryptography` |

The Rust launcher (`src/main.rs`) uses only the Rust standard library and links
no third-party crates. The PyInstaller bootloader exception permits distributing
bundled executables without licensing the bundled application under the GPL;
the PyInstaller source itself is not modified by this project.

Video files placed under `CineVault/assets/` are **not** part of this repository
or its release artifacts unless the person building explicitly supplies them
(`-IncludeDefaultShell`). You are responsible for holding the rights to any
video you use as a carrier or bundle.
