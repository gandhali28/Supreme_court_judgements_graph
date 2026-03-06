"""
SC Judgements Graph – NEW SMART FLOW.

One structured aggregate -> single 70B call (or two-stage if >50k tokens) -> doc JSON
-> convert to graph: { nodes, edges } for plotting. Parallel segmentation. No truncation.

Usage:
  Set GROQ_API_KEY, then:
  python SC_judgements_graph.py --pdf "path/to/file_EN.pdf" --out "path/to/graph.json" --case-id 2024_1_87_113
  Optional: --metadata "path/to/metadata.json"
"""

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

import fitz
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PDF_PATH = SCRIPT_DIR / "2024_1_87_113_EN.pdf"
DEFAULT_OUTPUT_PATH = SCRIPT_DIR / "2024_1_87_113_graph.json"
CASE_ID = "2024_1_87_113"

CHUNK_SIZE = 5
CHUNK_OVERLAP = 1
HEADNOTES_MARKER = "Headnotes"

SEGMENT_MODEL = "llama-3.1-8b-instant"
SUMMARIZE_MODEL = "llama-3.3-70b-versatile"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
SEGMENT_DELAY_SECONDS = 0.2
SUMMARIZE_DELAY_SECONDS = 0.5
MAX_RETRIES = 3
MAX_PARALLEL_CHUNKS = 4
TOKEN_THRESHOLD_TWO_STAGE = 50_000
CHARS_PER_TOKEN_ESTIMATE = 4

# Default metadata directory inside project (c:\Supreme_court_react_project\METADATA_DIR)
METADATA_DIR: Path | None = SCRIPT_DIR / "METADATA_DIR"

CATEGORIES = [
    "CASE_FACTS", "CASE_ISSUE",
    "PROCEDURAL_HISTORY_LOWER_COURT", "PROCEDURAL_HISTORY_HIGH_COURT",
    "APPELLANT_ARGUMENT", "RESPONDENT_ARGUMENT",
    "COURT_ANALYSIS_BY_SC", "PRECEDENT_REFERRED", "STATUTORY_PROVISION",
    "FINAL_JUDGEMENT", "RELIEF_GRANTED", "DIRECTION_OR_ORDER",
    "HEADNOTE_CONTENT", "OTHER",
]

LABEL_ALIASES = {
    "FINAL_JUDGMENT": "FINAL_JUDGEMENT",
    "FINAL JUDGMENT": "FINAL_JUDGEMENT",
    "FINAL JUDGEMENT": "FINAL_JUDGEMENT",
}

# Doc JSON keys from master summarizer (updated NEW SMART FLOW)
SUMMARIZER_KEYS = [
    "case_facts", "case_issues",
    "procedural_history_lower_court", "procedural_history_high_court",
    "appellant_arguments", "respondent_arguments",
    "applicable_law", "supreme_court_analysis", "final_decision",
]

GRAPH_EDGES = [
    {"source": "case_overview", "target": "case_context"},
    {"source": "case_context", "target": "litigation"},
    {"source": "case_context", "target": "case_facts"},
    {"source": "case_context", "target": "case_issue"},
    {"source": "litigation", "target": "dispute"},
    {"source": "dispute", "target": "applicable_law"},
    {"source": "applicable_law", "target": "court_outcome"},
    {"source": "litigation", "target": "litigation_lower"},
    {"source": "litigation", "target": "litigation_high"},
    {"source": "dispute", "target": "dispute_app"},
    {"source": "dispute", "target": "dispute_resp"},
]


