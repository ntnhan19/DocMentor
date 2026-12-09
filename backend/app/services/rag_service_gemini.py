from functools import lru_cache
from sqlalchemy.orm import Session
from typing import List, Dict, Tuple, Optional
import json
import logging
import re
import time
from fastapi import BackgroundTasks

from ..models.document import Document, Query as QueryModel
from ..models.user import User
from .embedding_service_gemini import get_embedding_service
from .gemini_service import get_gemini_service
from ..utils.text_normalizer import normalize_text
from ..utils.prompts import (
    SYSTEM_INSTRUCTION,
    format_context,
    get_template_for_query,
    NO_RESULT_RESPONSE,
)

logger = logging.getLogger(__name__)


class RAGServiceGemini:
    """RAG Service with multi-turn query rewriting, dynamic prompt templates, and citation normalization."""

    def __init__(self):
        self.embedding_service = get_embedding_service()
        self.gemini_service = get_gemini_service()

    def extract_sources_from_response(
        self,
        answer_text: str,
        retrieved_chunks: List[Dict],
        doc_map: Dict[int, Document],
    ) -> Tuple[str, List[Dict]]:
        if not answer_text:
            return answer_text, []

        full_citation_map = {}
        for idx, chunk in enumerate(retrieved_chunks, 1):
            doc = doc_map.get(int(chunk.get("document_id")))
            full_citation_map[idx] = {
                "document_id": str(chunk.get("document_id")),
                "document_title": doc.title if doc else chunk.get("metadata", {}).get("title", "Tài liệu"),
                "page_number": chunk.get("page_number") or chunk.get("metadata", {}).get("page"),
                "similarity_score": round(chunk.get("score", 0.0), 3),
                "text": chunk.get("text", "")[:500],
            }

        citation_pattern = r"\[(\d+(?:,\s*\d+)*)\]"
        used_old_indices = []
        for match in re.finditer(citation_pattern, answer_text):
            nums = [int(n.strip()) for n in match.group(1).split(",") if n.strip().isdigit()]
            for n in nums:
                if n in full_citation_map and n not in used_old_indices:
                    used_old_indices.append(n)

        if not used_old_indices and retrieved_chunks:
            used_old_indices = [1, 2, 3][: len(retrieved_chunks)]

        new_mapping = {old: i + 1 for i, old in enumerate(used_old_indices)}
        final_sources = [full_citation_map[old] for old in used_old_indices if old in full_citation_map]

        def replace_match(match):
            nums = [int(n.strip()) for n in match.group(1).split(",") if n.strip().isdigit()]
            new_nums = [new_mapping[n] for n in nums if n in new_mapping]
            if not new_nums:
                return match.group(0)
            return f"[{', '.join(map(str, sorted(set(new_nums))))}]"

        normalized_text = re.sub(citation_pattern, replace_match, answer_text)
        cleaned_text = re.sub(r"\[(?:Nguồn|Source)\s*\d+:\s*[^\]]+\]", "", normalized_text).strip()
        cleaned_text = re.sub(r"(?i)\n+━+\s*📚?\s*NGUỒN THAM KHẢO.*$", "", cleaned_text, flags=re.DOTALL).strip()

        return cleaned_text, final_sources

    def _get_recent_history(self, db: Session, conversation_id: Optional[int], user_id: int) -> List[Tuple[str, str]]:
        if not conversation_id:
            return []
        rows = (
            db.query(QueryModel)
            .filter(
                QueryModel.conversation_id == conversation_id,
                QueryModel.user_id == user_id,
            )
            .order_by(QueryModel.created_at.desc())
            .limit(3)
            .all()
        )
        return [(r.query_text, r.response_text or "") for r in reversed(rows)]

    async def query_documents_stream(
        self,
        db: Session,
        user: User,
        query_text: str,
        document_ids: List[int],
        max_results: int = 6,
        conversation_id: Optional[int] = None,
        background_tasks: Optional[BackgroundTasks] = None,
    ):
        start_time = time.time()
        accumulated_answer = ""

        try:
            all_selected_docs = (
                db.query(Document)
                .filter(Document.id.in_(document_ids), Document.user_id == user.id)
                .all()
            )
            if not all_selected_docs:
                yield json.dumps({"answer": "Không tìm thấy tài liệu phù hợp.", "is_done": True})
                return

            unprocessed_docs = [d for d in all_selected_docs if not d.processed]
            retryable_unprocessed = [
                d for d in unprocessed_docs
                if (d.metadata_ or {}).get("processing_status") != "failed"
            ]
            if retryable_unprocessed:
                from .ingestion_queue import ingestion_queue
                from ..routers.documents import process_document_background

                for doc in retryable_unprocessed:
                    if not ingestion_queue.enqueue(doc.id, doc.file_path) and background_tasks:
                        background_tasks.add_task(process_document_background, doc.id, doc.file_path)

            processed_docs = [d for d in all_selected_docs if d.processed]
            if not processed_docs:
                if not retryable_unprocessed:
                    err_detail = (unprocessed_docs[0].metadata_ or {}).get("error", "Không thể trích xuất nội dung")
                    yield json.dumps({
                        "answer": f"⚠️ Tài liệu gặp lỗi khi xử lý ({err_detail}). Vui lòng thử tải lại tài liệu.",
                        "is_done": True,
                    })
                    return
                yield json.dumps({"is_processing": True, "answer": "Tài liệu đang được nạp vào bộ nhớ...", "is_done": True})
                return

            valid_doc_ids = [doc.id for doc in processed_docs]
            doc_map = {doc.id: doc for doc in processed_docs}

            # Multi-turn query rewriting when inside an active conversation
            history = self._get_recent_history(db, conversation_id, user.id)
            t_rewrite = time.perf_counter()
            search_query = (
                await self.gemini_service.rewrite_query_with_history(query_text, history)
                if history
                else query_text
            )
            rewrite_ms = int((time.perf_counter() - t_rewrite) * 1000) if history else 0

            t_retrieve = time.perf_counter()
            matches = await self.embedding_service.search_similar_chunks(
                query=search_query,
                document_ids=valid_doc_ids,
                top_k=max_results,
            )
            retrieve_ms = int((time.perf_counter() - t_retrieve) * 1000)

            if not matches or (
                matches[0].get("dense_score", matches[0]["score"]) < 0.25
                and matches[0].get("rerank_score", 0.0) < 0.05
            ):
                yield json.dumps({"answer": NO_RESULT_RESPONSE.format(query=query_text), "is_done": True})
                return

            context = format_context(matches, doc_map)
            template = get_template_for_query(query_text)
            history_block = ""
            if history:
                turns = "\n".join(f"- Hỏi: {q}\n  Đáp: {a[:250]}" for q, a in history)
                history_block = f"\n\nLỊCH SỬ HỘI THOẠI GẦN ĐÂY (chỉ dùng để hiểu mạch câu hỏi):\n{turns}"
            prompt = template.format(context=context, question=f"{query_text}{history_block}")

            ttfb_ms = None
            async for text_chunk in self.gemini_service.generate_answer_stream(
                query=query_text,
                context=context,
                system_instruction=SYSTEM_INSTRUCTION,
                prompt_override=prompt,
            ):
                if ttfb_ms is None:
                    ttfb_ms = int((time.time() - start_time) * 1000)
                accumulated_answer += text_chunk
                yield json.dumps({"chunk": text_chunk})

            cleaned_answer, sources = self.extract_sources_from_response(
                accumulated_answer, matches, doc_map
            )
            total_ms = int((time.time() - start_time) * 1000)
            metrics = {
                "rewrite_ms": rewrite_ms,
                "retrieve_rerank_ms": retrieve_ms,
                "ttfb_ms": ttfb_ms or total_ms,
                "total_ms": total_ms,
                "retrieved_chunks": len(matches),
                "top_rerank_score": round(matches[0].get("rerank_score", matches[0]["score"]), 4),
            }
            logger.info(f"[RAG_METRICS] conv={conversation_id} docs={valid_doc_ids} {metrics}")

            query_record = QueryModel(
                user_id=user.id,
                conversation_id=conversation_id,
                query_text=query_text,
                normalized_query=normalize_text(query_text),
                response_text=cleaned_answer,
                sources=sources,
                execution_time=total_ms,
            )
            query_record.documents = processed_docs
            db.add(query_record)
            db.commit()
            db.refresh(query_record)

            yield json.dumps(
                {
                    "query_id": query_record.id,
                    "answer": cleaned_answer,
                    "sources": sources,
                    "metrics": metrics,
                    "is_done": True,
                }
            )
        except Exception as e:
            logger.error(f"Error in streaming RAG: {e}", exc_info=True)
            yield json.dumps({"error": str(e), "is_done": True})

    def get_user_query_history(
        self, db: Session, user: User, skip: int = 0, limit: int = 50
    ) -> List[QueryModel]:
        return (
            db.query(QueryModel)
            .filter(QueryModel.user_id == user.id)
            .order_by(QueryModel.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )


@lru_cache()
def get_rag_service() -> RAGServiceGemini:
    return RAGServiceGemini()
