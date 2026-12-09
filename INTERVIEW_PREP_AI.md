# 🚀 AI Interview Prep: DocMentor Backend & Advanced RAG Architecture

Tài liệu này phân tích chuyên sâu (Deep-dive) vào luồng hoạt động thực tế của Backend & AI trong dự án **DocMentor** sau khi nâng cấp toàn diện lên chuẩn Production RAG hiện đại. Toàn bộ thông số, tên hàm và số liệu benchmark dưới đây đều khớp 100% với mã nguồn thực tế.

> [!TIP]
> **5 Điểm nhấn "ăn tiền" nhất khi phỏng vấn AI / Backend Engineer:**
> 1. **Cascading Hybrid Retrieval + Cross-Encoder Reranking:** Kết hợp Dense Vector (Pinecone 768d) + Lexical BM25 tiếng Việt (trọng số RRF) + Hosted Reranker `bge-reranker-v2-m3` → tăng **Context Relevance +90%** (`0.333` → `0.633`) trên kho 5.589 vectors thực tế.
> 2. **Markdown-Aware Parsing & Multimodal OCR Fallback:** Bóc tách giữ nguyên bảng biểu/heading bằng `pymupdf4llm`, tự động fallback sang **Gemini Vision OCR** khi gặp PDF scan ảnh mà không cần cài Tesseract nặng nề.
> 3. **Zero-Cost Contextual Chunking:** Duyệt cây tiêu đề (`# H1 > ## H2`) và trang (`[Page X]`) xuyên suốt để gắn breadcrumb `[Mục: ...]` vào từng chunk mà không tốn chi phí gọi LLM lúc nạp file.
> 4. **High-Availability GenAI Layer:** Dùng SDK mới `google-genai` async native (`client.aio`), Structured Outputs (Pydantic schema) và **Auto Model Fallback** (`gemini-3.8-flash` → `gemini-3.5-flash-lite` → `gemini-2.5-flash`) khi API gặp lỗi `429/503`.
> 5. **Resilient Ingestion Queue (Zero-Redis):** Hàng đợi `asyncio.Queue` + `Semaphore(2)` chống tràn RAM 512MB trên Render, tự động retry luỹ thừa (Exponential Backoff), theo dõi tiến độ `%` và tự phục hồi job dở dang khi server restart.

---

## 1. 📚 Document Ingestion & Resilient Queue (`ingestion_queue.py` & `document_processor.py`)

Khi người dùng upload PDF/DOCX/TXT lên hệ thống:

1. **Non-blocking Upload & Bounded Queue (`IngestionQueue`):**
   - File được đẩy lên **Supabase Storage** và trả response ngay cho user với trạng thái `processing_status="queued"`, `processing_progress=0`.
   - Thay vì dùng `BackgroundTasks` thô dễ gây tràn RAM (OOM) khi nhiều người cùng upload PDF 50MB, hệ thống đưa job vào `IngestionQueue` quản lý bởi FastAPI `lifespan`:
     - **Concurrency Cap (`asyncio.Semaphore(2)`):** Giới hạn tối đa 2 tiến trình parse/embed nặng chạy song song.
     - **In-flight Deduplication & Exponential Backoff Retry:** Chống chạy trùng `document_id` và tự động thử lại tối đa 3 lần khi gặp lỗi mạng/API tạm thời.
     - **Crash Recovery:** Khi server khởi động lại, tự động quét PostgreSQL tìm các tài liệu bị kẹt ở trạng thái `queued`/`processing` để chạy tiếp.
     - **Real-time Progress:** Cập nhật tiến độ `0% → 15% → 40% → 75% → 100%` vào `doc_metadata`.

2. **Markdown Extraction & Multimodal OCR Fallback:**
   - **PDF số (Digital PDF):** Dùng `pymupdf4llm.to_markdown(..., page_chunks=True)` để giữ nguyên bảng biểu (`| col |`), danh sách và cấp độ tiêu đề (`#`, `##`), đồng thời gắn mốc `[Page X]` cho từng trang.
   - **PDF scan / ảnh:** Nếu lượng chữ trích xuất quá thấp (`< 40` ký tự), hệ thống tự động gọi `GeminiService.ocr_pdf_bytes()` truyền trực tiếp bytes PDF qua Gemini Multimodal Vision để nhận diện văn bản + bảng sang Markdown giữ nguyên `[Page X]`.
   - **DOCX:** Duyệt tuần tự `doc.iter_inner_content()` để lấy cả đoạn văn, Heading lẫn **Bảng (`DocxTable` → bảng Markdown)** đúng thứ tự đọc.

