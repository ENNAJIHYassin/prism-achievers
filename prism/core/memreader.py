# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only access to another process's memory, on Windows and Linux.

Linux covers native games and Windows games running through Proton/Wine
(Steam Deck, Steam Machine, desktop Linux). Nothing here ever writes to the game.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

TYPES = {
    "u8": ("<B", 1), "i8": ("<b", 1),
    "u16": ("<H", 2), "i16": ("<h", 2),
    "u32": ("<I", 4), "i32": ("<i", 4),
    "u64": ("<Q", 8), "i64": ("<q", 8),
    "f32": ("<f", 4), "f64": ("<d", 8),
}


class ProcessGone(Exception):
    """The game closed or memory can no longer be read."""


def find_process(names: list[str]) -> int | None:
    names_l = [n.lower() for n in names]
    if sys.platform == "win32":
        return _win_find_process(names_l)
    return _linux_find_process(names_l)


def process_names() -> list[str]:
    """The executable names of every running process, lowercased (for the cheat-tool check)."""
    if sys.platform == "win32":
        return _win_process_names()
    if sys.platform == "darwin":
        import subprocess
        try:
            out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return [Path(line.strip()).name.lower() for line in out.splitlines() if line.strip()]
    names = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                names.append((entry / "comm").read_text(errors="replace").strip().lower())
                first = (entry / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
                if first:                                   # Wine/Proton programs: C:\...\name.exe
                    names.append(Path(first.replace("\\", "/")).name.lower())
            except OSError:
                pass
    return names


def descendants(pid: int) -> list[int]:
    """All child processes of pid, breadth-first (children, then grandchildren...)."""
    parent_of = _win_parents() if sys.platform == "win32" else _linux_parents()
    children: dict[int, list[int]] = {}
    for child, parent in parent_of.items():
        if child != parent:
            children.setdefault(parent, []).append(child)
    out, queue, seen = [], [pid], {pid}
    while queue:
        for c in sorted(children.get(queue.pop(0), [])):
            if c not in seen:
                seen.add(c)
                out.append(c)
                queue.append(c)
    return out


def _linux_parents() -> dict[int, int]:
    parents = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                parents[int(entry.name)] = int(fields[1])
            except (OSError, IndexError, ValueError):
                pass
    return parents


def _win_parents() -> dict[int, int]:
    parents = {}
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return parents
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return parents


def process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            return bool(_k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == STILL_ACTIVE
        finally:
            _k32.CloseHandle(h)
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
        return state != "Z"
    except OSError:
        return False


def process_started(pid: int) -> int | None:
    """When a process started, in the system's own units: with its number, it tells one run of a game from the
    next. None if it can't be told."""
    if sys.platform == "win32":
        h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return None
        try:
            times = [wintypes.FILETIME() for _ in range(4)]          # created, exited, kernel, user
            if not _k32.GetProcessTimes(h, *(ctypes.byref(t) for t in times)):
                return None
            return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
        finally:
            _k32.CloseHandle(h)
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def open_process(pid: int, pointer_size: int, for_scanning: bool = False):
    """for_scanning adds the right to list memory regions (used only by the hunt tool)."""
    if sys.platform == "win32":
        return WindowsProcess(pid, pointer_size, for_scanning)
    return LinuxProcess(pid, pointer_size)


class BaseProcess:
    def __init__(self, pid: int, pointer_size: int):
        self.pid = pid
        self.pointer_size = pointer_size
        self._module_cache: dict[str, int] = {}

    def read(self, address: int, size: int) -> bytes:  # pragma: no cover - overridden
        raise NotImplementedError

    def module_base(self, name: str) -> int | None:
        key = name.lower()
        if key not in self._module_cache:
            base = self._find_module(key)
            if base is None:
                return None
            self._module_cache[key] = base
        return self._module_cache[key]

    def _find_module(self, name_lower: str) -> int | None:  # pragma: no cover
        raise NotImplementedError

    def regions(self) -> list[tuple[int, int]]:  # pragma: no cover - overridden
        """Committed, readable AND writable memory as (start, size): where game state lives."""
        raise NotImplementedError

    def modules(self) -> list[tuple[str, int, int]]:  # pragma: no cover - overridden
        """Loaded executables/libraries as (name, base, size): the 'static' anchors for pointer paths."""
        raise NotImplementedError

    def read_pointer(self, address: int) -> int:
        fmt = "<I" if self.pointer_size == 4 else "<Q"
        return struct.unpack(fmt, self.read(address, self.pointer_size))[0]

    def read_value(self, address: int, type_name: str):
        fmt, size = TYPES[type_name]
        return struct.unpack(fmt, self.read(address, size))[0]

    def resolve(self, base: int, offsets: list[int]) -> int | None:
        """base + offsets[0] -> deref -> + offsets[1] -> deref ... -> final address.

        Same convention as Cheat Engine pointer paths: the last offset is added
        without dereferencing, giving the address of the value itself.
        """
        addr = base + offsets[0]
        for off in offsets[1:]:
            ptr = self.read_pointer(addr)
            if ptr == 0:
                return None  # chain not set up yet (e.g. still on the title screen)
            addr = ptr + off
        return addr

    def module_path(self, name: str) -> str | None:
        """Full path of a loaded module's file (e.g. the game's .exe), or None."""
        self.modules()
        return getattr(self, "_module_paths", {}).get(name.lower())

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------
# Linux (native and Proton/Wine)
# --------------------------------------------------------------------------

def _linux_find_process(names_l: list[str]) -> int | None:
    best = None
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(errors="replace").strip().lower()
            cmdline = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        args = [a.decode(errors="replace").lower() for a in cmdline if a]
        exe_names = {comm} | {Path(a.replace("\\", "/")).name for a in args[:2]}
        if any(n in exe_names or n[:15] == comm for n in names_l):
            pid = int(entry.name)
            best = pid if best is None else max(best, pid)  # newest instance
    return best


class LinuxProcess(BaseProcess):
    def __init__(self, pid: int, pointer_size: int):
        super().__init__(pid, pointer_size)
        try:
            self._fd = os.open(f"/proc/{pid}/mem", os.O_RDONLY)
        except PermissionError as e:
            raise PermissionError(_linux_permission_hint()) from e

    def read(self, address: int, size: int) -> bytes:
        try:
            data = os.pread(self._fd, size, address)
        except OSError as e:
            if not process_alive(self.pid):
                raise ProcessGone() from e
            raise
        if len(data) != size:
            if not process_alive(self.pid):
                raise ProcessGone()
            raise OSError(f"short read at {address:#x}")
        return data

    def _find_module(self, name_lower: str) -> int | None:
        lowest = None
        try:
            with open(f"/proc/{self.pid}/maps", encoding="utf-8", errors="replace") as f:
                for line in f:
                    parts = line.split(maxsplit=5)
                    if len(parts) < 6:
                        continue
                    path = parts[5].strip()
                    if Path(path.replace("\\", "/")).name.lower() != name_lower:
                        continue
                    start = int(parts[0].split("-")[0], 16)
                    lowest = start if lowest is None else min(lowest, start)
        except OSError as e:
            raise ProcessGone() from e
        return lowest

    def _maps(self):
        try:
            with open(f"/proc/{self.pid}/maps", encoding="utf-8", errors="replace") as f:
                for line in f:
                    parts = line.split(maxsplit=5)
                    if len(parts) < 5:
                        continue
                    lo, hi = (int(x, 16) for x in parts[0].split("-"))
                    yield lo, hi, parts[1], (parts[5].strip() if len(parts) > 5 else "")
        except OSError as e:
            raise ProcessGone() from e

    def regions(self) -> list[tuple[int, int]]:
        out = []
        for lo, hi, perms, path in self._maps():
            if perms[:2] == "rw" and path not in ("[vvar]", "[vsyscall]", "[vvar_vclock]"):
                out.append((lo, hi - lo))
        return out

    def modules(self) -> list[tuple[str, int, int]]:
        spans: dict[str, list[int]] = {}
        for lo, hi, _perms, path in self._maps():
            if not path or path.startswith("["):
                continue
            name = Path(path.replace("\\", "/")).name
            self._module_paths = getattr(self, "_module_paths", {})
            self._module_paths.setdefault(name.lower(), path)
            span = spans.setdefault(name, [lo, hi])
            span[0], span[1] = min(span[0], lo), max(span[1], hi)
        out = []
        for n, (lo, hi) in spans.items():
            if n.lower().endswith((".exe", ".dll")):
                hi = max(hi, lo + self._pe_image_size(lo))
            out.append((n, lo, hi - lo))
        return out

    def _pe_image_size(self, base: int) -> int:
        """Wine and Proton map only a PE file's header from the file itself; its sections sit
        in anonymous mappings right after it, so /proc/pid/maps alone shows a 4 KB module and a
        signature scan of it finds nothing. The header's SizeOfImage gives the real span."""
        try:
            head = self.read(base, 0x40)
            if head[:2] != b"MZ":
                return 0
            pe = base + int.from_bytes(head[0x3C:0x40], "little")
            nt = self.read(pe, 24 + 60)
            if nt[:4] != b"PE\0\0":
                return 0
            size = int.from_bytes(nt[24 + 56:24 + 60], "little")
            return size if 0 < size < 1 << 31 else 0
        except (OSError, ProcessGone):
            return 0

    def close(self) -> None:
        try:
            os.close(self._fd)
        except OSError:
            pass


def _linux_permission_hint() -> str:
    scope = "unknown"
    try:
        scope = Path("/proc/sys/kernel/yama/ptrace_scope").read_text().strip()
    except OSError:
        pass
    return (
        "Linux blocked reading the game's memory (ptrace_scope=%s). "
        "Start the game through the tracker instead: in Steam, set the game's launch options to\n"
        "    python3 /path/to/prism-achievers/prism/__main__.py tracker launch <game> -- %%command%%\n"
        "so the tracker is the game's parent and is allowed to read it." % scope
    )


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_VM_READ = 0x0010
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TH32CS_SNAPPROCESS = 0x00000002
    TH32CS_SNAPMODULE = 0x00000008
    TH32CS_SNAPMODULE32 = 0x00000010
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    STILL_ACTIVE = 259

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("GlblcntUsage", wintypes.DWORD),
                    ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
                    ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE),
                    ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260)]

    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _k32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    _k32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    PROCESS_QUERY_INFORMATION = 0x0400
    MEM_COMMIT = 0x1000
    PAGE_GUARD = 0x100
    PAGE_NOACCESS = 0x01
    WRITABLE = {0x04, 0x08, 0x40, 0x80}  # READWRITE, WRITECOPY, EXECUTE_READWRITE, EXECUTE_WRITECOPY

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [("BaseAddress", ctypes.c_ulonglong), ("AllocationBase", ctypes.c_ulonglong),
                        ("AllocationProtect", wintypes.DWORD), ("_align1", wintypes.DWORD),
                        ("RegionSize", ctypes.c_ulonglong), ("State", wintypes.DWORD),
                        ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD), ("_align2", wintypes.DWORD)]
    else:
        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [("BaseAddress", wintypes.DWORD), ("AllocationBase", wintypes.DWORD),
                        ("AllocationProtect", wintypes.DWORD), ("RegionSize", wintypes.DWORD),
                        ("State", wintypes.DWORD), ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD)]

    _k32.VirtualQueryEx.restype = ctypes.c_size_t
    _k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                    ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t]


