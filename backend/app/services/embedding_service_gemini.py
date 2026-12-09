from collections import Counter
from functools import lru_cache
from typing import List, Dict, Any
import asyncio
import logging
import math
import re

from google.genai import types
from pinecone import Pinecone

from ..config import settings
from ..utils.text_normalizer import normalize_text
from .gemini_service import get_genai_client

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ_]+")


@lru_cache()
def _get_pinecone_client() -> Pinecone:
    return Pinecone(api_key=settings.PINECONE_API_KEY)


@lru_cache()
def _get_pinecone_index():
    return _get_pinecone_client().Index(settings.PINECONE_INDEX_NAME)


def _tokenize_for_bm25(text: str) -> List[str]:
    """Tokenize preserving both accented tokens and normalized ASCII tokens for Vietnamese + codes."""
    if not text:
        return []
    lowered = text.lower()
    raw_tokens = [t for t in _TOKEN_RE.findall(lowered) if len(t) > 1]
    norm_tokens = [t for t in normalize_text(lowered).split() if len(t) > 1]
    return raw_tokens + norm_tokens


def _hybrid_rrf_fuse(query: str, candidates: List[Dict[str, Any]], rrf_k: int = 60) -> List[Dict[str, Any]]:
    """Fuse dense similarity ranking with BM25 lexical ranking via Reciprocal Rank Fusion (RRF)."""
    if len(candidates) <= 1:
        return candidates

    q_tokens = _tokenize_for_bm25(query)
    if not q_tokens:
        return candidates

    doc_tokens = [_tokenize_for_bm25(c.get("text", "")) for c in candidates]
    n_docs = len(candidates)
    avgdl = max(sum(len(toks) for toks in doc_tokens) / n_docs, 1.0)

    # Document frequency per query token
    q_unique = set(q_tokens)
    df = {qt: sum(1 for toks in doc_tokens if qt in toks) for qt in q_unique}

    k1, b = 1.5, 0.75
    q_lower = query.strip().lower()
    lex_scores: List[float] = []

    for idx, toks in enumerate(doc_tokens):
        tf_map = Counter(toks)
        dl = len(toks)
        score = 0.0
        for qt in q_unique:
            tf = tf_map.get(qt, 0)
            if tf == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((tf * (k1 + 1.0)) / denom)

        # Exact substring boost for course codes, formulas, or exact phrases
        if len(q_lower) >= 3 and q_lower in (candidates[idx].get("text") or "").lower():
            score += 2.0
        lex_scores.append(score)

    # Dense rank is already sorted descending by Pinecone score, but sort explicitly for safety
    dense_order = sorted(range(n_docs), key=lambda i: candidates[i].get("dense_score", 0.0), reverse=True)
    lex_order = sorted(range(n_docs), key=lambda i: lex_scores[i], reverse=True)

    dense_rank = {doc_i: rank for rank, doc_i in enumerate(dense_order, 1)}
    lex_rank = {doc_i: rank for rank, doc_i in enumerate(lex_order, 1)}

    max_lex = max(lex_scores) if lex_scores else 0.0
    fused = []
    for i, cand in enumerate(candidates):
        rrf = 1.0 / (rrf_k + dense_rank[i])
        if lex_scores[i] > 0 and max_lex > 0:
            lex_strength = lex_scores[i] / max_lex  # 0..1 intensity of BM25 match
            rrf += (0.5 + 0.7 * lex_strength) / (rrf_k + lex_rank[i])
        fused.append({**cand, "lexical_score": round(lex_scores[i], 4), "rrf_score": rrf})

    fused.sort(key=lambda x: x["rrf_score"], reverse=True)
    return fused


