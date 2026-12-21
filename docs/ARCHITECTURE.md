# Architecture Overview

## High-Level Design

The UTR Reconciliation application uses a decoupled two-tier architecture:

1. **Frontend SPA (`frontend/`)**: React 18, TypeScript, Vite, Tailwind CSS, React Router, Axios, TanStack Table, and Recharts. Independently buildable and deployable.
2. **Backend REST API (`backend/`)**: FastAPI with Pydantic v2 schemas, environment-driven configuration, structured logging, centralized exception handling, and layered packages ready for parsing, reconciliation, and reporting engines.

## Standard API Response Envelope

Every API response (success or error) follows a consistent JSON envelope:

```json
{
  "success": true,
  "data": {},
  "message": "Service is operational.",
  "error": null,
  "meta": {
    "request_id": "hex-correlation-id",
    "timestamp": "2026-12-20T00:00:00+00:00",
    "api_version": "v1"
  }
}
```

## 9-Step Reconciliation Workflow

1. **Upload Excel File** — Drag/drop or browse `.xlsx`, `.xls`, `.csv`.
2. **Upload Bank PDF** — Drag/drop or browse digital or scanned `.pdf`.
3. **Validate Uploaded Files** — Live FastAPI security checks (`POST /api/v1/validation/file`).
4. **Preview Extracted Records** — Phase 2 (`POST /api/v1/extraction/{file_id}/preview`).
5. **Map UTR & Amount Columns** — Phase 2/3 (`POST /api/v1/mapping`).
6. **Review Configuration** — Matching mode, amount tolerance, whitespace normalization, duplicate detection.
7. **Start Reconciliation** — Phase 3 (`POST /api/v1/reconciliation/start`).
8. **View Detailed Results** — Phase 3 (`GET /api/v1/results/{job_id}/summary`, `/items`).
9. **Export Reports** — Phase 4 (`POST /api/v1/reports/{job_id}/generate`, `GET /api/v1/reports/{report_id}/download`).

## Security Boundary

- No uploaded files are persisted permanently by default.
- File validation enforces extension allowlist, MIME allowlist, file size cap, path traversal rejection, and magic-byte verification.
- Ephemeral temp storage helpers (`app.core.security.ephemeral_temp_file`) store bytes only under a resolved OS temp directory using UUID4 filenames and unlink them on context exit.
- Startup and shutdown hooks purge any expired temporary artifacts older than `RETENTION_MINUTES`.

## Roadmap Beyond Phase 1

- **Phase 2**: Implement `ExcelParser`, `BankPDFParser` (PyMuPDF + pdfplumber + Tesseract OCR fallback), and ephemeral session store with TTL cleanup.
- **Phase 3**: Implement decimal-safe reconciliation engine, UTR normalizer, duplicate detector, and paginated results query layer.
- **Phase 4**: Implement XLSX/CSV/PDF audit report builders and streaming downloads.