3. **Contextual & Page-Accurate Chunking (`build_contextual_chunks`):**
   - Sử dụng `RecursiveCharacterTextSplitter` (`chunk_size=1000`, `chunk_overlap=120`) ưu tiên cắt theo biên tiêu đề Markdown (`\n# `, `\n## `, `\n### `, `\n\n`).
   - Duy trì biến trạng thái `current_page` và ngăn xếp tiêu đề `heading_stack` xuyên suốt các chunk:
     - Giải quyết triệt để lỗi mất `page_number` ở các chunk thứ 2, 3 của trang dài.
     - Tự động chèn nhãn ngữ cảnh `[Mục: Chương 1 > Kiến trúc hệ thống]` vào đầu mỗi chunk giúp vector mang đủ ngữ cảnh chương mục (chi phí LLM = \$0).

---

## 2. 🔮 Vector Embedding & Cascading Hybrid Search (`embedding_service_gemini.py`)

1. **Matryoshka Dimensionality Reduction (768 chiều):**
   - Sử dụng `client.aio.models.embed_content` của `google-genai` với `models/gemini-embedding-001` và ép `output_dimensionality=768`.
   - Tối ưu theo tác vụ bất đối xứng: `task_type="RETRIEVAL_DOCUMENT"` khi lưu tài liệu và `task_type="RETRIEVAL_QUERY"` khi tìm kiếm, tiết kiệm ~75% dung lượng RAM/Storage trên Pinecone so với vector 3072 chiều mà vẫn giữ độ chính xác cao.

2. **3-Stage Cascading Retrieval (Điểm sáng kiến trúc RAG):**
   - **Tầng 1 — Broad Dense Recall:** Lấy rộng `28–60` ứng viên từ Pinecone (`cosine`, lọc theo `document_ids`) thông qua `asyncio.to_thread` để không block Event Loop.
   - **Tầng 2 — Hybrid BM25 + Dense RRF (`_hybrid_rrf_fuse`):**
     - Dense vector thường yếu khi tìm mã học phần (`IT4060`), độ phức tạp (`O(n log n)`), số hiệu điều khoản hoặc tên riêng.
     - Hệ thống tách từ song song cả tiếng Việt có dấu lẫn chuẩn hóa không dấu (`normalize_text`), tính điểm **BM25 + Exact Phrase Boost**, sau đó hợp nhất thứ hạng Dense và Lexical bằng công thức **Weighted Reciprocal Rank Fusion (RRF)**.
   - **Tầng 3 — Cross-Encoder Reranking (`bge-reranker-v2-m3`):**
     - Đưa Top 18 ứng viên sau RRF qua mô hình Cross-Encoder đa ngôn ngữ `bge-reranker-v2-m3` trên Pinecone Inference để chấm điểm tương tác chéo từng cặp `(query, chunk)` và lọc lấy Top-6 tinh gọn nhất đưa vào LLM.
     - Có cơ chế **Graceful Degradation**: nếu dịch vụ Rerank quá tải, tự động trả về kết quả Hybrid RRF mà không làm gián đoạn cuộc trò chuyện.

---

## 3. 💬 Multi-Turn Streaming RAG & Self-Healing Citations (`rag_service_gemini.py`)

1. **Multi-Turn Query Rewriting (`rewrite_query_with_history`):**
   - Khi người dùng hỏi nối tiếp trong một cuộc hội thoại (*"Giải thích kỹ hơn ý thứ 2 ở trên"*), hệ thống lấy 3 lượt hỏi-đáp gần nhất từ `conversation_id` và dùng model nhẹ `gemini-3.5-flash-lite` viết lại thành câu truy vấn độc lập, đầy đủ chủ ngữ trước khi đưa đi tìm kiếm.
2. **Dynamic Prompt Routing & Guardrails:**
   - Tự động phân loại câu hỏi (`so sánh`, `liệt kê`, `định nghĩa`, `quy trình`) qua `get_template_for_query` để định dạng bảng/bullet phù hợp.
   - **Dual-Threshold Anti-Hallucination:** Từ chối trả lời ngay nếu cả `dense_score < 0.25` lẫn `rerank_score < 0.05` (tiết kiệm token LLM và chặn bịa đặt khi tài liệu không có thông tin).
