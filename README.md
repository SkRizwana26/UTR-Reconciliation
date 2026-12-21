# UTR Reconciliation Web Application

An enterprise-grade foundation for reconciling **Excel/CSV financial ledgers** against **digital and scanned Bank PDF statements** using UTR (Unique Transaction Reference) numbers and transaction amounts.

> **Current Phase:** **Phase 4 — Tested, Hardened & Deployment-Ready**  
> Complete full-stack UTR Reconciliation application: React 18 + TypeScript + Tailwind frontend connected to FastAPI + Pydantic v2 backend, Excel/CSV/PDF parsing (with Tesseract OCR fallback), exact `Decimal` reconciliation, duplicate detection, partial-payment aggregation, 6-sheet formatted Excel & multi-page PDF report exports, per-IP rate limiting, session-isolated ephemeral cleanup, and Docker/Nginx deployment configs.

---

## Technology Stack

### Frontend (`frontend/`)
- **React 18** + **TypeScript** + **Vite 6**
- **Tailwind CSS 3** (enterprise navy/blue neutral banking theme)
- **React Router v6** (6 core routes with responsive sidebar shell)
- **Axios** (typed API client with consistent error extraction)
- **TanStack Table v8** (reusable enterprise table wrapper)
- **Recharts** (outcome distribution visualization with honest empty state)
- **Lucide React** (crisp UI iconography)
- **Vitest** + **React Testing Library** + **Playwright**

### Backend (`backend/`)
- **Python 3.11+**
- **FastAPI** + **Uvicorn**
- **Pydantic v2** + **pydantic-settings**
- **python-multipart**
- **pandas**, **openpyxl**, **xlrd** (Excel/CSV parsing stack for Phase 2)
- **PyMuPDF**, **pdfplumber**, **pytesseract**, **Pillow** (digital & OCR PDF stack for Phase 2)
- **Pytest** + **HTTPX**

---

## Project Structure

```text
UTR_projrct/
  frontend/
    e2e/                      # Playwright smoke tests
    src/
      assets/
      components/
        common/               # DataTable, EmptyState, PageHeader
        ui/                   # Badge, Button, Card
      features/
        dashboard/            # MetricCard, ReconciliationBreakdownChart
        mapping/              # ColumnMappingForm
        reconciliation/       # ReconciliationConfigForm
        reports/              # ReportFormatCards
        upload/               # FileDropzone (wired to live backend validation)
      hooks/                  # useSystemStatus
      layouts/                # AppLayout (responsive sidebar, top bar, breadcrumbs)
      pages/                  # Dashboard, NewReconciliation, History, Reports, Settings, Help
      services/               # apiClient (Axios), reconciliationApi
      test/                   # Vitest setup
      types/                  # Shared API & workflow TypeScript types
      utils/                  # Formatting helpers & 9-step workflow definitions
      App.tsx
      main.tsx
      index.css
    package.json
    playwright.config.ts
    tailwind.config.js
    tsconfig.json
    vite.config.ts
  backend/
    app/
      api/v1/                 # Health, uploads, validation, extraction, mapping, reconciliation, results, reports
      core/                   # config.py, exceptions.py, logging.py, security.py
      models/                 # Internal domain dataclasses
      parsers/                # Base parser contract, Excel/PDF stubs, OCR runtime probe
      reconciliation/         # Phase 3 matching engine package
      reporting/              # Phase 4 exporter package
      schemas/                # Pydantic v2 request/response envelopes
      services/               # Bounded upload reader & dependency inspector
      utils/
      main.py                 # FastAPI app factory, CORS, middleware, exception handlers
    tests/
      test_foundation.py      # Pytest suite for health, security, validation & 501 stubs
    requirements.txt
  docs/
    ARCHITECTURE.md
  .env.example
  .gitignore
  README.md
```

---

## Environment Setup

Copy `.env.example` to `.env` (at the repository root or inside `backend/.env`):

