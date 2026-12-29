"""Seed database with configured Admin / Instructor account and sample exams."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from .auth import hash_password
from .database import get_db


SEED_EXAMS: List[Dict[str, Any]] = [
    {
        "title": "Python Fundamentals & Core Concepts",
        "description": "Assess your understanding of Python data structures, context managers, generators, and decorators with a mix of MCQs and AI-graded short answers.",
        "subject": "Python",
        "difficulty": "Intermediate",
        "duration_minutes": 15,
        "passing_score": 60,
        "proctoring_enabled": 1,
        "questions": [
            {
                "question_type": "mcq",
                "prompt": "Which Python data type is immutable and preserves insertion order?",
                "options": ["list", "dict", "tuple", "set"],
                "correct_answer": "tuple",
                "keywords": ["tuple", "immutable"],
                "explanation": "Tuples are ordered and immutable sequences in Python, whereas lists, dicts, and sets are mutable.",
                "points": 1,
                "difficulty": "Beginner",
                "topic": "Data Types",
            },
            {
                "question_type": "mcq",
                "prompt": "What does the 'with' statement guarantee when opening a file in Python?",
                "options": [
                    "Faster disk read speeds",
                    "Automatic resource cleanup via context manager exit",
                    "Automatic file compression",
                    "Multi-threaded caching",
                ],
                "correct_answer": "Automatic resource cleanup via context manager exit",
                "keywords": ["context manager", "cleanup"],
                "explanation": "The 'with' statement calls __exit__ automatically when leaving the block, even if an error is raised.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Context Managers",
            },
            {
                "question_type": "mcq",
                "prompt": "What is the average-case time complexity of checking if a key exists in a Python dict?",
                "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"],
                "correct_answer": "O(1)",
                "keywords": ["hash table", "O(1)"],
                "explanation": "Python dictionaries use hash tables under the hood, providing average-case O(1) lookups.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Data Structures",
            },
            {
                "question_type": "mcq",
                "prompt": "Which keyword turns a function into a lazy generator that yields values one at a time?",
                "options": ["return", "yield", "async", "emit"],
                "correct_answer": "yield",
                "keywords": ["yield", "generator"],
                "explanation": "Using 'yield' pauses function state between iterations, saving memory on large streams.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Generators",
            },
            {
                "question_type": "short_answer",
                "prompt": "Explain the difference between a Python list and a tuple, and mention one case where a tuple is the better choice.",
                "options": None,
                "correct_answer": "A list is mutable, meaning its items can be changed, added, or removed after creation, while a tuple is immutable and fixed once created. Tuples are preferred for constant records like coordinates, returning multiple values, or serving as dictionary keys because they are hashable.",
                "keywords": ["mutable", "immutable", "dictionary", "hashable", "fixed", "coordinates"],
                "explanation": "Strong answers contrast mutability and give a practical use case such as dictionary keys or immutable records.",
                "points": 3,
                "difficulty": "Beginner",
                "topic": "Data Types",
            },
            {
                "question_type": "short_answer",
                "prompt": "What is a Python decorator and give two common real-world use cases for decorators.",
                "options": None,
                "correct_answer": "A decorator is a higher-order function that wraps another function to extend or modify its behavior without altering its source code, typically applied with @ syntax. Common use cases include logging, authentication checks, caching/memoization, timing execution, and registering web routes.",
                "keywords": ["wrapper", "function", "behavior", "logging", "authentication", "caching", "routes"],
                "explanation": "Decorators cleanly encapsulate cross-cutting concerns across multiple functions.",
                "points": 3,
                "difficulty": "Intermediate",
                "topic": "Decorators",
            },
        ],
    },
    {
        "title": "Machine Learning & AI Foundations",
        "description": "Test core ML concepts including overfitting, evaluation metrics, regularization, dataset splits, and the bias-variance tradeoff.",
        "subject": "AI & Machine Learning",
        "difficulty": "Intermediate",
        "duration_minutes": 15,
        "passing_score": 60,
        "proctoring_enabled": 1,
        "questions": [
            {
                "question_type": "mcq",
                "prompt": "Which phenomenon occurs when a model memorizes noise in training data and generalizes poorly to unseen data?",
                "options": ["Underfitting", "Overfitting", "Feature scaling", "Gradient clipping"],
                "correct_answer": "Overfitting",
                "keywords": ["overfitting", "generalization"],
                "explanation": "Overfitting happens when model complexity exceeds the signal in the data, causing high variance.",
                "points": 1,
                "difficulty": "Beginner",
                "topic": "Model Evaluation",
            },
            {
                "question_type": "mcq",
                "prompt": "For a heavily imbalanced fraud-detection dataset, which metric is most informative?",
                "options": ["Raw Accuracy", "Recall / F1-score", "Training Epoch Count", "Learning Rate"],
                "correct_answer": "Recall / F1-score",
                "keywords": ["recall", "f1", "imbalanced"],
                "explanation": "Accuracy can look artificially high when the minority class is rare; F1-score balances precision and recall.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Metrics",
            },
            {
                "question_type": "mcq",
                "prompt": "What does L2 regularization (Ridge penalty) add to the loss function?",
                "options": [
                    "A penalty proportional to the sum of squared weights",
                    "Extra hidden layers automatically",
                    "Random label noise to test data",
                    "A requirement for categorical encoding",
                ],
                "correct_answer": "A penalty proportional to the sum of squared weights",
                "keywords": ["L2", "regularization", "weights"],
                "explanation": "Penalizing squared weights discourages extreme parameter values and reduces overfitting.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Regularization",
            },
            {
                "question_type": "short_answer",
                "prompt": "Explain the bias-variance tradeoff in supervised machine learning.",
                "options": None,
                "correct_answer": "Bias is error caused by overly simple model assumptions that lead to underfitting, whereas variance is error from excessive sensitivity to training data fluctuations causing overfitting. Increasing model complexity usually reduces bias while increasing variance, so we aim for a balance that minimizes error on unseen test data.",
                "keywords": ["bias", "variance", "underfitting", "overfitting", "complexity", "unseen", "generalization"],
                "explanation": "Balanced model complexity yields the lowest generalization error on new data.",
                "points": 4,
                "difficulty": "Intermediate",
                "topic": "Generalization",
            },
            {
                "question_type": "short_answer",
                "prompt": "Why do we split data into training, validation, and test sets?",
                "options": None,
                "correct_answer": "The training set fits the model parameters, the validation set is used to tune hyperparameters and compare candidate models, and the held-out test set provides an unbiased final evaluation on unseen data to detect overfitting and prevent data leakage.",
                "keywords": ["training", "validation", "hyperparameters", "test", "unseen", "unbiased", "overfitting"],
                "explanation": "Separating tuning from final evaluation guarantees realistic performance metrics.",
                "points": 3,
                "difficulty": "Beginner",
                "topic": "Model Evaluation",
            },
        ],
    },
    {
        "title": "Modern Web Development & REST APIs",
        "description": "Evaluate practical knowledge of HTTP, REST status codes, CSS Grid vs Flexbox, CORS security, and asynchronous JavaScript.",
        "subject": "Web Development",
        "difficulty": "Beginner",
        "duration_minutes": 12,
        "passing_score": 60,
        "proctoring_enabled": 1,
        "questions": [
            {
                "question_type": "mcq",
                "prompt": "Which HTTP status code indicates a request succeeded and created a new resource?",
                "options": ["200 OK", "201 Created", "204 No Content", "400 Bad Request"],
                "correct_answer": "201 Created",
                "keywords": ["201", "created"],
                "explanation": "POST endpoints typically return 201 Created when a new entity is successfully persisted.",
                "points": 1,
                "difficulty": "Beginner",
                "topic": "HTTP & REST",
            },
            {
                "question_type": "mcq",
                "prompt": "Which CSS layout module is designed for two-dimensional layouts across both rows and columns?",
                "options": ["CSS Grid", "Flexbox", "Display inline", "CSS Float"],
                "correct_answer": "CSS Grid",
                "keywords": ["grid", "two-dimensional"],
                "explanation": "CSS Grid excels at two-dimensional layouts, while Flexbox is designed for one-dimensional rows or columns.",
                "points": 1,
                "difficulty": "Beginner",
                "topic": "CSS",
            },
            {
                "question_type": "mcq",
                "prompt": "What is the purpose of CORS headers on an API server?",
                "options": [
                    "Minify JavaScript bundles automatically",
                    "Control which external origins may read responses from the server in browsers",
                    "Enable SQL transactions",
                    "Compress PNG images",
                ],
                "correct_answer": "Control which external origins may read responses from the server in browsers",
                "keywords": ["cors", "origin", "security"],
                "explanation": "CORS lets servers safely opt-in cross-origin browser requests while preserving same-origin protections.",
                "points": 1,
                "difficulty": "Intermediate",
                "topic": "Web Security",
            },
            {
                "question_type": "short_answer",
                "prompt": "Explain how async/await improves asynchronous JavaScript code compared to blocking or nested callbacks.",
                "options": None,
                "correct_answer": "Asynchronous JavaScript lets slow operations like API fetch requests run without blocking the browser UI thread. Async/await builds on Promises to let asynchronous steps be written cleanly top-to-bottom like synchronous code with straightforward try/catch error handling, avoiding callback hell.",
                "keywords": ["non-blocking", "promises", "blocking", "ui", "try", "catch", "readable", "fetch"],
                "explanation": "Async/await keeps the UI responsive while simplifying control flow and error handling.",
                "points": 3,
                "difficulty": "Intermediate",
                "topic": "JavaScript",
            },
        ],
    },
]


def seed_database() -> None:
    """Idempotently seed the configured Admin / Instructor account and sample exams."""
    env_admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    env_admin_password = os.getenv("ADMIN_PASSWORD", "").strip()

    with get_db() as conn:
        instructor_id = None
        if env_admin_email and env_admin_password:
            admin_row = conn.execute(
                "SELECT id FROM users WHERE email = ?", (env_admin_email,)
            ).fetchone()
            if not admin_row:
                cur = conn.execute(
                    "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    ("Admin", env_admin_email, hash_password(env_admin_password), "instructor"),
                )
                instructor_id = int(cur.lastrowid)
            else:
                instructor_id = int(admin_row["id"])
        else:
            existing_inst = conn.execute(
                "SELECT id FROM users WHERE role = 'instructor' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if existing_inst:
                instructor_id = int(existing_inst["id"])

        # Seed sample exams only if none exist yet and an instructor account exists
        exam_count = conn.execute("SELECT COUNT(*) AS c FROM exams").fetchone()["c"]
        if instructor_id is not None and exam_count == 0:
            for ex in SEED_EXAMS:
                cur = conn.execute(
                    """
                    INSERT INTO exams
                        (title, description, subject, difficulty, duration_minutes, passing_score, proctoring_enabled, is_published, created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        ex["title"],
                        ex["description"],
                        ex["subject"],
                        ex["difficulty"],
                        ex["duration_minutes"],
                        ex["passing_score"],
                        ex["proctoring_enabled"],
                        instructor_id,
                    ),
                )
                exam_id = int(cur.lastrowid)
                for idx, q in enumerate(ex["questions"]):
                    conn.execute(
                        """
                        INSERT INTO questions
                            (exam_id, order_index, question_type, prompt, options_json, correct_answer, keywords_json, explanation, points, difficulty, topic)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            exam_id,
                            idx,
                            q["question_type"],
                            q["prompt"],
                            json.dumps(q["options"]) if q["options"] else None,
                            q["correct_answer"],
                            json.dumps(q.get("keywords", [])),
                            q.get("explanation", ""),
                            q.get("points", 1),
                            q.get("difficulty", ex["difficulty"]),
                            q.get("topic", ex["subject"]),
                        ),
                    )
