"""Virtual machines and the Mac. Files and answers are samples, nothing is started or stopped."""
import json
import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from monitor.system import Gpu
from monitor.history import Alerts  # noqa: E402
from monitor import about, actions, config, errors, native_mac, startup, system_mac, vms, windows  # noqa: E402
from monitor.model import Item  # noqa: E402
from monitor.shell import CommandError  # noqa: E402

GB, MB = 1 << 30, 1 << 20
VMX = '.encoding = "UTF-8"\ndisplayName = "Windows 7"\nmemsize = "4096"\nnumvcpus = "2"\nguestOS = "windows7-64"\n'
UUID = "1a2b3c4d-0000-4000-8000-123456789abc"
VBOX = f"""<?xml version="1.0"?>
<VirtualBox xmlns="http://www.virtualbox.org/" version="1.19-windows">
  <Machine uuid="{{{UUID}}}" name="Dev box" OSType="Ubuntu_64">
    <Snapshot name="before"><Hardware><CPU count="1"/><Memory RAMSize="512"/></Hardware></Snapshot>
    <Hardware><CPU count="4"><PAE enabled="false"/></CPU><Memory RAMSize="8192"/></Hardware>
  </Machine>
</VirtualBox>"""


def item(tool, ident, state="running"):
    return Item("v:x", "vm", "Box", extra={"tool": tool, "id": ident, "state": state})


class Files(unittest.TestCase):
    def test_vmware_lists(self):
        inventory = 'vmlist1.config = "C:\\VMs\\w7\\w7.vmx"\nvmlist1.DisplayName = "w7"\nvmlist2.config = "folder1"\nindex0.id = "C:\\VMs\\w7\\w7.vmx"\n'
        self.assertEqual(vms.vmware_list(inventory), ["C:\\VMs\\w7\\w7.vmx"])
        self.assertEqual(vms.vmware_list('pref.mruVM0.filename = "D:\\a b\\x.vmx"\n'), ["D:\\a b\\x.vmx"])

    def test_vmware_machine(self):
        m = vms.vmware_machine(VMX, "C:\\w7.vmx")
        self.assertEqual((m["name"], m["memory"], m["cores"], m["state"]), ("Windows 7", 4 * GB, 2, "stopped"))
        self.assertEqual(vms.vmware_machine(VMX + 'checkpoint.vmState = "w7.vmss"\n', "x")["state"], "saved")

    def test_virtualbox(self):
        self.assertEqual(vms.vbox_list(f'<VirtualBox xmlns="http://www.virtualbox.org/"><Global><MachineRegistry><MachineEntry uuid="{{{UUID}}}" '
                                       'src="D:\\vm\\Dev.vbox"/></MachineRegistry></Global></VirtualBox>'), [(UUID, "D:\\vm\\Dev.vbox")])
        m = vms.vbox_machine(VBOX)
        self.assertEqual((m["name"], m["memory"], m["cores"]), ("Dev box", 8 * GB, 4))      # not those of the snapshot

    def test_hyperv(self):
        one = {"Id": "g", "Name": "Srv", "State": "Running", "Cpu": 3, "Assigned": 2 * GB, "Startup": GB, "Cores": 2, "Up": 60.5}
        self.assertEqual(vms.parse_hyperv(json.dumps(one))[0]["used"], 2 * GB)
        self.assertEqual([m["state"] for m in vms.parse_hyperv(json.dumps([one, {**one, "State": "Off", "Assigned": None}]))], ["running", "stopped"])
        self.assertEqual(vms.parse_hyperv(""), [])

    def test_parallels(self):
        got = vms.parse_parallels('[{"uuid": "{ab-1}", "status": "suspended", "name": "Win 11"}]')
        self.assertEqual((got[0]["id"], got[0]["state"]), ("ab-1", "saved"))


