"""Unreal Engine 5.4 (.utoc / .pak) header/footer parsing, AES-256-ECB verification, and FModel export."""

from __future__ import annotations

import json
import os
import struct
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from Crypto.Cipher import AES

UTOC_MAGIC = b"-==--==--==--==-"
PAK_MAGIC = b"\xe1\x12\x6f\x5a"
ZERO_GUID = b"\x00" * 16


def swap_guid_fmodel(raw16: bytes) -> str:
    """Convert raw 16-byte FGuid to FModel format: uppercase hex with each 4-byte group byte-reversed."""
    if len(raw16) != 16:
        raise ValueError(f"Expected 16-byte GUID, got {len(raw16)}")
    return b"".join(raw16[i : i + 4][::-1] for i in range(0, 16, 4)).hex().upper()


def read_game_build(game_dir: str) -> dict[str, str]:
    """Read Silver Palace version strings from Version.txt and game.conf.dat."""
    info = {
        "version_txt": "",
        "package_version": "",
        "region": "",
        "platform": "",
        "display": "unknown",
    }
    if not game_dir:
        return info

    v_path = os.path.join(game_dir, "SilverPalace", "Saved", "Version", "Version.txt")
    if os.path.isfile(v_path):
        try:
            with open(v_path, "r", encoding="utf-8", errors="replace") as f:
                info["version_txt"] = f.read().strip()
        except OSError:
            pass

    conf_path = os.path.join(game_dir, "SDKGamedata", "Version", "game.conf.dat")
    if os.path.isfile(conf_path):
        try:
            with open(conf_path, "r", encoding="utf-8", errors="replace") as f:
                first_line = f.readline().strip()
            if first_line.startswith("["):
                arr = json.loads(first_line)
                merged: dict[str, str] = {}
                for item in arr:
                    if isinstance(item, dict):
                        merged.update({str(k): str(v) for k, v in item.items()})
                info["package_version"] = merged.get("gamePackageVersion", "")
                info["region"] = merged.get("gamePackageRegion", "")
                info["platform"] = merged.get("gamePackagePlatform", "")
        except Exception:
            pass

    parts: list[str] = []
    if info["version_txt"]:
        parts.append(info["version_txt"])
    if info["package_version"]:
        parts.append(f"pkg {info['package_version']}")
    if info["region"]:
        parts.append(info["region"])
    info["display"] = " | ".join(parts) if parts else "unknown"
    return info


@dataclass
class ArchiveInfo:
    name: str
    path: str
    kind: str  # "utoc" or "pak"
    guid: bytes
    fmodel_guid: str
    encrypted: bool
    index_offset: int
    index_size: int
    sample_cipher: bytes