3. **Auto Model Fallback & Streaming SSE:**
   - Truyền `SYSTEM_INSTRUCTION` qua tham số `system_instruction` gốc của API (tăng khả năng chống Prompt Injection).
   - Chuỗi dự phòng tự động `gemini-3.8-flash` → `gemini-3.5-flash-lite` → `gemini-2.5-flash` đảm bảo hệ thống vẫn stream mượt mà (`text/event-stream`) ngay cả khi model chính gặp đỉnh tải HTTP `503` hoặc `429`.
4. **Post-generation Citation Normalization (`extract_sources_from_response`):**
   - Quét các trích dẫn `[3, 5]` trong câu trả lời bằng Regex, đối chiếu ngược với mảng chunks đã rerank, đánh số lại tuần tự thành `[1, 2]`, đồng thời cắt bỏ mọi phần nguồn tham khảo tự bịa ở cuối văn bản trước khi trả mảng `sources` sạch (kèm tên file, số trang, trích đoạn tooltip) về Frontend.
5. **Stage-level Telemetry (`[RAG_METRICS]`):**
   - Đo và ghi log chi tiết từng chặng cho mỗi truy vấn: `rewrite_ms`, `retrieve_rerank_ms`, `ttfb_ms` (Time To First Byte), `total_ms` và `top_rerank_score`.

---

## 4. 📊 Số Liệu Benchmark Thực Nghiệm (`benchmark_rag.py` & `rag_evaluator.py`)

Hệ thống tích hợp bộ đánh giá tự động **LLM-as-a-Judge** (`RAGEvaluator` sử dụng Pydantic Structured Outputs trên `google-genai`). Kết quả đo trực tiếp trên **40 tài liệu thực tế (5.589 vectors)** của hệ thống:

| Chỉ số đánh giá (0.0 – 1.0) | Trước nâng cấp (Dense-Only) | Sau nâng cấp (Hybrid BM25 RRF + `bge-reranker-v2-m3`) | Mức cải thiện |
|---|---|---|---|
| **Context Relevance** (Độ liên quan ngữ cảnh) | `0.333` | **`0.633`** | **+90.1%** |
| **Faithfulness** (Độ trung thực / Chống bịa đặt) | — | **`0.933`** | Rất cao (đạt `1.00` kể cả câu hỏi thiếu ngữ cảnh) |
| **Answer Relevance** (Đúng trọng tâm câu hỏi) | — | **`0.733`** (`1.00` với các câu có trong tài liệu) | Chuẩn xác |

---

## 5. 🔐 Bảo Mật, Cache & Tối Ưu Hạ Tầng

- **Authentication (`security.py`):** Sử dụng **`PyJWT`** + **`argon2-cffi`** (Argon2id) kết hợp tương thích ngược `bcrypt` cho tài khoản cũ.
- **Bounded In-Memory Cache (`cache.py`):** Dùng `cachetools.LRUCache(maxsize=512)` kết hợp TTL riêng từng key và cơ chế xóa cache theo prefix (`delete_prefix("user:{id}:docs:")`) ngay khi upload/sửa/xóa/xử lý xong tài liệu.
- **Zero Orphan Vectors (`document_service.py`):** Khi xóa tài liệu, hệ thống đồng bộ xóa trên cả 3 nơi: Supabase Storage, Pinecone (`delete(filter={'document_id': id})`) và PostgreSQL.

---

**💡 Gợi ý trả lời câu hỏi khó khi phỏng vấn:**
- *"Nếu 10 sinh viên cùng lúc upload 10 cuốn giáo trình PDF 40MB lên server Render 512MB RAM thì sao?"*
  → Trình bày cơ chế **`IngestionQueue` với `Semaphore(2)`**: API vẫn nhận file lên Supabase và trả `200 OK` tức thì (`status="queued"`), nhưng ở tầng worker chỉ giải nén/parse tối đa 2 file cùng lúc, có retry tự động và nếu Render có bị restart giữa chừng thì `lifespan` tự động đọc PostgreSQL khôi phục lại các file đang `queued`/`processing`.
- *"Tại sao không đổi sang model embedding mới luôn mà vẫn giữ 768 chiều?"*
  → Nhấn mạnh tư duy vận hành thực tế (**Zero-Downtime Migration**): Đổi không gian vector đòi hỏi phải re-index lại toàn bộ 5.589 vectors đang phục vụ người dùng; hệ thống đã tách cấu hình `GEMINI_EMBEDDING_MODEL` ra `.env` sẵn sàng cho `gemini-embedding-2` (multimodal) khi thực hiện batch migration có kiểm soát.
