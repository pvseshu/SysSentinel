"""What takes up the space of a drive. Only looks: nothing here changes, moves or deletes anything.

The search runs in a process of its own (app.py --scan-space), so the window stays smooth and all its memory is given back at the
end. It keeps every file and folder above a certain size, and adds the rest up as "Smaller items".
"""
from __future__ import annotations

import heapq
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from .host import MAC
from .shell import _HIDDEN, CommandError, find, run

FLAG = "--scan-space"
MB, GB = 1 << 20, 1 << 30
KINDS = "files", "os", "wsl", "docker", "vm"            # what a block is made of, and the order of the sums in a folder
FILES, OS, WSL, DOCKER, VM = range(5)
TOP = 100                                               # the largest files
DATA = "/System/Volumes/Data"                           # where a Mac keeps everything that is not macOS itself

DISKS = re.compile(r"\.(vhdx?|avhdx?|vmdk|vdi|vhdm|hds|qcow2|utm)$", re.I)
OWN = {"windows", "$recycle.bin", "system volume information", "recovery", "$windows.~bt", "$windows.~ws", "windows.old", "pagefile.sys",
       "hiberfil.sys", "swapfile.sys", "dumpstack.log.tmp", "system", "private", "cores", ".spotlight-v100", ".fseventsd",
       "macos install data"} - ({"$recycle.bin"})
ABOUT = {
    "pagefile.sys": "Virtual memory of Windows. Managed by Windows.",
    "swapfile.sys": "Virtual memory of Windows. Managed by Windows.",
    "hiberfil.sys": "The contents of the memory during hibernation and fast startup. Managed by Windows.",
    "windows": "Windows itself. Some files have two names in here and are counted twice.",
    "winsxs": "The parts Windows is built from. Many of these files have two names and are counted twice.",
    "windows.old": "The previous version of Windows. Disk Cleanup can remove it.",
    "$recycle.bin": "The Recycle Bin of every user. Empty the Recycle Bin to free this space.",
    ".trash": "The Trash. Empty it to free this space.",
    "system volume information": "Restore points and indexes. Managed by Windows.",
    "program files": "Installed programs. Remove them in the Windows settings, not by deleting folders.",
    "program files (x86)": "Installed programs. Remove them in the Windows settings, not by deleting folders.",
    "docker.raw": "Everything inside Docker: images, containers and volumes.",
}


class Node:
    """One file or folder. size is the space it takes; kind is an index of KINDS."""
    __slots__ = ("name", "size", "count", "kind", "folder", "kids")

    def __init__(self, name, size, count=1, kind=FILES, folder=False, kids=()):
        self.name, self.size, self.count, self.kind, self.folder, self.kids = name, size, count, kind, folder, kids

    def pack(self):
        return [self.name, self.size, self.count, self.kind, int(self.folder), [k.pack() for k in self.kids]]

    @classmethod
    def unpack(cls, raw):
        name, size, count, kind, folder, kids = raw
        return cls(sys.intern(name), size, count, kind, bool(folder), tuple(cls.unpack(k) for k in kids))


# Small folders with personal data. Looking into them makes macOS ask for the calendar or the contacts, so nobody does.
PRIVATE = re.compile(r"/Users/[^/]+/Library/(Calendars|Reminders|Application Support/AddressBook|"
                     r"Group Containers/group\.com\.apple\.(calendar|reminders|contacts|addressbook)[^/]*)$", re.I)


class _Dir:
    """A folder that is still being read."""
    __slots__ = ("name", "path", "parent", "waiting", "sums", "count", "kids", "kind")

    def __init__(self, name, path, parent, kind):
        self.name, self.path, self.parent, self.kind = name, path, parent, kind
        self.waiting, self.sums, self.count, self.kids = 1, [0] * len(KINDS), 0, []


def _clean(name):
    """A name that can be shown and sent: Windows allows half characters in names."""
    return name.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _real_size(path, size):
    """The space a compressed or sparse file really takes."""
    import ctypes as C
    k = C.WinDLL("kernel32", use_last_error=True)
    k.GetCompressedFileSizeW.argtypes, k.GetCompressedFileSizeW.restype = [C.c_wchar_p, C.POINTER(C.c_uint32)], C.c_uint32
    high = C.c_uint32(0)
    C.set_last_error(0)
    low = k.GetCompressedFileSizeW(path, C.byref(high))
    return size if low == 0xFFFFFFFF and C.get_last_error() else (high.value << 32) + low


