"""Virtual machines: VMware, VirtualBox and Hyper-V on Windows; VMware Fusion, VirtualBox and Parallels on a Mac.

VMware and VirtualBox keep their machines in plain files, and a running machine is an ordinary process that names its file
or its id. Reading both costs almost nothing, so their own (slow) tools are only used to act. Hyper-V and Parallels have to
be asked. WSL and Docker use a virtual machine too, but they have their own screens.
"""
from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import psutil

from . import native
from .host import MAC
from .model import Item
from .shell import CommandError, find, run
from .windows import NCPU

MB = 1 << 20
HOSTS = re.compile(r"(vmware-vmx.*|virtualboxvm|vboxheadless|virtualbox|prl_vm_app)(\.exe)?", re.I)
WORDS = {"running": "Running", "paused": "Paused", "saved": "Saved", "stopped": "Off"}


class VmSnapshot:
    def __init__(self):
        self.ts = time.time()
        self.installed = False
        self.items = []
        self.pids = set()           # processes that are the machines, so nothing is counted twice
        self.mem = 0
        self.cpu = 0.0
        self.message = ""


def _program(*places):
    return next((str(p) for p in places if p and Path(p).exists()), None)


def _folders(*names):
    return [Path(os.environ[n]) for n in names if os.environ.get(n)]


def vmware_paths():
    """(vmrun, its name for this edition, files that list the machines)"""
    if MAC:
        app, home = Path("/Applications/VMware Fusion.app/Contents"), Path.home() / "Library/Application Support/VMware Fusion"
        return _program(app / "Library/vmrun", app / "Public/vmrun"), "fusion", [home / "vmInventory"]
    folders = [f / "VMware" / n for f in _folders("ProgramFiles(x86)", "ProgramFiles") for n in ("VMware Workstation", "VMware Player", "VMware VIX")]
    edition = "ws" if any((f / "vmware.exe").exists() for f in folders) else "player"
    lists = [f / "VMware" / n for f in _folders("APPDATA") for n in ("inventory.vmls", "preferences.ini")]
    return _program(*(f / "vmrun.exe" for f in folders)), edition, lists


def vbox_paths():
    """(VBoxManage, VirtualBox.xml)"""
    home = os.environ.get("VBOX_USER_HOME") or (Path.home() / ("Library/VirtualBox" if MAC else ".VirtualBox"))
    if MAC:
        tool = _program("/Applications/VirtualBox.app/Contents/MacOS/VBoxManage", "/usr/local/bin/VBoxManage")
    else:
        tool = _program(*(f / "VBoxManage.exe" for f in _folders("VBOX_MSI_INSTALL_PATH")),
                        *(f / "Oracle/VirtualBox/VBoxManage.exe" for f in _folders("ProgramFiles")))
    return tool, Path(home) / "VirtualBox.xml"


# ---------------------------------------------------------------- files

def _read(path):
    return Path(path).read_text("utf-8", "replace")


def vmware_list(text):
    """The machine files named in inventory.vmls, vmInventory or preferences.ini."""
    return list(dict.fromkeys(re.findall(r'^\S+\.(?:config|filename)\s*=\s*"([^"]+\.vmx)"', text, re.M | re.I)))


def vmware_machine(text, path):
    """Facts from one .vmx file."""
    v = {k.lower(): x for k, x in re.findall(r'^\s*(\S+)\s*=\s*"([^"]*)"', text, re.M)}
    number = lambda key, other: int(v[key]) if v.get(key, "").isdigit() else other      # noqa: E731
    return {"id": path, "name": v.get("displayname") or Path(path).stem, "memory": number("memsize", 0) * MB, "cores": number("numvcpus", 1),
            "os": v.get("guestos", ""), "state": "saved" if v.get("checkpoint.vmstate") else "stopped"}


def _tag(e):
    return e.tag.rsplit("}", 1)[-1]


