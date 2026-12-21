# Neon PostgreSQL Implementation Report

## 1. Live Neon Connection Status

| Item | Status |
|---|---|
| Env loader (`python-dotenv>=1.0.1,<2.0.0`) | Installed & wired in `backend/app/core/config.py` and `backend/app/db/neon.py` |
| ORM / SQL layer (`SQLAlchemy>=2.0.35,<3.0.0` + `psycopg[binary]>=3.2.0,<4.0.0`) | Installed & active |
| `backend/.env` (`DATABASE_URL`) | **Configured** (git-ignored, never logged or returned) |
| Live Neon Connection | **CONNECTED & VERIFIED** |
| Table `mismatched_utrs` | **CREATED & VERIFIED** (`[('utr_number', 'text')]`, PK: `[('utr_number',)]`) |

## 2. Database Table Schema

```sql
CREATE TABLE IF NOT EXISTS mismatched_utrs (
    utr_number TEXT PRIMARY KEY
);
```

SQLAlchemy model: `MismatchedUtr` in `backend/app/db/neon.py` — strictly **one column** (`utr_number`).

## 3. Saving Policy

In `POST /api/v1/reconciliation/run`:
- **Saved to Neon:** `AMOUNT_MISMATCH`, `MISSING_IN_EXCEL`, and `MISSING_IN_PDF` normalized UTR numbers only.
- **Never saved:** `MATCHED` UTRs, Excel/PDF amounts, differences, customer details, files, descriptions, or session metadata.
- **Deduplication:** PostgreSQL `INSERT ... ON CONFLICT (utr_number) DO NOTHING` via SQLAlchemy Core.
- **Honest error reporting:** Response includes `mismatched_utrs_persistence` (`attempted`, `inserted`, `skipped_duplicates`, `saved`, `error`).

## 4. API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/v1/mismatched-utrs` | Retrieve saved mismatched/missing UTR numbers (supports optional `?q=`). |
| `GET` | `/api/v1/mismatched-utrs/count` | Return total unique count of stored UTRs. |
| `DELETE` | `/api/v1/mismatched-utrs/{utr_number}` | Delete a stored UTR (`404` if not found). |

## 5. Live Neon Verification Results

Executed against live Neon PostgreSQL via `verify_neon.py`:
- `HAS_DATABASE_URL = True`
- `SCHEMA_OK = True`
- `COLUMNS = [('utr_number', 'text')]`
- `PRIMARY_KEY = [('utr_number',)]`
- `INSERT_1 = attempted=1, inserted=1, skipped_duplicates=0`
- `INSERT_DUP = attempted=1, inserted=0, skipped_duplicates=1`
- `CONTAINS_TEST = True`
- `COUNT = 1`
- `DELETED = NEONTEST0001`
- `COUNT_AFTER_DELETE = 0`

Automated pytest suite (`backend/tests/test_mismatched_utrs.py`): covers schema single-column invariant, URL normalization, `503` when unconfigured, mismatch/missing saving (excluding matched), search/count/delete, and honest DB failure reporting.
