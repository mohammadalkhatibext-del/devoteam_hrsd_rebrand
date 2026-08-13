"""
Devoteam AI Executive Office — RAG System Pipeline
Full Technical Documentation Generator (PDF)

Run:
    python docs/generate_rag_docs.py

Output:
    docs/RAG_System_Pipeline_Technical_Documentation.pdf
"""

import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, PageBreak, KeepTogether, ListFlowable, ListItem, Preformatted
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate

# ─── Colour palette ───────────────────────────────────────────────────────────
DVT_POPPY       = colors.HexColor("#d6334a")
DVT_POPPY_LIGHT = colors.HexColor("#fddade")
DVT_DARK       = colors.HexColor("#3c3c3a")
ACCENT_ORANGE   = colors.HexColor("#E07B39")
CODE_BG         = colors.HexColor("#F4F6F8")
TABLE_HEADER    = colors.HexColor("#1A4A6B")
TABLE_ROW_ALT   = colors.HexColor("#EEF4FA")
LIGHT_GRAY      = colors.HexColor("#CCCCCC")
MID_GRAY        = colors.HexColor("#888888")
WHITE           = colors.white
BLACK           = colors.black

PAGE_W, PAGE_H = A4
MARGIN = 2.0 * cm

# ─── Styles ───────────────────────────────────────────────────────────────────

def build_styles():
    base = getSampleStyleSheet()

    styles = {}

    styles["cover_title"] = ParagraphStyle(
        "cover_title",
        fontName="Helvetica-Bold",
        fontSize=28,
        textColor=WHITE,
        alignment=TA_CENTER,
        spaceAfter=12,
        leading=36,
    )
    styles["cover_subtitle"] = ParagraphStyle(
        "cover_subtitle",
        fontName="Helvetica",
        fontSize=14,
        textColor=colors.HexColor("#CCE8E8"),
        alignment=TA_CENTER,
        spaceAfter=8,
        leading=20,
    )
    styles["cover_meta"] = ParagraphStyle(
        "cover_meta",
        fontName="Helvetica",
        fontSize=10,
        textColor=colors.HexColor("#AACCCC"),
        alignment=TA_CENTER,
        spaceAfter=4,
        leading=16,
    )
    styles["h1"] = ParagraphStyle(
        "h1",
        fontName="Helvetica-Bold",
        fontSize=18,
        textColor=WHITE,
        backColor=DVT_POPPY,
        spaceAfter=14,
        spaceBefore=20,
        leading=26,
        leftIndent=-0.3*cm,
        rightIndent=-0.3*cm,
        borderPad=8,
    )
    styles["h2"] = ParagraphStyle(
        "h2",
        fontName="Helvetica-Bold",
        fontSize=14,
        textColor=DVT_POPPY,
        spaceAfter=8,
        spaceBefore=16,
        leading=20,
        borderPadding=(0, 0, 4, 0),
    )
    styles["h3"] = ParagraphStyle(
        "h3",
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=DVT_DARK,
        spaceAfter=5,
        spaceBefore=10,
        leading=16,
    )
    styles["h4"] = ParagraphStyle(
        "h4",
        fontName="Helvetica-BoldOblique",
        fontSize=10,
        textColor=ACCENT_ORANGE,
        spaceAfter=4,
        spaceBefore=8,
        leading=14,
    )
    styles["body"] = ParagraphStyle(
        "body",
        fontName="Helvetica",
        fontSize=10,
        textColor=DVT_DARK,
        spaceAfter=6,
        spaceBefore=2,
        leading=16,
        alignment=TA_JUSTIFY,
    )
    styles["body_bullet"] = ParagraphStyle(
        "body_bullet",
        fontName="Helvetica",
        fontSize=10,
        textColor=DVT_DARK,
        spaceAfter=3,
        spaceBefore=2,
        leading=15,
        leftIndent=14,
        bulletIndent=0,
    )
    styles["code"] = ParagraphStyle(
        "code",
        fontName="Courier",
        fontSize=8.5,
        textColor=DVT_DARK,
        backColor=CODE_BG,
        spaceAfter=8,
        spaceBefore=4,
        leading=13,
        leftIndent=8,
        rightIndent=8,
        borderPad=6,
        borderWidth=1,
        borderColor=LIGHT_GRAY,
    )
    styles["code_inline"] = ParagraphStyle(
        "code_inline",
        fontName="Courier",
        fontSize=9,
        textColor=colors.HexColor("#003366"),
    )
    styles["note"] = ParagraphStyle(
        "note",
        fontName="Helvetica-Oblique",
        fontSize=9,
        textColor=MID_GRAY,
        spaceAfter=5,
        spaceBefore=3,
        leading=14,
        leftIndent=14,
    )
    styles["caption"] = ParagraphStyle(
        "caption",
        fontName="Helvetica-Oblique",
        fontSize=8,
        textColor=MID_GRAY,
        alignment=TA_CENTER,
        spaceAfter=6,
    )
    styles["toc_h1"] = ParagraphStyle(
        "toc_h1",
        fontName="Helvetica-Bold",
        fontSize=10,
        textColor=DVT_POPPY,
        spaceAfter=4,
        spaceBefore=6,
        leading=14,
    )
    styles["toc_h2"] = ParagraphStyle(
        "toc_h2",
        fontName="Helvetica",
        fontSize=9,
        textColor=DVT_DARK,
        spaceAfter=2,
        spaceBefore=2,
        leftIndent=16,
        leading=13,
    )
    styles["alert"] = ParagraphStyle(
        "alert",
        fontName="Helvetica-Bold",
        fontSize=9,
        textColor=DVT_DARK,
        backColor=colors.HexColor("#FFF8E1"),
        spaceAfter=6,
        spaceBefore=4,
        leading=14,
        leftIndent=8,
        rightIndent=8,
        borderPad=6,
        borderColor=ACCENT_ORANGE,
        borderWidth=1,
    )

    return styles


# ─── Helper builders ─────────────────────────────────────────────────────────

def h1(text, styles):
    return Paragraph(f"&nbsp;&nbsp;{text}", styles["h1"])

def h2(text, styles):
    return Paragraph(text, styles["h2"])

def h3(text, styles):
    return Paragraph(text, styles["h3"])

def h4(text, styles):
    return Paragraph(text, styles["h4"])

def p(text, styles, style="body"):
    return Paragraph(text, styles[style])

def sp(n=6):
    return Spacer(1, n)

def hr(styles):
    return HRFlowable(width="100%", thickness=1, color=DVT_POPPY, spaceAfter=6, spaceBefore=6)

def hr_thin(styles):
    return HRFlowable(width="100%", thickness=0.5, color=LIGHT_GRAY, spaceAfter=4, spaceBefore=4)

def bullet(text, styles):
    return Paragraph(f"• &nbsp;{text}", styles["body_bullet"])

def code_block(text, styles):
    return Paragraph(text.replace(" ", "&nbsp;").replace("\n", "<br/>"), styles["code"])

def note(text, styles):
    return Paragraph(f"<i>ℹ&nbsp;{text}</i>", styles["note"])

def alert(text, styles):
    return Paragraph(f"⚠ &nbsp;{text}", styles["alert"])

