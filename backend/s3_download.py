"""
S3 download logic for Indian Supreme Court Judgments (public bucket).
Lists years, fetches case identifiers from metadata.index.json, and downloads
PDF + metadata JSON for a selected case into Case-documents. No caching.
"""

import io
import json
import tarfile
from pathlib import Path

import boto3
import botocore

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------
BUCKET = "indian-supreme-court-judgments"
REGION = "ap-south-1"
DATA_PREFIX = "data/tar/"
METADATA_PREFIX = "metadata/tar/"
CASE_DOCUMENTS_DIR = Path(__file__).resolve().parent / "Case-documents"


def _s3_client():
    """S3 client for public bucket (no credentials, unsigned requests)."""
    config = botocore.config.Config(signature_version=botocore.UNSIGNED)
    return boto3.client("s3", region_name=REGION, config=config)


def list_years() -> list[str]:
    """
    List available years from S3 prefix data/tar/ (prefixes like year=2024/).
    Returns sorted list of year strings, e.g. ["1950", "1951", ..., "2025"].
    """
    client = _s3_client()
    paginator = client.get_paginator("list_objects_v2")
    years = []
    for page in paginator.paginate(Bucket=BUCKET, Prefix=DATA_PREFIX, Delimiter="/"):
        for prefix in page.get("CommonPrefixes") or []:
            p = prefix.get("Prefix", "")
            if p.startswith(DATA_PREFIX) and "year=" in p:
                # e.g. "data/tar/year=2024/"
                rest = p[len(DATA_PREFIX) :].rstrip("/")
                if rest.startswith("year="):
                    years.append(rest.split("=", 1)[1])
    return sorted(set(years))


def get_case_identifiers(year: str) -> list[str]:
    """
    Fetch metadata.index.json for the given year and return list of case identifiers.
    Handles index as array of strings or array of objects with id/case_id/filename.
    """
    key = f"{METADATA_PREFIX}year={year}/metadata.index.json"
    client = _s3_client()
    resp = client.get_object(Bucket=BUCKET, Key=key)
    data = json.loads(resp["Body"].read().decode("utf-8"))

    if isinstance(data, list):
        out = []
        for item in data:
            if isinstance(item, str):
                # e.g. "2024_1_1_10" or "2024_1_1_10.json"
                id_ = item.replace(".json", "").strip()
                if id_ and id_ not in out:
                    out.append(id_)
            elif isinstance(item, dict):
                for k in ("case_id", "id", "case_identifier", "filename", "name"):
                    if k in item and item[k]:
                        v = str(item[k]).replace(".json", "").strip()
                        if v and v not in out:
                            out.append(v)
                        break
        return out
    if isinstance(data, dict):
        # Actual format: {"parts": [{"name": "metadata.tar", "files": ["2024_10_108_125.json", ...]}]}
        if "parts" in data and isinstance(data["parts"], list):
            out = []
            for part in data["parts"]:
                if isinstance(part, dict) and "files" in part and isinstance(part["files"], list):
                    for f in part["files"]:
                        if isinstance(f, str):
                            id_ = f.replace(".json", "").strip()
                            if id_ and id_ not in out:
                                out.append(id_)
            if out:
                return sorted(out)
        # Fallback: {"cases": [...]} or {"files": [...]}
        for k in ("cases", "case_identifiers", "files", "items"):
            if k in data and isinstance(data[k], list):
                return get_case_identifiers_from_list(data[k])
        # keys might be case identifiers
        return list(data.keys()) if data else []
    return []


def get_case_identifiers_from_list(items: list) -> list[str]:
    out = []
    for item in items:
        if isinstance(item, str):
            id_ = item.replace(".json", "").strip()
            if id_ and id_ not in out:
                out.append(id_)
        elif isinstance(item, dict):
            for k in ("case_id", "id", "case_identifier", "filename", "name"):
                if k in item and item[k]:
                    v = str(item[k]).replace(".json", "").strip()
                    if v and v not in out:
                        out.append(v)
                    break
    return out


def download_case_documents(year: str, case_id: str, out_dir: Path | None = None) -> dict:
    """
    Download PDF and metadata JSON for the given year and case_id from S3 tars,
    extract the single member, and save to out_dir (default: Case-documents).
    Returns {"pdf_path": path, "metadata_path": path} or raises on error.
    """
    out_dir = out_dir or CASE_DOCUMENTS_DIR
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    pdf_name = f"{case_id}_EN.pdf"
    meta_name = f"{case_id}.json"

    client = _s3_client()

    # Download english.tar and extract only pdf_name
    english_key = f"{DATA_PREFIX}year={year}/english/english.tar"
    resp = client.get_object(Bucket=BUCKET, Key=english_key)
    with io.BytesIO(resp["Body"].read()) as buf:
        with tarfile.open(fileobj=buf, mode="r:*") as tf:
            # Tar may have members like "english/2024_1_1_10_EN.pdf" or "2024_1_1_10_EN.pdf"
            found = None
            for m in tf.getmembers():
                base = m.name.replace("\\", "/").split("/")[-1]
                if base == pdf_name:
                    found = m
                    break
            if not found:
                raise FileNotFoundError(f"PDF '{pdf_name}' not found in english.tar for year={year}")
            tf.extract(found, path=out_dir)
            target_pdf = out_dir / pdf_name
            extracted_path = out_dir / found.name.replace("\\", "/")
            if extracted_path.is_file() and extracted_path != target_pdf:
                extracted_path.rename(target_pdf)
            elif not target_pdf.is_file():
                same_name = next(Path(out_dir).rglob(pdf_name), None)
                if same_name and same_name.is_file():
                    same_name.rename(target_pdf)
            pdf_path = out_dir / pdf_name

    # Download metadata.tar and extract only meta_name
    meta_key = f"{METADATA_PREFIX}year={year}/metadata.tar"
    resp = client.get_object(Bucket=BUCKET, Key=meta_key)
    with io.BytesIO(resp["Body"].read()) as buf:
        with tarfile.open(fileobj=buf, mode="r:*") as tf:
            found = None
            for m in tf.getmembers():
                base = m.name.replace("\\", "/").split("/")[-1]
                if base == meta_name:
                    found = m
                    break
            if not found:
                raise FileNotFoundError(f"Metadata '{meta_name}' not found in metadata.tar for year={year}")
            tf.extract(found, path=out_dir)
            extracted_path = out_dir / found.name
            target_meta = out_dir / meta_name
            if extracted_path != target_meta:
                if extracted_path.is_file():
                    extracted_path.rename(target_meta)
                else:
                    inner = next(Path(out_dir).rglob(meta_name), None)
                    if inner and inner.is_file():
                        inner.rename(target_meta)
    metadata_path = out_dir / meta_name
    return {"pdf_path": str(pdf_path), "metadata_path": str(metadata_path)}
