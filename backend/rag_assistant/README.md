# Consultation Agent — RAG Assistant

The RAG Assistant powers the **Consultation Agent** page. It answers questions about uploaded policy documents, reports, and other PDFs by retrieving the most relevant chunks and generating a cited answer.

---

## Module Layout

```
backend/rag_assistant/
├── router.py               # POST /rag-assistant/query
├── documents_router.py     # POST/GET /rag-assistant/documents
├── service.py              # ingest_document(), query(), list_documents()
├── config.py               # Tunable parameters (chunk size, top-k, etc.)
├── embeddings/
│   └── embedder.py         # Cohere embed-v4.0 wrapper (1536 dims)
├── preprocessing/
│   ├── loader.py           # PDF loading + noise-line filtering
│   ├── chunker.py          # Recursive text chunking
│   └── page_number_extractor.py  # Header/footer page number detection
├── rag/
│   └── rag_pipeline.py     # Retrieval, deduplication, prompt building, citation filtering
├── vector_db/
│   └── chroma_client.py    # Stub only — ChromaDB removed; kept to avoid stale import errors
└── Data/policies/          # Pre-loaded sample PDFs (dev only)
```

---

## API

### `POST /rag-assistant/query`

Ask a question against the indexed knowledge base.

**Auth:** Bearer JWT

**Request:**
```json
{ "question": "What are the main goals of Vision 2030?", "top_k": 5 }
```

**Response:**
```json
{
  "question": "What are the main goals of Vision 2030?",
  "answer":   "Vision 2030 aims to... [1] ...",
  "citations": [
    {
      "filename":       "Arab_vision_2030.pdf",
      "page_number":    4,
      "chunk_index":    2,
      "paragraph_text": "..."
    }
  ]
}
```

Questions and answers are in English. Uploaded documents may be in any language — the answer is always English.

---

### `POST /rag-assistant/documents`

Upload a policy PDF to the knowledge base.

**Auth:** Bearer JWT  
**Body:** `multipart/form-data` — field name `file`, content type `application/pdf`

**Response:**
```json
{
  "filename":       "Arab_vision_2030.pdf",
  "chunks_created": 142,
  "collection":     "rag_consultation"
}
```

**Ingestion pipeline:**
1. File bytes uploaded to **OCI Object Storage** (`hrsd-ai-documents` bucket)
2. PDF text extracted page-by-page with noise filtering (`preprocessing/loader.py`)
3. Text split into overlapping chunks (`RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP`)
4. All chunks embedded in a single Cohere batch call (`embed-v4.0`, 1536 dims)
5. Each chunk inserted into `knowledge_base_vectors` with:
   - `scope = 'global'`
   - `embedding VECTOR(1536, FLOAT32)` — stored natively in Oracle 23ai
   - `storage_path` — OCI object name for the source file

---

### `GET /rag-assistant/documents`

List all indexed policy documents with chunk counts and status.

**Auth:** Bearer JWT

---

## Storage Architecture

| What | Where |
|---|---|
| Document chunk vectors | Oracle 23ai `VECTOR(1536, FLOAT32)` column with HNSW index |
| Raw PDF files | OCI Object Storage (`hrsd-ai-documents` bucket) |
| Chunk metadata | `knowledge_base_vectors` table in Oracle |

Vector retrieval uses Oracle 23ai's native `VECTOR_DISTANCE(embedding, :qvec, COSINE)` — ChromaDB is no longer used.

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `COHERE_API_KEY` | required | Cohere API key |
| `COHERE_MODEL` | `command-r-08-2024` | Chat model for answer generation |
| `COHERE_EMBED_MODEL` | `embed-v4.0` | Embedding model (1536 dims) |
| `ORACLE_USER` | required | Oracle DB username |
| `ORACLE_PASSWORD` | required | Oracle DB password |
| `ORACLE_DSN` | required | TNS alias from wallet `tnsnames.ora` |
| `ORACLE_WALLET_DIR` | optional | Absolute path to wallet directory |
| `ORACLE_WALLET_PASSWORD` | optional | Wallet password |
| `OCI_NAMESPACE` | required | OCI tenancy object storage namespace |
| `OCI_BUCKET_NAME` | required | OCI bucket name (e.g. `hrsd-ai-documents`) |
| `OCI_CONFIG_FILE` | required | Path to `~/.oci/config` |
| `RAG_CHUNK_SIZE` | `800` | Tokens per document chunk |
| `RAG_CHUNK_OVERLAP` | `150` | Overlap between adjacent chunks |
| `RAG_TOP_K` | `5` | Number of chunks to retrieve per query |
| `RAG_MAX_TOKENS` | `512` | Max tokens in the generated answer |

---

## How to Test

```bash
# 1. Start the backend
venv\Scripts\uvicorn backend.main:app --reload

# 2. Generate a test token
venv\Scripts\python scripts\generate_token.py

# 3. Upload a policy document
curl -X POST http://localhost:8000/rag-assistant/documents \
  -H "Authorization: Bearer <token>" \
  -F "file=@backend/rag_assistant/Data/policies/Arab_vision_2030.pdf"

# 4. Query the knowledge base
curl -X POST http://localhost:8000/rag-assistant/query \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"question": "What are the main goals of Vision 2030?", "top_k": 5}'
```

Or use Swagger UI at `http://localhost:8000/docs` → **RAG Assistant**.

---

## How to Extend

**Add a new document:** `POST /rag-assistant/documents` with the new PDF — no code changes needed.

**Change chunk size / top-k:** Set `RAG_CHUNK_SIZE` or `RAG_TOP_K` in `.env` and restart. If documents are already indexed with a different chunk size, re-upload them.

**Change the answer prompt or citation rules:** Edit `rag/rag_pipeline.py`. The retrieval and deduplication logic is independent.

**Add reranking:** After Oracle returns top-k chunks, call `co.rerank()` before building the prompt in `rag_pipeline.py`.

**Add DOCX support:** Add DOCX MIME types to `documents_router.py` and call `my_agents.utils.extractor.extract_docx_text()` in `service.py`.

---

## Integration Notes

This module was originally written by Liyan Homsi as a standalone pipeline using Alibaba/Qwen models. It has since been through two integration phases:

| | Original | Phase 1 (FastAPI integration) | Phase 2 (Oracle migration) |
|---|---|---|---|
| Embedding | Alibaba DashScope | Cohere `embed-multilingual-v3.0` | Cohere `embed-v4.0` (1536 dims) |
| LLM | Alibaba `qwen-plus` | Cohere `command-r-08-2024` | Cohere `command-r-08-2024` |
| Vector store | In-memory | ChromaDB `PersistentClient` | Oracle 23ai VECTOR |
| Document files | Local filesystem | Local filesystem | OCI Object Storage |
| DB tracking | None | PostgreSQL `knowledge_base_vectors` | Oracle `knowledge_base_vectors` |

The preprocessing files (`loader.py`, `chunker.py`, `page_number_extractor.py`) and the RAG pipeline logic are 100% Liyan's original work, preserved as-is.
