"""
Quantitative RAG Benchmark for DocMentor.
Compares Dense-Only Retrieval vs Cascading Hybrid BM25+RRF + Pinecone Rerank (bge-reranker-v2-m3)
and evaluates Faithfulness, Context Relevance, and Answer Relevance on live indexed documents.
"""
import asyncio
import time
from statistics import mean

from app.database import SessionLocal
from app.evulators.rag_evaluator import RAGEvaluator
from app.models.document import Document
from app.services.embedding_service_gemini import get_embedding_service
from app.services.gemini_service import get_gemini_service
from app.services.rag_service_gemini import get_rag_service
from app.utils.prompts import SYSTEM_INSTRUCTION, format_context, get_template_for_query

BENCHMARK_QUERIES = [
    "Các công cụ quản lý dự án phần mềm phổ biến gồm những công cụ nào?",
    "Mục đích của việc quản lý mã nguồn và làm việc nhóm với Git là gì?",
    "Các nguyên tắc hoặc công cụ thiết kế giao diện người dùng (UI) được đề cập là gì?",
]


async def run_benchmark():
    db = SessionLocal()
    try:
        docs = db.query(Document).filter(Document.processed.is_(True)).all()
        doc_map = {d.id: d for d in docs}
        doc_ids = list(doc_map.keys())
    finally:
        db.close()

    emb = get_embedding_service()
    gemini = get_gemini_service()
    rag = get_rag_service()
    evaluator = RAGEvaluator()

    dense_ctx_scores = []
    hybrid_ctx_scores = []
    faithfulness_scores = []
    answer_rel_scores = []
    retrieve_latencies = []

    print(f"Running live RAG benchmark across {len(doc_ids)} processed documents...\n")

    for idx, q in enumerate(BENCHMARK_QUERIES, 1):
        # 1. Baseline Dense-only top 5
        dense_matches = await emb.search_similar_chunks(q, document_ids=doc_ids, top_k=5, use_rerank=False)
        dense_eval = await evaluator.evaluate(q, "N/A", dense_matches[:3])

        # 2. Upgraded Cascading Hybrid BM25+RRF + Pinecone Rerank top 5
        t0 = time.perf_counter()
        hybrid_matches = await emb.search_similar_chunks(q, document_ids=doc_ids, top_k=5, use_rerank=True)
        ret_ms = int((time.perf_counter() - t0) * 1000)
        retrieve_latencies.append(ret_ms)

        context = format_context(hybrid_matches, doc_map)
        prompt = get_template_for_query(q).format(context=context, question=q)
        raw_answer = await gemini.generate_answer(
            query=q,
            context=context,
            system_instruction=SYSTEM_INSTRUCTION,
            prompt_override=prompt,
        )
        clean_answer, _ = rag.extract_sources_from_response(raw_answer, hybrid_matches, doc_map)
        hybrid_eval = await evaluator.evaluate(q, clean_answer, hybrid_matches[:3])

        dense_ctx_scores.append(dense_eval["context_relevance"])
        hybrid_ctx_scores.append(hybrid_eval["context_relevance"])
        faithfulness_scores.append(hybrid_eval["faithfulness"])
        answer_rel_scores.append(hybrid_eval["answer_relevance"])

        print(
            f"[Q{idx}] Retrieve+Rerank={ret_ms}ms | "
            f"Dense CtxRel={dense_eval['context_relevance']:.2f} -> Hybrid+Rerank CtxRel={hybrid_eval['context_relevance']:.2f} | "
            f"Faithfulness={hybrid_eval['faithfulness']:.2f} | AnsRel={hybrid_eval['answer_relevance']:.2f}"
        )

    summary = {
        "avg_dense_context_relevance": round(mean(dense_ctx_scores), 3),
        "avg_hybrid_context_relevance": round(mean(hybrid_ctx_scores), 3),
        "avg_faithfulness": round(mean(faithfulness_scores), 3),
        "avg_answer_relevance": round(mean(answer_rel_scores), 3),
        "avg_retrieve_rerank_ms": int(mean(retrieve_latencies)),
    }
    print("\n=== BENCHMARK SUMMARY ===")
    print(summary)
    return summary


if __name__ == "__main__":
    asyncio.run(run_benchmark())
