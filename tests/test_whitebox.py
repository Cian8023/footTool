# -*- coding: utf-8 -*-
"""轻量白盒测试：纯标准库 unittest，覆盖配置/数据/核心逻辑。
运行：python -m unittest discover -s tests -v
"""
import os
import sys
import json
import ctypes
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sticky_note as sn


class TestConfig(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_defaults_and_env_override(self):
        os.environ["STICKYNOTE_DONE_KEEP"] = "25"
        os.environ["STICKYNOTE_ALWAYS_ON_TOP"] = "false"
        c = sn.load_config()
        self.assertEqual(c["layout"]["done_keep"], 25)
        self.assertIs(c["app"]["always_on_top"], False)

    def test_config_file_and_underscore_keys(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "c.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"_说明": "x", "app": {"window_title": "自定义", "_注释": "y"}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertEqual(c["app"]["window_title"], "自定义")
        self.assertNotIn("_说明", c)
        self.assertNotIn("_注释", c["app"])

    def test_malformed_config_fallback(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "bad.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{bad json")
        os.environ["STICKYNOTE_CONFIG"] = p
        self.assertEqual(sn.load_config()["app"]["window_title"], "便签")

    def test_sanitize_clamps(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "c.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"app": {"font_size": 0}, "layout": {"item_height": 0,
                       "done_keep": -1}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertEqual(c["app"]["font_size"], 6)
        self.assertEqual(c["layout"]["item_height"], 12)
        self.assertEqual(c["layout"]["done_keep"], 1)


class TestDataLayer(unittest.TestCase):
    def test_parse_items_formats(self):
        self.assertEqual(sn.parse_items("[ ] A\n[x] B\n普通\n"),
                         [{"text": "A", "done": False},
                          {"text": "B", "done": True, "done_ts": 0},
                          {"text": "普通", "done": False}])

    def test_parse_items_with_timestamp(self):
        ts = {sn.ts_key("n.txt", "X"): 12345.0}
        items = sn.parse_items("[x] X\n[ ] Y", ts, "n.txt")
        self.assertEqual(items[0]["done_ts"], 12345.0)
        self.assertNotIn("done_ts", items[1])

    def test_serialize_keeps_order(self):
        items = [{"text": "A", "done": False}, {"text": "X", "done": True},
                 {"text": "B", "done": False}]
        self.assertEqual(sn.serialize_items(items), "[ ] A\n[x] X\n[ ] B\n")
        self.assertEqual(sn.serialize_items([]), "")

    def test_normalize_by_timestamp(self):
        with mock.patch.object(sn, "DONE_KEEP", 2):
            items = [{"text": "早", "done": True, "done_ts": 100},
                     {"text": "中新", "done": True, "done_ts": 300},
                     {"text": "最新", "done": True, "done_ts": 500},
                     {"text": "待办", "done": False}]
            out = sn.normalize_items(items)
            kept = [i["text"] for i in out if i["done"]]
            self.assertEqual(set(kept), {"中新", "最新"})
            self.assertIn("待办", [i["text"] for i in out])

    def test_normalize_legacy_fallback(self):
        with mock.patch.object(sn, "DONE_KEEP", 2):
            items = [{"text": "0", "done": True}, {"text": "1", "done": True},
                     {"text": "2", "done": True}]
            out = sn.normalize_items(items)
            self.assertEqual([i["text"] for i in out], ["1", "2"])

    def test_simple_helpers(self):
        names = ["便签 10.txt", "便签 2.txt", "便签 1.txt"]
        self.assertEqual(sorted(names, key=sn.natural_key),
                         ["便签 1.txt", "便签 2.txt", "便签 10.txt"])
        self.assertEqual(sn.strip_ext("便签 1.TXT"), "便签 1")


class TestBusinessLogic(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(sn, "refresh_checklist"),
                   mock.patch.object(sn, "save_current"),
                   mock.patch.object(sn.user32, "SetWindowTextW", return_value=1)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        sn.G["items"] = []
        sn.G["input_text"] = ""
        sn.G["clicked_item_idx"] = -1
        sn.G["undo_items"] = {}
        sn.G["undo_note"] = None
        sn.G["current"] = "便签 1.txt"

    def test_add_ignores_blank(self):
        sn.add_item(text="   ")
        self.assertEqual(sn.G["items"], [])

    def test_toggle_moves_and_stamps(self):
        sn.G["items"] = [{"text": "A", "done": False}]
        sn.toggle_item(0)
        self.assertTrue(sn.G["items"][0]["done"])
        self.assertGreater(sn.G["items"][0]["done_ts"], 0)
        sn.toggle_item(0)
        self.assertFalse(sn.G["items"][0]["done"])
        self.assertNotIn("done_ts", sn.G["items"][0])

    def test_delete_item_and_undo(self):
        sn.G["items"] = [{"text": "A", "done": False}, {"text": "B", "done": False}]
        sn.delete_item(0)
        self.assertEqual([i["text"] for i in sn.G["items"]], ["B"])
        self.assertTrue(sn.undo_last())
        self.assertEqual([i["text"] for i in sn.G["items"]], ["A", "B"])

    def test_undo_empty(self):
        sn.G["undo_items"] = {}
        sn.G["undo_note"] = None
        self.assertFalse(sn.undo_last())

    def test_undo_stack_limit(self):
        for _ in range(25):
            sn.push_undo(lambda: None)
        self.assertEqual(len(sn.G["undo_items"]["便签 1.txt"]), 20)

    def test_undo_isolated_per_note(self):
        sn.G["items"] = [{"text": "A", "done": False}]
        sn.delete_item(0)
        sn.G["current"] = "便签 2.txt"          # 切到别的便签
        sn.G["items"] = []
        self.assertFalse(sn.undo_last())        # 不应撤销别的便签的删除
        sn.G["current"] = "便签 1.txt"
        self.assertTrue(sn.undo_last())
        self.assertEqual([i["text"] for i in sn.G["items"]], ["A"])

    def test_pending_insert_pos(self):
        sn.G["items"] = [{"text": "A", "done": False},
                         {"text": "X", "done": True}]
        self.assertEqual(sn._pending_insert_pos(), 1)


class TestConstants(unittest.TestCase):
    def test_listbox_message_ids(self):
        self.assertEqual(sn.LB_SETCURSEL, 0x0186)
        self.assertEqual(sn.LB_GETTOPINDEX, 0x018E)
        self.assertEqual(sn.LB_SETTOPINDEX, 0x0197)

    def test_autostart_command_shape(self):
        # 不依赖发行版是否带 pythonw，只校验"解释器 + 脚本"两段带引号路径
        cmd = sn.autostart_command()
        self.assertGreaterEqual(cmd.count('"'), 4)
        self.assertIn("sticky_note.py", cmd)

    def test_backup_keeps_latest(self):
        d = tempfile.mkdtemp()
        stamps = iter("t%02d" % i for i in range(10))
        with mock.patch.object(sn, "NOTES_DIR", d), \
             mock.patch.object(sn, "BACKUP_DIR", os.path.join(d, ".backup")), \
             mock.patch.object(sn, "BACKUP_KEEP", 2), \
             mock.patch.object(sn.time, "strftime", side_effect=lambda _f: next(stamps)):
            for i in range(5):
                sn.write_note("n.txt", "v%d\n" % i)
            bdir = os.path.join(d, ".backup")
            files = sorted(os.listdir(bdir))
            # 5 次写入产生 4 次备份（首次无旧文件），仅保留最近 2 份
            self.assertEqual(files, ["n.t02.bak", "n.t03.bak"])
            with open(os.path.join(d, "n.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "v4\n")

    def test_char_width_cached(self):
        sn.user32.GetDC.argtypes = [ctypes.c_void_p]
        sn.user32.GetDC.restype = ctypes.c_void_p
        sn.user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        sn.G.pop("char_w", None)
        hdc = sn.user32.GetDC(None)
        try:
            w1 = sn._char_width(hdc, "字")
            w2 = sn._char_width(hdc, "字")
            self.assertEqual(w1, w2)
            self.assertIn("字", sn.G["char_w"])
        finally:
            sn.user32.ReleaseDC(None, hdc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
