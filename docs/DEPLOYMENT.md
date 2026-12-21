# Deployment Guide

## Option 1: Docker Compose (Recommended)

The repository includes production-ready Dockerfiles (`backend/Dockerfile` with `tesseract-ocr` preinstalled, and `frontend/Dockerfile` serving the built SPA through `nginx:1.27-alpine` with `/api/` reverse proxying).

```bash
docker compose up --build -d
```

- Frontend: `http://localhost:8080`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/api/v1/health`

To stop:
```bash
docker compose down
```

> **Note:** Keep `--workers 1` in `backend/Dockerfile` while using the default in-memory `session_store` / `report_store`. For horizontal scaling across multiple workers or replicas, move session/report storage to Redis or object storage with signed URLs and add authentication.

## Option 2: Windows Local / Server Deployment

### Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Optional: set TESSERACT_CMD="C:\Program Files\Tesseract-OCR\tesseract.exe"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Installing Tesseract OCR on Windows
```powershell
winget install UB-Mannheim.TesseractOCR
```
Confirm installation:
```powershell
tesseract --version
```

### Frontend
```powershell
cd frontend
npm ci
Copy-Item .env.example .env
npm run build
```
Serve `frontend/dist/` behind Nginx, Caddy, IIS, or Vercel/Netlify configured with SPA fallback (`try_files $uri /index.html`).

## Security Checklist Before Going Live

1. Configure `CORS_ORIGINS` strictly to your production frontend domain(s).
2. Terminate TLS (HTTPS) in front of Nginx/Uvicorn.
3. Keep `ENABLE_PERSISTENT_STORAGE=false` unless compliant encrypted storage is configured.
4. Add authentication (e.g., OAuth2/JWT or SSO reverse proxy) before exposing sensitive financial documents on a shared network.
5. Tune `RATE_LIMIT_REQUESTS_PER_MINUTE` and `MAX_UPLOAD_SIZE_MB` to match expected load.
