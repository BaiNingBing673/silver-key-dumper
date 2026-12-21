# Silver Key Dumper

[![Release](https://img.shields.io/github/v/release/BaiNingBing673/silver-key-dumper?style=flat-square&label=Release)](https://github.com/BaiNingBing673/silver-key-dumper/releases)
[![Engine](https://img.shields.io/badge/Engine-UE%205.4%20(IoStore)-0969da?style=flat-square)](https://github.com/FabianFG/CUE4Parse)
[![FModel](https://img.shields.io/badge/FModel-GAME__SilverPalace%20(2026--12--14%2B)-2ea44f?style=flat-square)](https://fmodel.app/)
[![License](https://img.shields.io/badge/License-MIT-6e7681?style=flat-square)](LICENSE)

Read-only **Unreal Engine 5.4** (`IoStore` `.utoc` / `.pak`) AES-256 keychain extractor and **FModel / CUE4Parse** dynamic endpoint generator for **Silver Palace** (PC Global).

> **Personal Research & Interoperability Only**
> - Strictly **read-only**: opens your own local client process solely with `OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION)` + `ReadProcessMemory` under Administrator consent.
> - **No** DLL injection, **no** hooks, **no** binary patching, **no** kernel drivers, **no** anti-cheat bypass.
> - **Never** extracts, hosts, or redistributes game assets. Only verified AES key metadata is written locally (or optionally pushed to your own key repository).

---

## Quick Start for FModel Users (No Tool Required)

If you only want to inspect assets or export models in **FModel** without running a memory reader against an ACE-protected client:

1. **Use FModel build `2026-12-14+`** (`394a244` / CUE4Parse `cdfa8a2` or newer) and select **`Silver Palace` (`GAME_SilverPalace`)**.
   - Do **not** select plain `UE 5.4` (`GAME_UE5_4`): plain UE 5.4 mounts directory indices but throws `ParserException: Invalid bool value (19)` in `FIoContainerHeader` on `pakchunk >= 2` because Silver Palace stores `+8` extra header bytes and custom mesh/material layouts.
2. **Directory:** point FModel to `...\SilverPalace\Content\Paks`, a `Saved\PersistentDownloadDir\Paks\<patch>\` folder, or your consolidated `.pak`/`.utoc`/`.ucas` directory (exclude Chromium CEF3 `.pak` files under `Engine\Binaries\ThirdParty\CEF3\`).
3. **Settings → Endpoint Configuration → AES:**
   - **Type:** `Dynamic` (Custom URL)
   - **URL:**
     ```text
     https://raw.githubusercontent.com/BaiNingBing673/silver-palace-keys/main/aes_endpoint.json
     ```
   - **Expression (JSONPath):** `$[*]`
4. Click **Directory → AES → Refresh**, then press **`F5`** to reload archives.

*(Known CUE4Parse quirk: 4 environment `_P.utoc` patches such as `pakchunk27AA` / `27AB` / `27BB` have mount-point strings of 136–151 chars, exceeding CUE4Parse's `MAX_MOUNTPOINT_TEST_LENGTH = 128` check. Their AES keys are valid and verified by Silver Key Dumper.)*

---

## Technical Architecture

Silver Palace delivers per-package AES-256 keys to the client at runtime rather than embedding them statically on disk:

- **AES-NI + OpenMP Brute-Force (`keybf.c`):** Reads a 16-byte encrypted directory-index ciphertext block from a reference `.utoc` (`pakchunk19E-*.utoc` by default) and sweeps readable committed memory in 32-byte windows (4-byte aligned with 32-byte chunk overlap and 4 KB `ReadProcessMemory` fallback for `ERROR_PARTIAL_COPY` / error `299`), checking AES-256-ECB decryption for Unreal `FString` mount points (`../` or `/`).
- **56-Byte Keychain Table Locator (`silver_dumper/winmem.py`):** Anchors on the discovered key, locates the in-memory `TMap<FGuid, FAESKey>` table (`56`-byte stride: `[FGuid 16][FAesKey 32][hash 8]`), walks backward/forward on the 56-byte grid, and dumps pages in 4 KB reads.
- **Dual `.utoc` / `.pak` GUID Verification (`silver_dumper/ue_crypto.py`):**
  - `.utoc` GUIDs are read from header bytes `64..80` (with `EIoContainerFlags::Encrypted = 0x02`).
  - `.pak` GUIDs and `bEncryptedIndex` are read immediately preceding footer magic `E1 12 6F 5A`.
  - Every candidate key is cryptographically verified against its archive's actual directory index before export; unverified keys are never emitted.
- **FModel JSON Formatting:** Exports `aes_endpoint.json` (`[mainKey, [{"guid","key","name"}, ...]]`) using uppercase 4-byte-swapped `FGuid.ToString()` format, alongside `keys.txt` and `summary.txt`.

---

## Download Prebuilt Binary

Prebuilt Windows x64 binaries are published automatically via GitHub Actions on the **[Releases](https://github.com/BaiNingBing673/silver-key-dumper/releases)** page:

- `SilverKeyDumper-win64.zip` (recommended — includes `SilverKeyDumper.exe`, `README.md`, `LICENSE`)
- `SilverKeyDumper.exe` (standalone single-file executable bundling `keybf.exe`, UAC-manifested)

---

## Administrator Requirement & ACE Risk Warning

- **UAC Elevation:** `SilverKeyDumper.exe` is built with `--uac-admin`. ACE (`ace-game-0`) denies `OpenProcess(PROCESS_VM_READ)` from standard-user processes (`WinError 5`).
- **Anti-Cheat Risk:** Even read-only memory inspection of an ACE-protected client can be flagged by ACE and carries **account/HWID risk** under the game's Terms of Service. If you only need keys for FModel, use the [Quick Start endpoint](#quick-start-for-fmodel-users-no-tool-required) above instead.

---

## Usage (GUI)

1. Launch **Silver Palace** and log in to the character/world screen so runtime packages are mounted in RAM.
2. Run `SilverKeyDumper.exe` as **Administrator**.
3. Confirm the personal research disclaimer checkbox.
4. Click **Detect game** (automatically locates `SilverPalaceClient-Win64-Shipping.exe`, install root, `Version.txt` / `game.conf.dat`, all `.pak`/`.utoc` files across `Content\Paks` + `Saved\*\Paks`, and the newest `pakchunk19E-*.utoc`).
5. Click **Dump keys** (optionally check **Auto-push to silver-palace-keys after dump**).
6. Click **Open output folder** (`keydumper-out\`) to inspect `aes_endpoint.json`, `keys.txt`, and `summary.txt`.

---

## CLI `--auto` Mode & Auto-Push Configuration

`SilverKeyDumper.exe` supports unattended execution for post-patch updates:

```powershell
SilverKeyDumper.exe --auto
```

Sequence: **Detect game → Dump keys → Verify all archives → Push to GitHub → Exit** (returns `0` on success, `1` on failure/cancellation).

### Configuring GitHub Auto-Push (`silver_dumper/git_publisher.py`)

`silver_dumper/git_publisher.py` uses Python's standard library (`urllib.request`) and GitHub's Contents REST API to update `aes_endpoint.json`, `keys.txt`, and `summary.txt` in `BaiNingBing673/silver-palace-keys` (or your own fork). Before pushing, it compares the new `aes_endpoint.json` against the remote `main` branch and **skips the commit if keys are unchanged**.

Provide a GitHub Personal Access Token (`repo` / `Contents: Read and write` scope) using either:

1. **Environment variable:**
   ```powershell
   $env:GITHUB_TOKEN = "github_pat_..."
   ```
2. **Local config file (`config.local.json` beside `gui.py` / `SilverKeyDumper.exe`, git-ignored):**
   ```json
   {
     "github_token": "github_pat_...",
     "auto_push": false,
     "target_repo": "BaiNingBing673/silver-palace-keys",
     "target_branch": "main"
   }
   ```

Commit messages follow `chore(keys): update AES keychain for build <version>`.

---

## Build from Source

Prerequisites on Windows x64:
- Python 3.12+ (`pip install -r requirements.txt`)
- MinGW-w64 `gcc` (with `-maes`, `-msse4.1`, `-fopenmp`) in `PATH`

```powershell
git clone https://github.com/BaiNingBing673/silver-key-dumper.git
cd silver-key-dumper
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

Outputs `keybf.exe` and `dist\SilverKeyDumper.exe`.

*(GitHub Actions CI in `.github/workflows/release.yml` runs this same pipeline on `windows-latest` whenever a `v*` tag is pushed or `workflow_dispatch` is triggered.)*

---

## Project Layout

```text
silver-key-dumper/
├── .github/workflows/release.yml  # Automated Windows build & GitHub Release workflow
├── keybf.c                        # AES-NI + OpenMP RAM brute-force scanner
├── gui.py                         # Dark-theme tkinter GUI + --auto CLI pipeline
├── silver_dumper/
│   ├── __init__.py
│   ├── winmem.py                  # Read-only ctypes Win32 memory & process helpers
│   ├── ue_crypto.py               # UE 5.4 .utoc/.pak parsers, AES verify, FModel export
│   └── git_publisher.py           # Stdlib GitHub Contents API publisher
├── build.ps1                      # Compiles keybf.exe and builds SilverKeyDumper.exe
├── requirements.txt
├── LICENSE
├── README.md
└── README_KEYS_REPO.md            # Template README for BaiNingBing673/silver-palace-keys
```

---

## Disclaimer & License

Released under the [MIT License](LICENSE). Not affiliated with Elementa Games, Happy Elements, or Silver Studio. All game names, trademarks, and assets belong to their respective owners.
