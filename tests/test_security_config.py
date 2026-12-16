import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import dotenv_values
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core import config, security
from app.main import app


class SecurityConfigTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / ".env"
        self.env_patch = patch.dict(os.environ, {"APP_ACCESS_TOKEN": "test-access-code"})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.path_patch = patch.object(config, "ENV_PATH", self.path)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.client = TestClient(app)

    def login(self):
        result = self.client.post("/api/auth/login", json={"token": "test-access-code"})
        self.assertEqual(result.status_code, 200)
        self.assertIn("httponly", result.headers["set-cookie"].lower())
        return result

    def test_http_and_both_websockets_require_login(self):
        self.assertEqual(self.client.get("/api/config").status_code, 401)
        self.assertEqual(self.client.post("/api/config", json={}).status_code, 401)
        for path in ("/ws/voice", "/ws/logs"):
            with self.assertRaises(WebSocketDisconnect) as error:
                with self.client.websocket_connect(path):
                    pass
            self.assertEqual(error.exception.code, 4401)

    def test_login_config_and_logout(self):
        self.assertFalse(self.client.get("/api/auth/status").json()["authenticated"])
        self.assertEqual(self.client.post("/api/auth/login", json={"token": "wrong"}).status_code, 401)
        self.login()
        self.assertTrue(self.client.get("/api/auth/status").json()["authenticated"])
        self.assertEqual(self.client.get("/api/config").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/config").status_code, 401)

    def test_cross_origin_http_and_websocket_are_rejected(self):
        result = self.client.post("/api/auth/login", json={"token": "test-access-code"}, headers={"Origin": "https://other.example"})
        self.assertEqual(result.status_code, 403)
        self.login()
        self.assertEqual(self.client.post("/api/config", json={}, headers={"Origin": "http://other.example"}).status_code, 403)
        with self.assertRaises(WebSocketDisconnect) as error:
            with self.client.websocket_connect("/ws/logs", headers={"Origin": "http://other.example"}):
                pass
        self.assertEqual(error.exception.code, 4403)

    def test_session_tampering_and_expiration(self):
        session = security.make_session()
        self.assertTrue(security.valid_session(session))
        self.assertFalse(security.valid_session(session + "x"))
        with patch.object(security.time, "time", return_value=__import__("time").time() + security.SESSION_SECONDS + 1):
            self.assertFalse(security.valid_session(session))

    def test_access_code_file_is_private_and_persistent(self):
        token_path = Path(self.temporary.name) / ".access-token"
        with patch.object(security, "TOKEN_PATH", token_path), patch.dict(os.environ, {"APP_ACCESS_TOKEN": ""}):
            first = security.get_access_token()
            self.assertGreaterEqual(len(first), 24)
            self.assertEqual(first, security.get_access_token())
            self.assertEqual(stat.S_IMODE(token_path.stat().st_mode), 0o600)

    def test_config_roundtrip_quotes_and_secret_mask(self):
        value = "key with 'quotes' \\path # ${HOME}"
        config.update_env({"OPENAI_API_KEY": value})
        self.assertEqual(dotenv_values(self.path, interpolate=False)["OPENAI_API_KEY"], value)
        config.update_env({"OPENAI_API_KEY": "", "TESLA_VIN": "test-vin"})
        self.assertEqual(dotenv_values(self.path, interpolate=False)["OPENAI_API_KEY"], value)
        self.assertEqual(os.environ["OPENAI_API_KEY"], value)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        masked = config.get_masked_config()["OPENAI_API_KEY"]
        self.assertEqual(masked, {"configured": True, "value": "", "masked": "••••••"})

    def test_charging_credentials_are_saved_and_never_returned(self):
        self.login()
        credentials = {
            "TESLA_CHARGING_CLIENT_ID": "charging-account-id",
            "TESLA_CHARGING_CLIENT_KEY": "charging-account-secret",
        }
        self.assertEqual(self.client.post("/api/config", json=credentials).status_code, 200)
        result = self.client.get("/api/config").json()
        for key, value in credentials.items():
            self.assertEqual(dotenv_values(self.path, interpolate=False)[key], value)
            self.assertEqual(result[key], {"configured": True, "value": "", "masked": "••••••"})

    def test_config_rejects_newline_and_non_text(self):
        self.login()
        for value in ("token\nINJECTED=1", 12, None):
            result = self.client.post("/api/config", json={"OPENAI_API_KEY": value})
            self.assertEqual(result.status_code, 400)
        self.assertFalse(self.path.exists())

    def test_failed_persistence_does_not_replace_live_credentials(self):
        os.environ["OPENAI_API_KEY"] = "old-value"
        with patch.object(config.os, "replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                config.update_env({"OPENAI_API_KEY": "new-value"})
        self.assertEqual(os.environ["OPENAI_API_KEY"], "old-value")
        self.assertEqual(list(Path(self.temporary.name).iterdir()), [])

    def test_static_files_work_from_another_directory(self):
        previous = os.getcwd()
        try:
            os.chdir(self.temporary.name)
            response = self.client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertIn("Tesla AI 语音助手", response.text)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
