from typing import List, Dict, Any
import json
import logging
from pydantic import BaseModel, Field
from google.genai import types

from ..services.gemini_service import get_gemini_service

logger = logging.getLogger(__name__)


class RAGEvalScores(BaseModel):
    faithfulness: float = Field(ge=0.0, le=1.0, description="1.0 if answer only uses facts supported by contexts")
    context_relevance: float = Field(ge=0.0, le=1.0, description="1.0 if retrieved contexts directly contain needed info")
    answer_relevance: float = Field(ge=0.0, le=1.0, description="1.0 if answer directly addresses the user query")
    reasoning: str = Field(description="1-2 sentence explanation of the scores")


class RAGEvaluator:
    """Zero-bloat LLM-as-a-Judge RAG Evaluator using Google GenAI Structured Outputs."""

    def __init__(self):
        self.gemini = get_gemini_service()

    async def evaluate(
        self,
        query: str,
        answer: str,
        contexts: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        context_texts = "\n---\n".join(
            f"[{i + 1}] {c.get('text', '')}"
            for i, c in enumerate(contexts)
            if isinstance(c, dict) and c.get("text")
        )
        prompt = (
            "Đánh giá chất lượng hệ thống RAG trên thang điểm 0.0 đến 1.0 cho 3 tiêu chí:\n"
            "- faithfulness: Câu trả lời có trung thực hoàn toàn với CONTEXT không (không bịa đặt)?\n"
            "- context_relevance: Các đoạn CONTEXT lấy ra có chứa thông tin đúng trọng tâm câu hỏi không?\n"
            "- answer_relevance: Câu trả lời có giải quyết trực tiếp câu hỏi của người dùng không?\n\n"
            f"QUERY:\n{query}\n\nCONTEXT:\n{context_texts}\n\nANSWER:\n{answer}"
        )
        response = await self.gemini._generate_with_fallback(
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=RAGEvalScores,
            ),
        )
        if getattr(response, "parsed", None):
            return response.parsed.model_dump()
        return json.loads(self.gemini._safe_get_text(response))
