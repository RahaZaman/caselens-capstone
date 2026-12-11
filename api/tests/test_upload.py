"""G1 upload validation: 413 / 415 / 422 / 429, and nothing stored on rejection."""

import pytest

from app import db
from app.config import reset_settings


def _case(client):
    return client.post("/api/v1/cases", json={"title": "upload tests"}).json()["case_id"]


def _up(client, case_id, name, data):
    return client.post(f"/api/v1/cases/{case_id}/evidence", files={"file": (name, data)})


@pytest.mark.parametrize("name,data,status", [
    ("malware.exe", b"MZ\x90\x00", 415),
    ("invoice.pdf", b"not a pdf at all", 415),
    ("mail.eml", b"\x00\x01binary", 415),
    ("tx.csv", b"wrong,header\n1,2\n", 422),
    ("mail.eml", b"X-Only: header\r\n\r\nbody", 422),
    ("empty.csv", b"", 422),
    ("scan.pdf", b"%PDF-1.4\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>\n%%EOF", 422),
])
def test_rejections(reviewer, name, data, status):
    case_id = _case(reviewer)
    r = _up(reviewer, case_id, name, data)
    assert r.status_code == status, r.text
    assert db.query_one("SELECT COUNT(*) n FROM evidence WHERE case_id = ?", (case_id,))["n"] == 0


def test_too_large_413(reviewer, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "100")
    reset_settings()
    case_id = _case(reviewer)
    r = _up(reviewer, case_id, "tx.csv", b"date," * 100)
    assert r.status_code == 413


def test_upload_rate_limit_429(reviewer, monkeypatch):
    monkeypatch.setenv("UPLOADS_PER_MINUTE", "2")
    reset_settings()
    case_id = _case(reviewer)
    codes = [_up(reviewer, case_id, "x.exe", b"MZ").status_code for _ in range(3)]
    assert codes == [415, 415, 429]


def test_accepts_valid_upload_and_serves_inert_detail(reviewer):
    from conftest import FIXTURES

    case_id = _case(reviewer)
    r = _up(reviewer, case_id, "../../etc/invoice.pdf", (FIXTURES / "demo/1-normal/invoice.pdf").read_bytes())
    assert r.status_code == 201
    body = r.json()
    assert body["evidence_id"] == "E1" and body["filename"] == "invoice.pdf" and body["kind"] == "pdf"
    detail = reviewer.get(f"/api/v1/cases/{case_id}/evidence/E1").json()
    assert any(f["name"] == "invoice_id" for f in detail["fields"])
    excerpt = reviewer.get(f"/api/v1/cases/{case_id}/evidence/E1", params={"locator": "p.1"}).json()
    assert "Total Due" in excerpt["text"]
    vr = reviewer.get(f"/api/v1/cases/{case_id}/evidence/VR", params={"locator": "row 2"}).json()
    assert "V-1001" in vr["text"]
