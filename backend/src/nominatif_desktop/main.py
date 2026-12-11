from __future__ import annotations

import hashlib
import hmac
import json
import os
import calendar
import codecs
import csv
import tempfile
import re
import secrets
import shutil
import socket
import sys
import threading
import uuid
import warnings
import xml.etree.ElementTree as ET
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from contextlib import asynccontextmanager, closing, ExitStack
from datetime import date
from pathlib import Path
from typing import Any, Literal

import duckdb
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from nominatif_desktop.ljk_mapping import resolve_lender


DATA_DIR = Path(os.environ.get("NOMINATIF_DATA_DIR", Path.home() / ".local" / "share" / "nominatif-analyst"))
SESSION_DIR = DATA_DIR / "session"
STAGING_DIR = DATA_DIR / "staging"
DB_PATH = SESSION_DIR / "session.duckdb"
TOKEN = os.environ.get("NOMINATIF_SESSION_TOKEN", "")
INSTANCE_ID = secrets.token_urlsafe(18)
MATCH_KEY = secrets.token_bytes(32)
SESSION_INITIALIZED = False
UVICORN_SERVER: uvicorn.Server | None = None
DB_LOCK = threading.RLock()
JOB_LOCK = threading.RLock()
JOBS: dict[str, dict[str, Any]] = {}
JOB_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nominatif-import")
DASHBOARD_RESULT_CACHE: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
DASHBOARD_CACHE_LOCK = threading.RLock()
MAX_FILE_BYTES = 500 * 1024 * 1024
SUPPORTED = {".csv", ".xlsx"}
TEMP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
MONTHS = {"JAN": 1, "JANUARI": 1, "FEB": 2, "FEBRUARI": 2, "MAR": 3, "MARET": 3, "APR": 4, "APRIL": 4, "MEI": 5, "MAY": 5, "JUN": 6, "JUNI": 6, "JUL": 7, "JULI": 7, "AGU": 8, "AGUSTUS": 8, "AUG": 8, "SEP": 9, "SEPTEMBER": 9, "OKT": 10, "OKTOBER": 10, "OCT": 10, "OCTOBER": 10, "NOV": 11, "NOVEMBER": 11, "DES": 12, "DESEMBER": 12, "DEC": 12, "DECEMBER": 12}
HEADERS = {
    "No": "source_row_no",
    "ID Pemberi Dana": "lender_id", "Nomor Identitas Pemberi Dana": "lender_identity_no", "Nama Pemberi Dana": "lender_name",
    "Kode Negara": "lender_country_code", "Kode Status Pemberi Dana": "lender_status_code", "Kode Jenis Pemberi Dana": "lender_type_code",
    "ID Penerima Dana": "borrower_id", "Nomor Identitas Penerima Dana": "borrower_identity_no",
    "Nama Penerima Dana": "borrower_name", "Tanggal Lahir": "borrower_birth_date", "Kode Jenis Kelamin": "borrower_gender_code",
    "Nama Direksi Penerima Dana": "borrower_director_name", "Kode Sektor Ekonomi": "economic_sector_code", "Kode Provinsi": "province_code",
    "ID Pinjaman": "loan_id", "Nomor Kontrak": "contract_no", "Nama Produk Pendanaan": "product_name",
    "Kode Tujuan Penggunaan Pendanaan": "loan_purpose_code", "Credit Grade": "credit_grade", "Tanggal Kontrak": "contract_date",
    "Tanggal Pencairan": "disbursement_date", "Tanggal Jatuh Tempo": "maturity_date", "Tenor": "tenor_value",
    "Pokok Pendanaan": "principal_amount", "Nominal Pendanaan Yang Ditransfer": "transfer_amount",
    "Nominal Pengembalian": "repayment_amount", "Nominal Biaya Platform": "platform_fee_amount",
    "Nominal Bunga Yang Diterima Pemberi Dana": "lender_interest_amount",
    "Nominal Bunga Yang Dikenakan Kepada Penerima Dana": "borrower_interest_amount",
    "Denda Keterlambatan Per Hari": "daily_late_fee_amount", "Biaya Lainnya": "other_fee_amount",
    "Kode Asuransi/Penjaminan": "insurance_code", "Kode Tipe Angsuran": "installment_type_code",
    "Frekuensi Cicilan": "installment_frequency", "Kode Agunan": "collateral_code",
    "Tanggal Pembayaran Berikutnya": "next_payment_date", "Nominal Pembayaran Berikutnya": "next_payment_amount",
    "Hari Keterlambatan": "days_past_due", "Nominal Sisa Pendanaan Berjalan": "outstanding_amount",
    "Kode Kualitas Pendanaan": "quality_code", "Kode Sifat Pendanaan": "loan_nature_code",
}
REQUIRED_HEADERS = {"lender_name", "borrower_identity_no", "outstanding_amount"}
HAPUS_BUKU_RE = re.compile(r"hapus[\s_-]*buku|write[\s_-]*off", re.IGNORECASE)
NIK_RE = re.compile(r"[0-9]{16}")
KOL_TEXT_CODES = {
    "lancar": 1,
    "dalam perhatian khusus": 2,
    "dalam perhatian khusus dpk": 2,
    "dpk": 2,
    "kurang lancar": 3,
    "diragukan": 4,
    "macet": 5,
}
ID_NUM_RE = re.compile(r"[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?")
EN_NUM_RE = re.compile(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
GROUP_COMMA_RE = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+")
GROUP_DOT_RE = re.compile(r"[+-]?\d{1,3}(?:\.\d{3})+")
BORROWER_KEY_RE = re.compile(r"[a-f0-9]{64}")
NON_WORD_RE = re.compile(r"\W")
MONTH_DAYS = (0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


_UNSAFE_PREFIXES = ('=', '+', '-', '@', '\t', '\r', '\n')
_UNSAFE_FIRST = frozenset(_UNSAFE_PREFIXES)


def _safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value:
        first = value[0]
        if first in _UNSAFE_FIRST or (first.isspace() and value.lstrip().startswith(_UNSAFE_PREFIXES)):
            return "'" + value
    return value


def _row_has_data(values) -> bool:
    for value in values:
        if value is None:
            continue
        if isinstance(value, (int, float)):
            return True
        if str(value).strip():
            return True
    return False


class _ClosingIter:
    def __init__(self, gen, cleanup):
        self._gen = gen
        self._cleanup = cleanup

    def __iter__(self):
        return self

    def __next__(self):
        try:
            return next(self._gen)
        except StopIteration:
            self.close()
            raise

    def close(self):
        cleanup, self._cleanup = self._cleanup, None
        if cleanup is not None:
            cleanup()
        self._gen.close()


def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH))


from contextlib import contextmanager


@contextmanager
def database_connection():
    db = connect()
    try:
        yield db
    finally:
        db.close()


def invalidate_dashboard_result_cache() -> None:
    with DASHBOARD_CACHE_LOCK:
        DASHBOARD_RESULT_CACHE.clear()


def cached_dashboard_result(key: tuple[Any, ...], loader):
    with DASHBOARD_CACHE_LOCK:
        cached = DASHBOARD_RESULT_CACHE.get(key)
        if cached is not None:
            DASHBOARD_RESULT_CACHE.move_to_end(key)
            return cached
        result = loader()
        if len(key) > 1 and key[1] == "lenders" and len(result.get("items", [])) > 5000:
            return result
        DASHBOARD_RESULT_CACHE[key] = result
        if len(DASHBOARD_RESULT_CACHE) > 12:
            DASHBOARD_RESULT_CACHE.popitem(last=False)
        return result


