# Bella Vista Panchkula – Flask App

Server-rendered reservation demo for Bella Vista with live availability, countdown timer, chatbot (Groq), and email stub endpoints.

## Requirements
- Python 3.10+
- pip / venv

## Setup
```bash
cd "C:\\bella vista"
python -m venv .venv
.\\.venv\\Scripts\\activate
pip install -r requirements.txt
```

## Run
```bash
.\\.venv\\Scripts\\activate
python app.py
```
App runs at http://127.0.0.1:5000

## Environment
- `GROQ_API_KEY` (optional; defaults to provided demo key)
- `GROQ_MODEL` (optional; default `llama-3.3-70b-versatile`)
- `SECRET_KEY` (optional; Flask session secret)

## Features
- Booking form with availability and countdown to selected slot.
- Rooftop gallery, AI Bot chat (Groq API), email stub for plans.
- Reservations and availability persisted in `data/` JSON files.

## Email Stub
POST `/api/email` with JSON:
```json
{ "name": "Guest", "email": "guest@example.com", "message": "Text" }
```
This logs to the server; replace with real SMTP/ESP in production.

## Chatbot
- Endpoint: `/api/chat` (Groq chat completions).
- Frontend widget on home page.

## Notes
- Images use remote Unsplash URLs.
- Development server only; use a production WSGI server for deployment.

