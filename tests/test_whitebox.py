# -*- coding: utf-8 -*-
"""
白盒测试套件 —— 针对 sticky_note.py 的纯逻辑层与关键路径。
运行：python -m unittest discover -s tests -v
"""
import os
import sys
import json
import tempfile
import unittest
from unittest import mock
import ctypes
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sticky_note as sn


def _item(text, done=False):
    return {"text": text, "done": done}


# ===========================================================================
# 1. 配置层
# ===========================================================================
class TestConfig(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_defaults_present(self):
        for sec in ("app", "layout", "colors", "texts"):
            self.assertIn(sec, sn.DEFAULT_CONFIG)
        self.assertEqual(sn.DEFAULT_CONFIG["layout"]["done_keep"], 10)
        self.assertEqual(sn.DEFAULT_CONFIG["app"]["window_title"], "便签")

    def test_env_override_int(self):
        os.environ["STICKYNOTE_DONE_KEEP"] = "25"
        c = sn.load_config()
        self.assertEqual(c["layout"]["done_keep"], 25)
        self.assertIsInstance(c["layout"]["done_keep"], int)

    def test_env_override_bool_true_false(self):
        os.environ["STICKYNOTE_ALWAYS_ON_TOP"] = "false"
        self.assertIs(sn.load_config()["app"]["always_on_top"], False)
        os.environ["STICKYNOTE_ALWAYS_ON_TOP"] = "yes"
        self.assertIs(sn.load_config()["app"]["always_on_top"], True)

    def test_env_override_invalid_int_ignored(self):
        os.environ["STICKYNOTE_DONE_KEEP"] = "not-a-number"
        self.assertEqual(sn.load_config()["layout"]["done_keep"], 10)

    def test_config_file_load_and_merge(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "cfg.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"app": {"window_title": "自定义"},
                       "layout": {"done_keep": 7}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertEqual(c["app"]["window_title"], "自定义")
        self.assertEqual(c["layout"]["done_keep"], 7)
        self.assertEqual(c["app"]["data_dir"], "notes")  # 未覆盖项保留默认

    def test_config_file_malformed_fallback(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "bad.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{ this is not json")
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertEqual(c["app"]["window_title"], "便签")

    def test_underscore_keys_skipped(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "cfg.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"_说明": "x", "app": {"_注释": "y", "window_title": "Z"}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertNotIn("_说明", c)
        self.assertNotIn("_注释", c["app"])
        self.assertEqual(c["app"]["window_title"], "Z")

    def test_env_priority_over_file(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "cfg.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"layout": {"done_keep": 7}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        os.environ["STICKYNOTE_DONE_KEEP"] = "99"
        self.assertEqual(sn.load_config()["layout"]["done_keep"], 99)

    def test_parse_bool_variants(self):
        for v in ("1", "true", "TRUE", "yes", "On"):
            self.assertIs(sn._parse_bool(v), True, v)
        for v in ("0", "false", "no", "off", "", "random"):
            self.assertIs(sn._parse_bool(v), False, v)

    def test_sanitize_clamps_invalid_numbers(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "cfg.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"app": {"font_size": 0, "autosave_ms": -5},
                       "layout": {"done_keep": -1, "item_height": 0,
                                  "checkbox_width": 0}}, f)
        os.environ["STICKYNOTE_CONFIG"] = p
        c = sn.load_config()
        self.assertEqual(c["app"]["font_size"], 6)
        self.assertEqual(c["app"]["autosave_ms"], 1000)
        self.assertEqual(c["layout"]["done_keep"], 1)
        self.assertEqual(c["layout"]["item_height"], 12)
        self.assertEqual(c["layout"]["checkbox_width"], 16)

    def test_data_dir_absolute_preserved(self):
        absdir = os.path.join(tempfile.gettempdir(), "mynotes")
        os.environ["STICKYNOTE_DATA_DIR"] = absdir
        cfg = sn.load_config()
        d = os.path.expanduser(cfg["app"]["data_dir"])
        # 模块级 DATA_DIR 在 import 时已固定，这里重新按同一规则计算验证
        self.assertTrue(os.path.isabs(d))
        self.assertEqual(d, absdir)


# ===========================================================================
# 2. 数据层
# ===========================================================================
class TestDataLayer(unittest.TestCase):
    def test_parse_items_standard(self):
        items = sn.parse_items("[ ] A\n[x] B\n")
        self.assertEqual(items, [_item("A"), _item("B", True)])

    def test_parse_items_legacy_no_prefix(self):
        self.assertEqual(sn.parse_items("普通文本\n[x] 完成"),
                         [_item("普通文本"), _item("完成", True)])

    def test_parse_items_ignores_blank_lines(self):
        self.assertEqual(sn.parse_items("\n[ ] A\n  \n[x] B\n"),
                         [_item("A"), _item("B", True)])

    def test_parse_items_empty(self):
        self.assertEqual(sn.parse_items(""), [])

    def test_serialize_items_order(self):
        items = [_item("已完成", True), _item("未完成", False)]
        self.assertEqual(sn.serialize_items(items), "[ ] 未完成\n[x] 已完成\n")

    def test_serialize_items_empty(self):
        self.assertEqual(sn.serialize_items([]), "")

    def test_serialize_parse_roundtrip(self):
        # 设计如此：序列化会把未完成全部前置、已完成全部后置（非原样往返）
        src = "[ ] A\n[x] B\n[ ] C\n[x] D\n"
        self.assertEqual(sn.serialize_items(sn.parse_items(src)),
                         "[ ] A\n[ ] C\n[x] B\n[x] D\n")
        # 稳定态：按该规则序列化两次结果一致
        once = sn.serialize_items(sn.parse_items(src))
        self.assertEqual(sn.serialize_items(sn.parse_items(once)), once)

    def test_normalize_under_limit_unchanged(self):
        items = [_item("B", True), _item("A", False), _item("D", True)]
        out = sn.normalize_items(items)
        self.assertEqual([i["text"] for i in out], ["B", "A", "D"])

    def test_normalize_over_limit_keeps_newest(self):
        items = [_item("旧%d" % i, True) for i in range(5)] + \
                [_item("新%d" % i, True) for i in range(8)]
        out = sn.normalize_items(items)
        done = [i["text"] for i in out if i["done"]]
        self.assertEqual(len(done), sn.DONE_KEEP)
        # 保留列表中最后 10 个已完成项（最旧的 3 条被移除）
        self.assertEqual(done[0], "旧3")
        self.assertEqual(done[-1], "新7")
        self.assertNotIn("旧0", done)
        self.assertNotIn("旧2", done)

    def test_normalize_works_with_copied_items(self):
        # 修复 id() 脆弱性：item 被复制后仍能正确裁剪
        originals = [_item("完成%d" % i, True) for i in range(12)]
        copies = [dict(it) for it in originals]   # id 全变
        with mock.patch.object(sn, "DONE_KEEP", 10):
            out = sn.normalize_items(copies)
        self.assertEqual(len(out), 10)
        self.assertEqual([i["text"] for i in out], ["完成%d" % i for i in range(2, 12)])

    def test_normalize_keeps_pending_untouched(self):
        items = [_item("待办", False)] + [_item("完成%d" % i, True) for i in range(12)]
        out = sn.normalize_items(items)
        self.assertIn("待办", [i["text"] for i in out])
        self.assertEqual(sum(1 for i in out if i["done"]), sn.DONE_KEEP)

    def test_normalize_exactly_limit(self):
        items = [_item("D%d" % i, True) for i in range(sn.DONE_KEEP)]
        self.assertEqual(len(sn.normalize_items(items)), sn.DONE_KEEP)

    def test_strip_ext_case_insensitive(self):
        self.assertEqual(sn.strip_ext("便签 1.TXT"), "便签 1")

    def test_list_notes_includes_underscore_note(self):
        # 修复：下划线开头的便签不再被误屏蔽
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "_私密便签.txt"), "w", encoding="utf-8") as f:
            f.write("[ ] A\n")
        with mock.patch.object(sn, "NOTES_DIR", d):
            names = sn.list_notes()
        self.assertIn("_私密便签.txt", names)

    def test_strip_ext(self):
        self.assertEqual(sn.strip_ext("便签 1.txt"), "便签 1")

    def test_strip_ext_no_ext(self):
        self.assertEqual(sn.strip_ext("便签 1"), "便签 1")

    def test_strip_ext_empty(self):
        self.assertEqual(sn.strip_ext(""), "")

    def test_natural_key_numeric_order(self):
        names = ["便签 10.txt", "便签 2.txt", "便签 1.txt"]
        self.assertEqual(sorted(names, key=sn.natural_key),
                         ["便签 1.txt", "便签 2.txt", "便签 10.txt"])


# ===========================================================================
# 3. 业务逻辑（mock 掉 Win32 与写盘副作用）
# ===========================================================================
class TestBusinessLogic(unittest.TestCase):
    def setUp(self):
        self.patches = [
            mock.patch.object(sn, "refresh_checklist"),
            mock.patch.object(sn, "save_current"),
            mock.patch.object(sn.user32, "SetWindowTextW", return_value=1),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        sn.G["items"] = []
        sn.G["input_text"] = ""
        sn.G["clicked_item_idx"] = -1
        sn.G["dirty"] = False

    def test_pending_insert_pos_empty(self):
        self.assertEqual(sn._pending_insert_pos(), 0)

    def test_pending_insert_pos_all_pending(self):
        sn.G["items"] = [_item("A"), _item("B")]
        self.assertEqual(sn._pending_insert_pos(), 2)

    def test_pending_insert_pos_with_done(self):
        sn.G["items"] = [_item("A"), _item("B", True), _item("C", True)]
        self.assertEqual(sn._pending_insert_pos(), 1)

    def test_add_item_basic(self):
        sn.add_item(text="新事项")
        self.assertEqual(sn.G["items"], [_item("新事项")])
        self.assertTrue(sn.G["dirty"])

    def test_add_item_empty_text_ignored(self):
        sn.add_item(text="")
        self.assertEqual(sn.G["items"], [])

    def test_add_item_whitespace_ignored(self):
        sn.add_item(text="   ")
        self.assertEqual(sn.G["items"], [])

    def test_add_item_insert_before_done(self):
        sn.G["items"] = [_item("待"), _item("已完成", True)]
        sn.add_item(text="新待")
        self.assertEqual([i["text"] for i in sn.G["items"]],
                         ["待", "新待", "已完成"])

    def test_toggle_item_check_moves_down(self):
        sn.G["items"] = [_item("A"), _item("B")]
        sn.toggle_item(0)
        self.assertEqual([(i["text"], i["done"]) for i in sn.G["items"]],
                         [("B", False), ("A", True)])

    def test_toggle_item_uncheck_moves_up(self):
        sn.G["items"] = [_item("A", False), _item("B", True), _item("C", True)]
        sn.toggle_item(1)  # 取消 B
        self.assertEqual([(i["text"], i["done"]) for i in sn.G["items"]],
                         [("A", False), ("B", False), ("C", True)])

    def test_toggle_item_out_of_range_noop(self):
        sn.G["items"] = [_item("A")]
        sn.toggle_item(99)
        sn.toggle_item(-1)
        self.assertEqual(sn.G["items"], [_item("A")])

    def test_delete_item_basic_others_unchanged(self):
        sn.G["items"] = [_item("A"), _item("B"), _item("C")]
        sn.delete_item(1)
        self.assertEqual([i["text"] for i in sn.G["items"]], ["A", "C"])

    def test_delete_item_out_of_range_noop(self):
        sn.G["items"] = [_item("A")]
        sn.delete_item(5)
        self.assertEqual(sn.G["items"], [_item("A")])

    def test_delete_item_resets_clicked_idx(self):
        sn.G["items"] = [_item("A"), _item("B")]
        sn.G["clicked_item_idx"] = 1
        sn.delete_item(1)
        self.assertEqual(sn.G["clicked_item_idx"], -1)

    def test_commit_items_marks_dirty(self):
        sn.G["dirty"] = False
        sn._commit_items()
        self.assertTrue(sn.G["dirty"])
        sn.refresh_checklist.assert_called_once()
        sn.save_current.assert_called_once()


# ===========================================================================
# 4. 边界与工具
# ===========================================================================
class TestBoundary(unittest.TestCase):
    def test_clamp_window_pos_normal_unchanged(self):
        vx = sn.user32.GetSystemMetrics(sn.SM_XVIRTUALSCREEN)
        vy = sn.user32.GetSystemMetrics(sn.SM_YVIRTUALSCREEN)
        x, y = sn.clamp_window_pos(vx + 100, vy + 100, 300, 200)
        self.assertEqual((x, y), (vx + 100, vy + 100))

    def test_clamp_window_pos_min(self):
        vx = sn.user32.GetSystemMetrics(sn.SM_XVIRTUALSCREEN)
        vy = sn.user32.GetSystemMetrics(sn.SM_YVIRTUALSCREEN)
        x, y = sn.clamp_window_pos(-99999, -99999, 300, 200)
        self.assertEqual(x, vx - 300 + sn.SCREEN_KEEP)
        self.assertEqual(y, vy - 200 + sn.SCREEN_KEEP)

    def test_clamp_window_pos_max(self):
        vx = sn.user32.GetSystemMetrics(sn.SM_XVIRTUALSCREEN)
        vy = sn.user32.GetSystemMetrics(sn.SM_YVIRTUALSCREEN)
        vw = sn.user32.GetSystemMetrics(sn.SM_CXVIRTUALSCREEN)
        vh = sn.user32.GetSystemMetrics(sn.SM_CYVIRTUALSCREEN)
        x, y = sn.clamp_window_pos(99999, 99999, 300, 200)
        self.assertEqual(x, vx + vw - sn.SCREEN_KEEP)
        self.assertEqual(y, vy + vh - sn.SCREEN_KEEP)

    def test_enter_add_debounce(self):
        with mock.patch.object(sn, "add_item") as add:
            sn.G["last_enter_ts"] = 0
            sn._enter_add()
            sn._enter_add()  # 紧邻第二次应被去重
            self.assertEqual(add.call_count, 1)

    def test_enter_add_after_window(self):
        with mock.patch.object(sn, "add_item") as add:
            sn.G["last_enter_ts"] = 0
            sn._enter_add()
            sn.G["last_enter_ts"] -= 1.0  # 模拟超过去重窗口
            sn._enter_add()
            self.assertEqual(add.call_count, 2)

    def test_send_negative_lparam_masked(self):
        # send() 对负数参数应做无符号掩码，不抛异常
        with mock.patch.object(sn.user32, "SendMessageW", return_value=0) as sm:
            sn.send(123, 0x00B1, -1, 0)
            args = sm.call_args[0]
            self.assertEqual(args[2].value, 0xFFFFFFFFFFFFFFFF)


if __name__ == "__main__":
    unittest.main(verbosity=2)