def initialize_session() -> None:
    global SESSION_INITIALIZED
    SESSION_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    STAGING_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        SESSION_DIR.chmod(0o700)
        STAGING_DIR.chmod(0o700)
    except OSError:
        pass
    for child in STAGING_DIR.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)
    with database_connection() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS session_meta (key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL);
            CREATE TABLE IF NOT EXISTS source_files (
                file_id UUID PRIMARY KEY, source_path VARCHAR NOT NULL, relative_path VARCHAR NOT NULL,
                file_name VARCHAR NOT NULL, size_bytes UBIGINT NOT NULL, sha256 VARCHAR NOT NULL,
                status VARCHAR NOT NULL, reporting_period DATE, platform_name VARCHAR,
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS submissions (
                submission_id UUID PRIMARY KEY, file_id UUID NOT NULL, reporting_period DATE NOT NULL,
                platform_name VARCHAR NOT NULL, sha256 VARCHAR NOT NULL, source_rows UBIGINT NOT NULL,
                accepted_rows UBIGINT NOT NULL, status VARCHAR NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, replaces_submission_id UUID, mutation_seq UBIGINT NOT NULL DEFAULT 0,
                import_options JSON NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS loans (
                submission_id UUID NOT NULL, source_row_no UBIGINT NOT NULL, platform_name VARCHAR NOT NULL,
                lender_id VARCHAR, lender_identity_no VARCHAR, lender_name VARCHAR, borrower_match_key VARCHAR, borrower_ref VARCHAR, borrower_identity_no VARCHAR, borrower_name VARCHAR,
                loan_id VARCHAR, contract_no VARCHAR, credit_grade VARCHAR, days_past_due BIGINT,
                outstanding_amount DECIMAL(24,2), quality_code SMALLINT,
                source_file VARCHAR NOT NULL, reporting_period DATE NOT NULL,
                installment_type_code VARCHAR, platform_fee_amount DECIMAL(24,2),
                lender_interest_amount DECIMAL(24,2), principal_amount DECIMAL(24,2), tenor_value VARCHAR,
                PRIMARY KEY (submission_id, source_row_no)
            );
            CREATE OR REPLACE VIEW current_loans AS SELECT l.* FROM loans l JOIN submissions s
                ON s.submission_id=l.submission_id WHERE s.status='committed';
            CREATE TABLE IF NOT EXISTS analysis_runs (
                run_id UUID PRIMARY KEY, reporting_period DATE NOT NULL, status VARCHAR NOT NULL,
                input_fingerprint VARCHAR NOT NULL, platforms_json VARCHAR NOT NULL DEFAULT '[]', summary_json JSON, started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS analysis_run_inputs (
                run_id UUID NOT NULL, submission_id UUID NOT NULL, platform_name VARCHAR NOT NULL,
                sha256 VARCHAR NOT NULL, file_name VARCHAR NOT NULL, mutation_seq UBIGINT NOT NULL, PRIMARY KEY (run_id, submission_id)
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                event_id UUID PRIMARY KEY, event_type VARCHAR NOT NULL, safe_details VARCHAR NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        db.execute("INSERT OR IGNORE INTO session_meta VALUES ('schema_version', '1'), ('session_id', ?)", [str(uuid.uuid4())])
    DB_PATH.chmod(0o600)
    SESSION_INITIALIZED = True


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def validate_xlsx_container(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 5000 or sum(entry.file_size for entry in entries) > 2 * 1024 * 1024 * 1024:
                raise ValueError("Workbook melewati batas struktur atau ukuran hasil ekstrak.")
            if any(entry.flag_bits & 0x1 for entry in entries):
                raise ValueError("Workbook terenkripsi atau meminta password.")
            if any((entry.compress_size == 0 and entry.file_size > 1024 * 1024)
                   or (entry.compress_size and entry.file_size / entry.compress_size > 250) for entry in entries):
                raise ValueError("Workbook memiliki rasio kompresi yang tidak diizinkan.")
    except zipfile.BadZipFile as exc:
        raise ValueError("File XLSX rusak atau tidak lengkap.") from exc


def filename_hint(name: str) -> tuple[str | None, str | None]:
    stem = Path(name).stem
    code_match = re.match(r"^(?P<code>[^_]+)_", stem)
    if not code_match:
        return None, None
    code = code_match.group("code")
    suffix = stem[code_match.end():]
    period_match = re.search(r"(?:^|[_\-. ])(?:(?P<month>[A-Za-z]+)[_\-. ]?(?P<year>\d{2}|\d{4})|(?P<year_first>\d{4})[_\-. ]?(?P<month_first>[A-Za-z]+))(?=$|[_\-. ])", suffix)
    if not period_match:
        return code, None
    month = MONTHS.get((period_match.group("month") or period_match.group("month_first")).upper())
    year_text = period_match.group("year") or period_match.group("year_first")
    if not month:
        return code, None
    year = int(year_text)
    if len(year_text) == 2:
        year += 2000
    try:
        return code, date(year, month, 1).isoformat()
    except ValueError:
        return code, None


def safe_candidate(path_text: str, include_hash: bool = True) -> dict[str, Any]:
    path = Path(path_text).expanduser()
    item: dict[str, Any] = {
        "path": str(path), "relative_path": path.name, "file_name": path.name,
        "size_bytes": 0, "sha256": None, "status": "error", "message": None,
        "period_hint": None, "lender_hint": None,
    }
    try:
        if path.name in TEMP_NAMES or path.name.startswith("~$") or path.name.startswith("."):
            item.update(status="skipped", message="File sementara atau tersembunyi")
            return item
        if path.is_symlink():
            item.update(status="skipped", message="Tautan simbolik dilewati")
            return item
        if not path.is_file():
            item.update(status="unsupported", message="Bukan file CSV/XLSX")
            return item
        item["size_bytes"] = path.stat().st_size
        if path.suffix.lower() not in SUPPORTED:
            item.update(status="unsupported", message="Format tidak didukung")
        elif item["size_bytes"] > MAX_FILE_BYTES:
            item.update(status="error", message="Ukuran melebihi batas 500 MiB")
        else:
            if path.suffix.lower() == ".xlsx":
                validate_xlsx_container(path)
            lender_code, period = filename_hint(path.name)
            item.update(status="ready", lender_hint=lender_code, period_hint=period)
            if include_hash:
                stat_before = path.stat()
                item["sha256"] = sha256_file(path)
                stat_after = path.stat()
                if (stat_before.st_size, stat_before.st_mtime_ns) != (stat_after.st_size, stat_after.st_mtime_ns):
                    item.update(status="error", message="File berubah saat pemindaian")
                    item["sha256"] = None
        return item
    except OSError:
        item.update(status="error", message="File tidak dapat dibaca")
        return item
    except ValueError as exc:
        item.update(status="error", message=str(exc)[:250])
        return item


def discover_paths(paths: list[str]) -> tuple[list[dict[str, Any]], int, int]:
    found: list[dict[str, Any]] = []
    dirs = 0
    skipped = 0
    seen: set[Path] = set()
    for raw in paths:
        root = Path(raw).expanduser()
        try:
            if root.is_symlink():
                found.append(safe_candidate(str(root)))
                skipped += 1
            elif root.is_dir():
                def inaccessible(error: OSError):
                    nonlocal skipped
                    found.append({"path": error.filename or str(root), "relative_path": Path(error.filename or str(root)).name,
                                  "file_name": Path(error.filename or str(root)).name, "size_bytes": 0, "sha256": None,
                                  "status": "error", "message": "Folder tidak dapat dibaca", "period_hint": None,
                                  "lender_hint": None})
                    skipped += 1

                for current, directories, files in os.walk(root, followlinks=False, onerror=inaccessible):
                    dirs += 1
                    retained = []
                    for name in directories:
                        child = Path(current) / name
                        if name.startswith(".") or child.is_symlink():
                            found.append({"path": str(child), "relative_path": str(child.relative_to(root)), "file_name": name,
                                          "size_bytes": 0, "sha256": None, "status": "skipped",
                                          "message": "Folder tersembunyi atau tautan simbolik dilewati",
                                          "period_hint": None, "lender_hint": None})
                            skipped += 1
                        else:
                            retained.append(name)
                    directories[:] = retained
                    for name in files:
                        path = Path(current) / name
                        resolved = path.resolve(strict=False)
                        if resolved in seen:
                            continue
                        seen.add(resolved)
                        item = safe_candidate(str(path))
                        try:
                            item["relative_path"] = str(path.relative_to(root))
                        except ValueError:
                            pass
                        if item["status"] in {"skipped", "unsupported", "error"}:
                            skipped += 1
                        found.append(item)
            else:
                resolved = root.resolve(strict=False)
                if resolved not in seen:
                    seen.add(resolved)
                    item = safe_candidate(str(root))
                    if item["status"] in {"skipped", "unsupported", "error"}:
                        skipped += 1
                    found.append(item)
        except OSError:
            found.append({"path": raw, "relative_path": Path(raw).name, "file_name": Path(raw).name, "size_bytes": 0,
                          "sha256": None, "status": "error", "message": "Folder tidak dapat diperiksa",
                          "period_hint": None, "lender_hint": None})
            skipped += 1
    hashes: set[str] = set()
    for item in found:
        digest = item.get("sha256")
        if item["status"] == "ready" and digest:
            if digest in hashes:
                item.update(status="duplicate", message="Isi file duplikat di dalam pilihan ini")
            hashes.add(digest)
    return found, dirs, skipped


class DiscoverRequest(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=2000)


class ImportFormat(BaseModel):
    csv_encoding: Literal['auto', 'utf-8-sig', 'cp1252'] = 'auto'
    csv_delimiter: Literal['auto', ',', ';', '\t', '|'] = 'auto'
    number_locale: Literal['auto', 'id', 'en'] = 'auto'


class ReviewRequest(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=2000)
    sheets: dict[str, str] = Field(default_factory=dict)
    header_rows: dict[str, int] = Field(default_factory=dict)
    column_mappings: dict[str, dict[str, int]] = Field(default_factory=dict)
    formats: dict[str, ImportFormat] = Field(default_factory=dict)


class CandidateMetadata(BaseModel):
    path: str
    reporting_period: date
    platform_name: str = Field(min_length=1, max_length=120)

    @field_validator("reporting_period")
    @classmethod
    def reporting_period_starts_month(cls, value: date) -> date:
        if value.day != 1:
            raise ValueError("Periode laporan harus memakai tanggal pertama pada bulan tersebut.")
        return value

    @field_validator("platform_name")
    @classmethod
    def platform_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Nama platform harus diisi.")
        return value


class SharePointRequest(BaseModel):
    url: str = Field(min_length=1, max_length=8192)


class AnalysisRequest(BaseModel):
    reporting_period: date
    platforms: list[str] = Field(default_factory=list, max_length=1000)

    @field_validator('reporting_period')
    @classmethod
    def first_day(cls, value):
        if value.day != 1:
            raise ValueError('Periode harus dimulai pada tanggal pertama bulan.')
        return value


class ExportRequest(BaseModel):
    path: str = Field(min_length=1)
    reporting_period: date
    platforms: list[str] = Field(default_factory=list, max_length=1000)
    matrix_platforms: list[str] | None = Field(default=None, max_length=1000)


class FilteredExportRequest(BaseModel):
    path: str = Field(min_length=1)
    reporting_period: date
    platforms: list[str] = Field(default_factory=list, max_length=1000)
    search: str = Field(default="", max_length=100)
    criteria: list[str] = Field(default_factory=list, max_length=10)


class LenderEvidenceExportRequest(BaseModel):
    path: str = Field(min_length=1)
    reporting_period: date
    platform_name: str = Field(min_length=1, max_length=120)
    lender_ref: str = Field(min_length=1, max_length=128)


class ValidationWarning(BaseModel):
    row: int = Field(ge=1)
    field: str = Field(max_length=100)
    reason: str = Field(max_length=300)


class ValidationItem(BaseModel):
    file_name: str = Field(max_length=255)
    platform_name: str = Field(default='', max_length=120)
    reporting_period: str = Field(default='', max_length=7)
    valid: bool
    source_rows: int = Field(ge=0)
    accepted_rows: int = Field(ge=0)
    skipped_rows: int = Field(default=0, ge=0)
    warning_count: int = Field(ge=0)
    warnings: list[ValidationWarning] = Field(default_factory=list, max_length=50)
    errors: list[str] = Field(default_factory=list, max_length=10)


class ValidationReportRequest(BaseModel):
    path: str = Field(min_length=1)
    items: list[ValidationItem] = Field(min_length=1, max_length=2000)


class CommitFile(CandidateMetadata):
    expected_sha256: str = Field(min_length=64, max_length=64)
    sheet_name: str | None = Field(default=None, max_length=255)
    replaces_submission_id: uuid.UUID | None = None
    header_row: int | None = Field(default=None, ge=1, le=10000)
    column_mapping: dict[str, int] = Field(default_factory=dict)
    format: ImportFormat = Field(default_factory=ImportFormat)


class ColumnInspection(BaseModel):
    path: str = Field(min_length=1)
    sheet_name: str | None = Field(default=None, max_length=255)
    header_row: int = Field(default=1, ge=1, le=10000)
    format: ImportFormat = Field(default_factory=ImportFormat)


class CommitRequest(BaseModel):
    files: list[CommitFile] = Field(min_length=1, max_length=2000)


class ImportCancelled(Exception):
    pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not SESSION_INITIALIZED:
        initialize_session()
    yield
    with DB_LOCK:
        try:
            duckdb.connect(str(DB_PATH)).close()
        except Exception:
            pass


app = FastAPI(title="Nominatif Analyst local service", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["tauri://localhost", "http://tauri.localhost", "http://127.0.0.1:1420"],
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type", "X-Session-Token"])


@app.middleware("http")
async def protect_local_service(request: Request, call_next):
    host = request.headers.get("host", "").split(":", 1)[0].strip("[]").lower()
    if host not in {"127.0.0.1", "localhost"}:
        return JSONResponse(status_code=400, content={"detail": "Host tidak diizinkan"})
    origin = request.headers.get("origin")
    if request.method != "OPTIONS":
        if origin and origin not in {"tauri://localhost", "http://tauri.localhost", "http://127.0.0.1:1420"}:
            return JSONResponse(status_code=403, content={"detail": "Origin tidak diizinkan"})
        if request.url.path != "/api/v1/health" and (not TOKEN or not secrets.compare_digest(request.headers.get("x-session-token", ""), TOKEN)):
            return JSONResponse(status_code=401, content={"detail": "Sesi lokal tidak sah"})
    return await call_next(request)


@app.get("/api/v1/health")
def health():
    return {"status": "ready", "instance_id": INSTANCE_ID}


@app.get("/api/v1/session/status")
def session_status():
    usage = sum(p.stat().st_size for p in SESSION_DIR.glob("**/*") if p.is_file())
    usage += sum(p.stat().st_size for p in STAGING_DIR.glob("**/*") if p.is_file())
    return {"status": "ready", "storage": {"location": str(DATA_DIR), "used_bytes": usage,
            "free_bytes": shutil.disk_usage(DATA_DIR).free}}


@app.post("/api/v1/session/shutdown")
def session_shutdown():
    if UVICORN_SERVER is not None:
        UVICORN_SERVER.should_exit = True
    return {"status": "shutting_down"}


@app.get("/api/v1/submissions")
def list_submissions():
    with DB_LOCK, database_connection() as db:
        rows = db.execute("""SELECT s.submission_id, s.platform_name, s.reporting_period, f.file_name,
            s.accepted_rows, s.status, s.created_at, s.replaces_submission_id, s.import_options FROM submissions s
            JOIN source_files f ON f.file_id=s.file_id ORDER BY s.created_at DESC""").fetchall()
    return {"items": [{"submission_id": str(row[0]), "platform_name": row[1], "reporting_period": row[2].isoformat(),
                       "file_name": row[3], "accepted_rows": row[4], "status": row[5], "created_at": row[6].isoformat() + 'Z',
                       "replaces_submission_id": str(row[7]) if row[7] else None, "import_options": json.loads(row[8])} for row in rows]}


@app.delete("/api/v1/submissions/{submission_id}")
def delete_submission(submission_id: uuid.UUID):
    with DB_LOCK, database_connection() as db:
        row = db.execute("SELECT reporting_period, status FROM submissions WHERE submission_id=?", [str(submission_id)]).fetchone()
        if not row:
            raise HTTPException(404, "Submission tidak ditemukan.")
        if row[1] != 'committed':
            raise HTTPException(409, "Versi yang sudah digantikan dipertahankan untuk riwayat sesi.")
        period = row[0]
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("DELETE FROM loans WHERE submission_id=?", [str(submission_id)])
            db.execute("DELETE FROM submissions WHERE submission_id=?", [str(submission_id)])
            db.execute("UPDATE analysis_runs SET status='stale' WHERE reporting_period=? AND status='completed'", [period])
            db.execute("INSERT INTO audit_events VALUES (?, 'submission_deleted', ?, current_timestamp)",
                       [str(uuid.uuid4()), json.dumps({"submission_id": str(submission_id), "period": period.isoformat()})])
            remaining = db.execute("SELECT count(*) FROM submissions WHERE status='committed' AND reporting_period=?", [period]).fetchone()[0]
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
    invalidate_dashboard_result_cache()
    if remaining:
        run_analysis(period)
    return {"status": "deleted"}


def _xlsx_sheet_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        with archive.open("xl/workbook.xml") as wb_xml:
            root = ET.parse(wb_xml).getroot()
    names = []
    for elem in root.iter():
        if elem.tag.endswith("}sheet") or elem.tag == "sheet":
            name = elem.attrib.get("name")
            if name is not None:
                names.append(name)
    if not names:
        raise ValueError("Workbook tidak memiliki sheet.")
    return names


@app.post("/api/v1/imports/discover")
def imports_discover(payload: DiscoverRequest):
    items, directories, skipped = discover_paths(payload.paths)
    for item in items:
        if item["status"] != "ready" or Path(item["path"]).suffix.lower() != '.xlsx':
            continue
        try:
            sheet_names = _xlsx_sheet_names(Path(item["path"]))
            item['sheets'] = [name for name in sheet_names if not HAPUS_BUKU_RE.search(name)]
            if not item['sheets']:
                item.update(status='error', message='Workbook hanya berisi sheet Hapus Buku.')
        except Exception:
            item.update(status='error', message='Workbook tidak dapat dibaca atau rusak.')
    seen_batch_hashes: set[str] = set()
    with DB_LOCK, database_connection() as db:
        for item in items:
            if item["status"] not in {"ready", "duplicate"}:
                continue
            duplicate = db.execute("SELECT 1 FROM submissions WHERE sha256 = ? LIMIT 1", [item["sha256"]]).fetchone()
            same_batch = bool(item["sha256"] and item["sha256"] in seen_batch_hashes)
            if item["sha256"]:
                seen_batch_hashes.add(item["sha256"])
            if duplicate or same_batch:
                item["status"] = "duplicate"
                item["message"] = "Isi file sama dengan submission sesi ini" if duplicate else "Isi file sama dengan kandidat lain dalam batch"
            else:
                item["message"] = "Periode terdeteksi; pilih platform" if item["period_hint"] else "Perlu memilih platform dan periode"
            db.execute("""INSERT INTO source_files VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, current_timestamp)
                         ON CONFLICT(file_id) DO NOTHING""", [str(uuid.uuid4()), item["path"], item["relative_path"],
                         item["file_name"], item["size_bytes"], item["sha256"] or "", item["status"],
                         item["period_hint"], None])
    return {"items": items, "scanned_directories": directories, "skipped": skipped}


@app.post("/api/v1/imports/sharepoint")
def imports_sharepoint(payload: SharePointRequest):
    from urllib.parse import urlsplit
    from nominatif_desktop.sharepoint_guest import GuestClient, _validate_guest_download_url

    parsed = urlsplit(payload.url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host.endswith(".sharepoint.com") or parsed.username or parsed.password:
        raise HTTPException(400, "Gunakan tautan publik Anyone HTTPS dari SharePoint/OneDrive.")
    client = GuestClient()
    staging = STAGING_DIR / uuid.uuid4().hex
    paths = []
    try:
        staging.mkdir(mode=0o700)
        for item in client._enumerate_guest_sharepoint(payload.url):
            name = Path(item.name).name
            if name != item.name or name.startswith((".", "~$")) or Path(name).suffix.lower() not in SUPPORTED:
                continue
            if item.size > MAX_FILE_BYTES or len(paths) >= 2000:
                raise ValueError("Folder melewati batas 2.000 file atau 500 MiB per file.")
            _validate_guest_download_url(item.download_url or "", host)
            folder = staging / str(len(paths))
            folder.mkdir(mode=0o700)
            target = folder / name
            with client.client.stream("GET", item.download_url, follow_redirects=False) as response:
                response.raise_for_status()
                size = 0
                with target.open("wb") as output:
                    for chunk in response.iter_bytes(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            raise ValueError("Ukuran file melebihi batas 500 MiB.")
                        output.write(chunk)
            if item.size and size != item.size:
                raise ValueError("Unduhan tidak lengkap; ukuran file tidak sesuai metadata SharePoint.")
            paths.append(str(target))
        if not paths:
            raise ValueError("Tidak ada file CSV atau XLSX pada folder publik ini.")
        return imports_discover(DiscoverRequest(paths=paths))
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, ValueError):
            raise HTTPException(400, str(exc)) from exc
        raise HTTPException(400, "Folder tidak dapat diakses. Pastikan tautan Anyone aktif dan folder berisi CSV/XLSX.") from exc
    finally:
        client.client.close()


@app.post("/api/v1/imports/review")
def imports_review(payload: ReviewRequest):
    reviewed = []
    for path_text in payload.paths:
        item = safe_candidate(path_text, include_hash=False)
        result = {**item, "valid": False, "source_rows": 0, "accepted_rows": 0, "skipped_rows": 0, "warning_count": 0, "warnings": [], "errors": []}
        def warn(row, field, reason):
            result['warning_count'] += 1
            if len(result['warnings']) < 50:
                result['warnings'].append({"row": row, "field": field, "reason": reason})
        if item["status"] == "ready":
            try:
                options = payload.formats.get(path_text, ImportFormat())
                headers, rows, sheet_name, detected_header_row = iter_source_rows(Path(path_text), payload.sheets.get(path_text), payload.header_rows.get(path_text), options)
                result['sheet_name'] = sheet_name
                result['header_row'] = detected_header_row
                mapping = map_columns(headers, payload.column_mappings.get(path_text, {}))
                result['mapping'] = [{"field": field, "column": str(headers[index]), "index": index + 1} for field, index in mapping.items()]
                mapped = set(mapping.values())
                result['unmapped_columns'] = [str(name) if name else f"Kolom {index + 1}" for index, name in enumerate(headers) if index not in mapped]
                missing = REQUIRED_HEADERS - set(mapping)
                if missing:
                    if hasattr(rows, 'close'):
                        rows.close()
                    result["errors"].append("Kolom wajib tidak ditemukan: " + ", ".join(sorted(missing)))
                else:
                    idx_amount = mapping.get("outstanding_amount")
                    idx_dpd = mapping.get("days_past_due")
                    idx_kol = mapping.get("quality_code")
                    idx_identity = mapping.get("borrower_identity_no")
                    idx_birth_date = mapping.get("borrower_birth_date")
                    locale = options.number_locale
                    with closing(rows):
                        for row_no, values in rows:
                            if not _row_has_data(values):
                                continue
                            result["source_rows"] += 1
                            result["accepted_rows"] += 1
                            n_vals = len(values)
                            for field, idx, parser in (
                                ("outstanding_amount", idx_amount, parse_amount),
                                ("days_past_due", idx_dpd, parse_dpd),
                                ("quality_code", idx_kol, parse_kol),
                            ):
                                value = values[idx] if idx is not None and idx < n_vals else None
                                if value not in (None, "") and parser(value, locale) is None:
                                    warn(row_no, field, "Nilai tidak valid dan akan tetap kosong")
                            identity_value = values[idx_identity] if idx_identity is not None and idx_identity < n_vals else None
                            if isinstance(identity_value, (int, float)):
                                warn(row_no, "borrower_identity_no", "Identitas berupa angka; baris tetap diimpor, tetapi mungkin tidak dapat dicocokkan lintas platform")
                            elif identity_value not in (None, ""):
                                birth_raw = values[idx_birth_date] if idx_birth_date is not None and idx_birth_date < n_vals else None
                                if not borrower_identity_hash(
                                    str(identity_value),
                                    str(birth_raw) if birth_raw not in (None, "") else None,
                                )[0]:
                                    warn(row_no, "borrower_identity_no", "Identitas tidak valid; baris tetap diimpor, tetapi tidak dapat dicocokkan lintas platform")
                    if not result["source_rows"]:
                        result["errors"].append("Tidak ada baris data setelah header.")
                result["valid"] = not result["errors"]
            except Exception as exc:
                result["errors"].append(str(exc)[:300])
        else:
            result["errors"].append(item["message"] or "File belum dapat dibaca.")
        reviewed.append(result)
    return {"accepted": sum(item["valid"] for item in reviewed), "items": reviewed,
            "message": "Validasi selesai. Periksa cakupan dan peringatan sebelum impor."}


@app.post("/api/v1/exports/validation-report")
def export_validation_report(payload: ValidationReportRequest):
    destination = Path(payload.path).expanduser().resolve()
    headers = ['File', 'Platform', 'Periode', 'Status', 'Baris sumber', 'Baris diterima',
               'Baris dilewati', 'Jumlah peringatan', 'Baris peringatan', 'Field', 'Peringatan', 'Error']

    def rows():
        for item in payload.items:
            warnings = item.warnings or [None]
            if item.errors:
                warnings = [*warnings, *[(None, error) for error in item.errors]]
            for warning in warnings:
                if isinstance(warning, tuple):
                    row_no, error = warning
                    field, reason = '', ''
                elif warning is None:
                    row_no, field, reason, error = '', '', '', ''
                else:
                    row_no, field, reason, error = warning.row, warning.field, warning.reason, ''
                yield [item.file_name, item.platform_name, item.reporting_period,
                       'Valid' if item.valid else 'Perlu diperbaiki', item.source_rows,
                       item.accepted_rows, item.skipped_rows, item.warning_count, row_no, field, reason, error]

    _export_filtered_xlsx(destination, headers, rows(), "validation_report_completed",
                          {"files": len(payload.items)}, sheet_name="Validasi")
    return {'status': 'complete', 'files': len(payload.items)}


def map_columns(headers: list, overrides: dict[str, int]) -> dict[str, int]:
    mapping = {HEADERS.get(str(name).strip()): i for i, name in enumerate(headers) if HEADERS.get(str(name).strip())}
    allowed = set(HEADERS.values())
    for field, index in overrides.items():
        if field not in allowed or not isinstance(index, int) or isinstance(index, bool) or index < -1 or index >= len(headers):
            raise ValueError("Pemetaan kolom tidak valid.")
        if index == -1:
            mapping.pop(field, None)
        else:
            mapping[field] = index
    if len(mapping.values()) != len(set(mapping.values())):
        raise ValueError("Satu kolom sumber tidak dapat digunakan untuk beberapa field.")
    return mapping


@app.post("/api/v1/imports/columns")
def inspect_columns(payload: ColumnInspection):
    item = safe_candidate(payload.path)
    if item['status'] != 'ready':
        raise HTTPException(400, item['message'] or 'File tidak dapat dibaca.')
    try:
        headers, rows, sheet, _ = iter_source_rows(Path(payload.path), payload.sheet_name, payload.header_row, payload.format)
        if hasattr(rows, 'close'):
            rows.close()
        if len(headers) > 16384:
            raise ValueError("Jumlah kolom melewati batas 16384.")
        return {"headers": [str(value) if value is not None else '' for value in headers],
                "sheet_name": sheet, "mapping": map_columns(headers, {}), "fields": HEADERS}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "Header tidak dapat dibaca dari file.") from exc


def iter_source_rows(path: Path, sheet_name: str | None = None, selected_header_row: int | None = None, options: ImportFormat | None = None):
    options = options or ImportFormat()
    if selected_header_row is not None and not 1 <= selected_header_row <= 10000:
        raise ValueError("Nomor baris header harus antara 1 dan 10000.")
    def header_matches(row):
        mapped = {HEADERS.get(str(value).strip()) for value in row}
        return REQUIRED_HEADERS.issubset(mapped)

    if path.suffix.lower() == ".csv":
        import csv
        with path.open("rb") as raw:
            sample = raw.read(65536)
            encoding = options.csv_encoding
            if encoding == 'auto':
                encoding = "utf-8-sig"
                try:
                    codecs.getincrementaldecoder(encoding)().decode(sample, final=False)
                except UnicodeDecodeError:
                    encoding = "cp1252"
        if options.csv_delimiter == 'auto':
            try:
                dialect = csv.Sniffer().sniff(sample.decode(encoding, errors="replace"), delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
        else:
            dialect = csv.excel
        delimiter = dialect.delimiter if options.csv_delimiter == 'auto' else options.csv_delimiter
        if sheet_name:
            raise ValueError("Pemilihan sheet hanya berlaku untuk XLSX.")
        header, header_row = [], 0
        text = path.open("r", encoding=encoding, newline="")
        try:
            reader = csv.reader(text, dialect, delimiter=delimiter)
            for number, row in enumerate(reader, start=1):
                if (selected_header_row is not None and number == selected_header_row) or (selected_header_row is None and header_matches(row)):
                    header, header_row = row, number
                    break
                if number >= (selected_header_row or 20):
                    break
            if not header:
                raise ValueError("Baris header yang dipilih tidak ditemukan atau kosong." if selected_header_row else "Header nominatif yang diwajibkan tidak ditemukan dalam 20 baris pertama.")
        except Exception:
            text.close()
            raise

        def csv_data_rows():
            for number, row in enumerate(reader, start=header_row + 1):
                yield number, row

        return header, _ClosingIter(csv_data_rows(), text.close), None, header_row
    elif path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        def outstanding_sheet(book):
            available = [name for name in book.sheetnames if not HAPUS_BUKU_RE.search(name)]
            if not available:
                raise ValueError("Workbook hanya berisi sheet Hapus Buku; pilih file outstanding.")
            if sheet_name:
                if sheet_name not in available:
                    raise ValueError("Sheet yang dipilih tidak tersedia atau merupakan Hapus Buku.")
                return book[sheet_name]
            selected = next((name for name in available if "outstanding" in name.casefold() or "pendanaan" in name.casefold()), None)
            return book[selected or (book.active.title if book.active.title in available else available[0])]

        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = outstanding_sheet(workbook)
            sheet_title = sheet.title
            row_iter = enumerate(sheet.iter_rows(values_only=True), start=1)
            header, header_row = [], 0
            limit_row = selected_header_row or 20
            for number, row in row_iter:
                values = [str(value) if value is not None else "" for value in row]
                if (selected_header_row is not None and number == selected_header_row) or (selected_header_row is None and header_matches(values)):
                    header, header_row = values, number
                    break
                if number >= limit_row:
                    break
            if not header:
                raise ValueError("Baris header yang dipilih tidak ditemukan atau kosong." if selected_header_row else "Header nominatif yang diwajibkan tidak ditemukan dalam 20 baris pertama.")
        except Exception:
            workbook.close()
            raise

        def xlsx_data_rows():
            for number, row in row_iter:
                yield number, [value if value is not None else "" for value in row]

        return header, _ClosingIter(xlsx_data_rows(), workbook.close), sheet_title, header_row
    else:
        raise ValueError("Format tidak didukung")


def parse_number(value: Any, locale: str = 'auto') -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, float):
        try:
            parsed = Decimal(str(value))
            return parsed if parsed.is_finite() else None
        except InvalidOperation:
            return None
    text = value.strip() if isinstance(value, str) else str(value).strip()
    if not text:
        return None
    text = text.replace(" ", "")
    if locale == 'id':
        if not ID_NUM_RE.fullmatch(text):
            return None
        text = text.replace('.', '').replace(',', '.')
    elif locale == 'en':
        if not EN_NUM_RE.fullmatch(text):
            return None
        text = text.replace(',', '')
    elif "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif "," in text:
        text = text.replace(",", "") if GROUP_COMMA_RE.fullmatch(text) else text.replace(",", ".")
    elif "." in text and GROUP_DOT_RE.fullmatch(text):
        text = text.replace(".", "")
    try:
        parsed = Decimal(text)
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def parse_amount(value: Any, locale: str = 'auto') -> Decimal | None:
    parsed = parse_number(value, locale)
    if parsed is None or abs(parsed) >= Decimal('1e22'):
        return None
    try:
        return parsed if parsed == parsed.quantize(Decimal('0.01')) else None
    except InvalidOperation:
        return None


def parse_dpd(value: Any, locale: str = 'auto') -> int | None:
    parsed = parse_number(value, locale)
    if parsed is None or parsed != parsed.to_integral_value() or parsed < 0 or parsed > 2**63 - 1:
        return None
    return int(parsed)


def parse_kol(value: Any, locale: str = 'auto') -> int | None:
    if isinstance(value, str):
        label = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        if label in KOL_TEXT_CODES:
            return KOL_TEXT_CODES[label]
    parsed = parse_number(value, locale)
    return int(parsed) if parsed in (1, 2, 3, 4, 5) else None


INSTALLMENT_TYPE_LABELS = {
    "10": "Flat Installment",
    "20": "Bullet Payment",
    "30": "Tadpole",
    "40": "Non Installment",
    "99": "Lainnya",
}


def installment_type_label(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    label = INSTALLMENT_TYPE_LABELS.get(text)
    if label:
        return label
    try:
        number = Decimal(text)
        if number == number.to_integral_value():
            return INSTALLMENT_TYPE_LABELS.get(str(int(number)), text)
    except InvalidOperation:
        pass
    return text


def _parse_birth_date(value: str) -> date | None:
    text = value.strip()
    if not text:
        return None
    head = text[:10]
    try:
        return date.fromisoformat(head)
    except ValueError:
        pass
    for sep in ("/", "-"):
        parts = head.split(sep)
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            a, b, c = (int(p) for p in parts)
            try:
                if len(parts[0]) == 4:
                    return date(a, b, c)
                if len(parts[2]) == 4:
                    return date(c, b, a)
            except ValueError:
                return None
    return None


def borrower_identity_hash(identity: str | None, birth_date: str | None) -> tuple[str | None, str | None]:
    value = (identity if isinstance(identity, str) else str(identity or "")).strip()
    if not NIK_RE.fullmatch(value) or value[:6] == "000000":
        return None, None
    raw_day, month, year = int(value[6:8]), int(value[8:10]), int(value[10:12])
    day = raw_day - 40 if 41 <= raw_day <= 71 else raw_day if 1 <= raw_day <= 31 else 0
    if not day or not 1 <= month <= 12:
        return None, None
    max_day = 29 if month == 2 and year % 4 == 0 else MONTH_DAYS[month]
    if day > max_day:
        return None, None
    if birth_date:
        born = _parse_birth_date(birth_date)
        if born is not None and (born.day, born.month, born.year % 100) != (day, month, year):
            return None, None
    return hmac.new(MATCH_KEY, value.encode("ascii"), hashlib.sha256).hexdigest(), f"••••{value[-4:]}"


@app.post("/api/v1/imports/commit")
def imports_commit(payload: CommitRequest):
    return _commit_import(payload)


def _commit_import(payload: CommitRequest, cancel: threading.Event | None = None, progress=None):
    results = []
    affected_periods: set[date] = set()
    batch_hashes: set[str] = set()
    for index, meta in enumerate(payload.files):
        if cancel and cancel.is_set():
            results.extend({"file_name": Path(item.path).name, "status": "cancelled", "message": "Dibatalkan"} for item in payload.files[index:])
            break
        if progress:
            progress(index, len(payload.files), Path(meta.path).name)
        item = safe_candidate(meta.path)
        if item["status"] != "ready":
            results.append({"file_name": Path(meta.path).name, "status": "failed", "message": item["message"]})
            continue
        source = Path(meta.path)
        rows = None
        staged_path = None
        try:
            stat_before = source.stat()
            if item["sha256"] != meta.expected_sha256:
                raise ValueError("File berubah sejak tahap pemeriksaan. Pindai dan validasi ulang sebelum impor.")
            file_id, submission_id = str(uuid.uuid4()), str(uuid.uuid4())
            digest = item["sha256"]
            if digest in batch_hashes:
                raise ValueError("Isi file duplikat di dalam batch. Pilih salah satu file atau tinjau ulang sumbernya.")
            with DB_LOCK, database_connection() as db:
                if db.execute("SELECT 1 FROM submissions WHERE sha256=? LIMIT 1", [digest]).fetchone():
                    raise ValueError("Isi file sudah diimpor dalam sesi ini.")
                if meta.replaces_submission_id:
                    previous = db.execute("SELECT platform_name, reporting_period, status FROM submissions WHERE submission_id=?", [str(meta.replaces_submission_id)]).fetchone()
                    if not previous or previous[2] != 'committed' or previous[0] != meta.platform_name or previous[1] != meta.reporting_period:
                        raise ValueError("Submission pengganti tidak aktif atau platform/periode tidak sesuai.")
            headers, rows, source_sheet, detected_header_row = iter_source_rows(source, meta.sheet_name, meta.header_row, meta.format)
            mapping = map_columns(headers, meta.column_mapping)
            missing = REQUIRED_HEADERS - set(mapping)
            if missing:
                raise ValueError("Kolom wajib tidak ditemukan: " + ", ".join(sorted(missing)))
            count = 0
            source_rows = 0
            null_marker = f"__NULL_{uuid.uuid4().hex}__"
            with ExitStack() as stack:
                staged = stack.enter_context(tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=STAGING_DIR, delete=False))
                staged_path = Path(staged.name)
                csv_writer = csv.writer(staged, lineterminator="\n")
                def write_row(row):
                    csv_writer.writerow([null_marker if value is None else value for value in row])
                platform_clean = meta.platform_name.strip()
                source_name = source.name
                period_val = meta.reporting_period
                locale = meta.format.number_locale
                idx_lender_id = mapping.get("lender_id")
                idx_lender_ident = mapping.get("lender_identity_no")
                idx_lender_name = mapping.get("lender_name")
                idx_ident = mapping.get("borrower_identity_no")
                idx_birth = mapping.get("borrower_birth_date")
                idx_bname = mapping.get("borrower_name")
                idx_loan_id = mapping.get("loan_id")
                idx_contract = mapping.get("contract_no")
                idx_grade = mapping.get("credit_grade")
                idx_installment = mapping.get("installment_type_code")
                idx_platform_fee = mapping.get("platform_fee_amount")
                idx_lender_interest = mapping.get("lender_interest_amount")
                idx_principal = mapping.get("principal_amount")
                idx_tenor = mapping.get("tenor_value")
                idx_dpd = mapping.get("days_past_due")
                idx_amt = mapping.get("outstanding_amount")
                idx_kol = mapping.get("quality_code")

                def _str_val(values, n_vals, idx):
                    if idx is not None and idx < n_vals:
                        v = values[idx]
                        if v not in (None, ""):
                            if isinstance(v, float) and v.is_integer():
                                return str(int(v))
                            return v.strip() if isinstance(v, str) else str(v).strip()
                    return None

                with closing(rows):
                    for row_no, values in rows:
                        if cancel and row_no % 1000 == 0 and cancel.is_set():
                            raise ImportCancelled()
                        if not _row_has_data(values):
                            continue
                        source_rows += 1
                        n_vals = len(values)
                        identity_value = _str_val(values, n_vals, idx_ident)
                        birth_value = _str_val(values, n_vals, idx_birth)
                        match_key, borrower_ref = borrower_identity_hash(identity_value, birth_value)
                        amount = parse_amount(values[idx_amt] if idx_amt is not None and idx_amt < n_vals else None, locale)
                        dpd = parse_dpd(values[idx_dpd] if idx_dpd is not None and idx_dpd < n_vals else None, locale)
                        kol = parse_kol(values[idx_kol] if idx_kol is not None and idx_kol < n_vals else None, locale)
                        write_row((
                            submission_id, row_no, platform_clean,
                            _str_val(values, n_vals, idx_lender_id),
                            _str_val(values, n_vals, idx_lender_ident),
                            _str_val(values, n_vals, idx_lender_name),
                            match_key, borrower_ref, identity_value,
                            _str_val(values, n_vals, idx_bname),
                            _str_val(values, n_vals, idx_loan_id),
                            _str_val(values, n_vals, idx_contract),
                            _str_val(values, n_vals, idx_grade),
                            dpd, amount, kol, source_name, period_val,
                            _str_val(values, n_vals, idx_installment),
                            parse_amount(values[idx_platform_fee], locale) if idx_platform_fee is not None and idx_platform_fee < n_vals else None,
                            parse_amount(values[idx_lender_interest], locale) if idx_lender_interest is not None and idx_lender_interest < n_vals else None,
                            parse_amount(values[idx_principal], locale) if idx_principal is not None and idx_principal < n_vals else None,
                            _str_val(values, n_vals, idx_tenor),
                        ))
                        count += 1
            stat_after = source.stat()
            if (stat_before.st_size, stat_before.st_mtime_ns) != (stat_after.st_size, stat_after.st_mtime_ns):
                raise ValueError("File berubah saat proses impor. Pindai ulang file sebelum melanjutkan.")
            if not count:
                raise ValueError("Tidak ada baris data yang dapat diimpor.")
            with DB_LOCK, database_connection() as db:
                if db.execute("SELECT 1 FROM submissions WHERE sha256=? LIMIT 1", [digest]).fetchone():
                    raise ValueError("Isi file sudah diimpor dalam sesi ini.")
                db.execute("BEGIN TRANSACTION")
                try:
                    if meta.replaces_submission_id:
                        previous = db.execute("SELECT platform_name, reporting_period, status FROM submissions WHERE submission_id=?", [str(meta.replaces_submission_id)]).fetchone()
                        if not previous or previous[2] != 'committed' or previous[0] != meta.platform_name or previous[1] != meta.reporting_period:
                            raise ValueError("Submission pengganti tidak aktif atau platform/periode tidak sesuai.")
                    db.execute(f"COPY loans FROM ? (FORMAT CSV, AUTO_DETECT false, HEADER false, ESCAPE '\"', NULL '{null_marker}')", [str(staged_path)])
                    db.execute("INSERT INTO source_files VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?, current_timestamp)",
                        [file_id, str(source), source.name, source.name, stat_after.st_size, digest, meta.reporting_period, meta.platform_name.strip()])
                    if meta.replaces_submission_id:
                        db.execute("UPDATE submissions SET status='superseded' WHERE submission_id=?", [str(meta.replaces_submission_id)])
                    db.execute("UPDATE analysis_runs SET status='stale' WHERE reporting_period=? AND status='completed'", [meta.reporting_period])
                    db.execute("""INSERT INTO submissions(submission_id, file_id, reporting_period, platform_name, sha256,
                        source_rows, accepted_rows, status, created_at, replaces_submission_id, import_options)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'committed', current_timestamp, ?, ?)""",
                        [submission_id, file_id, meta.reporting_period, meta.platform_name.strip(), digest, source_rows, count,
                         str(meta.replaces_submission_id) if meta.replaces_submission_id else None,
                         json.dumps({'sheet_name': source_sheet, 'header_row': detected_header_row, 'column_mapping': mapping, 'format': meta.format.model_dump()})])
                    db.execute("INSERT INTO audit_events VALUES (?, 'import_committed', ?, current_timestamp)",
                        [str(uuid.uuid4()), json.dumps({"file_name": source.name, "rows": count, "period": meta.reporting_period.isoformat()})])
                    if cancel and cancel.is_set():
                        raise ImportCancelled()
                    db.execute("COMMIT")
                except Exception:
                    db.execute("ROLLBACK")
                    raise
            results.append({"file_name": source.name, "status": "committed", "rows": count, "submission_id": submission_id})
            invalidate_dashboard_result_cache()
            batch_hashes.add(digest)
            affected_periods.add(meta.reporting_period.replace(day=1))
        except ImportCancelled:
            if hasattr(rows, 'close'):
                rows.close()
            results.append({"file_name": source.name, "status": "cancelled", "message": "Dibatalkan; file tidak disimpan."})
        except Exception as exc:
            if hasattr(rows, 'close'):
                rows.close()
            message = "Data tidak dapat disimpan. Periksa format dan rentang nilai pada file." if isinstance(exc, duckdb.Error) else str(exc)[:300]
            results.append({"file_name": source.name, "status": "failed", "message": message})
        finally:
            if staged_path is not None:
                staged_path.unlink(missing_ok=True)
    for period in sorted(affected_periods):
        run_analysis(period)
    return {"items": results, "committed": sum(item["status"] == "committed" for item in results),
            "failed": sum(item["status"] == "failed" for item in results),
            "cancelled": sum(item["status"] == "cancelled" for item in results),
            "analysis_periods": [period.isoformat() for period in sorted(affected_periods)]}


@app.post("/api/v1/jobs/import")
def start_import_job(payload: CommitRequest):
    job_id = str(uuid.uuid4())
    cancel = threading.Event()
    with JOB_LOCK:
        JOBS[job_id] = {"status": "queued", "completed": 0, "total": len(payload.files), "current_file": None,
                        "result": None, "error": None, "cancel_event": cancel}

    def update_progress(completed, total, name):
        with JOB_LOCK:
            JOBS[job_id].update(status="running", completed=completed, total=total, current_file=name)

    def worker():
        try:
            result = _commit_import(payload, cancel, update_progress)
            with JOB_LOCK:
                JOBS[job_id].update(status="cancelled" if result['cancelled'] else "completed", result=result,
                                    completed=len(payload.files), current_file=None)
        except Exception:
            with JOB_LOCK:
                JOBS[job_id].update(status="failed", error="Impor atau analisis gagal. Periksa data sesi sebelum mencoba kembali.", current_file=None)

    JOB_EXECUTOR.submit(worker)
    return {"job_id": job_id}


@app.get("/api/v1/jobs/{job_id}")
def import_job_status(job_id: uuid.UUID):
    with JOB_LOCK:
        job = JOBS.get(str(job_id))
        if job is None:
            raise HTTPException(404, "Job tidak ditemukan.")
        return {key: value for key, value in job.items() if key != "cancel_event"}


@app.post("/api/v1/jobs/{job_id}/cancel")
def cancel_import_job(job_id: uuid.UUID):
    with JOB_LOCK:
        job = JOBS.get(str(job_id))
        if job is None:
            raise HTTPException(404, "Job tidak ditemukan.")
        if job["status"] in {'queued', 'running'}:
            job['cancel_event'].set()
        return {"status": job["status"]}


def run_analysis(reporting_period: date, platforms: list[str] | None = None) -> dict[str, Any]:
    names = sorted(set(selected_platforms(json.dumps(platforms or []))))
    platforms_json = json.dumps(names, ensure_ascii=False, separators=(',', ':'))
    with DB_LOCK, database_connection() as db:
        input_fingerprint = db.execute("""SELECT md5(string_agg(platform_name || ':' || sha256 || ':' || submission_id::VARCHAR || ':' || mutation_seq::VARCHAR, '|' ORDER BY platform_name, sha256, submission_id))
            FROM submissions WHERE reporting_period = ? AND status = 'committed'
            AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))""", [reporting_period, bool(names), names]).fetchone()[0] or hashlib.sha256(b"").hexdigest()
        existing = db.execute("SELECT run_id, summary_json FROM analysis_runs WHERE reporting_period=? AND platforms_json=? AND input_fingerprint=? AND status='completed'", [reporting_period, platforms_json, input_fingerprint]).fetchone()
        if existing:
            return {"run_id": str(existing[0]), "reused": True}
        run_id = str(uuid.uuid4())
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("INSERT INTO analysis_runs(run_id, reporting_period, status, input_fingerprint, platforms_json) VALUES (?, ?, 'running', ?, ?)",
                       [run_id, reporting_period, input_fingerprint, platforms_json])
            db.execute("""INSERT INTO analysis_run_inputs SELECT ?, s.submission_id, s.platform_name, s.sha256, f.file_name, s.mutation_seq
                FROM submissions s JOIN source_files f ON f.file_id=s.file_id WHERE s.reporting_period=? AND s.status='committed'
                AND (NOT ? OR s.platform_name IN (SELECT UNNEST(?::VARCHAR[])))""", [run_id, reporting_period, bool(names), names])
            rows = db.execute("""SELECT platform_name, count(*), sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0),
                sum(CASE WHEN days_past_due > 90 THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0),
                sum(CASE WHEN quality_code IN (3,4,5) THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0),
                sum(CASE WHEN quality_code IN (1,2,3,4,5) THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0)
                FROM current_loans WHERE reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[]))) GROUP BY platform_name""", [reporting_period, bool(names), names]).fetchall()
            summary = [{"platform_name": name, "loan_rows": count, "outstanding_amount": str(total) if total is not None else None,
                        "twp90_amount": str(twp) if twp is not None else None, "npf_gross_amount": str(npf) if npf is not None else None,
                        "valid_kol_outstanding": str(valid) if valid is not None else None} for name, count, total, twp, npf, valid in rows]
            db.execute("UPDATE analysis_runs SET status='completed', summary_json=?, completed_at=current_timestamp WHERE run_id=?",
                       [json.dumps(summary), run_id])
            db.execute("INSERT INTO audit_events VALUES (?, 'analysis_completed', ?, current_timestamp)",
                       [str(uuid.uuid4()), json.dumps({"period": reporting_period.isoformat(), "run_id": run_id})])
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
    return {"run_id": run_id, "reused": False}


@app.post("/api/v1/analysis-runs")
def start_analysis(payload: AnalysisRequest):
    names = selected_platforms(json.dumps(payload.platforms))
    with DB_LOCK, database_connection() as db:
        if not db.execute("SELECT count(*) FROM submissions WHERE status='committed' AND reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))", [payload.reporting_period, bool(names), names]).fetchone()[0]:
            raise HTTPException(400, "Belum ada submission untuk periode dan platform ini.")
    return run_analysis(payload.reporting_period, names)


@app.get("/api/v1/analysis-runs")
def analysis_history(reporting_period: date, platforms_json: str = ""):
    names = sorted(set(selected_platforms(platforms_json)))
    scope = json.dumps(names, ensure_ascii=False, separators=(',', ':'))
    with DB_LOCK, database_connection() as db:
        rows = db.execute("""SELECT run_id, status, started_at, completed_at FROM analysis_runs
                             WHERE reporting_period=? AND platforms_json=? ORDER BY started_at DESC LIMIT 20""", [reporting_period, scope]).fetchall()
    return {"items": [{"run_id": str(row[0]), "status": row[1],
                        "started_at": row[2].isoformat() + 'Z' if row[2] else None,
                        "completed_at": row[3].isoformat() + 'Z' if row[3] else None} for row in rows]}


@app.get("/api/v1/analysis-runs/{run_id}")
def analysis_detail(run_id: uuid.UUID):
    with DB_LOCK, database_connection() as db:
        run = db.execute("SELECT reporting_period, status, platforms_json, input_fingerprint, summary_json FROM analysis_runs WHERE run_id=?", [str(run_id)]).fetchone()
        if not run:
            raise HTTPException(404, "Analisis tidak ditemukan.")
        rows = db.execute("SELECT submission_id, platform_name, sha256, file_name, mutation_seq FROM analysis_run_inputs WHERE run_id=? ORDER BY platform_name, file_name", [str(run_id)]).fetchall()
    return {"run_id": str(run_id), "reporting_period": run[0].isoformat(), "status": run[1],
            "platforms": json.loads(run[2]), "input_fingerprint": run[3], "summary": json.loads(run[4]) if run[4] else None,
            "inputs": [{"submission_id": str(row[0]), "platform_name": row[1], "sha256": row[2], "file_name": row[3], "mutation_seq": row[4]} for row in rows]}


def selected_platforms(value: str) -> list[str]:
    if not value:
        return []
    try:
        names = json.loads(value)
    except (TypeError, ValueError):
        raise HTTPException(422, "Pilihan platform tidak valid.")
    if not isinstance(names, list) or len(names) > 1000 or any(not isinstance(name, str) or not name or len(name) > 120 for name in names):
        raise HTTPException(422, "Pilihan platform tidak valid.")
    return names


def _dashboard_summary_db(db, reporting_period: date, names: list[str]):
    rows = db.execute("""SELECT platform_name, count(*) AS loan_rows,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0) AS outstanding,
        sum(CASE WHEN days_past_due > 90 THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0) AS twp90,
        sum(CASE WHEN quality_code IN (3,4,5) THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0) AS npf,
        sum(CASE WHEN quality_code IN (1,2,3,4,5) THEN outstanding_amount ELSE 0 END) FILTER (WHERE outstanding_amount >= 0) AS valid_kol,
        count(*) FILTER (WHERE days_past_due IS NULL) AS missing_dpd,
        count(*) FILTER (WHERE quality_code IS NULL) AS missing_kol,
        count(*) FILTER (WHERE outstanding_amount IS NULL) AS missing_amount,
        count(*) FILTER (WHERE outstanding_amount < 0) AS negative_amount,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 1) AS q1,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 2) AS q2,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 3) AS q3,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 4) AS q4,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 5) AS q5,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due = 0) AS d0,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due BETWEEN 1 AND 30) AS d1,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due BETWEEN 31 AND 60) AS d2,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due BETWEEN 61 AND 90) AS d3,
        sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due > 90) AS d4
        FROM current_loans WHERE reporting_period = ? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))
        GROUP BY platform_name ORDER BY platform_name""", [reporting_period, bool(names), names]).fetchall()
    platforms = []
    for (name, count, outstanding, twp90, npf, valid_kol, missing_dpd, missing_kol, missing_amount, negative_amount,
         q1, q2, q3, q4, q5, d0, d1, d2, d3, d4) in rows:
        quality_codes = [{"label": str(code), "outstanding_amount": float(amount or 0)}
                         for code, amount in ((1, q1), (2, q2), (3, q3), (4, q4), (5, q5)) if amount is not None]
        dpd_buckets = [{"bucket": bucket, "outstanding_amount": float(amount or 0)}
                       for bucket, amount in (("0", d0), ("1–30", d1), ("31–60", d2), ("61–90", d3), (">90", d4)) if amount is not None]
        platforms.append({"platform_name": name, "loan_rows": count, "outstanding_amount": float(outstanding) if outstanding is not None else None,
            "twp90_amount": float(twp90) if twp90 is not None else None, "twp90_percent": float(twp90 / outstanding * 100) if outstanding and twp90 is not None else None,
            "npf_gross_amount": float(npf) if npf is not None else None, "npf_valid_outstanding": float(valid_kol) if valid_kol is not None else None,
            "npf_gross_percent": float(npf / valid_kol * 100) if valid_kol else None,
            "quality_codes": quality_codes,
            "dpd_buckets": dpd_buckets,
            "missing_dpd_rows": missing_dpd, "missing_kol_rows": missing_kol,
            "missing_amount_rows": missing_amount, "negative_amount_rows": negative_amount})
    return {"reporting_period": reporting_period.isoformat(), "platforms": platforms}


@app.get("/api/v1/dashboard/summary")
def dashboard_summary(reporting_period: date, platforms_json: str = ""):
    names = selected_platforms(platforms_json)
    with DB_LOCK, database_connection() as db:
        return _dashboard_summary_db(db, reporting_period, names)


def _grade_me_summary_db(db, reporting_period: date, platform_name: str) -> dict[str, Any]:
    rows = db.execute("""WITH parsed AS (
            SELECT regexp_extract(upper(trim(coalesce(credit_grade, ''))), '^([A-E])', 1) AS grade,
                outstanding_amount, quality_code, days_past_due,
                platform_fee_amount, lender_interest_amount, principal_amount,
                TRY_CAST(CASE
                    WHEN regexp_matches(replace(trim(coalesce(tenor_value, '')), ' ', ''), '^[+-]?\\d+(?:\\.\\d+)?$')
                        THEN replace(trim(tenor_value), ' ', '')
                    WHEN regexp_matches(replace(trim(coalesce(tenor_value, '')), ' ', ''), '^[+-]?\\d+,\\d+$')
                        THEN replace(replace(trim(tenor_value), ' ', ''), ',', '.')
                    ELSE NULL END AS DOUBLE) AS tenor_days
            FROM current_loans
            WHERE reporting_period=? AND platform_name=?
              AND regexp_matches(upper(trim(coalesce(credit_grade, ''))), '^[A-E]')
        )
        SELECT grade,
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 1), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 2), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 3), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 4), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code = 5), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND days_past_due > 90), 0),
            coalesce(sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0 AND quality_code IN (3,4,5)), 0),
            coalesce(sum(CASE WHEN platform_fee_amount IS NOT NULL AND lender_interest_amount IS NOT NULL
                               AND principal_amount > 0 AND tenor_days IS NOT NULL AND tenor_days > 0
                              THEN ((CAST(platform_fee_amount AS DOUBLE) + CAST(lender_interest_amount AS DOUBLE))
                                    / (CAST(principal_amount AS DOUBLE) * tenor_days) * 100.0) END), 0.0),
            count(CASE WHEN platform_fee_amount IS NOT NULL AND lender_interest_amount IS NOT NULL
                         AND principal_amount > 0 AND tenor_days IS NOT NULL AND tenor_days > 0 THEN 1 END)
        FROM parsed GROUP BY grade""", [reporting_period, platform_name]).fetchall()
    by_grade = {row[0]: row for row in rows}
    result = []
    for letter in "ABCDE":
        row = by_grade.get(letter)
        if not row:
            result.append({
                "grade": letter, "average_me_percent": None, "me_contract_count": 0, "total_outstanding": 0.0,
                "kol_shares": {str(code): None for code in range(1, 6)},
                "twp90_amount": 0.0, "twp90_percent": None, "npf_amount": 0.0, "npf_percent": None,
            })
            continue
        _, total, k1, k2, k3, k4, k5, twp90, npf, me_total, me_count = row
        kol_amounts = {1: k1, 2: k2, 3: k3, 4: k4, 5: k5}
        valid_kol = k1 + k2 + k3 + k4 + k5
        result.append({
            "grade": letter,
            "average_me_percent": float(me_total / me_count) if me_count else None,
            "me_contract_count": int(me_count),
            "total_outstanding": float(total),
            "kol_shares": {
                str(code): float(amount * 100 / total) if total else None
                for code, amount in kol_amounts.items()
            },
            "twp90_amount": float(twp90),
            "twp90_percent": float(twp90 * 100 / total) if total else None,
            "npf_amount": float(npf),
            "npf_percent": float(npf * 100 / valid_kol) if valid_kol else None,
        })
    return {"reporting_period": reporting_period.isoformat(), "platform_name": platform_name, "items": result,
            "me_formula": "(Biaya Platform + Bunga Pemberi Dana) / (Pokok Pendanaan × Tenor Hari) × 100%"}


@app.get("/api/v1/dashboard/grade-me")
def grade_me_summary(reporting_period: date, platform_name: str):
    """Per-platform grade table. ME follows the supplied formula as written."""
    if reporting_period.day != 1:
        raise HTTPException(400, "Periode harus dimulai pada tanggal pertama bulan.")
    key = (str(DB_PATH), "grade_me", reporting_period, platform_name)
    def loader():
        with DB_LOCK, database_connection() as db:
            return _grade_me_summary_db(db, reporting_period, platform_name)
    return cached_dashboard_result(key, loader)


@app.get("/api/v1/dashboard/borrower-exposures")
def borrower_exposures(reporting_period: date, limit: int = 50, offset: int = 0, search: str = "", criterion: str = "all", criteria_json: str = "", platforms_json: str = ""):
    names = selected_platforms(platforms_json)
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    key = (str(DB_PATH), "borrowers", reporting_period, tuple(names), limit, offset, search.strip().casefold()[:100], criterion, criteria_json)
    return cached_dashboard_result(key, lambda: _borrower_exposures_db(
        reporting_period, limit, offset, search, criterion, criteria_json, names))


def _borrower_filter_clause(reporting_period: date, search: str, selected_criteria: list[str], names: list[str]) -> tuple[list[Any], list[Any], str]:
    criteria = {
        "platforms_gt3": "b.positive_platforms>3",
        "outstanding_gt_100m": "b.total_amount>100000000",
        "kol_3_5": "b.has_bad_kol",
        "quality_different": "(b.within_difference OR (b.quality_platforms>1 AND b.code_count>1))",
        "within_platform_difference": "b.within_difference",
        "across_platform_difference": "b.quality_platforms>1 AND b.code_count>1",
    }
    if len(selected_criteria) > len(criteria) or any(not isinstance(item, str) or item not in criteria for item in selected_criteria):
        raise HTTPException(status_code=422, detail="Filter borrower tidak dikenal.")
    predicates = []
    base_params: list[Any] = [reporting_period, bool(names), names]
    params: list[Any] = []
    if selected_criteria:
        predicates.append("(" + " AND ".join(criteria[item] for item in dict.fromkeys(selected_criteria)) + ")")
    query = search.strip().casefold()[:100]
    if query:
        predicates.append("(lower(coalesce(b.borrower_name,'')) LIKE ? OR lower(coalesce(b.borrower_ref,'')) LIKE ? OR EXISTS (SELECT 1 FROM current_loans x WHERE x.borrower_match_key=b.match_key AND x.reporting_period=? AND (NOT ? OR x.platform_name IN (SELECT UNNEST(?::VARCHAR[]))) AND (lower(x.platform_name) LIKE ? OR lower(coalesce(x.borrower_identity_no,'')) LIKE ?)))")
        params.extend([f"%{query}%", f"%{query}%", reporting_period, bool(names), names, f"%{query}%", f"%{query}%"])
    return base_params, params, (" WHERE " + " AND ".join(predicates) if predicates else "")


_BORROWER_BASE_SQL = """WITH borrower_platform AS (
        SELECT borrower_match_key AS match_key, platform_name, min(borrower_ref) AS borrower_ref, min(borrower_identity_no) AS borrower_identity_no, min(borrower_name) AS borrower_name,
            sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0) AS amount,
            count(*) AS loan_count, bool_or(quality_code IN (3,4,5)) AS has_bad_kol,
            count(DISTINCT quality_code) AS kol_count,
            list_sort(list_distinct(list(quality_code) FILTER (WHERE quality_code IS NOT NULL))) AS quality_codes
        FROM current_loans WHERE reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[]))) AND borrower_match_key IS NOT NULL
        GROUP BY borrower_match_key, platform_name
    ), borrower_summary AS (
        SELECT match_key, min(borrower_ref) AS borrower_ref, min(borrower_identity_no) AS borrower_identity_no, min(borrower_name) AS borrower_name, sum(amount) AS total_amount,
            count(*) FILTER (WHERE coalesce(amount,0)>0) AS positive_platforms,
            bool_or(has_bad_kol) AS has_bad_kol, sum(kol_count) AS per_platform_kol_count,
            bool_or(kol_count>1) AS within_difference,
            count(*) FILTER (WHERE quality_codes IS NOT NULL AND len(quality_codes)>0) AS quality_platforms,
            len(list_distinct(flatten(list(quality_codes)))) AS code_count,
            list(struct_pack(platform_name := platform_name, amount := amount, loan_count := loan_count, quality_codes := quality_codes)) AS platforms
        FROM borrower_platform GROUP BY match_key
    )
    SELECT b.match_key, b.borrower_name, b.total_amount, b.positive_platforms, b.has_bad_kol,
        b.code_count, b.platforms, b.borrower_ref, b.borrower_identity_no, b.within_difference, b.quality_platforms
    FROM borrower_summary b
    WHERE (b.positive_platforms>3 OR b.total_amount>100000000 OR b.has_bad_kol OR (b.per_platform_kol_count>0 AND b.code_count>1))"""


def _borrower_row_flags(platforms_count: int, amount: Any, has_bad: bool, platform_rows: list[dict[str, Any]], within_sql: bool) -> tuple[bool, bool, bool, dict[str, bool]]:
    sets = [set(str(code) for code in (item["quality_codes"] or [])) for item in platform_rows]
    within_difference = bool(within_sql)
    across_difference = any(a != b for i, left in enumerate(sets) for right in sets[i + 1:] if left and right for a in left for b in right)
    quality_difference = within_difference or across_difference
    flags = {
        "platforms_gt3": platforms_count > 3,
        "outstanding_gt_100m": (amount or 0) > 100000000,
        "kol_3_5": bool(has_bad),
        "quality_different": quality_difference,
        "within_platform_difference": within_difference,
        "across_platform_difference": across_difference,
    }
    return within_difference, across_difference, quality_difference, flags


def _borrower_exposures_db(reporting_period: date, limit: int, offset: int, search: str, criterion: str, criteria_json: str, names: list[str]):
    try:
        selected_criteria = json.loads(criteria_json) if criteria_json else ([] if criterion == "all" else [criterion])
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Filter borrower tidak valid.")
    if not isinstance(selected_criteria, list):
        raise HTTPException(status_code=422, detail="Filter borrower tidak dikenal.")
    base_params, params, filter_sql = _borrower_filter_clause(reporting_period, search, selected_criteria, names)
    with DB_LOCK, database_connection() as db:
        db.execute(f"CREATE OR REPLACE TEMP TABLE _borrower_base AS {_BORROWER_BASE_SQL}", base_params)
        try:
            matched_total = db.execute("SELECT count(*) FROM _borrower_base").fetchone()[0]
            total = db.execute(f"SELECT count(*) FROM _borrower_base b{filter_sql}", params).fetchone()[0] if filter_sql else matched_total
            rows = db.execute(f"SELECT match_key, borrower_name, total_amount, positive_platforms, has_bad_kol, code_count, platforms, borrower_ref, borrower_identity_no, within_difference, quality_platforms FROM _borrower_base b{filter_sql} ORDER BY b.total_amount DESC, b.match_key LIMIT ? OFFSET ?",
                              [*params, limit, offset]).fetchall()
            missing_identity_rows = db.execute("SELECT count(*) FROM current_loans WHERE reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[]))) AND borrower_match_key IS NULL", base_params).fetchone()[0]
        finally:
            db.execute("DROP TABLE IF EXISTS _borrower_base")
    items = []
    for match_key, borrower_name, amount, platforms_count, has_bad, code_count, platform_rows, borrower_ref, borrower_identity_no, within_sql, quality_platforms in rows:
        within_difference, across_difference, quality_difference, flags = _borrower_row_flags(platforms_count, amount, has_bad, platform_rows, within_sql)
        platform_items = [{"platform_name": row["platform_name"], "outstanding_amount": float(row["amount"]) if row["amount"] is not None else None,
                           "loan_count": row["loan_count"], "quality_codes": row["quality_codes"] or []} for row in platform_rows]
        items.append({"borrower_key": match_key, "borrower_ref": borrower_ref or "Tidak dapat dicocokkan",
            "borrower_identity_no": borrower_identity_no if borrower_identity_no and NIK_RE.fullmatch(str(borrower_identity_no)) else None,
            "borrower_name": borrower_name,
            "total_outstanding": float(amount) if amount is not None else None, "platform_count": platforms_count, "has_kol_3_5": bool(has_bad),
            "has_quality_variation": quality_difference, "within_platform_difference": within_difference,
            "across_platform_difference": across_difference,
            "criteria_flags": flags,
            "platforms": platform_items})
    return {"reporting_period": reporting_period.isoformat(), "items": items, "total": total, "matched_total": matched_total,
            "missing_identity_rows": missing_identity_rows, "status": "complete"}


@app.get("/api/v1/dashboard/lender-kol-distribution")
def lender_kol_distribution(reporting_period: date, platforms_json: str = "", compact: bool = False):
    names = selected_platforms(platforms_json)
    key = (str(DB_PATH), "lenders", reporting_period, tuple(names))
    result = cached_dashboard_result(key, lambda: _lender_kol_distribution(reporting_period, names))
    hidden = {"_evidence_sources"}
    if compact:
        hidden.add("items")
    return {name: value for name, value in result.items() if name not in hidden}


def _lender_kol_distribution(reporting_period: date, names: list[str]):
    with DB_LOCK, database_connection() as db:
        return _lender_kol_distribution_db(db, reporting_period, names)


def _lender_lookup_identity(alias: str) -> str:
    return f"CASE WHEN nullif(trim({alias}.lender_name), '') IS NULL AND nullif(trim({alias}.lender_id), '') IS NULL THEN nullif(trim({alias}.lender_identity_no), '') END"


def _lender_kol_distribution_db(db, reporting_period: date, names: list[str]):
    scope_params = [reporting_period, bool(names), names]
    rows = db.execute("""SELECT platform_name,
            nullif(trim(lender_name), ''), nullif(trim(lender_id), ''),
            CASE WHEN nullif(trim(lender_name), '') IS NULL AND nullif(trim(lender_id), '') IS NULL
                 THEN nullif(trim(lender_identity_no), '') END,
            quality_code, sum(outstanding_amount) FILTER (WHERE outstanding_amount >= 0), count(*),
            list_distinct(list(borrower_match_key) FILTER (WHERE borrower_match_key IS NOT NULL)),
            count(*) FILTER (WHERE outstanding_amount IS NULL)
        FROM current_loans WHERE reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))
        GROUP BY ALL""", scope_params).fetchall()
    result: dict[tuple[str, str], dict[str, Any]] = {}
    lender_borrowers: dict[tuple[str, str], set[str]] = {}
    quality_borrowers: dict[tuple[str, str, str | None], set[str]] = {}
    lender_sources: dict[tuple[str, str], set[tuple[str | None, str | None, str | None]]] = {}
    platform_totals: dict[str, float] = {}
    lender_labels: dict[tuple[str, str], dict[str, float]] = {}
    missing_lender_rows = missing_outstanding_rows = 0
    unassigned_outstanding = 0.0
    for platform, raw_name, raw_id, raw_ident, kol, amount, loans_count, borrower_keys, missing_amount_count in rows:
        key, key_type, lender_name = resolve_lender(raw_name, raw_id, raw_ident)
        group_key = (platform, key)
        lender_sources.setdefault(group_key, set()).add((raw_name, raw_id, raw_ident))
        value = float(amount or 0)
        platform_totals[platform] = platform_totals.get(platform, 0.0) + value
        labels = lender_labels.setdefault(group_key, {})
        labels[lender_name] = labels.get(lender_name, 0.0) + value
        missing_outstanding_rows += missing_amount_count
        if key_type == "unassigned":
            missing_lender_rows += loans_count
            unassigned_outstanding += value
        entry = result.get(group_key)
        if entry is None:
            opaque_ref = hmac.new(MATCH_KEY, f"{platform}\0{key}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]
            entry = {"platform_name": platform, "lender_ref": opaque_ref, "_lender_key": key, "lender_name": lender_name,
                "lender_key_type": key_type, "outstanding_amount": 0.0, "platform_outstanding": 0.0,
                "loan_count": 0, "borrower_count": 0, "_quality": {}}
            result[group_key] = entry
        entry["outstanding_amount"] += value
        entry["loan_count"] += loans_count
        code = str(kol) if kol is not None else None
        quality = entry["_quality"].setdefault(code, {"code": code, "outstanding_amount": 0.0, "loan_count": 0, "borrower_count": 0})
        quality["outstanding_amount"] += value
        quality["loan_count"] += loans_count
        for borrower_key in borrower_keys or []:
            lender_borrowers.setdefault(group_key, set()).add(borrower_key)
            quality_borrowers.setdefault((platform, key, code), set()).add(borrower_key)
    items = list(result.values())
    lender_counts: dict[str, int] = {}
    for item in items:
        item["platform_outstanding"] = platform_totals[item["platform_name"]]
        item["lender_name"] = max(lender_labels[(item["platform_name"], item["_lender_key"])].items(), key=lambda pair: pair[1])[0]
        item["borrower_count"] = len(lender_borrowers.get((item["platform_name"], item["_lender_key"]), set()))
        lender_counts[item["platform_name"]] = lender_counts.get(item["platform_name"], 0) + 1
    for item in items:
        item["lender_count"] = lender_counts[item["platform_name"]]
        item["lender_share_percent"] = item["outstanding_amount"] / item["platform_outstanding"] * 100 if item["platform_outstanding"] else None
        item["quality_codes"] = [{**quality, "borrower_count": len(quality_borrowers.get((item["platform_name"], item["_lender_key"], quality["code"]), set())),
                                   "outstanding_share_percent": quality["outstanding_amount"] / item["outstanding_amount"] * 100 if item["outstanding_amount"] else None}
                                  for quality in item.pop("_quality").values()]
    display_items = []
    evidence_sources: dict[tuple[str, str], list[tuple[str | None, str | None, str | None]]] = {}
    platform_groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        platform_groups.setdefault(item["platform_name"], []).append(item)
        group_key = (item["platform_name"], item["_lender_key"])
        evidence_sources[(item["platform_name"], item["lender_ref"])] = list(lender_sources[group_key])
    for platform, group in platform_groups.items():
        if len(group) <= 50:
            display_items.extend(group)
            continue
        visible = [item for item in group if (item["lender_share_percent"] or 0) > 1]
        others = [item for item in group if (item["lender_share_percent"] or 0) <= 1]
        display_items.extend(visible)
        if not others:
            continue
        grouped_sources: set[tuple[str | None, str | None, str | None]] = set()
        for item in others:
            grouped_sources.update(lender_sources[(platform, item["_lender_key"])])
        evidence_sources[(platform, "other")] = list(grouped_sources)
        amount = sum(item["outstanding_amount"] for item in others)
        total = others[0]["platform_outstanding"]
        qualities: dict[str | None, dict[str, Any]] = {}
        quality_borrower_keys: dict[str | None, set[str]] = {}
        borrower_keys: set[str] = set()
        for item in others:
            borrower_keys.update(lender_borrowers.get((platform, item["_lender_key"]), set()))
            for quality in item["quality_codes"]:
                entry = qualities.setdefault(quality["code"], {"code": quality["code"], "outstanding_amount": 0.0, "loan_count": 0, "borrower_count": 0})
                entry["outstanding_amount"] += quality["outstanding_amount"]
                entry["loan_count"] += quality["loan_count"]
                quality_borrower_keys.setdefault(quality["code"], set()).update(
                    quality_borrowers.get((platform, item["_lender_key"], quality["code"]), set()))
        for quality in qualities.values():
            quality["borrower_count"] = len(quality_borrower_keys[quality["code"]])
            quality["outstanding_share_percent"] = quality["outstanding_amount"] / amount * 100 if amount else None
        display_items.append({"platform_name": platform, "lender_ref": "other", "lender_name": "Lender lainnya",
            "lender_key_type": "grouped", "grouped_count": len(others), "lender_count": len(group),
            "outstanding_amount": amount, "platform_outstanding": total,
            "lender_share_percent": amount / total * 100 if total else None,
            "loan_count": sum(item["loan_count"] for item in others), "borrower_count": len(borrower_keys),
            "quality_codes": list(qualities.values())})
    for item in items:
        item.pop("_lender_key")
    return {"status": "complete", "reporting_period": reporting_period.isoformat(), "items": items, "display_items": display_items,
            "_evidence_sources": evidence_sources,
            "coverage": {"missing_lender_rows": missing_lender_rows, "unassigned_outstanding": unassigned_outstanding,
                         "missing_outstanding_rows": missing_outstanding_rows}}


def _resolve_lender_evidence_target(reporting_period: date, platform_name: str, lender_ref: str):
    names = [platform_name]
    distribution = None
    with DASHBOARD_CACHE_LOCK:
        for key, cached in reversed(DASHBOARD_RESULT_CACHE.items()):
            if len(key) < 4 or key[0] != str(DB_PATH) or key[1] != "lenders" or key[2] != reporting_period:
                continue
            if any(item["platform_name"] == platform_name
                   and hmac.compare_digest(item["lender_ref"], lender_ref)
                   for item in cached.get("display_items", [])):
                distribution = cached
                break
    if distribution is None:
        distribution_key = (str(DB_PATH), "lenders", reporting_period, tuple(names))
        distribution = cached_dashboard_result(
            distribution_key, lambda: _lender_kol_distribution(reporting_period, names))
    target = next((item for item in distribution["display_items"]
                   if item["platform_name"] == platform_name
                   and hmac.compare_digest(item["lender_ref"], lender_ref)), None)
    if target is None:
        raise HTTPException(404, "Lender tidak ditemukan pada platform dan periode ini.")
    source_rows = distribution.get("_evidence_sources", {}).get((platform_name, lender_ref), [])
    if not source_rows:
        raise HTTPException(404, "Bukti lender tidak tersedia pada periode ini.")
    return target, source_rows


@app.get("/api/v1/dashboard/lender-kol-loans")
def lender_kol_loans(reporting_period: date, platform_name: str, lender_ref: str, offset: int = 0, limit: int = 50):
    offset, limit = max(offset, 0), min(max(limit, 1), 200)
    target, source_rows = _resolve_lender_evidence_target(reporting_period, platform_name, lender_ref)
    with DB_LOCK, database_connection() as db:
        db.execute("""CREATE OR REPLACE TEMP TABLE _lender_lookup (
            raw_name VARCHAR, raw_id VARCHAR, raw_ident VARCHAR
        )""")
        db.executemany("INSERT INTO _lender_lookup VALUES (?, ?, ?)", source_rows)
        try:
            identity = _lender_lookup_identity("c")
            join_sql = f"""FROM current_loans c
                JOIN _lender_lookup l
                  ON nullif(trim(c.lender_name), '') IS NOT DISTINCT FROM l.raw_name
                 AND nullif(trim(c.lender_id), '') IS NOT DISTINCT FROM l.raw_id
                 AND {identity} IS NOT DISTINCT FROM l.raw_ident"""
            where = "c.reporting_period=? AND c.platform_name=?"
            params = [reporting_period, platform_name]
            total = target["loan_count"]
            rows = db.execute(f"""SELECT c.borrower_name, c.borrower_ref, c.borrower_identity_no, c.loan_id, c.contract_no,
                c.quality_code, c.outstanding_amount, c.source_file, c.source_row_no, c.installment_type_code,
                c.credit_grade, c.platform_fee_amount, c.lender_interest_amount, c.principal_amount, c.tenor_value
                {join_sql} WHERE {where}
                ORDER BY c.borrower_name, c.source_file, c.source_row_no LIMIT ? OFFSET ?""",
                [*params, limit, offset]).fetchall()
        finally:
            db.execute("DROP TABLE IF EXISTS _lender_lookup")
    return {"items": [{"borrower_name": row[0], "borrower_ref": row[1], "borrower_identity_no": row[2],
              "loan_id": row[3], "contract_no": row[4], "quality_code": row[5],
              "outstanding_amount": str(row[6]) if row[6] is not None else None,
              "source_file": row[7], "source_row_no": row[8], "installment_type_code": installment_type_label(row[9]),
              "credit_grade": row[10], "platform_fee_amount": str(row[11]) if row[11] is not None else None,
              "lender_interest_amount": str(row[12]) if row[12] is not None else None,
              "principal_amount": str(row[13]) if row[13] is not None else None, "tenor_value": row[14]} for row in rows],
            "total": total, "offset": offset, "limit": limit}


@app.get("/api/v1/dashboard/borrower-loans")
def borrower_loans(reporting_period: date, borrower_key: str, platforms_json: str = "", offset: int = 0, limit: int = 50):
    if not BORROWER_KEY_RE.fullmatch(borrower_key):
        raise HTTPException(422, "Identitas borrower tidak valid.")
    names = selected_platforms(platforms_json)
    offset, limit = max(offset, 0), min(max(limit, 1), 200)
    where = "reporting_period=? AND borrower_match_key=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))"
    params = [reporting_period, borrower_key, bool(names), names]
    with DB_LOCK, database_connection() as db:
        total = db.execute(f"SELECT count(*) FROM current_loans WHERE {where}", params).fetchone()[0]
        rows = db.execute(f"""SELECT platform_name, lender_name, loan_id, contract_no, quality_code,
            days_past_due, outstanding_amount, source_file, source_row_no, borrower_identity_no,
            installment_type_code, credit_grade, platform_fee_amount, lender_interest_amount,
            principal_amount, tenor_value FROM current_loans WHERE {where}
            ORDER BY platform_name, submission_id, source_row_no LIMIT ? OFFSET ?""", [*params, limit, offset]).fetchall()
    return {"total": total, "items": [{"platform_name": r[0], "lender_name": r[1], "loan_id": r[2],
        "contract_no": r[3], "quality_code": r[4], "days_past_due": r[5],
        "outstanding_amount": str(r[6]) if r[6] is not None else None, "source_file": r[7], "source_row_no": r[8],
        "borrower_identity_no": r[9], "installment_type_code": installment_type_label(r[10]),
        "credit_grade": r[11], "platform_fee_amount": str(r[12]) if r[12] is not None else None,
        "lender_interest_amount": str(r[13]) if r[13] is not None else None,
        "principal_amount": str(r[14]) if r[14] is not None else None, "tenor_value": r[15]} for r in rows]}


@app.post("/api/v1/exports/dashboard")
def export_dashboard(payload: ExportRequest):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.chart import DoughnutChart, Reference
    from openpyxl.styles import Font, PatternFill
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
    import warnings

    if payload.reporting_period.day != 1:
        raise HTTPException(400, "Periode harus dimulai pada tanggal pertama bulan.")
    platforms_json = json.dumps(payload.platforms)
    names = selected_platforms(platforms_json)
    matrix_names = selected_platforms(json.dumps(payload.matrix_platforms or []))
    destination = Path(payload.path).expanduser().resolve()
    if destination.suffix.lower() != ".xlsx" or not destination.parent.is_dir():
        raise HTTPException(400, "Pilih lokasi dan nama file XLSX yang valid.")
    if destination.is_relative_to(DATA_DIR.resolve()):
        raise HTTPException(400, "Simpan ekspor di luar direktori data sesi aplikasi.")

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="A51E25")
    title_font_16 = Font(bold=True, size=16, color="FFFFFF")
    section_font_14 = Font(bold=True, size=14, color="FFFFFF")
    hero_font_20 = Font(bold=True, size=20, color="FFFFFF")
    hero_fill = PatternFill(fill_type="solid", fgColor="23272F")

    def append(sheet, values):
        sheet.append([_safe_cell(value) for value in values])

    def filter_sheet(workbook, name, headers, header_row=1, preamble=None):
        sheet = workbook.create_sheet(name)
        sheet.freeze_panes = f"A{header_row + 1}"
        sheet.sheet_view.showGridLines = False
        preamble = preamble or []
        for index, row in enumerate(preamble):
            if index == 0 and row and str(row[0]).startswith("Dashboard2"):
                title = WriteOnlyCell(sheet, value=row[0])
                title.font = title_font_16
                title.fill = header_fill
                sheet.append([title, *[None] * (len(row) - 1)])
            else:
                append(sheet, row)
        header = []
        for value in headers:
            cell = WriteOnlyCell(sheet, value=value)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            header.append(cell)
        entry = {"sheet": sheet, "headers": headers, "header_row": header_row, "last_row": header_row}
        for _ in range(max(0, header_row - 1 - len(preamble))):
            sheet.append([])
        sheet.append(header)
        sheet.row_dimensions[header_row].height = 32
        for index, heading in enumerate(headers, 1):
            width = min(max(len(heading) + 3, 14), 34)
            if heading in {"Platform", "Lender"}:
                width = 26
            sheet.column_dimensions[get_column_letter(index)].width = width
        return entry

    def append_filtered(entry, values):
        row = []
        for heading, value in zip(entry["headers"], values):
            cell = WriteOnlyCell(entry["sheet"], value=_safe_cell(value))
            if any(token in heading.lower() for token in ("outstanding", "saldo", "nominal")):
                cell.number_format = '#,##0;[Red](#,##0);-'
            elif any(token in heading.lower() for token in ("persen", "rasio", "porsi")):
                cell.number_format = '0.00"%"'
            row.append(cell)
        entry["sheet"].append(row)
        entry["last_row"] += 1

    def write_header(sheet, headers):
        cells = []
        for value in headers:
            cell = WriteOnlyCell(sheet, value=value)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            cells.append(cell)
        sheet.append(cells)

    def finalize_filters(entries):
        for index, entry in enumerate(entries, 1):
            sheet = entry["sheet"]
            end = get_column_letter(len(entry["headers"]))
            reference = f"A{entry['header_row']}:{end}{entry['last_row']}"
            if entry["last_row"] > entry["header_row"]:
                table = Table(displayName=f"DashboardTable{index}", ref=reference)
                table._initialise_columns()
                seen_headers: dict[str, int] = {}
                for column, heading in zip(table.tableColumns, entry["headers"]):
                    name = str(heading).strip() or "Kolom"
                    seen_headers[name] = seen_headers.get(name, 0) + 1
                    column.name = name if seen_headers[name] == 1 else f"{name} ({seen_headers[name]})"
                table.tableStyleInfo = TableStyleInfo(
                    name="TableStyleMedium2", showFirstColumn=False,
                    showLastColumn=False, showRowStripes=True, showColumnStripes=False)
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message="In write-only mode you must add table columns manually")
                    sheet.add_table(table)
            else:
                sheet.auto_filter.ref = reference

    temporary = None
    try:
        with DB_LOCK, database_connection() as db:
            sources = db.execute("SELECT source_path FROM source_files").fetchall()
            if any(Path(row[0]).expanduser().resolve() == destination for row in sources):
                raise HTTPException(400, "File sumber tidak boleh ditimpa oleh ekspor.")
            workbook = Workbook(write_only=True)
            filter_entries = []
            dashboard = workbook.create_sheet("Dashboard")
            dashboard.sheet_view.showGridLines = False
            for column, width in {"A": 28, "B": 30, "C": 32, "D": 24, "E": 24, "F": 24, "G": 24, "H": 24}.items():
                dashboard.column_dimensions[column].width = width
            dashboard_row = [1]

            def dashboard_section(title):
                cell = WriteOnlyCell(dashboard, value=title)
                cell.font = section_font_14
                cell.fill = header_fill
                dashboard.append([cell])
                dashboard_row[0] += 1

            def dashboard_table(headers):
                header_row = dashboard_row[0]
                write_header(dashboard, headers)
                entry = {"sheet": dashboard, "headers": headers,
                         "header_row": header_row, "last_row": header_row}
                dashboard_row[0] += 1
                return entry

            def append_dashboard(entry, values):
                row = []
                for col_idx, (heading, value) in enumerate(zip(entry["headers"], values)):
                    cell = WriteOnlyCell(dashboard, value=_safe_cell(value))
                    lower_h = heading.lower()
                    if "outstanding" in lower_h or "total os" in lower_h or "twp 90" == lower_h or "npf" == lower_h or (heading == "Nilai" and values[0] == "Total outstanding"):
                        cell.number_format = '#,##0;[Red](#,##0);-'
                    elif heading == "Nilai" and values[0] in ("TWP 90", "NPF Gross"):
                        cell.number_format = '0.00"%"'
                    elif "rata-rata me" in lower_h:
                        cell.number_format = '0.0000"%"'
                    elif "persen" in lower_h or "rasio" in lower_h or "porsi" in lower_h or "(%)" in lower_h or lower_h.startswith("kol "):
                        cell.number_format = '0.00"%"'
                    row.append(cell)
                dashboard.append(row)
                entry["last_row"] += 1
                dashboard_row[0] += 1

            title = WriteOnlyCell(dashboard, value="Dashboard")
            title.font = hero_font_20
            title.fill = hero_fill
            dashboard.append([title])
            dashboard_row[0] += 1
            month_names = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
            dashboard.append(["Periode", f"{month_names[payload.reporting_period.month - 1]} {payload.reporting_period.year}", "Cakupan platform", ", ".join(names) if names else "Semua platform"])
            dashboard_row[0] += 1
            matrix_scope = (", ".join(matrix_names) if matrix_names else "Tidak ada platform dipilih") if payload.matrix_platforms is not None else "Semua platform"
            dashboard.append(["Platform matriks", matrix_scope])
            dashboard_row[0] += 1
            dashboard.freeze_panes = "A6"
            scope = workbook.create_sheet("Cakupan")
            scope.sheet_view.showGridLines = False
            scope.column_dimensions["A"].width = 24
            scope.column_dimensions["B"].width = 82
            append(scope, ["Periode", payload.reporting_period.isoformat()])
            append(scope, ["Cakupan", ", ".join(names) if names else "Semua platform yang diimpor dalam periode ini"])
            append(scope, ["Definisi", "TWP 90: outstanding DPD >90 hari ÷ outstanding total; NPF Gross: outstanding KOL 3–5 ÷ outstanding KOL 1–5 valid"])
            append(scope, ["Porsi lender", "Outstanding lender ÷ outstanding platform"])
            append(scope, ["Porsi outstanding KOL", "Outstanding KOL ÷ outstanding lender"])
            append(scope, ["Porsi borrower KOL", "Borrower pada KOL ÷ borrower unik lender"])
            append(scope, ["Isi ekspor", "Dashboard, cakupan, ringkasan platform, dan rincian lender/KOL. Daftar borrower dan pinjaman tidak disertakan."])
            summary_columns = ["platform_name", "loan_rows", "outstanding_amount", "twp90_amount", "twp90_percent", "npf_gross_amount", "npf_valid_outstanding", "npf_gross_percent", "missing_dpd_rows", "missing_kol_rows", "missing_amount_rows", "negative_amount_rows"]
            summary_headers = ["Platform", "Jumlah pinjaman", "Outstanding total (Rp)", "Outstanding TWP 90 (Rp)", "TWP 90 (%)", "Outstanding NPF (Rp)", "Outstanding KOL valid (Rp)", "NPF Gross (%)", "Data tanpa DPD", "Data tanpa KOL", "Data tanpa nominal", "Nominal negatif"]
            dashboard_result = _dashboard_summary_db(db, payload.reporting_period, [])
            summary_items = [item for item in dashboard_result["platforms"] if not names or item["platform_name"] in names]
            matrix_items = [item for item in dashboard_result["platforms"]
                            if payload.matrix_platforms is None or item["platform_name"] in matrix_names]
            summary_entry = filter_sheet(workbook, "Ringkasan", summary_headers)
            filter_entries.append(summary_entry)
            for item in summary_items:
                append_filtered(summary_entry, [item.get(key) for key in summary_columns])

            matrix_total = sum(item["outstanding_amount"] or 0 for item in matrix_items)
            matrix_twp90 = sum(item["twp90_amount"] or 0 for item in matrix_items)
            matrix_npf_gross = sum(item["npf_gross_amount"] or 0 for item in matrix_items)
            matrix_npf_valid = sum(item["npf_valid_outstanding"] or 0 for item in matrix_items)
            scope_json = json.dumps(sorted(set(names)), ensure_ascii=False, separators=(",", ":"))
            latest_analysis = db.execute("""SELECT status, started_at, completed_at FROM analysis_runs
                WHERE reporting_period=? AND platforms_json=? ORDER BY started_at DESC LIMIT 1""",
                [payload.reporting_period, scope_json]).fetchone()
            if not latest_analysis:
                loading = "—"
            elif latest_analysis[0] == "running":
                loading = "Sedang berjalan"
            elif latest_analysis[0] != "completed" or not latest_analysis[1] or not latest_analysis[2]:
                loading = "—"
            else:
                loading = f"{max(0, (latest_analysis[2] - latest_analysis[1]).total_seconds()) / 60:.1f}m"

            dashboard_section("Ringkasan Analisis")
            kpi_headers = ["Indikator", "Nilai", "Outstanding (Rp)", "Penjelasan"]
            kpi_entry = dashboard_table(kpi_headers)
            filter_entries.append(kpi_entry)
            for row in (
                ["Total outstanding", matrix_total, matrix_total, "Jumlah outstanding pada platform yang dipilih"],
                ["TWP 90", float(matrix_twp90 * 100 / matrix_total) if matrix_total else None, matrix_twp90, "DPD >90 hari ÷ total outstanding platform terpilih"],
                ["NPF Gross", float(matrix_npf_gross * 100 / matrix_npf_valid) if matrix_npf_valid else None, matrix_npf_gross, "KOL 3–5 ÷ KOL 1–5 valid pada platform terpilih"],
                ["Total Proses Loading", loading, None, "Durasi analisis pada periode terpilih"],
            ):
                append_dashboard(kpi_entry, row)
            dashboard_row[0] += 1

            grade_platform = matrix_names[0] if matrix_names else (summary_items[0]["platform_name"] if summary_items else None)
            if grade_platform:
                grade_me = _grade_me_summary_db(db, payload.reporting_period, grade_platform)
                dashboard_section(f"Grade, Manfaat Ekonomi, dan Kualitas Pendanaan · {grade_platform}")
                grade_headers = ["Grade", "Rata-rata ME (%/hari)", "Total OS (Rp)", "KOL 1 (%)", "KOL 2 (%)", "KOL 3 (%)", "KOL 4 (%)", "KOL 5 (%)", "TWP 90 (Rp)", "Rasio TWP 90 (%)", "NPF (Rp)", "Rasio NPF (%)"]
                grade_entry = dashboard_table(grade_headers)
                filter_entries.append(grade_entry)
                for item in grade_me["items"]:
                    append_dashboard(grade_entry, [
                        item["grade"], item["average_me_percent"], item["total_outstanding"],
                        item["kol_shares"]["1"], item["kol_shares"]["2"], item["kol_shares"]["3"],
                        item["kol_shares"]["4"], item["kol_shares"]["5"],
                        item["twp90_amount"], item["twp90_percent"], item["npf_amount"], item["npf_percent"],
                    ])
                dashboard_row[0] += 1

            dashboard_section("Perbandingan TWP 90 dan NPF")
            matrix_headers = ["Tingkat Kualitas", "Kriteria Hari", "TWP Outstanding (Rp)", "TWP Rasio (%)", "Kolektibilitas & Hari", "NPF Outstanding (Rp)", "NPF Rasio (%)"]
            matrix_entry = dashboard_table(matrix_headers)
            filter_entries.append(matrix_entry)
            grade_rows = [
                ("1. Lancar", "0", "Tepat Waktu (0 Hari)", "Kol 1 (Lancar) (Tepat Waktu (0 Hari))"),
                ("2. Dalam Perhatian Khusus (DPK)", "1–30", "1–30 Hari Kalender", "Kol 2 (Dalam Perhatian Khusus) (1–90 Hari Kalender)"),
                ("3. Kurang Lancar", "31–60", "31–60 Hari Kalender", "Kol 3 (Kurang Lancar) (91–120 Hari Kalender)"),
                ("4. Diragukan", "61–90", "61–90 Hari Kalender", "Kol 4 (Diragukan) (121–180 Hari Kalender)"),
                ("5. Macet", ">90", "Di atas 90 Hari Kalender", "Kol 5 (Macet) (Di atas 180 Hari Kalender)"),
            ]
            dpd_totals: dict[str, float] = {}
            quality_totals: dict[str, float] = {}
            for item in matrix_items:
                for row in item["dpd_buckets"]:
                    dpd_totals[row["bucket"]] = dpd_totals.get(row["bucket"], 0) + row["outstanding_amount"]
                for row in item["quality_codes"]:
                    quality_totals[row["label"]] = quality_totals.get(row["label"], 0) + row["outstanding_amount"]
            for index, (grade, bucket, twp_criteria, npf_criteria) in enumerate(grade_rows):
                twp_amount = dpd_totals.get(bucket, 0)
                kol_amount = quality_totals.get(str(index + 1), 0)
                append_dashboard(matrix_entry, [grade, twp_criteria, twp_amount,
                    float(twp_amount * 100 / matrix_total) if matrix_total else None, npf_criteria, kol_amount,
                    float(kol_amount * 100 / matrix_npf_valid) if matrix_npf_valid else None])
            matrix_label = (", ".join(matrix_names) if matrix_names else "Tidak ada platform dipilih") if payload.matrix_platforms is not None else "Semua platform"
            append_dashboard(matrix_entry, [matrix_label,
                "Semua kategori DPD", matrix_total, 100.0 if matrix_total else None,
                "KOL 1 s.d. Kol 5 valid", matrix_npf_valid, 100.0 if matrix_npf_valid else None])
            dashboard_row[0] += 1

            dashboard_section("Porsi pendanaan lender")
            dashboard_row[0] += 1
            lender_result = _lender_kol_distribution_db(db, payload.reporting_period, names)
            lender_dashboard_items = lender_result["display_items"]
            chart_specs = []
            for platform_index, item in enumerate(summary_items, 1):
                platform_name = item["platform_name"]
                platform_lenders = sorted((lender for lender in lender_dashboard_items if lender["platform_name"] == platform_name),
                    key=lambda lender: lender["outstanding_amount"], reverse=True)
                if not platform_lenders:
                    continue
                platform_total = item["outstanding_amount"] or 0
                dashboard_section(f"Pendanaan · {platform_name} · Rp {platform_total:,.0f}")
                share_entry = dashboard_table(["Lender", "Porsi platform (%)"])
                filter_entries.append(share_entry)
                for lender in platform_lenders:
                    share = (lender["outstanding_amount"] * 100 / platform_total) if platform_total else 0
                    append_dashboard(share_entry, [lender["lender_name"], share])
                chart_specs.append((share_entry, platform_name))
                reserve_until = share_entry["header_row"] + 17
                while dashboard_row[0] <= reserve_until:
                    dashboard.append([])
                    dashboard_row[0] += 1

                lender_kol_headers = ["Lender", "Outstanding (Rp)", "Porsi platform (%)", "KOL", "Porsi borrower KOL (%)", "Jumlah borrower", "Porsi outstanding KOL (%)", "Jumlah pinjaman"]
                lender_kol_entry = dashboard_table(lender_kol_headers)
                filter_entries.append(lender_kol_entry)
                for lender in platform_lenders:
                    for quality in lender["quality_codes"]:
                        borrower_percent = (quality["borrower_count"] * 100 / lender["borrower_count"]
                                            if lender["borrower_count"] else None)
                        append_dashboard(lender_kol_entry, [lender["lender_name"], lender["outstanding_amount"],
                            lender["lender_share_percent"], f"Kol {quality['code']}" if quality["code"] is not None else "Tidak diketahui",
                            borrower_percent, quality["borrower_count"], quality["outstanding_share_percent"], quality["loan_count"]])
                dashboard_row[0] += 1

            lenders_header = ["Platform", "Lender", "Jenis identitas", "Outstanding lender (Rp)", "Outstanding platform (Rp)", "Porsi lender (%)", "KOL", "Outstanding KOL (Rp)", "Porsi outstanding KOL (%)", "Jumlah pinjaman", "Jumlah borrower"]
            lender_entry = filter_sheet(workbook, "Lender KOL", lenders_header)
            filter_entries.append(lender_entry)
            lender_rows, lender_part = 0, 1
            for lender in lender_result["items"]:
                for quality in lender["quality_codes"]:
                    if lender_rows and lender_rows % 1_048_575 == 0:
                        lender_part += 1
                        lender_entry = filter_sheet(workbook, f"Lender KOL {lender_part}", lenders_header)
                        filter_entries.append(lender_entry)
                    append_filtered(lender_entry, [lender["platform_name"], lender["lender_name"], lender["lender_key_type"], lender["outstanding_amount"], lender["platform_outstanding"], lender["lender_share_percent"], quality["code"], quality["outstanding_amount"], quality["outstanding_share_percent"], quality["loan_count"], quality["borrower_count"]])
                    lender_rows += 1
            lender_kol_rows = lender_rows
            finalize_filters(filter_entries)
            for entry, platform_name in chart_specs:
                if entry["last_row"] <= entry["header_row"]:
                    continue
                chart = DoughnutChart()
                chart.title = platform_name
                chart.style = 10
                chart.holeSize = 58
                chart.height = 8
                chart.width = 13
                chart.add_data(Reference(dashboard, min_col=2, min_row=entry["header_row"],
                    max_row=entry["last_row"]), titles_from_data=True)
                chart.set_categories(Reference(dashboard, min_col=1, min_row=entry["header_row"] + 1,
                    max_row=entry["last_row"]))
                dashboard.add_chart(chart, f"D{entry['header_row']}")
            with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".xlsx", delete=False) as temp:
                temporary = Path(temp.name)
            workbook.save(temporary)
            os.replace(temporary, destination)
            temporary = None
            db.execute("INSERT INTO audit_events VALUES (?, 'export_completed', ?, current_timestamp)",
                       [str(uuid.uuid4()), json.dumps({"period": payload.reporting_period.isoformat(), "lender_kol_rows": lender_kol_rows})])
        return {"status": "complete", "lender_kol_rows": lender_kol_rows}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, "Ekspor gagal. Periksa izin dan ruang penyimpanan tujuan.") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@app.post("/api/v1/exports/loans-xlsx")
def export_loans_xlsx(payload: ExportRequest):
    if payload.reporting_period.day != 1:
        raise HTTPException(400, "Periode harus dimulai pada tanggal pertama bulan.")
    names = selected_platforms(json.dumps(payload.platforms))
    destination = Path(payload.path).expanduser().resolve()
    headers = ['Platform', 'Lender', 'Borrower', 'NIK', 'ID pinjaman', 'Kontrak', 'Credit grade',
               'Tipe angsuran', 'Biaya platform', 'Bunga pemberi dana', 'Pokok pendanaan',
               'Tenor (hari)', 'DPD', 'Outstanding', 'KOL', 'File sumber', 'Baris sumber', 'Periode']

    def rows():
        with DB_LOCK, database_connection() as db:
            cursor = db.execute("""SELECT platform_name, lender_name, borrower_name, borrower_identity_no, loan_id, contract_no,
                credit_grade, installment_type_code, platform_fee_amount, lender_interest_amount, principal_amount, tenor_value,
                days_past_due, outstanding_amount, quality_code, source_file, source_row_no, reporting_period
                FROM current_loans WHERE reporting_period=? AND (NOT ? OR platform_name IN (SELECT UNNEST(?::VARCHAR[])))
                ORDER BY platform_name, submission_id, source_row_no""", [payload.reporting_period, bool(names), names])
            while batch := cursor.fetchmany(5000):
                for row in batch:
                    values = list(row)
                    values[7] = installment_type_label(values[7])
                    yield values

    count = _export_filtered_xlsx(destination, headers, rows(), "export_completed",
                                  {'period': payload.reporting_period.isoformat(), 'format': 'xlsx'},
                                  sheet_name="Pinjaman")
    return {'status': 'complete', 'loan_rows': count}


def _write_xlsx_workbook(destination: Path, sheet_name: str, headers: list[str], rows) -> int:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
    import warnings

    max_data_rows = 1_048_575
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="A51E25")
    amount_format = '"Rp" #,##0.00;[Red]("Rp" #,##0.00);-'

    def column_width(header: str) -> int:
        label = header.casefold()
        if "nik" in label:
            return 20
        if "file" in label or "sumber" in label or "error" in label or "peringatan" in label:
            return 38
        if "borrower" in label or "lender" in label or "platform" in label:
            return 28
        if "kriteria" in label or "kol per" in label:
            return 42
        return min(max(len(header) + 3, 14), 32)

    def safe_header_names():
        seen: dict[str, int] = {}
        values = []
        for index, header in enumerate(headers, 1):
            name = str(header).strip() or f"Kolom {index}"
            seen[name] = seen.get(name, 0) + 1
            values.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
        return values

    workbook = Workbook(write_only=True)
    workbook.properties.title = f"Ekspor {sheet_name}"
    workbook.properties.subject = "Nominatif Analyst"
    part = 0
    sheet = None
    row_count = 0
    total_rows = 0
    table_headers = safe_header_names()

    def new_sheet():
        nonlocal part, sheet, row_count
        part += 1
        actual_name = sheet_name[:27] if part == 1 else f"{sheet_name[:24]} {part}"
        sheet = workbook.create_sheet(actual_name)
        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False
        for index, header in enumerate(headers, 1):
            sheet.column_dimensions[get_column_letter(index)].width = column_width(str(header))
        header_row = []
        for header in headers:
            cell = WriteOnlyCell(sheet, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            header_row.append(cell)
        sheet.append(header_row)
        sheet.row_dimensions[1].height = 30
        row_count = 0

    def finish_sheet():
        if sheet is None:
            return
        end_column = get_column_letter(len(headers))
        last_row = row_count + 1
        if row_count:
            table = Table(displayName=f"ExportTable{part}", ref=f"A1:{end_column}{last_row}")
            table._initialise_columns()
            for column, name in zip(table.tableColumns, table_headers):
                column.name = name
            table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium2", showFirstColumn=False,
                showLastColumn=False, showRowStripes=True, showColumnStripes=False)
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="In write-only mode you must add table columns manually")
                sheet.add_table(table)
        else:
            sheet.auto_filter.ref = f"A1:{end_column}1"

    new_sheet()
    for values in rows:
        if row_count >= max_data_rows:
            finish_sheet()
            new_sheet()
        output = []
        for header, value in zip(headers, values):
            label = str(header).casefold()
            if isinstance(value, str) and any(token in label for token in ("outstanding", "biaya", "bunga", "pokok", "nominal")):
                try:
                    value = Decimal(value)
                except InvalidOperation:
                    pass
            cell = WriteOnlyCell(sheet, value=_safe_cell(value))
            if any(token in label for token in ("outstanding", "biaya", "bunga", "pokok", "nominal")):
                cell.number_format = amount_format
            cell.alignment = Alignment(vertical="top", wrap_text=isinstance(value, str))
            output.append(cell)
        sheet.append(output)
        row_count += 1
        total_rows += 1
    finish_sheet()

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".xlsx", delete=False) as temp:
            temporary = Path(temp.name)
        workbook.save(temporary)
        os.replace(temporary, destination)
        temporary = None
        return total_rows
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _export_filtered_xlsx(destination: Path, headers: list[str], rows, event: str,
                          details: dict[str, Any], sheet_name: str = "Data") -> int:
    if destination.suffix.lower() != ".xlsx" or not destination.parent.is_dir():
        raise HTTPException(400, "Pilih lokasi dan nama file Excel yang valid.")
    if destination.is_relative_to(DATA_DIR.resolve()):
        raise HTTPException(400, "Simpan ekspor di luar direktori data sesi aplikasi.")
    try:
        with DB_LOCK, database_connection() as db:
            if any(Path(row[0]).expanduser().resolve() == destination
                   for row in db.execute("SELECT source_path FROM source_files").fetchall()):
                raise HTTPException(400, "File sumber tidak boleh ditimpa oleh ekspor.")
            count = _write_xlsx_workbook(destination, sheet_name, headers, rows)
            db.execute("INSERT INTO audit_events VALUES (?, ?, ?, current_timestamp)",
                       [str(uuid.uuid4()), event, json.dumps({**details, "rows": count, "format": "xlsx"})])
        return count
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, "Ekspor gagal. Periksa izin dan ruang penyimpanan tujuan.") from exc


