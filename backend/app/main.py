from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .config import settings
from .database import SessionLocal
from .services.ingestion_queue import ingestion_queue
from .routers import (
    analysis,
    analytics,
    auth,
    conversations,
    documents,
    folders,
    guest,
    query,
    user_dashboard,
)

logging.basicConfig(level=logging.INFO)
logging.getLogger("sqlalchemy.engine").setLevel(
    logging.INFO if settings.ENVIRONMENT == "development" else logging.WARNING
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        logger.info("Database connected successfully")
    except Exception as e:
        logger.error(f"Database connection failed on startup: {e}")

    await ingestion_queue.start()
    try:
        yield
    finally:
        await ingestion_queue.stop()


app = FastAPI(
    title="DocMentor API",
    description="AI Agent for Document Retrieval and Analysis",
    version="1.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "https://doc-mentor-one.vercel.app",
    "https://docmentor-api.onrender.com",
]

frontend_url = settings.FRONTEND_URL or os.getenv("FRONTEND_URL", "")
if frontend_url and frontend_url not in allowed_origins:
    allowed_origins.append(frontend_url)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(analysis.router)
app.include_router(analytics.router)
app.include_router(conversations.router)
app.include_router(guest.router)
app.include_router(user_dashboard.router)
app.include_router(folders.router)


@app.get("/")
def read_root():
    return {
        "message": "Welcome to DocMentor API",
        "version": "1.1.0",
        "status": "running",
        "docs": "/docs",
        "features": {
            "auth": "/auth",
            "documents": "/documents",
            "query": "/query (RAG with Gemini)",
            "analysis": "/analysis (Summary, Concepts, Quiz)",
            "analytics": "/analytics (popular, ...)",
        },
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "environment": settings.ENVIRONMENT,
        "ai": settings.GEMINI_MODEL,
    }
