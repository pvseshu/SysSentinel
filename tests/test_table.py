"""The live table under random churn, watched by Qt's own model checker."""
import os
import random
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication  # noqa: E402

from monitor.model import Item  # noqa: E402
from ui import theme as T  # noqa: E402
from ui.pages import WIN_COLUMNS  # noqa: E402
from ui.table import ProcessTable  # noqa: E402

app = QApplication.instance() or QApplication([])


def group(n, rnd, kids):
    g = Item(f"g:{n}", "win", f"app{n}", mem=rnd.randrange(1 << 30), cpu=rnd.random() * 9)
    if kids > 1:
        g.children = [Item(f"w{n}-{k}", "win", "p", pid=k, mem=rnd.randrange(1 << 28)) for k in rnd.sample(range(9), kids)]
    return g


class Churn(unittest.TestCase):
    def test_random_updates(self):
        from PySide6.QtTest import QAbstractItemModelTester
        rnd = random.Random(7)
        table = ProcessTable(WIN_COLUMNS)
        table.resize(1000, 500)
        table.show()
        model = table.model_()
        tester = QAbstractItemModelTester(model, QAbstractItemModelTester.FailureReportingMode.Fatal)
        for step in range(40):
            items = [group(n, rnd, rnd.randrange(6)) for n in rnd.sample(range(40), rnd.randrange(1, 40))]
            before = table.current_key()
            was_open = {k: set(model.kids[k]) for k in model.rows if model.kids[k] and table.isExpanded(model.index_of(k))}
            model.update_items(items, hold=step % 5 == 0)
            keys = {i.key: i for i in items}
            self.assertEqual(set(model.rows), set(keys))
            for k in model.rows:
                self.assertEqual(set(model.kids[k]), {c.key for c in keys[k].children})
            alive = set(keys) | {c.key for i in items for c in i.children}
            if before in alive:
                self.assertEqual(table.current_key(), before)           # selection follows the process
            for k, kids in was_open.items():
                if k in keys and kids & {c.key for c in keys[k].children}:
                    self.assertTrue(table.isExpanded(model.index_of(k)), "open groups stay open")
            if step % 5:
                mems = [model.items[k].mem for k in model.rows]
                self.assertEqual(mems, sorted(mems, reverse=model.sort_desc) if model.sort_col == 3 else mems)
            if step % 7 == 0:
                table.sort_by(rnd.choice((0, 1, 2, 3)), rnd.random() < 0.5)
            if step % 3 == 0:
                table.select_key(rnd.choice(sorted(alive)))
            app.processEvents()
        del tester


class Colours(unittest.TestCase):
    def tearDown(self):
        from monitor.config import DEFAULTS
        T.set_limits(DEFAULTS)

    def test_limits_come_from_settings_in_either_order(self):
        from monitor.config import DEFAULTS
        self.assertEqual([T.level_color(v) for v in (74.9, 75, 89.9, 90)], [T.CALM, T.WARN, T.WARN, T.BAD])
        T.set_limits({**DEFAULTS, "level_warn": 80, "level_bad": 50})
        self.assertEqual([T.level_color(v) for v in (49, 50, 80)], [T.CALM, T.WARN, T.BAD])

    def test_items_use_the_alert_limits(self):
        for gb, want in ((8, T.INK), (9, T.WARN), (12, T.BAD)):
            self.assertEqual(T.item_color(Item("w1", "win", "x", mem=gb * T.GB), "mem"), want)


class Styles(unittest.TestCase):
    def tearDown(self):
        T.set_style(False)

    def test_robot_shapes_stay_inside_the_same_rectangle(self):
        """Clicks and layout use the rectangles, so a robot shape may never reach outside them."""
        for w, h in ((1000, 600), (236, 108), (160, 60), (184, 34), (40, 6), (5, 5), (23, 48)):
            rect = QRectF(3, 4, w, h)
            for r in (2, 7, 14, 18, 22, h / 2):
                for robot in (False, True):
                    T.set_style(robot)
                    for path in (T.pane(rect, r), T.rounded(rect, r)):
                        self.assertTrue(rect.adjusted(-0.01, -0.01, 0.01, 0.01).contains(path.boundingRect()), (w, h, r, robot))
                        self.assertTrue(path.contains(rect.center()))

    def test_face_follows_the_worst_reading(self):
        from ui.robot import verdict
        self.assertEqual(verdict(10, 40, None), (0, "All systems normal"))
        self.assertEqual(verdict(80, 40, 5), (1, "Processor is busy"))
        self.assertEqual(verdict(80, 95, 5), (2, "Memory is almost full"))
        self.assertEqual(verdict(5, 40, 99), (2, "Disk is overloaded"))


class Voice(unittest.TestCase):
    def test_it_speaks_one_after_the_other_and_lets_go(self):
        """Into a sound file, so the test is silent."""
        import tempfile
        import time
        import wave
        from ui.speaker import Speaker
        with tempfile.TemporaryDirectory() as d:
            sound = os.path.join(d, "said.wav")
            os.environ["SAY_FILE"] = sound
            try:
                speaker, talking, failed = Speaker(), [], []
                speaker.talking.connect(talking.append)
                speaker.failed.connect(failed.append)
                speaker.say("First.")
                speaker.say("Dropped.")
                speaker.say("'; exit 1; $(throw 'x') \" & calc. Memory is almost full. 93 percent is in use.")
                end = time.time() + 30
                while speaker.busy and time.time() < end:
                    app.processEvents()
                    time.sleep(0.01)
                self.assertEqual((speaker.busy, failed, talking), (False, [], [True, False, True, False]))
                with wave.open(sound) as w:
                    self.assertGreater(w.getnframes() / w.getframerate(), 2)
                speaker.say("This one is cut off. " * 20)
                speaker.stop()
                while speaker.busy and time.time() < end:
                    app.processEvents()
                self.assertEqual((speaker.busy, failed), (False, []))
            finally:
                del os.environ["SAY_FILE"]


class Collector(unittest.TestCase):
    def test_garbage_is_only_collected_by_the_window(self):
        """Automatic collection can run on a reading thread and crash while Qt paints."""
        import gc
        import tempfile
        from monitor.config import Settings
        from ui.main_window import MainWindow
        with tempfile.TemporaryDirectory() as d:
            w = MainWindow(Settings(Path(d) / "s.json"), start=False)
            try:
                self.assertFalse(gc.isenabled())
                self.assertTrue(w._cleaner.isActive())
                w._collect()
            finally:
                w.shut()
                gc.enable()


if __name__ == "__main__":
    unittest.main()
