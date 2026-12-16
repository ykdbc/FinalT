#!/usr/bin/env python3
"""Keep VERSION, the web brand, and the latest README release in sync.

Version digits roll at 9: v0.0.9 -> v0.1.0 -> ... -> v1.0.0.
Only the three versioned files are read or updated. No git commands, package
installation, configuration loading, or environment changes are performed.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

_VERSION_RE = re.compile(r"v(0|[1-9][0-9]*)\.([0-9])\.([0-9])")
_HISTORY_RE = re.compile(r"^##[ \t]+版本记录[ \t]*(?=\r?$)", re.MULTILINE)
_RELEASE_RE = re.compile(
    r"###[ \t]+(v(?:0|[1-9][0-9]*)\.[0-9]\.[0-9])[ \t]*·[ \t]*"
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})[ \t]*(?:\r?\n|$)"
)
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})


class ReleaseError(ValueError):
    """A useful validation error that can be shown without a traceback."""


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: str) -> "Version":
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ReleaseError("版本必须为 v主版本.次版本.修订版；后两位各为 0–9，例如 v0.0.1")
        return cls(*(int(part) for part in match.groups()))

    def next(self) -> "Version":
        major, rest = divmod(self.major * 100 + self.minor * 10 + self.patch + 1, 100)
        minor, patch = divmod(rest, 10)
        return Version(major, minor, patch)

    def __str__(self) -> str:
        return f"v{self.major}.{self.minor}.{self.patch}"


class _BrandVersion(HTMLParser):
    """Find only a version span inside a brand container, preserving markup."""

    def __init__(self, source: str):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.offsets = [0]
        for line in source.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.stack: list[tuple[str, bool]] = []
        self.pending: int | None = None
        self.spans: list[tuple[int, int]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if self.pending is not None:
            raise ReleaseError('web/index.html 的 brand 版本 span 必须只包含版本文字')
        classes = set((dict(attrs).get("class") or "").split())
        if tag == "span" and "version" in classes and any(brand for _, brand in self.stack):
            self.pending = self._offset() + len(self.get_starttag_text())
        if tag not in _VOID_TAGS:
            self.stack.append((tag, "brand" in classes))

    def handle_endtag(self, tag):
        if self.pending is not None and tag == "span":
            self.spans.append((self.pending, self._offset()))
            self.pending = None
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


def html_version(source: str) -> tuple[Version, int, int]:
    parser = _BrandVersion(source)
    parser.feed(source)
    parser.close()
    if parser.pending is not None or len(parser.spans) != 1:
        raise ReleaseError('web/index.html 必须有且仅有一个位于 class="brand" 内的 class="version" span')
    start, end = parser.spans[0]
    raw = source[start:end]
    text = raw.strip()
    version = Version.parse(text)
    start += len(raw) - len(raw.lstrip())
    return version, start, start + len(text)


def history_version(source: str) -> tuple[Version, int, str]:
    headings = list(_HISTORY_RE.finditer(source))
    if len(headings) != 1:
        raise ReleaseError('README.md 必须有且仅有一个“## 版本记录”标题')
    heading = headings[0]
    tail = source[heading.end():]
    stripped = tail.lstrip("\r\n")
    match = _RELEASE_RE.match(stripped)
    if match is None:
        raise ReleaseError('README.md 的“## 版本记录”后必须紧接“### v0.0.1 · YYYY-MM-DD”格式的最新记录')
    version = Version.parse(match[1])
    try:
        date.fromisoformat(match[2])
    except ValueError as exc:
        raise ReleaseError("README.md 最新版本记录的日期无效") from exc
    newline = "\r\n" if "\r\n" in source else "\n"
    return version, heading.end(), newline


def _read(path: Path) -> str:
    if path.is_symlink():
        raise ReleaseError(f"拒绝更新符号链接：{path.name}")
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise ReleaseError(f"无法读取 UTF-8 文件：{path}") from exc


def read_version(root: Path) -> Version:
    return Version.parse(_read(root / "VERSION").strip())


def check(root: Path) -> tuple[Version, dict[Path, str], tuple[int, int], int, str]:
    files = {root / name: _read(root / name) for name in ("VERSION", "web/index.html", "README.md")}
    version = Version.parse(files[root / "VERSION"].strip())
    web, start, end = html_version(files[root / "web/index.html"])
    readme, history_end, newline = history_version(files[root / "README.md"])
    if web != version or readme != version:
        raise ReleaseError(f"版本不同步：VERSION={version}，网页={web}，README 最新记录={readme}；未修改文件")
    return version, files, (start, end), history_end, newline


def _stage(path: Path, content: bytes) -> Path:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.release-", dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), stat.S_IMODE(path.stat().st_mode))
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        return staged
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def write_transaction(changes: dict[Path, str]) -> None:
    """Stage all writes first; restore completed replacements on commit failure."""
    staged: dict[Path, Path] = {}
    originals: dict[Path, Path] = {}
    replaced: list[Path] = []
    recovery: set[Path] = set()
    try:
        for path, content in changes.items():
            originals[path] = _stage(path, path.read_bytes())
            staged[path] = _stage(path, content.encode("utf-8"))
        try:
            for path, temporary in staged.items():
                os.replace(temporary, path)
                replaced.append(path)
        except OSError as exc:
            failures = []
            for path in reversed(replaced):
                try:
                    os.replace(originals[path], path)
                except OSError:
                    recovery.add(originals[path])
                    failures.append(f"{path}（原文件备份：{originals[path]}）")
            if failures:
                raise ReleaseError("更新失败，以下文件自动恢复失败，请检查：" + ", ".join(failures)) from exc
            raise ReleaseError("写入失败，已恢复原文件；版本未递增") from exc
    finally:
        for temporary in [*staged.values(), *originals.values()]:
            if temporary not in recovery:
                temporary.unlink(missing_ok=True)


def release(root: Path, notes: list[str], today: date | None = None) -> Version:
    cleaned = [note.strip() for note in notes]
    if not cleaned or any(not note or any(ord(character) < 32 and character not in "\n\t" for character in note) for note in cleaned):
        raise ReleaseError("--note 必须提供非空改动说明，且不能包含控制字符")
    current, files, (start, end), history_end, newline = check(root)
    new = current.next()
    web = root / "web/index.html"
    readme = root / "README.md"
    files[root / "VERSION"] = str(new) + "\n"
    files[web] = files[web][:start] + str(new) + files[web][end:]
    bullets = []
    for note in cleaned:
        first, *rest = note.splitlines()
        bullets.append("- " + first + "".join(newline + "  " + line for line in rest))
    entry = f"### {new} · {(today or date.today()).isoformat()}" + newline * 2 + newline.join(bullets)
    files[readme] = files[readme][:history_end] + newline * 2 + entry + newline * 2 + files[readme][history_end:].lstrip("\r\n")
    write_transaction(files)
    return new


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 VERSION、网页品牌版本与 README 最新版本记录；不运行 git、不更改环境")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="仓库根目录；默认脚本所在 scripts/ 的上级")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--check", action="store_true", help="检查三个文件的版本同步，不写入")
    actions.add_argument("--next", action="store_true", help="只根据 VERSION 打印下一版，不写入")
    actions.add_argument("--note", action="append", metavar="改动", help="递增一版并同步三个文件；可重复提供多条说明，一次执行只递增一版")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        if args.next:
            print(read_version(root).next())
        elif args.check:
            version, *_ = check(root)
            print(f"版本同步：{version}")
        else:
            print(f"已更新至 {release(root, args.note)}")
    except (ReleaseError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
