# ExamAI — AI-Powered Examination System

A full-stack AI examination system built with **Python (FastAPI + SQLite + scikit-learn)** on the backend and pure **HTML, CSS, and JavaScript** on the frontend.

Works **100% offline out of the box** using its built-in **Local NLP Engine** (TF-IDF cosine similarity + concept-coverage grading + document-grounded question synthesis), and seamlessly upgrades to **Google Gemini AI** when you provide a `GEMINI_API_KEY`.

## Features

- **Role-Based Auth**: Student & Instructor accounts (bcrypt + JWT).
- **AI Exam Builder (Instructor)**:
  - Generate MCQs and short-answer questions by topic, difficulty, and count.
  - Upload `.pdf`, `.docx`, `.txt`, or `.md` study notes (or paste text) to generate grounded questions.
  - Edit, add, remove questions, configure duration, passing score, proctoring, and publish status.
- **Timed Exam Runner (Student)**:
  - Live countdown timer with auto-submit at 0:00.
  - Question navigator palette (Answered, Flagged, Current, Unanswered).
  - Keyboard shortcuts (`←` / `→`) and localStorage autosave.
- **Built-in Proctoring Monitor**:
  - Logs tab switches, window blur, copy/paste attempts, and right-click events.
  - Calculates an **Integrity Score** and stores a full timestamped audit trail.
- **Instant AI Grading & Feedback**:
  - Exact grading with explanations for MCQs.
  - Semantic similarity + key-concept coverage grading for short-answer questions with matched/missed keywords and coaching feedback.
  - Instructor manual score override with automatic attempt recalculation.
- **Analytics & Light/Dark Theme**:
  - KPI dashboards, SVG score/integrity rings, topic mastery bars, and submission logs.

## Admin / User Access

- Public **Create Account** sirf **Student** accounts banata hai (Instructor/Admin role picker aur demo buttons removed hain; backend par role `student` hardcoded hai).
- `.env` (ya Render Environment Variables) me `ADMIN_EMAIL` aur `ADMIN_PASSWORD` set karein — startup par wahi Admin / Instructor account ban jayega.
- Admin / Instructor **Manage Users** tab se sab students, unke scores, aur reports dekh sakta hai aur naye accounts add/delete kar sakta hai.
- Student sirf assigned exams de sakta hai aur apni report download kar sakta hai.

## Project Structure

```
ai-exam-system/
├── backend/
│   ├── main.py         # FastAPI REST API + static file server
│   ├── ai_engine.py    # Dual-mode AI engine (Local NLP + Gemini API)
│   ├── auth.py         # bcrypt hashing + JWT auth dependencies
│   ├── config.py       # Environment & runtime settings
│   ├── database.py     # SQLite schema & connection helper
│   └── seed.py         # Admin account & sample exam seeding
├── frontend/
│   ├── index.html      # SPA shell
│   ├── styles.css      # Light/Dark modern UI design system
│   └── app.js          # Vanilla JS client & proctoring monitor
├── requirements.txt
└── .env.example
```

## Quick Start

1. Navigate to the project folder:
   ```powershell
   cd "C:\Users\Jil Patel\.gemini\antigravity\scratch\ai-exam-system"
   ```

2. Install dependencies (if not already installed):
   ```powershell
   pip install -r requirements.txt
   ```

3. *(Optional)* Enable live Gemini AI by copying `.env.example` to `.env` and setting `GEMINI_API_KEY` (or configure it directly from **AI Engine Settings** inside the Instructor portal).

4. Start the server:
   ```powershell
   python -m uvicorn backend.main:app --reload --port 8000
   ```

5. Open **http://127.0.0.1:8000** in your browser.
