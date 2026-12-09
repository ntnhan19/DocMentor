import asyncio
import os
from unittest.mock import patch
import pymupdf
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.document import Document
from app.models.user import User
from app.services.export_service import ExportService
from app.services.ingestion_queue import IngestionQueue
from app.utils.security import create_access_token


async def test_ingestion_queue_concurrency_dedup_and_retry():
    q = IngestionQueue(concurrency=2, base_backoff=0.02)
    with patch.object(q, "_recover_interrupted_jobs", lambda: []):
        await q.start()

    active = 0
    max_seen = 0
    attempts = {}
    completed = asyncio.Event()
    done_ids = []

    async def fake_process_document(self, db, doc_id, file_path, attempt=1):
        nonlocal active, max_seen
        active += 1
        max_seen = max(max_seen, active)
        attempts[doc_id] = attempt
        await asyncio.sleep(0.05)
        active -= 1
        if doc_id == 101 and attempt == 1:
            raise RuntimeError("Transient 503 network spike")
        done_ids.append(doc_id)
        if len(done_ids) == 3:
            completed.set()

    with patch("app.services.ingestion_queue.DocumentProcessor.process_document", fake_process_document):
        assert q.enqueue(101, "http://example.com/a.pdf") is True
        assert q.enqueue(101, "http://example.com/a.pdf") is False
        assert q.enqueue(102, "http://example.com/b.pdf") is True
        assert q.enqueue(103, "http://example.com/c.pdf") is True
        await asyncio.wait_for(completed.wait(), timeout=5.0)

    await q.stop()
    assert max_seen <= 2
    assert attempts[101] == 2
    assert set(done_ids) == {101, 102, 103}


def test_vietnamese_pdf_export_and_xml_escaping():
    exporter = ExportService()
    pdf_path = exporter.export_summary_to_pdf(
        document_title="Giáo trình Trí Tuệ Nhân Tạo & Học Sâu <2026>",
        summary="Thuật toán có độ phức tạp O(n < m) & đạt độ chính xác 98.5% với tiếng Việt đầy đủ dấu: ắ, ậ, ệ, ư, ơ, đ.",
        metadata={"length": "medium", "word_count": 22},
    )
    try:
        assert os.path.exists(pdf_path)
        with pymupdf.open(pdf_path) as doc:
            extracted = doc[0].get_text("text")
        assert "TÓM TẮT TÀI LIỆU" in extracted
        assert "O(n < m) & đạt độ chính xác" in extracted
        assert "ắ, ậ, ệ, ư, ơ, đ" in extracted
    finally:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)


def test_dashboard_and_guest_endpoints():
    db = SessionLocal()
    try:
        user = db.query(User).first()
    finally:
        db.close()

    with patch("app.services.ingestion_queue.IngestionQueue._recover_interrupted_jobs", lambda self: []), \
         TestClient(app) as client:
        # Guest IP isolation via X-Forwarded-For
        r1 = client.get("/guest/limits", headers={"X-Forwarded-For": "203.0.113.10"})
        assert r1.status_code == 200
        assert r1.json()["remaining_queries"] == 5

        if user:
            token = create_access_token({"sub": user.email, "user_id": user.id})
            headers = {"Authorization": f"Bearer {token}"}

            dist = client.get("/user/dashboard/document-distribution", headers=headers)
            assert dist.status_code == 200, dist.text
            assert isinstance(dist.json(), list)

            stats = client.get("/user/dashboard/stats", headers=headers)
            assert stats.status_code == 200, stats.text
            assert "documents" in stats.json() and "queries" in stats.json()

            proc = client.get("/user/dashboard/processing-status", headers=headers)
            assert proc.status_code == 200, proc.text
            assert "processing" in proc.json() and "failed" in proc.json()

            # Test local document preview & download endpoints via temporary local txt doc
            os.makedirs("uploads", exist_ok=True)
            tmp_txt = os.path.abspath(os.path.join("uploads", "_test_preview_doc.txt"))
            with open(tmp_txt, "w", encoding="utf-8") as f:
                f.write("# Tiêu đề thử nghiệm\nNội dung kiểm tra chức năng xem trước tiếng Việt.")

            db2 = SessionLocal()
            temp_doc_id = None
            try:
                temp_doc = Document(
                    user_id=user.id,
                    title="Tài liệu kiểm tra tiếng Việt.txt",
                    file_path=tmp_txt,
                    file_type="txt",
                    file_size=80,
                    processed=True,
                )
                db2.add(temp_doc)
                db2.commit()
                db2.refresh(temp_doc)
                temp_doc_id = temp_doc.id

                prev_res = client.get(f"/documents/{temp_doc_id}/preview", headers=headers)
                assert prev_res.status_code == 200, prev_res.text
                assert "Nội dung kiểm tra chức năng xem trước" in prev_res.json()["preview_text"]

                dl_res = client.get(f"/documents/{temp_doc_id}/download", headers=headers)
                assert dl_res.status_code == 200
                assert "Tiêu đề thử nghiệm" in dl_res.content.decode("utf-8")
            finally:
                if temp_doc_id:
                    row = db2.query(Document).filter(Document.id == temp_doc_id).first()
                    if row:
                        db2.delete(row)
                        db2.commit()
                db2.close()
                if os.path.exists(tmp_txt):
                    os.remove(tmp_txt)


if __name__ == "__main__":
    asyncio.run(test_ingestion_queue_concurrency_dedup_and_retry())
    test_vietnamese_pdf_export_and_xml_escaping()
    test_dashboard_and_guest_endpoints()
    print("ALL PHASE 3 & FINAL POLISH CHECKS PASSED!")
