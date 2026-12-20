# Silver Key Dumper

Read-only Unreal Engine 5.4 AES-256 keychain extractor for **Silver Palace** (PC Global), exporting verified FModel-compatible key files from your own locally running client.

> **Personal Research & Interoperability Only**
> - Strictly **read-only**: uses `OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION)` and `ReadProcessMemory` on your own machine with Administrator consent.
> - **No** DLL injection, **no** hooks, **no** binary patching, **no** kernel drivers, **no** anti-cheat bypass, and **no** network interaction.
> - **Never** extracts, hosts, or redistributes game assets or pre-dumped keys.

---

## Features

- **AES-NI RAM Scanner (`keybf.c`):** OpenMP-accelerated AES-256-ECB brute force over readable committed process memory using a 16-byte directory-index block from a reference `.utoc`, matching Unreal `FString` mount points (`../` or `/`).
- **56-Byte Keychain Table Locator (`winmem.py`):** Locates `[FGuid 16][FAesKey 32][hash 8]` in RAM, walks backward/forward on the 56-byte grid, and dumps pages in 4 KB chunks (`ReadProcessMemory`) to avoid `ERROR_PARTIAL_COPY` (299).
- **Auto-Detection (`Detect game` / folder picker):** Resolves `SilverPalaceClient-Win64-Shipping.exe` path, reads build version (`Version.txt` + `game.conf.dat`), scans `Content\Paks` + `Saved\*\Paks` (keeping newest `mtime` per filename), and auto-selects the newest encrypted `pakchunk19E-*.utoc`.
- **Dual `.utoc` & `.pak` Verification (`ue_crypto.py`):** Handles `.utoc` GUIDs (`header[64:80]`) and `.pak` footer GUIDs (immediately preceding `bEncryptedIndex` + magic `E1 12 6F 5A`). Every exported key is cryptographically verified against its archive's directory index.
- **FModel Output:** Writes `aes_endpoint.json` (root array `[mainKey, [{guid, key, name}, ...]]` with uppercase 4-byte-swapped `FGuid`s), `keys.txt`, and `summary.txt`.

---

## Administrator Requirement & ACE Risk Warning

- **Administrator (UAC):** Packaged with `--uac-admin`. On Windows, ACE (`ace-game-0`) denies `OpenProcess(PROCESS_VM_READ)` from standard-user processes (`WinError 5`), so elevation is required.
- **Anti-Cheat Risk:** Even read-only memory inspection of an ACE-protected process may be flagged by ACE and carries **account/HWID risk** under the game's Terms of Service. Run at your own discretion on your own account and machine.

---

## Build from Source

Prerequisites on Windows x64:
- Python 3.12+ (`pip install -r requirements.txt`)
- MinGW-w64 `gcc` (with AES-NI / SSE4.1 / OpenMP support) in `PATH`

```powershell
git clone https://github.com/BaiNingBing673/silver-key-dumper.git
cd silver-key-dumper
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

Outputs `keybf.exe` and `dist\SilverKeyDumper.exe`.

*(Optional local icon: placing `assets\gratia.ico` and `assets\gratia.png` before running `build.ps1` automatically embeds them; otherwise the UI uses its built-in `SKD` badge.)*

---

## Usage

1. Launch **Silver Palace** and log in to the character/world screen so runtime packages are mounted in RAM.
2. Run `SilverKeyDumper.exe` as **Administrator** (accept UAC).
3. Read and check the personal research disclaimer checkbox.
4. Click **Detect game** (or browse to your Silver Palace install folder) to populate PID, build version, `.pak`/`.utoc` archives, and the reference `.utoc`.
5. Click **Dump keys** and wait for the 4 stages (AES-NI scan → table locate & 4 KB dump → parse → archive verification).
6. Click **Open output folder** (`keydumper-out\`) to inspect:
   - `aes_endpoint.json`
   - `keys.txt`
   - `summary.txt`

---

## Using Outputs in FModel

1. **Add Game → UE 5.4** (do **not** select a legacy/CBT Silver Palace profile).
2. **Directory:** point to your consolidated Paks folder (or `SilverPalace\Content\Paks`).
3. **Settings → Endpoint Configuration → AES:**
   - **Type:** Dynamic (custom URL)
   - **URL:** `file:///.../keydumper-out/aes_endpoint.json` (or host your own raw endpoint)
   - **Expression:** `$[*]`
4. Open **AES Manager → Refresh**, then reload archives (`F5`).
   - Or paste keys manually from `keys.txt` (`<file> | <GUID> | <key>`).

---

## Project Layout

```text
silver-key-dumper/
├── keybf.c                  # AES-NI + OpenMP memory brute-force scanner
├── gui.py                   # Dark-theme tkinter GUI + pipeline orchestration
├── silver_dumper/
│   ├── __init__.py
│   ├── winmem.py            # Read-only ctypes Win32 memory & process helpers
│   └── ue_crypto.py         # UE 5.4 .utoc/.pak parsers, AES verify, FModel export
├── build.ps1                # Compiles keybf.exe and builds SilverKeyDumper.exe
├── requirements.txt
├── LICENSE
└── README.md
```

---

## Disclaimer & License

Released under the [MIT License](LICENSE). Not affiliated with Elementa Games, Happy Elements, or Silver Studio. All game assets and trademarks belong to their respective owners.
