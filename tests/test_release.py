"""All release mutations use TemporaryDirectory, never the actual project."""
from datetime import date
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release.py"
spec = importlib.util.spec_from_file_location("release_under_test", SCRIPT)
release = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = release
spec.loader.exec_module(release)


class VersionTests(unittest.TestCase):
    def test_decimal_rollovers_and_unbounded_major(self):
        for current, expected in (("v0.0.1", "v0.0.2"), ("v0.0.9", "v0.1.0"),
                                  ("v0.9.9", "v1.0.0"), ("v9.9.9", "v10.0.0"),
                                  ("v10.9.9", "v11.0.0")):
            with self.subTest(current=current):
                self.assertEqual(str(release.Version.parse(current).next()), expected)

    def test_rejects_ambiguous_or_invalid_versions(self):
        for value in ("0.0.1", "v00.0.1", "v0.10.0", "v0.0.10", "v-1.0.0", "v1.2", "v1.2.3-extra", "v1.2.3\n"):
            with self.subTest(value=value), self.assertRaises(release.ReleaseError):
                release.Version.parse(value)


class ReleaseFilesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="tesla-release-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "web").mkdir()
        (self.root / "scripts").mkdir()
        self.script = self.root / "scripts" / "release.py"
        shutil.copyfile(SCRIPT, self.script)
        (self.root / "VERSION").write_text("v0.0.1\n", encoding="utf-8")
        (self.root / "web/index.html").write_text(
            '<!doctype html><title>保留的标题</title><div class="brand">Tesla GPT Live '
            '<span class="version">v0.0.1</span></div>\n<footer>do not change v0.0.1</footer>\n', encoding="utf-8")
        (self.root / "README.md").write_text(
            '# Tesla GPT Live\n\n正文含历史文字 v0.0.1。\n\n## 版本记录\n\n'
            '### v0.0.1 · 2026-12-13\n\n- 首次发布\n\n## 部署\n\n保留部署说明。\n', encoding="utf-8")
        (self.root / ".env").write_text("DO_NOT_TOUCH=test-value\n", encoding="utf-8")
        (self.root / ".access-token").write_text("test-only-sentinel\n", encoding="utf-8")

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file()}

    def cli(self, *arguments):
        return subprocess.run([sys.executable, str(self.script), *arguments], cwd=self.root / "web",
                              text=True, capture_output=True, check=False)

    def test_check_default_root_is_script_parent_and_is_read_only(self):
        before = self.snapshot()
        result = self.cli("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("版本同步：v0.0.1", result.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_next_prints_only_and_never_writes(self):
        for current, expected in (("v0.0.1", "v0.0.2"), ("v0.0.9", "v0.1.0"),
                                  ("v0.9.9", "v1.0.0"), ("v9.9.9", "v10.0.0")):
            with self.subTest(current=current):
                (self.root / "VERSION").write_text(current + "\n", encoding="utf-8")
                before = self.snapshot()
                result = self.cli("--next")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected + "\n")
                self.assertEqual(self.snapshot(), before)

    def test_repeated_release_syncs_three_files_and_preserves_previous_notes(self):
        before = self.snapshot()
        first = self.cli("--note", "修复导航候选选择")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual((self.root / "VERSION").read_text(), "v0.0.2\n")
        second = self.cli("--note", "改进空调温度读取")
        self.assertEqual(second.returncode, 0, second.stderr)
        version, *_ = release.check(self.root)
        self.assertEqual(str(version), "v0.0.3")
        readme = (self.root / "README.md").read_text()
        self.assertLess(readme.index("### v0.0.3"), readme.index("### v0.0.2"))
        self.assertLess(readme.index("### v0.0.2"), readme.index("### v0.0.1"))
        self.assertIn("- 修复导航候选选择", readme)
        self.assertIn("- 改进空调温度读取", readme)
        self.assertIn("- 首次发布", readme)
        self.assertIn("正文含历史文字 v0.0.1。", readme)
        self.assertIn("## 部署\n\n保留部署说明。", readme)
        web = (self.root / "web/index.html").read_text()
        self.assertIn('<span class="version">v0.0.3</span>', web)
        self.assertIn("do not change v0.0.1", web)
        self.assertIn("保留的标题", web)
        after = self.snapshot()
        changed = {name for name in before if before[name] != after[name]}
        self.assertEqual(changed, {"VERSION", "web/index.html", "README.md"})
        self.assertEqual(set(before), set(after), "temporary stage files must be removed")

    def test_multiple_note_flags_make_one_release_with_both_notes(self):
        result = self.cli("--note", "第一项改动", "--note", "第二项改动")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(str(release.check(self.root)[0]), "v0.0.2")
        text = (self.root / "README.md").read_text()
        self.assertIn("- 第一项改动\n- 第二项改动", text)

    def test_requested_rollovers_update_all_files(self):
        for old, new in (("v0.0.9", "v0.1.0"), ("v0.9.9", "v1.0.0"), ("v9.9.9", "v10.0.0")):
            with self.subTest(old=old):
                for name in ("VERSION", "web/index.html", "README.md"):
                    path = self.root / name
                    text = path.read_text().replace("v0.0.1", old)
                    # The previous iteration may have another latest version.
                    if name == "VERSION":
                        text = old + "\n"
                    elif name == "web/index.html":
                        _, start, end = release.html_version(text)
                        text = text[:start] + old + text[end:]
                    else:
                        latest, _, _ = release.history_version(text)
                        text = text.replace("### " + str(latest), "### " + old, 1)
                    path.write_text(text, encoding="utf-8")
                result = release.release(self.root, ["递进测试"], today=date(2026, 12, 13))
                self.assertEqual(str(result), new)
                self.assertEqual(str(release.check(self.root)[0]), new)

    def test_release_date_and_multiline_note_are_stable(self):
        release.release(self.root, ["一行说明\n另一行\n### 不是新版本标题"], today=date(2026, 12, 13))
        text = (self.root / "README.md").read_text()
        self.assertIn("### v0.0.2 · 2026-12-13\n\n- 一行说明\n  另一行\n  ### 不是新版本标题", text)
        self.assertEqual(str(release.check(self.root)[0]), "v0.0.2")

    def test_mismatch_blocks_release_before_any_mutation(self):
        path = self.root / "web/index.html"
        path.write_text(path.read_text().replace('>v0.0.1</span>', '>v0.0.2</span>'), encoding="utf-8")
        before = self.snapshot()
        for arguments in (("--check",), ("--note", "不能覆盖漂移")):
            result = self.cli(*arguments)
            self.assertEqual(result.returncode, 1)
            self.assertIn("版本不同步", result.stderr)
            self.assertEqual(self.snapshot(), before)

    def test_empty_note_is_rejected_without_writes(self):
        before = self.snapshot()
        result = self.cli("--note", "   ")
        self.assertEqual(result.returncode, 1)
        self.assertIn("非空", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_malformed_or_missing_history_and_html_do_not_write(self):
        for target, replacement in (("README.md", "# no history\n"),
                                    ("README.md", "## 版本记录\n\n### v0.0.1 · 2026-99-99\n"),
                                    ("web/index.html", '<span class="version">v0.0.1</span>'),
                                    ("web/index.html", '<div class="brand"><span class="version">v0.0.1</span><span class="version">v0.0.1</span></div>')):
            with self.subTest(target=target, replacement=replacement):
                path = self.root / target
                original = path.read_bytes()
                path.write_text(replacement, encoding="utf-8")
                before = self.snapshot()
                result = self.cli("--note", "不能更新无效模板")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(self.snapshot(), before)
                path.write_bytes(original)

    def test_crlf_and_html_attributes_are_preserved(self):
        path = self.root / "README.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        web = self.root / "web/index.html"
        web.write_text("<div class='brand extra'>Tesla GPT Live <span data-purpose='display' class='version badge'>  v0.0.1  </span></div>\n", encoding="utf-8")
        release.release(self.root, ["兼容模板"], today=date(2026, 12, 13))
        self.assertIn("class='version badge'>  v0.0.2  </span>", web.read_text())
        raw = path.read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertIn("### v0.0.2 · 2026-12-13".encode(), raw)
        self.assertEqual(str(release.check(self.root)[0]), "v0.0.2")

    def test_file_modes_are_preserved(self):
        targets = [self.root / name for name in ("VERSION", "web/index.html", "README.md")]
        for path, mode in zip(targets, (0o640, 0o644, 0o600)):
            path.chmod(mode)
        before = {path: path.stat().st_mode for path in targets}
        release.release(self.root, ["保留权限"], today=date(2026, 12, 13))
        self.assertEqual({path: path.stat().st_mode for path in targets}, before)

    def test_failed_second_replace_restores_first_file(self):
        before = self.snapshot()
        original_replace = os.replace
        calls = 0
        def fail_once(source, target):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated second commit failure")
            return original_replace(source, target)
        with patch.object(release.os, "replace", side_effect=fail_once):
            with self.assertRaisesRegex(release.ReleaseError, "已恢复原文件"):
                release.release(self.root, ["失败后恢复"], today=date(2026, 12, 13))
        self.assertEqual(self.snapshot(), before)

    def test_failed_rollback_keeps_a_recoverable_original_backup(self):
        original = (self.root / "VERSION").read_bytes()
        real_replace = os.replace
        calls = 0
        def fail_commit_and_restore(source, target):
            nonlocal calls
            calls += 1
            if calls in (2, 3):
                raise OSError("simulated commit and rollback failure")
            return real_replace(source, target)
        with patch.object(release.os, "replace", side_effect=fail_commit_and_restore):
            with self.assertRaisesRegex(release.ReleaseError, "原文件备份"):
                release.release(self.root, ["故障恢复"], today=date(2026, 12, 13))
        backups = list(self.root.glob(".VERSION.release-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original)

    def test_staging_failure_leaves_all_targets_unchanged(self):
        before = self.snapshot()
        original_stage = release._stage
        calls = 0
        def fail_once(path, content):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise OSError("simulated staging failure")
            return original_stage(path, content)
        with patch.object(release, "_stage", side_effect=fail_once):
            with self.assertRaises(OSError):
                release.release(self.root, ["暂存失败"], today=date(2026, 12, 13))
        self.assertEqual(self.snapshot(), before)

    def test_explicit_root_override(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), "--check"],
                                cwd=self.root / "web", text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mutually_exclusive_cli_actions_are_rejected_without_writes(self):
        before = self.snapshot()
        result = self.cli("--check", "--note", "无效组合")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