def vbox_list(text):
    """[(uuid, file)] from VirtualBox.xml. The file may be relative to the folder of VirtualBox.xml."""
    return [(e.get("uuid", "").strip("{}").lower(), e.get("src", "")) for e in ET.fromstring(text).iter() if _tag(e) == "MachineEntry"]


def vbox_machine(text):
    """Facts from one .vbox file. Snapshots inside it repeat the hardware, so only the machine's own is read."""
    m = next(e for e in ET.fromstring(text).iter() if _tag(e) == "Machine")
    hw = next((e for e in m if _tag(e) == "Hardware"), None)
    parts = {_tag(e): e for e in hw} if hw is not None else {}
    cpu, mem = parts.get("CPU"), parts.get("Memory")
    return {"id": m.get("uuid", "").strip("{}").lower(), "name": m.get("name", "?"), "os": m.get("OSType", ""),
            "memory": int(mem.get("RAMSize", 0)) * MB if mem is not None else 0, "cores": int(cpu.get("count", 1)) if cpu is not None else 1,
            "state": "saved" if m.get("stateFile") else "stopped"}


def parse_hyperv(text):
    """Facts from Get-VM as JSON. One machine is an object, several are a list, none is nothing."""
    data = json.loads(text) if text.strip() else []
    states = {"running": "running", "paused": "paused", "saved": "saved", "off": "stopped"}
    return [{"id": d["Id"], "name": d["Name"], "state": states.get(str(d["State"]).lower(), "stopped"), "word": str(d["State"]),
             "memory": int(d.get("Startup") or 0), "used": int(d.get("Assigned") or 0), "cpu": float(d.get("Cpu") or 0),
             "cores": int(d.get("Cores") or 1), "os": "", "up": float(d.get("Up") or 0)} for d in (data if isinstance(data, list) else [data])]


def parse_parallels(text):
    """Facts from prlctl list -a --json"""
    states = {"running": "running", "paused": "paused", "suspended": "saved", "stopped": "stopped"}
    return [{"id": d["uuid"].strip("{}"), "name": d.get("name", "?"), "state": states.get(d.get("status"), "stopped"), "os": "", "memory": 0,
             "cores": 0} for d in json.loads(text or "[]")]


_GET_VM = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "@(Get-VM | ForEach-Object { [pscustomobject]@{ Id=\"$($_.Id)\"; Name=$_.Name; State=\"$($_.State)\"; Cpu=$_.CPUUsage; "
           "Assigned=$_.MemoryAssigned; Startup=$_.MemoryStartup; Cores=$_.ProcessorCount; Up=$_.Uptime.TotalSeconds } }) | ConvertTo-Json -Compress")


def _powershell(script, timeout, env=None):
    return run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout, env=env)


