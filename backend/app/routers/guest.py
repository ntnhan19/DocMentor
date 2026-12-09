# backend/app/routers/guest.py
"""
Guest access router - allows public to try limited features
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from typing import Optional
import time

from ..database import get_db
from ..models.document import Document
from ..schemas.query import QueryRequest, QueryResponse
from ..services.rag_service_gemini import get_rag_service
from datetime import datetime

router = APIRouter(prefix="/guest", tags=["Guest Access"])

# In-memory rate limiting (simple implementation)
guest_requests = {}  # IP -> (count, timestamp)
MAX_GUEST_REQUESTS = 5  # 5 requests per hour
RATE_LIMIT_WINDOW = 3600  # 1 hour in seconds


def _extract_client_ip(http_request: Request) -> str:
    forwarded = http_request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return http_request.client.host if http_request.client else "unknown"


def check_rate_limit(client_ip: str) -> bool:
    """Simple bounded rate limiting for guest users."""
    current_time = time.time()
    if len(guest_requests) > 2000:
        expired = [ip for ip, (_, ts) in guest_requests.items() if current_time - ts > RATE_LIMIT_WINDOW]
        for ip in expired:
            guest_requests.pop(ip, None)
    
    if client_ip in guest_requests:
        count, timestamp = guest_requests[client_ip]
        
        # Reset if window expired
        if current_time - timestamp > RATE_LIMIT_WINDOW:
            guest_requests[client_ip] = (1, current_time)
            return True
        
        # Check limit
        if count >= MAX_GUEST_REQUESTS:
            return False
        
        # Increment
        guest_requests[client_ip] = (count + 1, timestamp)
        return True
    else:
        guest_requests[client_ip] = (1, current_time)
        return True


@router.get("/demo-documents")
async def get_demo_documents(db: Session = Depends(get_db)):
    """
    Get list of public demo documents for guest users
    
    Returns documents marked as 'demo' in metadata
    """
    # Get documents from a demo user (create one if needed)
    demo_docs = db.query(Document).filter(
        Document.processed == True,
        Document.metadata_['is_demo'].astext == 'true'  # PostgreSQL JSON query
    ).limit(5).all()
    
    if not demo_docs:
        return {
            "message": "No demo documents available",
            "documents": []
        }
    
    return {
        "documents": [
            {
                "id": doc.id,
                "title": doc.title,
                "file_type": doc.file_type,
                "created_at": doc.created_at
            }
            for doc in demo_docs
        ]
    }


@router.post("/query", response_model=QueryResponse)
async def guest_query(
    request: QueryRequest,
    http_request: Request,
    db: Session = Depends(get_db)
):
    """
    Guest query endpoint with IP-based rate limiting.
    """
    client_ip = _extract_client_ip(http_request)
    # Rate limiting
    if not check_rate_limit(client_ip):
        remaining_time = RATE_LIMIT_WINDOW - (time.time() - guest_requests[client_ip][1])
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Try again in {int(remaining_time/60)} minutes."
        )
    
    # Validate documents are demo documents
    demo_docs = db.query(Document).filter(
        Document.id.in_(request.document_ids),
        Document.processed == True,
        Document.metadata_['is_demo'].astext == 'true'
    ).all()
    
    if not demo_docs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guests can only query demo documents. Please register for full access."
        )
    
    valid_doc_ids = [doc.id for doc in demo_docs]
    
    rag_service = get_rag_service()
    
    try:
        from ..utils.prompts import format_context, get_template_for_query, SYSTEM_INSTRUCTION
        
        embedding_service = rag_service.embedding_service
        gemini_service = rag_service.gemini_service
        
        # Search
        matches = await embedding_service.search_similar_chunks(
            query=request.query_text,
            document_ids=valid_doc_ids,
            top_k=request.max_results
        )
        
        if not matches or matches[0]['score'] < 0.25:
            return {
                "query_id": None,
                "query_text": request.query_text,
                "answer": "Xin lỗi, tôi không tìm thấy thông tin liên quan trong tài liệu demo.",
                "sources": [],
                "confidence_score": 0.0,
                "processing_time_ms": 0,
                "created_at": datetime.utcnow()
            }
        
        # Build context
        doc_map = {doc.id: doc for doc in demo_docs}
        context = format_context(matches, doc_map)
        prompt = get_template_for_query(request.query_text).format(
            context=context, question=request.query_text
        )
        
        # Generate answer & normalize citations
        raw_answer = await gemini_service.generate_answer(
            query=request.query_text,
            context=context,
            system_instruction=SYSTEM_INSTRUCTION,
            prompt_override=prompt,
        )
        answer, sources = rag_service.extract_sources_from_response(raw_answer, matches, doc_map)
        
        return {
            "query_id": None,  # Not saved
            "query_text": request.query_text,
            "answer": answer + "\n\n💡 Đăng ký tài khoản để truy vấn không giới hạn!",
            "sources": sources,
            "confidence_score": sum(m['score'] for m in matches) / len(matches),
            "processing_time_ms": 0,
            "created_at": datetime.utcnow()
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


@router.get("/limits")
async def get_guest_limits(http_request: Request):
    """Check remaining guest queries"""
    client_ip = _extract_client_ip(http_request)
    if client_ip in guest_requests:
        count, timestamp = guest_requests[client_ip]
        remaining = MAX_GUEST_REQUESTS - count
        
        if time.time() - timestamp > RATE_LIMIT_WINDOW:
            remaining = MAX_GUEST_REQUESTS
    else:
        remaining = MAX_GUEST_REQUESTS
    
    return {
        "remaining_queries": max(0, remaining),
        "max_queries_per_hour": MAX_GUEST_REQUESTS,
        "message": "Register for unlimited queries!"
    }