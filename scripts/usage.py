#!/usr/bin/env python3
"""Read structured USAGE events only. No app startup, credentials or API calls."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BEIJING = timezone(timedelta(hours=8))
TOKENS = ("input_tokens", "cached_tokens", "uncached_tokens", "output_tokens", "total_tokens")
AUDIO = ("live_audio", "place_audio")


def _label(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "unknown"


def _number(value):
    return value if type(value) is int and 0 <= value < 10**18 else None


def _row(event, tz):
    if not isinstance(event, dict) or event.get("source") != "USAGE":
        return None
    usage = event.get("usage")
    if not isinstance(usage, dict) or not isinstance(event.get("timestamp"), str):
        return None
    stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        return None
    # Select fields rather than copying a log entry. Never display message or payload.
    row = {key: _number(usage.get(key)) for key in (*TOKENS, "turn", "elapsed_ms", "http_status")}
    row.update(
        timestamp=stamp.astimezone(tz),
        model=_label(usage.get("model"), r"(?:gpt-|o[1-9]|whisper-)[a-zA-Z0-9._-]{0,80}"),
        purpose=_label(usage.get("purpose"), r"live_tool|live_response|live_audio|realtime|place_audio|place_extract|"
                       r"single_place|trip_destination|trip_route|trip_followup|web_search|router_[a-z]+"),
        status=_label(usage.get("status"), r"completed|failed|timeout|unfinished|unconfirmed|incomplete|cancelled|canceled|invalid_response"),
        request=_label(usage.get("request"), r"[0-9a-f]{16}"),
        delegation=_label(usage.get("delegation"), r"[0-9a-f]{16}"),
        tool=_label(usage.get("tool"), r"[a-z][a-z_0-9]{0,60}"),
        session=_label(usage.get("session"), r"[0-9a-f]{8}"),
    )
    seconds = usage.get("seconds")
    row["seconds"] = seconds if type(seconds) in (int, float) and 0 <= seconds <= 1e9 else None
    inp, cached = row["input_tokens"], row["cached_tokens"]
    if inp is None or cached is None or cached > inp:
        row["cached_tokens"] = row["uncached_tokens"] = None
    else:
        row["uncached_tokens"] = inp - cached
    return row


def records(directory, tz, start=None, end=None, model="", purpose="", session=""):
    files = [p for p in directory.iterdir() if re.fullmatch(r"events\.log(?:\.\d+)?", p.name)
             and not p.is_symlink() and p.is_file()]
    for path in sorted(files, key=lambda p: int(p.suffix[1:]) if p.suffix != ".log" else 0, reverse=True):
        with path.open(encoding="utf-8", errors="replace") as file:
            for line in file:
                try:
                    row = _row(json.loads(line), tz)
                except (ValueError, OverflowError, RecursionError):
                    continue  # An in-progress final line cannot invalidate older events.
                if row is None:
                    continue
                day = row["timestamp"].date()
                if ((start and day < start) or (end and day > end)
                        or not row["model"].startswith(model) or (purpose and row["purpose"] != purpose)
                        or (session and row["session"] != session)):
                    continue
                yield row


def summarize(rows):
    groups = defaultdict(Counter)
    for row in rows:
        for purpose in (row["purpose"], "合计"):
            stats = groups[row["model"], purpose]
            stats["requests"] += 1
            if row["status"] != "completed":
                stats["not_completed"] += 1
            if row["purpose"] not in AUDIO or any(row[k] is not None for k in TOKENS):
                for key in TOKENS:
                    if row[key] is None:
                        stats[key + "_missing"] += 1
                    else:
                        stats[key] += row[key]
                if row["cached_tokens"] is not None:
                    stats["cache_known_input"] += row["input_tokens"]
            if row["purpose"] in AUDIO or row["seconds"] is not None:
                key = "seconds" if row["status"] == "completed" else "unconfirmed_seconds"
                if row["seconds"] is None:
                    stats[key + "_missing"] += 1
                else:
                    stats[key] += row["seconds"]
    return groups


def metric(stats, key):
    missing = stats[key + "_missing"]
    value = stats[key]
    known = str(round(value, 3)) if key in stats else ""
    return (known + f"（未知{missing}条）") if missing else known or "—"


def hit_rate(stats):
    total = stats["cache_known_input"]
    return f"{stats['cached_tokens'] / total:.2%}" if total else "未知"


def main(argv=None):
    parser = argparse.ArgumentParser(description="按用量事件记录日期查询，默认北京时间，起止日期均包含在内。")
    parser.add_argument("--from", type=date.fromisoformat, dest="start", metavar="YYYY-MM-DD")
    parser.add_argument("--to", type=date.fromisoformat, dest="end", metavar="YYYY-MM-DD")
    parser.add_argument("--utc", action="store_true", help="按 UTC 筛选和显示")
    parser.add_argument("--model", default="", help="模型名前缀，如 gpt-4.1-mini")
    parser.add_argument("--purpose", default="", help="用途名称，如 trip_route")
    parser.add_argument("--session", default="", help="日志中的 8 位会话编号")
    parser.add_argument("--details", action="store_true", help="先列出脱敏逐次用量")
    parser.add_argument("--log-dir", type=Path, help="默认使用 APP_LOG_DIR 或项目内 app/data/logs")
    args = parser.parse_args(argv)
    if args.start and args.end and args.start > args.end:
        parser.error("起始日期不能晚于结束日期")
    directory = args.log_dir or ROOT / Path(os.getenv("APP_LOG_DIR", "").strip() or "app/data/logs").expanduser()
    rows = records(directory.expanduser(), timezone.utc if args.utc else BEIJING,
                   args.start, args.end, args.model, args.purpose, args.session)
    print("UTC" if args.utc else "北京时间", "· 命中率仅按已知缓存数据的输入 Token 计算，未确认秒数单列。")
    if args.details:
        fields = ("model", "purpose", "session", "turn", "request", "delegation", "tool", "status",
                  "http_status", "elapsed_ms", *TOKENS, "seconds")
        print("time", *fields, sep="\t")

        def details(source):
            for row in source:
                print(row["timestamp"].isoformat(), *(row[k] if row[k] is not None else "未知" for k in fields), sep="\t")
                yield row

        rows = details(rows)
    try:
        groups = summarize(rows)
    except OSError as exc:
        print("无法读取用量日志，请检查日志目录和读取权限。", exc.strerror, file=sys.stderr)
        return 1
    if not groups:
        print("没有符合条件的用量记录。")
        return 0
    print("模型", "用途", "请求", "未完成", "输入", "缓存", "未缓存", "输出", "总Token", "命中率", "已确认秒", "未确认秒", sep="\t")
    for (model, purpose), stats in sorted(groups.items()):
        print(model, purpose, stats["requests"], stats["not_completed"], *(metric(stats, k) for k in TOKENS),
              hit_rate(stats), metric(stats, "seconds"), metric(stats, "unconfirmed_seconds"), sep="\t")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
