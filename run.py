from app.core.config import get_setting
import uvicorn

if __name__ == "__main__":
    host = get_setting("APP_HOST", "127.0.0.1")
    port = int(get_setting("APP_PORT", "8000"))
    print(f"浏览器打开 http://{'localhost' if host == '0.0.0.0' else host}:{port}", flush=True)
    # OAuth callbacks carry a one-time code in the query string; keep it out of logs.
    uvicorn.run("app.main:app", host=host, port=port, reload=False, access_log=False)
