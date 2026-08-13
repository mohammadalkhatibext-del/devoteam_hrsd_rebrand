"""
Devoteam AI Executive Office — RAG System Pipeline
Full Technical Documentation Generator (DOCX)

Run:
    python docs/generate_rag_docs_docx.py

Output:
    docs/RAG_System_Pipeline_Technical_Documentation.docx
"""

import os
from docx import Document
from docx.shared import Pt, Cm, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
import copy

# ─── Colour palette ───────────────────────────────────────────────────────────
DVT_POPPY       = RGBColor(0x00, 0x6B, 0x6B)
DVT_POPPY_LIGHT = RGBColor(0xE0, 0xF4, 0xF4)
DVT_DARK       = RGBColor(0x1A, 0x2B, 0x3C)
ACCENT_ORANGE   = RGBColor(0xE0, 0x7B, 0x39)
TABLE_HEADER    = RGBColor(0x1A, 0x4A, 0x6B)
TABLE_ROW_ALT   = RGBColor(0xEE, 0xF4, 0xFA)
CODE_BG         = RGBColor(0xF4, 0xF6, 0xF8)
WHITE           = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY      = RGBColor(0xCC, 0xCC, 0xCC)
MID_GRAY        = RGBColor(0x88, 0x88, 0x88)


# ─── XML helpers ─────────────────────────────────────────────────────────────

def set_cell_bg(cell, rgb: RGBColor):
    """Set table cell background colour via OOXML shading."""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    hex_color = str(rgb)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def set_cell_border(cell, sides=("top", "bottom", "left", "right"),
                    color="CCCCCC", sz="4"):
    """Set cell borders."""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for side in sides:
        border = OxmlElement(f"w:{side}")
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), sz)
        border.set(qn("w:space"), "0")
        border.set(qn("w:color"), color)
        tcBorders.append(border)
    tcPr.append(tcBorders)


def set_para_shading(para, rgb: RGBColor):
    """Set paragraph-level shading (for code blocks)."""
    pPr = para._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    hex_color = str(rgb)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    pPr.append(shd)


def set_para_border(para, color="CCCCCC"):
    """Add a light box border around a paragraph."""
    pPr = para._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    for side in ("top", "bottom", "left", "right"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:space"), "4")
        b.set(qn("w:color"), color)
        pBdr.append(b)
    pPr.append(pBdr)


def set_table_column_widths(table, widths_cm):
    """Set exact column widths in a table."""
    tbl = table._tbl
    tblPr = tbl.find(qn("w:tblPr"))
    if tblPr is None:
        tblPr = OxmlElement("w:tblPr")
        tbl.insert(0, tblPr)
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), "0")
    tblW.set(qn("w:type"), "auto")
    tblPr.append(tblW)

    for i, row in enumerate(table.rows):
        for j, cell in enumerate(row.cells):
            if j < len(widths_cm):
                tc = cell._tc
                tcPr = tc.get_or_add_tcPr()
                tcW = OxmlElement("w:tcW")
                twips = int(widths_cm[j] * 567)  # 1 cm = 567 twips
                tcW.set(qn("w:w"), str(twips))
                tcW.set(qn("w:type"), "dxa")
                tcPr.append(tcW)


# ─── Document style helpers ───────────────────────────────────────────────────

def setup_document() -> Document:
    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin    = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin   = Cm(2.5)
        section.right_margin  = Cm(2.5)

    # Core paragraph styles
    styles = doc.styles

    # Heading 1
    h1 = styles["Heading 1"]
    h1.font.name       = "Calibri"
    h1.font.size       = Pt(16)
    h1.font.bold       = True
    h1.font.color.rgb  = WHITE
    h1.paragraph_format.space_before = Pt(18)
    h1.paragraph_format.space_after  = Pt(10)

    # Heading 2
    h2 = styles["Heading 2"]
    h2.font.name       = "Calibri"
    h2.font.size       = Pt(13)
    h2.font.bold       = True
    h2.font.color.rgb  = DVT_POPPY
    h2.paragraph_format.space_before = Pt(14)
    h2.paragraph_format.space_after  = Pt(6)

    # Heading 3
    h3 = styles["Heading 3"]
    h3.font.name       = "Calibri"
    h3.font.size       = Pt(11)
    h3.font.bold       = True
    h3.font.color.rgb  = DVT_DARK
    h3.paragraph_format.space_before = Pt(10)
    h3.paragraph_format.space_after  = Pt(4)

    # Normal
    normal = styles["Normal"]
    normal.font.name      = "Calibri"
    normal.font.size      = Pt(10)
    normal.font.color.rgb = DVT_DARK
    normal.paragraph_format.space_after = Pt(6)

    return doc


def add_h1(doc, text):
    p = doc.add_heading(text, level=1)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    # Teal background shading for H1
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "006B6B")
    pPr.append(shd)
    # Indentation padding
    pPr2 = p._p.get_or_add_pPr()
    ind = OxmlElement("w:ind")
    ind.set(qn("w:left"), "180")
    pPr2.append(ind)
    return p


def add_h2(doc, text):
    p = doc.add_heading(text, level=2)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    return p


def add_h3(doc, text):
    p = doc.add_heading(text, level=3)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    return p


def add_body(doc, text, bold_parts=None):
    p = doc.add_paragraph(style="Normal")
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    run = p.add_run(text)
    return p