class Scanner:
    """Reads a folder with everything below it, in several threads."""

    def __init__(self, root, floor=16 * MB, known=None, threads=0, top=True):
        self.root, self.floor, self.known = str(root), floor, known or {}
        self.threads = threads or max(2, min(8, (os.cpu_count() or 2) // 2))
        self.whole = top                                # a whole drive: its own folders belong to the system
        self.bytes = self.files = self.denied = 0
        self.largest, self.disks = [], []               # (size, path), and the files that are a whole system: [kind, label, path, size]
        self._lock, self._seen, self._n = threading.Lock(), set(), 0
        self._stop = False

    def run(self, tell=None, every=0.5):
        start = self.root if MAC or self.root.startswith("\\\\") else "\\\\?\\" + os.path.abspath(self.root)
        self._cut = len(start) - len(self.root) if not MAC else 0
        self._dev = os.lstat(start).st_dev if MAC else 0
        top = _Dir(self.root, start, None, FILES)
        self._result, self._queue = None, queue.LifoQueue()     # last in, first out: few folders are open at a time
        self._queue.put(top)
        self._done = threading.Event()
        for _ in range(self.threads):
            threading.Thread(target=self._work, daemon=True).start()
        while not self._done.wait(every):
            if tell:
                tell(self.bytes, self.files)
        return self._result

    def _work(self):
        while not self._done.is_set():
            folder = self._queue.get()
            if folder is None:
                return
            self._read(folder)
            self._finish(folder)

    def _read(self, folder):
        sums, count, kids, subs, denied, small = [0] * len(KINDS), 0, [], [], 0, 0
        try:
            with os.scandir(folder.path) as entries:
                for e in entries:
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        denied += 1
                        continue
                    what = self._look(e, s)
                    if what is None:
                        continue
                    kind = OS if folder.parent is None and self.whole and e.name.lower() in OWN else folder.kind
                    if what is True:
                        subs.append(_Dir(e.name, e.path, folder, kind))
                        continue
                    count += 1
                    if what >= self.floor:
                        kind = self._disk(e, what, kind)
                        kids.append(Node(_clean(e.name), what, 1, kind))
                        with self._lock:
                            (heapq.heappush if len(self.largest) < TOP else heapq.heappushpop)(self.largest, (what, _clean(self._plain(e.path))))
                    elif what and DISKS.search(e.name):
                        kind = self._disk(e, what, kind)
                    sums[kind] += what
        except OSError:
            denied += 1
        with self._lock:
            folder.sums = [a + b for a, b in zip(folder.sums, sums)]
            folder.count += count
            folder.kids += kids
            folder.waiting += len(subs)
            self.bytes += sum(sums)
            self.files += count
            self.denied += denied
        for sub in subs:
            self._queue.put(sub)

    def _look(self, e, s):
        """True for a folder to go into, the size of a file, or None for what is not stored here: links and other drives."""
        if MAC:
            if e.is_symlink():
                return None
            if e.is_dir(follow_symlinks=False):
                return True if s.st_dev == self._dev and not PRIVATE.search(e.path) else None
            if s.st_nlink > 1:                          # one file with several names
                key = s.st_ino
                with self._lock:
                    if key in self._seen:
                        return None
                    self._seen.add(key)
            return s.st_blocks * 512
        a = s.st_file_attributes
        if a & 0x400 and s.st_reparse_tag in (0xA0000003, 0xA000000C):     # a junction or a link
            return None
        if a & 0x10:
            return True
        if a & 0x401000:                                # in the cloud, not on this drive
            return 0
        return _real_size(e.path, s.st_size) if a & 0xA00 and s.st_size else s.st_size

    def _plain(self, path):
        return path[self._cut:] if self._cut else path

    def _disk(self, e, size, kind):
        path = self._plain(e.path)
        hit = self.known.get(path.lower())
        if hit:
            found, label = hit
        elif e.name.lower() in ("docker_data.vhdx", "docker.raw"):
            found, label = DOCKER, "Docker"
        elif e.name.lower() == "ext4.vhdx":
            found, label = WSL, "Linux"
        elif DISKS.search(e.name):
            found, label = VM, e.name
        else:
            return kind
        if not hit and ("\\program files" in path.lower() or found == VM and size < 256 * MB):
            return kind                                 # a tool that belongs to a program
        with self._lock:
            self.disks.append([found, _clean(label), _clean(path), size])
        return found

    def _finish(self, folder):
        """The folder itself is read. When everything below it is, too, add it to the one above."""
        while folder:
            with self._lock:
                folder.waiting -= 1
                if folder.waiting:
                    return
            size = sum(folder.sums)
            kids = sorted(folder.kids, key=lambda k: -k.size)
            rest = size - sum(k.size for k in kids)
            if kids and rest > 0:
                kids.append(Node("", rest, folder.count - sum(k.count for k in kids), folder.kind))
            node = Node(_clean(folder.name), size, folder.count, max(range(len(KINDS)), key=folder.sums.__getitem__) if size else folder.kind,
                        True, tuple(kids))
            up = folder.parent
            if up is None:
                self._result = node
                self._done.set()
                for _ in range(self.threads):
                    self._queue.put(None)
                return
            with self._lock:
                up.sums = [a + b for a, b in zip(up.sums, folder.sums)]
                up.count += folder.count
                if size >= self.floor:
                    up.kids.append(node)
            folder = up


# ---------------------------------------------------------------- the process that searches

def main(argv):
    """app.py --scan-space <folder> <floor>: one line of JSON for the progress, the last one with the result."""
    at = argv.index(FLAG)
    root, floor = argv[at + 1], int(argv[at + 2])
    out = sys.stdout

    def say(what):
        try:
            out.write(json.dumps(what) + "\n")
            out.flush()
        except (OSError, ValueError):
            os._exit(1)                 # the window is gone
    try:
        psutil.Process().nice(10 if MAC else psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except psutil.Error:
        pass
    try:
        s = Scanner(root, floor, _linux_disks())
        tree = s.run(lambda size, files: say({"bytes": size, "files": files}))
        say({"tree": tree.pack(), "largest": sorted(s.largest, reverse=True), "disks": s.disks, "denied": s.denied, "bytes": s.bytes,
             "files": s.files})
    except Exception as e:
        say({"error": f"{type(e).__name__}: {e}"})
    out.flush()
    os._exit(0)


def _linux_disks():
    """{path: (kind, name)} of the files that hold the systems in WSL."""
    out = {}
    if MAC:
        return out
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as key:
            for n in range(winreg.QueryInfoKey(key)[0]):
                try:
                    with winreg.OpenKey(key, winreg.EnumKey(key, n)) as one:
                        name, base = winreg.QueryValueEx(one, "DistributionName")[0], winreg.QueryValueEx(one, "BasePath")[0]
                        try:
                            file = winreg.QueryValueEx(one, "VhdFileName")[0]
                        except OSError:
                            file = "ext4.vhdx"
                except OSError:
                    continue
                path = os.path.join(base.removeprefix("\\\\?\\"), file)
                out[path.lower()] = (DOCKER, "Docker") if name.startswith("docker-desktop") else (WSL, name)
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- the side of the window

class Result:
    """A finished search."""

    def __init__(self, root, raw, use):
        self.root, self.when = root, time.time()
        self.total, self.used, self.free = use
        self.tree = Node.unpack(raw["tree"])
        self.files, self.denied = raw["files"], raw["denied"]
        self.largest = [(size, path) for size, path in raw["largest"]]
        self.disks = raw["disks"]
        self.hidden = max(0, self.used - self.tree.size)
        if self.hidden > 64 * MB:
            self.tree.kids += (Node(HIDDEN, self.hidden, 0, OS),)
            self.tree.size += self.hidden


HIDDEN = "\0hidden"


class DriveInfo:
    __slots__ = ("root", "label", "total", "used", "free")

    def __init__(self, root, label, use):
        self.root, self.label, self.total, self.used, self.free = root, label, use.total, use.used, use.free


def drives():
    """The drives of this computer, without the network and discs."""
    if MAC:
        places = [(DATA if os.path.isdir(DATA) else "/", "Macintosh HD")]
        from .system_mac import fixed_letters, mount
        real = {mount(name) for name in fixed_letters()}        # without opened .dmg files
        places += [(p.mountpoint, os.path.basename(p.mountpoint)) for p in psutil.disk_partitions() if p.mountpoint in real
                   and p.mountpoint != "/" and p.fstype in ("apfs", "hfs", "exfat", "msdos", "ntfs")]
    else:
        from .system_win import fixed_letters, has_disk, mount
        places = [(mount(c), c + ":") for c in fixed_letters() if has_disk(c)]      # a cloud drive takes no space of its own
    out = []
    for root, label in places:
        try:
            out.append(DriveInfo(root, label, psutil.disk_usage(root)))
        except OSError:
            continue                    # locked, or just removed
    return out


class Search:
    """Starts the other process and passes on what it says. read() blocks, so it belongs on a thread."""

    def __init__(self, drive):
        self.drive, self._stopped = drive, False
        base = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve().parent.parent / "app.py")]
        floor = int(max(8 * MB, min(64 * MB, drive.used / 40000)))
        self.process = subprocess.Popen([*base, FLAG, drive.root, str(floor)], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=_HIDDEN, text=True, encoding="utf-8")

    def read(self, progress):
        """A Result, or None if it was stopped. Raises RuntimeError if it failed."""
        last = {}
        for line in self.process.stdout:
            last = json.loads(line)
            if "tree" in last or "error" in last:
                break
            progress(last["bytes"], last["files"])
        self.process.stdout.close()
        self.process.wait()
        if self._stopped:
            return None
        if "tree" not in last:
            raise RuntimeError(last.get("error", "The scan ended unexpectedly."))
        d = self.drive
        return Result(d.root, last, (d.total, d.used, d.free))

    def stop(self):
        self._stopped = True
        try:
            self.process.kill()
        except OSError:
            pass


def about(name):
    """What a well-known item is, or an empty text."""
    if name == HIDDEN:
        return "In use, but not visible to this account: " + ("macOS itself, snapshots and protected folders." if MAC
                                                              else "restore points, protected folders and the file system itself.")
    return ABOUT.get(name.lower(), "")


def shown_path(path):
    """A path as people know it: a Mac keeps the files of the user in a hidden place."""
    return (path[len(DATA):] or "/") if MAC and path.startswith(DATA) else path


def reveal(path):
    """Shows a file or folder in File Explorer or the Finder."""
    if not os.path.lexists(path):
        return False
    if MAC:
        subprocess.Popen(["open", "-R", shown_path(path)])
    elif os.path.ismount(path):
        os.startfile(path)
    else:
        subprocess.Popen(f'explorer.exe /select,"{path}"')      # no shell, and a path cannot contain a quote
    return True


# ---------------------------------------------------------------- inside Linux and Docker

def linux_used(name):
    """Bytes in use inside a Linux system that is running. None if it does not say."""
    try:
        line = run(["wsl.exe", "-d", name, "--exec", "df", "-B1", "/"], timeout=15).splitlines()[-1].split()
        return int(line[2])
    except (CommandError, IndexError, ValueError):
        return None


def _bytes(text):
    m = re.match(r"([\d.]+)\s*([kKMGT]?)B", text)
    return int(float(m[1]) * 1000 ** " kMGT".index(m[2].replace("K", "k") or " ")) if m else 0


def docker_parts():
    """[(name, bytes, bytes that are not in use)] from Docker itself. Can take minutes on a busy computer."""
    if not find("docker"):
        return []
    try:
        text = run(["docker", "system", "df", "--format", "{{json .}}"], timeout=180)
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        names = {"Images": "Images", "Containers": "Containers", "Local Volumes": "Volumes", "Build Cache": "Build cache"}
        return [(names.get(r["Type"], r["Type"]), _bytes(r["Size"]), _bytes(r["Reclaimable"])) for r in rows]
    except (CommandError, ValueError, KeyError):
        return []