# -----------------------------------------------------------------------------
# Case Overview from metadata
# -----------------------------------------------------------------------------
def _strip_html_from_metadata(text: str) -> str:
    """Remove HTML tags and tag fragments (e.g. strong>, span>) from metadata text."""
    if not text or not isinstance(text, str):
        return ""
    s = text.strip()
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\b[a-zA-Z]+>", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_metadata_from_html(raw_html: str) -> dict[str, str]:
    out = {
        "title_short": "", "petitioner": "", "respondent": "", "neutral_citation": "",
        "judges": "", "legal_issue": "", "decision_date": "", "case_no": "", "disposal_nature": "",
    }
    if not raw_html:
        return out
    m = re.search(r"<strong[^>]*>\s*([^<]+(?:<[^>]+>[^<]*)*?)</strong>", raw_html)
    if m:
        title = re.sub(r"<[^>]+>", " ", m.group(1)).strip()
        title = _strip_html_from_metadata(title)
        out["title_short"] = re.sub(r"\s+", " ", title)[:200]
    if " versus " in raw_html:
        vs = re.search(r"([^<]+)\s*<span[^>]*>\s*versus\s*</span>\s*([^<\-]+)", raw_html)
        if vs:
            out["petitioner"] = _strip_html_from_metadata(vs.group(1))
            out["respondent"] = _strip_html_from_metadata(vs.group(2))
    for pattern, key in [
        (r"Decision Date\s*:\s*</span>\s*<font[^>]*>\s*([^<]+)", "decision_date"),
        (r"Case No\s*:\s*</span>\s*<font[^>]*>\s*([^<]+)", "case_no"),
        (r"Disposal Nature\s*:\s*</span>\s*<font[^>]*>\s*([^<]+)", "disposal_nature"),
        (r"Bench\s*:\s*</span>\s*<font[^>]*>\s*([^<]+)", "judges"),
        (r"Coram\s*:\s*([^<]+)(?:<br>|<sup)", "judges"),
        (r"(\d{4}\s*INSC\s*\d+)", "neutral_citation"),
    ]:
        m = re.search(pattern, raw_html, re.I) if key == "neutral_citation" else re.search(pattern, raw_html)
        if m:
            val = _strip_html_from_metadata(m.group(1))
            if key == "judges" and not val and out.get("judges"):
                continue
            out[key] = val or out.get(key, "")
    m = re.search(r"Issue for Consideration\s+([^<]+(?:<br>)?)", raw_html)
    if m:
        issue = _strip_html_from_metadata(re.sub(r"<[^>]+>", " ", m.group(1)))
        out["legal_issue"] = issue[:300] + "..." if len(issue) > 300 else issue
    return out


def load_case_overview(metadata_path: Path | None, case_id: str) -> list[str]:
    if metadata_path is None or not metadata_path.is_file():
        return []
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        raw_html = data.get("raw_html", "") or ""
        parsed = parse_metadata_from_html(raw_html)
        if data.get("nc_display") and not parsed.get("neutral_citation"):
            parsed["neutral_citation"] = _strip_html_from_metadata(str(data["nc_display"]))
        points = []
        if parsed.get("title_short"):
            points.append(parsed["title_short"])
        for label, key in [
            ("Petitioner", "petitioner"), ("Respondent", "respondent"),
            ("Neutral Citation", "neutral_citation"), ("Judges", "judges"),
            ("Legal Issue", "legal_issue"), ("Decision Date", "decision_date"),
            ("Case No", "case_no"), ("Disposal Nature", "disposal_nature"),
        ]:
            if parsed.get(key):
                points.append(f"{label}: {parsed[key]}")
        return points
    except (json.JSONDecodeError, OSError, KeyError):
        return []


# -----------------------------------------------------------------------------
# PDF and chunking
# -----------------------------------------------------------------------------
def extract_blocks(pdf_path: Path) -> list[str]:
    doc = fitz.open(pdf_path)
    blocks_list = []
    for page in doc:
        for b in page.get_text("blocks"):
            x0, y0, x1, y1, text, block_no, block_type = b
            if block_type == 0:
                blocks_list.append(text.strip())
    doc.close()
    return blocks_list


