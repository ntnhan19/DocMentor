import asyncio
import logging
from typing import Dict, Any, Tuple
import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models.document import Document
from ..models.user import User
from .gemini_service import get_gemini_service
from .document_processor import DocumentProcessor

logger = logging.getLogger(__name__)

MAX_ANALYSIS_CHARS = 120_000


class AnalysisService:
    """Service for document analysis features (Summary, Key Concepts, Quiz)."""

    def __init__(self):
        self.gemini_service = get_gemini_service()
        self.doc_processor = DocumentProcessor()

    async def _download_file(self, file_path: str) -> bytes:
        if file_path.startswith("http"):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(file_path, timeout=30.0)
                    response.raise_for_status()
                    return response.content
            except Exception as e:
                logger.error(f"Failed to download file for analysis: {e}")
                raise HTTPException(status_code=400, detail="Could not download file content")
        return await asyncio.to_thread(self._read_local_file, file_path)

    @staticmethod
    def _read_local_file(file_path: str) -> bytes:
        with open(file_path, "rb") as f:
            return f.read()

    async def _load_document_text(self, db: Session, user: User, document_id: int) -> Tuple[Document, str]:
        document = (
            db.query(Document)
            .filter(Document.id == document_id, Document.user_id == user.id)
            .first()
        )
        if not document:
            raise HTTPException(status_code=404, detail="Document not found")

        file_bytes = await self._download_file(document.file_path)
        file_ext = (document.file_type or "").lower()

        try:
            if "pdf" in file_ext:
                text = await self.doc_processor.extract_pdf_with_ocr_fallback(file_bytes)
            elif "docx" in file_ext or "doc" in file_ext:
                text = await asyncio.to_thread(self.doc_processor.extract_docx, file_bytes)
            elif "txt" in file_ext:
                text = await asyncio.to_thread(self.doc_processor.extract_txt, file_bytes)
            else:
                text = await self.doc_processor.extract_pdf_with_ocr_fallback(file_bytes)
        except Exception:
            raise HTTPException(status_code=400, detail=f"Could not read document content ({file_ext})")

        if len(text.strip()) < 50:
            raise HTTPException(status_code=400, detail="Document content is too short/empty")

        return document, text[:MAX_ANALYSIS_CHARS]

    async def generate_summary(
        self,
        db: Session,
        user: User,
        document_id: int,
        length: str = "medium",
    ) -> Dict[str, Any]:
        try:
            document, text = await self._load_document_text(db, user, document_id)
            summary = await self.gemini_service.generate_summary(text, length)
            return {
                "document_id": document.id,
                "document_title": document.title,
                "summary": summary,
                "length": length,
                "word_count": len(summary.split()),
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error generating summary: {e}")
            raise HTTPException(status_code=500, detail=f"Analysis failed: {e}")

    async def extract_concepts(
        self,
        db: Session,
        user: User,
        document_id: int,
        max_concepts: int = 10,
    ) -> Dict[str, Any]:
        try:
            document, text = await self._load_document_text(db, user, document_id)
            concepts = await self.gemini_service.extract_key_concepts(text, max_concepts)
            return {
                "document_id": document.id,
                "document_title": document.title,
                "concepts": concepts,
                "count": len(concepts),
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error extracting concepts: {e}")
            raise HTTPException(status_code=500, detail=f"Concept extraction failed: {e}")

    async def generate_quiz(
        self,
        db: Session,
        user: User,
        document_id: int,
        num_questions: int = 5,
        difficulty: str = "medium",
    ) -> Dict[str, Any]:
        try:
            document, text = await self._load_document_text(db, user, document_id)
            questions = await self.gemini_service.generate_quiz(text, num_questions, difficulty)
            return {
                "document_id": document.id,
                "document_title": document.title,
                "questions": questions,
                "difficulty": difficulty,
                "total_questions": len(questions),
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error generating quiz in service: {e}")
            raise HTTPException(status_code=500, detail=f"Quiz generation failed: {e}")
