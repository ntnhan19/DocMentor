import asyncio
import io
import time

import bcrypt
import pymupdf
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import app
from app.services.document_processor import DocumentProcessor, _PAGE_RE
from app.services.embedding_service_gemini import get_embedding_service
from app.services.gemini_service import get_gemini_service
from app.services.rag_service_gemini import get_rag_service
from app.utils.cache import SimpleCache
from app.utils.security import (
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
)


def test_app_and_health():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert "gemini" in body["ai"]


def test_security_jwt_and_passwords():
    # Argon2 hash + verify
    pw_hash = get_password_hash("DocMentor@2026")
    assert pw_hash.startswith("$argon2")
    assert verify_password("DocMentor@2026", pw_hash) is True
    assert verify_password("wrong", pw_hash) is False

    # Legacy bcrypt fallback
    legacy_hash = bcrypt.hashpw(b"LegacyPass123", bcrypt.gensalt()).decode("utf-8")
    assert verify_password("LegacyPass123", legacy_hash) is True
    assert verify_password("wrong", legacy_hash) is False

    # PyJWT round-trip
    token = create_access_token({"sub": "student@docmentor.edu", "user_id": 42})
    decoded = decode_access_token(token)
    assert decoded.email == "student@docmentor.edu"
    assert decoded.user_id == 42


def test_bounded_cache_and_prefix_delete():
    c = SimpleCache(maxsize=3)
    c.set("user:1:docs:p=1", [1], ttl_seconds=60)
    c.set("user:1:docs:p=2", [2], ttl_seconds=60)
    c.set("user:2:docs:p=1", [3], ttl_seconds=60)
    assert c.get("user:1:docs:p=1") == [1]

    c.delete_prefix("user:1:docs:")
    assert c.get("user:1:docs:p=1") is None
    assert c.get("user:1:docs:p=2") is None
    assert c.get("user:2:docs:p=1") == [3]

    c.set("short", "ok", ttl_seconds=0.05)
    time.sleep(0.08)
    assert c.get("short") is None


def test_pdf_multi_chunk_page_tracking():
    proc = DocumentProcessor()
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_textbox(pymupdf.Rect(40, 40, 550, 800), "Page one content sentence for RAG testing. " * 75, fontsize=9)
    p2 = pdf.new_page()
    p2.insert_textbox(pymupdf.Rect(40, 40, 550, 800), "Page two distinct section text here. " * 75, fontsize=9)
    pdf_bytes = pdf.tobytes()
    pdf.close()

    extracted = proc.extract_pdf(pdf_bytes)
    chunks = proc.text_splitter.split_text(extracted)
    assert len(chunks) >= 4, f"Expected >=4 chunks across 2 long pages, got {len(chunks)}"

    current_page = 1
    pages = []
    for chunk_text in chunks:
        found = [int(m) for m in _PAGE_RE.findall(chunk_text)]
        chunk_page = found[0] if found else current_page
        if found:
            current_page = found[-1]
        pages.append(chunk_page)

    assert all(p in (1, 2) for p in pages), f"No chunk should lose page_number (got {pages})"
    assert 1 in pages and 2 in pages


def test_docx_headings_and_tables():
    proc = DocumentProcessor()
    doc = DocxDocument()
    doc.add_heading("Chương 1: Tổng quan AI", level=1)
    doc.add_paragraph("Đoạn mở đầu giới thiệu hệ thống.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Mô hình"
    table.cell(0, 1).text = "Số chiều"
    table.cell(1, 0).text = "gemini-embedding-001"
    table.cell(1, 1).text = "768"

    buf = io.BytesIO()
    doc.save(buf)
    extracted = proc.extract_docx(buf.getvalue())

    assert "# Chương 1: Tổng quan AI" in extracted
    assert "| Mô hình | Số chiều |" in extracted
    assert "| gemini-embedding-001 | 768 |" in extracted


def test_citation_normalization():
    rag = get_rag_service()
    chunks = [
        {"document_id": 1, "page_number": 2, "score": 0.88, "text": "Chunk A"},
        {"document_id": 1, "page_number": 4, "score": 0.81, "text": "Chunk B"},
        {"document_id": 1, "page_number": 9, "score": 0.79, "text": "Chunk C"},
    ]
    cleaned, sources = rag.extract_sources_from_response(
        "Kết quả đạt 95% [3] và giảm chi phí [1, 3].\n━━━ 📚 NGUỒN THAM KHẢO\nbịa thêm",
        chunks,
        {},
    )
    assert "[1]" in cleaned and "[1, 2]" in cleaned
    assert "NGUỒN THAM KHẢO" not in cleaned
    assert len(sources) == 2


async def test_live_genai_sdk():
    emb = await get_embedding_service().create_query_embedding("RAG với Gemini hoạt động thế nào?")
    assert len(emb) == 768

    streamed = []
    async for ch in get_gemini_service().generate_answer_stream(
        query="IT4890 có mấy tín chỉ?",
        context="Học phần IT4890 có khối lượng 4 tín chỉ.",
        system_instruction="Trả lời ngắn gọn dựa trên context.",
    ):
        streamed.append(ch)
    full_stream = "".join(streamed)
    assert "4" in full_stream, f"Expected streamed answer containing '4', got: {full_stream}"

    concepts = await get_gemini_service().extract_key_concepts(
        "Retrieval-Augmented Generation (RAG) kết hợp Vector Database như Pinecone với Large Language Model Gemini để giảm Hallucination.",
        max_concepts=3,
    )
    assert 1 <= len(concepts) <= 3, f"Expected 1..3 concepts, got {concepts}"


if __name__ == "__main__":
    test_app_and_health()
    test_security_jwt_and_passwords()
    test_bounded_cache_and_prefix_delete()
    test_pdf_multi_chunk_page_tracking()
    test_docx_headings_and_tables()
    test_citation_normalization()
    asyncio.run(test_live_genai_sdk())
    print("ALL PHASE 1 CHECKS PASSED!")