def _win_find_process(names_l: list[str]) -> int | None:
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return None
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() in names_l:
                return entry.th32ProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return None


def _win_process_names() -> list[str]:
    names = []
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        return names
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.append(entry.szExeFile.lower())
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return names


class WindowsProcess(BaseProcess):
    def __init__(self, pid: int, pointer_size: int, for_scanning: bool = False):
        super().__init__(pid, pointer_size)
        # Read-only rights: no write or code-injection access is ever requested.
        rights = PROCESS_VM_READ | (PROCESS_QUERY_INFORMATION if for_scanning else PROCESS_QUERY_LIMITED_INFORMATION)
        self._h = _k32.OpenProcess(rights, False, pid)
        if not self._h:
            err = ctypes.get_last_error()
            if err == 5:     # access denied: the game runs with administrator rights, we don't
                raise PermissionError(
                    f"Could not read the game (process {pid}): it is running as administrator. Start it "
                    "normally: untick 'Run this program as an administrator' in the game .exe's "
                    "Properties > Compatibility.")
            raise PermissionError(f"Could not open process {pid} (error {err}). "
                                  "Run the tracker as the same user as the game.")

    def _alive(self) -> bool:
        code = wintypes.DWORD()
        return bool(_k32.GetExitCodeProcess(self._h, ctypes.byref(code))) and code.value == STILL_ACTIVE

    def read(self, address: int, size: int) -> bytes:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not _k32.ReadProcessMemory(self._h, ctypes.c_void_p(address), buf, size, ctypes.byref(got)) \
                or got.value != size:
            if not self._alive():
                raise ProcessGone()
            raise OSError(f"could not read {size} bytes at {address:#x}")
        return buf.raw

    def _find_module(self, name_lower: str) -> int | None:
        for name, base, _size in self.modules():
            if name.lower() == name_lower:
                return base
        return None

    def modules(self) -> list[tuple[str, int, int]]:
        snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid)
        if snap == INVALID_HANDLE_VALUE:
            if not self._alive():
                raise ProcessGone()
            return []
        out = []
        try:
            entry = MODULEENTRY32W()
            entry.dwSize = ctypes.sizeof(MODULEENTRY32W)
            ok = _k32.Module32FirstW(snap, ctypes.byref(entry))
            while ok:
                out.append((entry.szModule, entry.modBaseAddr or 0, entry.modBaseSize))
                self._module_paths = getattr(self, "_module_paths", {})
                self._module_paths.setdefault(entry.szModule.lower(), entry.szExePath)
                ok = _k32.Module32NextW(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        return out

    def regions(self) -> list[tuple[int, int]]:
        out, addr = [], 0
        mbi = MEMORY_BASIC_INFORMATION()
        limit = 0xFFFFFFFF if self.pointer_size == 4 else 0x7FFFFFFFFFFF
        while addr < limit:
            if not _k32.VirtualQueryEx(self._h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            base, size = int(mbi.BaseAddress), int(mbi.RegionSize)
            if size == 0:
                break
            prot = mbi.Protect
            if (mbi.State == MEM_COMMIT and not prot & PAGE_GUARD and prot != PAGE_NOACCESS
                    and (prot & 0xFF) in WRITABLE):
                out.append((base, size))
            addr = base + size
        if not out and not self._alive():
            raise ProcessGone()
        return out

    def close(self) -> None:
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None
