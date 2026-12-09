# 🛠️ DocMentor — Upgrade Context & Architecture Handoff

> **Mục đích file này:** Tóm tắt toàn bộ các nâng cấp kỹ thuật đã hoàn thành qua 3 Phase + đợt hoàn thiện cuối (Final Polish) để khi mở cuộc trò chuyện mới hoặc chuyển đổi AI model, chỉ cần tag `@[e:\DocMentor\UPGRADE_CONTEXT.md]` là có ngay 100% bối cảnh hệ thống.

---

## 1. Tổng Kết Các Nâng Cấp Đã Hoàn Thành (100% Sẵn Sàng Production)

### ✅ Phase 1 — Core SDK, Async, Auth, Cache & Bug Fixes
- **`google-genai` SDK & Auto Model Fallback** ([config.py](file:///e:/DocMentor/backend/app/config.py), [gemini_service.py](file:///e:/DocMentor/backend/app/services/gemini_service.py)):
  - Thay `google-generativeai` (EOL) bằng `google-genai` async native (`client.aio.*`).
  - Chuỗi fallback tự động `gemini-3.8-flash` → `gemini-3.5-flash-lite` → `gemini-2.5-flash` khi gặp lỗi `429 / 500 / 503`.
  - Structured Outputs (`response_schema`) cho Quiz (`list[QuizQuestion]`) và Key Concepts (`list[str]`); truyền `system_instruction` chuẩn API.
- **Multi-turn RAG & Analysis Fixes** ([rag_service_gemini.py](file:///e:/DocMentor/backend/app/services/rag_service_gemini.py), [analysis_service.py](file:///e:/DocMentor/backend/app/services/analysis_service.py), [query.py](file:///e:/DocMentor/backend/app/routers/query.py), [guest.py](file:///e:/DocMentor/backend/app/routers/guest.py)):
  - Tự động viết lại câu hỏi nối tiếp (`rewrite_query_with_history`) dựa trên 3 lượt chat gần nhất của `conversation_id`.
  - Khôi phục `AnalysisService.extract_concepts`, sửa lỗi quên nhúng `text`, nâng giới hạn phân tích lên `120.000` ký tự; sửa `QueryModel.feedback` trong `/query/history`; dùng Singleton cho các AI/Pinecone client.
- **Auth, Bounded Cache & Cleanup** ([security.py](file:///e:/DocMentor/backend/app/utils/security.py), [cache.py](file:///e:/DocMentor/backend/app/utils/cache.py), [main.py](file:///e:/DocMentor/backend/app/main.py), [document_service.py](file:///e:/DocMentor/backend/app/services/document_service.py)):
  - Thay `python-jose`/`passlib` bằng `PyJWT` + `argon2-cffi` (giữ fallback `bcrypt` cho user cũ).
  - Thay dict cache không giới hạn bằng `LRUCache(maxsize=512)` có TTL + `delete_prefix`; xóa vector trên Pinecone khi xóa tài liệu; sửa lỗi gán dict mới cho cột JSON `metadata_` trên SQLAlchemy; dọn gọn `requirements.txt` & `package.json`; sửa lỗi TypeScript ở `RegisterPage.tsx`.

### ✅ Phase 2 — Markdown Parsing, Multimodal OCR, Contextual Chunking & Hybrid Rerank
- **Markdown PDF + Multimodal OCR Fallback + DOCX Tables** ([document_processor.py](file:///e:/DocMentor/backend/app/services/document_processor.py)):
  - Bóc tách PDF sang Markdown bằng `pymupdf4llm` (giữ bảng biểu & heading); tự động fallback sang Gemini Vision OCR (`ocr_pdf_bytes`) nếu PDF scan ảnh (< 40 ký tự, ≤ 20MB); đọc cả bảng (`DocxTable`) và heading trong `.docx`.
- **Contextual & Page-Accurate Chunking** (`build_contextual_chunks`):
  - Giữ chính xác `page_number` trên các trang dài nhiều chunk và tự gắn đường dẫn chương mục `[Mục: H1 > H2]` vào từng chunk.
- **3-Stage Cascading Hybrid Retrieval** ([embedding_service_gemini.py](file:///e:/DocMentor/backend/app/services/embedding_service_gemini.py)):
  - Over-fetch 28–60 ứng viên Dense (Pinecone 768d, tương thích 5.589 vectors hiện có) → hợp nhất với BM25 tiếng Việt bằng Weighted RRF → chấm lại Top-6 bằng Pinecone Hosted Reranker `bge-reranker-v2-m3`.
- **Zero-Bloat RAG Evaluator** ([rag_evaluator.py](file:///e:/DocMentor/backend/app/evulators/rag_evaluator.py)):
  - LLM-as-a-Judge bằng `google-genai` Structured Outputs (loại bỏ phụ thuộc `deepeval`).

### ✅ Phase 3 — Resilient Ingestion Queue, Telemetry & Quantitative Benchmark
- **Resilient Ingestion Queue (Zero-Redis)** ([ingestion_queue.py](file:///e:/DocMentor/backend/app/services/ingestion_queue.py), [main.py](file:///e:/DocMentor/backend/app/main.py), [documents.py](file:///e:/DocMentor/backend/app/routers/documents.py)):
  - Giới hạn đồng thời `Semaphore(2)` chống OOM trên Render, chống trùng lặp `document_id`, tự động retry tối đa 3 lần (exponential backoff), cập nhật `processing_progress` (`0% → 15% → 40% → 75% → 100%`), và tự động khôi phục job `queued`/`processing` bị ngắt giữa chừng khi server khởi động lại.
- **Stage-Level RAG Telemetry & Live Benchmark** ([rag_service_gemini.py](file:///e:/DocMentor/backend/app/services/rag_service_gemini.py), [benchmark_rag.py](file:///e:/DocMentor/backend/benchmark_rag.py), [INTERVIEW_PREP_AI.md](file:///e:/DocMentor/INTERVIEW_PREP_AI.md)):
  - Đo và xuất log `[RAG_METRICS]` + trường `metrics` trong SSE cuối; kết quả đo thực tế trên 40 tài liệu (5.589 vectors): **Context Relevance tăng +90% (`0.333` → `0.633`)**, **Faithfulness đạt `0.933`**.

### ✅ Final Polish — Dashboard, Vietnamese PDF Export, Guest Security & Bundle Optimization
- **User Dashboard SQL Fix & Optimization** ([user_dashboard.py](file:///e:/DocMentor/backend/app/routers/user_dashboard.py)):
  - Sửa lỗi crash `db.Integer` ở `/user/dashboard/document-distribution`; gộp truy vấn thống kê ở `/user/dashboard/stats` từ 9 xuống 4 câu SQL; tách riêng tài liệu `failed` và trả kèm `progress` (`%`) ở `/user/dashboard/processing-status`.
- **Vietnamese Unicode PDF Export & Auto Cleanup** ([export_service.py](file:///e:/DocMentor/backend/app/services/export_service.py), [analysis.py](file:///e:/DocMentor/backend/app/routers/analysis.py)):
  - Tự động nạp font TTF Unicode tiếng Việt đa nền tảng (`DejaVuSans`/`LiberationSans` trên Linux Render, `Arial`/`Tahoma` trên Windows), bọc `xml.sax.saxutils.escape` chống crash XML khi nội dung chứa `<`, `>`, `&`, và gắn `BackgroundTask` tự xóa file PDF tạm sau khi stream xong.
- **Guest Real-IP Rate Limiting** ([guest.py](file:///e:/DocMentor/backend/app/routers/guest.py)):
  - Đọc IP thực từ `X-Forwarded-For` / `Request.client.host` thay vì query param `"0.0.0.0"`, kèm dọn bộ nhớ định kỳ chống tràn RAM.
- **Frontend Code-Splitting & Deploy Sync** ([vite.config.ts](file:///e:/DocMentor/frontend/docmentor-fe/vite.config.ts), [runtime.txt](file:///e:/DocMentor/backend/runtime.txt), [.gitignore](file:///e:/DocMentor/.gitignore)):
  - Tách riêng các vendor nặng (`pdf-vendor`, `charts-vendor`, `docx-vendor`, `motion-vendor`, `markdown-vendor`) giảm mạnh dung lượng gói JS khởi đầu; nâng Python Render lên `python-3.12.8`; bổ sung `.venv/` và `backend/exports/` vào `.gitignore`.
- **Obsidian Dark UI Redesign & Local Upload Fallback** ([index.css](file:///e:/DocMentor/frontend/docmentor-fe/src/index.css), [tailwind.config.js](file:///e:/DocMentor/frontend/docmentor-fe/tailwind.config.js), [ChatPage.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/pages/user/ChatPage.tsx), [HeroChat.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/features/chat/components/HeroChat.tsx), [AppSidebar.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/components/layout/AppSidebar.tsx), [RightSidebar.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/features/chat/components/RightSidebar.tsx), [document_service.py](file:///e:/DocMentor/backend/app/services/document_service.py)):
  - Thiết kế lại hệ màu **Obsidian Dark phân lớp** (`#09090b` / `#0d0d12` / `#14141c`) kết hợp điểm nhấn Indigo dịu mắt (`#6366f1`), sửa dứt điểm lỗi mảng kính xám xi-măng và chữ chìm đen do biến `:root` cũ; bổ sung fallback lưu file vào `backend/uploads/` khi chạy dev local không cấu hình Supabase.
- **Interactive File Content Preview (`/user/documents` & `/user/documents/:id`)** ([documents.py](file:///e:/DocMentor/backend/app/routers/documents.py), [DocumentViewer.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/features/documents/components/user/DocumentViewer.tsx), [DocumentsPage.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/pages/user/DocumentsPage.tsx), [DocumentCard.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/features/documents/components/user/DocumentCard.tsx), [DocumentDetailPage.tsx](file:///e:/DocMentor/frontend/docmentor-fe/src/pages/user/DocumentDetailPage.tsx)):
  - Backend: Bổ sung `GET /documents/{id}/preview` (trích xuất nội dung Markdown có cache 10 phút) và nâng cấp `GET /documents/{id}/download` truyền trực tiếp stream byte kèm header UTF-8 an toàn (xử lý triệt để lỗi CORS redirect từ Supabase và lỗi xem file local).
  - Frontend: Bỏ popup hover lỗi cũ, thêm nút **Xem trước** mở Modal tương tác ngay tại `/user/documents` (và đồng bộ trang chi tiết) với 2 tab: **Xem bản gốc** (PDF native qua Blob URL, Word `.docx` render HTML trực tiếp qua `mammoth`, `.txt`, ảnh) và **Nội dung AI đọc** (render Markdown + bảng biểu kèm thống kê số ký tự/chunks, sao chép & tải xuống).

---

## 2. Bộ Test Kiểm Chứng Tự Động Trong Dự Án

Chạy từ thư mục `e:\DocMentor\backend` bằng Python trong `.venv`:
- `test_phase1_upgrades.py` — Kiểm tra Auth (`PyJWT`/`Argon2`/`bcrypt`), `SimpleCache`, theo dõi trang PDF, đọc bảng DOCX, chuẩn hóa Citation và kết nối `google-genai`.
- `test_phase2_upgrades.py` — Kiểm tra `pymupdf4llm` + Contextual Chunking, thuật toán Hybrid BM25+RRF, Pinecone `bge-reranker-v2-m3` live và `RAGEvaluator`.
- `test_phase3_upgrades.py` — Kiểm tra `IngestionQueue`, xuất PDF tiếng Việt có dấu + ký tự `< > &`, các API User Dashboard thực tế và IP Rate-limiting của Guest.
- `benchmark_rag.py` — Chạy đo lường định lượng Dense vs Hybrid+Rerank trên dữ liệu thực tế.
