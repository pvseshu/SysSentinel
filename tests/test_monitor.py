"""Rules and parsing. No process is touched here.  Run: venv\\Scripts\\python -m unittest discover tests"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from monitor import actions, docker, history, system, windows, wsl  # noqa: E402
from monitor.busy import BusyTracker  # noqa: E402
from monitor.model import Item  # noqa: E402
from monitor.shell import CommandError  # noqa: E402

GB, MB = 1 << 30, 1 << 20


def win(name, pid=999999, **kw):
    return Item(f"w{pid}", "win", name, pid=pid, **kw)


class Protection(unittest.TestCase):
    def test_windows_core_is_protected(self):
        for name in ("System", "Registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
                     "svchost.exe", "MsMpEng.exe", "dwm.exe", "Memory Compression", "vmmemWSL", "vmmem"):
            self.assertTrue(actions.protected_reason(win(name)), name)

    def test_friendly_group_name_does_not_hide_the_exe(self):
        g = win("Host Process for Windows Services")
        g.extra["exe"] = "svchost.exe"
        self.assertTrue(actions.protected_reason(g))

    def test_own_process_is_protected(self):
        import os
        self.assertTrue(actions.protected_reason(win("python.exe", os.getpid())))

    def test_ordinary_app_is_not(self):
        self.assertFalse(actions.protected_reason(win("notepad.exe")))

    def test_explorer_asks_twice(self):
        self.assertTrue(actions.needs_double_confirm(win("explorer.exe")))
        self.assertFalse(actions.protected_reason(win("explorer.exe")))

    def test_perform_refuses_even_without_the_ui(self):
        with mock.patch.object(actions, "log"), mock.patch("psutil.Process.terminate") as kill:
            ok, _ = actions.perform(win("lsass.exe"), "stop")
        self.assertFalse(ok)
        kill.assert_not_called()

    def test_stopping_docker_itself_needs_a_tick(self):
        self.assertIn("containers", actions.data_service(win("com.docker.backend.exe")))
        self.assertEqual(actions.data_service(win("notepad.exe")), "")

    def test_stop_skips_protected_members_of_a_group(self):
        with mock.patch("psutil.Process.terminate") as kill:
            ok, _ = actions.stop_windows(win("csrss.exe", 4))
        self.assertFalse(ok)
        kill.assert_not_called()

    def test_reused_pid_is_left_alone(self):
        import os
        import psutil
        parent = psutil.Process(os.getpid())
        with mock.patch.object(actions, "own_pids", return_value=set()), mock.patch("psutil.Process.terminate") as kill:
            ok, msg = actions.stop_windows(win(parent.name(), parent.pid, started=parent.create_time() - 500))
        self.assertTrue(ok)
        self.assertIn("already", msg)
        kill.assert_not_called()

    def test_linux_core(self):
        for pid, comm in ((1, "systemd"), (2, "init"), (300, "systemd-journal"), (400, "dbus-daemon")):
            it = Item("u", "wsl", comm, pid=pid)
            it.extra["comm"] = comm
            self.assertTrue(actions.protected_reason(it), comm)

    def test_data_services(self):
        for name in ("clickhouse-server", "NiFi", "postgresql", "qdrant"):
            self.assertTrue(actions.data_service(Item("d", "docker", name)), name)
        for name in ("nifi-process-control", "grafana", "Google Chrome"):
            self.assertFalse(actions.data_service(Item("d", "docker", name)), name)

    def test_unknown_action(self):
        with mock.patch.object(actions, "log"):
            self.assertFalse(actions.perform(Item("d:x", "docker", "x"), "rm")[0])


class Flags(unittest.TestCase):
    def test_same_port(self):
        got = windows.port_conflicts([(2, "127.0.0.1", 8000, 10), (2, "127.0.0.1", 8000, 20), (2, "0.0.0.0", 9000, 30)], {})
        self.assertEqual(got, {10: (8000, [20]), 20: (8000, [10])})

    def test_wildcard_overlaps_but_family_does_not(self):
        self.assertEqual(len(windows.port_conflicts([(2, "0.0.0.0", 80, 1), (2, "127.0.0.1", 80, 2)], {})), 2)
        self.assertFalse(windows.port_conflicts([(2, "0.0.0.0", 80, 1), (23, "::", 80, 2)], {}))

    def test_parent_and_child_share_a_port(self):
        self.assertFalse(windows.port_conflicts([(2, "127.0.0.1", 80, 1), (2, "127.0.0.1", 80, 2)], {2: 1}))

    def test_leftovers(self):
        day = 86400
        self.assertTrue(windows.leftover_reason("python.exe", "python -", 2 * 3600, 0.1))
        self.assertTrue(windows.leftover_reason("node.exe", "node server.js", 3 * day, 5))
        self.assertFalse(windows.leftover_reason("node.exe", "node server.js", 3 * day, 5000))
        self.assertFalse(windows.leftover_reason("chrome.exe", "chrome", 9 * day, 0))

    def test_one_leftover_per_chain(self):
        cand = {1: ("cmd.exe", "npm start"), 2: ("node.exe", "node vite"), 3: ("powershell.exe", "powershell")}
        parents, names = {1: 99, 2: 1, 3: 50}, {50: "Code.exe", 99: "x", 1: "cmd.exe", 2: "node.exe", 3: "powershell.exe"}
        self.assertEqual(windows.pick_leftovers(cand, parents, names), {2})

    def test_growth(self):
        g = windows.GrowthTracker()
        for n in range(20):
            g.feed(1000 + n * 31, {"leak": (200 + n * 30) * MB, "flat": 800 * MB, "wave": (500 + 300 * (n % 2)) * MB})
        self.assertGreater(g.grown("leak"), 500 * MB)
        self.assertEqual((g.grown("flat"), g.grown("wave")), (0, 0))

    def test_script_labels(self):
        cases = [("node.exe", r'node C:\code\web\node_modules\.bin\\..\vite\bin\vite.js', "vite.js in web"),
                 ("python.exe", r"c:\code\api/venv/Scripts/python.exe C:\code\api/manage.py runserver 8000", "manage.py runserver in api"),
                 ("python.exe", r"c:\code\bot/venv/Scripts/python.exe -m uvicorn bot:app", "uvicorn in bot"),
                 ("chrome.exe", "chrome.exe x.js", "")]
        for name, cmd, want in cases:
            self.assertEqual(windows.what_runs(win(name, cmd=cmd)), want)


class Busy(unittest.TestCase):
    def run_for(self, minutes, load=lambda n: 1.0, since=0):
        t = BusyTracker()
        for n in range(int(minutes * 30) + 1):
            t.feed(1000 + n * 2, {"p": (load(n), since)})
        return t.reason("p", 1000 + n * 2, load(n), 32)

    def test_flagged_after_ten_minutes_only(self):
        self.assertFalse(self.run_for(9.5))
        self.assertIn("10 min, using a full processor core (3.1%", self.run_for(10))

    def test_short_dips_are_forgiven_and_breaks_are_not(self):
        self.assertTrue(self.run_for(12, lambda n: 0.1 if n % 50 in (7, 8) else 1.0))
        self.assertFalse(self.run_for(12, lambda n: 0.1 if n % 50 in (7, 8, 9) else 1.0))

    def test_known_history_counts_at_once(self):
        self.assertIn("5 h 16 min", self.run_for(0, since=1000 - 5 * 3600 - 16 * 60))

    def test_ended_programs_are_forgotten(self):
        t = BusyTracker()
        t.feed(0, {"p": (1.0, 0)})
        t.feed(2, {})
        self.assertFalse(t.runs)

    def test_announced_once(self):
        a = history.Alerts({"alerts": True, "alert_total_mem": 99, "alert_item_mem_gb": 99, "alert_item_cpu": 99, "alert_seconds": 60})
        i = win("python.exe", flags=[("busy", "Nonstop for 10 min.")])
        self.assertEqual(len(a.check(1e6, 10, [i])), 1)
        self.assertFalse(a.check(1e6 + 86400, 10, [i]))


class System(unittest.TestCase):
    def test_busiest_disk(self):
        s = windows.Sampler.__new__(windows.Sampler)
        s._idle = {0: (1000, 1000), 1: (500, 1000)}
        with mock.patch.object(windows.native, "disk_idle", return_value={0: (1900, 2000), 1: (700, 2000), 2: (5, 5)}):
            self.assertAlmostEqual(s._busiest_disk(), 80.0)
            self.assertIsNone(s._busiest_disk())                # the clock has not moved

    ROWS = [("CPU [#0]: AMD Ryzen", "CPU Die (average)", "50.0 °C", 50.0), ("CPU [#0]: AMD Ryzen", "CPU (Tctl/Tdie)", "58.2 °C", 58.2),
            ("S.M.A.R.T.: ST14000 (K3) [E:, G:]", "Drive Temperature", "36 °C", 36.0),
            ("GPU [#1]: AMD Radeon", "AMD GPU Temperature", "39.4 °C", 39.4),
            ("GPU [#0]: NVIDIA GeForce RTX 3070: EVGA", "GPU Temperature", "88 °F", 88.0),
            ("GPU [#0]: NVIDIA GeForce RTX 3070: EVGA", "GPU Core Load", "7.0 %", 7.0),
            ("GPU [#0]: NVIDIA GeForce RTX 3070: EVGA", "GPU Memory Available", "8,018 MB", 8018.0),
            ("GPU [#0]: NVIDIA GeForce RTX 3070: EVGA", "GPU Memory Allocated", "174 MB", 174.0)]

    def test_hwinfo(self):
        got = system.from_hwinfo(self.ROWS)
        self.assertEqual((got["cpu_temp"], got["gpu_name"], got["gpu_load"]), (58.2, "GeForce RTX 3070", 7.0))
        self.assertAlmostEqual(got["gpu_temp"], 31.1, 1)
        self.assertEqual(got["gpu_total"], 8192 * MB)
        self.assertEqual(got["drive_temps"], {"E": 36.0, "G": 36.0})

    def test_nothing_published(self):
        self.assertEqual(system.from_hwinfo([]), {"drive_temps": {}})
        self.assertEqual(system.read_hwinfo(now=time.time() + 3600), [])        # HWiNFO closed an hour ago

    def test_nvidia_smi(self):
        got = system.parse_smi("NVIDIA GeForce RTX 3070, 32, 0, 174, [N/A]\n")
        self.assertEqual((got["gpu_temp"], got["gpu_used"], got["gpu_total"]), (32.0, 174 * MB, None))

    def test_dns_answers(self):
        head = b"\x12\x34\x81\x80\0\1\0\1\0\0\0\0" + b"\4myip\0\0\1\0\1" + b"\xc0\x0c"
        self.assertEqual(system.parse_dns(head + b"\0\1\0\1\0\0\0\0\0\4\1\2\3\4", 0x1234), "1.2.3.4")
        self.assertEqual(system.parse_dns(head + b"\0\x10\0\3\0\0\0\0\0\x08\x071.2.3.4", 0x1234), "1.2.3.4")
        self.assertIsNone(system.parse_dns(head + b"\0\1\0\1\0\0\0\0\0\4\1\2\3\4", 1))

    def test_offline_setting_asks_nobody(self):
        with mock.patch.object(system, "ping") as ping, mock.patch.object(system, "public_ip") as address:
            s = system.SystemSampler({"online": False}).sample()
        self.assertFalse(ping.called or address.called or s.ping or s.public_ip)


class Wsl(unittest.TestCase):
    TEXT = """#SELF 500 me 100
