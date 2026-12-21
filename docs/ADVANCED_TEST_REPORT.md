# Advanced End-to-End Test Report

**Executed:** 2026-12-21  
**Backend:** `http://127.0.0.1:8001` (`healthy`, `Tesseract OCR: unavailable`)  
**Frontend:** `http://localhost:5173` (`HTTP 200`)

## Final Summary Table

| Test | Expected | Actual | Status |
| --- | --- | --- | --- |
| Duplicate Detection | 1 duplicate group (`UTR200001`, count 2, Excel ₹7,000 = PDF ₹7,000), `UTR200002` matched | 1 Excel duplicate group (`UTR200001`, count 2, original rows preserved, aggregated Excel `7000.00` = PDF `7000.00`, `needs_manual_review=true`), `UTR200002` `MATCHED` (`3000.00`) | **PASS** |
| Partial Payment | 2 matched UTRs (`UTR300001` aggregated `5000.00`, `UTR300002` `1500.00`) | 2 `MATCHED` UTRs (`UTR300001`: 2 Excel rows preserved, `is_partial_payment=true`, `is_aggregated=true`, `5000.00 = 5000.00`; `UTR300002`: `1500.00 = 1500.00`) | **PASS** |
| Scanned PDF OCR | 2 matched, 1 mismatch (`UTR400002` diff `+₹500`) | Genuine image-only PDF (`0` embedded chars) triggered `ocr_used=true`, correctly reported `ocr_available=false` (`tesseract` binary not installed on host), `total_rows=0`, `needs_manual_verification=true`, explicit install warning | **BLOCKED (Tesseract Missing)** |

---

## Test 1: Duplicate UTR Detection

- **Session ID:** `857f798092ee4adf9a1fabe947a72215`
- **Live Results URL:** `http://localhost:5173/reconciliations/857f798092ee4adf9a1fabe947a72215`
- **Sample Files:**
  - `sample-data/duplicate-test/duplicate_test.xlsx` (3 rows: `UTR200001` = 5000, `UTR200001` = 2000, `UTR200002` = 3000)
  - `sample-data/duplicate-test/duplicate_test.pdf` (2 rows: `UTR200001` = 7000, `UTR200002` = 3000)
- **Extraction:** Excel `3` rows (`UTR`, `Amount`); Digital PDF (`pymupdf+pdfplumber`) `2` rows (`UTR`, `Amount`)
- **Summary Metrics:**
  - Total Excel Records: `3` (`10000.00`) | Total PDF Records: `2` (`10000.00`)
  - Matched: `2` (`100.0%`) | Mismatch: `0` | Missing: `0`
  - Duplicate UTRs (Excel): `1` (`duplicate_extra_excel_rows=1`) | Manual Review Flagged: `1`
  - Net Variance: `0.00` | Total Absolute Discrepancy: `0.00` | Runtime: `0.22 ms`
- **Duplicate Audit (`GET /duplicates`):**
  - `UTR200001`: `duplicate_in_excel=true`, `excel_count=2` (both rows preserved), `excel_total=7000.00`, `pdf_count=1`, `pdf_total=7000.00`
- **Export Verification:**
  - `sample-data/duplicate-test/duplicate_test_report.xlsx` (`9,893 bytes`, 6 sheets: `Summary`, `Matched`, `Mismatches`, `Missing`, `Duplicates` [3 rows], `Partial Payments` [1 row])
  - `sample-data/duplicate-test/duplicate_test_report.pdf` (`7,936 bytes`, 1 page)
- **Status:** **PASS**

---

## Test 2: Partial Payment Reconciliation

- **Session ID:** `c3b87722dc534d62a9e8cd415c92885b`
- **Live Results URL:** `http://localhost:5173/reconciliations/c3b87722dc534d62a9e8cd415c92885b`
- **Sample Files:**
  - `sample-data/partial-payment/partial_payment.xlsx` (3 rows: `UTR300001` = 2000, `UTR300001` = 3000, `UTR300002` = 1500)
  - `sample-data/partial-payment/partial_payment.pdf` (2 rows: `UTR300001` = 5000, `UTR300002` = 1500)
