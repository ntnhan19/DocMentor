from datetime import datetime, timedelta
from typing import List, Dict, Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, desc, case
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.conversation import Conversation
from ..models.document import Document, Query as QueryModel
from ..models.feedback import Feedback
from ..models.user import User
from ..utils.security import get_current_user

router = APIRouter(prefix="/user/dashboard", tags=["User Dashboard"])


@router.get("/stats")
def get_user_dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Get comprehensive dashboard stats using consolidated SQL aggregations (4 queries instead of 9)."""
    uid = current_user.id

    # 1. Consolidated document metrics
    doc_agg = (
        db.query(
            func.count(Document.id).label("total"),
            func.coalesce(func.sum(case((Document.processed.is_(True), 1), else_=0)), 0).label("processed"),
            func.coalesce(func.sum(Document.file_size), 0).label("total_size"),
        )
        .filter(Document.user_id == uid)
        .one()
    )
    total_documents = int(doc_agg.total or 0)
    total_processed = int(doc_agg.processed or 0)
    total_doc_size = int(doc_agg.total_size or 0)

    docs_by_type = (
        db.query(Document.file_type, func.count(Document.id).label("count"))
        .filter(Document.user_id == uid)
        .group_by(Document.file_type)
        .all()
    )
    file_type_stats = {doc_type: int(count) for doc_type, count in docs_by_type}

    # 2. Consolidated query metrics + conversation count
    q_agg = (
        db.query(
            func.count(QueryModel.id).label("total"),
            func.coalesce(func.sum(QueryModel.execution_time), 0).label("total_time"),
        )
        .filter(QueryModel.user_id == uid)
        .one()
    )
    total_queries = int(q_agg.total or 0)
    total_execution_time = int(q_agg.total_time or 0)
    avg_execution_time = int(total_execution_time / total_queries) if total_queries > 0 else 0

    total_conversations = (
        db.query(func.count(Conversation.id)).filter(Conversation.user_id == uid).scalar() or 0
    )

    # 3. Consolidated feedback metrics
    fb_agg = (
        db.query(
            func.count(Feedback.id).label("total"),
            func.avg(Feedback.rating).label("avg_rating"),
            func.coalesce(func.sum(case((Feedback.rating >= 4, 1), else_=0)), 0).label("positive"),
        )
        .filter(Feedback.user_id == uid)
        .one()
    )
    total_feedbacks = int(fb_agg.total or 0)
    avg_rating = float(fb_agg.avg_rating) if fb_agg.avg_rating is not None else 0.0
    positive_feedbacks = int(fb_agg.positive or 0)

    return {
        "documents": {
            "total": total_documents,
            "processed": total_processed,
            "unprocessed": total_documents - total_processed,
            "total_size_bytes": total_doc_size,
            "by_type": file_type_stats,
        },
        "queries": {
            "total": total_queries,
            "avg_execution_time_ms": avg_execution_time,
            "total_execution_time_ms": total_execution_time,
        },
        "conversations": {
            "total": int(total_conversations),
        },
        "feedback": {
            "total": total_feedbacks,
            "average_rating": round(avg_rating, 2) if avg_rating else 0,
            "positive_feedbacks": positive_feedbacks,
            "positive_percentage": round((positive_feedbacks / total_feedbacks * 100), 1)
            if total_feedbacks > 0
            else 0,
        },
    }


@router.get("/recent-documents")
def get_recent_documents(
    limit: int = 5,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    documents = (
        db.query(
            Document.id,
            Document.title,
            Document.file_type,
            Document.file_size,
            Document.processed,
            Document.created_at,
        )
        .filter(Document.user_id == current_user.id)
        .order_by(desc(Document.created_at))
        .limit(limit)
        .all()
    )
    return [
        {
            "id": doc.id,
            "title": doc.title,
            "file_type": doc.file_type,
            "file_size": doc.file_size,
            "processed": doc.processed,
            "created_at": doc.created_at,
        }
        for doc in documents
    ]


@router.get("/recent-queries")
def get_recent_queries(
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    queries = (
        db.query(
            QueryModel.id,
            QueryModel.query_text,
            QueryModel.response_text,
            QueryModel.execution_time,
            QueryModel.rating,
            QueryModel.created_at,
        )
        .filter(QueryModel.user_id == current_user.id)
        .order_by(desc(QueryModel.created_at))
        .limit(limit)
        .all()
    )
    return [
        {
            "id": q.id,
            "query_text": q.query_text,
            "response_text": q.response_text[:200] if q.response_text else None,
            "execution_time_ms": q.execution_time,
            "rating": q.rating,
            "created_at": q.created_at,
        }
        for q in queries
    ]


@router.get("/popular-queries")
def get_popular_queries(
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    popular = (
        db.query(
            QueryModel.query_text,
            func.count(QueryModel.id).label("count"),
            func.avg(Feedback.rating).label("avg_rating"),
        )
        .filter(QueryModel.user_id == current_user.id)
        .outerjoin(Feedback, QueryModel.id == Feedback.query_id)
        .group_by(QueryModel.query_text)
        .order_by(desc("count"))
        .limit(limit)
        .all()
    )
    return [
        {
            "query_text": q.query_text,
            "count": int(q.count),
            "average_rating": round(float(q.avg_rating), 2) if q.avg_rating else None,
        }
        for q in popular
    ]


@router.get("/weekly-activity")
def get_weekly_activity(
    days: int = 7,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    start_date = datetime.utcnow() - timedelta(days=days)
    activity = (
        db.query(
            func.date(QueryModel.created_at).label("date"),
            func.count(QueryModel.id).label("query_count"),
            func.avg(QueryModel.execution_time).label("avg_time"),
        )
        .filter(QueryModel.user_id == current_user.id, QueryModel.created_at >= start_date)
        .group_by(func.date(QueryModel.created_at))
        .order_by(func.date(QueryModel.created_at))
        .all()
    )
    return [
        {
            "date": str(a.date),
            "query_count": int(a.query_count),
            "avg_execution_time_ms": int(a.avg_time) if a.avg_time else 0,
        }
        for a in activity
    ]


@router.get("/document-distribution")
def get_document_distribution(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    distribution = (
        db.query(
            Document.file_type,
            func.count(Document.id).label("count"),
            func.coalesce(func.sum(Document.file_size), 0).label("total_size"),
            func.coalesce(func.sum(case((Document.processed.is_(True), 1), else_=0)), 0).label("processed_count"),
        )
        .filter(Document.user_id == current_user.id)
        .group_by(Document.file_type)
        .all()
    )
    return [
        {
            "file_type": d.file_type,
            "count": int(d.count),
            "total_size_bytes": int(d.total_size or 0),
            "processed_count": int(d.processed_count or 0),
        }
        for d in distribution
    ]


@router.get("/processing-status")
def get_processing_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    unprocessed = (
        db.query(Document)
        .filter(Document.user_id == current_user.id, Document.processed.is_(False))
        .order_by(desc(Document.created_at))
        .all()
    )

    processing = []
    failed = []
    for doc in unprocessed:
        meta = doc.metadata_ or {}
        status_label = meta.get("processing_status", "pending")
        if status_label == "failed":
            failed.append(
                {
                    "id": doc.id,
                    "title": doc.title,
                    "file_type": doc.file_type,
                    "error": meta.get("error", "Unknown error"),
                    "created_at": doc.created_at,
                }
            )
        else:
            processing.append(
                {
                    "id": doc.id,
                    "title": doc.title,
                    "file_type": doc.file_type,
                    "status": status_label,
                    "progress": meta.get("processing_progress", 0),
                    "created_at": doc.created_at,
                }
            )

    return {"processing": processing, "failed": failed}