```powershell
Copy-Item .env.example .env
```

Key configuration variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `API_V1_PREFIX` | `/api/v1` | Versioned API base path |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed browser origins |
| `MAX_UPLOAD_SIZE_MB` | `25` | Maximum upload file size enforced on backend |
| `ALLOWED_EXCEL_EXTENSIONS` | `.xlsx,.xls,.csv` | Allowed tabular file extensions |
| `ALLOWED_PDF_EXTENSIONS` | `.pdf` | Allowed bank statement extensions |
| `ENABLE_PERSISTENT_STORAGE` | `false` | Keeps uploaded financial files ephemeral by default |
| `RETENTION_MINUTES` | `30` | Max age before leftover ephemeral files are purged |
| `TESSERACT_CMD` | *(empty)* | Optional path to `tesseract.exe` if not on system `PATH` |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000/api/v1` | Backend API URL consumed by Vite frontend |

---

## Backend Setup & Startup

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify backend health and interactive OpenAPI documentation:
- Health endpoint: `http://127.0.0.1:8000/api/v1/health`
- Capabilities: `http://127.0.0.1:8000/api/v1/system/capabilities`
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

Run backend tests:
```powershell
cd backend
pytest
```

---

## Frontend Setup & Startup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173` in your browser.

Build and test commands:
```powershell
cd frontend
npm run typecheck
npm run build
npm test
npm run test:e2e   # Requires Playwright browser binaries: npx playwright install chromium
```

---

## External Prerequisite: Tesseract OCR

Python's `pytesseract` package requires the native **Tesseract OCR** executable to extract text from scanned (image-only) PDF bank statements in Phase 2.

- **Windows (winget):**
  ```powershell
  winget install UB-Mannheim.TesseractOCR
  ```
  If `tesseract` is not added to `PATH`, configure:
  ```env
  TESSERACT_CMD="C:\Program Files\Tesseract-OCR\tesseract.exe"
  ```
- **macOS (Homebrew):** `brew install tesseract`
- **Ubuntu / Debian:** `sudo apt-get install tesseract-ocr`

The backend `GET /api/v1/health` endpoint dynamically detects whether `tesseract` is installed and reports its exact status in both the API and the **Settings** page.

---

## Security Controls (Active in Phase 1)

- Strict allowlist validation for file extensions (`.xlsx`, `.xls`, `.csv`, `.pdf`).
- MIME type allowlist validation per extension category.
- Magic-byte file signature inspection (PDF header, ZIP/XLSX container, OLE2/XLS header, binary rejection for CSV).
- Bounded stream reading enforcing `MAX_UPLOAD_SIZE_MB` before processing.
- Filename sanitization and path traversal rejection.
- Randomized UUID4 file identifiers (`32-char hex`); client filenames are never used as disk paths.
- Zero permanent retention of uploaded financial files by default (`ENABLE_PERSISTENT_STORAGE=false`).
- Request correlation IDs (`X-Request-ID`) and defensive response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

---

## Backend API Reference (`/api/v1`)

