from functools import lru_cache
from typing import List, Dict, Any, Tuple, Optional
import json
import logging
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from google.genai.errors import APIError

from ..config import settings
from ..schemas.analysis import QuizQuestion
from ..utils.prompts import SUMMARY_TEMPLATE, CONCEPTS_TEMPLATE, QUIZ_TEMPLATE

logger = logging.getLogger(__name__)

MAX_ANALYSIS_CHARS = 120_000


class VisualItemAnalysis(BaseModel):
    item_key: str = Field(description="Exact key provided for the image/page")
    has_meaningful_visual: bool = Field(
        description="True ONLY if the image contains a chart, diagram, flowchart, illustration, photo, screenshot, or visual figure (False for decorative logos, blank pages, or plain text tables without graphics)"
    )
    visual_summary: str = Field(
        description="Detailed Vietnamese Markdown description of the visual: chart type, axes, exact numbers/labels, arrows/flows, colors, and key takeaway. Empty string if has_meaningful_visual is False."
    )


@lru_cache()
def get_genai_client() -> genai.Client:
    return genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=1)
        ),
    )


class GeminiService:
    """Service for Google Gemini AI using the unified google-genai SDK."""

    def __init__(self):
        self.client = get_genai_client()
        self.model_name = settings.GEMINI_MODEL
        self.lite_model_name = settings.GEMINI_LITE_MODEL
        self._fallback_chain = list(
            dict.fromkeys([
                self.model_name,
                "gemini-3.5-flash",
                self.lite_model_name,
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
            ])
        )
        self.safety_settings = [
            types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_NONE"),
            types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="BLOCK_NONE"),
            types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="BLOCK_NONE"),
            types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="BLOCK_NONE"),
        ]

    def _safe_get_text(self, response, strip: bool = True) -> str:
        try:
            raw = None
            if getattr(response, "text", None):
                raw = response.text
            else:
                candidates = getattr(response, "candidates", None)
                if candidates and candidates[0].content and candidates[0].content.parts:
                    raw = "".join(p.text for p in candidates[0].content.parts if getattr(p, "text", None))
            if not raw:
                return ""
            return raw.strip() if strip else raw
        except Exception as e:
            logger.error(f"Error extracting text: {e}")
            return ""

    async def rewrite_query_with_history(self, query: str, history: List[Tuple[str, str]]) -> str:
        """Rewrite a follow-up question into a standalone search query using recent turns."""
        if not history:
            return query
        try:
            turns = "\n".join(
                f"User: {q}\nAssistant: {(a or '')[:300]}" for q, a in history[-3:]
            )
            prompt = (
                "Dựa trên lịch sử hội thoại ngắn dưới đây, hãy viết lại câu hỏi mới nhất của User "
                "thành một câu truy vấn tìm kiếm độc lập, đầy đủ chủ ngữ/ngữ cảnh bằng tiếng Việt "
                "(giữ nguyên thuật ngữ chuyên môn/tiếng Anh nếu câu hỏi gốc đã rõ nghĩa thì trả về nguyên văn). "
                "CHỈ trả về câu truy vấn, không giải thích.\n\n"
                f"LỊCH SỬ:\n{turns}\n\nCÂU HỎI MỚI: {query}"
            )
            response = await self.client.aio.models.generate_content(
                model=self.lite_model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.1, max_output_tokens=200),
            )
            rewritten = self._safe_get_text(response)
            return rewritten or query
        except Exception as e:
            logger.warning(f"Query rewrite skipped due to error: {e}")
            return query

    async def _generate_with_fallback(self, contents: Any, config: types.GenerateContentConfig):
        last_err = None
        for idx, model_id in enumerate(self._fallback_chain):
            try:
                return await self.client.aio.models.generate_content(
                    model=model_id,
                    contents=contents,
                    config=config,
                )
            except APIError as e:
                last_err = e
                if e.code in (429, 500, 503) and idx < len(self._fallback_chain) - 1:
                    logger.warning(f"Model {model_id} returned {e.code}, falling back to {self._fallback_chain[idx + 1]}")
                    continue
                raise
        raise last_err

    async def generate_answer(
        self,
        query: str,
        context: str,
        system_instruction: str = None,
        prompt_override: str = None,
        visual_parts: Optional[List[Any]] = None,
    ) -> str:
        """Generate answer for RAG (Non-streaming, supports Multimodal visual parts)."""
        try:
            prompt = prompt_override or f"CONTEXT:\n{context}\n\nQUERY:\n{query}"
            payload: Any = [*visual_parts, prompt] if visual_parts else prompt
            response = await self._generate_with_fallback(
                contents=payload,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    safety_settings=self.safety_settings,
                    temperature=0.4,
                    max_output_tokens=8192,
                ),
            )
            return self._safe_get_text(response)
        except Exception as e:
            logger.error(f"Error generating answer: {e}", exc_info=True)
            return "Xin lỗi, tôi không thể trả lời câu hỏi này lúc này. Vui lòng thử lại sau."

    async def generate_answer_stream(
        self,
        query: str,
        context: str,
        system_instruction: str = None,
        prompt_override: str = None,
        visual_parts: Optional[List[Any]] = None,
    ):
        """Generate answer for RAG (Streaming, supports Multimodal visual parts + 429/503 fallback)."""
        prompt = prompt_override or f"CONTEXT:\n{context}\n\nQUERY:\n{query}"
        payload: Any = [*visual_parts, prompt] if visual_parts else prompt
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            safety_settings=self.safety_settings,
            temperature=0.4,
            max_output_tokens=8192,
        )
        for idx, model_id in enumerate(self._fallback_chain):
            yielded_any = False
            try:
                stream = await self.client.aio.models.generate_content_stream(
                    model=model_id,
                    contents=payload,
                    config=config,
                )
                async for chunk in stream:
                    # CRITICAL: Never .strip() individual streamed chunks or spaces/newlines get eaten!
                    text = self._safe_get_text(chunk, strip=False)
                    if text:
                        yielded_any = True
                        yield text
                return
            except APIError as e:
                if not yielded_any and e.code in (404, 429, 500, 503) and idx < len(self._fallback_chain) - 1:
                    logger.warning(
                        f"Stream on {model_id} returned {e.code}, falling back immediately to {self._fallback_chain[idx + 1]}"
                    )
                    continue
                logger.error(f"Error streaming answer on {model_id}: {e}", exc_info=True)
                if not yielded_any:
                    yield "Hệ thống AI đang quá tải tạm thời. Vui lòng gửi lại câu hỏi sau ít giây."
                return
            except Exception as e:
                logger.error(f"Error streaming answer: {e}", exc_info=True)
                if not yielded_any:
                    yield "Bị lỗi kết nối khi đang stream dữ liệu. Vui lòng thử lại."
                return

    async def generate_summary(self, text: str, length: str = "medium") -> str:
        """Generate document summary."""
        try:
            prompt = SUMMARY_TEMPLATE.format(text=text[:MAX_ANALYSIS_CHARS], length=length)
            response = await self._generate_with_fallback(
                contents=prompt,
                config=types.GenerateContentConfig(
                    safety_settings=self.safety_settings,
                    temperature=0.3,
                ),
            )
            return self._safe_get_text(response)
        except Exception as e:
            logger.error(f"Error generating summary: {e}")
            return "Không thể tạo tóm tắt."

    async def generate_quiz(
        self, text: str, num_questions: int = 5, difficulty: str = "medium"
    ) -> List[Dict[str, Any]]:
        """Generate structured quiz questions."""
        try:
            prompt = QUIZ_TEMPLATE.format(
                text=text[:MAX_ANALYSIS_CHARS],
                num_questions=num_questions,
                difficulty=difficulty,
            )
            response = await self._generate_with_fallback(
                contents=prompt,
                config=types.GenerateContentConfig(
                    safety_settings=self.safety_settings,
                    temperature=0.4,
                    response_mime_type="application/json",
                    response_schema=list[QuizQuestion],
                ),
            )
            if getattr(response, "parsed", None):
                return [q.model_dump() for q in response.parsed]
            json_text = self._safe_get_text(response).replace("```json", "").replace("```", "").strip()
            return json.loads(json_text)
        except Exception as e:
            logger.error(f"Error generating quiz: {e}")
            return []

    async def analyze_visual_items(
        self, items: List[Tuple[str, bytes, str]]
    ) -> Dict[str, str]:
        """
        Batch-analyze visual pages/images (item_key, image_bytes, mime_type) with Gemini Vision.
        Returns {item_key: structured_vietnamese_markdown} ONLY for items containing real visuals.
        """
        if not items:
            return {}
        results: Dict[str, str] = {}
        batch_size = 5
        instruction = (
            "Bạn là chuyên gia phân tích hình ảnh, biểu đồ và sơ đồ kỹ thuật cho hệ thống RAG. "
            "Với mỗi ảnh được gắn mã `ITEM_KEY`, hãy kiểm tra:\n"
            "1. Nếu ảnh CHỈ chứa văn bản thuần hoặc bảng chữ thông thường (không có biểu đồ, sơ đồ kiến trúc, hình vẽ minh họa, ảnh chụp hay công thức đồ họa) hoặc chỉ là logo trang trí nhỏ -> đặt `has_meaningful_visual = false` và `visual_summary = \"\"`.\n"
            "2. Nếu ảnh CÓ biểu đồ (cột, đường, tròn...), sơ đồ luồng/kiến trúc, hình minh họa, ảnh chụp màn hình hoặc bảng/hình quét -> đặt `has_meaningful_visual = true` và viết `visual_summary` bằng tiếng Việt chi tiết:\n"
            "   - Loại hình ảnh/biểu đồ & tiêu đề hình (nếu có)\n"
            "   - Toàn bộ nhãn trục, chú giải màu sắc, các khối/mũi tên luồng dữ liệu (`A -> B`), và TẤT CẢ con số/tỷ lệ xuất hiện trong hình\n"
            "   - Ý nghĩa / xu hướng / kết luận chính rút ra từ hình."
        )
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            try:
                parts: List[Any] = [instruction]
                for key, img_bytes, mime in batch:
                    parts.append(f"\n--- ITEM_KEY: {key} ---")
                    parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))

                response = await self._generate_with_fallback(
                    contents=parts,
                    config=types.GenerateContentConfig(
                        safety_settings=self.safety_settings,
                        temperature=0.1,
                        max_output_tokens=4096,
                        response_mime_type="application/json",
                        response_schema=list[VisualItemAnalysis],
                    ),
                )
                parsed = getattr(response, "parsed", None)
                if not parsed:
                    raw = self._safe_get_text(response).replace("```json", "").replace("```", "").strip()
                    parsed = [VisualItemAnalysis(**obj) for obj in json.loads(raw)]

                for entry in parsed:
                    if entry.has_meaningful_visual and entry.visual_summary.strip():
                        results[entry.item_key] = entry.visual_summary.strip()
            except Exception as e:
                logger.warning(f"Visual batch analysis skipped for {[b[0] for b in batch]}: {e}")

        return results

    async def describe_standalone_image(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        """Extract all text, tables, charts, and visual details from a standalone image file."""
        try:
            prompt = (
                "Phân tích toàn diện bức ảnh này sang định dạng Markdown tiếng Việt để phục vụ tra cứu RAG:\n"
                "1. Trích xuất chính xác toàn bộ chữ, bảng biểu, công thức hoặc số liệu xuất hiện trong ảnh.\n"
                "2. Mô tả chi tiết bố cục, biểu đồ, sơ đồ luồng (các khối, mũi tên, màu sắc, nhãn trục) hoặc đối tượng trong ảnh.\n"
                "3. Tóm tắt ý nghĩa chính của hình. Bắt đầu bằng dòng `[Page 1]`."
            )
            img_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
            response = await self._generate_with_fallback(
                contents=[img_part, prompt],
                config=types.GenerateContentConfig(
                    safety_settings=self.safety_settings,
                    temperature=0.1,
                    max_output_tokens=4096,
                ),
            )
            text = self._safe_get_text(response)
            return text if "[Page 1]" in text else f"[Page 1]\n{text}"
        except Exception as e:
            logger.error(f"Error describing standalone image: {e}")
            return ""

    async def ocr_pdf_bytes(self, file_bytes: bytes) -> str:
        """Fallback Multimodal OCR for scanned/image-only PDFs using Gemini Vision."""
        try:
            prompt = (
                "Trích xuất toàn bộ nội dung văn bản, tiêu đề và bảng biểu từ file PDF này sang định dạng Markdown. "
                "Ở đầu mỗi trang, BẮT BUỘC ghi dòng `[Page X]` (ví dụ `[Page 1]`, `[Page 2]`). "
                "Giữ nguyên ngôn ngữ gốc, số liệu và cấu trúc bảng Markdown. Không thêm lời bình."
            )
            pdf_part = types.Part.from_bytes(data=file_bytes, mime_type="application/pdf")
            response = await self._generate_with_fallback(
                contents=[pdf_part, prompt],
                config=types.GenerateContentConfig(
                    safety_settings=self.safety_settings,
                    temperature=0.1,
                    max_output_tokens=8192,
                ),
            )
            return self._safe_get_text(response)
        except Exception as e:
            logger.error(f"Error performing Gemini Multimodal PDF OCR: {e}")
            return ""

    async def extract_key_concepts(self, text: str, max_concepts: int = 10) -> List[str]:
        """Extract key concepts using structured JSON list output."""
        try:
            prompt = CONCEPTS_TEMPLATE.format(
                text=text[:MAX_ANALYSIS_CHARS],
                max_concepts=max_concepts,
            )
            response = await self._generate_with_fallback(
                contents=prompt,
                config=types.GenerateContentConfig(
                    safety_settings=self.safety_settings,
                    temperature=0.2,
                    response_mime_type="application/json",
                    response_schema=list[str],
                ),
            )
            if getattr(response, "parsed", None):
                return [c.strip() for c in response.parsed if c and c.strip()][:max_concepts]
            raw = self._safe_get_text(response)
            return [line.strip("-•* ") for line in raw.splitlines() if line.strip()][:max_concepts]
        except Exception as e:
            logger.error(f"Error extracting key concepts: {e}")
            return []


@lru_cache()
def get_gemini_service() -> GeminiService:
    return GeminiService()