def create_chunks(paragraphs: list[str], chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[dict]:
    if not paragraphs:
        return []
    chunks, step = [], max(1, chunk_size - overlap)
    for i in range(0, len(paragraphs), step):
        end = min(i + chunk_size, len(paragraphs))
        chunks.append({"text": "\n\n".join(paragraphs[i:end]), "start_idx": i, "end_idx": end})
    return chunks


def create_chunks_with_headnotes(
    paragraphs: list[str],
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    headnotes_marker: str = HEADNOTES_MARKER,
) -> list[dict]:
    if not paragraphs:
        return []
    headnotes_idx = next((i for i, b in enumerate(paragraphs) if headnotes_marker in (b or "")), None)
    if headnotes_idx is not None and headnotes_idx > 0:
        pre = "\n\n".join(paragraphs[:headnotes_idx])
        chunks = [{"text": pre, "start_idx": 0, "end_idx": headnotes_idx}]
        rest = paragraphs[headnotes_idx:]
        step = max(1, chunk_size - overlap)
        for j in range(0, len(rest), step):
            end_j = min(j + chunk_size, len(rest))
            chunks.append({
                "text": "\n\n".join(rest[j:end_j]),
                "start_idx": headnotes_idx + j,
                "end_idx": headnotes_idx + end_j,
            })
        return chunks
    return create_chunks(paragraphs, chunk_size=chunk_size, overlap=overlap)


# -----------------------------------------------------------------------------
# Segment extraction (8B) – same as llama_extract_judgement
# -----------------------------------------------------------------------------
def normalize_label(raw: str) -> str:
    s = (raw or "").strip().upper()
    s = re.sub(r"\s+", "_", s)
    return s if s in CATEGORIES else LABEL_ALIASES.get(s, "OTHER")


def extract_segments_from_chunk(
    client: OpenAI,
    chunk_text: str,
    model: str = SEGMENT_MODEL,
    delay_seconds: float = SEGMENT_DELAY_SECONDS,
    max_retries: int = MAX_RETRIES,
) -> list[dict]:
    categories_list = "\n".join(CATEGORIES)
    system_prompt = """You are an Indian Supreme Court judgment analyzer. Output only valid JSON array. Each item must contain: { "category": "", "text": "" }"""
    user_prompt = f"""Segment the following Supreme Court judgment text into logical parts.

Allowed categories:
{categories_list}

RULES: LOWER COURT: trial court, civil judge, magistrate, sessions court, district judge, first appellate court. HIGH COURT: high court, division bench, single judge bench, writ petition, impugned judgment. Appellant phrases (learned counsel for appellant, petitioner contended) -> APPELLANT_ARGUMENT. Respondent (respondent submitted, state argued, per contra) -> RESPONDENT_ARGUMENT. Supreme Court reasoning (we are of the opinion, having considered) -> COURT_ANALYSIS_BY_SC. Outcome (appeal allowed, appeal dismissed) -> FINAL_JUDGEMENT. Relief (bail granted, compensation awarded) -> RELIEF_GRANTED. Directions (matter remanded) -> DIRECTION_OR_ORDER. Section/article -> STATUTORY_PROVISION. SCR summary before judgement -> HEADNOTE_CONTENT.

Return only JSON array.

Text:
\"\"\"
{chunk_text}
\"\"\"
"""
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(model=model, temperature=0, messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ])
            raw = (response.choices[0].message.content or "").strip()
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            if "```" in raw:
                raw = re.sub(r"^```(?:json)?\s*", "", raw)
                raw = re.sub(r"\s*```$", "", raw)
            segments = json.loads(raw)
            if not isinstance(segments, list):
                segments = [segments]
            out = []
            for s in segments:
                if isinstance(s, dict) and "category" in s and "text" in s:
                    cat = normalize_label(str(s["category"]))
                    text = (s.get("text") or "").strip()
                    if text:
                        out.append({"category": cat, "text": text})
            return out if out else [{"category": "OTHER", "text": chunk_text}]
        except (json.JSONDecodeError, TypeError):
            if attempt == max_retries - 1:
                return [{"category": "OTHER", "text": chunk_text}]
            time.sleep(delay_seconds * (attempt + 1))
        except Exception:
            if attempt == max_retries - 1:
                raise
            time.sleep(delay_seconds * (attempt + 1))
    return [{"category": "OTHER", "text": chunk_text}]


def run_segment_chunk(args: tuple) -> list[dict]:
    """Worker for parallel segmentation: (client, chunk_text) -> segments."""
    client, chunk_text = args
    return extract_segments_from_chunk(client, chunk_text)


