#!/usr/bin/env python3
"""Read only the private Live transcript logs. No app startup or network calls."""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BEIJING = timezone(timedelta(hours=8))
KINDS = {"user": "用户", "assistant": "助手", "tool_start": "工具开始", "tool_result": "工具结果",
         "commentary": "结果转交", "audio_timing": "音频计时", "session_end": "会话结束"}
STATUS = {"ok", "error", "superseded", "failed", "forwarded", "already_announced", "ended",
          "closed", "disconnected"}
NUMBERS = ("current_turn", "elapsed_ms", "start_ms", "end_ms", "underruns", "underrun_ms",
           "max_gap_ms", "queue_ms", "jitter_reserve_ms", "ima_packets", "pcm_packets", "audio_payload_bytes",
           "repaired_packets")
# The writer redacts before storage. Also suppress credential-shaped legacy
# utterances at display time, without loading .env or importing the server.
SENSITIVE = re.compile(
    r"(?i)sk-[a-z0-9_-]{6,}|(?:bearer|basic)\s+\S+|eyJ[\w-]+\.[\w-]+\.[\w-]+|"
    r"(?:authorization|api[ _-]?key|token|password|passcode|secret|pin|baidu_map_ak|tesla_gpt_session)"
    r"[\"']?\s*[:=：]|(?:密码|密钥|验证码|确认执行|确认编号|确认码|访问码|登录码)(?:是|为|[\s:：])*"
    r"(?:[a-z0-9〇零一二三四五六七八九幺两_-][\s、，,]*){4,}"
)


def _number(value):
    return type(value) is int and 0 <= value < 10**18


def _row(event):
    if not isinstance(event, dict):
        return None
    kind, session = event.get("kind"), event.get("session")
    if (not isinstance(kind, str) or kind not in KINDS or not isinstance(session, str)
            or not re.fullmatch("[0-9a-f]{8}", session) or not isinstance(event.get("timestamp"), str)
            or not _number(event.get("turn")) or not _number(event.get("seq"))):
        return None
    stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        return None
    row = dict(timestamp=stamp.astimezone(BEIJING), session=session, turn=event["turn"],
               seq=event["seq"], kind=kind)
    if kind in ("user", "assistant"):
        text = event.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        # Keep each record on a single terminal line, even for pasted input.
        text = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]", " ", text)
        text.encode("utf-8")  # Reject invalid surrogate escapes in damaged JSON.
        row["text"] = "[已隐藏敏感内容]" if SENSITIVE.search(text) else text
    tool, status = event.get("tool"), event.get("status")
    if isinstance(tool, str) and re.fullmatch("[a-z][a-z_0-9]{0,63}", tool):
        row["tool"] = tool
    if isinstance(status, str) and status in STATUS:
        row["status"] = status
    row.update((name, event[name]) for name in NUMBERS if _number(event.get(name)))
    return row


def records(directory, *, day=None, start=None, end=None, session=None, turn=None):
    rows = []
    for path in directory.iterdir():
        if (not re.fullmatch(r"transcripts\.log(?:\.[0-9]+)?", path.name)
                or path.is_symlink() or not path.is_file()):
            continue
        with path.open("rb") as f:
            for line in f:
                try:
                    row = _row(json.loads(line.decode("utf-8")))
                except (ValueError, OverflowError, RecursionError):
                    continue  # Damaged or still being written.
                if row is None:
                    continue
                stamp = row["timestamp"]
                if ((day and stamp.date() != day) or (start and stamp.time() < start)
                        or (end and stamp.time() > end) or (session and row["session"] != session)
                        or (turn is not None and row["turn"] != turn)):
                    continue
                rows.append(row)
    # Captions may be flushed after a tool event or into the next log file.
    rows.sort(key=lambda r: (r["timestamp"], r["session"], r["seq"]))
    return rows


def _clock(value):
    if not re.fullmatch(r"[0-9]{2}:[0-9]{2}(?::[0-9]{2})?", value):
        raise ValueError
    return time.fromisoformat(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description="查询 Live 对话与事件。北京时间，包含起止分钟或秒。")
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--from", dest="start", type=_clock, metavar="HH:MM[:SS]")
    parser.add_argument("--to", dest="end", metavar="HH:MM[:SS]")
    parser.add_argument("--session", help="8 位十六进制会话编号")
    parser.add_argument("--turn", type=int, help="轮次编号")
    parser.add_argument("--log-dir", type=Path, help="默认使用 APP_LOG_DIR 或项目内 app/data/logs")
    parser.add_argument("--jsonl", action="store_true", help="每行输出一个 JSON 对象")
    args = parser.parse_args(argv)
    if args.session is not None and not re.fullmatch("[0-9a-f]{8}", args.session):
        parser.error("请使用日志中的 8 位小写十六进制会话编号")
    if args.turn is not None and args.turn < 0:
        parser.error("轮次不能为负数")
    end = None
    if args.end is not None:
        try:
            clock = _clock(args.end)
        except ValueError:
            parser.error("结束时间格式应为 HH:MM 或 HH:MM:SS")
        end = clock.replace(second=59 if len(args.end) == 5 else clock.second, microsecond=999999)
    if args.start and end and args.start > end:
        parser.error("起始时间不能晚于结束时间")
    directory = args.log_dir or ROOT / Path(os.getenv("APP_LOG_DIR", "").strip() or "app/data/logs").expanduser()
    try:
        rows = records(directory.expanduser(), day=args.date, start=args.start, end=end,
                       session=args.session, turn=args.turn)
    except OSError as exc:
        print("无法读取对话日志，请检查日志目录和读取权限。", exc.strerror, file=sys.stderr)
        return 1
    if not args.jsonl:
        if not rows:
            print("没有符合条件的对话记录。")
            return 0
        print("北京时间", "会话", "轮次", "角色或事件", "原话或详情", sep="\t")
    for row in rows:
        stamp = row["timestamp"].isoformat()
        if args.jsonl:
            print(json.dumps({**row, "timestamp": stamp}, ensure_ascii=False))
        else:
            details = " ".join(f"{k}={row[k]}" for k in ("tool", "status", *NUMBERS) if k in row)
            print(stamp, row["session"], row["turn"], KINDS[row["kind"]], row.get("text", details), sep="\t")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
