"""
Backend API for Supreme Court document selection and download.
Uses s3_download for S3 logic. Serves /api/years, /api/cases, /api/download.
Execution time is printed for information only.
"""

import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

try:
    from . import s3_download
    from .Supremecourt_judgements_graph import run_extraction as run_graph_extraction
except ImportError:
    import s3_download
    from Supremecourt_judgements_graph import run_extraction as run_graph_extraction

app = FastAPI(title="Supreme Court Documents API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CASE_DOCUMENTS_DIR = Path(__file__).resolve().parent / "Case-documents"


@app.get("/api/years")
def api_years():
    """Return list of available years from S3."""
    try:
        years = s3_download.list_years()
        return {"years": years}
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/cases")
def api_cases(year: str = Query(..., description="Year (e.g. 2024)")):
    """Return list of case identifiers for the given year from metadata.index.json."""
    try:
        case_identifiers = s3_download.get_case_identifiers(year)
        return {"case_identifiers": case_identifiers}
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/download")
def api_download(year: str = Query(...), case_id: str = Query(..., alias="case_id")):
    """
    Download PDF and metadata JSON for the given year and case_id to Case-documents.
    Returns paths; prints execution time for information.
    """
    start = time.perf_counter()
    try:
        result = s3_download.download_case_documents(
            year=year,
            case_id=case_id,
            out_dir=CASE_DOCUMENTS_DIR,
        )
        return {"ok": True, **result}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        elapsed = time.perf_counter() - start
        print(f"Download execution time: {elapsed:.2f} seconds (year={year}, case_id={case_id})")


@app.get("/api/download")
def api_download_get(
    year: str = Query(...),
    case_id: str = Query(..., alias="case_id"),
):
    """GET variant of download (same as POST)."""
    return api_download(year=year, case_id=case_id)


@app.get("/api/graph")
def api_graph(
    year: str = Query(..., description="Year (e.g. 2024)"),
    case_id: str = Query(..., alias="case_id"),
):
    """
    Generate graph for a downloaded case using Supremecourt_judgements_graph pipeline.

    Expects:
      - PDF at Case-documents/{case_id}_EN.pdf
      - metadata JSON at Case-documents/{case_id}.json
    Returns:
      - { "ok": true, "case_id": ..., "graph": { nodes, edges } }
    """
    start = time.perf_counter()
    pdf_path = CASE_DOCUMENTS_DIR / f"{case_id}_EN.pdf"
    meta_path = CASE_DOCUMENTS_DIR / f"{case_id}.json"
    out_path = CASE_DOCUMENTS_DIR / f"{case_id}_graph.json"

    if not pdf_path.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"PDF not found. Please download documents first (expected at {pdf_path}).",
        )
    # Metadata is optional but recommended; if missing, pass None.
    if not meta_path.is_file():
        meta_path = None

    try:
        payload = run_graph_extraction(
            pdf_path=pdf_path,
            output_path=out_path,
            case_id=case_id,
            metadata_path=meta_path,
        )
        graph = payload.get("graph")
        if graph is None:
            raise HTTPException(status_code=502, detail="Graph generation did not return graph data.")
        return {"ok": True, "case_id": case_id, "graph": graph}
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        elapsed = time.perf_counter() - start
        print(f"Graph generation time: {elapsed:.2f} seconds (year={year}, case_id={case_id})")


def main():
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
