from __future__ import annotations

import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.api import tesla_oauth
from app.core import config
from app.main import app

RealAsyncClient = httpx.AsyncClient


class TeslaOAuthTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / ".env"
        self.environment = {
            "APP_ACCESS_TOKEN": "test-owner-code", "APP_PRINT_ACCESS_TOKEN": "0",
            "TESLA_CLIENT_ID": "test-client", "TESLA_CLIENT_SECRET": "test-secret",
            "TESLA_REDIRECT_URI": "https://tesla.example/auth/tesla/callback",
        }
        environment_patch = patch.dict(os.environ, self.environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        path_patch = patch.object(config, "ENV_PATH", self.path)
        path_patch.start()
        self.addCleanup(path_patch.stop)
        tesla_oauth._pending.clear()
        self.addCleanup(tesla_oauth._pending.clear)
        self.client = TestClient(app, base_url="https://tesla.example")

    def login(self):
        self.assertEqual(self.client.post("/api/auth/login", json={"token": "test-owner-code"}).status_code, 200)

    def start(self):
        self.login()
        response = self.client.post("/auth/tesla/start")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("test-secret", response.text)
        query = parse_qs(urlsplit(response.json()["authorization_url"]).query)
        return response, query["state"][0]

    def transport(self, handler):
        transport = httpx.MockTransport(handler)
        factory = patch.object(tesla_oauth.httpx, "AsyncClient", side_effect=lambda **kw: RealAsyncClient(transport=transport, **kw))
        factory.start()
        self.addCleanup(factory.stop)

    def callback(self, state, **extra):
        return self.client.get("/auth/tesla/callback", params={"state": state, "code": "one-time-code", **extra})

    def test_start_requires_owner_session_and_same_origin(self):
        self.assertEqual(self.client.post("/auth/tesla/start").status_code, 401)
        self.login()
        self.assertEqual(self.client.post("/auth/tesla/start", headers={"Origin": "https://attacker.example"}).status_code, 403)
        self.assertEqual(len(tesla_oauth._pending), 0)

    def test_management_requires_owner_session_and_same_origin(self):
        self.assertEqual(self.client.post("/auth/tesla/manage").status_code, 401)
        self.login()
        self.assertEqual(self.client.post("/auth/tesla/manage", headers={"Origin": "https://attacker.example"}).status_code, 403)

    def test_management_uses_official_site_and_fixed_return_url_without_secret(self):
        self.login()
        with patch.dict(os.environ, {"TESLA_CLIENT_ID": "client&back_url=https://attacker.example", "TESLA_CLIENT_SECRET": ""}):
            response = self.client.post("/auth/tesla/manage?back_url=https://attacker.example", json={"back_url": "https://attacker.example"})
        self.assertEqual(response.status_code, 200)
        url = urlsplit(response.json()["management_url"])
        self.assertEqual(url.scheme + "://" + url.netloc + url.path, tesla_oauth.MANAGEMENT_URL)
        self.assertEqual(parse_qs(url.query), {
            "revoke_client_id": ["client&back_url=https://attacker.example"],
            "back_url": ["https://tesla.example/auth/tesla/return"],
        })
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertNotIn("test-secret", response.text)
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(len(tesla_oauth._pending), 0)

    def test_management_missing_client_id_does_not_return_a_link(self):
        self.login()
        with patch.dict(os.environ, {"TESLA_CLIENT_ID": ""}):
            response = self.client.post("/auth/tesla/manage")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Client ID", response.text)
        self.assertNotIn("management_url", response.text)

    def test_management_rejects_untrusted_or_non_https_return_origin(self):
        self.login()
        for uri in ("http://tesla.example/auth/tesla/callback", "https://attacker.example/auth/tesla/callback", "https://tesla.example/auth/tesla/callback?back_url=bad"):
            with patch.dict(os.environ, {"TESLA_REDIRECT_URI": uri}):
                self.assertEqual(self.client.post("/auth/tesla/manage").status_code, 503)

    def test_management_return_is_public_and_does_not_assume_or_change_permissions(self):
        _, state = self.start()
        other = TestClient(app, base_url="https://tesla.example")
        with patch.object(tesla_oauth, "update_env") as persist, patch.object(tesla_oauth.httpx, "AsyncClient") as upstream:
            response = other.get("/auth/tesla/return?success=true&error=<script>private-detail</script>")
        self.assertEqual(response.status_code, 200)
        self.assertIn("以 Tesla 页面显示为准", response.text)
        self.assertIn('href="/"', response.text)
        self.assertNotIn("private-detail", response.text)
        self.assertNotIn("<script>", response.text)
        self.assertNotIn("set-cookie", response.headers)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertIn(state, tesla_oauth._pending)
        persist.assert_not_called()
        upstream.assert_not_called()

    def test_missing_application_credentials_never_redirects_or_claims_success(self):
        self.login()
        with patch.dict(os.environ, {"TESLA_CLIENT_ID": "", "TESLA_CLIENT_SECRET": ""}):
            response = self.client.post("/auth/tesla/start")
        self.assertEqual(response.status_code, 503)
        self.assertIn("尚未配置", response.text)
        self.assertNotIn("authorization_url", response.text)
        self.assertNotIn("set-cookie", response.headers)

    def test_callback_deployment_check_is_public_but_does_not_authorize(self):
        with patch.object(tesla_oauth, "update_env") as persist:
            response = self.client.get("/auth/tesla/callback")
        self.assertEqual(response.status_code, 200)
        self.assertIn("回调地址已就绪", response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        persist.assert_not_called()

    def test_start_uses_china_endpoints_and_separate_secure_cookie(self):
        response, state = self.start()
        url = urlsplit(response.json()["authorization_url"])
        self.assertEqual(url.scheme + "://" + url.netloc + url.path, tesla_oauth.AUTHORIZE_URL)
        params = parse_qs(url.query)
        self.assertEqual(params["redirect_uri"], [self.environment["TESLA_REDIRECT_URI"]])
        scopes = params["scope"][0].split()
        self.assertEqual(set(scopes), {
            "openid", "offline_access", "user_data", "vehicle_device_data",
            "vehicle_location", "vehicle_cmds", "vehicle_charging_cmds",
            "energy_device_data", "energy_cmds",
        })
        self.assertEqual(len(scopes), 9)
        cookie = response.headers["set-cookie"].lower()
        for expected in ("secure", "httponly", "samesite=lax", "max-age=300", "path=/auth/tesla/callback"):
            self.assertIn(expected, cookie)
        self.assertNotEqual(self.client.cookies.get(tesla_oauth.OAUTH_COOKIE), state)

    def test_callback_without_matching_browser_cookie_or_state_cannot_exchange(self):
        _, state = self.start()
        other = TestClient(app, base_url="https://tesla.example")
        with patch.object(tesla_oauth.httpx, "AsyncClient") as upstream:
            self.assertEqual(other.get("/auth/tesla/callback", params={"state": state, "code": "stolen"}).status_code, 400)
            self.assertEqual(self.callback("wrong-state").status_code, 400)
        upstream.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_callback_expiration_rejects_before_token_exchange(self):
        _, state = self.start()
        tesla_oauth._pending[state].expires = 0
        with patch.object(tesla_oauth.httpx, "AsyncClient") as upstream:
            self.assertEqual(self.callback(state).status_code, 400)
        upstream.assert_not_called()

    def test_exchange_persists_tokens_atomically_and_cannot_replay(self):
        _, state = self.start()
        calls = []

        def handler(request):
            calls.append(request)
            self.assertEqual(str(request.url), tesla_oauth.TOKEN_URL)
            payload = parse_qs(request.content.decode())
            self.assertEqual(payload["code"], ["one-time-code"])
            self.assertEqual(payload["client_secret"], ["test-secret"])
            self.assertEqual(payload["redirect_uri"], [self.environment["TESLA_REDIRECT_URI"]])
            self.assertEqual(payload["audience"], [tesla_oauth.AUDIENCE])
            return httpx.Response(200, json={"access_token": "private-access", "refresh_token": "private-refresh"})

        self.transport(handler)
        response = self.callback(state)
        self.assertEqual(response.status_code, 200)
        self.assertIn("账号授权已保存", response.text)
        for private in ("one-time-code", "test-secret", "private-access", "private-refresh"):
            self.assertNotIn(private, response.text)
        stored = dotenv_values(self.path, interpolate=False)
        self.assertEqual(stored["TESLA_ACCESS_TOKEN"], "private-access")
        self.assertEqual(stored["TESLA_REFRESH_TOKEN"], "private-refresh")
        self.assertEqual(stored["TESLA_AUTH_URL"], tesla_oauth.TOKEN_URL)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.callback(state).status_code, 400)
        self.assertEqual(len(calls), 1)

    def test_provider_error_is_not_echoed_and_consumes_state(self):
        _, state = self.start()
        with patch.object(tesla_oauth.httpx, "AsyncClient") as upstream:
            response = self.callback(state, error="private-provider-error", error_description="<script>secret</script>")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("private-provider-error", response.text)
        self.assertNotIn("<script>", response.text)
        self.assertNotIn(state, tesla_oauth._pending)
        upstream.assert_not_called()

    def test_upstream_error_and_incomplete_tokens_do_not_replace_existing_credentials(self):
        responses = iter([
            httpx.Response(400, json={"error": "private-upstream-error"}),
            httpx.Response(200, json={"access_token": "must-not-save"}),
            httpx.Response(200, text="private-invalid-json"),
        ])
        self.transport(lambda request: next(responses))
        with patch.object(tesla_oauth, "update_env") as persist:
            for _ in range(3):
                _, state = self.start()
                response = self.callback(state)
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("private-", response.text)
        persist.assert_not_called()

    def test_changed_application_configuration_cannot_exchange_pending_code(self):
        _, state = self.start()
        with patch.dict(os.environ, {"TESLA_CLIENT_SECRET": "new-secret"}), patch.object(tesla_oauth.httpx, "AsyncClient") as upstream:
            response = self.callback(state)
        self.assertEqual(response.status_code, 400)
        upstream.assert_not_called()

    def test_non_https_or_other_site_redirect_is_rejected(self):
        self.login()
        for uri in ("http://tesla.example/auth/tesla/callback", "https://other.example/auth/tesla/callback", "https://tesla.example/wrong", "https://tesla.example/auth/tesla/callback?next=bad", "https://[bad/auth/tesla/callback"):
            with patch.dict(os.environ, {"TESLA_REDIRECT_URI": uri}):
                self.assertEqual(self.client.post("/auth/tesla/start").status_code, 503)

    def test_failed_persistence_does_not_claim_success_or_echo_exception(self):
        _, state = self.start()
        self.transport(lambda request: httpx.Response(200, json={"access_token": "private-access", "refresh_token": "private-refresh"}))
        with patch.object(tesla_oauth, "update_env", side_effect=OSError("private-path")):
            response = self.callback(state)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("已保存", response.text)
        self.assertNotIn("private-", response.text)

    def test_production_startup_can_suppress_access_code(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), TestClient(app):
            pass
        self.assertNotIn("test-owner-code", output.getvalue())


if __name__ == "__main__":
    unittest.main()
