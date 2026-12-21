# Testing & Performance Verification Guide

## Running Backend Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m compileall -q app tests
.\.venv\Scripts\python.exe -m pytest -v -s
```

### Test Modules
- `backend/tests/test_foundation.py` — Health check, capabilities, extension/MIME/magic-byte validation, path traversal rejection, ephemeral upload/delete, report `404`/`400` validation.
- `backend/tests/test_engine_and_parsers.py` — Amount & UTR normalization, multi-sheet `.xlsx`, `.csv` leading zeros, multi-page digital PDF table extraction & header/footer stripping, OCR fallback & missing-Tesseract handling, duplicates, and partial payments.
- `backend/tests/test_api_workflow.py` — Full API lifecycle (`upload → extract → preview → run → summary → transactions → duplicates → history → XLSX/CSV/PDF report generate & download → delete`).
- `backend/tests/test_accuracy_and_perf.py` — Financial accuracy matrix A–J, summary cross-checks, 6-sheet XLSX & multi-page PDF verification, session ownership rejection, and 100 / 1,000 / 5,000 / 10,000 record benchmarks with `tracemalloc` peak memory tracking.

## Measured Performance Benchmarks

Measured directly on this machine using `backend/tests/test_accuracy_and_perf.py` (`reconcile_transactions` with `tracemalloc` enabled):

| Records (per side) | Elapsed Time | Peak Traced Memory |
| --- | --- | --- |
| 100 | 29.87 ms | 0.21 MB |
| 1,000 | 315.08 ms | 2.14 MB |
| 5,000 | 1,705.98 ms | 10.70 MB |
| 10,000 | 3,678.40 ms | 21.41 MB |

*(Without `tracemalloc` overhead, 10,000 records completed in ~588–665 ms in `test_benchmark_10000_records`.)*

## Running Frontend Tests

```powershell
cd frontend
npm run typecheck
npm run build
npm test
```

For Playwright end-to-end tests (requires Chromium installation first):

```powershell
cd frontend
npx playwright install chromium
npm run test:e2e
```