| Method | Endpoint | Status | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | Active | Live service health, installed package versions, and Tesseract OCR detection |
| `GET` | `/api/v1/system/capabilities` | Active | Allowed extensions, upload limits, and module readiness |
| `POST` | `/api/v1/files/upload` | Active | Validate & store Excel/CSV/PDF inside an isolated ephemeral session |
| `POST` | `/api/v1/files/validate` | Active | Run security checks (extension, MIME, size, traversal, magic bytes) without storing |
| `POST` | `/api/v1/uploads/excel` | Active | Category-specific Excel/CSV upload into an ephemeral session |
| `POST` | `/api/v1/uploads/pdf` | Active | Category-specific Bank PDF upload into an ephemeral session |
| `DELETE` | `/api/v1/uploads/{file_id}` | Active | Delete an uploaded temporary file immediately |
| `POST` | `/api/v1/extraction/excel` | Active | List worksheets, deduplicate headers, suggest mappings, preserve string UTRs |
| `POST` | `/api/v1/extraction/pdf` | Active | Extract digital PDF tables (PyMuPDF/pdfplumber), strip headers/footers, OCR fallback |
| `POST` | `/api/v1/extraction/{file_id}/preview` | Active | Unified record preview for Excel/CSV or PDF uploads |
| `GET` | `/api/v1/extraction/{file_id}/columns` | Active | Detected column headers and inferred types |
| `POST` | `/api/v1/reconciliation/preview` | Active | Dry-run reconciliation summary and sample rows |
| `POST` | `/api/v1/reconciliation/run` | Active | Execute full Decimal-safe reconciliation (`cleanup_source_files` supported) |
| `GET` | `/api/v1/reconciliation/history` | Active | List active ephemeral reconciliation sessions |
| `GET` | `/api/v1/reconciliation/{session_id}` | Active | Retrieve session metadata, files, mapping used, and summary |
| `GET` | `/api/v1/reconciliation/{session_id}/summary` | Active | Exact Decimal summary metrics (zero double-counting) |
| `GET` | `/api/v1/reconciliation/{session_id}/transactions` | Active | Paginated, searchable (`q`), status-filtered (`status`), review-filtered results |
| `GET` | `/api/v1/reconciliation/{session_id}/duplicates` | Active | Paginated duplicate UTR groups with original row audit data |
| `DELETE` | `/api/v1/reconciliation/{session_id}` | Active | Delete session results and purge its temporary directory |
| `POST` | `/api/v1/reports/{job_id}/generate` | Active | Generate 6-sheet XLSX, CSV, or multi-page PDF audit report |
| `GET` | `/api/v1/reports/{report_id}/download` | Active | Session-verified streaming report download (`?session_id=`) |

---

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System design, API envelope, security boundaries
- [docs/AUDIT.md](docs/AUDIT.md) — Full Phase 4 audit table, fixes applied, and known limitations
- [docs/TESTING.md](docs/TESTING.md) — Test commands and measured 100–10K benchmarks
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Docker Compose, Windows setup, Tesseract OCR, and production checklist

## Docker Deployment

```bash
docker compose up --build -d
```

- Frontend: `http://localhost:8080` (Nginx SPA + `/api/` reverse proxy)
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/api/v1/health`

## Current Implementation Status

| Phase | Module | Status |
| --- | --- | --- |
| **Phase 1** | Foundation architecture, UI shell, 6 pages, security validation, health & capabilities probes | **Complete** |
| **Phase 2** | Excel/CSV parser, digital/OCR PDF parser, UTR & Decimal normalization, reconciliation engine, duplicate detection, partial-payment aggregation, session cleanup | **Complete** |
| **Phase 3** | Full frontend integration (6-step workflow, Dashboard, History, Reports, Settings, Toasts, ConfirmDialog, PreferencesContext) | **Complete** |
| **Phase 4** | 6-sheet XLSX & multi-page PDF reports, rate limiting, report session guard, accuracy matrix A–J, 100–10K benchmarks, Docker/Nginx deployment configs, audit & docs | **Complete** |

### Backend Testing & Benchmark

```powershell
cd backend
.\.venv\Scripts\python.exe -m compileall -q app tests
.\.venv\Scripts\python.exe -m pytest -v -s
```

Covers unit tests (amount/UTR normalization, multi-sheet Excel, CSV leading zeros, digital multi-page PDF tables, header/footer removal, scanned PDF OCR fallback & missing-Tesseract handling, exact matching, mismatches, missing rows, duplicates, partial payments, Decimal precision `₹1000.10 + ₹2000.20 = ₹3000.30`), full API workflow integration with temp file cleanup, and a **10,000 Excel + 10,000 PDF record benchmark**.

For deeper architectural details, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