@app.post("/api/v1/exports/borrowers-xlsx")
def export_borrowers_xlsx(payload: FilteredExportRequest):
    if payload.reporting_period.day != 1:
        raise HTTPException(400, "Periode harus dimulai pada tanggal pertama bulan.")
    names = selected_platforms(json.dumps(payload.platforms))
    flag_names = ("platforms_gt3", "outstanding_gt_100m", "kol_3_5", "quality_different", "within_platform_difference", "across_platform_difference")
    base_params, params, filter_sql = _borrower_filter_clause(payload.reporting_period, payload.search, payload.criteria, names)

    def rows():
        with DB_LOCK, database_connection() as db:
            db.execute(f"CREATE OR REPLACE TEMP TABLE _borrower_base AS {_BORROWER_BASE_SQL}", base_params)
            try:
                cursor = db.execute(
                    f"""SELECT match_key, borrower_name, total_amount, positive_platforms, has_bad_kol,
                        code_count, platforms, borrower_ref, borrower_identity_no, within_difference, quality_platforms
                        FROM _borrower_base b{filter_sql} ORDER BY b.total_amount DESC, b.match_key""",
                    params,
                )
                while batch := cursor.fetchmany(5000):
                    for _, borrower_name, amount, platforms_count, has_bad, _, platform_rows, _, borrower_identity_no, within_sql, _ in batch:
                        _, _, _, flags = _borrower_row_flags(platforms_count, amount, has_bad, platform_rows, within_sql)
                        valid_nik = borrower_identity_no if borrower_identity_no and NIK_RE.fullmatch(str(borrower_identity_no)) else None
                        yield [
                            borrower_name, valid_nik, float(amount) if amount is not None else None,
                            platforms_count, ", ".join(platform["platform_name"] for platform in platform_rows),
                            ", ".join(f'{platform["platform_name"]}: {", ".join(map(str, platform["quality_codes"] or []))}'
                                      for platform in platform_rows),
                            ", ".join(key for key in ("platforms_gt3", "outstanding_gt_100m", "kol_3_5", "quality_different") if flags.get(key)),
                        ]
            finally:
                db.execute("DROP TABLE IF EXISTS _borrower_base")

    destination = Path(payload.path).expanduser().resolve()
    count = _export_filtered_xlsx(destination,
        ["Borrower", "NIK", "Total outstanding", "Jumlah platform", "Platform", "KOL per platform", "Kriteria terpenuhi"],
        rows(), "borrower_export_completed",
        {"period": payload.reporting_period.isoformat(), "platforms": names,
          "search": payload.search, "criteria": payload.criteria})
    return {"status": "complete", "borrower_rows": count}