def parse_utoc(path: str) -> Optional[ArchiveInfo]:
    """Parse UE5 IoStore .utoc header and read the directory index sample block."""
    try:
        with open(path, "rb") as f:
            hdr_buf = f.read(0x400)
            if len(hdr_buf) < 100 or hdr_buf[:16] != UTOC_MAGIC:
                return None
            ver = hdr_buf[16]
            hdr_size = struct.unpack_from("<I", hdr_buf, 20)[0]
            ec, bc, bes, cmc, cml, _bs, ds, _pc = struct.unpack_from("<8I", hdr_buf, 24)
            guid = hdr_buf[64:80]
            flags = hdr_buf[80]
            seeds = struct.unpack_from("<I", hdr_buf, 84)[0] if ver >= 5 else 0
            noph = struct.unpack_from("<I", hdr_buf, 96)[0] if ver >= 6 else 0
            dir_off = hdr_size + ec * 12 + ec * 10 + seeds * 4 + noph * 4 + bc * bes + cmc * cml

            encrypted = bool(flags & 0x02)
            sample = b""
            if ds > 0:
                read_len = min(256, ((ds + 15) // 16) * 16)
                f.seek(dir_off)
                sample = f.read(read_len)

            return ArchiveInfo(
                name=os.path.basename(path),
                path=path,
                kind="utoc",
                guid=guid,
                fmodel_guid=swap_guid_fmodel(guid),
                encrypted=encrypted,
                index_offset=dir_off,
                index_size=ds,
                sample_cipher=sample,
            )
    except OSError:
        return None


def parse_pak(path: str) -> Optional[ArchiveInfo]:
    """Parse UE5 .pak footer (GUID + EncryptedIndex + Magic E1 12 6F 5A) and read index sample."""
    try:
        sz = os.path.getsize(path)
        if sz < 64:
            return None
        with open(path, "rb") as f:
            tail_start = max(0, sz - 512)
            f.seek(tail_start)
            tail = f.read(sz - tail_start)
            idx = tail.rfind(PAK_MAGIC)
            if idx < 17 or idx + 24 > len(tail):
                return None
            # UE FPakInfo layout: [FGuid 16][bEncryptedIndex 1][Magic 4][Version 4][IndexOffset 8][IndexSize 8]...
            guid = tail[idx - 17 : idx - 1]
            encrypted = tail[idx - 1] != 0
            _ver, ioff, isize = struct.unpack_from("<IQQ", tail, idx + 4)

            sample = b""
            if isize > 0 and ioff < sz:
                read_len = min(256, ((isize + 15) // 16) * 16)
                f.seek(ioff)
                sample = f.read(read_len)

            return ArchiveInfo(
                name=os.path.basename(path),
                path=path,
                kind="pak",
                guid=guid,
                fmodel_guid=swap_guid_fmodel(guid),
                encrypted=encrypted,
                index_offset=ioff,
                index_size=isize,
                sample_cipher=sample,
            )
    except OSError:
        return None


def resolve_game_root(path: str) -> str:
    """Normalize a selected game directory, SilverPalace subfolder, or client exe to the install root."""
    if not path:
        return ""
    cur = os.path.abspath(path)
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "SilverPalace", "Content", "Paks")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(path)


def discover_pak_files(paks_or_game_dir: str) -> list[str]:
    """
    Discover unique *.pak and *.utoc paths from either:
    - A Silver Palace install root (scans Content/Paks and Saved/*/Paks, newest mtime per filename), or
    - A consolidated Paks folder (e.g., D:\\SilverPalace_PaksAll).
    """
    if not paks_or_game_dir or not os.path.isdir(paks_or_game_dir):
        return []

    game_root = resolve_game_root(paks_or_game_dir)
    content_paks = os.path.join(game_root, "SilverPalace", "Content", "Paks")
    if os.path.isdir(content_paks):
        roots = [
            content_paks,
            os.path.join(game_root, "SilverPalace", "Saved", "Paks"),
            os.path.join(game_root, "SilverPalace", "Saved", "PersistentDownloadDir", "Paks"),
            os.path.join(game_root, "SilverPalace", "Saved", "StartupDownloadDir", "Paks"),
        ]
    else:
        roots = [paks_or_game_dir]

    best: dict[str, tuple[float, str]] = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _, files in os.walk(root):
            for fn in files:
                low = fn.lower()
                if not (low.endswith(".pak") or low.endswith(".utoc")):
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    mt = os.path.getmtime(full)
                except OSError:
                    continue
                prev = best.get(low)
                if prev is None or mt > prev[0]:
                    best[low] = (mt, full)

    return [best[k][1] for k in sorted(best.keys())]


def find_reference_utoc(paks_dir: str) -> Optional[str]:
    """Pick newest encrypted pakchunk19E-*.utoc (or any encrypted non-zero-GUID .utoc) in paks_dir."""
    files = discover_pak_files(paks_dir)
    if not files:
        return None
    preferred: list[tuple[float, str]] = []
    fallback: list[tuple[float, str]] = []
    for path in files:
        low = os.path.basename(path).lower()
        if not low.endswith(".utoc"):
            continue
        info = parse_utoc(path)
        if not (info and info.encrypted and info.guid != ZERO_GUID and info.index_size >= 16 and len(info.sample_cipher) >= 16):
            continue
        mt = os.path.getmtime(path)
        if low.startswith("pakchunk19e-"):
            preferred.append((mt, path))
        else:
            fallback.append((mt, path))
    pool = preferred if preferred else fallback
    if not pool:
        return None
    pool.sort(key=lambda x: x[0], reverse=True)
    return pool[0][1]


def aes_ecb_decrypt(key: bytes, data: bytes) -> bytes:
    usable = (len(data) // 16) * 16
    if usable == 0:
        return b""
    return AES.new(key, AES.MODE_ECB).decrypt(data[:usable])


def is_valid_mount_point(pt: bytes) -> bool:
    """Verify decrypted directory index starts with a valid UE FString mount point ('../' or '/')."""
    if len(pt) < 6:
        return False
    slen = struct.unpack_from("<i", pt, 0)[0]
    if not (2 <= slen <= 250):
        return False
    if 4 + slen <= len(pt):
        if pt[4 + slen - 1] != 0:
            return False
        body = pt[4 : 4 + slen - 1]
    else:
        body = pt[4:]
    if not body:
        return False
    if not (body.startswith(b"../") or body == b"/" or body.startswith(b"/")):
        return False
    return all(0x20 <= b < 0x7F for b in body)


def parse_keychain_dump(dump: bytes) -> dict[bytes, list[bytes]]:
    """
    Parse 56-byte entries [FGuid 16][FAesKey 32][hash 8] from dumped memory.
    Returns dict mapping raw 16-byte guid -> list of candidate 32-byte keys (deduplicated, order-preserved).
    """
    out: dict[bytes, list[bytes]] = {}
    limit = len(dump) - 56 + 1
    for off in range(0, max(0, limit), 56):
        guid = dump[off : off + 16]
        key = dump[off + 16 : off + 48]
        if key == b"\x00" * 32:
            continue
        lst = out.setdefault(guid, [])
        if key not in lst:
            lst.append(key)
    return out


@dataclass
class VerifiedArchive:
    name: str
    kind: str
    fmodel_guid: str
    key_hex: Optional[str]  # "0x<64 HEX>" or None if missing
    status: str  # "verified", "unencrypted", "missing", "failed"
    is_main_key: bool


@dataclass
class VerificationResult:
    main_key: Optional[bytes]
    main_key_hex: str
    archives: list[VerifiedArchive] = field(default_factory=list)
    dynamic_entries: list[dict[str, str]] = field(default_factory=list)
    total_archives: int = 0
    pak_count: int = 0
    utoc_count: int = 0
    verified_count: int = 0
    unencrypted_count: int = 0
    main_key_archives: int = 0
    dynamic_archives: int = 0
    missing_archives: list[str] = field(default_factory=list)
    failed_archives: list[str] = field(default_factory=list)


def enumerate_archives(paks_dir: str) -> list[ArchiveInfo]:
    """Enumerate and parse every unique *.pak and *.utoc in paks_dir (or game install roots), sorted by filename."""
    items: list[ArchiveInfo] = []
    for p in discover_pak_files(paks_dir):
        low = p.lower()
        if low.endswith(".utoc"):
            info = parse_utoc(p)
            if info:
                items.append(info)
        elif low.endswith(".pak"):
            info = parse_pak(p)
            if info:
                items.append(info)
    items.sort(key=lambda a: a.name.lower())
    return items


def resolve_main_key(
    archives: list[ArchiveInfo],
    keychain: dict[bytes, list[bytes]],
    extra_candidates: Optional[list[bytes]] = None,
) -> Optional[bytes]:
    """Find and cryptographically verify the GUID-0 main static key."""
    cands: list[bytes] = list(keychain.get(ZERO_GUID, []))
    if extra_candidates:
        for k in extra_candidates:
            if k and k not in cands:
                cands.append(k)

    # Pick up to 3 encrypted GUID-0 archives to verify against
    samples = [a for a in archives if a.guid == ZERO_GUID and a.encrypted and len(a.sample_cipher) >= 16]
    if not samples or not cands:
        return None

    for k in cands:
        ok_all = True
        checked = 0
        for s in samples[:3]:
            pt = aes_ecb_decrypt(k, s.sample_cipher)
            if not is_valid_mount_point(pt):
                ok_all = False
                break
            checked += 1
        if ok_all and checked > 0:
            return k
    return None


def verify_all_archives(
    paks_dir: str,
    keychain: dict[bytes, list[bytes]],
    extra_main_candidates: Optional[list[bytes]] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> VerificationResult:
    """Verify every .pak and .utoc in paks_dir against its candidate key(s)."""
    archives = enumerate_archives(paks_dir)
    main_key = resolve_main_key(archives, keychain, extra_main_candidates)
    main_key_hex = ("0x" + main_key.hex().upper()) if main_key else ""

    res = VerificationResult(
        main_key=main_key,
        main_key_hex=main_key_hex,
        total_archives=len(archives),
    )

    # Track verified dynamic keys by FModel GUID (prefer .pak name when both .pak and .utoc share a GUID)
    dyn_by_guid: dict[str, dict[str, str]] = {}

    total = len(archives)
    for idx, arc in enumerate(archives):
        if cancel_check and cancel_check():
            break
        if arc.kind == "pak":
            res.pak_count += 1
        else:
            res.utoc_count += 1

        if not arc.encrypted or arc.index_size < 16:
            # Unencrypted archive (e.g., global.utoc ds=0, BaseTableData flags=0x8, ShaderByteCode pak enc=0)
            unenc_valid = True
            if arc.index_size >= 16 and len(arc.sample_cipher) >= 6:
                unenc_valid = is_valid_mount_point(arc.sample_cipher)

            if arc.guid == ZERO_GUID and main_key:
                res.unencrypted_count += 1
                res.main_key_archives += 1
                res.archives.append(
                    VerifiedArchive(
                        name=arc.name,
                        kind=arc.kind,
                        fmodel_guid=arc.fmodel_guid,
                        key_hex=main_key_hex,
                        status="unencrypted" if unenc_valid else "failed",
                        is_main_key=True,
                    )
                )
            elif arc.guid != ZERO_GUID:
                # Look up key if present in keychain
                cands = keychain.get(arc.guid, [])
                if cands:
                    k_hex = "0x" + cands[0].hex().upper()
                    res.unencrypted_count += 1
                    res.dynamic_archives += 1
                    res.archives.append(
                        VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, k_hex, "unencrypted", False)
                    )
                else:
                    res.unencrypted_count += 1
                    res.archives.append(
                        VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "unencrypted", False)
                    )
            else:
                res.unencrypted_count += 1
                res.archives.append(
                    VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "unencrypted", True)
                )
        else:
            # Encrypted directory index: must decrypt to a valid mount point
            if arc.guid == ZERO_GUID:
                if not main_key:
                    res.missing_archives.append(f"{arc.name} (GUID 0000... main key missing)")
                    res.archives.append(
                        VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "missing", True)
                    )
                else:
                    pt = aes_ecb_decrypt(main_key, arc.sample_cipher)
                    if is_valid_mount_point(pt):
                        res.verified_count += 1
                        res.main_key_archives += 1
                        res.archives.append(
                            VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, main_key_hex, "verified", True)
                        )
                    else:
                        res.failed_archives.append(f"{arc.name} (main key decrypt check failed)")
                        res.archives.append(
                            VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "failed", True)
                        )
            else:
                cands = keychain.get(arc.guid, [])
                if not cands:
                    res.missing_archives.append(f"{arc.name} (GUID {arc.fmodel_guid} not in keychain)")
                    res.archives.append(
                        VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "missing", False)
                    )
                else:
                    matched_key: Optional[bytes] = None
                    for cand in cands:
                        pt = aes_ecb_decrypt(cand, arc.sample_cipher)
                        if is_valid_mount_point(pt):
                            matched_key = cand
                            break
                    if matched_key is not None:
                        k_hex = "0x" + matched_key.hex().upper()
                        res.verified_count += 1
                        res.dynamic_archives += 1
                        res.archives.append(
                            VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, k_hex, "verified", False)
                        )
                        existing = dyn_by_guid.get(arc.fmodel_guid)
                        if existing is None or (arc.kind == "pak" and existing["name"].endswith(".utoc")):
                            dyn_by_guid[arc.fmodel_guid] = {
                                "guid": arc.fmodel_guid,
                                "key": k_hex,
                                "name": arc.name,
                            }
                    else:
                        res.failed_archives.append(f"{arc.name} (GUID {arc.fmodel_guid} decrypt check failed)")
                        res.archives.append(
                            VerifiedArchive(arc.name, arc.kind, arc.fmodel_guid, None, "failed", False)
                        )

        if progress_cb and (idx % 25 == 0 or idx + 1 == total):
            progress_cb(idx + 1, total)

    res.dynamic_entries = sorted(dyn_by_guid.values(), key=lambda e: (e["guid"], e["name"]))
    return res