def make_table(header_row, data_rows, col_widths=None, highlight_rows=None):
    """Build a styled table."""
    all_rows = [header_row] + data_rows
    tbl = Table(all_rows, colWidths=col_widths, repeatRows=1)

    style_cmds = [
        ("BACKGROUND",   (0, 0), (-1, 0),  TABLE_HEADER),
        ("TEXTCOLOR",    (0, 0), (-1, 0),  WHITE),
        ("FONTNAME",     (0, 0), (-1, 0),  "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0),  9),
        ("BOTTOMPADDING",(0, 0), (-1, 0),  8),
        ("TOPPADDING",   (0, 0), (-1, 0),  8),
        ("GRID",         (0, 0), (-1, -1), 0.5, LIGHT_GRAY),
        ("FONTNAME",     (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE",     (0, 1), (-1, -1), 9),
        ("TOPPADDING",   (0, 1), (-1, -1), 6),
        ("BOTTOMPADDING",(0, 1), (-1, -1), 6),
        ("LEFTPADDING",  (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("VALIGN",       (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [WHITE, TABLE_ROW_ALT]),
    ]

    tbl.setStyle(TableStyle(style_cmds))
    return tbl


# ─── Page header / footer ─────────────────────────────────────────────────────

def on_page(canvas, doc):
    canvas.saveState()
    page_width = doc.pagesize[0]
    page_height = doc.pagesize[1]

    # Header bar
    canvas.setFillColor(DVT_POPPY)
    canvas.rect(0, page_height - 1.2*cm, page_width, 1.2*cm, fill=1, stroke=0)
    canvas.setFillColor(WHITE)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(MARGIN, page_height - 0.85*cm, "Devoteam AI Executive Office")
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(page_width - MARGIN, page_height - 0.85*cm,
                           "RAG System Pipeline — Technical Documentation")

    # Footer bar
    canvas.setFillColor(DVT_DARK)
    canvas.rect(0, 0, page_width, 1.0*cm, fill=1, stroke=0)
    canvas.setFillColor(WHITE)
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(MARGIN, 0.35*cm, "Confidential — Internal Technical Team Only")
    canvas.drawRightString(page_width - MARGIN, 0.35*cm,
                           f"Page {doc.page}")
    canvas.restoreState()


def on_cover_page(canvas, doc):
    """Cover page: full teal background, no header/footer bars."""
    canvas.saveState()
    page_width = doc.pagesize[0]
    page_height = doc.pagesize[1]
    canvas.setFillColor(DVT_POPPY)
    canvas.rect(0, 0, page_width, page_height, fill=1, stroke=0)
    # Subtle bottom accent stripe
    canvas.setFillColor(DVT_DARK)
    canvas.rect(0, 0, page_width, 1.8*cm, fill=1, stroke=0)
    canvas.setFillColor(WHITE)
    canvas.setFont("Helvetica", 8)
    canvas.drawString(MARGIN, 0.65*cm, "Confidential — Internal Technical Team Only")
    canvas.drawRightString(page_width - MARGIN, 0.65*cm, "April 2026")
    canvas.restoreState()


# ─── Document sections ────────────────────────────────────────────────────────

def build_cover(styles):
    story = []
    story.append(Spacer(1, 5.5*cm))
    story.append(Paragraph("Devoteam AI Executive Office", styles["cover_subtitle"]))
    story.append(Spacer(1, 0.4*cm))
    story.append(Paragraph(
        "RAG System Pipeline<br/>Technical Documentation",
        styles["cover_title"]
    ))
    story.append(Spacer(1, 0.8*cm))
    story.append(Paragraph(
        "Consultation Agent — Full Internal Reference",
        styles["cover_subtitle"]
    ))
    story.append(Spacer(1, 2.5*cm))
    story.append(Paragraph("Version 3.0 &nbsp;|&nbsp; April 2026", styles["cover_meta"]))
    story.append(Paragraph("Branch: develop_v3", styles["cover_meta"]))
    story.append(Paragraph("Classification: Internal — Technical Team", styles["cover_meta"]))
    story.append(PageBreak())
    return story


def build_toc(styles):
    story = []
    story.append(h1("Table of Contents", styles))
    story.append(sp(8))

    toc_entries = [
        ("1.", "System Overview", "h1"),
        ("2.", "Architecture and Technology Stack", "h1"),
        ("3.", "Module Layout", "h1"),
        ("4.", "Database Schema", "h1"),
        ("  4.1", "knowledge_base_vectors", "h2"),
        ("  4.2", "chat_history", "h2"),
        ("  4.3", "users", "h2"),
        ("5.", "Document Ingestion Pipeline", "h1"),
        ("  5.1", "Supported File Types", "h2"),
        ("  5.2", "PDF Extraction (PyMuPDF)", "h2"),
        ("  5.3", "DOCX Extraction (python-docx)", "h2"),
        ("  5.4", "Noise Removal (text_cleaner)", "h2"),
        ("  5.5", "Arabic Text Normalization", "h2"),
        ("  5.6", "Recursive Text Chunking Algorithm", "h2"),
        ("  5.7", "Chunk Overlap Strategy", "h2"),
        ("  5.8", "Embedding Generation (Cohere embed-v4.0)", "h2"),
        ("  5.9", "OCI Object Storage Upload", "h2"),
        ("  5.10", "Oracle 23ai Vector Insert", "h2"),
        ("6.", "Vector Database — Oracle 23ai", "h1"),
        ("  6.1", "VECTOR Column Type", "h2"),
        ("  6.2", "HNSW Index", "h2"),
        ("  6.3", "Cosine Similarity Search", "h2"),
        ("7.", "Query / Retrieval Pipeline", "h1"),
        ("  7.1", "Language Detection", "h2"),
        ("  7.2", "Query Normalization", "h2"),
        ("  7.3", "Query Embedding", "h2"),
        ("  7.4", "Scope-Filtered Candidate Retrieval (Oracle)", "h2"),
        ("  7.5", "Reranking (Cohere rerank-multilingual-v3.0)", "h2"),
        ("  7.6", "Post-Rerank Deduplication", "h2"),
        ("  7.7", "Prompt Construction", "h2"),
        ("  7.8", "Answer Generation (Cohere command-a-03-2025)", "h2"),
        ("  7.9", "Citation Validation and Renumbering", "h2"),
        ("8.", "Memory System (Chat Observer)", "h1"),
        ("  8.1", "Intent Classifier and Query Reformulator", "h2"),
        ("  8.2", "Chat Observer (Memory Updater)", "h2"),
        ("  8.3", "Memory Injector", "h2"),
        ("  8.4", "Summary-from-History Flow", "h2"),
        ("  8.5", "Oracle Memory Storage", "h2"),
        ("9.", "Scope and Access Control", "h1"),
        ("10.", "API Endpoints", "h1"),
        ("  10.1", "POST /rag-assistant/query", "h2"),
        ("  10.2", "POST /rag-assistant/documents", "h2"),
        ("  10.3", "GET /rag-assistant/documents", "h2"),
        ("11.", "Authentication", "h1"),
        ("12.", "Connection Pool and Database Helpers", "h1"),
        ("13.", "Configuration Reference (Environment Variables)", "h1"),
        ("14.", "End-to-End Data Flow Walkthrough", "h1"),
        ("15.", "Error Handling and Fallback Behaviour", "h1"),
        ("16.", "Python Dependencies", "h1"),
    ]

    for number, title, level in toc_entries:
        style = styles["toc_h1"] if level == "h1" else styles["toc_h2"]
        story.append(Paragraph(f"{number}&nbsp;&nbsp;{title}", style))

    story.append(PageBreak())
    return story


def build_overview(styles):
    story = []
    story.append(h1("1. System Overview", styles))
    story.append(p(
        "The <b>RAG (Retrieval-Augmented Generation) Assistant</b> is the AI backbone of the "
        "<b>Consultation Agent</b> feature in the Devoteam AI Executive Office platform. "
        "It enables executives, department heads, and authorized staff to ask natural-language "
        "questions against a curated corpus of policy documents — including internal policies, "
        "reports, and any other uploaded PDF or DOCX files — and receive "
        "precise, cited answers grounded exclusively in those documents.",
        styles
    ))
    story.append(p(
        "The interface and generated answers are English. Uploaded documents may be in other scripts, including Arabic, and are normalised on ingestion "
        "queries natively. The answer language always mirrors the question language. "
        "Role-based document visibility ensures that sensitive CEO-tier or personal documents "
        "are never surfaced to lower-privileged users.",
        styles
    ))
    story.append(sp(6))
    story.append(h2("Core Design Goals", styles))
    bullets = [
        "<b>Grounded answers:</b> The LLM is strictly instructed to answer only from provided documents.",
        "<b>Inline citations:</b> Every factual statement references a numbered source with filename and page number.",
        "<b>Bilingual support:</b> Arabic and English, including query normalization for Arabic dialects.",
        "<b>Role-based access control:</b> Documents scoped to public, personal, or minister-only visibility.",
        "<b>Conversation memory:</b> A Chat Observer compresses multi-turn context into a structured summary.",
        "<b>High-recall retrieval:</b> Expanded candidate pool (top_k × 3) fed to a cross-encoder reranker.",
        "<b>Oracle-native vectors:</b> No external vector database; Oracle 23ai HNSW index for storage and search.",
    ]
    for b in bullets:
        story.append(bullet(b, styles))
    story.append(sp(8))
    return story


def build_architecture(styles):
    story = []
    story.append(h1("2. Architecture and Technology Stack", styles))

    story.append(p(
        "The RAG Assistant is implemented as an async Python service within the FastAPI backend. "
        "All vector storage, retrieval, and metadata persistence happen inside <b>Oracle Autonomous Database 23ai</b>. "
        "Raw document files are stored in <b>OCI Object Storage</b>. "
        "All LLM and embedding calls go through the <b>Cohere API</b>.",
        styles
    ))

    story.append(sp(6))
    story.append(h2("Technology Stack", styles))

    headers = ["Layer", "Technology", "Version / Model", "Role"]
    rows = [
        ["Web Framework",      "FastAPI + Uvicorn",                 "≥0.115.0",                 "HTTP API, dependency injection"],
        ["Language Model",     "Cohere command-a-03-2025",          "command-a-03-2025",         "Answer generation from context"],
        ["Embedding Model",    "Cohere embed-v4.0",                 "embed-v4.0 (1536 dims)",    "Document and query vectorization"],
        ["Reranker",           "Cohere rerank-multilingual-v3.0",   "rerank-multilingual-v3.0",  "Cross-encoder relevance scoring"],
        ["Vector Database",    "Oracle 23ai VECTOR",                "VECTOR(1536, FLOAT32)",     "Chunk storage + HNSW retrieval"],
        ["Object Storage",     "OCI Object Storage",                "OCI SDK ≥2.120.0",          "Raw PDF/DOCX file storage"],
        ["Oracle Driver",      "python-oracledb (thin mode)",       "≥2.3.0",                    "Async Oracle connection pool"],
        ["PDF Extraction",     "PyMuPDF (fitz)",                    "≥1.24.0",                   "Page-by-page text extraction"],
        ["DOCX Extraction",    "python-docx",                       "≥1.1.0",                    "Paragraph and table extraction"],
        ["Arabic NLP",         "pyarabic",                          "latest",                    "Diacritics, hamza, ligature normalization"],
        ["Auth",               "python-jose (JWT HS256)",           "≥3.3.0",                    "Bearer token authentication"],
        ["Config",             "python-dotenv",                     "≥1.0.0",                    ".env loading at startup"],
    ]
    story.append(make_table(headers, rows,
        col_widths=[3.5*cm, 4.5*cm, 4.5*cm, 4.5*cm]))

    story.append(sp(10))
    story.append(h2("High-Level Pipeline", styles))
    story.append(p(
        "The RAG system operates two distinct pipelines: the <b>Ingestion Pipeline</b> (offline — runs when "
        "a document is uploaded) and the <b>Query Pipeline</b> (online — runs on every user question).",
        styles
    ))

    story.append(sp(6))
    story.append(h3("Ingestion Pipeline (Document Upload)", styles))
    ingest_steps = [
        "1. User uploads PDF or DOCX via <b>POST /rag-assistant/documents</b>.",
        "2. File bytes are passed to <b>service.ingest_document()</b>.",
        "3. <b>PyMuPDF</b> (PDF) or <b>python-docx</b> (DOCX) extracts raw text, page by page.",
        "4. <b>text_cleaner</b> detects and strips repeating header/footer lines.",
        "5. <b>chunker.chunk_pages()</b> splits text into overlapping chunks (500 chars, 150 overlap).",
        "6. All chunk texts are embedded in a single Cohere <b>embed-v4.0</b> batch call.",
        "7. Raw file is uploaded to <b>OCI Object Storage</b> under the scope-specific prefix.",
        "8. One row per chunk is inserted into <b>knowledge_base_vectors</b> with VECTOR embedding.",
    ]
    for s in ingest_steps:
        story.append(bullet(s, styles))

    story.append(sp(8))
    story.append(h3("Query Pipeline (User Question)", styles))
    query_steps = [
        "1. User sends question via <b>POST /rag-assistant/query</b>.",
        "2. Router persists the user message to <b>chat_history</b> (agent_type='rag').",
        "3. <b>service.query()</b> loads conversation memory (summary + last 2 raw turns) from Oracle.",
        "4. <b>classify_and_reformulate()</b> — single Cohere call — classifies intent and optionally rewrites the query.",
        "5. If intent is <i>chitchat</i> or <i>summary_request</i>, RAG is skipped entirely.",
        "6. Otherwise, the (possibly reformulated) query is <b>Arabic-normalized</b> and <b>embedded</b> with embed-v4.0.",
        "7. Oracle <b>VECTOR_DISTANCE(embedding, :qvec, COSINE)</b> retrieves top-(k×3) scope-filtered chunks.",
        "8. <b>rerank-multilingual-v3.0</b> reranks candidates to top_k.",
        "9. <b>Post-rerank deduplication</b> collapses duplicate (filename, page_number) pairs.",
        "10. A numbered document context block and bilingual instructions are assembled into the prompt.",
        "11. <b>Cohere command-a-03-2025</b> generates the answer with inline [N] citation markers.",
        "12. Out-of-range citations are stripped; remaining citations are renumbered by order of first appearance.",
        "13. Router persists the assistant answer and triggers the <b>Chat Observer</b> (fire-and-forget).",
        "14. Response is returned to the frontend: {answer, citations[], chat_id}.",
    ]
    for s in query_steps:
        story.append(bullet(s, styles))

    story.append(PageBreak())
    return story


def build_module_layout(styles):
    story = []
    story.append(h1("3. Module Layout", styles))
    story.append(p(
        "All RAG Assistant code lives under <b>backend/rag_assistant/</b>. "
        "Supporting infrastructure (database pool, auth) lives in <b>backend/db/</b> and <b>backend/auth/</b>.",
        styles
    ))

    layout_text = (
        "backend/rag_assistant/<br/>"
        "&nbsp;&nbsp;├── router.py               # POST /rag-assistant/query<br/>"
        "&nbsp;&nbsp;├── documents_router.py     # POST/GET /rag-assistant/documents<br/>"
        "&nbsp;&nbsp;├── service.py              # ingest_document(), query(), list_documents()<br/>"
        "&nbsp;&nbsp;├── config.py               # Tunable params: CHUNK_SIZE, CHUNK_OVERLAP, TOP_K<br/>"
        "&nbsp;&nbsp;├── memory.py               # Chat Observer, Query Reformulator, Memory Injector<br/>"
        "&nbsp;&nbsp;├── embeddings/<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;└── embedder.py         # Cohere embed-v4.0 wrapper (batch + single)<br/>"
        "&nbsp;&nbsp;├── preprocessing/<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;├── loader.py           # PDF loading + noise-line filtering<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;├── chunker.py          # Recursive splitter + Arabic normalizer<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;├── text_cleaner.py     # Header/footer detection and removal<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;└── page_number_extractor.py  # Visual page number detection<br/>"
        "&nbsp;&nbsp;├── rag/<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;└── rag_pipeline.py     # Core retrieval + generation logic<br/>"
        "&nbsp;&nbsp;├── vector_db/<br/>"
        "&nbsp;&nbsp;│&nbsp;&nbsp;&nbsp;└── chroma_client.py    # STUB — kept only to avoid import errors<br/>"
        "&nbsp;&nbsp;└── Data/policies/          # Dev-only pre-loaded PDFs<br/>"
        "<br/>"
        "backend/db/<br/>"
        "&nbsp;&nbsp;├── pool.py                 # Oracle async pool, fetchall/fetchone/execute helpers<br/>"
        "&nbsp;&nbsp;└── vector_store.py         # (unused by RAG — legacy reference)<br/>"
        "<br/>"
        "backend/auth/<br/>"
        "&nbsp;&nbsp;└── dependencies.py         # JWT Bearer validation (get_current_user)<br/>"
        "<br/>"
        "schema_oracle.sql                       # Oracle 23ai DDL: knowledge_base_vectors + HNSW index"
    )
    story.append(p(layout_text, styles, style="code"))
    story.append(PageBreak())
    return story


def build_schema(styles):
    story = []
    story.append(h1("4. Database Schema", styles))
    story.append(p(
        "The project runs on <b>Oracle Autonomous Database 23ai</b>. "
        "The canonical schema is defined in <b>schema_oracle.sql</b>. "
        "All tables use VARCHAR2 for IDs (UUID strings), CLOB for long text, "
        "JSON for semi-structured data, and NUMBER(1,0) for booleans (0/1). "
        "Timestamps use TIMESTAMP WITH TIME ZONE with DEFAULT SYSTIMESTAMP.",
        styles
    ))

    # knowledge_base_vectors
    story.append(sp(8))
    story.append(h2("4.1 knowledge_base_vectors", styles))
    story.append(p(
        "This is the <b>central table</b> for the RAG system. "
        "Every chunk produced during ingestion gets exactly one row. "
        "The <b>embedding</b> column stores the full 1536-dimensional float32 vector. "
        "An HNSW index on this column enables approximate nearest-neighbour search via "
        "<code>VECTOR_DISTANCE(..., COSINE)</code>.",
        styles
    ))

    kbv_headers = ["Column", "Oracle Type", "Constraint", "Description"]
    kbv_rows = [
        ["chunk_id",          "VARCHAR2(36)",                   "PRIMARY KEY",             "UUID — unique identifier per chunk"],
        ["original_filename", "VARCHAR2(1000)",                 "NOT NULL",                "Original file name as uploaded"],
        ["storage_path",      "VARCHAR2(1000)",                 "NOT NULL",                "OCI Object Storage object name (e.g. rag/public/{uuid}/file.pdf)"],
        ["mime_type",         "VARCHAR2(255)",                  "NOT NULL",                "application/pdf or application/vnd...docx"],
        ["file_size_bytes",   "NUMBER(19,0)",                   "NOT NULL",                "Raw file size in bytes"],
        ["scope",             "VARCHAR2(20)",                   "NOT NULL, CHECK",         "'public' | 'personal' | 'minister' | 'agent'"],
        ["uploaded_by",       "VARCHAR2(36)",                   "NOT NULL, FK→users",      "user_id of the uploader"],
        ["user_id",           "VARCHAR2(36)",                   "NULLABLE, FK→users",      "Owner for personal-scoped documents"],
        ["agent_id",         "VARCHAR2(36)",                   "NULLABLE, FK→custom_agents", "Agent association (non-RAG use)"],
        ["visibility",        "VARCHAR2(20)",                   "DEFAULT 'public'",        "Legacy column — not used by RAG query logic"],
        ["chunk_index",       "NUMBER(10,0)",                   "NOT NULL",                "Zero-based index within the source page"],
        ["page_number",       "NUMBER(10,0)",                   "NULLABLE",                "1-based page number in the source document"],
        ["content",           "CLOB",                           "NOT NULL",                "Plain text of the chunk (up to ~500 chars)"],
        ["token_count",       "NUMBER(10,0)",                   "NOT NULL",                "Estimated token count (len(text) // 4)"],
        ["status",            "VARCHAR2(20)",                   "DEFAULT 'pending'",       "'pending' | 'processing' | 'ready' | 'failed'"],
        ["error_message",     "CLOB",                           "NULLABLE",                "Error details if status = 'failed'"],
        ["created_at",        "TIMESTAMP WITH TIME ZONE",       "DEFAULT SYSTIMESTAMP",    "Ingest timestamp"],
        ["embedding",         "VECTOR(1536, FLOAT32)",          "NULLABLE",                "1536-dim float32 Cohere embed-v4.0 vector"],
    ]
    story.append(make_table(kbv_headers, kbv_rows,
        col_widths=[3.8*cm, 3.8*cm, 3.5*cm, 5.9*cm]))

    story.append(sp(8))
    story.append(h3("HNSW Vector Index", styles))
    story.append(p(
        "The following DDL creates an in-memory HNSW (Hierarchical Navigable Small World) index "
        "that Oracle 23ai uses automatically for any <code>VECTOR_DISTANCE(..., COSINE)</code> query "
        "against <b>knowledge_base_vectors.embedding</b>:",
        styles
    ))
    story.append(p(
        "CREATE VECTOR INDEX IF NOT EXISTS idx_kbv_embedding<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;ON knowledge_base_vectors (embedding)<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;ORGANIZATION INMEMORY NEIGHBOR GRAPH<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;DISTANCE COSINE<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;WITH TARGET ACCURACY 95;",
        styles, style="code"
    ))
    story.append(note(
        "TARGET ACCURACY 95 means Oracle will tune graph connectivity to return results "
        "that are 95% as accurate as an exact brute-force scan, while being orders of magnitude faster.",
        styles
    ))

    # chat_history
    story.append(sp(10))
    story.append(h2("4.2 chat_history", styles))
    story.append(p(
        "Shared across all four agent types (<i>general, rag, scheduler, agent</i>). "
        "For the RAG Assistant, rows with <b>agent_type = 'rag'</b> store the conversation thread. "
        "A special row with <b>role = 'memory'</b> and "
        "<b>message_id = 'mem_{chat_id}'</b> stores the Chat Observer JSON summary.",
        styles
    ))

    ch_headers = ["Column", "Oracle Type", "Description"]
    ch_rows = [
        ["message_id",       "VARCHAR2(36) PK",      "UUID per message row; 'mem_{chat_id}' for memory rows"],
        ["chat_id",          "VARCHAR2(36)",          "Groups all messages in a conversation thread"],
        ["user_id",          "VARCHAR2(36) FK",       "Owner of the conversation"],
        ["agent_type",       "VARCHAR2(20)",          "Always 'rag' for this module"],
        ["agent_id",        "VARCHAR2(36) NULLABLE", "NULL for RAG conversations"],
        ["sequence_number",  "NUMBER(10,0)",          "1-based ordering within a chat_id; 0 for memory rows"],
        ["role",             "VARCHAR2(20)",          "'user' | 'assistant' | 'memory'"],
        ["content",          "CLOB",                  "Message text (user/assistant) or JSON summary (memory)"],
        ["chat_title",       "VARCHAR2(500)",         "First-turn question truncated to 80 chars — used as sidebar title"],
        ["cited_sources",    "JSON",                  "Array of citation objects (filename, page_number, etc.)"],
        ["is_deleted",       "NUMBER(1,0)",           "Soft-delete flag — filtered out of all queries"],
        ["trainer_processed","NUMBER(1,0)",           "Used by agent trainer; always 0 for RAG rows"],
        ["created_at",       "TIMESTAMP WITH TIME ZONE", "Row creation timestamp"],
    ]
    story.append(make_table(ch_headers, ch_rows,
        col_widths=[4.2*cm, 4.0*cm, 8.8*cm]))

    # users
    story.append(sp(10))
    story.append(h2("4.3 users", styles))
    story.append(p(
        "User identity table. The RAG pipeline JOINs this table to resolve the uploader's "
        "<b>display_name</b> for the <i>uploaded_by_name</i> citation field. "
        "The <b>role</b> column ('user', 'minister', 'admin') controls document scope visibility.",
        styles
    ))

    u_headers = ["Column", "Oracle Type", "Description"]
    u_rows = [
        ["user_id",        "VARCHAR2(36) PK",  "UUID"],
        ["sso_subject_id", "VARCHAR2(255)",     "Microsoft Entra ID subject claim"],
        ["display_name",   "VARCHAR2(255)",     "Full name shown in citation metadata"],
        ["email",          "VARCHAR2(255)",     "Unique email"],
        ["role",           "VARCHAR2(20)",      "'user' | 'minister' | 'admin' — drives scope visibility"],
        ["is_active",      "NUMBER(1,0)",       "Soft-disable flag"],
        ["created_at",     "TIMESTAMP WITH TIME ZONE", "Account creation timestamp"],
    ]
    story.append(make_table(u_headers, u_rows,
        col_widths=[3.8*cm, 3.8*cm, 9.4*cm]))

    story.append(PageBreak())
    return story


def build_ingestion(styles):
    story = []
    story.append(h1("5. Document Ingestion Pipeline", styles))
    story.append(p(
        "The ingestion pipeline converts a raw file upload into searchable vector chunks "
        "stored in Oracle 23ai. The entry point is <b>service.ingest_document()</b>, "
        "called from the <b>POST /rag-assistant/documents</b> endpoint.",
        styles
    ))

    # 5.1 Supported file types
    story.append(h2("5.1 Supported File Types", styles))
    ft_headers = ["MIME Type", "Format", "Extraction Library", "Notes"]
    ft_rows = [
        ["application/pdf", "PDF", "PyMuPDF (fitz)", "Page-by-page text extraction; handles Arabic RTL and mixed layouts"],
        ["application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "DOCX", "python-docx", "Paragraphs + table cells; grouped into ~3000-char pseudo-pages"],
    ]
    story.append(make_table(ft_headers, ft_rows,
        col_widths=[5.5*cm, 1.8*cm, 3.5*cm, 6.2*cm]))
    story.append(note("Any other MIME type raises HTTP 415 Unsupported Media Type before the file is read.", styles))

    # 5.2 PDF extraction
    story.append(sp(8))
    story.append(h2("5.2 PDF Extraction (PyMuPDF)", styles))
    story.append(p(
        "PyMuPDF (<b>fitz</b>) is used over pypdf because it produces superior layout-aware "
        "text for Arabic documents, respects reading order, and correctly handles mixed RTL/LTR text.",
        styles
    ))
    story.append(p(
        "Implementation (in <b>service.ingest_document()</b> and <b>preprocessing/loader.py</b>):",
        styles
    ))
    story.append(bullet(
        "<b>fitz.open(stream=file_bytes, filetype='pdf')</b> — opens from memory, no temp file.",
        styles
    ))
    story.append(bullet(
        "<b>doc.load_page(i).get_text()</b> — extracts plain text for each page.",
        styles
    ))
    story.append(bullet(
        "Raw page texts are collected into a list; noise removal runs over the full list.",
        styles
    ))
    story.append(bullet(
        "Empty pages (after cleaning) are discarded — they contribute no usable content.",
        styles
    ))

    # 5.3 DOCX extraction
    story.append(sp(8))
    story.append(h2("5.3 DOCX Extraction (python-docx)", styles))
    story.append(p(
        "DOCX files have no inherent page structure, so the extractor groups content into "
        "pseudo-pages of approximately 3,000 characters each. Table cell text is appended "
        "to the last pseudo-page.",
        styles
    ))
    story.append(bullet(
        "<b>DocxDocument(io.BytesIO(file_bytes))</b> — opens from memory.",
        styles
    ))
    story.append(bullet(
        "Paragraph texts extracted in document order via <b>docx_doc.paragraphs</b>.",
        styles
    ))
    story.append(bullet(
        "Table cells extracted by iterating <b>docx_doc.tables → rows → cells</b>.",
        styles
    ))
    story.append(bullet(
        "<b>_split_docx_into_pages(paragraphs, table_text, page_size=3000)</b> groups paragraphs "
        "greedily until the character budget is exceeded, then starts a new pseudo-page.",
        styles
    ))

    # 5.4 Noise removal
    story.append(sp(8))
    story.append(h2("5.4 Noise Removal (text_cleaner)", styles))
    story.append(p(
        "PDF documents often contain repeating headers and footers on every page (document title, "
        "confidentiality notice, date, company logo transcription). These add noise to chunks and "
        "degrade embedding quality. The text cleaner detects and strips them.",
        styles
    ))
    story.append(h3("Algorithm — detect_repeating_lines()", styles))
    story.append(bullet(
        "For each page, inspect only the <b>first 3 lines and last 3 lines</b> "
        "(headers live at the top; footers live at the bottom).",
        styles
    ))
    story.append(bullet(
        "Count how many pages each candidate line appears on.",
        styles
    ))
    story.append(bullet(
        "A line is classified as noise if it appears on ≥ 60% of pages (configurable threshold).",
        styles
    ))
    story.append(h3("Algorithm — filter_page_text()", styles))
    story.append(bullet(
        "Remove all lines found in the noise set.",
        styles
    ))
    story.append(bullet(
        "Remove standalone page-number lines matching the regex <b>(page\\s*)?\\d+</b> "
        "(case-insensitive) — e.g. '12', 'Page 12', 'PAGE 12'.",
        styles
    ))

    # 5.5 Arabic normalization
    story.append(sp(8))
    story.append(h2("5.5 Arabic Text Normalization", styles))
    story.append(p(
        "Arabic text in PDFs is often inconsistently encoded: some documents use full diacritics "
        "(tashkeel/harakat), elongation characters (tatweel), and inconsistent hamza forms. "
        "Without normalization, semantically identical words would have different byte sequences "
        "and therefore different embeddings.",
        styles
    ))
    story.append(p(
        "The normalizer lives in <b>chunker._normalize_arabic()</b> and uses the <b>pyarabic</b> library. "
        "Two modes are supported:",
        styles
    ))

    norm_headers = ["Operation", "Applied To", "Pyarabic Function", "Purpose"]
    norm_rows = [
        ["Unicode NFC normalization",       "Stored chunks + queries",   "unicodedata.normalize('NFC')",  "Canonical unicode form"],
        ["Strip tashkeel (diacritics)",     "Stored chunks + queries",   "araby.strip_tashkeel()",        "Remove harakat — they vary across editions"],
        ["Strip tatweel (elongation)",      "Stored chunks + queries",   "araby.strip_tatweel()",         "Remove the elongation character (ـ)"],
        ["Normalize ligatures",             "Stored chunks + queries",   "araby.normalize_ligature()",    "Canonical ligature forms"],
        ["Alef variant collapsing (أ→ا)",   "Queries ONLY",              "Manual replace",                "Broader recall — NOT applied to stored chunks to preserve meaning"],
    ]
    story.append(make_table(norm_headers, norm_rows,
        col_widths=[4.5*cm, 4.0*cm, 4.5*cm, 4.0*cm]))
    story.append(note(
        "Alef collapsing (أ إ آ → ا) is applied only at query time (for_query=True). "
        "Applying it to stored chunks would alter document meaning (e.g. إسلام → اسلام).",
        styles
    ))

    # 5.6 Recursive chunking
    story.append(sp(8))
    story.append(h2("5.6 Recursive Text Chunking Algorithm", styles))
    story.append(p(
        "Implemented in <b>chunker.chunk_pages()</b>. "
        "The chunker operates on a list of page dicts "
        "<b>{filename, page_number, text}</b> and returns a list of chunk dicts "
        "<b>{filename, page_number, chunk_index, header, paragraph_text}</b>.",
        styles
    ))

    story.append(h3("Step 1 — Arabic Normalization", styles))
    story.append(p(
        "Each page's text is passed through <b>_normalize_arabic(text, for_query=False)</b>. "
        "The meaning-preserving operations (diacritics, tatweel, ligatures) are applied; "
        "alef collapsing is NOT applied.",
        styles
    ))

    story.append(h3("Step 2 — Section Header Detection", styles))
    story.append(p(
        "<b>_extract_header()</b> scans each line of the page for section-header patterns: "
        "numbered items (1. / 1- / 1)), ALL CAPS English headers, or Arabic section words "
        "(الفصل, المادة, القسم, البند, أولاً, ثانياً…). "
        "The first matching line is stored as the <b>header</b> metadata field.",
        styles
    ))

    story.append(h3("Step 3 — Semantic Paragraph Splitting", styles))
    story.append(p(
        "<b>_split_into_paragraphs()</b> splits text at double newlines first. "
        "Within each block it then applies language-specific rules:",
        styles
    ))
    story.append(bullet(
        "<b>Arabic blocks:</b> Split on sentence-ending punctuation followed by newline "
        "(. ؟ ! ۔ ،).",
        styles
    ))
    story.append(bullet(
        "<b>English blocks:</b> Split on newline followed by a capital letter or digit "
        "(signals new paragraph).",
        styles
    ))

    story.append(h3("Step 4 — Recursive Splitting", styles))
    story.append(p(
        "<b>_recursive_split(text, separators, chunk_size)</b> uses a separator hierarchy: "
        "<b>['\\n\\n', '\\n', '.', ' ', '']</b>. "
        "If a paragraph fits within <b>chunk_size</b> characters (default 500), it becomes one chunk. "
        "Otherwise the function tries the next separator in the hierarchy recursively. "
        "The base case is hard character splitting at <b>chunk_size</b>.",
        styles
    ))
    story.append(note(
        "chunk_size = 500 characters was chosen because Arabic is token-dense; "
        "500 chars stays safely within Cohere embed-v4.0's 512-token input limit for Arabic text.",
        styles
    ))

    story.append(h3("Step 5 — Word-Boundary-Aware Overlap", styles))
    story.append(p(
        "<b>_apply_overlap(raw_chunks, overlap=150)</b> prepends the tail of the previous chunk "
        "to each subsequent chunk to ensure continuity across chunk boundaries. "
        "Instead of slicing raw characters (which would cut mid-word), the function counts "
        "backwards through the previous chunk's words until the character budget (150) is reached, "
        "then joins those words as the overlap prefix.",
        styles
    ))

    story.append(h3("Step 6 — Header Prepending and Metadata", styles))
    story.append(bullet(
        "The section header (if found) is prepended as text to the <b>first chunk only</b> "
        "(to provide embedding context for the section).",
        styles
    ))
    story.append(bullet(
        "All chunks carry the header in the <b>header</b> metadata field for filtering and display.",
        styles
    ))
    story.append(bullet(
        "Each output chunk carries: <b>filename, page_number, chunk_index, header, paragraph_text</b>.",
        styles
    ))

    # 5.7 chunk overlap
    story.append(sp(8))
    story.append(h2("5.7 Chunk Overlap Strategy", styles))

    params_headers = ["Parameter", "Default", "Env Variable Override", "Notes"]
    params_rows = [
        ["chunk_size",    "500 chars",  "RAG_CHUNK_SIZE",    "Max characters per chunk body"],
        ["chunk_overlap", "150 chars",  "RAG_CHUNK_OVERLAP", "Character budget for overlap tail (snapped to word boundary)"],
        ["top_k",         "5 chunks",   "RAG_TOP_K",         "Final chunks returned to LLM after reranking"],
        ["max_tokens",    "512",        "RAG_MAX_TOKENS",     "Cohere embed-v4.0 token limit reference"],
    ]
    story.append(make_table(params_headers, params_rows,
        col_widths=[3.5*cm, 3.0*cm, 4.5*cm, 6.0*cm]))

    # 5.8 Embeddings
    story.append(sp(8))
    story.append(h2("5.8 Embedding Generation (Cohere embed-v4.0)", styles))
    story.append(p(
        "Implemented in <b>embeddings/embedder.py</b>. "
        "All chunks from a single document are embedded in <b>one batch API call</b> "
        "to minimize latency and API cost.",
        styles
    ))
    story.append(h3("Key implementation details", styles))
    story.append(bullet(
        "<b>Model:</b> <i>embed-v4.0</i> (configurable via COHERE_EMBED_MODEL). "
        "Natively multilingual — replaces the earlier embed-multilingual-v3.0.",
        styles
    ))
    story.append(bullet(
        "<b>Dimensions:</b> 1536 float32 values per embedding.",
        styles
    ))
    story.append(bullet(
        "<b>input_type:</b> <i>'search_document'</i> at ingest time; "
        "<i>'search_query'</i> at query time. This is required by Cohere for correct vector space alignment.",
        styles
    ))
    story.append(bullet(
        "<b>embedding_types=['float']</b> is explicitly passed — required for embed-v4.0 "
        "to return only the float vectors instead of all quantization formats.",
        styles
    ))
    story.append(bullet(
        "Return path: <b>response.embeddings.float_</b> — the typed attribute holding float vectors.",
        styles
    ))
    story.append(bullet(
        "On any API error, the function returns <b>None</b> and the ingestion raises RuntimeError.",
        styles
    ))

    # 5.9 OCI Object Storage
    story.append(sp(8))
    story.append(h2("5.9 OCI Object Storage Upload", styles))
    story.append(p(
        "Raw document bytes are stored in OCI Object Storage before any chunk rows are inserted. "
        "This preserves the original file for download, audit, or re-ingestion.",
        styles
    ))

    oci_headers = ["Scope (UI label)", "DB scope column", "OCI Object Key Pattern", "Visibility"]
    oci_rows = [
        ["public",   "public",   "rag/public/{uuid}/{filename}",                "All authenticated users"],
        ["private",  "personal", "rag/personal/{user_id}/{uuid}/{filename}",    "Uploader only"],
        ["minister", "minister", "rag/minister/{uuid}/{filename}",              "Any user with role='minister' (CEO)"],
    ]
    story.append(make_table(oci_headers, oci_rows,
        col_widths=[3.5*cm, 3.5*cm, 6.5*cm, 3.5*cm]))
    story.append(note(
        "The upload runs inside asyncio.to_thread() — the blocking OCI SDK call is offloaded "
        "from the async event loop. If OCI upload fails, the storage_path is set to the "
        "local object key string and a warning is logged (non-fatal).",
        styles
    ))

    # 5.10 Oracle insert
    story.append(sp(8))
    story.append(h2("5.10 Oracle 23ai Vector Insert", styles))
    story.append(p(
        "After OCI upload, all chunk rows are inserted in a <b>single executemany() call</b>. "
        "Each row tuple is: (chunk_id, original_filename, storage_path, mime_type, file_size_bytes, "
        "scope, uploaded_by, user_id, agent_id, chunk_index, page_number, content, token_count, "
        "embedding, status, error_message).",
        styles
    ))
    story.append(bullet(
        "The <b>embedding</b> column is stored as an <b>array.array('f', embedding_list)</b> — "
        "the oracledb driver recognizes this as a FLOAT32 VECTOR.",
        styles
    ))
    story.append(bullet(
        "The <b>to_vector(embedding)</b> helper in <b>db/pool.py</b> performs this conversion.",
        styles
    ))
    story.append(bullet(
        "<b>token_count</b> is estimated as <b>max(1, len(text) // 4)</b> — a conservative "
        "characters-per-token ratio.",
        styles
    ))
    story.append(bullet(
        "<b>status</b> is set to <i>'ready'</i> immediately on insert (no async embedding job needed).",
        styles
    ))
    story.append(bullet(
        "<b>created_at</b> is set to <b>SYSTIMESTAMP</b> by the INSERT statement.",
        styles
    ))

    story.append(PageBreak())
    return story


def build_vector_db(styles):
    story = []
    story.append(h1("6. Vector Database — Oracle 23ai", styles))
    story.append(p(
        "The project migrated from ChromaDB to <b>Oracle Autonomous Database 23ai</b> native vector support. "
        "The <b>vector_db/chroma_client.py</b> file is a stub kept only to avoid stale import errors; "
        "it contains no operational code. "
        "All vector operations happen directly in <b>rag_pipeline.py</b> via raw SQL.",
        styles
    ))

    story.append(h2("6.1 VECTOR Column Type", styles))
    story.append(p(
        "Oracle 23ai introduces the <b>VECTOR</b> native data type, declared as "
        "<b>VECTOR(dimensions, element_type)</b>. "
        "For this system the column is <b>VECTOR(1536, FLOAT32)</b> — matching exactly the "
        "output of Cohere embed-v4.0.",
        styles
    ))
    story.append(bullet(
        "<b>1536</b> — dimension count matching Cohere embed-v4.0 output.",
        styles
    ))
    story.append(bullet(
        "<b>FLOAT32</b> — 32-bit floating-point elements, balancing precision and storage.",
        styles
    ))
    story.append(bullet(
        "Oracle stores the vector inline in the row's data segment (no separate LOB storage).",
        styles
    ))
    story.append(bullet(
        "Python-side: <b>array.array('f', embedding_list)</b> is the required type for oracledb inserts.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("6.2 HNSW Index", styles))
    story.append(p(
        "The HNSW (Hierarchical Navigable Small World) index is Oracle's approximate nearest-neighbour "
        "implementation. It builds a multi-layer graph in memory where each node is a vector, "
        "and edges connect geometrically close neighbours across layers.",
        styles
    ))

    hnsw_headers = ["Property", "Value", "Meaning"]
    hnsw_rows = [
        ["ORGANIZATION",   "INMEMORY NEIGHBOR GRAPH",    "Graph built and maintained entirely in Oracle's buffer cache"],
        ["DISTANCE",       "COSINE",                     "Similarity metric — cosine distance (1 − cosine_similarity)"],
        ["TARGET ACCURACY","95",                          "Oracle will return results that are at least 95% as accurate as exact scan"],
        ["Index Name",     "idx_kbv_embedding",           "Oracle uses this index automatically for VECTOR_DISTANCE queries"],
    ]
    story.append(make_table(hnsw_headers, hnsw_rows,
        col_widths=[4.0*cm, 5.5*cm, 7.5*cm]))
    story.append(note(
        "If the HNSW index is unavailable or the accuracy target cannot be met, Oracle falls back "
        "to an exact (brute-force) vector scan automatically.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("6.3 Cosine Similarity Search SQL", styles))
    story.append(p(
        "The retrieval query in <b>rag_pipeline.py</b>:",
        styles
    ))
    story.append(p(
        "SELECT kbv.content, kbv.original_filename AS filename,<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;   kbv.page_number, kbv.chunk_index,<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;   u.display_name AS uploaded_by_name,<br/>"
        "&nbsp;&nbsp;&nbsp;&nbsp;   kbv.created_at AS uploaded_at<br/>"
        "FROM knowledge_base_vectors kbv<br/>"
        "LEFT JOIN users u ON u.user_id = kbv.uploaded_by<br/>"
        "WHERE ({scope_sql})<br/>"
        "&nbsp;&nbsp;AND kbv.embedding IS NOT NULL<br/>"
        "ORDER BY VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)<br/>"
        "FETCH FIRST :topk ROWS ONLY",
        styles, style="code"
    ))
    story.append(p(
        "Key points:",
        styles
    ))
    story.append(bullet(
        "<b>VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)</b> — computes the cosine distance "
        "between the stored vector and the query vector. Lower distance = more similar.",
        styles
    ))
    story.append(bullet(
        "<b>:qvec</b> is bound as an <b>array.array('f', query_embedding)</b> via the "
        "<b>to_vector()</b> helper.",
        styles
    ))
    story.append(bullet(
        "<b>FETCH FIRST :topk ROWS ONLY</b> — Oracle's ANSI LIMIT equivalent. "
        "topk = top_k × 3 (expanded candidate pool).",
        styles
    ))
    story.append(bullet(
        "The ORDER BY with FETCH FIRST triggers the HNSW index automatically.",
        styles
    ))
    story.append(bullet(
        "The LEFT JOIN to <b>users</b> fetches the uploader's display name for citation metadata.",
        styles
    ))

    story.append(PageBreak())
    return story


def build_query_pipeline(styles):
    story = []
    story.append(h1("7. Query / Retrieval Pipeline", styles))
    story.append(p(
        "The query pipeline is implemented in <b>rag/rag_pipeline.py::rag_query()</b>. "
        "It takes the user's question, a Cohere async client, an Oracle connection, "
        "and access control parameters, and returns a structured response with answer and citations.",
        styles
    ))

    story.append(h2("7.1 Language Detection", styles))
    story.append(p(
        "<b>_detect_language(text)</b> determines whether the query is Arabic or English "
        "by computing the ratio of Arabic Unicode characters (U+0600–U+06FF) to total alphabetic characters. "
        "If the ratio exceeds 0.4, the query is classified as Arabic.",
        styles
    ))
    story.append(p(
        "This ratio is used to inject a language instruction into the generation prompt: "
        "the LLM is explicitly instructed to respond in the same language as the question, "
        "even if the source documents are in the other language.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.2 Query Normalization", styles))
    story.append(p(
        "Before embedding, the query is passed through "
        "<b>_normalize_arabic(user_query, for_query=True)</b>. "
        "This applies the full normalization stack including <b>alef variant collapsing</b> "
        "(أ إ آ → ا) to maximize recall against stored chunks (which were normalized without alef collapsing).",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.3 Query Embedding", styles))
    story.append(p(
        "<b>get_embedding(co, user_query, input_type='search_query')</b> embeds the normalized query. "
        "The <b>'search_query'</b> input_type is crucial — Cohere trains the embed-v4.0 model "
        "with separate 'search_document' and 'search_query' modes, and mixing them degrades retrieval quality. "
        "On failure, the function returns None and rag_query returns an error response immediately.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.4 Scope-Filtered Candidate Retrieval", styles))
    story.append(p(
        "<b>_build_scope_clause(user_id, user_role)</b> generates the WHERE sub-expression "
        "that limits retrieved chunks to those the calling user is authorized to see:",
        styles
    ))

    scope_headers = ["Condition", "SQL Clause", "Who Qualifies"]
    scope_rows = [
        ["Public documents",    "kbv.scope = 'public'",                              "All authenticated users (always included)"],
        ["Personal documents",  "kbv.scope = 'personal' AND kbv.user_id = :user_id", "Only the document's owner (user_id must match)"],
        ["CEO documents",  "kbv.scope = 'minister'",                            "Only users with JWT role = 'minister'"],
    ]
    story.append(make_table(scope_headers, scope_rows,
        col_widths=[3.5*cm, 6.5*cm, 7.0*cm]))
    story.append(note(
        "The scope clause is built dynamically with named Oracle bind parameters (:user_id, :qvec, :topk) "
        "to prevent SQL injection. The expanded candidate count is top_k × 3 (default: 15 candidates for top_k=5).",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.5 Reranking (Cohere rerank-multilingual-v3.0)", styles))
    story.append(p(
        "After Oracle returns the expanded candidate pool, a cross-encoder reranker scores "
        "each chunk against the query. Implemented in <b>retrieval/reranker.py</b>.",
        styles
    ))
    story.append(h3("Why reranking?", styles))
    story.append(p(
        "Embedding-based retrieval (bi-encoder) is fast but imprecise — it compares "
        "pre-computed vectors without full attention between query and document. "
        "A cross-encoder reranker processes the (query, chunk) pair together with full "
        "attention, producing a much more accurate relevance score, at the cost of being "
        "slower. The two-stage approach (fast ANN retrieval → accurate reranking) "
        "gives the best of both worlds.",
        styles
    ))
    story.append(h3("Model choice", styles))
    story.append(p(
        "<b>rerank-multilingual-v3.0</b> was chosen over <b>rerank-v3.0</b> (English-only) "
        "because the system must handle both Arabic and English documents and queries natively "
        "in a single API call.",
        styles
    ))
    story.append(h3("Implementation details", styles))
    story.append(bullet(
        "<b>co.rerank(model, query, documents=chunks, top_n=top_k, return_documents=False)</b>",
        styles
    ))
    story.append(bullet(
        "<b>return_documents=False</b> — chunks are already held locally; no need to transfer them back.",
        styles
    ))
    story.append(bullet(
        "<b>result.index</b> maps each reranked result back to the original chunks list.",
        styles
    ))
    story.append(bullet(
        "<b>result.relevance_score</b> is attached to each metadata dict for downstream logging.",
        styles
    ))
    story.append(bullet(
        "<b>Graceful fallback:</b> if the rerank API call fails, the function logs a warning and "
        "returns the original embedding-order chunks trimmed to top_k.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.6 Post-Rerank Deduplication", styles))
    story.append(p(
        "After reranking, the result list is deduplicated by <b>(filename, page_number)</b> pairs. "
        "When a document page has been split into multiple overlapping chunks, all chunks from "
        "that page may appear in the candidates. Deduplication ensures each page is cited at most once. "
        "Since the list is already sorted best-first, the <b>first occurrence</b> of each (filename, page_number) "
        "pair is kept (highest relevance score wins).",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.7 Prompt Construction", styles))
    story.append(p(
        "A numbered context block is built from deduplicated chunks in reranked order:",
        styles
    ))
    story.append(p(
        "[1] {filename}, Page {page_number}:<br/>{paragraph_text}<br/><br/>"
        "[2] {filename}, Page {page_number}:<br/>{paragraph_text}<br/>...",
        styles, style="code"
    ))
    story.append(p("The full prompt structure:", styles))
    story.append(bullet(
        "<b>Role instruction:</b> 'You are a strategic consultation agent. Answer strictly based on the following documents.'",
        styles
    ))
    story.append(bullet(
        "<b>Language instruction:</b> Dynamically generated based on _detect_language(). "
        "Forces the LLM to respond in Arabic or English matching the question.",
        styles
    ))
    story.append(bullet(
        "<b>Memory block</b> (optional): Conversation context from Chat Observer summary + last 2 raw turns. "
        "Injected with a '[CONVERSATION CONTEXT — use for continuity only, do not cite]' header.",
        styles
    ))
    story.append(bullet(
        "<b>Citation rules:</b> Explicit instructions listing the maximum valid citation number, "
        "prohibiting out-of-range citations, back-to-back repeats, heading citations, and "
        "unnecessary over-citation.",
        styles
    ))
    story.append(bullet(
        "<b>Documents block:</b> The numbered context text.",
        styles
    ))
    story.append(bullet(
        "<b>Question:</b> The (possibly reformulated) user query.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.8 Answer Generation (Cohere command-a-03-2025)", styles))
    story.append(p(
        "The prompt is sent to <b>co.chat(message=prompt, model='command-a-03-2025')</b>. "
        "The model name is configurable via the <b>COHERE_MODEL</b> environment variable. "
        "On API error, the exception is caught, logged, and returned as an error response.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("7.9 Citation Validation and Renumbering", styles))
    story.append(p(
        "The LLM sometimes produces out-of-range or incorrectly ordered citation numbers. "
        "Two post-processing steps are applied to the raw answer text:",
        styles
    ))
    story.append(h3("Step 1 — Strip Out-of-Range Citations", styles))
    story.append(p(
        "All <b>[N]</b> markers in the answer are extracted with a regex. "
        "Any N outside the range [1 … len(deduplicated)] is removed from the answer text. "
        "A warning is logged listing the invalid numbers.",
        styles
    ))
    story.append(h3("Step 2 — Renumber by First Appearance", styles))
    story.append(p(
        "If the LLM cited sources in order [4][1][2], the answer is rewritten so that "
        "the first-cited source becomes [1], the second becomes [2], etc. "
        "The citations list returned in the response is built in the same first-appearance order, "
        "so citation [N] in the answer text always matches citations[N-1] in the response array.",
        styles
    ))

    story.append(h3("Citation Object Structure", styles))
    cit_headers = ["Field", "Source", "Description"]
    cit_rows = [
        ["filename",          "kbv.original_filename",   "Original filename of the source document"],
        ["page_number",       "kbv.page_number",          "1-based page number within the document"],
        ["chunk_index",       "kbv.chunk_index",          "0-based chunk index within the page"],
        ["paragraph_text",    "kbv.content",              "Full text of the cited chunk"],
        ["uploaded_by_name",  "users.display_name",       "Display name of the user who uploaded the document"],
        ["uploaded_at",       "kbv.created_at",           "Timestamp of document ingestion"],
        ["relevance_score",   "Cohere reranker",          "Float relevance score from rerank-multilingual-v3.0"],
    ]
    story.append(make_table(cit_headers, cit_rows,
        col_widths=[4.0*cm, 4.0*cm, 9.0*cm]))

    story.append(PageBreak())
    return story


def build_memory(styles):
    story = []
    story.append(h1("8. Memory System (Chat Observer)", styles))
    story.append(p(
        "Implemented in <b>rag_assistant/memory.py</b>. "
        "The memory system provides conversation continuity without storing every message in the prompt "
        "(which would grow unboundedly). It uses a combination of a Cohere-compressed structured JSON "
        "summary and the last 2 raw Q&A turns.",
        styles
    ))
    story.append(note(
        "Maximum 2 Cohere API calls per user turn: one for intent classification + query reformulation "
        "(pre-check), and one for answer generation. The Chat Observer runs as a fire-and-forget task "
        "after the response is returned.",
        styles
    ))

    story.append(h2("8.1 Intent Classifier and Query Reformulator", styles))
    story.append(p(
        "<b>classify_and_reformulate(co, user_query, summary, recent_turns)</b> makes a single "
        "Cohere <b>command-a-03-2025</b> call that simultaneously handles three tasks:",
        styles
    ))

    intent_headers = ["Intent Value", "Trigger Condition", "Action Taken"]
    intent_rows = [
        ["chitchat",        "Greeting, farewell, thanks, or non-policy small-talk",
                            "Return LLM-generated conversational reply; skip RAG entirely"],
        ["summary_request", "User asks for a recap of THIS conversation",
                            "Call answer_from_history(); skip vector search"],
        ["follow_up",       "User continues a policy topic already discussed",
                            "Rewrite query to be self-contained; run RAG with reformulated query"],
        ["new_question",    "New policy topic not yet discussed",
                            "Run RAG with original query unchanged"],
    ]
    story.append(make_table(intent_headers, intent_rows,
        col_widths=[3.0*cm, 5.5*cm, 8.5*cm]))

    story.append(sp(6))
    story.append(p(
        "The response is a JSON object: "
        "<b>{intent, reformulated_query, chitchat_response}</b>. "
        "The function strips optional markdown code fences that the LLM may add, "
        "validates that intent is one of the four known values, and "
        "falls back to <i>new_question</i> on any parse or API failure.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("8.2 Chat Observer (Memory Updater)", styles))
    story.append(p(
        "<b>update_memory(co, conn, chat_id, user_id, user_question, assistant_answer, existing_summary)</b> "
        "is called as <b>asyncio.create_task()</b> — it runs concurrently after the response "
        "is already returned to the user and never blocks the response path.",
        styles
    ))
    story.append(p("The Chat Observer sends this prompt to Cohere:", styles))
    story.append(p(
        "Given the existing memory JSON and the new (question, answer) exchange, "
        "update the memory to reflect the new exchange. Return ONLY a JSON object with these keys:",
        styles
    ))
    memory_headers = ["JSON Key", "Type", "Content / Constraint"]
    memory_rows = [
        ["topics",                "list[str]",    "Policy topics discussed — max 8, no duplicates"],
        ["key_facts",             "list[str]",    "Key facts or rules established — max 10 short phrases"],
        ["entities.roles",        "list[str]",    "Roles or people mentioned (e.g. Minister, Director)"],
        ["entities.documents",    "list[str]",    "Document names cited in the conversation"],
        ["conversation_summary",  "str",          "One sentence describing the overall conversation focus"],
        ["last_question",         "str",          "The user's most recent question verbatim"],
    ]
    story.append(make_table(memory_headers, memory_rows,
        col_widths=[4.5*cm, 2.5*cm, 10.0*cm]))
    story.append(note(
        "If the Chat Observer API call fails, a warning is logged and the failure is silently swallowed. "
        "Memory failure never breaks or delays the main answer flow.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("8.3 Memory Injector", styles))
    story.append(p(
        "<b>build_memory_context(summary, recent_turns)</b> assembles a compact memory context block "
        "injected into the RAG generation prompt. The block has a hard cap of <b>2,000 characters</b> "
        "(≈500 tokens) to prevent prompt bloat.",
        styles
    ))
    story.append(p("The block contains:", styles))
    story.append(bullet(
        "Conversation focus (one sentence from summary.conversation_summary)",
        styles
    ))
    story.append(bullet(
        "Topics discussed (up to 6 from summary.topics)",
        styles
    ))
    story.append(bullet(
        "Key facts (up to 6 from summary.key_facts, as bullet points)",
        styles
    ))
    story.append(bullet(
        "Recent exchanges (last 2 raw Q&A pairs, verbatim; assistant answers trimmed to 600 chars)",
        styles
    ))
    story.append(note(
        "If the total context exceeds 2,000 characters, the oldest content is truncated "
        "from the start of the string (most recent content is preserved).",
        styles
    ))

    story.append(sp(8))
    story.append(h2("8.4 Summary-from-History Flow", styles))
    story.append(p(
        "When intent = 'summary_request', <b>answer_from_history(co, conn, chat_id, user_query)</b> "
        "is called. This loads the <b>complete conversation transcript</b> from Oracle, "
        "builds a readable transcript string (assistant answers trimmed to 1,000 chars to keep the prompt lean), "
        "detects the response language from the user's query, "
        "and calls Cohere to produce a structured summary of all topics discussed. "
        "No vector search or document retrieval is performed. Citations are always empty: <b>[]</b>.",
        styles
    ))

    story.append(sp(8))
    story.append(h2("8.5 Oracle Memory Storage", styles))
    story.append(p(
        "The memory JSON summary is stored in the <b>chat_history</b> table using a deterministic row "
        "keyed on <b>message_id = 'mem_{chat_id}'</b>. "
        "An Oracle <b>MERGE</b> statement upserts the row: if the key exists, the content column "
        "is updated; otherwise a new row is inserted with role='memory' and sequence_number=0.",
        styles
    ))
    story.append(p(
        "MERGE INTO chat_history tgt<br/>"
        "USING (SELECT :message_id AS message_id FROM dual) src<br/>"
        "ON (tgt.message_id = src.message_id)<br/>"
        "WHEN MATCHED THEN UPDATE SET content = :content<br/>"
        "WHEN NOT MATCHED THEN INSERT (...) VALUES (...)",
        styles, style="code"
    ))
    story.append(note(
        "No new table is needed. The memory row coexists with the regular user/assistant rows "
        "in chat_history. It is excluded from all user-visible queries by filtering on "
        "role IN ('user', 'assistant').",
        styles
    ))

    story.append(PageBreak())
    return story


def build_scope_control(styles):
    story = []
    story.append(h1("9. Scope and Access Control", styles))
    story.append(p(
        "The RAG system implements a three-tier document visibility model enforced at both "
        "ingest time (what prefix is used in OCI, what value is stored in <b>scope</b>) and "
        "query time (which rows Oracle returns).",
        styles
    ))

    scope_full_headers = ["Scope Name", "scope Column", "OCI Path Prefix", "Access Rule", "Use Case"]
    scope_full_rows = [
        ["public",   "public",   "rag/public/{uuid}/",               "All authenticated users",               "Company policies, shared reports"],
        ["personal", "personal", "rag/personal/{user_id}/{uuid}/",   "Only the uploading user (user_id match)", "Private research, personal notes"],
        ["minister", "minister", "rag/minister/{uuid}/",             "Any JWT role='minister' user",            "Restricted ministerial briefings"],
        ["agent",    "agent",    "(non-RAG path)",                   "Specific agent (agent_id match)",         "My Agents knowledge base — not used by RAG Assistant"],
    ]
    story.append(make_table(scope_full_headers, scope_full_rows,
        col_widths=[2.2*cm, 2.2*cm, 4.5*cm, 5.0*cm, 3.1*cm]))

    story.append(sp(8))
    story.append(h2("Access Control Implementation", styles))
    story.append(p(
        "The scope filter is built by <b>_build_scope_clause(user_id, user_role)</b> in "
        "<b>rag_pipeline.py</b>, which constructs a dynamic WHERE clause using "
        "<b>OR</b>-combined conditions and Oracle named bind parameters. "
        "The same function is reused in <b>service.list_documents()</b> to ensure "
        "the document list API shows exactly the same documents the user can query.",
        styles
    ))
    story.append(bullet(
        "All conditions are combined with OR — a chunk is visible if any of the applicable "
        "conditions match.",
        styles
    ))
    story.append(bullet(
        "Bind parameters prevent SQL injection — user_id, scope values, and topk are "
        "never interpolated directly into SQL strings.",
        styles
    ))
    story.append(bullet(
        "The scope filter is part of the vector search SQL — there is no post-filter step. "
        "Oracle applies the scope constraint before computing vector distances.",
        styles
    ))

    story.append(PageBreak())
    return story


def build_api(styles):
    story = []
    story.append(h1("10. API Endpoints", styles))
    story.append(p(
        "All RAG endpoints are prefixed with <b>/rag-assistant</b> and require "
        "a valid JWT Bearer token (via <b>get_current_user</b> dependency). "
        "The FastAPI routers are registered in <b>backend/main.py</b>.",
        styles
    ))

    # POST /rag-assistant/query
    story.append(h2("10.1 POST /rag-assistant/query", styles))
    story.append(p("<b>File:</b> rag_assistant/router.py", styles))
    story.append(p("Ask a question against the indexed knowledge base.", styles))

    story.append(h3("Request Body (JSON)", styles))
    req_headers = ["Field", "Type", "Required", "Default", "Description"]
    req_rows = [
        ["question", "string", "Yes", "—",    "User's question in Arabic or English"],
        ["top_k",    "int",    "No",  "5",    "Max chunks to retrieve (expanded to top_k×3 before reranking)"],
        ["chat_id",  "string", "No",  "null", "Thread ID; omit on first turn, pass on subsequent turns"],
    ]
    story.append(make_table(req_headers, req_rows, col_widths=[2.5*cm, 2.0*cm, 2.0*cm, 2.0*cm, 8.5*cm]))

    story.append(h3("Response Body (JSON)", styles))
    resp_headers = ["Field", "Type", "Description"]
    resp_rows = [
        ["question",  "string",     "Echo of the original question"],
        ["answer",    "string",     "Generated answer with inline [N] citation markers"],
        ["citations", "array",      "Citation objects in first-appearance order (see §7.9)"],
        ["chat_id",   "string",     "Thread ID — pass this on every subsequent request"],
    ]
    story.append(make_table(resp_headers, resp_rows, col_widths=[2.5*cm, 2.5*cm, 12.0*cm]))

    story.append(h3("Side Effects", styles))
    story.append(bullet("User message inserted into chat_history (role='user').", styles))
    story.append(bullet("Assistant answer inserted into chat_history (role='assistant').", styles))
    story.append(bullet("Chat Observer runs as asyncio.create_task() to update memory JSON.", styles))
    story.append(bullet("First turn sets chat_title = question[:80] in chat_history.", styles))

    story.append(h3("Error Responses", styles))
    err_headers = ["HTTP Status", "Condition"]
    err_rows = [
        ["401 Unauthorized",       "Missing, expired, or invalid JWT Bearer token"],
        ["500 Internal Server Error", "Cohere API error or Oracle vector search failure"],
    ]
    story.append(make_table(err_headers, err_rows, col_widths=[4.0*cm, 13.0*cm]))

    # POST /rag-assistant/documents
    story.append(sp(10))
    story.append(h2("10.2 POST /rag-assistant/documents", styles))
    story.append(p("<b>File:</b> rag_assistant/documents_router.py", styles))
    story.append(p(
        "Upload a PDF or DOCX policy document. Triggers the full ingestion pipeline "
        "(extraction → cleaning → chunking → embedding → OCI upload → Oracle insert).",
        styles
    ))

    story.append(h3("Request (multipart/form-data)", styles))
    upload_headers = ["Field", "Type", "Required", "Description"]
    upload_rows = [
        ["file",  "UploadFile", "Yes", "PDF or DOCX file"],
        ["scope", "string",     "No",  "'public' (default) | 'private' | 'minister'"],
    ]
    story.append(make_table(upload_headers, upload_rows, col_widths=[2.5*cm, 3.0*cm, 2.5*cm, 9.0*cm]))

    story.append(h3("Response Body (JSON, 201 Created)", styles))
    ingest_resp_headers = ["Field", "Type", "Description"]
    ingest_resp_rows = [
        ["filename",       "string", "Original filename"],
        ["chunks_created", "int",    "Number of chunks inserted into Oracle"],
        ["collection",     "string", "Always 'rag_consultation'"],
    ]
    story.append(make_table(ingest_resp_headers, ingest_resp_rows, col_widths=[3.5*cm, 2.5*cm, 11.0*cm]))

    story.append(h3("Error Responses", styles))
    ingest_err_rows = [
        ["401 Unauthorized",          "Missing or invalid JWT"],
        ["415 Unsupported Media Type","File is not PDF or DOCX"],
        ["422 Unprocessable Entity",  "Invalid scope value, no extractable text, zero chunks produced"],
        ["500 Internal Server Error", "Cohere embedding failure or Oracle insert failure"],
    ]
    story.append(make_table(["HTTP Status", "Condition"],
        ingest_err_rows, col_widths=[4.5*cm, 12.5*cm]))

    # GET /rag-assistant/documents
    story.append(sp(10))
    story.append(h2("10.3 GET /rag-assistant/documents", styles))
    story.append(p("<b>File:</b> rag_assistant/documents_router.py", styles))
    story.append(p(
        "List all indexed policy documents visible to the calling user, "
        "along with chunk counts and ingest status. "
        "Uses the same scope filter as the query pipeline.",
        styles
    ))

    story.append(h3("Response Body (JSON array)", styles))
    list_headers = ["Field", "Description"]
    list_rows = [
        ["original_filename", "Original uploaded filename"],
        ["storage_path",      "OCI Object Storage object key"],
        ["scope",             "'public' | 'personal' | 'minister'"],
        ["status",            "'pending' | 'processing' | 'ready' | 'failed'"],
        ["created_at",        "Ingest timestamp"],
        ["chunk_count",       "Number of chunks for this document (computed via COUNT OVER PARTITION)"],
    ]
    story.append(make_table(list_headers, list_rows, col_widths=[4.5*cm, 12.5*cm]))

    story.append(PageBreak())
    return story


def build_auth(styles):
    story = []
    story.append(h1("11. Authentication", styles))
    story.append(p(
        "Implemented in <b>auth/dependencies.py</b>. "
        "All RAG endpoints declare <b>Depends(get_current_user)</b>. "
        "FastAPI automatically extracts and validates the JWT from the HTTP "
        "<b>Authorization: Bearer &lt;token&gt;</b> header.",
        styles
    ))
    story.append(h2("JWT Validation", styles))
    story.append(bullet(
        "<b>Library:</b> python-jose with cryptography backend.",
        styles
    ))
    story.append(bullet(
        "<b>Algorithm:</b> HS256 (configurable via JWT_ALGORITHM env var).",
        styles
    ))
    story.append(bullet(
        "<b>Secret:</b> JWT_SECRET_KEY env var (default: 'dev-secret-change-in-production').",
        styles
    ))
    story.append(bullet(
        "The decoded payload must contain a <b>'sub'</b> claim (user ID). Missing 'sub' → HTTP 401.",
        styles
    ))
    story.append(bullet(
        "The full payload dict (including 'role', 'sub', etc.) is passed to the route handler "
        "as the <b>current_user</b> dict.",
        styles
    ))
    story.append(alert(
        "The default JWT_SECRET_KEY is intentionally insecure. Always set a strong random secret "
        "in production via environment variable.",
        styles
    ))

    story.append(PageBreak())
    return story


def build_pool(styles):
    story = []
    story.append(h1("12. Connection Pool and Database Helpers", styles))
    story.append(p(
        "Implemented in <b>db/pool.py</b>. Uses <b>python-oracledb</b> in <b>thin mode</b> "
        "(no Oracle Instant Client installation required). "
        "The module-level <b>db_pool</b> async pool is created once at FastAPI startup via "
        "<b>init_pool()</b> and closed gracefully at shutdown via <b>close_pool()</b>.",
        styles
    ))

    story.append(h2("Pool Configuration", styles))
    pool_headers = ["Parameter", "Value", "Meaning"]
    pool_rows = [
        ["min",       "2",    "Minimum connections kept open"],
        ["max",       "10",   "Maximum concurrent connections"],
        ["increment", "1",    "Connections added per growth event"],
        ["autocommit","True", "Set per-connection when acquired via get_db()"],
        ["fetch_lobs","False","CLOB/BLOB returned as Python str/bytes directly (no LOB proxy object)"],
    ]
    story.append(make_table(pool_headers, pool_rows, col_widths=[3.0*cm, 2.0*cm, 12.0*cm]))

    story.append(sp(8))
    story.append(h2("Database Helper Functions", styles))
    helpers_headers = ["Function", "Signature", "Returns", "Description"]
    helpers_rows = [
        ["fetchall",    "fetchall(conn, sql, params)",          "list[dict]",       "Execute SELECT → all rows as lowercase-keyed dicts"],
        ["fetchone",    "fetchone(conn, sql, params)",          "dict | None",      "Execute SELECT → first row as dict, or None"],
        ["execute",     "execute(conn, sql, params)",           "int (rowcount)",   "Execute DML (INSERT/UPDATE/DELETE)"],
        ["executemany", "executemany(conn, sql, params_list)",  "int (rowcount)",   "Batch DML — used for chunk inserts"],
        ["to_vector",   "to_vector(embedding: list[float])",    "array.array('f')", "Convert float list to FLOAT32 array for VECTOR bind"],
        ["get_db",      "get_db() → AsyncGenerator",            "Connection",       "FastAPI dependency — yields connection with autocommit=True"],
    ]
    story.append(make_table(helpers_headers, helpers_rows,
        col_widths=[2.8*cm, 5.5*cm, 3.0*cm, 5.7*cm]))

    story.append(note(
        "Column names are lowercased when rows are returned (col[0].lower()) to provide "
        "consistent access patterns regardless of Oracle's default uppercase column names.",
        styles
    ))
    story.append(note(
        "On Windows, python-oracledb async requires SelectorEventLoop. "
        "backend/main.py sets asyncio.WindowsSelectorEventLoopPolicy() at startup.",
        styles
    ))

    story.append(PageBreak())
    return story


def build_config(styles):
    story = []
    story.append(h1("13. Configuration Reference (Environment Variables)", styles))
    story.append(p(
        "All configuration is loaded from a <b>.env</b> file in the project root "
        "via python-dotenv at startup. Environment variables take precedence over "
        ".env file values.",
        styles
    ))

    config_headers = ["Variable", "Required", "Default", "Description"]
    config_rows = [
        # Cohere
        ["COHERE_API_KEY",        "YES", "—",                      "Cohere API key for all LLM, embedding, and rerank calls"],
        ["COHERE_MODEL",          "No",  "command-a-03-2025",      "Chat model for answer generation and intent classification"],
        ["COHERE_EMBED_MODEL",    "No",  "embed-v4.0",             "Embedding model (1536 dims, multilingual)"],
        ["COHERE_RERANK_MODEL",   "No",  "rerank-multilingual-v3.0","Reranking model"],
        ["COHERE_BASE_URL",       "No",  "None",                   "Override Cohere API base URL (e.g. for Azure deployment)"],
        # Oracle
        ["ORACLE_USER",           "YES", "—",                      "Oracle database username"],
        ["ORACLE_PASSWORD",       "YES", "—",                      "Oracle database password"],
        ["ORACLE_DSN",            "YES", "—",                      "TNS alias from wallet tnsnames.ora (e.g. hrsddb_high)"],
        ["ORACLE_WALLET_DIR",     "No",  "None",                   "Absolute path to Oracle Wallet directory"],
        ["ORACLE_WALLET_PASSWORD","No",  "None",                   "Oracle Wallet password"],
        # OCI
        ["OCI_NAMESPACE",         "YES", "—",                      "OCI tenancy object storage namespace"],
        ["OCI_BUCKET_NAME",       "YES", "—",                      "OCI bucket name (e.g. hrsd-ai-documents)"],
        ["OCI_CONFIG_FILE",       "YES", "~/.oci/config",          "Path to OCI CLI config file"],
        # RAG tuning
        ["RAG_CHUNK_SIZE",        "No",  "500",                    "Max characters per chunk (lowered for Arabic token density)"],
        ["RAG_CHUNK_OVERLAP",     "No",  "150",                    "Character budget for word-boundary-snapped overlap"],
        ["RAG_TOP_K",             "No",  "5",                      "Final chunks passed to LLM after reranking"],
        ["RAG_MAX_TOKENS",        "No",  "512",                    "Embed model token limit reference"],
        # Auth
        ["JWT_SECRET_KEY",        "YES", "dev-secret-change-in-production", "HMAC-SHA256 signing key for JWTs"],
        ["JWT_ALGORITHM",         "No",  "HS256",                  "JWT signing algorithm"],
    ]
    story.append(make_table(config_headers, config_rows,
        col_widths=[5.5*cm, 2.0*cm, 4.5*cm, 5.0*cm]))

    story.append(PageBreak())
    return story


def build_walkthrough(styles):
    story = []
    story.append(h1("14. End-to-End Data Flow Walkthrough", styles))
    story.append(p(
        "This section traces a complete user turn from HTTP request to HTTP response, "
        "showing every system component involved.",
        styles
    ))

    story.append(h2("Scenario: User asks 'What are the main goals of Vision 2030?' (first turn)", styles))
    story.append(sp(4))

    steps = [
        ("1. HTTP", "Frontend sends POST /rag-assistant/query with {question: '...', top_k: 5}."),
        ("2. Auth", "get_current_user() extracts JWT, decodes it, validates 'sub' claim. "
                    "Returns {user_id: 'a0000..', role: 'user', ...}."),
        ("3. Chat ID", "body.chat_id is None → router mints a fresh UUID, e.g. '3f7c...'."),
        ("4. Persist User Turn", "INSERT into chat_history: role='user', agent_type='rag', "
                                 "chat_title='What are the main goals of Vision 2030?' (first turn → title set)."),
        ("5. Memory Load", "load_context_for_query(conn, '3f7c...') → summary={empty}, recent_turns=[] "
                           "(no prior turns for this chat_id)."),
        ("6. Intent Pre-check", "classify_and_reformulate() called. chat_id is present even on first turn. "
                                "Returns: {intent: 'new_question', reformulated_query: original, chitchat_response: ''}"),
        ("7. Arabic Normalization", "_normalize_arabic(query, for_query=True) — no Arabic chars → no-op."),
        ("8. Query Embedding", "get_embedding(co, query, 'search_query') → [0.012, -0.043, …] (1536 floats)."),
        ("9. to_vector()", "array.array('f', query_vector) — converts list to FLOAT32 array for Oracle bind."),
        ("10. Oracle VECTOR Search", "VECTOR_DISTANCE query runs with topk=15 (top_k × 3). "
                                     "HNSW index returns 15 most similar public chunks from knowledge_base_vectors. "
                                     "Each row includes content, filename, page_number, chunk_index, "
                                     "uploaded_by_name, uploaded_at."),
        ("11. Metadata Assembly", "15 metadata dicts built from Oracle rows."),
        ("12. Reranking", "co.rerank(model='rerank-multilingual-v3.0', query=..., documents=15_chunks, top_n=5). "
                          "Returns 5 best chunks in relevance order with scores."),
        ("13. Deduplication", "Iterate 5 reranked chunks; keep first occurrence of each (filename, page_number). "
                              "All 5 are from different pages → no deduplication needed."),
        ("14. Prompt Assembly", "context_text = '[1] Arab_vision_2030.pdf, Page 4:\\n...' × 5. "
                                "Language instruction: 'respond in English'. No memory block (first turn). "
                                "Citation rules injected."),
        ("15. LLM Generation", "co.chat(message=prompt, model='command-a-03-2025') → answer text with [1],[3] citations."),
        ("16. Citation Validation", "Found: {1, 3}. Both within range [1..5]. No stripping needed."),
        ("17. Citation Renumbering", "[1] → [1], [3] → [2]. Answer rewritten. Citations returned as "
                                     "[Arab_vision_2030.pdf p.4, Arab_vision_2030.pdf p.9]."),
        ("18. Return Result", "{answer: 'Vision 2030 aims to... [1]...', citations: [...]}."),
        ("19. Persist Assistant Turn", "INSERT into chat_history: role='assistant', content=answer."),
        ("20. Chat Observer", "asyncio.create_task(update_memory(...)) — Cohere compresses turn into JSON. "
                              "MERGE into chat_history: message_id='mem_3f7c...', role='memory', content=JSON."),
        ("21. HTTP Response", "QueryResponse returned: {question, answer, citations, chat_id='3f7c...'}."),
    ]

    for step, desc in steps:
        story.append(p(f"<b>{step}:</b>&nbsp;&nbsp;{desc}", styles))
        story.append(sp(3))

    story.append(PageBreak())
    return story


def build_errors(styles):
    story = []
    story.append(h1("15. Error Handling and Fallback Behaviour", styles))

    error_headers = ["Component", "Error Condition", "Handling"]
    error_rows = [
        ["Embedder (ingest)",        "Cohere API error during batch embed",
                                     "Returns None → service raises RuntimeError → HTTP 500"],
        ["Embedder (query)",         "Cohere API error during query embed",
                                     "Returns None → rag_query returns {answer: 'Error: Unable to generate embedding...', citations: []}"],
        ["Oracle retrieval",         "No rows returned (no matching documents)",
                                     "Returns {answer: 'No relevant documents found...', citations: []}"],
        ["Reranker",                 "Cohere rerank API call fails",
                                     "Warning logged; falls back to original embedding-order chunks trimmed to top_k"],
        ["LLM generation",           "co.chat() raises exception",
                                     "Error caught, logged, {answer: 'Error generating answer: {exc}', citations: []} returned"],
        ["OCI upload",               "OCI put_object fails",
                                     "Warning logged; storage_path set to the local object key; ingestion continues"],
        ["Oracle insert",            "executemany() raises exception",
                                     "Logged as ERROR; service raises RuntimeError → HTTP 500"],
        ["Memory load",              "chat_history SELECT fails",
                                     "Warning logged; empty summary and turns used; RAG proceeds normally"],
        ["Intent pre-check",         "classify_and_reformulate() API or parse fails",
                                     "Warning logged; falls back to {intent: 'new_question', reformulated_query: original}"],
        ["Chat Observer",            "update_memory() fails at any step",
                                     "Warning logged; never raises; never blocks or delays the response"],
        ["JWT validation",           "Token missing, expired, or invalid",
                                     "HTTP 401 Unauthorized with WWW-Authenticate: Bearer header"],
        ["Unsupported MIME type",    "File is not PDF or DOCX",
                                     "HTTP 415 Unsupported Media Type"],
        ["Invalid scope",            "scope not in {public, private, minister}",
                                     "HTTP 422 Unprocessable Entity"],
        ["Empty document",           "No extractable text in file",
                                     "ValueError raised → HTTP 422"],
        ["PDF parse error",          "fitz.open() fails",
                                     "ValueError raised → HTTP 422"],
    ]
    story.append(make_table(error_headers, error_rows,
        col_widths=[3.5*cm, 5.5*cm, 8.0*cm]))

    story.append(PageBreak())
    return story


def build_dependencies(styles):
    story = []
    story.append(h1("16. Python Dependencies", styles))
    story.append(p(
        "All dependencies are declared in <b>requirements.txt</b>. "
        "The following are directly used by the RAG Assistant module.",
        styles
    ))

    dep_headers = ["Package", "Version Pin", "Used For"]
    dep_rows = [
        ["fastapi",            "≥0.115.0",              "HTTP framework, dependency injection, Pydantic models"],
        ["uvicorn[standard]",  "≥0.32.0",               "ASGI server"],
        ["python-multipart",   "≥0.0.12",               "File upload parsing (UploadFile)"],
        ["oracledb",           "≥2.3.0",                "Async Oracle driver (thin mode) for pool, queries, VECTOR bind"],
        ["oci",                "≥2.120.0",              "OCI Object Storage SDK for raw file upload"],
        ["cohere",             "≥5.0.0, <6.0.0",        "Embed-v4.0, command-a-03-2025, rerank-multilingual-v3.0"],
        ["pymupdf",            "≥1.24.0",               "PDF page extraction (import fitz)"],
        ["python-docx",        "≥1.1.0",                "DOCX paragraph and table extraction"],
        ["pyarabic",           "latest",                "Arabic diacritics/ligature normalization"],
        ["python-jose[cryptography]", "≥3.3.0",        "JWT Bearer token decode and validation"],
        ["python-dotenv",      "≥1.0.0",                ".env loading at startup"],
        ["pydantic",           "≥2.9.0",                "Request/response model validation"],
    ]
    story.append(make_table(dep_headers, dep_rows,
        col_widths=[5.0*cm, 3.5*cm, 8.5*cm]))

    story.append(sp(10))
    story.append(h2("Note on Removed Dependency", styles))
    story.append(p(
        "<b>ChromaDB</b> was removed during the migration to Oracle 23ai. "
        "The file <b>vector_db/chroma_client.py</b> is kept as a stub to prevent "
        "import errors in any code that might still reference it, but it contains "
        "only a docstring and performs no operations.",
        styles
    ))

    story.append(sp(12))
    story.append(hr(styles))
    story.append(sp(6))
    story.append(p(
        "<i>Document generated automatically from source code on April 26, 2026.<br/>"
        "For questions, contact the backend engineering team (Engineer 2 — RAG Assistant owner).</i>",
        styles, style="caption"
    ))
    return story


# ─── Main ─────────────────────────────────────────────────────────────────────

def generate():
    output_dir = os.path.dirname(os.path.abspath(__file__))
    out_path   = os.path.join(output_dir, "RAG_System_Pipeline_Technical_Documentation.pdf")

    styles = build_styles()

    # Build the full story
    story = []
    story += build_cover(styles)
    story += build_toc(styles)
    story += build_overview(styles)
    story += build_architecture(styles)
    story += build_module_layout(styles)
    story += build_schema(styles)
    story += build_ingestion(styles)
    story += build_vector_db(styles)
    story += build_query_pipeline(styles)
    story += build_memory(styles)
    story += build_scope_control(styles)
    story += build_api(styles)
    story += build_auth(styles)
    story += build_pool(styles)
    story += build_config(styles)
    story += build_walkthrough(styles)
    story += build_errors(styles)
    story += build_dependencies(styles)

    # Use BaseDocTemplate with two page templates (cover + body)
    doc = BaseDocTemplate(
        out_path,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN + 1.2*cm,
        bottomMargin=MARGIN + 0.8*cm,
        title="RAG System Pipeline — Technical Documentation",
        author="Devoteam AI Executive Office",
    )

    cover_frame = Frame(0, 0, PAGE_W, PAGE_H, leftPadding=MARGIN,
                        rightPadding=MARGIN, topPadding=0, bottomPadding=0)
    body_frame  = Frame(MARGIN, MARGIN + 0.8*cm, PAGE_W - 2*MARGIN,
                        PAGE_H - 2*MARGIN - 1.2*cm - 0.8*cm,
                        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    cover_template = PageTemplate(id="Cover", frames=[cover_frame], onPage=on_cover_page)
    body_template  = PageTemplate(id="Body",  frames=[body_frame],  onPage=on_page)
    doc.addPageTemplates([cover_template, body_template])

    # First page uses Cover template; rest use Body
    from reportlab.platypus import NextPageTemplate
    story.insert(0, NextPageTemplate("Cover"))
    # After the cover PageBreak, switch to Body
    story.insert(len(build_cover(styles)) - 1, NextPageTemplate("Body"))

    doc.build(story)
    print(f"\n✓ PDF generated: {out_path}\n")


if __name__ == "__main__":
    generate()