- **Extraction:** Excel `3` rows (`UTR`, `Amount`); Digital PDF (`pymupdf+pdfplumber`) `2` rows (`UTR`, `Amount`)
- **Summary Metrics:**
  - Total Excel Records: `3` (`6500.00`) | Total PDF Records: `2` (`6500.00`)
  - Matched: `2` (`100.0%`) | Partial Payment Matches: `1` | Manual Review Flagged: `1`
  - Net Variance: `0.00` | Total Absolute Discrepancy: `0.00` | Runtime: `0.16 ms`
- **Transaction Audit:**
  - `UTR300001`: `MATCHED`, `excel_count=2` (both rows preserved), `excel_amount=5000.00`, `pdf_amount=5000.00`, `difference=0.00`, `is_aggregated=true`, `is_partial_payment=true`, `needs_manual_review=true`
  - `UTR300002`: `MATCHED`, `excel_amount=1500.00`, `pdf_amount=1500.00`, `difference=0.00`
- **Export Verification:**
  - `sample-data/partial-payment/partial_payment_report.xlsx` (`9,892 bytes`, 6 sheets: `Summary`, `Matched`, `Mismatches`, `Missing`, `Duplicates` [3 rows], `Partial Payments` [1 row])
  - `sample-data/partial-payment/partial_payment_report.pdf` (`7,949 bytes`, 1 page)
- **Status:** **PASS**

---

## Test 3: Scanned PDF OCR

- **Session ID:** `5e8e5eb548d94d059485085ffd56b9a1`
- **Sample Files:**
  - `sample-data/ocr-test/ocr_test.xlsx` (3 rows: `UTR400001` = 5000, `UTR400002` = 2000, `UTR400003` = 3000)
  - `sample-data/ocr-test/ocr_test_scanned.pdf` (image-only A4 PNG embedded in PDF; verified **`0` selectable embedded characters**)
- **Extraction Diagnostics:**
  - `page_count=1`, `extraction_method="text_only"`, `ocr_used=true`, `ocr_available=false`, `requires_manual_mapping=true`, `needs_manual_verification=true`, `mean_ocr_confidence=null`, `total_rows=0`
  - Warning returned: *"Page 1: Tesseract OCR binary is not installed or not on PATH. Install Tesseract OCR and optionally configure TESSERACT_CMD to extract scanned pages."*
- **Status:** **BLOCKED (Tesseract OCR binary missing on Windows host)** — OCR failure was detected honestly and did not falsely report success.

### Windows Installation Instructions for Tesseract OCR
```powershell
winget install UB-Mannheim.TesseractOCR
```
After installing, confirm `tesseract --version` or set in `backend/.env`:
```env
TESSERACT_CMD="C:\Program Files\Tesseract-OCR\tesseract.exe"
```
Then restart the backend and re-run Test 3.

---

## Bugs Discovered & Fixes Applied
- **No backend engine or export bugs** were discovered in Tests 1 and 2 — duplicate detection, original-row preservation, partial-payment aggregation, Decimal arithmetic, and 6-sheet XLSX/PDF exports all matched expected results on the first run.
- **Note on browser automation:** These tests were executed directly against the live FastAPI API on `http://127.0.0.1:8001` because the automated browser subagent's `flash` model previously hit `429 RESOURCE_EXHAUSTED` quota limits. Both live sessions (`Test 1` and `Test 2`) remain active in the backend so they can be inspected directly in the browser UI.

## Remaining Limitations
1. **Tesseract OCR** is not installed on this Windows host, blocking live execution of Test 3 (`ocr_test_scanned.pdf`).
2. **Ephemeral in-memory storage** clears sessions and generated reports if the backend restarts.