class VmSampler:
    SLOW, VISIBLE = 120, 15             # seconds between two questions to Hyper-V, which costs a second of work

    def __init__(self):
        self.visible = False
        self._files = {}                # file -> (changed, facts)
        self._prev, self._t, self._cmd = {}, None, {}
        self._hyperv, self._hyperv_at, self._refused = [], -1e9, ""

    def _facts(self, path, parse):
        """What a file says, read again only after it changed. None if it can't be read."""
        try:
            changed = os.stat(path).st_mtime_ns
            if path not in self._files or self._files[path][0] != changed:
                self._files[path] = changed, parse(_read(path))
            return self._files[path][1]
        except (OSError, ValueError, ET.ParseError, StopIteration):
            return None

    def _hosts(self):
        """{pid: (name, command line, cores in use, memory, started)} of the processes that are virtual machines."""
        now, out, cur = time.perf_counter(), {}, {}
        dt = now - self._t if self._t else 0
        self._t = now
        for r in native.processes():
            pid, name, created, cpu = r[0], r[2], r[3], r[4]
            if not HOSTS.fullmatch(name):
                continue
            key = pid, created
            cur[key] = cpu
            try:
                p = psutil.Process(pid)
                if key not in self._cmd:
                    self._cmd[key] = " ".join(p.cmdline())
                mem = max(r[5], p.memory_info().rss)            # the guest's memory is shared with the driver, so not "private"
            except (psutil.Error, OSError):
                mem = r[5]
            cores = max(0.0, (cpu - self._prev[key]) / dt) if dt and key in self._prev else 0.0
            out[pid] = name.lower(), self._cmd.get(key, ""), cores, mem, created
        self._prev = cur
        self._cmd = {k: v for k, v in self._cmd.items() if k in cur}
        return out

    def _vmware(self, lists, tool, hosts):
        files = []
        for path in lists:
            files += self._facts(str(path), vmware_list) or []
        mine = {pid: h[1] for pid, h in hosts.items() if h[0].startswith("vmware-vmx")}
        for cmd in mine.values():                               # one that was opened directly is in no list
            files += re.findall(r'((?:[A-Za-z]:\\|/)[^"]*?\.vmx)\b', cmd)
        if tool and any(".vmx" not in cmd.lower() for cmd in mine.values()):
            files += self._vmrun_list(tool)
        out, seen = [], set()
        for path in files:
            same = os.path.normcase(os.path.normpath(path))
            facts = self._facts(path, lambda text, path=path: vmware_machine(text, path)) if same not in seen else None
            seen.add(same)
            if facts:
                pids = [pid for pid, cmd in mine.items() if same in os.path.normcase(cmd.replace("/", os.sep))]
                out.append((dict(facts), pids))
        # A machine whose process hides its command line: with one of each left over, they belong together.
        lost, open_now = [p for p, cmd in mine.items() if ".vmx" not in cmd.lower()], {os.path.normcase(f) for f in self._listed}
        for facts, pids in out:
            if lost and not pids and os.path.normcase(facts["id"]) in open_now:
                pids.append(lost.pop())
        return out

    _listed = ()

    def _vmrun_list(self, tool):
        try:
            self._listed = [x.strip() for x in run([tool, "list"], timeout=8).splitlines() if x.strip().lower().endswith(".vmx")]
        except CommandError:
            self._listed = ()
        return list(self._listed)

    def _virtualbox(self, xml, hosts):
        out = []
        for uuid, src in self._facts(str(xml), vbox_list) or []:
            facts = self._facts(str(xml.parent / src), vbox_machine)
            if facts:
                named = re.compile(rf"--?startvm\s+\"?(?:\{{?{re.escape(uuid)}\}}?|{re.escape(facts['name'])})(?:\"|\s|$)", re.I)
                out.append((dict(facts, id=uuid), [pid for pid, h in hosts.items() if named.search(h[1])]))
        return out

    def _ask_hyperv(self):
        now = time.monotonic()
        if self._refused or now - self._hyperv_at < (self.VISIBLE if self.visible else self.SLOW):
            return self._hyperv
        self._hyperv_at = now
        try:
            self._hyperv = parse_hyperv(_powershell(_GET_VM, 20))
        except CommandError as e:
            self._refused = ("Hyper-V shows its machines only to administrators. Use “Run as administrator” in the side bar."
                             if not native.is_admin() else f"Hyper-V did not answer: {e}")
        except (ValueError, KeyError, TypeError):
            self._hyperv = []
        return self._hyperv

    def again(self):
        """Something was started or stopped: ask Hyper-V at once."""
        self._hyperv_at = -1e9

    def sample(self) -> VmSnapshot:
        snap = VmSnapshot()
        vmrun, _, lists = vmware_paths()
        vbox, xml = vbox_paths()
        hyperv = not MAC and any(r[2].lower() == "vmms.exe" for r in native.processes())
        prlctl = find("prlctl") if MAC else None
        snap.installed = bool(vmrun or vbox or hyperv or prlctl or any(p.exists() for p in lists) or xml.exists())
        if not snap.installed:
            snap.message = "No virtual machine software was found."
            return snap
        hosts = self._hosts()
        for tool, found in (("VMware", self._vmware(lists, vmrun, hosts)), ("VirtualBox", self._virtualbox(xml, hosts))):
            for facts, pids in found:
                if pids:
                    facts["state"] = "running"
                self._add(snap, tool, facts, [(pid, hosts[pid]) for pid in pids])
        if hyperv:
            for facts in self._ask_hyperv():
                self._add(snap, "Hyper-V", facts, [])
            snap.message = self._refused
        if prlctl:
            try:
                found = parse_parallels(run([prlctl, "list", "-a", "--json"], timeout=8))
            except (CommandError, ValueError, KeyError):
                found = []
            for facts in found:
                mine = [(pid, h) for pid, h in hosts.items() if h[0] == "prl_vm_app" and facts["id"].lower() in h[1].lower()]
                self._add(snap, "Parallels", facts, mine)
        snap.items.sort(key=lambda i: (i.extra["state"] != "running", -i.mem, i.name.lower()))
        snap.mem, snap.cpu = sum(i.mem for i in snap.items), sum(i.cpu for i in snap.items)
        if not snap.items and not snap.message:
            snap.message = "No virtual machines have been created yet."
        return snap

    def _add(self, snap, tool, facts, hosts):
        state = facts["state"]
        it = Item(f"v:{tool}:{facts['id']}", "vm", facts["name"], sub=tool, pid=hosts[0][0] if hosts else 0)
        it.cpu = min(100.0, sum(h[2] for _, h in hosts) / NCPU * 100 if hosts else facts.get("cpu", 0.0))
        it.mem = sum(h[3] for _, h in hosts) if hosts else facts.get("used", 0)
        it.started = min((h[4] for _, h in hosts), default=snap.ts - facts["up"] if facts.get("up") else 0.0)
        it.path = facts["id"] if tool == "VMware" else ""
        it.extra.update(tool=tool, id=facts["id"], state=state, status=WORDS[state], given=facts["memory"], cores=facts["cores"], os=facts["os"])
        snap.pids.update(pid for pid, _ in hosts)
        snap.items.append(it)


