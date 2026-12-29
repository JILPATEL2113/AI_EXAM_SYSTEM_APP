"""FastAPI backend server for ExamAI — AI-Powered Examination System."""

from __future__ import annotations

import csv
import html as html_lib
import io
import json
import re
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ai_engine import (
    build_attempt_summary,
    extract_text_from_upload,
    generate_questions,
    grade_mcq,
    grade_short_answer,
    test_gemini_connection,
)
from .auth import create_access_token, get_current_user, hash_password, require_instructor, verify_password
from .config import FRONTEND_DIR, settings
from .database import get_db, init_db
from .seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_database()
    yield


app = FastAPI(title="ExamAI API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)


class CreateUserRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["student", "instructor"] = "student"


class LoginRequest(BaseModel):
    email: str
    password: str


class AISettingsUpdate(BaseModel):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"


class GenerateQuestionsRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=120)
    difficulty: Literal["Beginner", "Intermediate", "Advanced"] = "Intermediate"
    mcq_count: int = Field(default=4, ge=0, le=15)
    short_count: int = Field(default=2, ge=0, le=8)
    source_text: str = ""


class QuestionInput(BaseModel):
    question_type: Literal["mcq", "short_answer"]
    prompt: str = Field(..., min_length=4)
    options: Optional[List[str]] = None
    correct_answer: str = Field(..., min_length=1)
    keywords: List[str] = Field(default_factory=list)
    explanation: str = ""
    points: int = Field(default=1, ge=1, le=20)
    difficulty: str = "Intermediate"
    topic: str = "General"


class CreateExamRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=140)
    description: str = ""
    subject: str = "General"
    difficulty: Literal["Beginner", "Intermediate", "Advanced"] = "Intermediate"
    duration_minutes: int = Field(default=20, ge=2, le=180)
    passing_score: int = Field(default=60, ge=1, le=100)
    proctoring_enabled: bool = True
    is_published: bool = True
    questions: List[QuestionInput] = Field(..., min_length=1)


class UpdateExamRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: Optional[int] = Field(default=None, ge=2, le=180)
    passing_score: Optional[int] = Field(default=None, ge=1, le=100)
    proctoring_enabled: Optional[bool] = None
    is_published: Optional[bool] = None


class ProctorEventRequest(BaseModel):
    event_type: Literal["tab_switch", "window_blur", "copy_attempt", "paste_attempt", "context_menu", "fullscreen_exit"]
    details: str = ""


class AnswerSubmission(BaseModel):
    question_id: int
    response_text: str = ""


class SubmitAttemptRequest(BaseModel):
    time_spent_seconds: int = Field(default=0, ge=0)
    answers: List[AnswerSubmission] = Field(default_factory=list)


class OverrideGradeRequest(BaseModel):
    awarded_points: float = Field(..., ge=0)
    feedback: str = ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

EVENT_PENALTY = {
    "tab_switch": 8,
    "fullscreen_exit": 8,
    "window_blur": 5,
    "paste_attempt": 6,
    "copy_attempt": 4,
    "context_menu": 2,
}


def _compute_integrity(events: List[Dict[str, Any]]) -> int:
    penalty = sum(EVENT_PENALTY.get(e["event_type"], 4) for e in events)
    return max(0, 100 - penalty)


def _format_question(row: Any, include_answers: bool) -> Dict[str, Any]:
    d = dict(row)
    options = json.loads(d["options_json"]) if d.get("options_json") else None
    keywords = json.loads(d["keywords_json"]) if d.get("keywords_json") else []
    item: Dict[str, Any] = {
        "id": d["id"],
        "exam_id": d["exam_id"],
        "order_index": d["order_index"],
        "question_type": d["question_type"],
        "prompt": d["prompt"],
        "options": options,
        "points": d["points"],
        "difficulty": d["difficulty"],
        "topic": d["topic"],
    }
    if include_answers:
        item["correct_answer"] = d["correct_answer"]
        item["keywords"] = keywords
        item["explanation"] = d["explanation"]
    return item


def _load_attempt_report(conn, attempt_id: int) -> Dict[str, Any]:
    att = conn.execute(
        """
        SELECT a.*, e.title AS exam_title, e.subject AS exam_subject,
               e.passing_score AS exam_passing_score, e.proctoring_enabled,
               u.name AS student_name, u.email AS student_email
        FROM attempts a
        JOIN exams e ON e.id = a.exam_id
        JOIN users u ON u.id = a.student_id
        WHERE a.id = ?
        """,
        (attempt_id,),
    ).fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Attempt not found.")

    answer_rows = conn.execute(
        """
        SELECT ans.*, q.question_type, q.prompt, q.options_json, q.correct_answer,
               q.explanation, q.topic, q.difficulty, q.order_index
        FROM answers ans
        JOIN questions q ON q.id = ans.question_id
        WHERE ans.attempt_id = ?
        ORDER BY q.order_index ASC, q.id ASC
        """,
        (attempt_id,),
    ).fetchall()

    answers_out: List[Dict[str, Any]] = []
    topic_map: Dict[str, Dict[str, float]] = defaultdict(lambda: {"awarded": 0.0, "max": 0.0, "count": 0})
    for r in answer_rows:
        rd = dict(r)
        topic = rd["topic"] or "General"
        topic_map[topic]["awarded"] += float(rd["awarded_points"])
        topic_map[topic]["max"] += float(rd["max_points"])
        topic_map[topic]["count"] += 1
        answers_out.append({
            "id": rd["id"],
            "question_id": rd["question_id"],
            "question_type": rd["question_type"],
            "prompt": rd["prompt"],
            "options": json.loads(rd["options_json"]) if rd.get("options_json") else None,
            "correct_answer": rd["correct_answer"],
            "explanation": rd["explanation"],
            "topic": topic,
            "difficulty": rd["difficulty"],
            "response_text": rd["response_text"],
            "awarded_points": rd["awarded_points"],
            "max_points": rd["max_points"],
            "is_correct": bool(rd["is_correct"]),
            "similarity_score": rd["similarity_score"],
            "matched_keywords": json.loads(rd["matched_keywords_json"]) if rd.get("matched_keywords_json") else [],
            "missed_keywords": json.loads(rd["missed_keywords_json"]) if rd.get("missed_keywords_json") else [],
            "feedback": rd["feedback"],
            "overridden": bool(rd["overridden"]),
        })

    topic_breakdown = []
    for topic, stats in topic_map.items():
        pct = (stats["awarded"] / stats["max"] * 100.0) if stats["max"] > 0 else 0.0
        topic_breakdown.append({
            "topic": topic,
            "awarded": round(stats["awarded"], 2),
            "max": round(stats["max"], 2),
            "percentage": round(pct, 1),
            "questions": int(stats["count"]),
        })
    topic_breakdown.sort(key=lambda x: x["percentage"], reverse=True)

    events = [
        dict(ev)
        for ev in conn.execute(
            "SELECT id, event_type, severity, details, created_at FROM proctoring_events WHERE attempt_id = ? ORDER BY id ASC",
            (attempt_id,),
        ).fetchall()
    ]

    att_dict = dict(att)
    att_dict["passed"] = bool(att_dict["passed"])
    att_dict["proctoring_enabled"] = bool(att_dict["proctoring_enabled"])
    att_dict["answers"] = answers_out
    att_dict["topic_breakdown"] = topic_breakdown
    att_dict["proctoring_events"] = events
    return att_dict