# -----------------------------------------------------------------------------
# Aggregation and structured text
# -----------------------------------------------------------------------------
def aggregate_segments_by_category(segments: list[dict], delimiter: str = "\n\n") -> dict[str, str]:
    by_cat: dict[str, list[str]] = {c: [] for c in CATEGORIES}
    for seg in segments:
        cat = seg.get("category")
        text = (seg.get("text") or "").strip()
        if cat in by_cat and text:
            by_cat[cat].append(text)
    return {cat: delimiter.join(by_cat.get(cat, [])) or "" for cat in CATEGORIES}


def build_structured_aggregate(raw_by_category: dict[str, str]) -> str:
    """One string: CATEGORY:\n<text>\n\n for each category (no truncation)."""
    parts = []
    for cat in CATEGORIES:
        text = (raw_by_category.get(cat) or "").strip()
        if text:
            parts.append(f"{cat}:\n{text}")
    return "\n\n".join(parts)


def estimate_tokens(text: str) -> int:
    return max(0, len(text) // CHARS_PER_TOKEN_ESTIMATE)


# -----------------------------------------------------------------------------
# Two-stage: compress category with 8B (no truncation)
# -----------------------------------------------------------------------------
def compress_category_8b(
    client: OpenAI,
    category_name: str,
    raw_text: str,
    model: str = SEGMENT_MODEL,
    delay_seconds: float = SEGMENT_DELAY_SECONDS,
    max_retries: int = MAX_RETRIES,
) -> str:
    """Compress one category's text for use in final 70B call. No truncation of input."""
    if not raw_text.strip():
        return ""
    system_prompt = "You compress legal text into a shorter summary preserving key facts and legal points. Output only the compressed summary, no preamble."
    user_prompt = f"""Compress the following "{category_name}" content from a Supreme Court judgment. Keep all legally relevant facts and outcomes. Output a concise summary (no bullet list, continuous text).

Content:
\"\"\"
{raw_text}
\"\"\"
"""
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(model=model, temperature=0, messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ])
            out = (response.choices[0].message.content or "").strip()
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            return out[:15000] if len(out) > 15000 else out
        except Exception:
            if attempt == max_retries - 1:
                return raw_text[:8000]
            time.sleep(delay_seconds * (attempt + 1))
    return raw_text[:8000]


# -----------------------------------------------------------------------------
# Master summarizer (single 70B call) – NEW SMART FLOW prompt
# -----------------------------------------------------------------------------
MASTER_SYSTEM_PROMPT = """You are a legal summarization engine specialized in Indian Supreme Court judgments. You must generate structured JSON for frontend graph nodes.

Rules:
1. Use simple language understandable by non-lawyers.
2. Do not restate statute text.
3. Do not repeat content across nodes.
4. Maintain logical sequence of events.
5. Separate: Case Issue ,Case facts, Arguments (party submissions only), Judicial Reasoning (court's analysis only), Final Decision (operative order only).
6. Keep bullet points concise.
7. Avoid legal jargon where possible.
8. Output strictly valid JSON only (no markdown, no preamble)."""

MASTER_RETURN_FORMAT = '''
Return format (strictly this JSON structure, keys as given):
{
  "case_facts": [],
  "case_issues": [],
  "procedural_history_lower_court": [],
  "procedural_history_high_court": [],
  "appellant_arguments": [],
  "respondent_arguments": [],
  "applicable_law": [
    { "statute": "", "section": "", "principle": "", "application_in_this_case": "" }
  ],
  "supreme_court_analysis": [],
  "final_decision": []
}
Each array is a list of strings (bullet points), except applicable_law which is a list of objects with the four keys above.
'''


