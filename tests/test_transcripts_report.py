"""Offline transcript CLI tests using only temporary private fixtures."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts import transcripts


def event(at="2026-12-15T22:50:00+08:00", **values):
    row = dict(timestamp=at, session="deadbeef", turn=1, kind="user", text="去迎春街", seq=1)
    row.update(values)
    return json.dumps(row)


class TranscriptsReportTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)

    def write(self, *lines, name="transcripts.log"):
        path = self.logs / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def cli(self, *args):
        out = io.StringIO()
        with patch.dict(os.environ, {"APP_LOG_DIR": str(self.logs)}), redirect_stdout(out):
            self.assertEqual(transcripts.main(args), 0)
        return out.getvalue()

    def test_sort_original_time_and_sequence_across_rotations(self):
        self.write(event("2026-12-14T16:01:00Z", seq=5), event("2026-12-14T16:00:00Z", seq=2),
                   event("2026-12-14T15:59:59Z", seq=0), name="transcripts.log.2")
        self.write(event("2026-12-15T00:00:59.999+08:00", seq=4), name="transcripts.log.1")
        self.write(event("2026-12-15T00:00:00+08:00"), event("2026-12-15T00:00:01.500+08:00", seq=3))
        data = self.cli("--date", "2026-12-15", "--from", "00:00", "--to", "00:00", "--jsonl")
        rows = [json.loads(line) for line in data.splitlines()]
        self.assertEqual([r["seq"] for r in rows], [1, 2, 3, 4])
        self.assertEqual(rows[1]["timestamp"], "2026-12-15T00:00:00+08:00")
        data = self.cli("--from", "00:00:01", "--to", "00:00:01", "--jsonl")
        self.assertEqual(json.loads(data)["seq"], 3)

    def test_beijing_time_role_session_and_turn_filters(self):
        self.write(event(turn=0), event(turn=0, kind="assistant", text="上午好", seq=2),
                   event(turn=0, kind="tool_result", tool="navigate_place", status="ok", elapsed_ms=876, seq=3),
                   event(turn=0, kind="audio_timing", underruns=4, underrun_ms=512, max_gap_ms=222, queue_ms=92,
                         seq=4), event(turn=9, text="另一轮"), event(turn=0, session="abcdef12", text="不同会话"))
        text = self.cli("--session", "deadbeef", "--turn", "0", "--log-dir", str(self.logs))
        self.assertIn("2026-12-15T22:50:00+08:00\tdeadbeef\t0\t用户\t去迎春街", text)
        self.assertIn("助手\t上午好", text)
        self.assertIn("工具结果\ttool=navigate_place status=ok elapsed_ms=876", text)
        self.assertIn("underruns=4 underrun_ms=512 max_gap_ms=222 queue_ms=92", text)
        self.assertNotIn("另一轮", text)
        self.assertNotIn("不同会话", text)
        self.assertEqual(self.cli("--turn", "11", "--jsonl"), "")
        self.assertIn("没有符合条件", self.cli("--session", "abcdabcd"))

    def test_excludes_other_logs_symlinks_malformed_lines_and_extra_fields(self):
        other = self.write(event(text="无关内容"), name="events.log")
        (self.logs / "transcripts.log.4").symlink_to(other)
        self.write(event(text="其他备份"), name="transcripts.log.old")
        p = self.write("null", "[1]", "{", event(at="bad"), event(at="2026-12-15T12:00:00"),
                       event(kind=["user"]), event(seq=True), event(turn=-1), event(session="invalid"),
                       event(text={}), event(text="\ud800"), event(kind="unknown"), event(kind="tool_start",
                             tool="search_web", text="private", status="private", elapsed_ms=True,
                             prompt="private", data={"access_token": "private"}, current_turn=2),
                       event(seq=2, kind="commentary", tool="private?", status="forwarded", text="private"),
                       event(seq=3, kind="session_end", status="disconnected", text="private"))
        with p.open("ab") as file:
            file.write(b'{"text":"\xff"}\n{"timestamp":')
        data = self.cli("--jsonl")
        rows = [json.loads(line) for line in data.splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertEqual(set(rows[0]), {"timestamp", "kind", "session", "turn", "seq", "tool", "current_turn"})
        self.assertEqual(rows[1]["status"], "forwarded")
        self.assertEqual(rows[2]["status"], "disconnected")
        self.assertNotIn("private", data)
        self.assertNotIn("private", self.cli())

    def test_credential_and_console_safety_in_both_formats(self):
        self.write(event(text="Authorization: Bearer do-not-show"),
                   event(text="接口 KEY sk-do-not-show"), event(text="验证码是123456"),
                   event(text="确认执行一二三四五六"), event(text="你好\n\t\x1b[32m朋友"),
                   event(text="登录码是7、8、9、0"), event(text="tesla_gpt_session=do-not-show"))
        for data in (self.cli(), self.cli("--jsonl")):
            self.assertIn("你好", data)
            self.assertIn("朋友", data)
            for value in ("do-not-show", "123456", "一二三四五六", "7、8、9、0", "\x1b"):
                self.assertNotIn(value, data)
        self.assertEqual(len(self.cli("--jsonl").splitlines()), 7)

    def test_invalid_filters_and_missing_directory(self):
        for args in (("--turn", "-1"), ("--session", "abc"), ("--date", "2026-13-15"), ("--from", "1:30"),
                     ("--to", "24:00"), ("--from", "10:20:00", "--to", "10:19")):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                transcripts.main(args)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(transcripts.main(["--log-dir", str(self.logs / "missing")]), 1)
