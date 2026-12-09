from datetime import datetime
import asyncio
import io
import logging
import os
import re
from typing import List, Dict, Any

import httpx
import pymupdf
import pymupdf4llm
from docx import Document as DocxDocument
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy.orm import Session

from ..models.document import Document
from .embedding_service_gemini import get_embedding_service
from .gemini_service import get_gemini_service

logger = logging.getLogger(__name__)

_PAGE_RE = re.compile(r"\[Page (\d+)\]")
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+)$", re.MULTILINE)
MAX_MULTIMODAL_PDF_BYTES = 20 * 1024 * 1024  # 20MB inline PDF limit for Gemini Vision OCR


class DocumentProcessor:
    def __init__(self):
        self.embedding_service = get_embedding_service()
        self.gemini_service = get_gemini_service()
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=120,
            length_function=len,
            separators=["\n# ", "\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
        )

    async def _get_file_content(self, file_path: str) -> bytes:
        """Download file content from URL (async) or read local file in thread."""
        if file_path.startswith("http"):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(file_path, timeout=30.0)
                    response.raise_for_status()
                    return response.content
            except Exception as e:
                raise Exception(f"Failed to download file from Cloud: {e}")

        if not os.path.exists(file_path):
            raise Exception(f"File not found on server (Local): {file_path}")
        return await asyncio.to_thread(self._read_local_bytes, file_path)

    @staticmethod
    def _read_local_bytes(file_path: str) -> bytes:
        with open(file_path, "rb") as f:
            return f.read()

    async def extract_pdf_with_ocr_fallback(self, file_bytes: bytes) -> str:
        """Extract structured Markdown via pymupdf4llm; fallback to Gemini Vision OCR for scanned PDFs."""
        text = await asyncio.to_thread(self.extract_pdf, file_bytes)
        stripped = _PAGE_RE.sub("", text).strip()
        if len(stripped) >= 40:
            return text

        if len(file_bytes) <= MAX_MULTIMODAL_PDF_BYTES:
            logger.info("Low text yield on PDF; invoking Gemini Multimodal OCR fallback...")
            ocr_text = await self.gemini_service.ocr_pdf_bytes(file_bytes)
            if ocr_text and len(ocr_text.strip()) >= 20:
                return ocr_text
        return text

    def build_contextual_chunks(
        self,
        text: str,
        doc_title: str,
        file_type: str,
    ) -> List[Dict[str, Any]]:
        """Split Markdown text while tracking active page_number and section heading hierarchy."""
        raw_chunks = self.text_splitter.split_text(text)
        chunks_with_metadata: List[Dict[str, Any]] = []

        current_page = 1 if file_type == "pdf" else 0
        heading_stack: Dict[int, str] = {}

        for idx, chunk_text in enumerate(raw_chunks):
            found_pages = [int(m) for m in _PAGE_RE.findall(chunk_text)]
            chunk_page = found_pages[0] if found_pages else current_page
            if found_pages:
                current_page = found_pages[-1]

            # Capture active section before/inside this chunk
            section_before = " > ".join(heading_stack[k] for k in sorted(heading_stack))
            headings_in_chunk = _HEADING_RE.findall(chunk_text)
            for hashes, title in headings_in_chunk:
                level = len(hashes)
                clean_heading = title.strip("*# ").strip()[:80]
                if clean_heading:
                    heading_stack[level] = clean_heading
                    for deeper in [k for k in heading_stack if k > level]:
                        del heading_stack[deeper]

            active_section = (
                " > ".join(heading_stack[k] for k in sorted(heading_stack))
                if headings_in_chunk
                else section_before
            )

            # Prepend compact contextual breadcrumb if chunk doesn't already open with a heading
            clean_body = _PAGE_RE.sub("", chunk_text).strip()
            if not clean_body:
                continue

            if active_section and not clean_body.startswith("#"):
                contextual_text = f"[Mục: {active_section}]\n{clean_body}"
            else:
                contextual_text = clean_body

            chunks_with_metadata.append(
                {
                    "text": contextual_text,
                    "chunk_index": len(chunks_with_metadata),
                    "page_number": chunk_page,
                    "metadata": {
                        "file_type": file_type,
                        "title": doc_title,
                        "section": active_section[:120] if active_section else "",
                    },
                }
            )

        return chunks_with_metadata

    @staticmethod
    def _update_progress(db: Session, document_id: int, status_label: str, progress: int, extra: dict = None):
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            meta = dict(doc.metadata_ or {})
            meta["processing_status"] = status_label
            meta["processing_progress"] = progress
            if extra:
                meta.update(extra)
            doc.metadata_ = meta
            db.add(doc)
            db.commit()

    async def process_document(self, db: Session, document_id: int, file_path: str, attempt: int = 1):
        try:
            logger.info(f"START Processing document {document_id} (attempt {attempt})")
            document = db.query(Document).filter(Document.id == document_id).first()
            if not document:
                raise Exception(f"Document {document_id} not found")

            self._update_progress(db, document_id, "processing", 15, {"attempt": attempt})

            file_ext = (document.file_type or "").lower()
            if not file_ext and "." in file_path:
                file_ext = file_path.split("?")[0].split(".")[-1].lower()

            file_bytes = await self._get_file_content(file_path)
            self._update_progress(db, document_id, "processing", 40)

            if file_ext == "pdf":
                text = await self.extract_pdf_with_ocr_fallback(file_bytes)
            elif file_ext == "docx":
                text = await asyncio.to_thread(self.extract_docx, file_bytes)
            elif file_ext == "txt":
                text = await asyncio.to_thread(self.extract_txt, file_bytes)
            else:
                try:
                    text = await self.extract_pdf_with_ocr_fallback(file_bytes)
                    file_ext = "pdf"
                except Exception:
                    raise Exception(f"Unsupported file type: {file_ext}")

            if not text or len(text.strip()) < 10:
                raise Exception("Document text content is too empty to process.")

            chunks_with_metadata = self.build_contextual_chunks(
                text=text,
                doc_title=document.title,
                file_type=file_ext,
            )
            self._update_progress(db, document_id, "processing", 75)

            await self.embedding_service.store_chunks(
                document_id=document_id,
                chunks=chunks_with_metadata,
            )

            document = db.query(Document).filter(Document.id == document_id).first()
            if document:
                existing_metadata = dict(document.metadata_ or {})
                existing_metadata.pop("error", None)
                document.metadata_ = {
                    **existing_metadata,
                    "total_chunks": len(chunks_with_metadata),
                    "total_characters": len(text),
                    "processing_status": "completed",
                    "processing_progress": 100,
                    "processed_at": datetime.now().isoformat(),
                }
                document.processed = True
                db.add(document)
                db.commit()
                from ..utils.cache import cache
                cache.delete_prefix(f"user:{document.user_id}:docs:")
                logger.info(f"[DONE] Processed document {document_id} ({len(chunks_with_metadata)} chunks)")

            return True

        except Exception as e:
            logger.error(f"Error processing document {document_id}: {e}")
            try:
                db.rollback()
                document = db.query(Document).filter(Document.id == document_id).first()
                if document:
                    meta = document.metadata_ or {}
                    document.metadata_ = {**meta, "processing_status": "failed", "error": str(e)}
                    db.commit()
            except Exception as inner_e:
                logger.error(f"Failed to record failure for document {document_id}: {inner_e}")
            raise

    def extract_pdf(self, file_bytes: bytes) -> str:
        """Extract structured Markdown (headings, tables, lists) per page using pymupdf4llm."""
        parts: List[str] = []
        try:
            with pymupdf.open(stream=file_bytes, filetype="pdf") as doc:
                try:
                    md_pages = pymupdf4llm.to_markdown(doc, page_chunks=True, show_progress=False)
                    for item in md_pages:
                        page_num = item.get("metadata", {}).get("page_number") or (len(parts) + 1)
                        md_text = (item.get("text") or "").strip()
                        if md_text:
                            parts.append(f"[Page {page_num}]\n{md_text}")
                except Exception as md_err:
                    logger.warning(f"pymupdf4llm fallback to plain text: {md_err}")
                    for i, page in enumerate(doc):
                        page_text = page.get_text("text", sort=True).strip()
                        if page_text:
                            parts.append(f"[Page {i + 1}]\n{page_text}")
            return "\n\n".join(parts)
        except Exception as e:
            logger.error(f"Error extracting PDF: {e}")
            raise

    def extract_docx(self, file_bytes: bytes) -> str:
        """Extract paragraphs AND tables in reading order as Markdown-friendly text."""
        try:
            doc = DocxDocument(io.BytesIO(file_bytes))
            blocks: List[str] = []

            for item in doc.iter_inner_content():
                if isinstance(item, DocxParagraph):
                    txt = item.text.strip()
                    if txt:
                        style_name = (item.style.name or "").lower() if item.style else ""
                        if style_name.startswith("heading 1"):
                            blocks.append(f"# {txt}")
                        elif style_name.startswith("heading 2"):
                            blocks.append(f"## {txt}")
                        elif style_name.startswith("heading 3"):
                            blocks.append(f"### {txt}")
                        else:
                            blocks.append(txt)
                elif isinstance(item, DocxTable):
                    rows_md = []
                    for r_idx, row in enumerate(item.rows):
                        cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                        if any(cells):
                            rows_md.append("| " + " | ".join(cells) + " |")
                            if r_idx == 0:
                                rows_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
                    if rows_md:
                        blocks.append("\n".join(rows_md))

            return "\n\n".join(blocks).strip()
        except Exception as e:
            logger.error(f"Error extracting DOCX: {e}")
            raise

    def extract_txt(self, file_bytes: bytes) -> str:
        try:
            try:
                return file_bytes.decode("utf-8").strip()
            except UnicodeDecodeError:
                return file_bytes.decode("latin-1").strip()
        except Exception as e:
            logger.error(f"Error extracting TXT: {e}")
            raise

    def _extract_page_number_from_text(self, chunk_text: str) -> int:
        match = _PAGE_RE.search(chunk_text)
        return int(match.group(1)) if match else 0
