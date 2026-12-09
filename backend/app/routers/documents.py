import asyncio
import logging
import mimetypes
import os
from typing import List, Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status, Query, BackgroundTasks
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from ..database import get_db, SessionLocal
from ..schemas.document import (
    DocumentResponse, 
    DocumentList, 
    DocumentUploadResponse,
    DocumentUpdate,
    DocumentStats
)
from ..services.document_service import DocumentService
from ..services.document_processor import DocumentProcessor
from ..services.ingestion_queue import ingestion_queue
from ..utils.security import get_current_user
from ..models.user import User
from ..models.document import Document
from ..utils.cache import cache
from app.database import SessionLocal

router = APIRouter(prefix="/documents", tags=["Documents"])
logger = logging.getLogger(__name__)

# --- Background Task ---
async def process_document_background(doc_id: int, file_path: str):
    db = SessionLocal() 
    try:
        processor = DocumentProcessor()
        await processor.process_document(db, doc_id, file_path)
    except Exception as e:
        logger.error(f"❌ Background processing failed for doc {doc_id}: {e}")
    finally:
        db.close()

@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    background_tasks: BackgroundTasks, # ✨ Inject BackgroundTasks
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # 1. Lưu file vật lý & tạo DB record (rất nhanh)
    new_doc = await DocumentService.upload_document(
        db=db, 
        file=file, 
        user=current_user
    )

    # 2. Đẩy vào hàng đợi xử lý nền có giới hạn đồng thời, retry & progress %
    if not ingestion_queue.enqueue(new_doc.id, new_doc.file_path):
        background_tasks.add_task(process_document_background, new_doc.id, new_doc.file_path)
    cache.delete_prefix(f"user:{current_user.id}:docs:")

    return new_doc

# --- STREAM / DOWNLOAD FILE (Hỗ trợ cả Supabase lẫn Local & tránh lỗi CORS Redirect) ---
@router.get("/{document_id}/download")
async def download_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stream raw document bytes with proper MIME type and UTF-8 safe filename header."""
    doc = DocumentService.get_document_by_id(db, document_id, current_user)
    ext = (doc.file_type or "").lower().lstrip(".")
    fallback_mime = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain; charset=utf-8",
    }.get(ext)
    media_type = (
        (doc.metadata_ or {}).get("mime_type")
        or fallback_mime
        or mimetypes.guess_type(doc.title or "")[0]
        or "application/octet-stream"
    )
    encoded_name = quote(doc.title or f"document.{ext or 'bin'}")
    headers = {"Content-Disposition": f"inline; filename*=UTF-8''{encoded_name}"}

    if doc.file_path and doc.file_path.startswith("http"):
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=45.0) as client:
                upstream = await client.get(doc.file_path)
                upstream.raise_for_status()
                return Response(content=upstream.content, media_type=media_type, headers=headers)
        except Exception as e:
            logger.error(f"❌ Failed to proxy file {document_id} from cloud: {e}")
            raise HTTPException(status_code=502, detail="Không thể tải tệp gốc từ đám mây.")

    if doc.file_path and os.path.exists(doc.file_path):
        return FileResponse(path=doc.file_path, media_type=media_type, headers=headers)

    raise HTTPException(status_code=404, detail="Không tìm thấy tệp gốc của tài liệu này.")


@router.get("/{document_id}/preview")
async def preview_document_content(
    document_id: int,
    max_chars: int = Query(6000, ge=200, le=30000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Extract and cache a clean Markdown/text preview for PDF, DOCX, or TXT."""
    doc = DocumentService.get_document_by_id(db, document_id, current_user)
    cache_key = f"doc_preview:{doc.id}:{max_chars}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    processor = DocumentProcessor()
    try:
        file_bytes = await processor._get_file_content(doc.file_path)
        ext = (doc.file_type or "").lower().lstrip(".")
        if ext == "pdf":
            text = await processor.extract_pdf_with_ocr_fallback(file_bytes)
        elif ext in ("docx", "doc"):
            text = await asyncio.to_thread(processor.extract_docx, file_bytes)
        elif ext == "txt":
            text = await asyncio.to_thread(processor.extract_txt, file_bytes)
        else:
            text = await processor.extract_pdf_with_ocr_fallback(file_bytes)
    except Exception as e:
        logger.error(f"❌ Preview extraction failed for doc {document_id}: {e}")
        raise HTTPException(status_code=400, detail=f"Không thể trích xuất xem trước: {e}")

    meta = doc.metadata_ or {}
    total_chars = meta.get("total_characters") or len(text)
    payload = {
        "document_id": doc.id,
        "title": doc.title,
        "file_type": ext,
        "file_size": doc.file_size,
        "processed": doc.processed,
        "total_characters": total_chars,
        "total_chunks": meta.get("total_chunks"),
        "truncated": len(text) > max_chars,
        "preview_text": text[:max_chars],
    }
    cache.set(cache_key, payload, ttl_seconds=600)
    return payload

@router.get("/", response_model=DocumentList)
def get_documents(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    file_type: Optional[List[str]] = Query(None),
    processed: Optional[bool] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    size_min: Optional[int] = Query(None, ge=0),
    size_max: Optional[int] = Query(None, ge=0),
    sort_by: Optional[str] = Query("created_at", regex="^(created_at|updated_at|file_size|title)$"),
    order: Optional[str] = Query("desc", regex="^(asc|desc)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from datetime import datetime, time
    start_dt = None; end_dt = None
    if date_from:
        try:
            d = datetime.strptime(date_from, "%Y-%m-%d")
            start_dt = datetime.combine(d.date(), time.min)
        except ValueError: raise HTTPException(status_code=400, detail="date_from invalid")
    if date_to:
        try:
            d = datetime.strptime(date_to, "%Y-%m-%d")
            end_dt = datetime.combine(d.date(), time.max)
        except ValueError: raise HTTPException(status_code=400, detail="date_to invalid")

    cache_key = (
        f"user:{current_user.id}:docs:s={skip}:l={limit}:q={search or ''}:"
        f"ft={'|'.join(file_type) if file_type else ''}:p={processed}:"
        f"df={date_from}:dt={date_to}:sm={size_min}:sx={size_max}:so={sort_by}:o={order}"
    )

    cached = cache.get(cache_key)
    if cached: return cached

    documents = DocumentService.get_user_documents(
        db, current_user, skip, limit, search, file_type, processed, 
        start_dt, end_dt, size_min, size_max, sort_by, order
    )
    total = DocumentService.count_user_documents(
        db, current_user, search, file_type, processed, start_dt, end_dt, size_min, size_max
    )
    
    result = DocumentList(total=total, documents=documents)
    try: cache.set(cache_key, result, ttl_seconds=120)
    except Exception: pass
    
    return result

# --- Other CRUD Endpoints (Giữ nguyên) ---
@router.get("/stats", response_model=DocumentStats)
def get_document_stats(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return DocumentService.get_user_stats(db, current_user)

@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return DocumentService.get_document_by_id(db, document_id, current_user)

@router.put("/{document_id}", response_model=DocumentResponse)
def update_document(
    document_id: int, document_update: DocumentUpdate, 
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    updated = DocumentService.update_document(
        db, document_id, current_user, title=document_update.title, metadata=document_update.metadata
    )
    cache.delete_prefix(f"user:{current_user.id}:docs:")
    return updated

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    DocumentService.delete_document(db, document_id, current_user)
    cache.delete_prefix(f"user:{current_user.id}:docs:")
    cache.delete_prefix(f"doc_preview:{document_id}:")
    return None