# ---------------------------------------------------------------- acting

_WAIT = "The shutdown request was sent. This can take a minute, and some systems ask for confirmation in their own window."
_DONE = {"stop": _WAIT, "suspend": "Saved. It continues from the same point when you start it again.", "poweroff": "Turned off.", "start": "Started."}
_HYPERV = {"stop": "Stop-VM -Force", "suspend": "Save-VM", "poweroff": "Stop-VM -TurnOff -Force", "start": "Start-VM"}


def command(item, action):
    """The command line for VMware, VirtualBox and Parallels."""
    tool, name = item.extra["tool"], item.extra["id"]
    if tool == "VMware":
        vmrun, edition, _ = vmware_paths()
        words = {"stop": ["stop", name, "soft"], "suspend": ["suspend", name, "hard"], "poweroff": ["stop", name, "hard"], "start": ["start", name, "gui"]}
        return [vmrun or "vmrun", "-T", edition, *words[action]]
    if tool == "VirtualBox":
        words = {"stop": ["controlvm", name, "acpipowerbutton"], "suspend": ["controlvm", name, "savestate"],
                 "poweroff": ["controlvm", name, "poweroff"], "start": ["startvm", name, "--type", "gui"]}
        return [vbox_paths()[0] or "VBoxManage", *words[action]]
    words = {"stop": ["stop", name], "suspend": ["suspend", name], "poweroff": ["stop", name, "--kill"], "start": ["start", name]}
    return [find("prlctl") or "prlctl", *words[action]]


def control(item, action):
    """(ok, message). Raises CommandError with the reason if the software refuses."""
    if item.extra["tool"] == "Hyper-V":
        # The id travels in an environment variable, so it can never be read as a command.
        _powershell(f"$ErrorActionPreference='Stop'; Get-VM -Id $env:VM_ID | {_HYPERV[action]}", 180, {"VM_ID": item.extra["id"]})
        return True, "It has shut down." if action == "stop" else _DONE[action]
    run(command(item, action), timeout=180)
    return True, _DONE[action]