class EmbeddingServiceGemini:
    """Gemini embedding + Pinecone Hybrid RRF + Hosted Cross-Encoder Reranking service."""

    def __init__(self):
        self.client = get_genai_client()
        self.embedding_model = settings.GEMINI_EMBEDDING_MODEL
        self.pc = _get_pinecone_client()
        self.index = _get_pinecone_index()
        self.rerank_model = settings.PINECONE_RERANK_MODEL

    async def create_embedding(self, text: str) -> List[float]:
        try:
            res = await self.client.aio.models.embed_content(
                model=self.embedding_model,
                contents=text,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_DOCUMENT",
                    output_dimensionality=768,
                ),
            )
            return res.embeddings[0].values
        except Exception as e:
            logger.error(f"Error creating Gemini embedding: {e}")
            raise

    async def create_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        try:
            batch_size = 100
            all_embeddings: List[List[float]] = []

            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                res = await self.client.aio.models.embed_content(
                    model=self.embedding_model,
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type="RETRIEVAL_DOCUMENT",
                        output_dimensionality=768,
                    ),
                )
                all_embeddings.extend(emb.values for emb in res.embeddings)

            logger.info(f"Created {len(all_embeddings)} embeddings")
            return all_embeddings
        except Exception as e:
            logger.error(f"Error creating batch Gemini embeddings: {e}")
            raise

    async def create_query_embedding(self, query: str) -> List[float]:
        try:
            res = await self.client.aio.models.embed_content(
                model=self.embedding_model,
                contents=query,
                config=types.EmbedContentConfig(
                    task_type="RETRIEVAL_QUERY",
                    output_dimensionality=768,
                ),
            )
            return res.embeddings[0].values
        except Exception as e:
            logger.error(f"Error creating query embedding: {e}")
            raise

    async def store_chunks(self, document_id: int, chunks: List[Dict[str, Any]]) -> bool:
        try:
            valid_chunks = [c for c in chunks if c.get("text") and c["text"].strip()]
            if not valid_chunks:
                raise ValueError("No non-empty text chunks to embed.")
            texts = [chunk["text"].strip() for chunk in valid_chunks]
            embeddings = await self.create_embeddings_batch(texts)

            vectors = []
            for idx, (chunk, embedding) in enumerate(zip(valid_chunks, embeddings)):
                metadata = {
                    "document_id": document_id,
                    "chunk_index": idx,
                    "text": chunk["text"][:1200],
                    "page_number": chunk.get("page_number", 0),
                }
                if "metadata" in chunk:
                    metadata.update(chunk["metadata"])

                vectors.append(
                    {
                        "id": f"doc_{document_id}_chunk_{idx}",
                        "values": embedding,
                        "metadata": metadata,
                    }
                )

            batch_size = 100
            for i in range(0, len(vectors), batch_size):
                batch = vectors[i : i + batch_size]
                await asyncio.to_thread(self.index.upsert, vectors=batch)

            logger.info(f"Stored {len(vectors)} chunks for document {document_id}")
            return True
        except Exception as e:
            logger.error(f"Error storing chunks: {e}")
            raise

    async def search_similar_chunks(
        self,
        query: str,
        document_ids: List[int] = None,
        top_k: int = 6,
        use_rerank: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Cascading Hybrid Retrieval:
        1. Broad dense candidate fetch from Pinecone (30+ chunks).
        2. Hybrid BM25 + Dense Reciprocal Rank Fusion (RRF).
        3. Cross-Encoder Reranking via Pinecone Inference (bge-reranker-v2-m3).
        """
        try:
            query_embedding = await self.create_query_embedding(query)
            filter_dict = {"document_id": {"$in": document_ids}} if document_ids else None
            candidate_k = min(max(top_k * 4, 28), 60) if use_rerank else top_k

            results = await asyncio.to_thread(
                self.index.query,
                vector=query_embedding,
                top_k=candidate_k,
                include_metadata=True,
                filter=filter_dict,
            )

            candidates = [
                {
                    "id": match.id,
                    "score": float(match.score),
                    "dense_score": float(match.score),
                    "document_id": match.metadata.get("document_id"),
                    "chunk_index": match.metadata.get("chunk_index"),
                    "text": match.metadata.get("text") or "",
                    "page_number": match.metadata.get("page_number"),
                    "section": match.metadata.get("section", ""),
                    "has_visual": bool(match.metadata.get("has_visual", False)),
                }
                for match in results.matches
                if match.metadata and match.metadata.get("text")
            ]

            if not candidates:
                return []

            # Stage 2: Hybrid Dense + BM25 Lexical RRF
            fused = _hybrid_rrf_fuse(query, candidates)
            if not use_rerank or len(fused) <= 1:
                return fused[:top_k]

            # Stage 3: Pinecone Hosted Cross-Encoder Rerank (bge-reranker-v2-m3)
            rerank_pool = fused[: min(len(fused), max(top_k * 3, 18))]
            try:
                rerank_docs = [{"id": c["id"], "text": c["text"][:1000]} for c in rerank_pool]
                reranked = await asyncio.to_thread(
                    self.pc.inference.rerank,
                    model=self.rerank_model,
                    query=query,
                    documents=rerank_docs,
                    top_n=min(top_k, len(rerank_pool)),
                    return_documents=False,
                )
                final_matches = []
                for item in reranked.data:
                    base = rerank_pool[item.index]
                    r_score = float(item.score)
                    final_matches.append(
                        {
                            **base,
                            "rerank_score": r_score,
                            # Display calibrated rerank score when confident, else blended score
                            "score": r_score if r_score >= 0.25 else round(0.5 * r_score + 0.5 * base["dense_score"], 4),
                        }
                    )
                return final_matches
            except Exception as rerank_err:
                logger.warning(f"Pinecone rerank fallback to Hybrid RRF due to: {rerank_err}")
                return fused[:top_k]

        except Exception as e:
            logger.error(f"Error searching chunks: {e}")
            raise

    def delete_document_chunks(self, document_id: int) -> bool:
        try:
            self.index.delete(filter={"document_id": document_id})
            logger.info(f"Deleted Pinecone chunks for document {document_id}")
            return True
        except Exception as e:
            logger.error(f"Error deleting chunks: {e}")
            raise


@lru_cache()
def get_embedding_service() -> EmbeddingServiceGemini:
    return EmbeddingServiceGemini()
