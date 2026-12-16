"""Business events shared by the live console and persistent server logs."""
import asyncio
import json
import logging
import os
import re
import time
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import WebSocket

from app.core.config import PROJECT_ROOT, SECRET_KEYS

LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 5
_REDACTED = "[REDACTED]"
# Accept JSON, Python dicts, HTTP headers and URL query parameters. Keep the
# key so failures remain diagnosable, but never keep its credential value.
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(?P<prefix>[\"']?\b(?:authorization|(?:[a-z0-9]+[_-])*"
    r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|"
    r"client[_-]?secret|token|password|passcode|pin)|"
    r"api[_-]?client[_-]?(?:id|key)|baidu_map_ak)[\"']?\s*[:=]\s*)"
    r"(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|"
    r"(?:Bearer|Basic)\s+[^\s,;}&\"']+|[^\s,;}&\"']+)"
)
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[^\s,;}&\"']+")


def redact(message: str) -> str:
    """Mask configured secrets and common credential fields before any sink."""
    message = str(message)
    secrets = {os.getenv(key, "").strip() for key in SECRET_KEYS | {"APP_ACCESS_TOKEN"}}
    for secret in sorted(secrets - {""}, key=len, reverse=True):
        message = message.replace(secret, _REDACTED)
    message = _SECRET_ASSIGNMENT.sub(lambda match: match["prefix"] + _REDACTED, message)
    return _BEARER.sub(lambda match: match[1] + " " + _REDACTED, message)


class _EventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # JSON lines preserve line boundaries even if an upstream error contains
        # newlines. The offset makes local-time queries unambiguous.
        data = {
            "timestamp": datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds"),
            "level": getattr(record, "event_level", record.levelname),
            "source": getattr(record, "event_source", "LOG"),
            "message": redact(record.getMessage()),
        }
        if hasattr(record, "usage"):
            data["usage"] = record.usage
        return json.dumps(data, ensure_ascii=False)


class _PrivateRotatingFileHandler(RotatingFileHandler):
    def _open(self):
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.baseFilename, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            return os.fdopen(fd, "a", encoding=self.encoding, errors=self.errors)
        except BaseException:
            os.close(fd)
            raise


class LogBus:
    def __init__(self, max_history: int = 200, *, log_dir=None):
        self._clients: set[WebSocket] = set()
        self._history: deque[dict] = deque(maxlen=max_history)
        self._log_dir = log_dir
        self._logger = None
        self._notifications = set()

    def _get_logger(self) -> logging.Logger:
        if self._logger is not None:
            return self._logger
        # A private logger avoids duplicate handlers from Uvicorn's logging
        # setup. stderr is captured by systemd; the file survives restarts even
        # when journald is configured with volatile storage.
        logger = logging.Logger("tesla-gpt.events", level=logging.DEBUG)
        logger.propagate = False
        formatter = _EventFormatter()
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        logger.addHandler(stream)
        configured = self._log_dir or os.getenv("APP_LOG_DIR", "").strip() or "app/data/logs"
        directory = Path(configured).expanduser()
        if not directory.is_absolute():
            directory = PROJECT_ROOT / directory
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            handler = _PrivateRotatingFileHandler(
                directory / "events.log", maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUP_COUNT, encoding="utf-8",
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        except OSError as exc:
            # Log storage must not disable vehicle tools or WebSocket events.
            # This error remains visible in the system journal.
            logger.error("业务日志文件无法打开，当前仅写入标准错误日志：%s", exc)
        self._logger = logger
        return logger

    def close(self):
        """Flush and release file handles (also useful for isolated tests)."""
        if self._logger is not None:
            for handler in list(self._logger.handlers):
                self._logger.removeHandler(handler)
                handler.close()
            self._logger = None

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.add(ws)
        for entry in list(self._history)[-50:]:
            await ws.send_json(entry)

    def disconnect(self, ws: WebSocket):
        self._clients.discard(ws)

    def _record(self, level, source, message, usage=None):
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "level": level,
            "source": redact(source),
            "message": redact(message),
        }
        severity = {"ERR": logging.ERROR, "ERROR": logging.ERROR,
                    "WARN": logging.WARNING, "WARNING": logging.WARNING}.get(level.upper(), logging.INFO)
        extra = {"event_level": level, "event_source": entry["source"]}
        if usage is not None:
            extra["usage"] = usage
        self._get_logger().log(severity, entry["message"], extra=extra)
        self._history.append(entry)
        return entry

    async def _broadcast(self, entry):
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(entry)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    async def emit(self, level: str, source: str, message: str):
        await self._broadcast(self._record(level, source, message))

    def record_usage(self, message, fields):
        # Persist even on disconnect. Slow log viewers must not stall audio or
        # tool execution. Bound only the optional live notifications.
        entry = self._record("INFO", "USAGE", message, fields)
        if self._clients and len(self._notifications) < 32:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._broadcast(entry))
            self._notifications.add(task)
            task.add_done_callback(self._notifications.discard)


log_bus = LogBus()
