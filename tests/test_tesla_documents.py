import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.errors import ServiceError


class TeslaDocumentTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"APP_ACCESS_TOKEN": "document-test-code"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(app)

    def login(self):
        self.assertEqual(self.client.post("/api/auth/login", json={"token": "document-test-code"}).status_code, 200)

    def test_document_requires_login_before_fetching(self):
        with patch("app.api.tesla_documents.fetch_document", new_callable=AsyncMock) as fetch:
            result = self.client.get("/api/tesla/documents/download", params={"endpoint_id": "charging_invoice"})
        self.assertEqual(result.status_code, 401)
        fetch.assert_not_awaited()

    def test_pdf_is_an_authenticated_attachment_not_model_text(self):
        self.login()
        with patch("app.api.tesla_documents.fetch_document", new_callable=AsyncMock, return_value=(b"%PDF-1.4\ninvoice", "tesla-invoice.pdf")) as fetch:
            result = self.client.get("/api/tesla/documents/download", params={"endpoint_id": "charging_invoice", "arguments": '{"id":"test-invoice"}'})
        fetch.assert_awaited_once_with("charging_invoice", {"id": "test-invoice"})
        self.assertEqual(result.content, b"%PDF-1.4\ninvoice")
        self.assertEqual(result.headers["content-type"], "application/pdf")
        self.assertIn("attachment", result.headers["content-disposition"])
        self.assertIn("no-store", result.headers["cache-control"])

    def test_invalid_arguments_and_blocked_endpoints_do_not_download(self):
        self.login()
        with patch("app.api.tesla_documents.fetch_document", new_callable=AsyncMock) as fetch:
            for arguments in ("not json", "[]", "null"):
                result = self.client.get("/api/tesla/documents/download", params={"endpoint_id": "charging_invoice", "arguments": arguments})
                self.assertEqual(result.status_code, 400)
            fetch.assert_not_awaited()
        with patch("app.api.tesla_documents.fetch_document", new_callable=AsyncMock, side_effect=ServiceError("此接口不提供文档下载")):
            result = self.client.get("/api/tesla/documents/download", params={"endpoint_id": "erase_user_data"})
        self.assertEqual(result.status_code, 400)