def write_outputs(output_dir: str, result: VerificationResult, build_info: dict[str, str]) -> list[str]:
    """Write aes_endpoint.json, keys.txt, and summary.txt strictly inside output_dir."""
    os.makedirs(output_dir, exist_ok=True)
    written: list[str] = []

    endpoint_path = os.path.join(output_dir, "aes_endpoint.json")
    endpoint_payload = [
        result.main_key_hex,
        result.dynamic_entries,
    ]
    with open(endpoint_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(endpoint_payload, f, indent=1)
        f.write("\n")
    written.append(endpoint_path)

    keys_path = os.path.join(output_dir, "keys.txt")
    with open(keys_path, "w", encoding="utf-8", newline="\n") as f:
        for arc in result.archives:
            if arc.key_hex is not None and arc.status in ("verified", "unencrypted"):
                f.write(f"{arc.name} | {arc.fmodel_guid} | {arc.key_hex}\n")
    written.append(keys_path)

    summary_path = os.path.join(output_dir, "summary.txt")
    lines = [
        "Silver Key Dumper - Extraction Summary",
        "======================================",
        f"Timestamp          : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Game build         : {build_info.get('display', 'unknown')}",
        f"Version.txt        : {build_info.get('version_txt') or 'N/A'}",
        f"gamePackageVersion : {build_info.get('package_version') or 'N/A'}",
        f"Main static key    : {result.main_key_hex or 'MISSING'}",
        "",
        f"Total archives     : {result.total_archives} ({result.pak_count} .pak, {result.utoc_count} .utoc)",
        f"Verified encrypted : {result.verified_count}",
        f"Unencrypted        : {result.unencrypted_count}",
        f"Main-key archives  : {result.main_key_archives}",
        f"Dynamic-key archs  : {result.dynamic_archives}",
        f"Unique dynamic keys: {len(result.dynamic_entries)}",
        f"Missing keys       : {len(result.missing_archives)}",
        f"Failed verification: {len(result.failed_archives)}",
        "",
    ]
    if result.missing_archives:
        lines.append("Missing archives:")
        lines.extend(f"  - {m}" for m in result.missing_archives)
        lines.append("")
    if result.failed_archives:
        lines.append("Failed verification:")
        lines.extend(f"  - {m}" for m in result.failed_archives)
        lines.append("")
    if not result.missing_archives and not result.failed_archives:
        lines.append("Missing/failed archives: None (100% coverage)")

    with open(summary_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    written.append(summary_path)

    return written