@app.post("/api/v1/exports/lender-borrowers-xlsx")
def export_lender_borrowers_xlsx(payload: LenderEvidenceExportRequest):
    if payload.reporting_period.day != 1:
        raise HTTPException(400, "Periode harus dimulai pada tanggal pertama bulan.")
    _, source_rows = _resolve_lender_evidence_target(payload.reporting_period, payload.platform_name, payload.lender_ref)

    def rows():
        with DB_LOCK, database_connection() as db:
            db.execute("CREATE OR REPLACE TEMP TABLE _lender_lookup (raw_name VARCHAR, raw_id VARCHAR, raw_ident VARCHAR)")
            db.executemany("INSERT INTO _lender_lookup VALUES (?, ?, ?)", source_rows)
            try:
                identity = _lender_lookup_identity("c")
                cursor = db.execute(f"""SELECT c.borrower_name, c.borrower_identity_no, c.loan_id, c.contract_no,
                    c.installment_type_code, c.quality_code, c.outstanding_amount, c.source_file, c.source_row_no,
                    c.credit_grade, c.platform_fee_amount, c.lender_interest_amount, c.principal_amount, c.tenor_value
                    FROM current_loans c
                    JOIN _lender_lookup l
                      ON nullif(trim(c.lender_name), '') IS NOT DISTINCT FROM l.raw_name
                     AND nullif(trim(c.lender_id), '') IS NOT DISTINCT FROM l.raw_id
                     AND {identity} IS NOT DISTINCT FROM l.raw_ident
                    WHERE c.reporting_period=? AND c.platform_name=?
                    ORDER BY c.borrower_name, c.source_file, c.source_row_no""",
                    [payload.reporting_period, payload.platform_name])
                while batch := cursor.fetchmany(5000):
                    for row in batch:
                        values = list(row)
                        values[4] = installment_type_label(values[4])
                        yield values
            finally:
                db.execute("DROP TABLE IF EXISTS _lender_lookup")

    destination = Path(payload.path).expanduser().resolve()
    count = _export_filtered_xlsx(destination,
        ["Borrower", "NIK", "ID pinjaman", "Nomor kontrak", "Tipe angsuran", "KOL",
         "Outstanding", "File sumber", "Baris sumber", "Credit Grade", "Biaya platform",
         "Bunga pemberi dana", "Pokok pendanaan", "Tenor"], rows(), "lender_borrower_export_completed",
        {"period": payload.reporting_period.isoformat(), "platform": payload.platform_name},
        sheet_name="Borrower Lender")
    return {"status": "complete", "loan_rows": count}


def run() -> None:
    global UVICORN_SERVER
    initialize_session()
    port = int(os.environ.get("NOMINATIF_PORT", "0"))
    listener = socket.socket()
    listener.bind(("127.0.0.1", port))
    listener.listen(2048)
    port = listener.getsockname()[1]
    print(json.dumps({"port": port, "instance_id": INSTANCE_ID}), flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning"))
    UVICORN_SERVER = server
    server.run(sockets=[listener])


if __name__ == "__main__":
    run()