def call_70b_master(
    client: OpenAI,
    structured_content: str,
    model: str = SUMMARIZE_MODEL,
    delay_seconds: float = SUMMARIZE_DELAY_SECONDS,
    max_retries: int = MAX_RETRIES,
) -> dict:
    """Single 70B call; returns parsed doc JSON (9 keys). No truncation of structured_content."""
    user_prompt = f"""Below is structured extracted content from a Supreme Court judgment. Using this, generate JSON for these frontend nodes:
1. Case Facts
2. Case issues
3. Litigation Journey (use procedural_history_lower_court and procedural_history_high_court)
4. Appellant Arguments
5. Respondent Arguments
6. Applicable Law
7. Supreme Court Analysis
8. Final Decision
{MASTER_RETURN_FORMAT}

CONTENT:
---
{structured_content}
---
"""
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(model=model, temperature=0, messages=[
                {"role": "system", "content": MASTER_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ])
            raw = (response.choices[0].message.content or "").strip()
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            if "```" in raw:
                raw = re.sub(r"^```(?:json)?\s*", "", raw)
                raw = re.sub(r"\s*```$", "", raw)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data
        except (json.JSONDecodeError, TypeError, KeyError, ValueError) as e:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Master summarizer failed to return valid JSON: {e}") from e
            time.sleep(delay_seconds * (attempt + 1))
    raise RuntimeError("Master summarizer failed")


# -----------------------------------------------------------------------------
# Convert summarizer JSON -> graph { nodes, edges }
# -----------------------------------------------------------------------------
def _ensure_list(x) -> list:
    if x is None:
        return []
    return list(x) if isinstance(x, list) else [str(x)]


def _applicable_law_to_points(applicable_law: list) -> list[str]:
    points = []
    for item in _ensure_list(applicable_law):
        if isinstance(item, dict):
            parts = []
            for k in ("statute", "section", "principle", "application_in_this_case"):
                v = (item.get(k) or "").strip()
                if v:
                    parts.append(f"{k.replace('_', ' ').title()}: {v}")
            if parts:
                points.append(" | ".join(parts))
        else:
            points.append(str(item))
    return points


def summarizer_json_to_graph(doc_json: dict, case_overview_points: list[str]) -> dict:
    """Convert doc JSON + Case Overview -> graph: { nodes, edges }. Combine supreme_court_analysis + final_decision -> Court Reasoning & Outcome."""
    sj = doc_json
    court_outcome_points = _ensure_list(sj.get("supreme_court_analysis")) + _ensure_list(sj.get("final_decision"))

    nodes = [
        {"id": "case_overview", "label": "Case Overview", "type": "main", "parentId": None, "points": case_overview_points or []},
        {"id": "case_context", "label": "Case Context", "type": "main", "parentId": None, "points": []},
        {"id": "case_facts", "label": "Case Facts", "type": "sub", "parentId": "case_context", "points": _ensure_list(sj.get("case_facts"))},
        {"id": "case_issue", "label": "Case Issue", "type": "sub", "parentId": "case_context", "points": _ensure_list(sj.get("case_issues"))},
        {"id": "litigation", "label": "Litigation Journey", "type": "main", "parentId": None, "points": []},
        {"id": "litigation_lower", "label": "Lower Court", "type": "sub", "parentId": "litigation", "points": _ensure_list(sj.get("procedural_history_lower_court"))},
        {"id": "litigation_high", "label": "High Court", "type": "sub", "parentId": "litigation", "points": _ensure_list(sj.get("procedural_history_high_court"))},
        {"id": "dispute", "label": "Dispute View", "type": "main", "parentId": None, "points": []},
        {"id": "dispute_app", "label": "Appellant arguments", "type": "sub", "parentId": "dispute", "points": _ensure_list(sj.get("appellant_arguments"))},
        {"id": "dispute_resp", "label": "Respondent arguments", "type": "sub", "parentId": "dispute", "points": _ensure_list(sj.get("respondent_arguments"))},
        {"id": "applicable_law", "label": "Applicable Law", "type": "main", "parentId": None, "points": _applicable_law_to_points(sj.get("applicable_law"))},
        {"id": "court_outcome", "label": "Court Reasoning & Outcome", "type": "main", "parentId": None, "points": court_outcome_points},
    ]
    return {"nodes": nodes, "edges": list(GRAPH_EDGES)}


# -----------------------------------------------------------------------------
# Pipeline
# -----------------------------------------------------------------------------
def run_extraction(
    pdf_path: Path | str,
    output_path: Path | str,
    case_id: str = CASE_ID,
    metadata_path: Path | None = None,
    groq_api_key: str | None = None,
    progress_callback: Callable[[dict], None] | None = None,
) -> dict:
    pdf_path = Path(pdf_path)
    output_path = Path(output_path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    meta_path = metadata_path
    if meta_path is None and METADATA_DIR is not None:
        meta_path = METADATA_DIR / f"{case_id}.json"
    case_overview_points = load_case_overview(meta_path, case_id)

    api_key = groq_api_key or os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY not set")

    client = OpenAI(api_key=api_key, base_url=GROQ_BASE_URL)

    blocks = extract_blocks(pdf_path)
    chunks = create_chunks_with_headnotes(blocks, CHUNK_SIZE, CHUNK_OVERLAP)
    if not chunks:
        graph = summarizer_json_to_graph({k: [] for k in SUMMARIZER_KEYS}, case_overview_points)
        payload = {"case_id": case_id, "source_pdf": pdf_path.name, "graph": graph}
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        return payload

    # Parallel segmentation
    if progress_callback:
        progress_callback({"phase": "segment", "total_chunks": len(chunks)})
    print(f"  Segmenting {len(chunks)} chunks in parallel (max_workers={MAX_PARALLEL_CHUNKS})...")
    all_segments = []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_CHUNKS) as executor:
        futures = {executor.submit(run_segment_chunk, (client, ch["text"])): i for i, ch in enumerate(chunks)}
        for fut in as_completed(futures):
            segs = fut.result()
            all_segments.extend(segs)
    print(f"  Total segments: {len(all_segments)}")

    raw_by_category = aggregate_segments_by_category(all_segments)
    structured_full = build_structured_aggregate(raw_by_category)
    n_tokens = estimate_tokens(structured_full)
    print(f"  Structured aggregate: ~{n_tokens} tokens (threshold {TOKEN_THRESHOLD_TWO_STAGE})")

    if n_tokens >= TOKEN_THRESHOLD_TWO_STAGE:
        print("  Two-stage: compressing each category with 8B...")
        compressed_by_cat = {}
        for cat in CATEGORIES:
            text = (raw_by_category.get(cat) or "").strip()
            if text:
                if progress_callback:
                    progress_callback({"phase": "compress", "category": cat})
                compressed_by_cat[cat] = compress_category_8b(client, cat, text)
            else:
                compressed_by_cat[cat] = ""
        structured_content = build_structured_aggregate(compressed_by_cat)
    else:
        structured_content = structured_full

    if progress_callback:
        progress_callback({"phase": "summarize"})
    print("  Calling 70B master summarizer (single call)...")
    doc_json = call_70b_master(client, structured_content)

    graph = summarizer_json_to_graph(doc_json, case_overview_points)
    payload = {
        "case_id": case_id,
        "source_pdf": pdf_path.name,
        "graph": graph,
        "summarizer_json": doc_json,
    }
    if progress_callback:
        progress_callback({"phase": "done", "payload": payload})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return payload


def main() -> None:
    import argparse
    start_time = time.time()
    parser = argparse.ArgumentParser(description="SC Judgements Graph – NEW SMART FLOW (single 70B, graph output)")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF_PATH, help="Path to judgment PDF")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_PATH, help="Output graph JSON path")
    parser.add_argument("--case-id", type=str, default=CASE_ID, help="Case identifier")
    parser.add_argument("--metadata", type=Path, default=None, help="Path to metadata JSON for Case Overview")
    args = parser.parse_args()

    meta_path = args.metadata
    if meta_path is None and METADATA_DIR is not None:
        meta_path = METADATA_DIR / f"{args.case_id}.json"
    if meta_path is not None and not meta_path.is_file():
        meta_path = None

    print(f"PDF: {args.pdf}")
    print(f"Output: {args.out}")
    if meta_path:
        print(f"Metadata: {meta_path}")
    print("Flow: parallel segmentation (8B) -> structured aggregate -> single 70B (or two-stage) -> graph")
    run_extraction(args.pdf, args.out, case_id=args.case_id, metadata_path=meta_path)
    elapsed = time.time() - start_time
    print(f"Done. Written to {args.out}")
    print(f"Total execution time: {elapsed:.2f} seconds")


if __name__ == "__main__":
    main()
