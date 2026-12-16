"""Session-scoped audio evidence for ambiguous place names, never commands."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import io
import re
import wave

import httpx

from app.core.config import get_setting
from app.core import usage


_RATE = 24_000
_BYTES_MS = _RATE * 2 // 1000
_CAPACITY = 16_000 * _BYTES_MS
_MARGIN = 150 * _BYTES_MS
_BASE = "https://api.openai.com/v1"
_TIMEOUT = 2.8
_SPEECH_PROMPT = (
    "这是中文实时语音对话，可能包含物理、科技、历史、医学或百科等专业术语与专有名词。"
    "请结合语境准确逐字转写，修正明显同音近音错字，不要凭空补充未说内容。"
)
current_clip: ContextVar[bytes] = ContextVar("place_audio_clip", default=b"")


class PlaceAudio:
    """Retain only the last 16 seconds of input actually forwarded to Live."""

    def __init__(self):
        self._pcm = bytearray()
        self._total = 0

    def append(self, pcm: bytes) -> None:
        self._total += len(pcm)
        if len(pcm) >= _CAPACITY:
            self._pcm = bytearray(pcm[-_CAPACITY:])
        else:
            excess = len(self._pcm) + len(pcm) - _CAPACITY
            if excess > 0:
                del self._pcm[:excess]
            self._pcm.extend(pcm)

    def clip(self, start_ms: int | None, end_ms: int | None) -> bytes:
        """Clip on the microphone sample clock. Only the padding may be truncated."""
        if type(start_ms) is not int or type(end_ms) is not int or not 0 <= start_ms < end_ms:
            return b""
        offset = self._total - len(self._pcm)
        start = start_ms * _BYTES_MS - offset
        end = end_ms * _BYTES_MS - offset
        if start < 0 or end > len(self._pcm) or self._total % 2:
            return b""
        return bytes(self._pcm[max(0, start - _MARGIN):end + _MARGIN])


async def _transcribe(pcm: bytes, names: list[str], key: str, *, prompt: str = "", purpose: str = "place_audio") -> str:
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, _RATE, 0, "NONE", "NONE"))
        wav.writeframes(pcm)
    fields = {"model": "gpt-transcribe", "languages[]": "zh"}
    if names:
        fields["keywords[]"] = names
        fields["prompt"] = "这是车载助手的中文语音，会听到礼貌的导航指令和地名。请完整逐字转写，区分导航动词与地名，不要补充任何地点。原样保留拼读字母。"
    elif prompt:
        fields["prompt"] = prompt
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False, trust_env=False) as client:
        response = await usage.post(
            client, _BASE + "/audio/transcriptions", purpose=purpose,
            headers={"Authorization": "Bearer " + key},
            data=fields,
            files={"file": ("place.wav", audio.getvalue(), "audio/wav")},
        )
        if not response.is_success:
            return ""
        data = response.json()
        text = data.get("text") if isinstance(data, dict) else None
        return text.strip() if isinstance(text, str) and len(text) <= 400 else ""


async def recheck(candidates: list[str]) -> str:
    """One bounded, optional second listen. Keep failures and audio out of logs."""
    pcm = current_clip.get()
    if not pcm or len(pcm) > _CAPACITY or len(pcm) % 2 or not any(pcm):
        return ""
    if get_setting("OPENAI_BASE_URL", _BASE).rstrip("/") != _BASE:
        return ""
    key = get_setting("OPENAI_API_KEY")
    names = []
    # The caller passes names only. Reject records, coordinates, street
    # numbers and multiline strings instead of flattening them into hints.
    for name in candidates:
        if isinstance(name, str) and re.fullmatch(r"[\u3400-\u9fff·]{2,24}", name) and name not in names:
            names.append(name)
        if len(names) == 5:
            break
    if not key:
        return ""
    try:
        return await asyncio.wait_for(_transcribe(pcm, names, key), timeout=_TIMEOUT)
    except (httpx.HTTPError, asyncio.TimeoutError, OSError, ValueError, wave.Error):
        return ""


async def recheck_speech(pcm: bytes) -> str:
    """One bounded second listen for unclear general speech via official gpt-transcribe."""
    if not pcm or len(pcm) > _CAPACITY or len(pcm) % 2 or not any(pcm):
        return ""
    if get_setting("OPENAI_BASE_URL", _BASE).rstrip("/") != _BASE:
        return ""
    key = get_setting("OPENAI_API_KEY")
    if not key:
        return ""
    try:
        return await asyncio.wait_for(
            _transcribe(pcm, [], key, prompt=_SPEECH_PROMPT, purpose="speech_audio"),
            timeout=_TIMEOUT,
        )
    except (httpx.HTTPError, asyncio.TimeoutError, OSError, ValueError, wave.Error):
        return ""
