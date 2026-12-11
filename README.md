# SpendWise AI

A full-stack subscription and recurring bill tracker. The local demo includes user-scoped accounts, subscription management, bill review before saving, renewal views, spending analytics, activity history, and an AI chat fallback grounded in database totals.

## Requirements

- Python 3.10+
- Node.js 18+
- Optional: Gemini API key for bill text extraction and enhanced explanations
- Optional for image OCR: Tesseract OCR installed and on PATH

## Run on Windows PowerShell

From the project root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
python backend\seed_demo.py
python backend\app.py
```

In a second PowerShell terminal:

```powershell
npm install
npm run dev
```

Open http://localhost:5173. Demo login: `demo@spendwise.ai` / `Spendwise123`. You can also register a separate account. SQLite is created in the backend instance folder by Flask-SQLAlchemy.

## Gemini setup

Set `GEMINI_API_KEY` in `backend/.env`. The key is read only by Flask. When it is absent or the Gemini request fails, the app uses a sample extraction and deterministic assistant response. Uploaded bill details are always presented for review; the app never saves extracted subscription information until the user confirms.

## API overview

JWT auth: `/api/auth/register`, `/api/auth/login`, `/api/auth/me`. Authenticated APIs cover dashboard, subscriptions, bill extraction, renewals, duplicates, analytics, AI chat, notifications, approvals, activity, and settings. The Flask app creates tables on startup. Uploads are stored under `backend/uploads`.

## Current prototype boundaries

The app simulates approval workflows and does not connect to payment providers or cancel services. The backend checks renewal windows hourly and also generates reminders when the dashboard loads; email delivery is not enabled. Image OCR uses Tesseract when installed. Password change, theme settings, and configurable reminder preferences are not yet exposed in the UI.