# ---------------------------------------------------------------------------
# Health & Auth Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "ai_mode": settings.ai_mode,
        "gemini_model": settings.gemini_model,
    }


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest):
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    with get_db() as conn:
        exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        # Always force student role on public registration — never allow self-signup as instructor/admin
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, 'student')",
            (payload.name.strip(), email, hash_password(payload.password)),
        )
        user_id = int(cur.lastrowid)
        user = dict(
            conn.execute(
                "SELECT id, name, email, role, created_at FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        )
    token = create_access_token(user["id"], user["email"], user["role"], user["name"])
    return {"token": token, "user": user}


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    email = payload.email.strip().lower()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user = {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"],
    }
    token = create_access_token(user["id"], user["email"], user["role"], user["name"])
    return {"token": token, "user": user}


@app.get("/api/auth/me")
def me(user: Dict[str, Any] = Depends(get_current_user)):
    return {"user": user, "ai_mode": settings.ai_mode}


# ---------------------------------------------------------------------------
# User Management Endpoints (Instructor / Admin Only)
# ---------------------------------------------------------------------------

@app.get("/api/users")
def list_users(_instructor: Dict[str, Any] = Depends(require_instructor)):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.role, u.created_at,
                   (SELECT COUNT(*) FROM attempts a WHERE a.student_id = u.id AND a.status = 'submitted') AS attempt_count,
                   (SELECT ROUND(AVG(a.percentage), 1) FROM attempts a WHERE a.student_id = u.id AND a.status = 'submitted') AS avg_score,
                   (SELECT MAX(a.submitted_at) FROM attempts a WHERE a.student_id = u.id AND a.status = 'submitted') AS last_submitted_at
            FROM users u
            ORDER BY u.role DESC, u.id ASC
            """
        ).fetchall()
    return {"users": [dict(r) for r in rows]}


@app.post("/api/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: CreateUserRequest, _instructor: Dict[str, Any] = Depends(require_instructor)):
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    with get_db() as conn:
        exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            (payload.name.strip(), email, hash_password(payload.password), payload.role),
        )
        user_id = int(cur.lastrowid)
        user = dict(
            conn.execute(
                "SELECT id, name, email, role, created_at FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        )
    user["attempt_count"] = 0
    return {"user": user}


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, instructor: Dict[str, Any] = Depends(require_instructor)):
    if user_id == instructor["id"]:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")
    with get_db() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="User not found.")
    return {"deleted": True, "user_id": user_id}


# ---------------------------------------------------------------------------
# AI Settings Endpoints (Instructor / Admin Only)
# ---------------------------------------------------------------------------

@app.get("/api/settings/ai")
def get_ai_settings(_instructor: Dict[str, Any] = Depends(require_instructor)):
    key = settings.gemini_api_key
    masked = f"{key[:4]}...{key[-4:]}" if len(key) >= 10 else ("Configured" if key else "")
    return {
        "ai_mode": settings.ai_mode,
        "gemini_model": settings.gemini_model,
        "has_key": bool(key),
        "masked_key": masked,
    }


@app.post("/api/settings/ai")
def update_ai_settings(payload: AISettingsUpdate, _instructor: Dict[str, Any] = Depends(require_instructor)):
    if payload.gemini_api_key.strip() != "__KEEP__":
        settings.gemini_api_key = payload.gemini_api_key.strip()
    if payload.gemini_model.strip():
        settings.gemini_model = payload.gemini_model.strip()
    return {
        "ai_mode": settings.ai_mode,
        "gemini_model": settings.gemini_model,
        "has_key": bool(settings.gemini_api_key),
        "message": (
            f"Gemini AI enabled ({settings.gemini_model})."
            if settings.gemini_api_key
            else "Switched to Local NLP Engine (offline mode)."
        ),
    }


@app.post("/api/settings/ai/test")
def check_gemini(_instructor: Dict[str, Any] = Depends(require_instructor)):
    ok, message = test_gemini_connection()
    return {"ok": ok, "message": message, "ai_mode": settings.ai_mode}


# ---------------------------------------------------------------------------
# AI Generation & Document Extraction
# ---------------------------------------------------------------------------

@app.post("/api/ai/extract-document")
async def extract_document(
    file: UploadFile = File(...),
    _instructor: Dict[str, Any] = Depends(require_instructor),
):
    content = await file.read()
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (maximum 8 MB).")
    try:
        text = extract_text_from_upload(file.filename or "notes.txt", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse document: {exc}")

    if not text:
        raise HTTPException(status_code=400, detail="No readable text was found in this file.")
    return {
        "filename": file.filename,
        "characters": len(text),
        "word_count": len(text.split()),
        "text": text[:15000],
    }


@app.post("/api/ai/generate-questions")
def api_generate_questions(
    payload: GenerateQuestionsRequest,
    _instructor: Dict[str, Any] = Depends(require_instructor),
):
    questions, engine = generate_questions(
        topic=payload.topic,
        difficulty=payload.difficulty,
        mcq_count=payload.mcq_count,
        short_count=payload.short_count,
        source_text=payload.source_text,
    )
    return {
        "questions": questions,
        "engine": engine,
        "count": len(questions),
    }


# ---------------------------------------------------------------------------
# Exams CRUD
# ---------------------------------------------------------------------------

@app.get("/api/exams")
def list_exams(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        if user["role"] == "instructor":
            rows = conn.execute(
                """
                SELECT e.*, u.name AS creator_name,
                       (SELECT COUNT(*) FROM questions q WHERE q.exam_id = e.id) AS question_count,
                       (SELECT COALESCE(SUM(q.points), 0) FROM questions q WHERE q.exam_id = e.id) AS total_points,
                       (SELECT COUNT(*) FROM attempts a WHERE a.exam_id = e.id AND a.status = 'submitted') AS attempt_count,
                       (SELECT ROUND(AVG(a.percentage), 1) FROM attempts a WHERE a.exam_id = e.id AND a.status = 'submitted') AS avg_score
                FROM exams e
                JOIN users u ON u.id = e.created_by
                ORDER BY e.created_at DESC, e.id DESC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT e.*, u.name AS creator_name,
                       (SELECT COUNT(*) FROM questions q WHERE q.exam_id = e.id) AS question_count,
                       (SELECT COALESCE(SUM(q.points), 0) FROM questions q WHERE q.exam_id = e.id) AS total_points,
                       (SELECT COUNT(*) FROM attempts a WHERE a.exam_id = e.id AND a.student_id = ? AND a.status = 'submitted') AS my_attempts,
                       (SELECT ROUND(MAX(a.percentage), 1) FROM attempts a WHERE a.exam_id = e.id AND a.student_id = ? AND a.status = 'submitted') AS best_score
                FROM exams e
                JOIN users u ON u.id = e.created_by
                WHERE e.is_published = 1
                ORDER BY e.created_at DESC, e.id DESC
                """,
                (user["id"], user["id"]),
            ).fetchall()

    exams = []
    for r in rows:
        d = dict(r)
        d["proctoring_enabled"] = bool(d["proctoring_enabled"])
        d["is_published"] = bool(d["is_published"])
        exams.append(d)
    return {"exams": exams}


@app.post("/api/exams", status_code=status.HTTP_201_CREATED)
def create_exam(payload: CreateExamRequest, instructor: Dict[str, Any] = Depends(require_instructor)):
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO exams
                (title, description, subject, difficulty, duration_minutes, passing_score, proctoring_enabled, is_published, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.description.strip(),
                payload.subject.strip() or "General",
                payload.difficulty,
                payload.duration_minutes,
                payload.passing_score,
                1 if payload.proctoring_enabled else 0,
                1 if payload.is_published else 0,
                instructor["id"],
            ),
        )
        exam_id = int(cur.lastrowid)
        for idx, q in enumerate(payload.questions):
            if q.question_type == "mcq" and (not q.options or len(q.options) < 2):
                raise HTTPException(status_code=400, detail=f"Question {idx + 1} (MCQ) needs at least 2 options.")
            conn.execute(
                """
                INSERT INTO questions
                    (exam_id, order_index, question_type, prompt, options_json, correct_answer, keywords_json, explanation, points, difficulty, topic)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exam_id,
                    idx,
                    q.question_type,
                    q.prompt.strip(),
                    json.dumps(q.options) if q.options else None,
                    q.correct_answer.strip(),
                    json.dumps(q.keywords),
                    q.explanation.strip(),
                    q.points,
                    q.difficulty,
                    q.topic or payload.subject,
                ),
            )
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        q_rows = conn.execute(
            "SELECT * FROM questions WHERE exam_id = ? ORDER BY order_index ASC", (exam_id,)
        ).fetchall()

    out = dict(row)
    out["proctoring_enabled"] = bool(out["proctoring_enabled"])
    out["is_published"] = bool(out["is_published"])
    out["questions"] = [_format_question(q, include_answers=True) for q in q_rows]
    return {"exam": out}


