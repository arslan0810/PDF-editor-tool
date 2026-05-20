# PDF Editor Backend API

FastAPI REST API for the PDF Editor mobile app — **27 endpoints** (12 Auth + 12 PDF tools + 3 PDF utilities).

---

## Table of Contents

- [Quick Start (Windows)](#quick-start-windows)
- [Environment Variables](#environment-variables)
- [Run the Server](#run-the-server)
- [Run the Tests](#run-the-tests)
- [API Reference](#api-reference)
  - [Auth Endpoints (12)](#auth-endpoints-12)
  - [PDF Tool Endpoints (12)](#pdf-tool-endpoints-12)
  - [PDF Utility Endpoints (3)](#pdf-utility-endpoints-3)
- [Rate Limiting](#rate-limiting)
- [Error Codes](#error-codes)
- [Endpoint Status](#endpoint-status)

---

## Quick Start (Windows)

### 1. Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | 3.11 | [python.org](https://python.org) |
| PostgreSQL | 15+ | Windows service `postgresql-x64-18` |
| Poppler | 24.08+ | PDF-to-image rendering |
| Tesseract | 5+ | OCR (optional) |

### 2. Poppler (required for pdf-to-image)

Download the pre-built Windows binaries:
```
https://github.com/oschwartz10612/poppler-windows/releases
```
Extract to a folder, e.g. `C:\poppler\Library\bin`. Then add to `.env`:
```
POPPLER_PATH=C:\poppler\Library\bin
```

### 3. Tesseract (required for OCR)

Download from https://github.com/UB-Mannheim/tesseract/wiki
Install, then add to `.env`:
```
TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
```

### 4. PostgreSQL Setup

```bash
# As superuser (postgres)
createdb pdfeditor
psql -c "CREATE USER admin WITH PASSWORD 'secret';"
psql -c "GRANT ALL PRIVILEGES ON DATABASE pdfeditor TO admin;"
psql -d pdfeditor -c "GRANT ALL ON SCHEMA public TO admin;"

# For tests
createdb pdfeditor_test
psql -c "GRANT ALL PRIVILEGES ON DATABASE pdfeditor_test TO admin;"
psql -d pdfeditor_test -c "GRANT ALL ON SCHEMA public TO admin;"
```

### 5. Python Environment

```bash
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
pip install slowapi pytest pytest-asyncio anyio
```

### 6. Database Migrations

```bash
cd backend
venv\Scripts\python.exe -m alembic upgrade head
```

---

## Environment Variables

Create `backend/.env`:

```env
DATABASE_URL=postgresql+asyncpg://admin:secret@127.0.0.1:5432/pdfeditor
SECRET_KEY=change-me-in-production-min-32-characters-long
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30
RESET_TOKEN_EXPIRE_MINUTES=60

SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASS=
SMTP_FROM=PDF Editor <no-reply@example.com>

BASE_URL=http://127.0.0.1:8001
MAX_UPLOAD_SIZE_MB=50
STORAGE_PATH=./storage
CORS_ORIGINS=["*"]

# External binaries (leave empty to use system PATH)
POPPLER_PATH=C:\poppler\Library\bin
TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
```

---

## Run the Server

```bash
cd backend
venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

- Swagger UI: http://127.0.0.1:8001/docs
- Health check: http://127.0.0.1:8001/health

---

## Run the Tests

```bash
cd backend
venv\Scripts\python.exe -m pytest tests/ -v
```

**Expected result**: 53 passed, 1 skipped (OCR skipped without Tesseract).

Tests cover:
- `tests/test_auth.py` — 18 auth endpoint tests
- `tests/test_pdf.py` — 27 PDF endpoint tests (2 require Poppler/Tesseract)
- `tests/test_errors.py` — 6 error-handling tests
- `tests/test_health.py` — 3 health check tests

The test suite uses a **separate `pdfeditor_test` database** — production data is never touched.

---

## API Reference

All endpoints are prefixed with `/api/v1`.

### Auth Endpoints (12)

| # | Method | Path | Auth | Rate Limit | Description |
|---|--------|------|------|-----------|-------------|
| 1 | POST | `/auth/register` | — | 10/min | Register new account |
| 2 | POST | `/auth/login` | — | 10/min | Login → JWT pair |
| 3 | POST | `/auth/logout` | Bearer | 10/min | Revoke refresh token |
| 4 | POST | `/auth/refresh` | — | 10/min | Rotate token pair |
| 5 | POST | `/auth/forgot-password` | — | **3/min** | Send reset email |
| 6 | POST | `/auth/reset-password` | — | 10/min | Apply reset token |
| 7 | POST | `/auth/google` | — | 10/min | Google OAuth sign-in |
| 8 | POST | `/auth/apple` | — | 10/min | Apple OAuth sign-in |
| 9 | GET | `/auth/me` | Bearer | 10/min | Get current user profile |
| 10 | PATCH | `/auth/profile` | Bearer | 10/min | Update name / avatar |
| 11 | POST | `/auth/change-password` | Bearer | 10/min | Change password |
| 12 | DELETE | `/auth/account` | Bearer | 10/min | Delete account |

#### Register
```bash
curl -X POST http://127.0.0.1:8001/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"Secret123","full_name":"Jane Doe"}'
```

#### Login
```bash
curl -X POST http://127.0.0.1:8001/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"Secret123"}'
```

#### Refresh token
```bash
curl -X POST http://127.0.0.1:8001/api/v1/auth/refresh \
  -H "Content-Type: application/json" \
  -d '{"refresh_token":"<your_refresh_token>"}'
```

---

### PDF Tool Endpoints (12)

All PDF endpoints require `Authorization: Bearer <access_token>`.
Rate limit: **30 requests/minute**.
Max upload: **50 MB** per file. Files must be valid PDFs (checked via magic bytes).

| # | Method | Path | Description |
|---|--------|------|-------------|
| 1 | POST | `/pdf/merge` | Merge 2+ PDFs |
| 2 | POST | `/pdf/split` | Extract pages from PDF |
| 3 | POST | `/pdf/compress` | Compress PDF (low/medium/high) |
| 4 | POST | `/pdf/image-to-pdf` | Convert image(s) to PDF |
| 5 | POST | `/pdf/pdf-to-image` | Render PDF pages as images *(requires Poppler)* |
| 6 | POST | `/pdf/watermark` | Add text or image watermark |
| 7 | POST | `/pdf/protect` | Password-protect PDF (AES-256) |
| 8 | POST | `/pdf/unlock` | Remove PDF password |
| 9 | POST | `/pdf/organize` | Reorder / rotate / delete pages |
| 10 | POST | `/pdf/sign` | Stamp signature image on page |
| 11 | POST | `/pdf/ocr` | OCR image → searchable PDF *(requires Tesseract)* |
| 12 | POST | `/pdf/edit` | Add text/highlight/draw annotations |

#### Merge
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/merge \
  -H "Authorization: Bearer $TOKEN" \
  -F "files=@a.pdf" -F "files=@b.pdf"
```

#### Split
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/split \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "pages=1-3,5"
```

#### Compress
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/compress \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "compression_level=medium"
```

#### Image to PDF
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/image-to-pdf \
  -H "Authorization: Bearer $TOKEN" \
  -F "images=@photo.png" -F "page_size=A4" -F "orientation=portrait"
```

#### PDF to Image
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/pdf-to-image \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "format=png" -F "quality=high"
```

#### Watermark (text)
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/watermark \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "watermark_type=text" -F "watermark_text=CONFIDENTIAL" -F "opacity=0.3"
```

#### Protect
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/protect \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "password=MySecret"
```

#### Unlock
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/unlock \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@locked.pdf" -F "password=MySecret"
```

#### Organize
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/organize \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F 'page_order=[3,1,2]' -F 'delete_pages=[4]'
```

#### Sign
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/sign \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" -F "signature_image=@sig.png" \
  -F "page=1" -F "x=50" -F "y=50" -F "width=100" -F "height=50"
```

#### OCR
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/ocr \
  -H "Authorization: Bearer $TOKEN" \
  -F "image=@scan.png" -F "language=eng" -F "searchable_pdf=true"
```

#### Edit (annotations)
```bash
curl -X POST http://127.0.0.1:8001/api/v1/pdf/edit \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@doc.pdf" \
  -F 'annotations=[{"type":"text","page":1,"x":100,"y":700,"text":"Hello","font_size":14}]'
```

---

### PDF Utility Endpoints (3)

| # | Method | Path | Auth | Description |
|---|--------|------|------|-------------|
| 13 | GET | `/pdf/formats` | — | List supported formats & limits |
| 14 | DELETE | `/pdf/file` | Bearer | Delete a generated storage file |
| 15 | GET | `/pdf/job/{job_id}` | Bearer | Async job status stub |

#### Get Formats
```bash
curl http://127.0.0.1:8001/api/v1/pdf/formats
```
```json
{
  "success": true,
  "data": {
    "compression_levels": ["low", "medium", "high"],
    "image_formats": ["png", "jpg"],
    "ocr_languages": ["eng", "fra", "deu", "spa", "ita", "por", "chi_sim"],
    "max_upload_size_mb": 50
  }
}
```

#### Delete Storage File
```bash
curl -X DELETE "http://127.0.0.1:8001/api/v1/pdf/file?file_url=http://127.0.0.1:8001/storage/merged/merged_abc123.pdf" \
  -H "Authorization: Bearer $TOKEN"
```

#### Job Status
```bash
curl http://127.0.0.1:8001/api/v1/pdf/job/my-job-id \
  -H "Authorization: Bearer $TOKEN"
```

---

## Rate Limiting

Rate limits are enforced per client IP address:

| Endpoint(s) | Limit |
|------------|-------|
| All auth routes | 10 requests/minute |
| `POST /auth/forgot-password` | 3 requests/minute |
| All PDF routes | 30 requests/minute |

When exceeded, the API returns `429 Too Many Requests`:
```json
{
  "success": false,
  "error_code": "RATE_LIMIT_EXCEEDED",
  "message": "Too many requests. Limit: 3 per 1 minute"
}
```

---

## Error Codes

All errors follow the standard envelope:
```json
{"success": false, "error_code": "...", "message": "..."}
```

| Code | HTTP | Description |
|------|------|-------------|
| `EMAIL_ALREADY_EXISTS` | 409 | Email is already registered |
| `INVALID_CREDENTIALS` | 401 | Wrong email/password |
| `TOKEN_INVALID` | 401 | Token is malformed or revoked |
| `TOKEN_EXPIRED` | 401 | Token has expired |
| `ACCOUNT_NOT_FOUND` | 404 | User does not exist |
| `INVALID_PDF` | 400 | File is not a valid PDF |
| `INVALID_PASSWORD` | 401 | Wrong PDF password |
| `INVALID_PAGE_RANGE` | 400 | Page number out of range |
| `FILE_TOO_LARGE` | 413 | Exceeds 50 MB limit |
| `MISSING_FILE` | 400 | No file uploaded |
| `UNSUPPORTED_FORMAT` | 400 | Unsupported file type |
| `PROCESSING_FAILED` | 500 | PDF operation failed |
| `RATE_LIMIT_EXCEEDED` | 429 | Too many requests |
| `VALIDATION_ERROR` | 422 | Invalid request body |

---

## Endpoint Status

| Endpoint | Status | Notes |
|----------|--------|-------|
| POST /auth/register | ✅ Working | |
| POST /auth/login | ✅ Working | |
| POST /auth/logout | ✅ Working | |
| POST /auth/refresh | ✅ Working | |
| POST /auth/forgot-password | ✅ Working | Email silently skipped if SMTP not configured |
| POST /auth/reset-password | ✅ Working | |
| POST /auth/google | ✅ Working | Requires valid Google ID token |
| POST /auth/apple | ✅ Working | Requires valid Apple identity token |
| GET /auth/me | ✅ Working | |
| PATCH /auth/profile | ✅ Working | |
| POST /auth/change-password | ✅ Working | |
| DELETE /auth/account | ✅ Working | |
| POST /pdf/merge | ✅ Working | |
| POST /pdf/split | ✅ Working | |
| POST /pdf/compress | ✅ Working | |
| POST /pdf/image-to-pdf | ✅ Working | |
| POST /pdf/pdf-to-image | ✅ Working | Requires Poppler in PATH or POPPLER_PATH |
| POST /pdf/watermark | ✅ Working | |
| POST /pdf/protect | ✅ Working | AES-256 encryption |
| POST /pdf/unlock | ✅ Working | |
| POST /pdf/organize | ✅ Working | |
| POST /pdf/sign | ✅ Working | |
| POST /pdf/ocr | ⚠️ Requires Tesseract | Install + set TESSERACT_PATH |
| POST /pdf/edit | ✅ Working | |
| GET /pdf/formats | ✅ Working | |
| DELETE /pdf/file | ✅ Working | Path-traversal protected |
| GET /pdf/job/{job_id} | ✅ Working | Stub — always returns "done" |
