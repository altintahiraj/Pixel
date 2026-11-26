"""Progress Brief (B1-B4) and PDF evidence upload."""
import io

import pytest
from fastapi.testclient import TestClient

from app import db, llm
from app.main import app

client = TestClient(app)


def fake_llm(monkeypatch, paragraphs, seen=None):
    def fake(prompt, *a, **k):
        if seen is not None:
            seen.append(prompt)
        return {"paragraphs": paragraphs}
    monkeypatch.setattr(llm, "complete_json", fake)


def text_pdf(text: str) -> bytes:
    """A minimal one-page PDF with a real text layer."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    out.write(b"".join(b"%010d 00000 n \n" % off for off in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def blank_pdf() -> bytes:
    from pypdf import PdfWriter
    w, buf = PdfWriter(), io.BytesIO()
    w.add_blank_page(width=612, height=792)
    w.write(buf)
    return buf.getvalue()


# ---------- brief ----------

def test_brief_drops_invented_source_ids(monkeypatch):
    fake_llm(monkeypatch, [{"text": "Nova VPN is active [EV-002]. Orion was approved yesterday [EV-777]. "
                                    "Helix is waiting [EV-003]. Leo asked for accounts [EV-001]."}])
    b = client.get("/api/cases/ONB-002/brief").json()
    assert b["generated_by"] == "llm"
    text = " ".join(p["text"] for p in b["paragraphs"])
    assert "Nova VPN is active" in text and "Leo asked for accounts" in text
    assert "EV-777" not in text and "approved yesterday" not in text, "unknown id dropped"
    assert "Helix is waiting" not in text, "EV-003 is another person's evidence"
    assert {i for p in b["paragraphs"] for i in p["source_ids"]} <= {"EV-001", "EV-002"}


def test_brief_drops_uncited_sentences_and_invented_judgements(monkeypatch):
    fake_llm(monkeypatch, [{"text": "Leo is doing fine. Leo is behind schedule [EV-002]. "
                                    "Access should be ready by 20 Oct 2026 [EV-002]. Nova VPN is active [EV-002]."}])
    b = client.get("/api/cases/ONB-002/brief").json()
    assert [p["text"] for p in b["paragraphs"]] == ["Nova VPN is active."]


def test_brief_never_sends_project_documents(monkeypatch):
    seen = []
    fake_llm(monkeypatch, [{"text": "Nothing to report [EV-008]."}], seen)
    b = client.get("/api/cases/ONB-006/brief").json()
    assert not seen or "/Team/Operations/Onboarding" not in seen[0], "doc_location never reaches the LLM"
    assert all("/Team/Operations/Onboarding" not in p["text"] for p in b["paragraphs"])


def test_brief_template_when_offline():
    b = client.get("/api/cases/ONB-002/brief").json()        # LLM_PROVIDER=mock, no saved answer
    assert b["generated_by"] == "template" and b["as_of"] == "2026-10-14"
    assert b["paragraphs"][0]["text"].startswith("07 Oct 2026: Access request")
    assert all(len(p["source_ids"]) == 1 for p in b["paragraphs"])
    assert b["paragraphs"][-1]["source_ids"] == ["EV-002"]


def test_brief_is_cached_and_regenerated_on_new_evidence(monkeypatch):
    first = client.get("/api/cases/ONB-002/brief").json()
    calls = []
    fake_llm(monkeypatch, [{"text": "Nova VPN is active [EV-002]."}], calls)
    assert client.get("/api/cases/ONB-002/brief").json() == first and not calls, "served from the cache"
    client.post("/api/cases/ONB-002/evidence", json=dict(text="Orion Portal access approved. Leo logged in successfully today. "
                                                             "Helix still pending, ticket HX-221.",
                                                        from_role="Access Support", date="2026-10-15"))
    again = client.get("/api/cases/ONB-002/brief").json()
    assert calls and again["generated_by"] == "llm" and again["as_of"] == "2026-10-15"


# ---------- PDF upload ----------

def test_pdf_upload_extracts_text(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "UPLOADS", tmp_path)
    params = dict(filename="update.pdf", from_role="Access Support", date="2026-10-15")
    r = client.post("/api/cases/ONB-002/evidence/upload", params=params, content=text_pdf("Helix still pending, ticket HX-221."))
    assert r.status_code == 200, r.text
    ev = next(e for e in r.json()["evidence"] if e["evidence_id"] == "EV-009")
    assert ev["text"] == "Helix still pending, ticket HX-221." and ev["file_path"].endswith("EV-009.pdf")
    assert (tmp_path / "EV-009.pdf").exists()


@pytest.mark.parametrize("content, status", [(blank_pdf(), 422), (b"%PDF-1.4 not really", 400)])
def test_pdf_without_text_is_rejected(tmp_path, monkeypatch, content, status):
    monkeypatch.setattr(db, "UPLOADS", tmp_path)
    r = client.post("/api/cases/ONB-002/evidence/upload", content=content,
                    params=dict(filename="scan.pdf", from_role="Access Support", date="2026-10-15"))
    assert r.status_code == status
    if status == 422:
        assert "no text layer" in r.json()["detail"]
    assert "EV-009" not in {e["evidence_id"] for e in client.get("/api/cases/ONB-002").json()["evidence"]}