def _safe_filename(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (text or "export").strip()).strip("_")
    return (cleaned[:60] or "export").lower()


def _render_report_html(report: Dict[str, Any]) -> str:
    e = html_lib.escape
    status_color = "#059669" if report["passed"] else "#e11d48"
    status_text = "PASSED" if report["passed"] else "DID NOT PASS"

    topic_rows = "".join(
        f"""
        <tr>
          <td>{e(str(t['topic']))}</td>
          <td>{t['awarded']} / {t['max']}</td>
          <td><strong>{t['percentage']}%</strong></td>
        </tr>"""
        for t in (report.get("topic_breakdown") or [])
    )

    answer_blocks = []
    for idx, ans in enumerate(report.get("answers") or [], start=1):
        ratio = (ans["awarded_points"] / ans["max_points"]) if ans["max_points"] else 0
        border = "#059669" if ratio >= 0.7 else ("#d97706" if ratio > 0 else "#e11d48")
        matched = ", ".join(ans.get("matched_keywords") or [])
        missed = ", ".join(ans.get("missed_keywords") or [])
        kw_html = ""
        if ans["question_type"] == "short_answer" and (matched or missed):
            kw_html = f'<div class="meta"><strong>Matched concepts:</strong> {e(matched or "None")} | <strong>Missed:</strong> {e(missed or "None")}</div>'
        answer_blocks.append(
            f"""
            <div class="q-card" style="border-left: 4px solid {border};">
              <div class="q-head">
                <span><strong>Q{idx}.</strong> [{e(ans['topic'])} · {e(ans['question_type'].upper())}]</span>
                <strong>{ans['awarded_points']} / {ans['max_points']} pts</strong>
              </div>
              <p class="prompt">{e(ans['prompt'])}</p>
              <div class="box"><strong>Submitted Answer:</strong> {e(ans['response_text'] or 'No answer provided')}</div>
              <div class="box ref"><strong>{'Correct Answer' if ans['question_type'] == 'mcq' else 'Model Answer'}:</strong> {e(ans['correct_answer'])}</div>
              <div class="meta"><strong>AI Feedback:</strong> {e(ans['feedback'])}</div>
              {kw_html}
            </div>"""
        )

    event_rows = "".join(
        f"<tr><td>{e(ev['event_type'].replace('_', ' '))}</td><td>{e(ev['severity'])}</td><td>{e(ev.get('details') or '')}</td><td>{e(ev['created_at'])}</td></tr>"
        for ev in (report.get("proctoring_events") or [])
    )
    events_section = (
        f"<table><thead><tr><th>Event</th><th>Severity</th><th>Details</th><th>Time</th></tr></thead><tbody>{event_rows}</tbody></table>"
        if event_rows
        else "<p style='color:#059669;font-weight:600;'>Clean session — no proctoring events logged.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>ExamAI Report — {e(report['exam_title'])}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 32px; line-height: 1.5; }}
  .wrap {{ max-width: 860px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 32px; }}
  .header {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #e2e8f0; padding-bottom: 18px; margin-bottom: 22px; gap: 16px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; }}
  h2 {{ margin: 26px 0 12px; font-size: 17px; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }}
  .badge {{ display: inline-block; padding: 5px 12px; border-radius: 999px; font-weight: 700; font-size: 13px; color: #fff; background: {status_color}; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 18px 0; }}
  .stat {{ background: #f1f5f9; padding: 12px 14px; border-radius: 10px; }}
  .stat span {{ display: block; font-size: 12px; color: #64748b; text-transform: uppercase; font-weight: 600; }}
  .stat strong {{ font-size: 20px; }}
  .summary {{ background: #eef2ff; color: #312e81; padding: 14px 16px; border-radius: 10px; font-size: 14px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; margin-top: 8px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid #e2e8f0; }}
  th {{ font-size: 12px; text-transform: uppercase; color: #64748b; }}
  .q-card {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; page-break-inside: avoid; }}
  .q-head {{ display: flex; justify-content: space-between; gap: 10px; font-size: 13px; color: #475569; margin-bottom: 6px; }}
  .prompt {{ margin: 4px 0 10px; font-weight: 700; font-size: 15px; }}
  .box {{ background: #f8fafc; padding: 8px 10px; border-radius: 7px; font-size: 13px; margin-bottom: 6px; }}
  .box.ref {{ background: #eef2ff; }}
  .meta {{ font-size: 13px; color: #334155; margin-top: 4px; }}
  .print-btn {{ position: fixed; top: 16px; right: 16px; background: #4f46e5; color: #fff; border: none; padding: 9px 14px; border-radius: 8px; font-weight: 600; cursor: pointer; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .wrap {{ border: none; padding: 16px; }} .print-btn {{ display: none; }} }}
</style>
</head>
<body>
<button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
<div class="wrap">
  <div class="header">
    <div>
      <h1>{e(report['exam_title'])}</h1>
      <div style="color:#475569;font-size:14px;">Student: <strong>{e(report['student_name'])}</strong> ({e(report['student_email'])})</div>
      <div style="color:#64748b;font-size:13px;">Submitted: {e(str(report.get('submitted_at') or ''))} · Grading Engine: {e(report.get('grading_mode') or 'local_nlp')}</div>
    </div>
    <span class="badge">{status_text}</span>
  </div>
  <div class="stats">
    <div class="stat"><span>Score</span><strong>{report['percentage']}%</strong></div>
    <div class="stat"><span>Points</span><strong>{report['score']} / {report['max_score']}</strong></div>
    <div class="stat"><span>Integrity</span><strong>{report['integrity_score']}%</strong></div>
    <div class="stat"><span>Time Spent</span><strong>{int(report.get('time_spent_seconds', 0)) // 60}m {int(report.get('time_spent_seconds', 0)) % 60}s</strong></div>
  </div>
  <div class="summary">{e(report.get('ai_summary') or '')}</div>
  <h2>Topic Mastery Breakdown</h2>
  <table><thead><tr><th>Topic</th><th>Points</th><th>Score</th></tr></thead><tbody>{topic_rows or '<tr><td colspan="3">—</td></tr>'}</tbody></table>
  <h2>Question-by-Question Review</h2>
  {''.join(answer_blocks)}
  <h2>Proctoring Integrity Log</h2>
  {events_section}
</div>
</body>
</html>"""


def _render_exam_html(exam: Dict[str, Any], questions: List[Dict[str, Any]], include_answers: bool) -> str:
    e = html_lib.escape
    letters = ["A", "B", "C", "D", "E", "F"]
    q_blocks = []
    for idx, q in enumerate(questions, start=1):
        if q["question_type"] == "mcq":
            opts = "".join(
                f"<li><strong>{letters[i] if i < len(letters) else i + 1}.</strong> {e(str(opt))}</li>"
                for i, opt in enumerate(q.get("options") or [])
            )
            body = f"<ul class='opts'>{opts}</ul>"
        else:
            body = "<div class='lines'><div></div><div></div><div></div><div></div></div>"

        ans_html = ""
        if include_answers:
            ans_html = (
                f"<div class='ans'><strong>Answer:</strong> {e(q['correct_answer'])}"
                + (f"<br/><strong>Explanation:</strong> {e(q['explanation'])}" if q.get("explanation") else "")
                + "</div>"
            )
        q_blocks.append(
            f"""
            <div class="q-item">
              <div class="q-title"><strong>Q{idx}.</strong> {e(q['prompt'])} <span class="pts">[{q['points']} pt{'s' if q['points'] != 1 else ''}]</span></div>
              {body}
              {ans_html}
            </div>"""
        )

    title_suffix = " (With Answer Key)" if include_answers else " (Question Paper)"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>{e(exam['title'])}{title_suffix}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; margin: 0; padding: 32px; background: #f8fafc; line-height: 1.5; }}
  .paper {{ max-width: 820px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 36px; }}
  .head {{ border-bottom: 2px solid #0f172a; padding-bottom: 14px; margin-bottom: 24px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; }}
  .meta {{ color: #475569; font-size: 13px; display: flex; flex-wrap: wrap; gap: 18px; }}
  .student-info {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-top: 14px; font-size: 13px; }}
  .student-info span {{ border-bottom: 1px solid #94a3b8; display: inline-block; width: 65%; }}
  .q-item {{ margin-bottom: 22px; page-break-inside: avoid; }}
  .q-title {{ font-size: 15px; margin-bottom: 8px; }}
  .pts {{ color: #64748b; font-size: 13px; font-weight: 600; }}
  .opts {{ list-style: none; padding-left: 16px; margin: 0; display: grid; gap: 6px; font-size: 14px; }}
  .lines div {{ border-bottom: 1px dashed #cbd5e1; height: 26px; }}
  .ans {{ margin-top: 10px; background: #eef2ff; border-left: 3px solid #4f46e5; padding: 8px 12px; font-size: 13px; color: #1e1b4b; }}
  .print-btn {{ position: fixed; top: 16px; right: 16px; background: #4f46e5; color: #fff; border: none; padding: 9px 14px; border-radius: 8px; font-weight: 600; cursor: pointer; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .paper {{ border: none; padding: 12px; }} .print-btn {{ display: none; }} }}
</style>
</head>
<body>
<button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
<div class="paper">
  <div class="head">
    <h1>{e(exam['title'])}{title_suffix}</h1>
    <div class="meta">
      <span><strong>Subject:</strong> {e(exam['subject'])}</span>
      <span><strong>Difficulty:</strong> {e(exam['difficulty'])}</span>
      <span><strong>Duration:</strong> {exam['duration_minutes']} minutes</span>
      <span><strong>Pass Score:</strong> {exam['passing_score']}%</span>
      <span><strong>Questions:</strong> {len(questions)}</span>
    </div>
    {'' if include_answers else '<div class="student-info"><div>Name: <span></span></div><div>Date: <span></span></div></div>'}
  </div>
  {''.join(q_blocks)}
</div>
</body>
</html>"""


@app.get("/api/exams/{exam_id}/export")
def export_exam(
    exam_id: int,
    format: Literal["html", "json"] = Query(default="html"),
    include_answers: bool = Query(default=False),
    user: Dict[str, Any] = Depends(require_instructor),
):
    if include_answers and user["role"] != "instructor":
        raise HTTPException(status_code=403, detail="Only instructors can export exam answer keys.")

    with get_db() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Exam not found.")
        if user["role"] != "instructor" and not row["is_published"]:
            raise HTTPException(status_code=403, detail="This exam is not published yet.")
        q_rows = conn.execute(
            "SELECT * FROM questions WHERE exam_id = ? ORDER BY order_index ASC, id ASC",
            (exam_id,),
        ).fetchall()

    exam = dict(row)
    exam["proctoring_enabled"] = bool(exam["proctoring_enabled"])
    exam["is_published"] = bool(exam["is_published"])
    questions = [_format_question(q, include_answers=include_answers) for q in q_rows]
    slug = _safe_filename(exam["title"])
    suffix = "answer_key" if include_answers else "question_paper"

    if format == "json":
        payload = {"exam": exam, "questions": questions}
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{slug}_{suffix}.json"'},
        )

    html_doc = _render_exam_html(exam, questions, include_answers)
    return Response(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}_{suffix}.html"'},
    )


@app.get("/api/exams/{exam_id}")
def get_exam(exam_id: int, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Exam not found.")
        if user["role"] != "instructor" and not row["is_published"]:
            raise HTTPException(status_code=403, detail="This exam is not published yet.")
        q_rows = conn.execute(
            "SELECT * FROM questions WHERE exam_id = ? ORDER BY order_index ASC, id ASC",
            (exam_id,),
        ).fetchall()

    out = dict(row)
    out["proctoring_enabled"] = bool(out["proctoring_enabled"])
    out["is_published"] = bool(out["is_published"])
    out["questions"] = [_format_question(q, include_answers=(user["role"] == "instructor")) for q in q_rows]
    return {"exam": out}


@app.patch("/api/exams/{exam_id}")
def update_exam(exam_id: int, payload: UpdateExamRequest, _instructor: Dict[str, Any] = Depends(require_instructor)):
    updates = []
    params: List[Any] = []
    for field in ("title", "description", "duration_minutes", "passing_score"):
        val = getattr(payload, field)
        if val is not None:
            updates.append(f"{field} = ?")
            params.append(val)
    if payload.proctoring_enabled is not None:
        updates.append("proctoring_enabled = ?")
        params.append(1 if payload.proctoring_enabled else 0)
    if payload.is_published is not None:
        updates.append("is_published = ?")
        params.append(1 if payload.is_published else 0)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided to update.")

    params.append(exam_id)
    with get_db() as conn:
        cur = conn.execute(f"UPDATE exams SET {', '.join(updates)} WHERE id = ?", params)
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Exam not found.")
        row = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
    out = dict(row)
    out["proctoring_enabled"] = bool(out["proctoring_enabled"])
    out["is_published"] = bool(out["is_published"])
    return {"exam": out}


@app.delete("/api/exams/{exam_id}")
def delete_exam(exam_id: int, _instructor: Dict[str, Any] = Depends(require_instructor)):
    with get_db() as conn:
        cur = conn.execute("DELETE FROM exams WHERE id = ?", (exam_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Exam not found.")
    return {"deleted": True, "exam_id": exam_id}


# ---------------------------------------------------------------------------
# Exam Attempts, Proctoring & AI Grading
# ---------------------------------------------------------------------------

@app.post("/api/exams/{exam_id}/start")
def start_exam(exam_id: int, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found.")
        if user["role"] != "instructor" and not exam["is_published"]:
            raise HTTPException(status_code=403, detail="This exam is currently closed.")

        q_rows = conn.execute(
            "SELECT * FROM questions WHERE exam_id = ? ORDER BY order_index ASC, id ASC",
            (exam_id,),
        ).fetchall()
        max_score = float(sum(int(q["points"]) for q in q_rows))

        cur = conn.execute(
            """
            INSERT INTO attempts (exam_id, student_id, status, max_score, grading_mode)
            VALUES (?, ?, 'in_progress', ?, ?)
            """,
            (exam_id, user["id"], max_score, settings.ai_mode),
        )
        attempt_id = int(cur.lastrowid)

    exam_out = dict(exam)
    exam_out["proctoring_enabled"] = bool(exam_out["proctoring_enabled"])
    exam_out["is_published"] = bool(exam_out["is_published"])
    return {
        "attempt_id": attempt_id,
        "exam": exam_out,
        "questions": [_format_question(q, include_answers=False) for q in q_rows],
    }


@app.post("/api/attempts/{attempt_id}/proctor-event")
def log_proctor_event(
    attempt_id: int,
    payload: ProctorEventRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        att = conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attempt not found.")
        if att["student_id"] != user["id"] and user["role"] != "instructor":
            raise HTTPException(status_code=403, detail="Not authorized for this attempt.")
        if att["status"] == "submitted":
            return {"ignored": True, "integrity_score": att["integrity_score"]}

        severity = "high" if payload.event_type in ("tab_switch", "fullscreen_exit", "paste_attempt") else "warning"
        conn.execute(
            "INSERT INTO proctoring_events (attempt_id, event_type, severity, details) VALUES (?, ?, ?, ?)",
            (attempt_id, payload.event_type, severity, payload.details[:240]),
        )
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT event_type FROM proctoring_events WHERE attempt_id = ?", (attempt_id,)
            ).fetchall()
        ]
        integrity_score = _compute_integrity(events)
        conn.execute(
            "UPDATE attempts SET integrity_score = ? WHERE id = ?",
            (integrity_score, attempt_id),
        )
    return {
        "logged": True,
        "event_count": len(events),
        "integrity_score": integrity_score,
    }


@app.post("/api/attempts/{attempt_id}/submit")
def submit_attempt(
    attempt_id: int,
    payload: SubmitAttemptRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        att = conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attempt not found.")
        if att["student_id"] != user["id"] and user["role"] != "instructor":
            raise HTTPException(status_code=403, detail="Not authorized to submit this attempt.")
        if att["status"] == "submitted":
            return {"attempt": _load_attempt_report(conn, attempt_id)}

        exam = conn.execute("SELECT * FROM exams WHERE id = ?", (att["exam_id"],)).fetchone()
        questions = conn.execute(
            "SELECT * FROM questions WHERE exam_id = ? ORDER BY order_index ASC, id ASC",
            (att["exam_id"],),
        ).fetchall()

        submitted_map = {a.question_id: a.response_text for a in payload.answers}

        total_awarded = 0.0
        total_max = 0.0
        used_modes = set()
        topic_stats: Dict[str, Dict[str, float]] = defaultdict(lambda: {"awarded": 0.0, "max": 0.0})

        for q in questions:
            q_id = q["id"]
            response = submitted_map.get(q_id, "")
            max_pts = int(q["points"])
            total_max += float(max_pts)
            keywords = json.loads(q["keywords_json"]) if q["keywords_json"] else []

            if q["question_type"] == "mcq":
                graded = grade_mcq(response, q["correct_answer"], max_pts, q["explanation"])
            else:
                graded = grade_short_answer(
                    q["prompt"], response, q["correct_answer"], keywords, max_pts
                )
                used_modes.add(graded["grading_mode"])

            total_awarded += graded["awarded_points"]
            topic = q["topic"] or "General"
            topic_stats[topic]["awarded"] += graded["awarded_points"]
            topic_stats[topic]["max"] += float(max_pts)

            conn.execute(
                """
                INSERT INTO answers
                    (attempt_id, question_id, response_text, awarded_points, max_points, is_correct,
                     similarity_score, matched_keywords_json, missed_keywords_json, feedback)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(attempt_id, question_id) DO UPDATE SET
                    response_text = excluded.response_text,
                    awarded_points = excluded.awarded_points,
                    max_points = excluded.max_points,
                    is_correct = excluded.is_correct,
                    similarity_score = excluded.similarity_score,
                    matched_keywords_json = excluded.matched_keywords_json,
                    missed_keywords_json = excluded.missed_keywords_json,
                    feedback = excluded.feedback
                """,
                (
                    attempt_id,
                    q_id,
                    response,
                    graded["awarded_points"],
                    graded["max_points"],
                    graded["is_correct"],
                    graded["similarity_score"],
                    json.dumps(graded["matched_keywords"]),
                    json.dumps(graded["missed_keywords"]),
                    graded["feedback"],
                ),
            )

        percentage = round((total_awarded / total_max * 100.0) if total_max > 0 else 0.0, 1)
        passed = 1 if percentage >= float(exam["passing_score"]) else 0

        events = [
            dict(r)
            for r in conn.execute(
                "SELECT event_type FROM proctoring_events WHERE attempt_id = ?", (attempt_id,)
            ).fetchall()
        ]
        integrity_score = _compute_integrity(events)

        topic_breakdown = [
            {
                "topic": t,
                "percentage": round((s["awarded"] / s["max"] * 100.0) if s["max"] > 0 else 0.0, 1),
            }
            for t, s in topic_stats.items()
        ]
        ai_summary = build_attempt_summary(
            exam["title"], percentage, bool(passed), integrity_score, topic_breakdown
        )
        grading_mode = "gemini" if "gemini" in used_modes else "local_nlp"

        conn.execute(
            """
            UPDATE attempts
            SET status = 'submitted',
                submitted_at = datetime('now'),
                time_spent_seconds = ?,
                score = ?,
                max_score = ?,
                percentage = ?,
                passed = ?,
                integrity_score = ?,
                ai_summary = ?,
                grading_mode = ?
            WHERE id = ?
            """,
            (
                payload.time_spent_seconds,
                round(total_awarded, 2),
                round(total_max, 2),
                percentage,
                passed,
                integrity_score,
                ai_summary,
                grading_mode,
                attempt_id,
            ),
        )
        report = _load_attempt_report(conn, attempt_id)
    return {"attempt": report}


@app.get("/api/attempts")
def list_attempts(
    student_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        if user["role"] == "instructor":
            if student_id is not None:
                rows = conn.execute(
                    """
                    SELECT a.*, e.title AS exam_title, e.subject AS exam_subject,
                           u.name AS student_name, u.email AS student_email,
                           (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                    FROM attempts a
                    JOIN exams e ON e.id = a.exam_id
                    JOIN users u ON u.id = a.student_id
                    WHERE a.status = 'submitted' AND a.student_id = ?
                    ORDER BY a.submitted_at DESC, a.id DESC
                    """,
                    (student_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT a.*, e.title AS exam_title, e.subject AS exam_subject,
                           u.name AS student_name, u.email AS student_email,
                           (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                    FROM attempts a
                    JOIN exams e ON e.id = a.exam_id
                    JOIN users u ON u.id = a.student_id
                    WHERE a.status = 'submitted'
                    ORDER BY a.submitted_at DESC, a.id DESC
                    """
                ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT a.*, e.title AS exam_title, e.subject AS exam_subject,
                       u.name AS student_name, u.email AS student_email,
                       (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                FROM attempts a
                JOIN exams e ON e.id = a.exam_id
                JOIN users u ON u.id = a.student_id
                WHERE a.student_id = ? AND a.status = 'submitted'
                ORDER BY a.submitted_at DESC, a.id DESC
                """,
                (user["id"],),
            ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["passed"] = bool(d["passed"])
        out.append(d)
    return {"attempts": out}


@app.get("/api/attempts/export/csv")
def export_attempts_csv(
    student_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        if user["role"] == "instructor":
            if student_id is not None:
                rows = conn.execute(
                    """
                    SELECT a.id, e.title AS exam_title, e.subject AS exam_subject,
                           u.name AS student_name, u.email AS student_email,
                           a.score, a.max_score, a.percentage, a.passed,
                           a.integrity_score, a.time_spent_seconds, a.grading_mode, a.submitted_at,
                           (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                    FROM attempts a
                    JOIN exams e ON e.id = a.exam_id
                    JOIN users u ON u.id = a.student_id
                    WHERE a.status = 'submitted' AND a.student_id = ?
                    ORDER BY a.submitted_at DESC, a.id DESC
                    """,
                    (student_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT a.id, e.title AS exam_title, e.subject AS exam_subject,
                           u.name AS student_name, u.email AS student_email,
                           a.score, a.max_score, a.percentage, a.passed,
                           a.integrity_score, a.time_spent_seconds, a.grading_mode, a.submitted_at,
                           (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                    FROM attempts a
                    JOIN exams e ON e.id = a.exam_id
                    JOIN users u ON u.id = a.student_id
                    WHERE a.status = 'submitted'
                    ORDER BY a.submitted_at DESC, a.id DESC
                    """
                ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT a.id, e.title AS exam_title, e.subject AS exam_subject,
                       u.name AS student_name, u.email AS student_email,
                       a.score, a.max_score, a.percentage, a.passed,
                       a.integrity_score, a.time_spent_seconds, a.grading_mode, a.submitted_at,
                       (SELECT COUNT(*) FROM proctoring_events p WHERE p.attempt_id = a.id) AS event_count
                FROM attempts a
                JOIN exams e ON e.id = a.exam_id
                JOIN users u ON u.id = a.student_id
                WHERE a.student_id = ? AND a.status = 'submitted'
                ORDER BY a.submitted_at DESC, a.id DESC
                """,
                (user["id"],),
            ).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Attempt ID", "Exam", "Subject", "Student Name", "Student Email",
        "Score", "Max Score", "Percentage", "Status", "Integrity Score",
        "Proctoring Events", "Time Spent (s)", "Grading Engine", "Submitted At",
    ])
    for r in rows:
        writer.writerow([
            r["id"], r["exam_title"], r["exam_subject"], r["student_name"], r["student_email"],
            r["score"], r["max_score"], f"{r['percentage']}%", "Passed" if r["passed"] else "Did Not Pass",
            f"{r['integrity_score']}%", r["event_count"], r["time_spent_seconds"],
            r["grading_mode"], r["submitted_at"] or "",
        ])

    fname = (
        f"student_{student_id}_submissions.csv"
        if user["role"] == "instructor" and student_id is not None
        else ("all_submissions.csv" if user["role"] == "instructor" else "my_exam_results.csv")
    )
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/attempts/{attempt_id}/export")
def export_attempt_report(
    attempt_id: int,
    format: Literal["html", "csv", "json"] = Query(default="html"),
    user: Dict[str, Any] = Depends(get_current_user),
):
    with get_db() as conn:
        att = conn.execute("SELECT student_id FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attempt not found.")
        if att["student_id"] != user["id"] and user["role"] != "instructor":
            raise HTTPException(status_code=403, detail="Not authorized to export this attempt.")
        report = _load_attempt_report(conn, attempt_id)

    slug = _safe_filename(f"{report['exam_title']}_{report['student_name']}")
    if format == "json":
        return Response(
            content=json.dumps(report, indent=2, ensure_ascii=False),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="report_{slug}.json"'},
        )

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Exam", report["exam_title"], "Student", report["student_name"], "Email", report["student_email"]])
        writer.writerow(["Score", f"{report['score']}/{report['max_score']}", "Percentage", f"{report['percentage']}%", "Integrity", f"{report['integrity_score']}%"])
        writer.writerow([])
        writer.writerow([
            "Q#", "Topic", "Type", "Question", "Submitted Answer",
            "Correct / Model Answer", "Awarded Points", "Max Points",
            "Similarity", "Matched Concepts", "Missed Concepts", "AI Feedback",
        ])
        for idx, ans in enumerate(report.get("answers") or [], start=1):
            writer.writerow([
                idx,
                ans["topic"],
                ans["question_type"],
                ans["prompt"],
                ans["response_text"],
                ans["correct_answer"],
                ans["awarded_points"],
                ans["max_points"],
                ans["similarity_score"] if ans["similarity_score"] is not None else "",
                ", ".join(ans.get("matched_keywords") or []),
                ", ".join(ans.get("missed_keywords") or []),
                ans["feedback"],
            ])
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="report_{slug}.csv"'},
        )

    html_doc = _render_report_html(report)
    return Response(
        content=html_doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="report_{slug}.html"'},
    )


@app.get("/api/attempts/{attempt_id}")
def get_attempt(attempt_id: int, user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        att = conn.execute("SELECT student_id FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if not att:
            raise HTTPException(status_code=404, detail="Attempt not found.")
        if att["student_id"] != user["id"] and user["role"] != "instructor":
            raise HTTPException(status_code=403, detail="Not authorized to view this attempt.")
        report = _load_attempt_report(conn, attempt_id)
    return {"attempt": report}


@app.patch("/api/attempts/{attempt_id}/answers/{answer_id}")
def override_answer_grade(
    attempt_id: int,
    answer_id: int,
    payload: OverrideGradeRequest,
    _instructor: Dict[str, Any] = Depends(require_instructor),
):
    with get_db() as conn:
        ans = conn.execute(
            "SELECT * FROM answers WHERE id = ? AND attempt_id = ?", (answer_id, attempt_id)
        ).fetchone()
        if not ans:
            raise HTTPException(status_code=404, detail="Answer record not found.")

        max_pts = float(ans["max_points"])
        awarded = round(max(0.0, min(max_pts, payload.awarded_points)), 2)
        is_correct = 1 if (awarded / max(max_pts, 1.0)) >= 0.65 else 0
        feedback = payload.feedback.strip() or ans["feedback"]

        conn.execute(
            """
            UPDATE answers
            SET awarded_points = ?, is_correct = ?, feedback = ?, overridden = 1
            WHERE id = ?
            """,
            (awarded, is_correct, feedback, answer_id),
        )

        # Recalculate attempt totals
        totals = conn.execute(
            "SELECT COALESCE(SUM(awarded_points), 0) AS score, COALESCE(SUM(max_points), 0) AS max_score FROM answers WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchone()
        exam_pass = conn.execute(
            "SELECT e.passing_score FROM exams e JOIN attempts a ON a.exam_id = e.id WHERE a.id = ?",
            (attempt_id,),
        ).fetchone()["passing_score"]
        score = round(float(totals["score"]), 2)
        max_score = round(float(totals["max_score"]), 2)
        pct = round((score / max_score * 100.0) if max_score > 0 else 0.0, 1)
        passed = 1 if pct >= float(exam_pass) else 0

        conn.execute(
            "UPDATE attempts SET score = ?, max_score = ?, percentage = ?, passed = ? WHERE id = ?",
            (score, max_score, pct, passed, attempt_id),
        )
        report = _load_attempt_report(conn, attempt_id)
    return {"attempt": report}


# ---------------------------------------------------------------------------
# Analytics Overview
# ---------------------------------------------------------------------------

@app.get("/api/analytics/overview")
def analytics_overview(user: Dict[str, Any] = Depends(get_current_user)):
    with get_db() as conn:
        if user["role"] == "instructor":
            total_exams = conn.execute("SELECT COUNT(*) AS c FROM exams").fetchone()["c"]
            total_students = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'student'").fetchone()["c"]
            stats = conn.execute(
                """
                SELECT COUNT(*) AS attempts,
                       ROUND(COALESCE(AVG(percentage), 0), 1) AS avg_score,
                       ROUND(COALESCE(AVG(integrity_score), 100), 1) AS avg_integrity,
                       SUM(CASE WHEN passed = 1 THEN 1 ELSE 0 END) AS passed_count,
                       SUM(CASE WHEN integrity_score < 85 THEN 1 ELSE 0 END) AS flagged_attempts
                FROM attempts
                WHERE status = 'submitted'
                """
            ).fetchone()
            exam_perf = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT e.id, e.title, e.subject,
                           COUNT(a.id) AS attempts,
                           ROUND(COALESCE(AVG(a.percentage), 0), 1) AS avg_score,
                           ROUND(COALESCE(AVG(a.integrity_score), 100), 1) AS avg_integrity
                    FROM exams e
                    LEFT JOIN attempts a ON a.exam_id = e.id AND a.status = 'submitted'
                    GROUP BY e.id
                    ORDER BY e.id DESC
                    LIMIT 8
                    """
                ).fetchall()
            ]
            attempts_count = int(stats["attempts"] or 0)
            pass_rate = round((int(stats["passed_count"] or 0) / attempts_count * 100.0), 1) if attempts_count else 0.0
            return {
                "role": "instructor",
                "ai_mode": settings.ai_mode,
                "kpis": {
                    "total_exams": total_exams,
                    "total_students": total_students,
                    "total_attempts": attempts_count,
                    "avg_score": stats["avg_score"] or 0,
                    "pass_rate": pass_rate,
                    "avg_integrity": stats["avg_integrity"] or 100,
                    "flagged_attempts": int(stats["flagged_attempts"] or 0),
                },
                "exam_performance": exam_perf,
            }
        else:
            available_exams = conn.execute("SELECT COUNT(*) AS c FROM exams WHERE is_published = 1").fetchone()["c"]
            stats = conn.execute(
                """
                SELECT COUNT(*) AS attempts,
                       ROUND(COALESCE(AVG(percentage), 0), 1) AS avg_score,
                       ROUND(COALESCE(MAX(percentage), 0), 1) AS best_score,
                       ROUND(COALESCE(AVG(integrity_score), 100), 1) AS avg_integrity,
                       SUM(CASE WHEN passed = 1 THEN 1 ELSE 0 END) AS passed_count
                FROM attempts
                WHERE student_id = ? AND status = 'submitted'
                """,
                (user["id"],),
            ).fetchone()
            recent = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT a.id, e.title, e.subject, a.percentage, a.passed, a.integrity_score, a.submitted_at
                    FROM attempts a
                    JOIN exams e ON e.id = a.exam_id
                    WHERE a.student_id = ? AND a.status = 'submitted'
                    ORDER BY a.submitted_at DESC, a.id DESC
                    LIMIT 6
                    """,
                    (user["id"],),
                ).fetchall()
            ]
            attempts_count = int(stats["attempts"] or 0)
            pass_rate = round((int(stats["passed_count"] or 0) / attempts_count * 100.0), 1) if attempts_count else 0.0
            return {
                "role": "student",
                "ai_mode": settings.ai_mode,
                "kpis": {
                    "available_exams": available_exams,
                    "completed_attempts": attempts_count,
                    "avg_score": stats["avg_score"] or 0,
                    "best_score": stats["best_score"] or 0,
                    "pass_rate": pass_rate,
                    "avg_integrity": stats["avg_integrity"] or 100,
                },
                "recent_results": recent,
            }


# ---------------------------------------------------------------------------
# Serve Frontend (HTML / CSS / JS)
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not found.")
    return FileResponse(str(index_path))
