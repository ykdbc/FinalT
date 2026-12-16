import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit
from dotenv import dotenv_values, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(ENV_PATH, interpolate=False)
_config_lock = threading.RLock()

CONFIG_KEYS = [
    "OPENAI_BASE_URL", "OPENAI_API_KEY", "LIVE_MODEL", "LIVE_VOICE", "LIVE_BACKEND_MODEL",
    "REALTIME_MODEL", "REALTIME_VOICE", "ROUTER_MODEL", "TEXT_BASE_URL", "TEXT_API_KEY",
    "TESLA_API_URL", "TESLA_PROXY_URL", "TESLA_PROXY_CA_CERT", "TESLA_AUTH_URL", "TESLA_VIN", "TESLA_ACCESS_TOKEN",
    "TESLA_CLIENT_ID", "TESLA_CLIENT_SECRET", "TESLA_REFRESH_TOKEN",
    "TESLA_CHARGING_CLIENT_ID", "TESLA_CHARGING_CLIENT_KEY",
    "TESLA_REDIRECT_URI", "TESLA_OAUTH_SCOPES",
    "BAIDU_MAP_AK",
    "HA_URL", "HA_TOKEN", "HA_GATE_ENTITY",
]

SECRET_KEYS = {
    "OPENAI_API_KEY", "TEXT_API_KEY",
    "TESLA_ACCESS_TOKEN", "TESLA_CLIENT_SECRET", "TESLA_REFRESH_TOKEN",
    "TESLA_CHARGING_CLIENT_ID", "TESLA_CHARGING_CLIENT_KEY",
    "BAIDU_MAP_AK",
    "HA_TOKEN",
}


def get_setting(key: str, default: str = "") -> str:
    return os.getenv(key, "").strip() or default


def _text_endpoint(base, key):
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.port == 0 or url.username is not None
            or url.password is not None or url.query or url.fragment or not key):
        raise ValueError("请同时配置文本模型的 HTTPS 接口地址和独立密钥")
    return base.rstrip("/"), key


def text_settings(*, delegation=False):
    """Take a consistent snapshot. A separate endpoint never borrows the voice key."""
    with _config_lock:
        base, key = get_setting("TEXT_BASE_URL"), get_setting("TEXT_API_KEY")
        field = "LIVE_BACKEND_MODEL" if delegation else "ROUTER_MODEL"
        if base or key:
            base, key = _text_endpoint(base, key)
            return base, key, get_setting(field, "gpt-6.2-astra")
        return (get_setting("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
                get_setting("OPENAI_API_KEY"), get_setting(field, "gpt-4.1-mini"))


def live_text_backend():
    with _config_lock:
        if get_setting("TEXT_BASE_URL") or get_setting("TEXT_API_KEY"):
            return text_settings(delegation=True)
    return None


def get_masked_config() -> dict:
    result = {}
    for k in CONFIG_KEYS:
        val = get_setting(k)
        result[k] = {
            "configured": bool(val),
            "value": "" if k in SECRET_KEYS else val,
            "masked": "••••••" if (k in SECRET_KEYS and val) else "",
        }
    return result


def update_env(payload: dict) -> None:
    updates = {}
    for key in CONFIG_KEYS:
        value = payload.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"{key} 必须为文本")
        value = value.strip()
        if any(c in value for c in ("\n", "\r", "\0")):
            raise ValueError(f"{key} 不能包含换行或空字符")
        if value:
            updates[key] = value

    with _config_lock:
        if "TEXT_BASE_URL" in updates or "TEXT_API_KEY" in updates:
            old_base = get_setting("TEXT_BASE_URL").rstrip("/")
            base = updates.get("TEXT_BASE_URL", old_base).rstrip("/")
            if base != old_base and "TEXT_API_KEY" not in updates:
                raise ValueError("更换文本接口地址时请一起填写对应密钥")
            _text_endpoint(base, updates.get("TEXT_API_KEY", get_setting("TEXT_API_KEY")))
        values = dict(dotenv_values(ENV_PATH, interpolate=False)) if ENV_PATH.exists() else {}
        values.update(updates)

        def quote(value):
            return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"

        content = "".join(f"{key}={quote(value)}\n" for key, value in values.items() if value is not None)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ENV_PATH.parent, delete=False) as f:
                temporary = f.name
                os.chmod(temporary, 0o600)
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, ENV_PATH)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        os.environ.update(updates)
