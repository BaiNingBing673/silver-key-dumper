"""Read-only Windows process memory helpers using ctypes (OpenProcess + VirtualQueryEx + ReadProcessMemory)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import struct
import subprocess
import sys
from typing import Callable, Optional

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
TH32CS_SNAPPROCESS = 0x00000002
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
READABLE_PROTECTS = frozenset((0x02, 0x04, 0x08, 0x20, 0x40, 0x80))
PAGE_SIZE = 0x1000
MAX_USER_ADDR = 0x7FFFFFFFFFFF

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.CloseHandle.restype = wt.BOOL
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.ReadProcessMemory.restype = wt.BOOL
k32.ReadProcessMemory.argtypes = [
    wt.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [
    wt.HANDLE,
    ctypes.c_void_p,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION),
    ctypes.c_size_t,
]
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.Process32FirstW.restype = wt.BOOL
k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.Process32NextW.restype = wt.BOOL
k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.QueryFullProcessImageNameW.restype = wt.BOOL
k32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]

shell32.IsUserAnAdmin.restype = wt.BOOL
shell32.IsUserAnAdmin.argtypes = []
shell32.ShellExecuteW.restype = wt.HINSTANCE
shell32.ShellExecuteW.argtypes = [
    wt.HWND,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.LPCWSTR,
    ctypes.c_int,
]


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """Trigger UAC elevation for the current executable or Python script."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        exe = sys.executable
        script = os.path.abspath(sys.argv[0])
        params = subprocess.list2cmdline([script] + sys.argv[1:])
    rc = shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
    return int(rc) > 32


def find_processes(target_exe: str = "SilverPalaceClient-Win64-Shipping.exe") -> list[tuple[int, str]]:
    """Return list of (pid, exe_name) matching target_exe (case-insensitive)."""
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (None, wt.HANDLE(-1).value, -1):
        return []
    matches: list[tuple[int, str]] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not k32.Process32FirstW(snap, ctypes.byref(pe)):
            return matches
        target_low = target_exe.lower()
        while True:
            name = pe.szExeFile
            if name.lower() == target_low:
                matches.append((int(pe.th32ProcessID), name))
            if not k32.Process32NextW(snap, ctypes.byref(pe)):
                break
    finally:
        k32.CloseHandle(snap)
    return matches


def get_process_exe_path(pid: int) -> Optional[str]:
    """Return full executable path for `pid` using PROCESS_QUERY_LIMITED_INFORMATION."""
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        k32.CloseHandle(h)


def resolve_game_dir_from_exe(exe_path: str) -> Optional[str]:
    """Walk up from SilverPalaceClient-Win64-Shipping.exe to the game install root."""
    if not exe_path:
        return None
    cur = os.path.dirname(os.path.abspath(exe_path))
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "SilverPalace", "Content", "Paks")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _is_readable_mbi(mbi: MEMORY_BASIC_INFORMATION) -> bool:
    return (
        mbi.State == MEM_COMMIT
        and (mbi.Protect & 0xFF) in READABLE_PROTECTS
        and not (mbi.Protect & PAGE_GUARD)
    )


def _looks_like_key_bytes(key: bytes) -> bool:
    """Heuristic for an AES-256 key inside the 56-byte keychain slot."""
    if len(key) != 32 or key == b"\x00" * 32:
        return False
    # AES-256 random key material has high byte diversity and very few zero/FF bytes
    if key.count(0) > 6 or key.count(0xFF) > 6:
        return False
    return len(set(key)) >= 16


