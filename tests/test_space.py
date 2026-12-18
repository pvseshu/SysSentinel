"""The search through a drive, the map, and what the System screen knows about drives and graphics cards."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRectF

from monitor import space
from monitor.host import MAC
from monitor.system import CLOUD, HDD, Drive, SystemSampler, SystemSnapshot
from ui.blocks import squarify, title_of

KB = 1024


def total(node):
    return sum(total(k) for k in node.kids) if node.kids else node.size


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for name, kb in (("a/one.bin", 400), ("a/deep/er/two.bin", 800), ("a/deep/small.txt", 4), ("b/ext4.vhdx", 1200), ("three.bin", 100)):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(os.urandom(kb * KB))

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, **kw):
        s = space.Scanner(self.root, floor=50 * KB, top=False, **kw)
        return s, s.run(every=0.01)

    def test_everything_is_counted_once(self):
        s, tree = self.scan()
        self.assertEqual(tree.count, 5)
        self.assertAlmostEqual(tree.size, 2504 * KB, delta=64 * KB)
        self.assertEqual(tree.size, total(tree))        # every level adds up, with the small ones in a block of their own
        self.assertEqual([k.name for k in tree.kids], ["a", "b", "three.bin"])
        deep = next(k for k in tree.kids[0].kids if k.name == "deep")
        self.assertEqual([title_of(k) for k in deep.kids], ["er", "Smaller items"])

    def test_one_thread_gives_the_same(self):
        self.assertEqual(self.scan(threads=1)[1].pack(), self.scan(threads=8)[1].pack())

    def test_largest_files_and_systems(self):
        s, tree = self.scan()
        best = sorted(s.largest, reverse=True)
        self.assertTrue(best[0][1].endswith("ext4.vhdx"))
        self.assertTrue(os.path.exists(best[0][1]))     # a path that can be opened
        self.assertEqual([(d[0], d[1]) for d in s.disks], [(space.WSL, "Linux")])
        self.assertEqual(next(k for k in tree.kids if k.name == "b").kind, space.WSL)

    def test_personal_folders_of_a_mac_are_left_alone(self):
        for path, private in (("/Users/me/Library/Calendars", True), ("/System/Volumes/Data/Users/me/Library/Application Support/AddressBook", True),
                              ("/Users/me/Library/Group Containers/group.com.apple.calendar", True), ("/Users/me/Documents", False),
                              ("/Users/me/Library/Calendars Backup", False), ("/Users/me/Library/Containers", False)):
            self.assertEqual(bool(space.PRIVATE.search(path)), private, path)

    @unittest.skipIf(MAC, "Windows only")
    def test_a_junction_is_not_followed(self):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "loop"), str(self.root)], capture_output=True, check=True)
        self.assertEqual(self.scan()[1].count, 5)

    def test_the_process_answers_in_lines(self):
        out = io.StringIO()
        with mock.patch.object(space.os, "_exit"), mock.patch.object(space.sys, "stdout", out), mock.patch.object(space.psutil, "Process"):
            space.main(["app", space.FLAG, str(self.root), str(50 * KB)])
        last = json.loads(out.getvalue().splitlines()[-1])
        r = space.Result(str(self.root), last, (10 ** 9, last["bytes"] + 200 * space.MB, 1))
        self.assertEqual(r.files, 5)
        self.assertEqual(r.tree.kids[-1].name, space.HIDDEN)      # what is in use but was not found
        self.assertEqual(r.hidden, 200 * space.MB)

    def test_a_folder_without_access_does_not_stop_it(self):
        s = space.Scanner(self.root / "not there", top=False)
        self.assertEqual((s.run(every=0.01).size, s.denied), (0, 1))


class Map(unittest.TestCase):
    def test_areas_follow_the_sizes(self):
        sizes = [500, 300, 120, 50, 20, 10]
        rects = squarify(sizes, QRectF(5, 5, 400, 250))
        for s, r in zip(sizes, rects):
            self.assertAlmostEqual(r.width() * r.height(), 400 * 250 * s / 1000, 3)
            self.assertTrue(QRectF(4.9, 4.9, 400.2, 250.2).contains(r))
        for n, a in enumerate(rects):
            for b in rects[n + 1:]:
                part = a.intersected(b)
                self.assertLess(part.width() * part.height(), 0.01)

    def test_nothing_to_show(self):
        self.assertEqual(len(squarify([0, 0], QRectF(0, 0, 100, 100))), 2)
        self.assertEqual(squarify([], QRectF(0, 0, 100, 100)), [])

    def test_docker_sizes(self):
        text = '{"Type":"Images","Size":"38.32GB","Reclaimable":"36.02GB (93%)"}\n{"Type":"Build Cache","Size":"512kB","Reclaimable":"0B"}'
        with mock.patch.object(space, "find", return_value="docker"), mock.patch.object(space, "run", return_value=text):
            self.assertEqual(space.docker_parts(), [("Images", 38320000000, 36020000000), ("Build cache", 512000, 0)])


class Computer(unittest.TestCase):
    def test_no_graphics_card(self):
        s = SystemSnapshot()
        self.assertEqual((s.gpus, s.gpu_name, s.gpu_temp), ([], None, None))

    def test_a_new_stick_is_not_taken_for_the_old_one(self):
        letters, about = [["C", "F"]], mock.Mock(side_effect=lambda c: (f"model {c}{len(about.mock_calls)}", "SSD", ""))
        with mock.patch("monitor.system.fixed_letters", lambda: letters[0]), mock.patch("monitor.system.drive_about", about), \
                mock.patch("monitor.system.drive_temp", return_value=None), \
                mock.patch("monitor.system.psutil.disk_usage", return_value=mock.Mock(total=10, free=5)):
            s = SystemSampler({"online": False})
            first = s._drives(0, {})[1].model
            letters[0] = ["C"]
            self.assertEqual(len(s._drives(2, {})), 1)
            letters[0] = ["C", "F"]
            self.assertNotEqual(s._drives(4, {})[1].model, first)
            s.close()

    def test_names(self):
        self.assertEqual(Drive("C").label, "C:")
        self.assertEqual(Drive("G", kind=CLOUD, name="Google Drive").label, "Google Drive")
        self.assertTrue(Drive("E", kind=HDD).spins)

    @unittest.skipIf(MAC, "Windows only")
    def test_drive_made_by_a_program(self):
        from monitor import system_win
        for target, volume, kind in (("\\Device\\Volume{042d}", "Google Drive", "Cloud drive"), ("\\Device\\Volume{042d}", "Work", "Virtual drive")):
            def query(_, buf, __):
                buf.value = target
                return 1
            with mock.patch.object(system_win, "_k32", mock.Mock(QueryDosDeviceW=query)), mock.patch.object(system_win, "_volume", return_value=volume):
                self.assertEqual(system_win.drive_about("G"), ("G:", kind, volume))
                self.assertIsNone(system_win.drive_temp("G"))


if __name__ == "__main__":
    unittest.main()
