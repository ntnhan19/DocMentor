# DocMentor - Project Architecture & Workflow Analysis

## 1. Overview
**DocMentor** is an AI-powered application for Document Retrieval and Analysis (RAG - Retrieval-Augmented Generation). 
- **Core capabilities:** Uploading documents, parsing content, vectorizing with embeddings, and using an LLM (Gemini) for Q&A, summarizing, concept extraction, and generating quizzes based on the uploaded documents.
- **Architecture:** Client-Server decoupled architecture.
  - **Backend:** Python / FastAPI
  - **Frontend:** React / Vite / TypeScript

## 2. Technology Stack

### Backend
- **Framework:** FastAPI
- **Database (Relational):** PostgreSQL (via SQLAlchemy ORM & Alembic for migrations)
- **Vector Database:** Pinecone (for storing document embeddings)
- **LLM & AI:** Google Generative AI (Gemini 2.5 Flash), Langchain
- **Document Processing:** PyMuPDF (PDFs), python-docx (Word docs), pillow (Images)
- **Cloud Storage:** Supabase (likely used for file uploads/assets/cloud db)
- **Authentication:** JWT (python-jose, passlib, bcrypt/argon2)
- **Exporting:** reportlab, python-pptx, fpdf, openpyxl (to export analysis results)

### Frontend
- **Framework:** React 19, Vite, TypeScript
- **Styling:** Tailwind CSS, Framer Motion (animations), Lucide React & React Icons
- **State Management:** Zustand (global UI state), TanStack React Query (server state & caching)
- **Routing:** React Router DOM
- **Forms & Validation:** React Hook Form + Zod
- **Document Rendering:** react-pdf, mammoth (docx), react-markdown

## 3. Project Structure

### Backend (`/backend`)
- **`app/main.py`**: Application entry point, configures CORS, and registers all routers.
- **`app/models/`**: SQLAlchemy ORM models (Database Tables).
  - `user.py`, `document.py`, `conversation.py`, `folder.py`, `feedback.py`
- **`app/routers/`**: API endpoint definitions.
  - `auth.py`: User registration, login, JWT token generation.
  - `documents.py`: Document upload, management, parsing.
  - `query.py`: Core RAG feature (Querying documents via Gemini + Pinecone).
  - `analysis.py`: Summarization, concept extraction, quiz generation.
  - `analytics.py`: User statistics or system popular metrics.
  - `conversations.py`: Chat history management.
  - `folders.py`: Organizing documents into folders.
  - `user_dashboard.py`: Dashboard data aggregation.
  - `guest.py`: Limited features for non-authenticated users.
- **`app/services/`**, **`app/schemas/`**, **`app/utils/`**: Business logic, Pydantic validation schemas, and helper functions (e.g., text chunking).
- **`alembic/`**: Database migration scripts.

### Frontend (`/frontend/docmentor-fe`)
- **`src/components/`**: Reusable UI components (buttons, modals, inputs).
- **`src/features/`**: Domain-specific components/logic (e.g., chat interface, document viewer).
- **`src/pages/`**: Top-level route components (Dashboard, Login, ChatView).
- **`src/services/`**: API client calls (usually wrapping Axios).
- **`src/store/`**: Zustand slices for global contexts.
- **`src/hooks/`**: Custom React hooks (often wrapping React Query).
- **`src/lib/`** & **`src/utils/`**: Utility functions, configuration, constants.

## 4. Core Workflows (Luồng chức năng chính)

### A. Authentication Flow
1. User provides credentials to Frontend.
2. Frontend calls `POST /auth/login` (in `routers.auth`).
3. Backend validates password against hashed DB record and returns a JWT.
4. Frontend stores JWT and uses it in the `Authorization` header for subsequent requests.

### B. Document Upload & Processing Flow
1. User uploads a file (PDF/DOCX) via the frontend interface.
2. Frontend sends multipart/form-data to `POST /documents/`.
3. Backend (`routers.documents` -> `services`):
   - Saves file metadata to PostgreSQL (`document.py` model).
   - Extracts text using PyMuPDF or python-docx.
   - Chunks text into smaller segments (using Langchain splitters).
   - Generates embeddings for each chunk using Gemini Embeddings.
   - Upserts embeddings along with document metadata to **Pinecone**.

### C. RAG Query Flow (Chatting with Documents)
1. User types a question in the chat interface.
2. Frontend sends query to `POST /query/`.
3. Backend (`routers.query`):
   - Converts the user query into an embedding.
   - Searches **Pinecone** for the top-K most similar document chunks.
   - Retrieves the raw text of those chunks.
   - Constructs a prompt containing the chunks as context + the user query.
   - Sends the prompt to **Gemini 2.5 Flash**.
   - Streams or returns the generated answer back to the frontend.
4. The Q&A interaction is saved to PostgreSQL via the `conversation.py` model for history.

### D. Document Analysis Flow (Summary & Quiz)
1. User requests a summary or quiz for a specific document.
2. Frontend calls `POST /analysis/...`.
3. Backend fetches the full or partial document text/embeddings.
4. Sends a specific prompt (e.g., "Summarize this..." or "Generate 5 multiple-choice questions from this text...") to Gemini.
5. Returns structured JSON (via Pydantic schemas) to the frontend, which renders the quiz UI or summary view.
