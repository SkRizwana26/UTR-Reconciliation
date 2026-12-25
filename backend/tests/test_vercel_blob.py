"""Unit tests for Vercel Blob direct-upload token generation, SSRF guards, and endpoints."""

import base64
import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app
from app.services.vercel_blob import (
    generate_client_token_from_rw_token,
    is_allowed_blob_url,
    parse_store_id_from_rw_token,
)

_FAKE_RW_TOKEN = "vercel_blob_rw_TestStore123_secretPartForUnitTestsOnly"


def test_parse_store_id_and_client_token_signature():
    assert parse_store_id_from_rw_token(_FAKE_RW_TOKEN) == "TestStore123"
    token = generate_client_token_from_rw_token(
        read_write_token=_FAKE_RW_TOKEN,
        pathname="utr-uploads/ledger.xlsx",
        maximum_size_in_bytes=50 * 1024 * 1024,
        allowed_content_types=[
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ],
        valid_until_ms=1900000000000,
    )
    prefix = "vercel_blob_client_TestStore123_"
    assert token.startswith(prefix)

    outer = base64.b64decode(token[len(prefix) :]).decode("utf-8")
    sig_hex, payload_b64 = outer.split(".", 1)

    expected_sig = hmac.new(
        _FAKE_RW_TOKEN.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert sig_hex == expected_sig

    decoded_payload = json.loads(base64.b64decode(payload_b64).decode("utf-8"))
    assert decoded_payload["pathname"] == "utr-uploads/ledger.xlsx"
    assert decoded_payload["maximumSizeInBytes"] == 50 * 1024 * 1024
    assert decoded_payload["validUntil"] == 1900000000000
    assert decoded_payload["addRandomSuffix"] is True


def test_is_allowed_blob_url_prevents_ssrf():
    assert is_allowed_blob_url("https://abc123.public.blob.vercel-storage.com/utr-uploads/file.pdf")
    assert is_allowed_blob_url("https://abc123.private.blob.vercel-storage.com/utr-uploads/file.csv")
    assert not is_allowed_blob_url("http://abc123.public.blob.vercel-storage.com/file.pdf")
    assert not is_allowed_blob_url("https://evil.example.com/file.pdf")
    assert not is_allowed_blob_url("https://blob.vercel-storage.com.evil.com/file.pdf")
    assert not is_allowed_blob_url("http://169.254.169.254/latest/meta-data/")


def test_blob_token_endpoint_returns_503_when_unconfigured():
    unconfigured = Settings(blob_read_write_token="")
    app.dependency_overrides[get_settings] = lambda: unconfigured
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/uploads/blob-token",
            json={
                "type": "blob.generate-client-token",
                "payload": {"pathname": "utr-uploads/bank.pdf"},
            },
        )
        assert resp.status_code == 503
        assert "BLOB_READ_WRITE_TOKEN" in resp.json()["error"]["message"]
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_blob_token_endpoint_issues_token_and_rejects_bad_extension():
    configured = Settings(blob_read_write_token=_FAKE_RW_TOKEN, max_upload_size_mb=50)
    app.dependency_overrides[get_settings] = lambda: configured
    try:
        client = TestClient(app)
        # Valid extension succeeds
        ok = client.post(
            "/api/v1/uploads/blob-token",
            json={
                "type": "blob.generate-client-token",
                "payload": {"pathname": "utr-uploads/statement.pdf"},
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["type"] == "blob.generate-client-token"
        assert body["clientToken"].startswith("vercel_blob_client_TestStore123_")

        # Disallowed extension rejected before issuing token
        bad = client.post(
            "/api/v1/uploads/blob-token",
            json={
                "type": "blob.generate-client-token",
                "payload": {"pathname": "utr-uploads/malware.exe"},
            },
        )
        assert bad.status_code == 415

        # Capabilities reports blob_uploads_enabled=True without leaking token
        caps = client.get("/api/v1/system/capabilities")
        assert caps.status_code == 200
        caps_data = caps.json()["data"]
        assert caps_data["blob_uploads_enabled"] is True
        assert _FAKE_RW_TOKEN not in caps.text
    finally:
        app.dependency_overrides.pop(get_settings, None)
