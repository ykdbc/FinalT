"""Private Live transcript journal. Never publish captions on the shared log socket."""
from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
from pathlib import Path
import re
import threading

from app.core import security
from app.core.config import PROJECT_ROOT, get_setting
from app.core.log_bus import LOG_BACKUP_COUNT, LOG_MAX_BYTES, _PrivateRotatingFileHandler, redact

_ROLES = {"session.input_transcript.delta": "user", "session.output_transcript.delta": "assistant"}
_CREDENTIAL = re.compile(r"(?i)sk-[a-z0-9_-]{8,}|tesla_gpt_session=[^\s;,]+")
_CODE = re.compile(r"(确认执行|验证码|确认编号|确认码|访问码|登录码|密码|密钥)(?:是|为|[\s:：])*"
                   r"(?:[a-zA-Z0-9零〇一二两三四五六七八九幺_-][\s、,，-]*){4,}")
_lock = threading.Lock()
_logger = logging.getLogger("uvicorn.error")


class _PrivateFile(_PrivateRotatingFileHandler):
    def handleError(self, record):
        # logging's default handleError prints the complete record to stderr.
        raise OSError("private transcript write failed") from None


def _save(path, rows):
    with _lock:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        token = ""
        if security.TOKEN_PATH.is_file():
            token = security.TOKEN_PATH.read_text(encoding="utf-8").strip()
        sink = _PrivateFile(path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8")
        try:
            for row in rows:
                if "text" in row:
                    text = redact(row["text"])
                    if token:
                        text = text.replace(token, "[REDACTED]")
                    text = _CREDENTIAL.sub("[REDACTED]", text)
                    row["text"] = _CODE.sub(lambda match: match[1] + "[REDACTED]", text)
                line = json.dumps(row, ensure_ascii=False)
                sink.emit(logging.LogRecord("live.trace", logging.INFO, "", 0, line, (), None))
        finally:
            sink.close()


class LiveTrace:
    """Only model transcript deltas, turn IDs and selected diagnostics enter this journal."""

    def __init__(self, session):
        directory = Path(get_setting("APP_LOG_DIR", "app/data/logs")).expanduser()
        self.path = PROJECT_ROOT / directory / "transcripts.log"
        self.session = session[:8]
        self.seq = 0
        self.pending = {}
        self.queue = asyncio.Queue(maxsize=512)
        self.writer = None
        self.timer = None
        self.warned = False

    def start(self):
        if get_setting("APP_TRANSCRIPT_LOG", "1").lower() not in {"0", "off", "false", "no"}:
            self.writer = asyncio.create_task(self._write())

    def _warn(self):
        if not self.warned:
            self.warned = True
            _logger.warning("Live 转写日志写入异常，部分记录可能缺失 session=%s", self.session)

    async def _write(self):
        while True:
            first = await self.queue.get()
            if first is None:
                return
            batch = [first]
            done = False
            while not self.queue.empty() and len(batch) < 32:
                row = self.queue.get_nowait()
                if row is None:
                    done = True
                    break
                batch.append(row)
            try:
                await asyncio.to_thread(_save, self.path, batch)
            except Exception:
                self._warn()
            if done:
                return

    def _row(self, kind, turn):
        self.seq += 1
        return dict(timestamp=datetime.now().astimezone().isoformat(timespec="milliseconds"),
                    session=self.session, seq=self.seq, turn=turn, kind=kind)

    def _queue(self, row):
        try:
            self.queue.put_nowait(row)
        except asyncio.QueueFull:
            self._warn()

    def event(self, kind, turn, **fields):
        if self.writer:
            self._queue({**self._row(kind, turn), **fields})

    def flush(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        for row in self.pending.values():
            self._queue(row)
        self.pending.clear()

    def observe(self, event, turn):
        if not self.writer:
            return
        role = _ROLES.get(event.get("type"))
        delta = event.get("delta")
        if not role or not isinstance(delta, str) or not delta:
            return
        # Preserve original wording, including late fragments. Don't use the
        # cleaned intent, instruction prompt or the 700-char conversation window.
        old = self.pending.get(role)
        if (any(item["turn"] != turn for item in self.pending.values())
                or (old and len(old["text"]) >= 16384)):
            self.flush()
        if role not in self.pending:
            row = self.pending[role] = {**self._row(role, turn), "text": ""}
            if type(event.get("start_ms")) is int:
                row["start_ms"] = event["start_ms"]
        row = self.pending[role]
        row["text"] += delta
        if type(event.get("end_ms")) is int:
            row["end_ms"] = event["end_ms"]
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(1.5, self.flush)

    async def finish(self, turn, closed):
        if not self.writer:
            return
        self.flush()
        self.event("session_end", turn, status="closed" if closed else "disconnected")
        await self.queue.put(None)
        await self.writer
        self.writer = None