class ProcessReader:
    """Read-only handle wrapper (PROCESS_VM_READ | PROCESS_QUERY_INFORMATION)."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.handle: Optional[int] = None
        self._page_cache: dict[int, Optional[bytes]] = {}

    def open(self) -> None:
        h = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, self.pid)
        if not h:
            err = ctypes.get_last_error()
            raise OSError(err, f"OpenProcess(PROCESS_VM_READ) failed for PID {self.pid} (WinError {err})")
        self.handle = h

    def close(self) -> None:
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None
        self._page_cache.clear()

    def __enter__(self) -> "ProcessReader":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def read_page(self, page_addr: int) -> Optional[bytes]:
        if not self.handle:
            return None
        aligned = page_addr & ~(PAGE_SIZE - 1)
        if aligned in self._page_cache:
            return self._page_cache[aligned]
        buf = ctypes.create_string_buffer(PAGE_SIZE)
        got = ctypes.c_size_t(0)
        ok = k32.ReadProcessMemory(self.handle, ctypes.c_void_p(aligned), buf, PAGE_SIZE, ctypes.byref(got))
        data = buf.raw[: got.value] if ok and got.value == PAGE_SIZE else None
        if len(self._page_cache) > 4096:
            self._page_cache.clear()
        self._page_cache[aligned] = data
        return data

    def read_exact_cached(self, addr: int, size: int) -> Optional[bytes]:
        """Read `size` bytes via 4 KB cached page reads; returns None if any covered page is unreadable."""
        if size <= 0:
            return b""
        start_page = addr & ~(PAGE_SIZE - 1)
        end_addr = addr + size
        out = bytearray()
        cur = start_page
        while cur < end_addr:
            page = self.read_page(cur)
            if page is None:
                return None
            out += page
            cur += PAGE_SIZE
        off = addr - start_page
        return bytes(out[off : off + size])

    def read_pages_4k(self, addr: int, size: int) -> tuple[bytes, int, int]:
        """Dump `size` bytes starting at `addr` page-by-page (4 KB), zero-filling unreadable pages."""
        start_page = addr & ~(PAGE_SIZE - 1)
        end_addr = addr + size
        out = bytearray()
        ok_pages = 0
        fail_pages = 0
        cur = start_page
        while cur < end_addr:
            buf = ctypes.create_string_buffer(PAGE_SIZE)
            got = ctypes.c_size_t(0)
            if self.handle and k32.ReadProcessMemory(
                self.handle, ctypes.c_void_p(cur), buf, PAGE_SIZE, ctypes.byref(got)
            ) and got.value == PAGE_SIZE:
                out += buf.raw
                ok_pages += 1
            else:
                out += b"\x00" * PAGE_SIZE
                fail_pages += 1
            cur += PAGE_SIZE
        off = addr - start_page
        return bytes(out[off : off + size]), ok_pages, fail_pages

    def _read_chunk_resilient(self, addr: int, size: int) -> bytes:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if self.handle and k32.ReadProcessMemory(
            self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)
        ) and got.value > 0:
            return buf.raw[: got.value]
        data, _, _ = self.read_pages_4k(addr, size)
        return data

    def iter_readable_regions(self) -> list[tuple[int, int]]:
        if not self.handle:
            return []
        regions: list[tuple[int, int]] = []
        addr = 0x10000
        mbi = MEMORY_BASIC_INFORMATION()
        while addr < MAX_USER_ADDR:
            if not k32.VirtualQueryEx(self.handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            rsize = int(mbi.RegionSize)
            if rsize <= 0:
                break
            if _is_readable_mbi(mbi):
                regions.append((addr, rsize))
            addr += rsize
        return regions

    def find_needle(
        self,
        needle: bytes,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        max_hits: int = 32,
    ) -> list[int]:
        """Search all readable committed memory for `needle`, returning matching virtual addresses."""
        regions = self.iter_readable_regions()
        total = sum(sz for _, sz in regions)
        scanned = 0
        hits: list[int] = []
        chunk_sz = 8 << 20
        overlap = max(0, len(needle) - 1)

        for base, rsize in regions:
            off = 0
            while off < rsize:
                if cancel_check and cancel_check():
                    return hits
                n = min(chunk_sz, rsize - off)
                data = self._read_chunk_resilient(base + off, n)
                if data:
                    idx = data.find(needle)
                    while idx >= 0:
                        hits.append(base + off + idx)
                        if len(hits) >= max_hits:
                            return hits
                        idx = data.find(needle, idx + 1)
                step = (n - overlap) if (n == chunk_sz and off + n < rsize and overlap > 0) else n
                scanned += step
                off += step
                if progress_cb:
                    progress_cb(scanned, total)
        return hits

    def _is_valid_slot(self, entry_addr: int) -> bool:
        slot = self.read_exact_cached(entry_addr, 56)
        if slot is None:
            return False
        return _looks_like_key_bytes(slot[16:48])

    def _score_candidate_key_addr(self, key_addr: int, ref_guid: bytes) -> int:
        entry_addr = key_addr - 16
        slot = self.read_exact_cached(entry_addr, 56)
        if slot is None:
            return -1
        score = 0
        if ref_guid and slot[0:16] == ref_guid:
            score += 100
        # Count valid neighboring entries on 56-byte grid
        for delta in range(-8, 9):
            if delta == 0:
                continue
            if self._is_valid_slot(entry_addr + delta * 56):
                score += 1
        return score

    def locate_and_dump_keychain(
        self,
        hit_addr: int,
        found_key: bytes,
        ref_guid: bytes,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        log_cb: Optional[Callable[[str], None]] = None,
    ) -> tuple[int, bytes, int, int]:
        """
        Locate the 56-byte [FGuid 16][FAesKey 32][hash 8] table containing `found_key`,
        walk backward/forward on the 56-byte grid, and dump >= 64 KB page-by-page.
        Returns (table_start_addr, raw_dump, ok_pages, fail_pages).
        """
        chosen_entry_addr: Optional[int] = None

        # Fast path: check keybf's hit_addr directly before doing a second full-RAM scan
        direct_mem = self.read_exact_cached(hit_addr - 16, 56)
        if direct_mem is not None and direct_mem[16:48] == found_key:
            score = self._score_candidate_key_addr(hit_addr, ref_guid)
            if score >= 100 or score >= 3:
                chosen_entry_addr = hit_addr - 16
                if log_cb:
                    log_cb(f"Keychain hit confirmed directly at 0x{chosen_entry_addr:x} (score={score})")

        if chosen_entry_addr is None:
            if log_cb:
                log_cb("Direct hit was not inside the 56-byte table; scanning RAM for key needle...")
            # Prefer searching for ref_guid + found_key if ref_guid is known
            hits: list[int] = []
            if ref_guid:
                guid_key_hits = self.find_needle(
                    ref_guid + found_key, progress_cb=progress_cb, cancel_check=cancel_check, max_hits=16
                )
                hits = [h + 16 for h in guid_key_hits]
            if not hits and not (cancel_check and cancel_check()):
                hits = self.find_needle(found_key, progress_cb=progress_cb, cancel_check=cancel_check, max_hits=32)

            if not hits:
                raise RuntimeError("Found key in AES-NI scan, but could not re-locate it in process memory.")

            best_score = -1
            for h in hits:
                sc = self._score_candidate_key_addr(h, ref_guid)
                if sc > best_score:
                    best_score = sc
                    chosen_entry_addr = h - 16
            if log_cb and chosen_entry_addr is not None:
                log_cb(f"Selected keychain anchor at 0x{chosen_entry_addr:x} (score={best_score}, candidates={len(hits)})")

        assert chosen_entry_addr is not None

        # Walk backward on the 56-byte grid (tolerate up to 4 sparse/free slots)
        earliest_valid = chosen_entry_addr
        empty_run = 0
        for step in range(1, 4096):
            cand = chosen_entry_addr - step * 56
            if cand < 0x10000:
                break
            slot = self.read_exact_cached(cand, 56)
            if slot is None:
                break
            if _looks_like_key_bytes(slot[16:48]):
                earliest_valid = cand
                empty_run = 0
            else:
                empty_run += 1
                if empty_run > 4:
                    break

        # Walk forward from earliest_valid to measure table extent (minimum 64 KB)
        last_valid = chosen_entry_addr
        empty_run = 0
        max_forward_slots = 9200  # ~515 KB upper bound
        for step in range(1, max_forward_slots):
            cand = earliest_valid + step * 56
            slot = self.read_exact_cached(cand, 56)
            if slot is None:
                break
            if _looks_like_key_bytes(slot[16:48]):
                last_valid = cand
                empty_run = 0
            else:
                empty_run += 1
                if empty_run > 32 and (cand - earliest_valid) >= 0x10000:
                    break

        span = (last_valid - earliest_valid) + 56 * 16
        dump_size = max(0x10000, ((span + PAGE_SIZE - 1) // PAGE_SIZE) * PAGE_SIZE)
        dump_size = min(dump_size, 0x80000)

        data, ok_pages, fail_pages = self.read_pages_4k(earliest_valid, dump_size)
        return earliest_valid, data, ok_pages, fail_pages