class Reading(unittest.TestCase):
    def sample(self, hosts, refuse=False):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "w7.vmx").write_text(VMX)
            (d / "off.vmx").write_text(VMX.replace("Windows 7", "Old"))
            (d / "list").write_text(f'vmlist1.config = "{d / "w7.vmx"}"\nvmlist2.config = "{d / "off.vmx"}"\nvmlist3.config = "{d / "gone.vmx"}"\n')
            (d / "Dev.vbox").write_text(VBOX)
            (d / "VirtualBox.xml").write_text(f'<V><MachineEntry uuid="{{{UUID}}}" src="Dev.vbox"/></V>')
            hosts = {pid: (name, cmd.replace("DIR", str(d)), 2.0, 3 * GB, 1000.0) for pid, (name, cmd) in hosts.items()}
            with mock.patch.object(vms, "vmware_paths", return_value=(None, "ws", [d / "list"])), \
                    mock.patch.object(vms, "vbox_paths", return_value=(None, d / "VirtualBox.xml")), \
                    mock.patch.object(vms.native, "processes", return_value=[]), mock.patch.object(vms, "find", return_value=None), \
                    mock.patch.object(vms.VmSampler, "_hosts", return_value=hosts):
                return vms.VmSampler().sample()

    def test_running_machines_are_matched_to_their_process(self):
        s = self.sample({10: ("vmware-vmx.exe", f'vmware-vmx.exe -s x DIR{os.sep}w7.vmx'),
                         20: ("virtualboxvm.exe", f'VirtualBoxVM.exe --comment "Dev box" --startvm {UUID} --no-startvm-errormsgbox')})
        state = {i.name: i.extra["state"] for i in s.items}
        self.assertEqual(state, {"Windows 7": "running", "Dev box": "running", "Old": "stopped"})       # the deleted one is left out
        self.assertEqual((s.pids, s.mem), ({10, 20}, 6 * GB))
        self.assertAlmostEqual(s.items[0].cpu, min(100, 2 / vms.NCPU * 100))

    def test_nothing_runs(self):
        s = self.sample({})
        self.assertEqual((len(s.items), s.mem, s.pids), (3, 0, set()))

    def test_refused_hyperv_is_asked_once(self):
        v = vms.VmSampler()
        with mock.patch.object(vms, "_powershell", side_effect=CommandError("no")) as ask:
            v._ask_hyperv()
            v.again()
            v._ask_hyperv()
        self.assertEqual(ask.call_count, 1)

    def test_a_machine_is_counted_once(self):
        from ui.overview import together
        host = Item("g:vmware", "win", "VMware", pid=10)
        other = Item("g:x", "win", "x", pid=11)
        snap = mock.Mock(pids={10}, items=[item("VMware", "a")])
        self.assertEqual([i.kind for i in together([host, other], None, None, snap)], ["win", "vm"])

    def test_the_memory_bar_adds_up(self):
        from PySide6.QtWidgets import QApplication
        from ui.overview import MemoryLens
        app = QApplication.instance() or QApplication([])       # noqa: F841
        snap = mock.Mock(mem_total=32 * GB, mem_used=20 * GB, mem_free=12 * GB, apps_mem=6 * GB, vmmem=5 * GB, vms_mem=4 * GB, compressed=0, procs=9)
        lens = MemoryLens()
        lens.feed(snap, None, None)
        self.assertEqual(sum(s.value for s in lens.top), 32 * GB)
        snap.vmmem = 0
        snap.apps_mem = 11 * GB
        lens.feed(snap, None, None, [Item("g:a", "win", "Browser", mem=9 * GB), *(Item(f"g:{n}", "win", "x", mem=GB // 50) for n in range(50))])
        self.assertEqual([s.name for s in lens.low], ["Browser", "Other apps"])         # without Docker the apps open up
        self.assertEqual(sum(s.value for s in lens.low), 9 * GB + 50 * (GB // 50))

    def test_memory_of_a_mac(self):
        text = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:    3000.\nPages active:   90000.\n"
                "Pages wired down:  81920.\nPages purgeable:   5000.\n\"Translation faults\":  99.\nAnonymous pages:  201608.\n"
                "Pages stored in compressor:  400000.\nPages occupied by compressor:   131072.\n")
        parts = native_mac.parse_vm_stat(text)
        self.assertEqual([round(v / GB, 2) for v in parts], [3.0, 1.25, 2.0])
        self.assertIsNone(native_mac.parse_vm_stat("nothing"))
        snap = windows.Snapshot()
        snap.mem_total, snap.apps_mem, snap.vmmem = 8 * GB, 9 * GB, 0
        windows.share_out(snap, *parts)
        self.assertLess(snap.apps_mem + snap.compressed, snap.mem_used)
        self.assertEqual(snap.mem_used + snap.mem_free, 8 * GB)

    def test_the_small_widget_is_only_for_a_mac(self):
        from PySide6.QtWidgets import QApplication
        from ui import system_page
        from ui.system_page import DesktopPanel, Live
        app = QApplication.instance() or QApplication([])       # noqa: F841
        with tempfile.TemporaryDirectory() as d:
            s = config.Settings(Path(d) / "s.json")
            s.update(panel_small=True, panel_pos="9100,100")
            for mac, width in ((False, DesktopPanel.W), (True, DesktopPanel.SMALL)):
                with mock.patch.object(system_page, "MAC", mac), mock.patch("monitor.native_mac.float_everywhere") as float_it:
                    panel = DesktopPanel(Live(), s)
                    self.assertEqual(panel.width(), width)
                    on_top = bool(panel.windowFlags() & system_page.Qt.WindowType.WindowStaysOnTopHint)
                    self.assertEqual(on_top, mac)                        # a Mac floats it, Windows keeps it on the desktop
                    panel.set_small(False)
                    self.assertEqual(panel.width(), DesktopPanel.W)
                    self.assertEqual(float_it.called, False)            # not shown yet
                    panel.deleteLater()
                    s["panel_small"] = True

    def test_a_mac_panel_leaves_out_what_a_mac_does_not_tell(self):
        from monitor.system import Drive, SystemSnapshot
        from ui import system_page
        s = SystemSnapshot()
        s.cpu_name, s.gpus = "Apple M2", [Gpu("Apple M2", 10, GB, 8 * GB, True)]
        s.drives = [Drive("Macintosh HD", "APPLE SSD", 245 * 10**9, 96 * 10**9)]
        with mock.patch.object(system_page, "MAC", True):
            self.assertEqual(system_page._heats(s, s.gpus), [])
            s.cpu_temp = 48.0
            self.assertEqual([h[1] for h in system_page._heats(s, s.gpus)], ["Processor"])
        with mock.patch.object(system_page, "MAC", False):                  # Windows shows both, known or not
            self.assertEqual([h[1] for h in system_page._heats(s, s.gpus)], ["Processor", "Graphics"])

    def test_the_name_of_a_mac(self):
        text = json.dumps({"SPHardwareDataType": [{"machine_name": "MacBook Air", "chip_type": "Apple M2"}]})
        self.assertEqual(native_mac.parse_hardware(text), "MacBook Air")
        self.assertEqual(native_mac.parse_hardware(""), "")
        self.assertEqual(native_mac.parse_hardware('{"SPHardwareDataType": []}'), "")
        from monitor.system import SystemSnapshot
        from ui.system_page import kind_and_system
        s = SystemSnapshot()
        s.host, s.model, s.os = "Seshu's MacBook Air", "MacBook Air", "macOS 14.6"
        self.assertEqual(kind_and_system(s), (None, "macOS 14.6"))             # the name says it already
        s.host = "Studio"
        self.assertEqual(kind_and_system(s), ("MacBook Air", "macOS 14.6"))
        s.model = None
        self.assertEqual(kind_and_system(s), (None, "macOS 14.6"))             # Windows has no kind

    def test_a_full_mac_that_is_fine_is_no_alarm(self):
        from ui import theme as T
        from ui.robot import verdict
        self.assertEqual(verdict(10, 88, 0, 0), (0, "All systems normal"))
        self.assertEqual(verdict(10, 70, 0, 2), (2, "Memory is almost full"))
        self.assertEqual([T.memory_color(88, n) for n in (None, 0, 1, 2)], [T.WARN, T.CALM, T.WARN, T.BAD])
        alerts = Alerts({"alerts": True, "alert_total_mem": 85, "alert_item_mem_gb": 99, "alert_item_cpu": 99, "alert_seconds": 5})
        self.assertEqual([len(alerts.check(0, 90, [], n)) for n in (0, 1)], [0, 1])

    def test_hidden_machines(self):
        with mock.patch.object(windows, "MAC", False):
            self.assertEqual(windows.hidden_machines({"vmmemwsl", "vmmem", "a"}), ({"vmmemwsl"}, {"vmmem"}))
            self.assertEqual(windows.hidden_machines({"vmmem"}), ({"vmmem"}, set()))
            self.assertEqual(windows.hidden_machines({"a"}), (set(), set()))


class Acting(unittest.TestCase):
    def test_commands(self):
        with mock.patch.object(vms, "vmware_paths", return_value=("vmrun", "ws", [])), mock.patch.object(vms, "vbox_paths", return_value=("VBM", "")):
            self.assertEqual(vms.command(item("VMware", "a b.vmx"), "stop"), ["vmrun", "-T", "ws", "stop", "a b.vmx", "soft"])
            self.assertEqual(vms.command(item("VirtualBox", UUID), "suspend"), ["VBM", "controlvm", UUID, "savestate"])
            self.assertEqual(vms.command(item("VirtualBox", UUID), "start"), ["VBM", "startvm", UUID, "--type", "gui"])

    def test_hyperv_id_is_never_part_of_the_command(self):
        with mock.patch.object(vms, "_powershell") as ps:
            vms.control(item("Hyper-V", "evil; rm"), "poweroff")
        self.assertNotIn("evil", ps.call_args[0][0])
        self.assertEqual(ps.call_args[0][2], {"VM_ID": "evil; rm"})

    def test_failure_is_reported(self):
        with mock.patch.object(actions, "log"), mock.patch.object(vms, "run", side_effect=CommandError("The VM is locked")):
            self.assertEqual(actions.perform(item("VirtualBox", UUID), "stop"), (False, "The VM is locked"))

    def test_stopping_its_process_warns(self):
        self.assertIn("without a proper shutdown", " ".join(actions.consequences(Item("w", "win", "vmware-vmx.exe", pid=99), "stop")))


class Mac(unittest.TestCase):
    PS = """    1     0 root               0  18000  12:34.56 /sbin/launchd
  501     1 me                 0 200000 1-02:03:04 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
  502   501 me                10  90000   0:01.50 /Applications/Google Chrome.app/Contents/Frameworks/G.framework/Helpers/Google Chrome Helper (GPU).app/Contents/MacOS/Google Chrome Helper (GPU)
"""

    def test_ps(self):
        rows = native_mac.parse_ps(self.PS)
        self.assertEqual([r[0] for r in rows], [1, 501, 502])
        self.assertEqual(rows[1][5], 86400 + 2 * 3600 + 3 * 60 + 4)
        self.assertAlmostEqual(rows[0][5], 754.56)
        self.assertEqual((rows[2][3], rows[2][4]), (10, 90000 * 1024))
        self.assertEqual({native_mac.group(os.path.basename(r[6]), r[6]) for r in rows[1:]}, {"Google Chrome"})
        self.assertEqual(native_mac.group("launchd", rows[0][6]), "launchd")

    def test_open_ports(self):
        got = native_mac.parse_lsof("p10\nf5\ntIPv4\nn*:8000\nf6\ntIPv6\nn[::1]:8000\np20\nf3\ntIPv4\nn127.0.0.1:8000\n")
        self.assertEqual(got, [("IPv4", "0.0.0.0", 8000, 10), ("IPv6", "::1", 8000, 10), ("IPv4", "127.0.0.1", 8000, 20)])
        self.assertEqual(set(windows.port_conflicts(got, {})), {10, 20})

    def test_lock_screen(self):
        self.assertTrue(native_mac.screen_locked(plistlib.dumps({"IOConsoleUsers": [{"CGSSessionScreenIsLocked": True}]})))
        self.assertFalse(native_mac.screen_locked(plistlib.dumps({"IOConsoleUsers": [{}]})))
        self.assertFalse(native_mac.screen_locked(b""))

    def test_temperatures(self):
        got = system_mac.pick_temps([("PMU tdie1", 50.0), ("PMU tdie2", 60.0), ("PMU tdev1", 99.0), ("GPU MTR Temp Sensor1", 44.0),
                                     ("NAND CH0 temp", 35.0), ("PMU tdie3", 0.0), ("gas gauge battery", 30.0)])
        self.assertEqual(got, {"cpu_temp": 55.0, "gpu_temp": 44.0, "drive_temp": 35.0})

    def test_graphics(self):
        data = plistlib.dumps([{"model": b"Apple M2\0", "PerformanceStatistics": {"Device Utilization %": 17, "In use system memory": GB}}])
        self.assertEqual(system_mac.parse_gpu(data), {"gpu_name": "Apple M2", "gpu_load": 17.0, "gpu_used": GB})
        self.assertEqual(system_mac.parse_gpu(b""), {})

    def test_drives_and_ping(self):
        part = lambda d, m, o="rw": mock.Mock(device=d, mountpoint=m, opts=o)       # noqa: E731
        got = system_mac.mounts([part("/dev/disk3s1", "/"), part("/dev/disk3s5", "/System/Volumes/Data"), part("/dev/disk5s1", "/Volumes/USB"),
                                 part("//nas/x", "/Volumes/nas")])
        self.assertEqual(got, {"Macintosh HD": "/", "USB": "/Volumes/USB"})
        self.assertTrue(system_mac.is_image({"BusProtocol": "Disk Image", "MediaName": "Disk Image"}))
        self.assertFalse(system_mac.is_image({"BusProtocol": "USB", "MediaName": "Stick"}) or system_mac.is_image({}))
        found = [part("/dev/disk3s1", "/"), part("/dev/disk4s1", "/Volumes/USB"), part("/dev/disk5s1", "/Volumes/SysSentinel")]
        with mock.patch.object(system_mac.psutil, "disk_partitions", return_value=found), \
                mock.patch.object(system_mac, "_disk", side_effect=lambda n: {"BusProtocol": "USB" if n == "USB" else "Disk Image"}) as ask:
            self.assertEqual([system_mac.fixed_letters() for _ in range(2)], [["Macintosh HD", "USB"]] * 2)
            self.assertEqual(ask.call_count, 2)             # once for each, not at every reading
        self.assertEqual(system_mac.parse_ping("64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time=11.6 ms"), 12)
        self.assertIsNone(system_mac.parse_ping("Request timeout"))


class Public(unittest.TestCase):
    """What other people meet first."""

    def test_report_is_private(self):
        box = mock.Mock(os="Windows 11", cpu_name="Chip", gpus=[Gpu("Card"), Gpu("Second")], cpu_temp=None, gpu_temp=50, drives=[mock.Mock(temp=40)],
                        host="SECRET-PC", local_ip="192.168.7.7", public_ip="203.0.113.9")
        linux = mock.Mock(installed=True, running=True, linux=["SECRET-LINUX"], items=[Item("u", "wsl", "SECRET-PROGRAM")])
        home = str(Path.home() / "x.py")
        text = about.report(box, linux, linux, None, "1 x 1", 70e6, errors.private(f'File "{home}" {repr(home)}'))
        for word in ("SECRET", "192.168", "203.0", str(Path.home())):
            self.assertNotIn(word, text)
        self.assertIn(about.VERSION, text)

    def test_errors_are_written_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(errors, "folder", return_value=Path(d)), mock.patch.object(errors, "_seen", set()):
            for _ in range(3):
                errors.note("boom")
            self.assertEqual((Path(d) / "errors.log").read_text().count("boom"), 1)
            self.assertIn("boom", errors.last())

    def test_old_settings_move_in_once(self):
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "old", Path(d) / "new"
            (old / "data").mkdir(parents=True)
            (old / "data" / "settings.json").write_text("{1}")
            config._move_in(old, new)
            self.assertEqual((new / "data" / "settings.json").read_text(), "{1}")
            (old / "data" / "settings.json").write_text("{2}")
            config._move_in(old, new)
            self.assertEqual((new / "data" / "settings.json").read_text(), "{1}")
            self.assertTrue((old / "data" / "settings.json").exists())

    def test_tray_icon(self):
        from PySide6.QtWidgets import QApplication
        from ui.main_window import MainWindow
        app = QApplication.instance() or QApplication([])       # noqa: F841
        w = mock.Mock(_lamp=0, settings={"level_warn": 75, "level_bad": 90})
        MainWindow._tray_state(w, 10, 50, None)                 # a Mac knows no busy time of its disk
        self.assertNotIn("Disk", w.tray.setToolTip.call_args[0][0])
        w.tray.setIcon.assert_not_called()
        with mock.patch("ui.main_window.lamp_icon"):
            MainWindow._tray_state(w, 10, 50, 95)
        self.assertEqual(w._lamp, 2)

    def test_small_screens(self):
        from ui.screen import factor
        self.assertEqual(factor(1920, 1040), 1)
        for width, height in ((1280, 672), (1366, 728), (1440, 867)):
            f = factor(width, height)
            self.assertTrue(1240 * f <= width + 1e-6 and 800 * f <= height - 40 + 1e-6, (width, height))

    def test_start_entry(self):
        with mock.patch.object(startup, "NAME", "SysSentinelTest"), tempfile.TemporaryDirectory() as d, \
                mock.patch.object(startup, "AGENT", Path(d) / "a" / "test.plist"):
            self.assertFalse(startup.enabled())
            try:
                self.assertTrue(startup.enable(True))
                self.assertIn(startup.QUIET, startup._read())
                with mock.patch.object(startup, "MAC", True):
                    self.assertTrue(startup.enable(True))
                    self.assertEqual(startup._read(), startup.command())
                    startup.enable(False)
                    self.assertFalse(startup.enabled())
            finally:
                startup.enable(False)
            self.assertFalse(startup.enabled())


if __name__ == "__main__":
    unittest.main()