def add_para(doc, text, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    """Add a normal paragraph, supporting **bold** markdown-style markers."""
    p = doc.add_paragraph(style="Normal")
    p.alignment = align
    # Simple bold parser: split on ** pairs
    parts = text.split("**")
    for i, part in enumerate(parts):
        if not part:
            continue
        run = p.add_run(part)
        run.bold = (i % 2 == 1)
        run.font.name = "Calibri"
        run.font.size = Pt(10)
        run.font.color.rgb = DVT_DARK
    return p


def add_bullet(doc, text):
    p = doc.add_paragraph(style="Normal")
    p.paragraph_format.left_indent  = Cm(0.8)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    p.paragraph_format.space_after  = Pt(3)
    # Bullet character
    run = p.add_run("•  ")
    run.font.color.rgb = DVT_POPPY
    run.font.bold = True
    # Content with **bold** support
    parts = text.split("**")
    for i, part in enumerate(parts):
        if not part:
            continue
        run2 = p.add_run(part)
        run2.bold = (i % 2 == 1)
        run2.font.name = "Calibri"
        run2.font.size = Pt(10)
        run2.font.color.rgb = DVT_DARK
    return p


def add_code(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent  = Cm(0.5)
    p.paragraph_format.right_indent = Cm(0.5)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after  = Pt(8)
    run = p.add_run(text)
    run.font.name = "Courier New"
    run.font.size = Pt(8.5)
    run.font.color.rgb = DVT_DARK
    set_para_shading(p, CODE_BG)
    set_para_border(p, "AAAAAA")
    return p


def add_note(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent  = Cm(0.8)
    p.paragraph_format.space_after  = Pt(4)
    run = p.add_run(f"ℹ  {text}")
    run.font.name    = "Calibri"
    run.font.size    = Pt(9)
    run.font.italic  = True
    run.font.color.rgb = MID_GRAY
    return p


def add_alert(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent  = Cm(0.5)
    p.paragraph_format.space_after  = Pt(6)
    set_para_shading(p, RGBColor(0xFF, 0xF8, 0xE1))
    set_para_border(p, "E07B39")
    run = p.add_run(f"⚠  {text}")
    run.font.name  = "Calibri"
    run.font.size  = Pt(9)
    run.font.bold  = True
    run.font.color.rgb = DVT_DARK
    return p


def add_table(doc, headers, rows, col_widths_cm=None):
    """Add a styled table with coloured header row and alternating row shading."""
    n_cols = len(headers)
    n_rows = len(rows)
    table = doc.add_table(rows=1 + n_rows, cols=n_cols)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.style = "Table Grid"

    # Header row
    hdr_row = table.rows[0]
    for j, header in enumerate(headers):
        cell = hdr_row.cells[j]
        set_cell_bg(cell, TABLE_HEADER)
        set_cell_border(cell, color="1A4A6B", sz="6")
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        para = cell.paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run = para.add_run(header)
        run.font.name  = "Calibri"
        run.font.size  = Pt(9)
        run.font.bold  = True
        run.font.color.rgb = WHITE

    # Data rows
    for i, row_data in enumerate(rows):
        row = table.rows[i + 1]
        bg = TABLE_ROW_ALT if i % 2 == 1 else WHITE
        for j, cell_text in enumerate(row_data):
            cell = row.cells[j]
            set_cell_bg(cell, bg)
            set_cell_border(cell, color="CCCCCC", sz="4")
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            para = cell.paragraphs[0]
            para.alignment = WD_ALIGN_PARAGRAPH.LEFT
            # Support **bold** in cell text
            parts = str(cell_text).split("**")
            for k, part in enumerate(parts):
                if not part:
                    continue
                run = para.add_run(part)
                run.bold = (k % 2 == 1)
                run.font.name  = "Calibri"
                run.font.size  = Pt(9)
                run.font.color.rgb = DVT_DARK

    if col_widths_cm:
        set_table_column_widths(table, col_widths_cm)

    doc.add_paragraph()  # spacing after table
    return table


def add_page_break(doc):
    doc.add_page_break()


def add_hr(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after  = Pt(4)
    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "006B6B")
    pBdr.append(bottom)
    pPr.append(pBdr)


# ─── Cover page ───────────────────────────────────────────────────────────────

def build_cover(doc):
    # Full teal cover block
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(60)
    p.paragraph_format.space_after  = Pt(4)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Devoteam AI Executive Office")
    run.font.name  = "Calibri"
    run.font.size  = Pt(14)
    run.font.color.rgb = DVT_POPPY

    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p2.paragraph_format.space_after = Pt(6)
    run2 = p2.add_run("RAG System Pipeline")
    run2.font.name  = "Calibri Light"
    run2.font.size  = Pt(32)
    run2.font.bold  = True
    run2.font.color.rgb = DVT_DARK

    p3 = doc.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p3.paragraph_format.space_after = Pt(6)
    run3 = p3.add_run("Technical Documentation")
    run3.font.name  = "Calibri Light"
    run3.font.size  = Pt(22)
    run3.font.color.rgb = DVT_POPPY

    doc.add_paragraph()
    p4 = doc.add_paragraph()
    p4.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run4 = p4.add_run("Consultation Agent — Full Internal Reference")
    run4.font.name   = "Calibri"
    run4.font.size   = Pt(12)
    run4.font.italic = True
    run4.font.color.rgb = MID_GRAY

    for _ in range(4):
        doc.add_paragraph()

    add_hr(doc)

    meta_items = [
        "Version 3.0  |  April 2026",
        "Branch: develop_v3",
        "Classification: Internal — Technical Team Only",
    ]
    for item in meta_items:
        p_m = doc.add_paragraph()
        p_m.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_m.paragraph_format.space_after = Pt(3)
        run_m = p_m.add_run(item)
        run_m.font.name  = "Calibri"
        run_m.font.size  = Pt(10)
        run_m.font.color.rgb = MID_GRAY

    add_page_break(doc)


# ─── Table of contents (manual) ───────────────────────────────────────────────

def build_toc(doc):
    add_h1(doc, "Table of Contents")

    toc_entries = [
        ("1.",    "System Overview",                           1),
        ("2.",    "Architecture and Technology Stack",         1),
        ("3.",    "Module Layout",                             1),
        ("4.",    "Database Schema",                           1),
        ("  4.1", "knowledge_base_vectors",                   2),
        ("  4.2", "chat_history",                             2),
        ("  4.3", "users",                                    2),
        ("5.",    "Document Ingestion Pipeline",               1),
        ("  5.1", "Supported File Types",                     2),
        ("  5.2", "PDF Extraction (PyMuPDF)",                 2),
        ("  5.3", "DOCX Extraction (python-docx)",            2),
        ("  5.4", "Noise Removal (text_cleaner)",             2),
        ("  5.5", "Arabic Text Normalization",                2),
        ("  5.6", "Recursive Text Chunking Algorithm",        2),
        ("  5.7", "Chunk Overlap Strategy",                   2),
        ("  5.8", "Embedding Generation (Cohere embed-v4.0)",2),
        ("  5.9", "OCI Object Storage Upload",                2),
        ("  5.10","Oracle 23ai Vector Insert",                2),
        ("6.",    "Vector Database — Oracle 23ai",             1),
        ("  6.1", "VECTOR Column Type",                       2),
        ("  6.2", "HNSW Index",                               2),
        ("  6.3", "Cosine Similarity Search",                 2),
        ("7.",    "Query / Retrieval Pipeline",                1),
        ("  7.1", "Language Detection",                       2),
        ("  7.2", "Query Normalization",                      2),
        ("  7.3", "Query Embedding",                          2),
        ("  7.4", "Scope-Filtered Candidate Retrieval",       2),
        ("  7.5", "Reranking (Cohere rerank-multilingual-v3.0)", 2),
        ("  7.6", "Post-Rerank Deduplication",                2),
        ("  7.7", "Prompt Construction",                      2),
        ("  7.8", "Answer Generation (Cohere command-a-03-2025)", 2),
        ("  7.9", "Citation Validation and Renumbering",      2),
        ("8.",    "Memory System (Chat Observer)",             1),
        ("  8.1", "Intent Classifier and Query Reformulator", 2),
        ("  8.2", "Chat Observer (Memory Updater)",           2),
        ("  8.3", "Memory Injector",                          2),
        ("  8.4", "Summary-from-History Flow",                2),
        ("  8.5", "Oracle Memory Storage",                    2),
        ("9.",    "Scope and Access Control",                  1),
        ("10.",   "API Endpoints",                             1),
        ("  10.1","POST /rag-assistant/query",                2),
        ("  10.2","POST /rag-assistant/documents",            2),
        ("  10.3","GET /rag-assistant/documents",             2),
        ("11.",   "Authentication",                            1),
        ("12.",   "Connection Pool and Database Helpers",      1),
        ("13.",   "Configuration Reference (Environment Variables)", 1),
        ("14.",   "End-to-End Data Flow Walkthrough",          1),
        ("15.",   "Error Handling and Fallback Behaviour",     1),
        ("16.",   "Python Dependencies",                       1),
    ]

    for number, title, level in toc_entries:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        if level == 1:
            p.paragraph_format.left_indent = Cm(0)
            run = p.add_run(f"{number}  {title}")
            run.font.name  = "Calibri"
            run.font.size  = Pt(10)
            run.font.bold  = True
            run.font.color.rgb = DVT_POPPY
        else:
            p.paragraph_format.left_indent = Cm(1.0)
            run = p.add_run(f"{number}  {title}")
            run.font.name  = "Calibri"
            run.font.size  = Pt(9.5)
            run.font.color.rgb = DVT_DARK

    add_page_break(doc)


# ─── Sections ─────────────────────────────────────────────────────────────────

def build_overview(doc):
    add_h1(doc, "1. System Overview")
    add_para(doc,
        "The **RAG (Retrieval-Augmented Generation) Assistant** is the AI backbone of the "
        "**Consultation Agent** feature in the Devoteam AI Executive Office platform. "
        "It enables executives, department heads, and authorized staff to ask natural-language "
        "questions against a curated corpus of policy documents — including internal policies, "
        "reports, and any other uploaded PDF or DOCX files — and receive "
        "precise, cited answers grounded exclusively in those documents."
    )
    add_para(doc,
        "The interface and generated answers are English. Uploaded documents may be in other scripts, including Arabic, and are normalised on ingestion "
        "queries natively. The answer language always mirrors the question language. "
        "Role-based document visibility ensures that sensitive CEO-tier or personal documents "
        "are never surfaced to lower-privileged users."
    )

    add_h2(doc, "Core Design Goals")
    add_bullet(doc, "**Grounded answers:** The LLM is strictly instructed to answer only from provided documents.")
    add_bullet(doc, "**Inline citations:** Every factual statement references a numbered source with filename and page number.")
    add_bullet(doc, "**Bilingual support:** Arabic and English, including query normalization for Arabic dialects.")
    add_bullet(doc, "**Role-based access control:** Documents scoped to public, personal, or minister-only visibility.")
    add_bullet(doc, "**Conversation memory:** A Chat Observer compresses multi-turn context into a structured summary.")
    add_bullet(doc, "**High-recall retrieval:** Expanded candidate pool (top_k × 3) fed to a cross-encoder reranker.")
    add_bullet(doc, "**Oracle-native vectors:** No external vector database; Oracle 23ai HNSW index for storage and search.")


def build_architecture(doc):
    add_h1(doc, "2. Architecture and Technology Stack")
    add_para(doc,
        "The RAG Assistant is implemented as an async Python service within the FastAPI backend. "
        "All vector storage, retrieval, and metadata persistence happen inside **Oracle Autonomous Database 23ai**. "
        "Raw document files are stored in **OCI Object Storage**. "
        "All LLM and embedding calls go through the **Cohere API**."
    )
    add_h2(doc, "Technology Stack")
    add_table(doc,
        ["Layer", "Technology", "Version / Model", "Role"],
        [
            ["Web Framework",    "FastAPI + Uvicorn",                "≥0.115.0",                "HTTP API, dependency injection"],
            ["Language Model",   "Cohere command-a-03-2025",         "command-a-03-2025",        "Answer generation from context"],
            ["Embedding Model",  "Cohere embed-v4.0",                "embed-v4.0 (1536 dims)",   "Document and query vectorization"],
            ["Reranker",         "Cohere rerank-multilingual-v3.0",  "rerank-multilingual-v3.0", "Cross-encoder relevance scoring"],
            ["Vector Database",  "Oracle 23ai VECTOR",               "VECTOR(1536, FLOAT32)",    "Chunk storage + HNSW retrieval"],
            ["Object Storage",   "OCI Object Storage",               "OCI SDK ≥2.120.0",         "Raw PDF/DOCX file storage"],
            ["Oracle Driver",    "python-oracledb (thin mode)",      "≥2.3.0",                   "Async Oracle connection pool"],
            ["PDF Extraction",   "PyMuPDF (fitz)",                   "≥1.24.0",                  "Page-by-page text extraction"],
            ["DOCX Extraction",  "python-docx",                      "≥1.1.0",                   "Paragraph and table extraction"],
            ["Arabic NLP",       "pyarabic",                         "latest",                   "Diacritics, hamza, ligature normalization"],
            ["Auth",             "python-jose (JWT HS256)",          "≥3.3.0",                   "Bearer token authentication"],
            ["Config",           "python-dotenv",                    "≥1.0.0",                   ".env loading at startup"],
        ],
        col_widths_cm=[3.5, 4.5, 4.0, 5.0]
    )

    add_h2(doc, "Ingestion Pipeline (Document Upload) — Step by Step")
    steps = [
        "1. User uploads PDF or DOCX via **POST /rag-assistant/documents**.",
        "2. File bytes are passed to **service.ingest_document()**.",
        "3. **PyMuPDF** (PDF) or **python-docx** (DOCX) extracts raw text, page by page.",
        "4. **text_cleaner** detects and strips repeating header/footer lines.",
        "5. **chunker.chunk_pages()** splits text into overlapping chunks (500 chars, 150 overlap).",
        "6. All chunk texts are embedded in a single Cohere **embed-v4.0** batch call.",
        "7. Raw file is uploaded to **OCI Object Storage** under the scope-specific prefix.",
        "8. One row per chunk is inserted into **knowledge_base_vectors** with VECTOR embedding.",
    ]
    for s in steps:
        add_bullet(doc, s)

    add_h2(doc, "Query Pipeline (User Question) — Step by Step")
    steps2 = [
        "1. User sends question via **POST /rag-assistant/query**.",
        "2. Router persists the user message to **chat_history** (agent_type='rag').",
        "3. **service.query()** loads conversation memory (summary + last 2 raw turns) from Oracle.",
        "4. **classify_and_reformulate()** — single Cohere call — classifies intent and optionally rewrites the query.",
        "5. If intent is chitchat or summary_request, RAG is skipped entirely.",
        "6. Otherwise, the query is **Arabic-normalized** and **embedded** with embed-v4.0.",
        "7. Oracle **VECTOR_DISTANCE(embedding, :qvec, COSINE)** retrieves top-(k×3) scope-filtered chunks.",
        "8. **rerank-multilingual-v3.0** reranks candidates to top_k.",
        "9. **Post-rerank deduplication** collapses duplicate (filename, page_number) pairs.",
        "10. A numbered document context block and bilingual instructions are assembled into the prompt.",
        "11. **Cohere command-a-03-2025** generates the answer with inline [N] citation markers.",
        "12. Out-of-range citations are stripped; remaining citations are renumbered by order of first appearance.",
        "13. Router persists the assistant answer and triggers the **Chat Observer** (fire-and-forget).",
        "14. Response is returned to the frontend: {answer, citations[], chat_id}.",
    ]
    for s in steps2:
        add_bullet(doc, s)

    add_page_break(doc)


def build_module_layout(doc):
    add_h1(doc, "3. Module Layout")
    add_para(doc,
        "All RAG Assistant code lives under **backend/rag_assistant/**. "
        "Supporting infrastructure (database pool, auth) lives in **backend/db/** and **backend/auth/**."
    )
    add_code(doc,
        "backend/rag_assistant/\n"
        "    router.py               # POST /rag-assistant/query\n"
        "    documents_router.py     # POST/GET /rag-assistant/documents\n"
        "    service.py              # ingest_document(), query(), list_documents()\n"
        "    config.py               # Tunable params: CHUNK_SIZE, CHUNK_OVERLAP, TOP_K\n"
        "    memory.py               # Chat Observer, Query Reformulator, Memory Injector\n"
        "    embeddings/\n"
        "        embedder.py         # Cohere embed-v4.0 wrapper (batch + single)\n"
        "    preprocessing/\n"
        "        loader.py           # PDF loading + noise-line filtering\n"
        "        chunker.py          # Recursive splitter + Arabic normalizer\n"
        "        text_cleaner.py     # Header/footer detection and removal\n"
        "        page_number_extractor.py  # Visual page number detection\n"
        "    rag/\n"
        "        rag_pipeline.py     # Core retrieval + generation logic\n"
        "    vector_db/\n"
        "        chroma_client.py    # STUB — kept only to avoid import errors\n"
        "    Data/policies/          # Dev-only pre-loaded PDFs\n"
        "\n"
        "backend/db/\n"
        "    pool.py                 # Oracle async pool, fetchall/fetchone/execute helpers\n"
        "\n"
        "backend/auth/\n"
        "    dependencies.py         # JWT Bearer validation (get_current_user)\n"
        "\n"
        "schema_oracle.sql           # Oracle 23ai DDL: knowledge_base_vectors + HNSW index"
    )
    add_page_break(doc)


def build_schema(doc):
    add_h1(doc, "4. Database Schema")
    add_para(doc,
        "The project runs on **Oracle Autonomous Database 23ai**. "
        "The canonical schema is defined in **schema_oracle.sql**. "
        "All tables use VARCHAR2 for IDs (UUID strings), CLOB for long text, "
        "JSON for semi-structured data, and NUMBER(1,0) for booleans (0/1). "
        "Timestamps use TIMESTAMP WITH TIME ZONE with DEFAULT SYSTIMESTAMP."
    )

    add_h2(doc, "4.1 knowledge_base_vectors")
    add_para(doc,
        "This is the **central table** for the RAG system. "
        "Every chunk produced during ingestion gets exactly one row. "
        "The **embedding** column stores the full 1536-dimensional float32 vector. "
        "An HNSW index on this column enables approximate nearest-neighbour search."
    )
    add_table(doc,
        ["Column", "Oracle Type", "Constraint", "Description"],
        [
            ["chunk_id",          "VARCHAR2(36)",              "PRIMARY KEY",              "UUID — unique identifier per chunk"],
            ["original_filename", "VARCHAR2(1000)",            "NOT NULL",                 "Original file name as uploaded"],
            ["storage_path",      "VARCHAR2(1000)",            "NOT NULL",                 "OCI Object Storage object name"],
            ["mime_type",         "VARCHAR2(255)",             "NOT NULL",                 "application/pdf or application/vnd...docx"],
            ["file_size_bytes",   "NUMBER(19,0)",              "NOT NULL",                 "Raw file size in bytes"],
            ["scope",             "VARCHAR2(20)",              "NOT NULL, CHECK",          "'public' | 'personal' | 'minister' | 'agent'"],
            ["uploaded_by",       "VARCHAR2(36)",              "NOT NULL, FK→users",       "user_id of the uploader"],
            ["user_id",           "VARCHAR2(36)",              "NULLABLE, FK→users",       "Owner for personal-scoped documents"],
            ["agent_id",         "VARCHAR2(36)",              "NULLABLE, FK→custom_agents","Agent association (non-RAG use)"],
            ["chunk_index",       "NUMBER(10,0)",              "NOT NULL",                 "Zero-based index within the source page"],
            ["page_number",       "NUMBER(10,0)",              "NULLABLE",                 "1-based page number in the source document"],
            ["content",           "CLOB",                     "NOT NULL",                 "Plain text of the chunk (~500 chars)"],
            ["token_count",       "NUMBER(10,0)",              "NOT NULL",                 "Estimated token count (len(text) // 4)"],
            ["status",            "VARCHAR2(20)",              "DEFAULT 'pending'",        "'pending'|'processing'|'ready'|'failed'"],
            ["error_message",     "CLOB",                     "NULLABLE",                 "Error details if status = 'failed'"],
            ["created_at",        "TIMESTAMP WITH TIME ZONE", "DEFAULT SYSTIMESTAMP",     "Ingest timestamp"],
            ["embedding",         "VECTOR(1536, FLOAT32)",    "NULLABLE",                 "1536-dim float32 Cohere embed-v4.0 vector"],
        ],
        col_widths_cm=[3.8, 3.8, 3.5, 5.9]
    )

    add_h3(doc, "HNSW Vector Index DDL")
    add_code(doc,
        "CREATE VECTOR INDEX IF NOT EXISTS idx_kbv_embedding\n"
        "    ON knowledge_base_vectors (embedding)\n"
        "    ORGANIZATION INMEMORY NEIGHBOR GRAPH\n"
        "    DISTANCE COSINE\n"
        "    WITH TARGET ACCURACY 95;"
    )
    add_note(doc,
        "TARGET ACCURACY 95 means Oracle will tune graph connectivity to return results "
        "that are 95% as accurate as an exact brute-force scan, while being orders of magnitude faster."
    )

    add_h2(doc, "4.2 chat_history")
    add_para(doc,
        "Shared across all four agent types (general, rag, scheduler, agent). "
        "For the RAG Assistant, rows with **agent_type = 'rag'** store the conversation thread. "
        "A special row with **role = 'memory'** and **message_id = 'mem_{chat_id}'** "
        "stores the Chat Observer JSON summary."
    )
    add_table(doc,
        ["Column", "Oracle Type", "Description"],
        [
            ["message_id",       "VARCHAR2(36) PK",      "UUID per message; 'mem_{chat_id}' for memory rows"],
            ["chat_id",          "VARCHAR2(36)",          "Groups all messages in a conversation thread"],
            ["user_id",          "VARCHAR2(36) FK",       "Owner of the conversation"],
            ["agent_type",       "VARCHAR2(20)",          "Always 'rag' for this module"],
            ["agent_id",        "VARCHAR2(36) NULLABLE", "NULL for RAG conversations"],
            ["sequence_number",  "NUMBER(10,0)",          "1-based ordering; 0 for memory rows"],
            ["role",             "VARCHAR2(20)",          "'user' | 'assistant' | 'memory'"],
            ["content",          "CLOB",                  "Message text or JSON summary (memory rows)"],
            ["chat_title",       "VARCHAR2(500)",         "First-turn question truncated to 80 chars"],
            ["cited_sources",    "JSON",                  "Array of citation objects"],
            ["is_deleted",       "NUMBER(1,0)",           "Soft-delete flag"],
            ["trainer_processed","NUMBER(1,0)",           "Always 0 for RAG rows"],
            ["created_at",       "TIMESTAMP WITH TIME ZONE","Row creation timestamp"],
        ],
        col_widths_cm=[4.2, 4.0, 8.8]
    )

    add_h2(doc, "4.3 users")
    add_para(doc,
        "User identity table. The RAG pipeline JOINs this table to resolve the uploader's "
        "**display_name** for the uploaded_by_name citation field. "
        "The **role** column controls document scope visibility."
    )
    add_table(doc,
        ["Column", "Oracle Type", "Description"],
        [
            ["user_id",        "VARCHAR2(36) PK",              "UUID"],
            ["sso_subject_id", "VARCHAR2(255)",                "Microsoft Entra ID subject claim"],
            ["display_name",   "VARCHAR2(255)",                "Full name shown in citation metadata"],
            ["email",          "VARCHAR2(255)",                "Unique email"],
            ["role",           "VARCHAR2(20)",                 "'user' | 'minister' | 'admin' — drives scope visibility"],
            ["is_active",      "NUMBER(1,0)",                  "Soft-disable flag"],
            ["created_at",     "TIMESTAMP WITH TIME ZONE",    "Account creation timestamp"],
        ],
        col_widths_cm=[3.8, 3.8, 9.4]
    )
    add_page_break(doc)


def build_ingestion(doc):
    add_h1(doc, "5. Document Ingestion Pipeline")
    add_para(doc,
        "The ingestion pipeline converts a raw file upload into searchable vector chunks "
        "stored in Oracle 23ai. The entry point is **service.ingest_document()**, "
        "called from the **POST /rag-assistant/documents** endpoint."
    )

    add_h2(doc, "5.1 Supported File Types")
    add_table(doc,
        ["MIME Type", "Format", "Extraction Library", "Notes"],
        [
            ["application/pdf", "PDF", "PyMuPDF (fitz)", "Page-by-page text extraction; handles Arabic RTL and mixed layouts"],
            ["application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "DOCX", "python-docx", "Paragraphs + table cells; grouped into ~3000-char pseudo-pages"],
        ],
        col_widths_cm=[5.5, 1.8, 3.5, 6.2]
    )
    add_note(doc, "Any other MIME type raises HTTP 415 Unsupported Media Type before the file is read.")

    add_h2(doc, "5.2 PDF Extraction (PyMuPDF)")
    add_para(doc,
        "PyMuPDF (**fitz**) is used over pypdf because it produces superior layout-aware "
        "text for Arabic documents, respects reading order, and correctly handles mixed RTL/LTR text."
    )
    add_bullet(doc, "**fitz.open(stream=file_bytes, filetype='pdf')** — opens from memory, no temp file.")
    add_bullet(doc, "**doc.load_page(i).get_text()** — extracts plain text for each page.")
    add_bullet(doc, "Raw page texts are collected into a list; noise removal runs over the full list.")
    add_bullet(doc, "Empty pages (after cleaning) are discarded.")

    add_h2(doc, "5.3 DOCX Extraction (python-docx)")
    add_para(doc,
        "DOCX files have no inherent page structure, so the extractor groups content into "
        "pseudo-pages of approximately 3,000 characters each. Table cell text is appended to the last pseudo-page."
    )
    add_bullet(doc, "**DocxDocument(io.BytesIO(file_bytes))** — opens from memory.")
    add_bullet(doc, "Paragraph texts extracted in document order via **docx_doc.paragraphs**.")
    add_bullet(doc, "Table cells extracted by iterating **docx_doc.tables → rows → cells**.")
    add_bullet(doc, "**_split_docx_into_pages()** groups paragraphs greedily until character budget exceeded.")

    add_h2(doc, "5.4 Noise Removal (text_cleaner)")
    add_para(doc,
        "PDF documents often contain repeating headers and footers. "
        "The text cleaner detects and strips them using a page-frequency algorithm."
    )
    add_h3(doc, "detect_repeating_lines() Algorithm")
    add_bullet(doc, "For each page, inspect only the **first 3 lines and last 3 lines**.")
    add_bullet(doc, "Count how many pages each candidate line appears on.")
    add_bullet(doc, "A line is noise if it appears on ≥ 60% of pages (configurable threshold).")
    add_h3(doc, "filter_page_text() Algorithm")
    add_bullet(doc, "Remove all lines found in the noise set.")
    add_bullet(doc, "Remove standalone page-number lines matching regex **(page\\s*)?\\d+**.")

    add_h2(doc, "5.5 Arabic Text Normalization")
    add_para(doc,
        "Arabic text in PDFs is often inconsistently encoded. "
        "The normalizer lives in **chunker._normalize_arabic()** and uses the **pyarabic** library. "
        "Two modes are supported:"
    )
    add_table(doc,
        ["Operation", "Applied To", "Pyarabic Function", "Purpose"],
        [
            ["Unicode NFC normalization",      "Stored chunks + queries",  "unicodedata.normalize('NFC')", "Canonical unicode form"],
            ["Strip tashkeel (diacritics)",    "Stored chunks + queries",  "araby.strip_tashkeel()",       "Remove harakat — vary across editions"],
            ["Strip tatweel (elongation)",     "Stored chunks + queries",  "araby.strip_tatweel()",        "Remove elongation character (ـ)"],
            ["Normalize ligatures",            "Stored chunks + queries",  "araby.normalize_ligature()",   "Canonical ligature forms"],
            ["Alef variant collapsing (أ→ا)", "Queries ONLY",             "Manual replace",               "Broader recall — NOT applied to stored chunks"],
        ],
        col_widths_cm=[4.5, 4.0, 4.5, 4.0]
    )
    add_note(doc,
        "Alef collapsing is applied only at query time (for_query=True). "
        "Applying it to stored chunks would alter document meaning (e.g. إسلام → اسلام)."
    )

    add_h2(doc, "5.6 Recursive Text Chunking Algorithm")
    add_para(doc,
        "Implemented in **chunker.chunk_pages()**. "
        "Operates on page dicts {filename, page_number, text} and returns chunk dicts "
        "{filename, page_number, chunk_index, header, paragraph_text}."
    )
    add_h3(doc, "Step 1 — Arabic Normalization")
    add_para(doc, "Each page's text is passed through **_normalize_arabic(text, for_query=False)**. Meaning-preserving operations only; alef collapsing NOT applied.")
    add_h3(doc, "Step 2 — Section Header Detection")
    add_para(doc, "**_extract_header()** scans each line for numbered items (1. / 1- / 1)), ALL CAPS English headers, or Arabic section words (الفصل, المادة, القسم, البند, أولاً…).")
    add_h3(doc, "Step 3 — Semantic Paragraph Splitting")
    add_para(doc, "**_split_into_paragraphs()** splits at double newlines first, then:")
    add_bullet(doc, "**Arabic blocks:** Split on sentence-ending punctuation followed by newline (. ؟ ! ۔ ،).")
    add_bullet(doc, "**English blocks:** Split on newline followed by a capital letter or digit.")
    add_h3(doc, "Step 4 — Recursive Splitting")
    add_para(doc, "**_recursive_split()** uses separator hierarchy: ['\\n\\n', '\\n', '.', ' ', '']. Recurses to next separator if chunk exceeds chunk_size. Base case is hard character split.")
    add_note(doc, "chunk_size = 500 characters is chosen because Arabic is token-dense; 500 chars stays safely within Cohere embed-v4.0's 512-token input limit.")
    add_h3(doc, "Step 5 — Word-Boundary-Aware Overlap")
    add_para(doc, "**_apply_overlap()** prepends the tail of the previous chunk (up to 150 chars, snapped to word boundary) to each subsequent chunk.")
    add_h3(doc, "Step 6 — Header Prepending and Metadata")
    add_bullet(doc, "Section header prepended as text to the **first chunk only** (embedding context for the section).")
    add_bullet(doc, "All chunks carry the header in the **header** metadata field.")

    add_h2(doc, "5.7 Chunk Parameters")
    add_table(doc,
        ["Parameter", "Default", "Env Variable", "Notes"],
        [
            ["chunk_size",    "500 chars",  "RAG_CHUNK_SIZE",    "Max characters per chunk body"],
            ["chunk_overlap", "150 chars",  "RAG_CHUNK_OVERLAP", "Character budget for overlap tail"],
            ["top_k",         "5 chunks",   "RAG_TOP_K",         "Final chunks returned to LLM after reranking"],
            ["max_tokens",    "512",        "RAG_MAX_TOKENS",    "Cohere embed-v4.0 token limit reference"],
        ],
        col_widths_cm=[3.5, 3.0, 4.5, 6.0]
    )

    add_h2(doc, "5.8 Embedding Generation (Cohere embed-v4.0)")
    add_para(doc, "Implemented in **embeddings/embedder.py**. All chunks from a single document are embedded in **one batch API call**.")
    add_bullet(doc, "**Model:** embed-v4.0 (configurable via COHERE_EMBED_MODEL). Natively multilingual.")
    add_bullet(doc, "**Dimensions:** 1536 float32 values per embedding.")
    add_bullet(doc, "**input_type:** 'search_document' at ingest; 'search_query' at query time. Required for correct vector space alignment.")
    add_bullet(doc, "**embedding_types=['float']** explicitly passed — required for embed-v4.0 to return only float vectors.")
    add_bullet(doc, "Return path: **response.embeddings.float_** — typed attribute holding float vectors.")
    add_bullet(doc, "On any API error, returns None → ingestion raises RuntimeError → HTTP 500.")

    add_h2(doc, "5.9 OCI Object Storage Upload")
    add_para(doc, "Raw document bytes are stored in OCI Object Storage before any chunk rows are inserted.")
    add_table(doc,
        ["Scope (UI label)", "DB scope column", "OCI Object Key Pattern", "Visibility"],
        [
            ["public",   "public",   "rag/public/{uuid}/{filename}",              "All authenticated users"],
            ["private",  "personal", "rag/personal/{user_id}/{uuid}/{filename}",  "Uploader only"],
            ["minister", "minister", "rag/minister/{uuid}/{filename}",            "Any user with role='minister' (CEO)"],
        ],
        col_widths_cm=[3.5, 3.5, 6.5, 3.5]
    )
    add_note(doc, "The upload runs inside asyncio.to_thread(). If OCI upload fails, storage_path is set to the local object key and a warning is logged (non-fatal).")

    add_h2(doc, "5.10 Oracle 23ai Vector Insert")
    add_para(doc, "After OCI upload, all chunk rows are inserted in a **single executemany() call**.")
    add_bullet(doc, "The **embedding** column is stored as **array.array('f', embedding_list)** — the oracledb driver recognizes this as a FLOAT32 VECTOR.")
    add_bullet(doc, "**to_vector(embedding)** helper in **db/pool.py** performs the conversion.")
    add_bullet(doc, "**token_count** estimated as **max(1, len(text) // 4)**.")
    add_bullet(doc, "**status** set to 'ready' immediately on insert — no async embedding job needed.")
    add_bullet(doc, "**created_at** set to SYSTIMESTAMP by the INSERT statement.")
    add_page_break(doc)


def build_vector_db(doc):
    add_h1(doc, "6. Vector Database — Oracle 23ai")
    add_para(doc,
        "The project migrated from ChromaDB to **Oracle Autonomous Database 23ai** native vector support. "
        "The **vector_db/chroma_client.py** file is a stub kept only to avoid stale import errors. "
        "All vector operations happen directly in **rag_pipeline.py** via raw SQL."
    )

    add_h2(doc, "6.1 VECTOR Column Type")
    add_para(doc,
        "Oracle 23ai's **VECTOR(dimensions, element_type)** native type is declared as "
        "**VECTOR(1536, FLOAT32)** — matching exactly the output of Cohere embed-v4.0."
    )
    add_bullet(doc, "**1536** — dimension count matching Cohere embed-v4.0 output.")
    add_bullet(doc, "**FLOAT32** — 32-bit floating-point elements.")
    add_bullet(doc, "Oracle stores the vector inline in the row's data segment.")
    add_bullet(doc, "Python-side: **array.array('f', embedding_list)** is the required type for oracledb inserts.")

    add_h2(doc, "6.2 HNSW Index")
    add_para(doc,
        "The HNSW (Hierarchical Navigable Small World) index is Oracle's approximate nearest-neighbour "
        "implementation. It builds a multi-layer graph in memory where each node is a vector."
    )
    add_table(doc,
        ["Property", "Value", "Meaning"],
        [
            ["ORGANIZATION",    "INMEMORY NEIGHBOR GRAPH",   "Graph built and maintained entirely in Oracle's buffer cache"],
            ["DISTANCE",        "COSINE",                    "Cosine distance (1 − cosine_similarity)"],
            ["TARGET ACCURACY", "95",                        "Results at least 95% as accurate as exact brute-force scan"],
            ["Index Name",      "idx_kbv_embedding",         "Oracle uses this automatically for VECTOR_DISTANCE queries"],
        ],
        col_widths_cm=[4.0, 5.5, 7.5]
    )

    add_h2(doc, "6.3 Cosine Similarity Search SQL")
    add_code(doc,
        "SELECT kbv.content, kbv.original_filename AS filename,\n"
        "       kbv.page_number, kbv.chunk_index,\n"
        "       u.display_name AS uploaded_by_name,\n"
        "       kbv.created_at AS uploaded_at\n"
        "FROM knowledge_base_vectors kbv\n"
        "LEFT JOIN users u ON u.user_id = kbv.uploaded_by\n"
        "WHERE ({scope_sql})\n"
        "  AND kbv.embedding IS NOT NULL\n"
        "ORDER BY VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)\n"
        "FETCH FIRST :topk ROWS ONLY"
    )
    add_bullet(doc, "**VECTOR_DISTANCE(kbv.embedding, :qvec, COSINE)** — cosine distance; lower = more similar.")
    add_bullet(doc, "**:qvec** bound as **array.array('f', query_embedding)** via **to_vector()**.")
    add_bullet(doc, "**FETCH FIRST :topk ROWS ONLY** — Oracle's ANSI LIMIT equivalent; topk = top_k × 3.")
    add_bullet(doc, "The ORDER BY + FETCH FIRST triggers the HNSW index automatically.")
    add_bullet(doc, "LEFT JOIN to **users** fetches uploader display name for citation metadata.")
    add_page_break(doc)


def build_query_pipeline(doc):
    add_h1(doc, "7. Query / Retrieval Pipeline")
    add_para(doc,
        "Implemented in **rag/rag_pipeline.py::rag_query()**. "
        "Takes the user's question, a Cohere async client, an Oracle connection, "
        "and access control parameters, and returns answer + citations."
    )

    add_h2(doc, "7.1 Language Detection")
    add_para(doc,
        "**_detect_language(text)** computes the ratio of Arabic Unicode characters (U+0600–U+06FF) "
        "to total alphabetic characters. If the ratio exceeds 0.4, the query is classified as Arabic. "
        "This drives the language instruction injected into the generation prompt."
    )

    add_h2(doc, "7.2 Query Normalization")
    add_para(doc,
        "Before embedding, the query is passed through **_normalize_arabic(user_query, for_query=True)**. "
        "This applies the full stack including **alef variant collapsing** (أ إ آ → ا) "
        "to maximize recall against stored chunks."
    )

    add_h2(doc, "7.3 Query Embedding")
    add_para(doc,
        "**get_embedding(co, user_query, input_type='search_query')** embeds the normalized query. "
        "The 'search_query' input_type is crucial — using the wrong type degrades retrieval quality. "
        "On failure, returns None → rag_query returns an error response."
    )

    add_h2(doc, "7.4 Scope-Filtered Candidate Retrieval")
    add_para(doc, "**_build_scope_clause(user_id, user_role)** generates the WHERE sub-expression:")
    add_table(doc,
        ["Condition", "SQL Clause", "Who Qualifies"],
        [
            ["Public documents",   "kbv.scope = 'public'",                              "All authenticated users"],
            ["Personal documents", "kbv.scope = 'personal' AND kbv.user_id = :user_id", "Only the document's owner"],
            ["CEO documents", "kbv.scope = 'minister'",                            "Users with JWT role = 'minister'"],
        ],
        col_widths_cm=[3.5, 6.5, 7.0]
    )
    add_note(doc,
        "All parameters use Oracle named bind variables (:user_id, :qvec, :topk) to prevent SQL injection. "
        "Candidate count is top_k × 3 (default: 15 for top_k=5)."
    )

    add_h2(doc, "7.5 Reranking (Cohere rerank-multilingual-v3.0)")
    add_para(doc,
        "After Oracle returns the expanded candidate pool, a cross-encoder reranker scores "
        "each chunk against the query. Implemented in **retrieval/reranker.py**."
    )
    add_h3(doc, "Why Reranking?")
    add_para(doc,
        "Embedding-based retrieval (bi-encoder) is fast but imprecise — it compares pre-computed vectors "
        "without full attention between query and document. A cross-encoder processes the (query, chunk) "
        "pair together with full attention, producing a much more accurate relevance score. "
        "The two-stage approach gives the best of both worlds."
    )
    add_h3(doc, "Model Choice")
    add_para(doc,
        "**rerank-multilingual-v3.0** was chosen over **rerank-v3.0** (English-only) "
        "because the system must handle both Arabic and English natively in a single call."
    )
    add_h3(doc, "Implementation Details")
    add_bullet(doc, "**co.rerank(model, query, documents=chunks, top_n=top_k, return_documents=False)**")
    add_bullet(doc, "**return_documents=False** — chunks already held locally; no need to transfer back.")
    add_bullet(doc, "**result.index** maps each reranked result back to the original chunks list.")
    add_bullet(doc, "**result.relevance_score** attached to each metadata dict.")
    add_bullet(doc, "**Graceful fallback:** if rerank fails, warning logged and original embedding-order chunks returned.")

    add_h2(doc, "7.6 Post-Rerank Deduplication")
    add_para(doc,
        "The result list is deduplicated by **(filename, page_number)** pairs. "
        "Since the list is already sorted best-first, the **first occurrence** of each pair is kept "
        "(highest relevance score wins)."
    )

    add_h2(doc, "7.7 Prompt Construction")
    add_code(doc,
        "[1] {filename}, Page {page_number}:\n{paragraph_text}\n\n"
        "[2] {filename}, Page {page_number}:\n{paragraph_text}\n..."
    )
    add_para(doc, "Full prompt structure:")
    add_bullet(doc, "**Role instruction:** 'You are a strategic consultation agent. Answer strictly based on the following documents.'")
    add_bullet(doc, "**Language instruction:** Dynamically generated from _detect_language(). Forces Arabic or English response.")
    add_bullet(doc, "**Memory block** (optional): Conversation context with '[CONVERSATION CONTEXT — use for continuity only, do not cite]' header.")
    add_bullet(doc, "**Citation rules:** Explicit instructions with maximum valid citation number, prohibiting out-of-range, back-to-back repeats, heading citations, over-citation.")
    add_bullet(doc, "**Documents block:** The numbered context text.")
    add_bullet(doc, "**Question:** The (possibly reformulated) user query.")

    add_h2(doc, "7.8 Answer Generation (Cohere command-a-03-2025)")
    add_para(doc,
        "Prompt sent to **co.chat(message=prompt, model='command-a-03-2025')**. "
        "Model name configurable via COHERE_MODEL env var. "
        "On API error, exception is caught, logged, and returned as an error response."
    )

    add_h2(doc, "7.9 Citation Validation and Renumbering")
    add_h3(doc, "Step 1 — Strip Out-of-Range Citations")
    add_para(doc,
        "All [N] markers in the answer are extracted with a regex. "
        "Any N outside range [1 … len(deduplicated)] is removed from the answer text. A warning is logged."
    )
    add_h3(doc, "Step 2 — Renumber by First Appearance")
    add_para(doc,
        "If the LLM cited sources in order [4][1][2], the answer is rewritten so the first-cited source "
        "becomes [1], second becomes [2], etc. The citations array is built in the same order."
    )
    add_h3(doc, "Citation Object Fields")
    add_table(doc,
        ["Field", "Source", "Description"],
        [
            ["filename",         "kbv.original_filename",  "Original filename of the source document"],
            ["page_number",      "kbv.page_number",        "1-based page number within the document"],
            ["chunk_index",      "kbv.chunk_index",        "0-based chunk index within the page"],
            ["paragraph_text",   "kbv.content",            "Full text of the cited chunk"],
            ["uploaded_by_name", "users.display_name",     "Display name of the uploader"],
            ["uploaded_at",      "kbv.created_at",         "Timestamp of document ingestion"],
            ["relevance_score",  "Cohere reranker",        "Float relevance score from rerank-multilingual-v3.0"],
        ],
        col_widths_cm=[4.0, 4.0, 9.0]
    )
    add_page_break(doc)


def build_memory(doc):
    add_h1(doc, "8. Memory System (Chat Observer)")
    add_para(doc,
        "Implemented in **rag_assistant/memory.py**. "
        "Provides conversation continuity without storing every message in the prompt. "
        "Uses a Cohere-compressed structured JSON summary plus the last 2 raw Q&A turns."
    )
    add_note(doc,
        "Maximum 2 Cohere API calls per user turn: one for intent classification + query reformulation, "
        "one for answer generation. The Chat Observer runs as fire-and-forget after the response is returned."
    )

    add_h2(doc, "8.1 Intent Classifier and Query Reformulator")
    add_para(doc,
        "**classify_and_reformulate()** makes a single Cohere command-a-03-2025 call that "
        "simultaneously classifies intent and rewrites the query."
    )
    add_table(doc,
        ["Intent Value", "Trigger Condition", "Action Taken"],
        [
            ["chitchat",       "Greeting, farewell, thanks, non-policy small-talk",        "Return LLM-generated reply; skip RAG entirely"],
            ["summary_request","User asks for a recap of THIS conversation",               "Call answer_from_history(); skip vector search"],
            ["follow_up",      "User continues a policy topic already discussed",          "Rewrite query to be self-contained; run RAG"],
            ["new_question",   "New policy topic not yet discussed",                       "Run RAG with original query unchanged"],
        ],
        col_widths_cm=[3.0, 6.0, 8.0]
    )
    add_para(doc,
        "Response: **{intent, reformulated_query, chitchat_response}**. "
        "Strips optional markdown fences. Falls back to 'new_question' on any parse or API failure."
    )

    add_h2(doc, "8.2 Chat Observer (Memory Updater)")
    add_para(doc,
        "**update_memory()** is called as **asyncio.create_task()** — runs concurrently after "
        "the response is already returned. The Observer sends the existing memory JSON and the "
        "new (question, answer) exchange to Cohere, asking it to update the memory."
    )
    add_table(doc,
        ["JSON Key", "Type", "Content / Constraint"],
        [
            ["topics",               "list[str]",  "Policy topics discussed — max 8, no duplicates"],
            ["key_facts",            "list[str]",  "Key facts or rules established — max 10 short phrases"],
            ["entities.roles",       "list[str]",  "Roles or people mentioned"],
            ["entities.documents",   "list[str]",  "Document names cited in the conversation"],
            ["conversation_summary", "str",         "One sentence describing the overall conversation focus"],
            ["last_question",        "str",         "The user's most recent question verbatim"],
        ],
        col_widths_cm=[4.5, 2.5, 10.0]
    )
    add_note(doc, "If Chat Observer fails, warning is logged and failure is silently swallowed. Memory failure never blocks the main answer flow.")

    add_h2(doc, "8.3 Memory Injector")
    add_para(doc,
        "**build_memory_context()** assembles a compact memory context block injected into the RAG prompt. "
        "Hard cap of **2,000 characters** (~500 tokens) to prevent prompt bloat."
    )
    add_bullet(doc, "Conversation focus (one sentence from summary.conversation_summary)")
    add_bullet(doc, "Topics discussed (up to 6 from summary.topics)")
    add_bullet(doc, "Key facts (up to 6 from summary.key_facts, as bullet points)")
    add_bullet(doc, "Recent exchanges (last 2 raw Q&A pairs; assistant answers trimmed to 600 chars)")
    add_note(doc, "If total context exceeds 2,000 chars, oldest content is truncated from the start.")

    add_h2(doc, "8.4 Summary-from-History Flow")
    add_para(doc,
        "When intent = 'summary_request', **answer_from_history()** loads the complete conversation transcript, "
        "builds a readable transcript (assistant answers trimmed to 1,000 chars), detects response language, "
        "and calls Cohere for a structured summary of all topics. No vector search. Citations always []."
    )

    add_h2(doc, "8.5 Oracle Memory Storage")
    add_para(doc,
        "The memory JSON summary is stored in **chat_history** with **message_id = 'mem_{chat_id}'**. "
        "An Oracle **MERGE** statement upserts the row."
    )
    add_code(doc,
        "MERGE INTO chat_history tgt\n"
        "USING (SELECT :message_id AS message_id FROM dual) src\n"
        "ON (tgt.message_id = src.message_id)\n"
        "WHEN MATCHED THEN UPDATE SET content = :content\n"
        "WHEN NOT MATCHED THEN INSERT (...) VALUES (...)"
    )
    add_note(doc,
        "No new table is needed. The memory row coexists with regular user/assistant rows. "
        "It is excluded from user-visible queries by filtering on role IN ('user', 'assistant')."
    )
    add_page_break(doc)


def build_scope_control(doc):
    add_h1(doc, "9. Scope and Access Control")
    add_para(doc,
        "The RAG system implements a three-tier document visibility model enforced at both "
        "ingest time (what value is stored in scope / what OCI prefix is used) and "
        "query time (which rows Oracle returns)."
    )
    add_table(doc,
        ["Scope Name", "scope Column", "OCI Path Prefix", "Access Rule", "Use Case"],
        [
            ["public",   "public",   "rag/public/{uuid}/",              "All authenticated users",              "Company policies, shared reports"],
            ["personal", "personal", "rag/personal/{user_id}/{uuid}/",  "Only the uploading user",              "Private research, personal notes"],
            ["minister", "minister", "rag/minister/{uuid}/",            "Any JWT role='minister' user",         "Restricted ministerial briefings"],
            ["agent",    "agent",    "(non-RAG path)",                  "Specific agent (agent_id match)",      "My Agents knowledge base — not used by RAG"],
        ],
        col_widths_cm=[2.2, 2.2, 4.5, 5.0, 3.1]
    )

    add_h2(doc, "Access Control Implementation")
    add_bullet(doc, "All conditions combined with OR — a chunk is visible if any applicable condition matches.")
    add_bullet(doc, "Bind parameters prevent SQL injection — user_id and scope values never interpolated directly.")
    add_bullet(doc, "Scope filter is part of the vector search SQL — no post-filter step. Oracle applies constraint before computing vector distances.")
    add_bullet(doc, "Same **_build_scope_clause()** function reused in **service.list_documents()** for consistency.")
    add_page_break(doc)


def build_api(doc):
    add_h1(doc, "10. API Endpoints")
    add_para(doc,
        "All RAG endpoints are prefixed with **/rag-assistant** and require a valid JWT Bearer token. "
        "Routers registered in **backend/main.py**."
    )

    add_h2(doc, "10.1 POST /rag-assistant/query")
    add_para(doc, "**File:** rag_assistant/router.py — Ask a question against the indexed knowledge base.")
    add_h3(doc, "Request Body (JSON)")
    add_table(doc,
        ["Field", "Type", "Required", "Default", "Description"],
        [
            ["question", "string", "Yes", "—",    "User's question in Arabic or English"],
            ["top_k",    "int",    "No",  "5",    "Max chunks (expanded to top_k×3 before reranking)"],
            ["chat_id",  "string", "No",  "null", "Thread ID; omit on first turn, pass on subsequent turns"],
        ],
        col_widths_cm=[2.5, 2.0, 2.0, 2.0, 8.5]
    )
    add_h3(doc, "Response Body (JSON)")
    add_table(doc,
        ["Field", "Type", "Description"],
        [
            ["question",  "string",  "Echo of the original question"],
            ["answer",    "string",  "Generated answer with inline [N] citation markers"],
            ["citations", "array",   "Citation objects in first-appearance order (see §7.9)"],
            ["chat_id",   "string",  "Thread ID — pass this on every subsequent request"],
        ],
        col_widths_cm=[2.5, 2.5, 12.0]
    )
    add_h3(doc, "Side Effects")
    add_bullet(doc, "User message inserted into chat_history (role='user').")
    add_bullet(doc, "Assistant answer inserted into chat_history (role='assistant').")
    add_bullet(doc, "Chat Observer runs as asyncio.create_task() to update memory JSON.")
    add_bullet(doc, "First turn sets chat_title = question[:80] in chat_history.")

    add_h2(doc, "10.2 POST /rag-assistant/documents")
    add_para(doc, "**File:** rag_assistant/documents_router.py — Upload a PDF or DOCX policy document.")
    add_h3(doc, "Request (multipart/form-data)")
    add_table(doc,
        ["Field", "Type", "Required", "Description"],
        [
            ["file",  "UploadFile", "Yes", "PDF or DOCX file"],
            ["scope", "string",     "No",  "'public' (default) | 'private' | 'minister'"],
        ],
        col_widths_cm=[2.5, 3.0, 2.5, 9.0]
    )
    add_h3(doc, "Response (201 Created)")
    add_table(doc,
        ["Field", "Type", "Description"],
        [
            ["filename",       "string", "Original filename"],
            ["chunks_created", "int",    "Number of chunks inserted into Oracle"],
            ["collection",     "string", "Always 'rag_consultation'"],
        ],
        col_widths_cm=[3.5, 2.5, 11.0]
    )
    add_h3(doc, "Error Responses")
    add_table(doc,
        ["HTTP Status", "Condition"],
        [
            ["401 Unauthorized",           "Missing or invalid JWT"],
            ["415 Unsupported Media Type", "File is not PDF or DOCX"],
            ["422 Unprocessable Entity",   "Invalid scope, no text, zero chunks produced"],
            ["500 Internal Server Error",  "Cohere embedding or Oracle insert failure"],
        ],
        col_widths_cm=[4.5, 12.5]
    )

    add_h2(doc, "10.3 GET /rag-assistant/documents")
    add_para(doc, "**File:** rag_assistant/documents_router.py — List all indexed documents visible to the calling user.")
    add_table(doc,
        ["Response Field", "Description"],
        [
            ["original_filename", "Original uploaded filename"],
            ["storage_path",      "OCI Object Storage object key"],
            ["scope",             "'public' | 'personal' | 'minister'"],
            ["status",            "'pending' | 'processing' | 'ready' | 'failed'"],
            ["created_at",        "Ingest timestamp"],
            ["chunk_count",       "Number of chunks (computed via COUNT OVER PARTITION)"],
        ],
        col_widths_cm=[4.5, 12.5]
    )
    add_page_break(doc)


def build_auth(doc):
    add_h1(doc, "11. Authentication")
    add_para(doc,
        "Implemented in **auth/dependencies.py**. "
        "All RAG endpoints declare **Depends(get_current_user)**. "
        "FastAPI automatically extracts and validates the JWT from **Authorization: Bearer <token>**."
    )
    add_bullet(doc, "**Library:** python-jose with cryptography backend.")
    add_bullet(doc, "**Algorithm:** HS256 (configurable via JWT_ALGORITHM env var).")
    add_bullet(doc, "**Secret:** JWT_SECRET_KEY env var (default: 'dev-secret-change-in-production').")
    add_bullet(doc, "Decoded payload must contain a **'sub'** claim (user ID). Missing 'sub' → HTTP 401.")
    add_bullet(doc, "Full payload dict (including 'role', 'sub', etc.) passed to route handler as current_user.")
    add_alert(doc,
        "The default JWT_SECRET_KEY is intentionally insecure. Always set a strong random secret in production."
    )
    add_page_break(doc)


def build_pool(doc):
    add_h1(doc, "12. Connection Pool and Database Helpers")
    add_para(doc,
        "Implemented in **db/pool.py**. Uses **python-oracledb** in **thin mode** "
        "(no Oracle Instant Client required). "
        "The module-level **db_pool** async pool is created once at FastAPI startup and closed at shutdown."
    )

    add_h2(doc, "Pool Configuration")
    add_table(doc,
        ["Parameter", "Value", "Meaning"],
        [
            ["min",        "2",    "Minimum connections kept open"],
            ["max",        "10",   "Maximum concurrent connections"],
            ["increment",  "1",    "Connections added per growth event"],
            ["autocommit", "True", "Set per-connection when acquired via get_db()"],
            ["fetch_lobs", "False","CLOB/BLOB returned as Python str/bytes (no LOB proxy)"],
        ],
        col_widths_cm=[3.0, 2.0, 12.0]
    )

    add_h2(doc, "Database Helper Functions")
    add_table(doc,
        ["Function", "Returns", "Description"],
        [
            ["fetchall(conn, sql, params)",         "list[dict]",       "Execute SELECT → all rows as lowercase-keyed dicts"],
            ["fetchone(conn, sql, params)",         "dict | None",      "Execute SELECT → first row as dict, or None"],
            ["execute(conn, sql, params)",          "int (rowcount)",   "Execute DML (INSERT/UPDATE/DELETE)"],
            ["executemany(conn, sql, params_list)", "int (rowcount)",   "Batch DML — used for chunk inserts"],
            ["to_vector(embedding: list[float])",   "array.array('f')", "Convert float list to FLOAT32 array for VECTOR bind"],
            ["get_db() → AsyncGenerator",           "Connection",       "FastAPI dependency — yields connection with autocommit=True"],
        ],
        col_widths_cm=[5.5, 3.0, 8.5]
    )
    add_note(doc, "Column names lowercased (col[0].lower()) for consistent access regardless of Oracle's default uppercase.")
    add_note(doc, "On Windows, python-oracledb async requires SelectorEventLoop. backend/main.py sets WindowsSelectorEventLoopPolicy() at startup.")
    add_page_break(doc)


def build_config(doc):
    add_h1(doc, "13. Configuration Reference (Environment Variables)")
    add_para(doc,
        "All configuration is loaded from a **.env** file in the project root via python-dotenv at startup."
    )
    add_table(doc,
        ["Variable", "Required", "Default", "Description"],
        [
            ["COHERE_API_KEY",          "YES", "—",                          "Cohere API key for all LLM, embedding, and rerank calls"],
            ["COHERE_MODEL",            "No",  "command-a-03-2025",          "Chat model for answer generation and intent classification"],
            ["COHERE_EMBED_MODEL",      "No",  "embed-v4.0",                 "Embedding model (1536 dims, multilingual)"],
            ["COHERE_RERANK_MODEL",     "No",  "rerank-multilingual-v3.0",   "Reranking model"],
            ["COHERE_BASE_URL",         "No",  "None",                       "Override Cohere API base URL (e.g. for Azure deployment)"],
            ["ORACLE_USER",             "YES", "—",                          "Oracle database username"],
            ["ORACLE_PASSWORD",         "YES", "—",                          "Oracle database password"],
            ["ORACLE_DSN",              "YES", "—",                          "TNS alias from wallet tnsnames.ora"],
            ["ORACLE_WALLET_DIR",       "No",  "None",                       "Absolute path to Oracle Wallet directory"],
            ["ORACLE_WALLET_PASSWORD",  "No",  "None",                       "Oracle Wallet password"],
            ["OCI_NAMESPACE",           "YES", "—",                          "OCI tenancy object storage namespace"],
            ["OCI_BUCKET_NAME",         "YES", "—",                          "OCI bucket name (e.g. hrsd-ai-documents)"],
            ["OCI_CONFIG_FILE",         "YES", "~/.oci/config",              "Path to OCI CLI config file"],
            ["RAG_CHUNK_SIZE",          "No",  "500",                        "Max characters per chunk"],
            ["RAG_CHUNK_OVERLAP",       "No",  "150",                        "Character budget for word-boundary overlap"],
            ["RAG_TOP_K",               "No",  "5",                          "Final chunks passed to LLM after reranking"],
            ["RAG_MAX_TOKENS",          "No",  "512",                        "Embed model token limit reference"],
            ["JWT_SECRET_KEY",          "YES", "dev-secret-change-...",      "HMAC-SHA256 signing key for JWTs"],
            ["JWT_ALGORITHM",           "No",  "HS256",                      "JWT signing algorithm"],
        ],
        col_widths_cm=[5.5, 2.0, 4.5, 5.0]
    )
    add_page_break(doc)


def build_walkthrough(doc):
    add_h1(doc, "14. End-to-End Data Flow Walkthrough")
    add_para(doc,
        "A complete trace of a user turn from HTTP request to HTTP response, "
        "showing every system component involved."
    )
    add_h2(doc, "Scenario: 'What are the main goals of Vision 2030?' (first turn)")

    steps = [
        ("1. HTTP",              "Frontend sends POST /rag-assistant/query with {question: '...', top_k: 5}."),
        ("2. Auth",              "get_current_user() extracts JWT, validates 'sub'. Returns {user_id: 'a0000..', role: 'user', ...}."),
        ("3. Chat ID",           "body.chat_id is None → router mints a fresh UUID, e.g. '3f7c...'."),
        ("4. Persist User Turn", "INSERT into chat_history: role='user', agent_type='rag', chat_title='What are the main goals...' (first turn)."),
        ("5. Memory Load",       "load_context_for_query(conn, '3f7c...') → summary={empty}, recent_turns=[] (first turn)."),
        ("6. Intent Pre-check",  "classify_and_reformulate() called. Returns: {intent: 'new_question', reformulated_query: original}."),
        ("7. Query Normalization","_normalize_arabic(query, for_query=True) — no Arabic chars → no-op."),
        ("8. Query Embedding",   "get_embedding(co, query, 'search_query') → [0.012, -0.043, …] (1536 floats)."),
        ("9. to_vector()",       "array.array('f', query_vector) — converts list to FLOAT32 array for Oracle bind."),
        ("10. Oracle VECTOR Search","VECTOR_DISTANCE query runs with topk=15. HNSW index returns 15 most similar public chunks. "
                                    "Each row includes content, filename, page_number, chunk_index, uploaded_by_name, uploaded_at."),
        ("11. Metadata Assembly","15 metadata dicts built from Oracle rows."),
        ("12. Reranking",        "co.rerank(model='rerank-multilingual-v3.0', top_n=5). Returns 5 best chunks in relevance order with scores."),
        ("13. Deduplication",    "Iterate 5 reranked chunks; keep first occurrence of each (filename, page_number)."),
        ("14. Prompt Assembly",  "context_text = '[1] Arab_vision_2030.pdf, Page 4:\\n...' × 5. Language instruction: 'respond in English'. Citation rules injected."),
        ("15. LLM Generation",   "co.chat(message=prompt, model='command-a-03-2025') → answer with [1],[3] citations."),
        ("16. Citation Validation","Found: {1, 3}. Both within range [1..5]. No stripping needed."),
        ("17. Citation Renumbering","[1]→[1], [3]→[2]. Answer rewritten. Citations returned as [Arab_vision_2030.pdf p.4, p.9]."),
        ("18. Return Result",    "{answer: 'Vision 2030 aims to... [1]...', citations: [...]}."),
        ("19. Persist Assistant","INSERT into chat_history: role='assistant', content=answer."),
        ("20. Chat Observer",    "asyncio.create_task(update_memory(...)). Cohere compresses turn into JSON. MERGE into chat_history as memory row."),
        ("21. HTTP Response",    "QueryResponse returned: {question, answer, citations, chat_id='3f7c...'}."),
    ]
    for step, desc in steps:
        p = doc.add_paragraph(style="Normal")
        p.paragraph_format.space_after = Pt(4)
        run_step = p.add_run(f"{step}:  ")
        run_step.font.bold = True
        run_step.font.color.rgb = DVT_POPPY
        run_desc = p.add_run(desc)
        run_desc.font.color.rgb = DVT_DARK

    add_page_break(doc)


def build_errors(doc):
    add_h1(doc, "15. Error Handling and Fallback Behaviour")
    add_table(doc,
        ["Component", "Error Condition", "Handling"],
        [
            ["Embedder (ingest)",        "Cohere API error during batch embed",          "Returns None → service raises RuntimeError → HTTP 500"],
            ["Embedder (query)",         "Cohere API error during query embed",          "Returns None → {answer: 'Error: Unable to generate embedding...', citations: []}"],
            ["Oracle retrieval",         "No rows returned",                             "Returns {answer: 'No relevant documents found...', citations: []}"],
            ["Reranker",                 "Cohere rerank API call fails",                 "Warning logged; falls back to original embedding-order chunks trimmed to top_k"],
            ["LLM generation",           "co.chat() raises exception",                  "Error caught, logged, {answer: 'Error generating answer: {exc}', citations: []}"],
            ["OCI upload",               "OCI put_object fails",                        "Warning logged; storage_path set to local key; ingestion continues"],
            ["Oracle insert",            "executemany() raises exception",              "Logged as ERROR; RuntimeError raised → HTTP 500"],
            ["Memory load",              "chat_history SELECT fails",                   "Warning logged; empty summary and turns used; RAG proceeds normally"],
            ["Intent pre-check",         "classify_and_reformulate() fails",            "Falls back to {intent: 'new_question', reformulated_query: original}"],
            ["Chat Observer",            "update_memory() fails",                       "Warning logged; never raises; never blocks the response"],
            ["JWT validation",           "Token missing, expired, or invalid",          "HTTP 401 Unauthorized with WWW-Authenticate: Bearer header"],
            ["Unsupported MIME type",    "File is not PDF or DOCX",                     "HTTP 415 Unsupported Media Type"],
            ["Invalid scope",            "scope not in {public, private, minister}",   "HTTP 422 Unprocessable Entity"],
            ["Empty document",           "No extractable text",                         "ValueError → HTTP 422"],
            ["PDF parse error",          "fitz.open() fails",                           "ValueError → HTTP 422"],
        ],
        col_widths_cm=[3.5, 5.5, 8.0]
    )
    add_page_break(doc)


def build_dependencies(doc):
    add_h1(doc, "16. Python Dependencies")
    add_para(doc, "All dependencies are declared in **requirements.txt**. The following are directly used by the RAG Assistant module.")
    add_table(doc,
        ["Package", "Version Pin", "Used For"],
        [
            ["fastapi",                    "≥0.115.0",         "HTTP framework, dependency injection, Pydantic models"],
            ["uvicorn[standard]",          "≥0.32.0",          "ASGI server"],
            ["python-multipart",           "≥0.0.12",          "File upload parsing (UploadFile)"],
            ["oracledb",                   "≥2.3.0",           "Async Oracle driver (thin mode) for pool, queries, VECTOR bind"],
            ["oci",                        "≥2.120.0",         "OCI Object Storage SDK for raw file upload"],
            ["cohere",                     "≥5.0.0, <6.0.0",  "embed-v4.0, command-a-03-2025, rerank-multilingual-v3.0"],
            ["pymupdf",                    "≥1.24.0",          "PDF page extraction (import fitz)"],
            ["python-docx",                "≥1.1.0",           "DOCX paragraph and table extraction"],
            ["pyarabic",                   "latest",           "Arabic diacritics/ligature normalization"],
            ["python-jose[cryptography]",  "≥3.3.0",           "JWT Bearer token decode and validation"],
            ["python-dotenv",              "≥1.0.0",           ".env loading at startup"],
            ["pydantic",                   "≥2.9.0",           "Request/response model validation"],
        ],
        col_widths_cm=[5.0, 3.5, 8.5]
    )

    add_h2(doc, "Note on Removed Dependency")
    add_para(doc,
        "**ChromaDB** was removed during the migration to Oracle 23ai. "
        "The file **vector_db/chroma_client.py** is kept as a stub to prevent import errors, "
        "but contains only a docstring and performs no operations."
    )

    doc.add_paragraph()
    add_hr(doc)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(
        "Document generated automatically from source code on April 26, 2026.\n"
        "For questions, contact the backend engineering team (Engineer 2 — RAG Assistant owner)."
    )
    run.font.name   = "Calibri"
    run.font.size   = Pt(9)
    run.font.italic = True
    run.font.color.rgb = MID_GRAY


# ─── Main ─────────────────────────────────────────────────────────────────────

def generate():
    output_dir = os.path.dirname(os.path.abspath(__file__))
    out_path   = os.path.join(output_dir, "RAG_System_Pipeline_Technical_Documentation.docx")

    doc = setup_document()

    build_cover(doc)
    build_toc(doc)
    build_overview(doc)
    build_architecture(doc)
    build_module_layout(doc)
    build_schema(doc)
    build_ingestion(doc)
    build_vector_db(doc)
    build_query_pipeline(doc)
    build_memory(doc)
    build_scope_control(doc)
    build_api(doc)
    build_auth(doc)
    build_pool(doc)
    build_config(doc)
    build_walkthrough(doc)
    build_errors(doc)
    build_dependencies(doc)

    doc.save(out_path)
    print(f"\n✓ DOCX generated: {out_path}\n")


if __name__ == "__main__":
    generate()
