import asyncio
import pymupdf

from app.evulators.rag_evaluator import RAGEvaluator
from app.services.document_processor import DocumentProcessor
from app.services.embedding_service_gemini import _hybrid_rrf_fuse, get_embedding_service


def test_markdown_pdf_and_contextual_chunking():
    proc = DocumentProcessor()
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_text((50, 50), "Chapter 1: System Architecture", fontsize=20)
    p1.insert_textbox(
        pymupdf.Rect(50, 85, 550, 800),
        "Retrieval Augmented Generation combines vector search with language models. " * 45,
        fontsize=10,
    )
    p2 = pdf.new_page()
    p2.insert_textbox(
        pymupdf.Rect(50, 50, 550, 800),
        "Cross-encoder reranking filters noisy candidates before generation. " * 40,
        fontsize=10,
    )
    pdf_bytes = pdf.tobytes()
    pdf.close()

    extracted = proc.extract_pdf(pdf_bytes)
    assert "[Page 1]" in extracted and "[Page 2]" in extracted

    chunks = proc.build_contextual_chunks(extracted, doc_title="AI_Guide.pdf", file_type="pdf")
    assert len(chunks) >= 3
    assert all(c["text"].strip() for c in chunks), "No chunk text may ever be empty"
    # Explicit standalone [Page X] edge-case regression check
    edge_chunks = proc.build_contextual_chunks("[Page 1]\n\n# Section A\n\nBody text.", doc_title="Edge.pdf", file_type="pdf")
    assert all(c["text"].strip() for c in edge_chunks)
    pages = [c["page_number"] for c in chunks]
    assert 1 in pages and 2 in pages and 0 not in pages

    # Verify section heading propagation onto subsequent chunks
    sections = [c["metadata"]["section"] for c in chunks if c["metadata"]["section"]]
    assert len(sections) >= 1
    assert any("[Mục:" in c["text"] or c["text"].startswith("#") for c in chunks)


def test_hybrid_bm25_rrf_promotes_exact_keyword():
    candidates = [
        {"id": "c1", "dense_score": 0.72, "text": "Giới thiệu chung về các môn học tự chọn ngành công nghệ thông tin."},
        {"id": "c2", "dense_score": 0.70, "text": "Sinh viên cần đăng ký tín chỉ đúng thời hạn quy định của nhà trường."},
        {"id": "c3", "dense_score": 0.68, "text": "Học phần đại cương cung cấp kiến thức nền tảng toán rời rạc."},
        {"id": "c4", "dense_score": 0.61, "text": "Mã học phần IT4060 có độ phức tạp thuật toán chuẩn là O(n log n) và 3 tín chỉ."},
    ]
    fused = _hybrid_rrf_fuse("Mã học phần IT4060 có mấy tín chỉ?", candidates)
    assert fused[0]["id"] == "c4", f"Expected exact code match c4 at rank 1, got {fused[0]['id']}"
    assert fused[0]["lexical_score"] > 0


async def test_live_pinecone_hybrid_rerank_and_evaluator():
    emb_service = get_embedding_service()
    matches = await emb_service.search_similar_chunks(
        query="Mục tiêu của quản lý dự án công nghệ thông tin là gì?",
        top_k=3,
        use_rerank=True,
    )
    assert len(matches) >= 1, "Expected matches from the 5,589 live vectors in Pinecone"
    assert "rerank_score" in matches[0], f"Expected rerank_score on top match: {matches[0].keys()}"
    if len(matches) >= 2:
        assert matches[0]["rerank_score"] >= matches[1]["rerank_score"]

    evaluator = RAGEvaluator()
    scores = await evaluator.evaluate(
        query="Mô hình embedding trong DocMentor có bao nhiêu chiều?",
        answer="DocMentor sử dụng vector embedding được chuẩn hóa về 768 chiều để tối ưu lưu trữ trên Pinecone.",
        contexts=[
            {"text": "Hệ thống gọi Gemini Embedding và ép output_dimensionality=768 để lưu trữ tối ưu trên Pinecone."}
        ],
    )
    assert scores["faithfulness"] >= 0.8, f"Unexpected faithfulness: {scores}"
    assert scores["context_relevance"] >= 0.8, f"Unexpected context_relevance: {scores}"
    assert scores["answer_relevance"] >= 0.8, f"Unexpected answer_relevance: {scores}"


if __name__ == "__main__":
    test_markdown_pdf_and_contextual_chunking()
    test_hybrid_bm25_rrf_promotes_exact_keyword()
    asyncio.run(test_live_pinecone_hybrid_rerank_and_evaluator())
    print("ALL PHASE 2 CHECKS PASSED!")