#MEM
MemTotal:       1000 kB
MemFree:         400 kB
Buffers:          50 kB
Cached:          150 kB
#STAT
777 (java) S 1 1 1 0 -1 0 0 0 0 0 {ticks} 50 0 0 20 0 130 0 4242 1 1
12 (tmux: server) S 1 1 1 0 -1 0 0 0 0 0 5 5 0 0 20 0 1 0 99 1 1
501 (ps) R 500 1 1 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 9999 1 1
#IO
/proc/777/io:read_bytes: 1000
/proc/777/io:write_bytes: {wr}
#PS
    777 me                                 0 2048 100 /usr/bin/java -Dorg.apache.nifi.bootstrap.x=y -Xmx4g org.apache.nifi.NiFi
     12 me                                 0  100  50 tmux new
    501 me                                 0  100   0 ps -ww
"""

    def test_sample(self):
        s = wsl.WslSampler()
        a, b = wsl.WslSnapshot(), wsl.WslSnapshot()
        s.fill(a, wsl.parse_sample(self.TEXT.format(ticks=100, wr=0)), None)
        s.fill(b, wsl.parse_sample(self.TEXT.format(ticks=300, wr=4096)), 2.0)
        self.assertEqual([i.name for i in b.items], ["NiFi", "tmux: server"])      # its own ps is hidden
        self.assertEqual(b.nifi.extra["heap"], "4g")
        self.assertAlmostEqual(b.nifi.cpu, 100 / windows.NCPU)                      # 200 ticks in 2 s = one core
        self.assertEqual(b.nifi.wr, 2048)
        self.assertEqual(b.mem_ubuntu, 2148 * 1024)

    def test_nifi_names(self):
        main = "java -Dorg.apache.nifi.bootstrap.config.file=x org.apache.nifi."
        self.assertEqual(wsl.friendly_name("java", main + "NiFi")[0], "NiFi")
        self.assertEqual(wsl.friendly_name("java", main + "bootstrap.BootstrapProcess")[0], "NiFi bootstrap")
        self.assertEqual(wsl.friendly_name("java", main + "registry.NiFiRegistry")[0], "NiFi Registry")

    def test_stopped_ubuntu_is_never_started(self):
        listing = "  NAME  STATE  VERSION\n* Ubuntu  Stopped  2\n"
        with mock.patch.object(wsl, "names", return_value=["Ubuntu"]), mock.patch.object(wsl, "run", return_value=listing) as run:
            snap = wsl.WslSampler().sample()
        self.assertEqual(run.call_count, 1)                                         # only `wsl -l -v`
        self.assertFalse(snap.running)
        self.assertIn("not running", snap.message)

    def test_no_wsl(self):
        with mock.patch.object(wsl, "names", return_value=["Ubuntu"]), mock.patch.object(wsl, "run", side_effect=CommandError("broken")):
            self.assertIn("not available", wsl.WslSampler().sample().message)
        with mock.patch.object(wsl, "names", return_value=["docker-desktop"]), mock.patch.object(wsl, "run") as run:
            self.assertFalse(wsl.WslSampler().sample().installed)
        run.assert_not_called()                                                     # it would offer to install WSL

    def test_every_linux_is_read_and_engines_are_not(self):
        asked = []

        def run(args, **_):
            if args[1] == "-l":
                return "  NAME STATE VERSION\n* Ubuntu-24.04 Running 2\n  Debian Running 2\n  kali-linux Stopped 2\n  docker-desktop Running 2\n"
            asked.append(args[2])
            return self.TEXT.format(ticks=100, wr=0)
        with mock.patch.object(wsl, "names", return_value=["Ubuntu-24.04", "Debian", "kali-linux", "docker-desktop"]), \
                mock.patch.object(wsl, "run", side_effect=run):
            s = wsl.WslSampler().sample()
        self.assertEqual(asked, ["Ubuntu-24.04", "Debian"])
        self.assertEqual({i.extra["distro"] for i in s.items}, {"Ubuntu-24.04", "Debian"})
        self.assertEqual(len({i.key for i in s.items}), 4)                          # the same PID in two systems stays two rows

    def test_windows_in_another_language(self):
        def run(args, **_):
            return "Debian\n" if "--running" in args else "  NAME STATE VERSION\n* Ubuntu Beendet 2\n  Debian Wird ausgeführt 2\n"
        with mock.patch.object(wsl, "run", side_effect=run):
            states = wsl.WslSampler()._states(wsl.WslSnapshot())
        self.assertEqual([r[:2] for r in states], [("Ubuntu", "Stopped"), ("Debian", "Running")])

    def test_actions_go_to_the_right_linux(self):
        i = Item("u", "wsl", "java", pid=77, extra={"distro": "Debian", "start": 5, "comm": "java"})
        with mock.patch.object(actions, "run", return_value="STOPPED") as run:
            self.assertTrue(actions.stop_wsl(i)[0])
        self.assertEqual(run.call_args[0][0][:3], ["wsl.exe", "-d", "Debian"])


class Docker(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(docker.parse_size("3.5GiB"), 3.5 * GB)
        self.assertEqual(docker.parse_pair("200MB / 205kB"), (200e6, 205e3))
        self.assertEqual(docker.parse_size("--"), 0)

    def test_rows(self):
        ps = [{"Names": "db", "State": "running", "Status": "Up 3 days (unhealthy)", "Image": "pg"},
              {"Names": "old", "State": "exited", "Status": "Exited (0)", "Image": "x"}]
        st = [{"Name": "db", "CPUPerc": "160.00%", "MemUsage": "1GiB / 4GiB", "NetIO": "1kB / 2kB", "BlockIO": "0B / 0B", "PIDs": "7"}]
        db, old = docker.build_items(ps, st)
        self.assertAlmostEqual(db.cpu, 160 / windows.NCPU)
        self.assertEqual((db.mem, db.extra["limit"], db.flags[0][0]), (GB, 4 * GB, "unhealthy"))
        self.assertEqual((old.mem, old.extra["uptime"]), (0, ""))

    def test_no_docker(self):
        d = docker.DockerSampler()
        for text, want in (("docker is not installed", "not installed"), ("failed to connect to the docker API", "not running")):
            with mock.patch.object(docker, "run", side_effect=CommandError(text)):
                s = d.sample()
            self.assertFalse(s.running)
            self.assertIn(want, s.message)
        d.close()


class HistoryAndAlerts(unittest.TestCase):
    def test_hour_window_and_top(self):
        h = history.History()
        big, small = win("big", 1, mem=5 * GB), win("small", 2, mem=1 * GB)
        for n in range(500):
            h.add_total(n * 10, 10, 50)
            h.add_items(n * 10, [big, small])
        self.assertLessEqual(h.totals[-1][0] - h.totals[0][0], 3600)
        self.assertEqual([s[1] for s in h.top("mem")], ["big", "small"])

    def test_alert_needs_a_minute_then_waits(self):
        s = dict(alerts=True, alert_total_mem=85, alert_item_mem_gb=4, alert_item_cpu=50, alert_seconds=60)
        a, big = history.Alerts(s), [win("big", 1, mem=5 * GB)]
        self.assertEqual(a.check(0, 10, big), [])
        self.assertEqual(a.check(59, 10, big), [])
        self.assertEqual(len(a.check(61, 10, big)), 1)
        self.assertEqual(a.check(120, 10, big), [])                                 # no nagging
        self.assertEqual(a.check(130, 10, []), [])                                  # dropped below: the minute restarts
        self.assertEqual(a.check(2000, 10, big), [])
        self.assertEqual(len(a.check(2061, 10, big)), 1)
        self.assertEqual(a.check(2070, 90, [])[0][0], "total")

    def test_voice_explains_in_plain_words(self):
        from monitor import voice
        s = dict(alerts=True, alert_total_mem=85, alert_item_mem_gb=4, alert_item_cpu=50, alert_seconds=0)
        big = win("click_house-server.exe", 1, mem=int(5.5 * GB), cpu=70)
        big.kind, big.name = "docker", "clickhouse-server"
        said = [a[3] for a in history.Alerts(s).check(1e6, 93.4, [big])]
        self.assertIn("Memory is almost full. 93 percent is in use. The largest user is click house server in Docker, with 5.5 gigabytes.", said[0])
        self.assertIn("your limit is 4.", said[1])
        self.assertIn("70 percent of the processor", said[2])
        joined = voice.join(said)
        self.assertEqual(joined.count("Attention."), 1)
        self.assertTrue(joined.endswith("And 1 more. Open Sys Sentinel for details."))
        self.assertEqual(voice.again(said[0]), "Reminder. Memory is almost full. 93 percent is in use.")
        self.assertEqual(voice.name("my_app.exe $(calc); <b>"), "my app calc b")

    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            a = history.Archive(str(Path(d) / "h.sqlite"))
            now = time.time() - 600
            for n in range(30):
                a.add(now + n * 10, 20, 40, {"g:x": (5, GB)}, {"g:x": ("X", "win")})
            a.flush({"g:x": ("X", "win")})
            totals, top = a.load(1, "mem")
            a.close({})
        self.assertGreaterEqual(len(totals), 4)
        self.assertEqual(top[0][1], "X")
        self.assertAlmostEqual(top[0][3][0][1], GB)


class Live(unittest.TestCase):
    def test_native_sweep_matches_psutil(self):
        import os
        import psutil
        me = next(r for r in windows.native.processes() if r[0] == os.getpid())
        self.assertAlmostEqual(me[3], psutil.Process().create_time(), delta=1)
        self.assertEqual(me[2].lower(), psutil.Process().name().lower())


class CountTest(unittest.TestCase):
    """The anonymous daily count: when it is sent, and that it says nothing about the person or the computer."""

    def settings(self, **over):
        s = {"count_me": True, "asked_start": True, "counted_on": ""}
        s.update(over)
        return s

    def test_when(self):
        from monitor import count
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertTrue(count.due(self.settings(), "2027-01-02"))
            self.assertFalse(count.due(self.settings(counted_on="2027-01-02"), "2027-01-02"))     # once a day
            self.assertFalse(count.due(self.settings(count_me=False), "2027-01-02"))            # turned off
            self.assertFalse(count.due(self.settings(asked_start=False), "2027-01-02"))         # before the first-start window
            with mock.patch.object(count, "CODE", ""):
                self.assertFalse(count.due(self.settings(), "2027-01-02"))                      # no site, nothing sent
        self.assertFalse(count.due(self.settings(), "2027-01-02"))                              # never from source

    def test_what_is_sent(self):
        import http.server
        import platform
        import threading
        import urllib.parse
        from monitor import count
        got = {}

        class Taker(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got["url"], got["agent"] = self.path, self.headers["User-Agent"]
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Taker)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with mock.patch.object(count, "URL", f"http://127.0.0.1:{server.server_port}/count"):
            self.assertTrue(count.send(timeout=5))
        server.server_close()
        path, _, query = got["url"].partition("?")
        sent = urllib.parse.parse_qs(query)
        self.assertEqual(path, "/count")
        self.assertEqual(sorted(sent), ["p", "rnd", "t"])
        self.assertRegex(sent["p"][0], r"^/(windows|mac)/\d+\.\d+\.\d+$")
        everything = (got["url"] + got["agent"]).lower()
        for private in (platform.node(), os.environ.get("USERNAME", "") or os.environ.get("USER", "")):
            self.assertNotIn(private.lower(), everything)
        self.assertIn(f"SysSentinel/{count.VERSION}", got["agent"])

if __name__ == "__main__":
    unittest.main()
