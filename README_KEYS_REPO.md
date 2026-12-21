# Silver Palace AES Keys

[![Build](https://img.shields.io/badge/Game%20Build-1.0.1.16%20(PC%20Global)-2ea44f?style=flat-square)](summary.txt)
[![Endpoint](https://img.shields.io/badge/Format-FModel%20Dynamic%20AES-0969da?style=flat-square)](aes_endpoint.json)
[![Engine](https://img.shields.io/badge/Engine-UE%205.4%20(GAME__SilverPalace)-6e7681?style=flat-square)](https://github.com/FabianFG/CUE4Parse)

Verified **AES-256** decryption keys for **Silver Palace** (PC Global, Unreal Engine 5.4 IoStore), automatically extracted and verified against every `.pak` and `.utoc` directory index.

> **Keys & metadata only.** No game binaries, models, textures, or copyrighted assets are hosted here.

---

## FModel Setup (3 Steps)

> **Requirement:** Use **FModel build `2026-12-14+`** (`394a244` / CUE4Parse `cdfa8a2` or newer) and select **`Silver Palace` (`GAME_SilverPalace`)**.
> Plain `UE 5.4` (`GAME_UE5_4`) fails when opening/exporting models (`Invalid bool value (19)` in `FIoContainerHeader`).

1. **Set Game & Directory:**
   - Game: **`Silver Palace` (`GAME_SilverPalace`)**
   - Directory: `...\SilverPalace\Content\Paks` (or your consolidated Paks folder; exclude `Engine\Binaries\ThirdParty\CEF3\`).
2. **Configure Dynamic AES Endpoint (`Settings → Endpoint Configuration → AES`):**
   - **Type:** `Dynamic`
   - **URL:**
     ```text
     https://raw.githubusercontent.com/BaiNingBing673/silver-palace-keys/main/aes_endpoint.json
     ```
   - **Expression (JSONPath):**
     ```text
     $[*]
     ```
3. **Load Keys:** Open **Directory → AES → Refresh**, then press **`F5`** to reload archives.

*(Note: 4 environment `_P.utoc` patches such as `pakchunk27AA`/`27AB`/`27BB` have mount-point paths of 136–151 chars, exceeding CUE4Parse's `MAX_MOUNTPOINT_TEST_LENGTH = 128` limit, so FModel may display those 4 in red even though their keys are valid.)*

---

## Repository Files

| File | Description |
|---|---|
| [`aes_endpoint.json`](aes_endpoint.json) | FModel Dynamic AES endpoint (`["0x<MAIN_KEY>", [{"guid", "key", "name"}, ...]]`) with uppercase 4-byte-swapped `FGuid`s |
| [`keys.txt`](keys.txt) | Complete per-archive list (`<file> \| <GUID> \| <key>`) covering both `.pak` and `.utoc` |
| [`summary.txt`](summary.txt) | Latest build version, archive coverage counts, and missing/failed verification report |

---

## Tooling & Attribution

Generated and verified automatically using **[silver-key-dumper](https://github.com/BaiNingBing673/silver-key-dumper)** (`SilverKeyDumper.exe --auto`).

Not affiliated with Elementa Games, Happy Elements, or Silver Studio.
