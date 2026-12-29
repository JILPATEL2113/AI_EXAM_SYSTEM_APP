"""Dual-mode AI Engine for ExamAI.

Supports:
1. Google Gemini API (google-genai) when GEMINI_API_KEY is configured.
2. Built-in Local NLP Engine (scikit-learn TF-IDF cosine similarity,
   concept coverage scoring, document-grounded question synthesis,
   and rich curated topic templates) so everything works 100% offline.
"""

from __future__ import annotations

import io
import json
import random
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .config import settings

STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "as", "at", "be", "because", "been", "before", "being", "below",
    "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing",
    "down", "during", "each", "few", "for", "from", "further", "had", "has", "have",
    "having", "he", "her", "here", "hers", "herself", "him", "himself", "his", "how",
    "i", "if", "in", "into", "is", "it", "its", "itself", "just", "me", "more",
    "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once",
    "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "same",
    "she", "should", "so", "some", "such", "than", "that", "the", "their", "theirs",
    "them", "themselves", "then", "there", "these", "they", "this", "those", "through",
    "to", "too", "under", "until", "up", "very", "was", "we", "were", "what", "when",
    "where", "which", "while", "who", "whom", "why", "will", "with", "would", "you",
    "your", "yours", "yourself", "yourselves", "also", "using", "used", "use", "like",
    "make", "makes", "made", "many", "much", "well", "way", "one", "two", "three",
    "first", "second", "third", "may", "might", "must", "need", "needs", "called",
    "known", "often", "usually", "helps", "help", "allow", "allows", "provide",
    "provides", "within", "without", "however", "therefore", "thus", "etc",
}


# ---------------------------------------------------------------------------
# Document Text Extraction
# ---------------------------------------------------------------------------

def extract_text_from_upload(filename: str, content: bytes) -> str:
    """Extract plain text from uploaded .txt, .md, .pdf, or .docx files."""
    lower = filename.lower()
    if lower.endswith((".txt", ".md", ".csv", ".py", ".js", ".html", ".json")):
        return content.decode("utf-8", errors="ignore").strip()

    if lower.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        pages = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                pages.append(txt.strip())
        return "\n\n".join(pages).strip()

    if lower.endswith(".docx"):
        from docx import Document

        doc = Document(io.BytesIO(content))
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(paragraphs).strip()

    raise ValueError("Unsupported file type. Please upload a .pdf, .docx, .txt, or .md file.")


# ---------------------------------------------------------------------------
# Text Utilities
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> List[str]:
    return [
        w for w in re.findall(r"[a-zA-Z0-9_+#.-]{2,}", text.lower())
        if w not in STOPWORDS and not w.isdigit()
    ]


def _extract_keywords(text: str, limit: int = 8) -> List[str]:
    tokens = _tokenize(text)
    if not tokens:
        return []
    freq = Counter(tokens)
    ranked = sorted(freq.items(), key=lambda item: (item[1], len(item[0])), reverse=True)
    result: List[str] = []
    for word, _ in ranked:
        cleaned = word.strip(".,;:!?()[]{}\"'")
        if len(cleaned) >= 3 and cleaned not in result and cleaned not in STOPWORDS:
            result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    raw_sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    good: List[str] = []
    for s in raw_sentences:
        s = s.strip()
        words = s.split()
        if 7 <= len(words) <= 45 and re.search(r"[a-zA-Z]{4,}", s):
            good.append(s)
    return good


def _strip_json_fence(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    return raw.strip()


# ---------------------------------------------------------------------------
# Curated Topic Question Bank for Offline Topic Generation
# ---------------------------------------------------------------------------

LOCAL_TOPIC_BANK: Dict[str, List[Dict[str, Any]]] = {
    "python": [
        {
            "question_type": "mcq",
            "prompt": "Which Python data type is immutable and preserves insertion order?",
            "options": ["list", "dict", "tuple", "set"],
            "correct_answer": "tuple",
            "explanation": "Tuples are ordered and immutable sequences in Python, whereas lists, dicts, and sets are mutable.",
            "difficulty": "Beginner",
            "topic": "Data Types",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What does the 'with' statement guarantee when working with files in Python?",
            "options": [
                "Faster disk read speeds",
                "Automatic resource cleanup via context manager exit",
                "Automatic file compression",
                "Thread-safe global caching",
            ],
            "correct_answer": "Automatic resource cleanup via context manager exit",
            "explanation": "The 'with' statement invokes __enter__ and __exit__, ensuring files are properly closed even if an exception occurs.",
            "difficulty": "Intermediate",
            "topic": "Context Managers",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What is the time complexity of looking up a key in a Python dictionary on average?",
            "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"],
            "correct_answer": "O(1)",
            "explanation": "Python dictionaries are implemented as hash tables, giving average-case constant-time O(1) lookup.",
            "difficulty": "Intermediate",
            "topic": "Data Structures",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "Which keyword turns a regular Python function into a lazy generator?",
            "options": ["return", "async", "yield", "defer"],
            "correct_answer": "yield",
            "explanation": "Using 'yield' pauses function execution and produces values one at a time on demand.",
            "difficulty": "Intermediate",
            "topic": "Generators",
            "points": 1,
        },
        {
            "question_type": "short_answer",
            "prompt": "Explain the difference between a Python list and a tuple, and give one situation where a tuple is preferred.",
            "correct_answer": "A list is mutable so its elements can be added, removed, or modified after creation, while a tuple is immutable and cannot be changed once created. Tuples are preferred for fixed records, coordinates, returning multiple values, or as dictionary keys because they are hashable and use slightly less memory.",
            "keywords": ["mutable", "immutable", "dictionary", "hashable", "fixed", "memory"],
            "explanation": "Strong answers contrast mutability and cite a concrete use case such as dict keys, coordinates, or constant records.",
            "difficulty": "Beginner",
            "topic": "Data Types",
            "points": 4,
        },
        {
            "question_type": "short_answer",
            "prompt": "What is a Python decorator and how is it commonly used in web frameworks or software design?",
            "correct_answer": "A decorator is a higher-order function that wraps another function or class to extend or modify its behavior without permanently changing its source code. It is applied with the @ syntax and is commonly used for logging, authentication, caching, timing, and registering URL routes in frameworks like Flask or FastAPI.",
            "keywords": ["wrapper", "function", "behavior", "modify", "logging", "authentication", "routes", "caching"],
            "explanation": "Decorators promote clean separation of concerns using higher-order functions and closures.",
            "difficulty": "Intermediate",
            "topic": "Functions & Decorators",
            "points": 4,
        },
    ],
    "machine learning": [
        {
            "question_type": "mcq",
            "prompt": "Which issue occurs when a model memorizes training data noise and performs poorly on unseen test data?",
            "options": ["Underfitting", "Overfitting", "Vanishing gradient", "Data normalization"],
            "correct_answer": "Overfitting",
            "explanation": "Overfitting captures random noise in the training set, leading to high variance and weak generalization.",
            "difficulty": "Beginner",
            "topic": "Model Evaluation",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "For a heavily imbalanced medical screening dataset, which metric is generally more informative than accuracy?",
            "options": ["Accuracy", "Training loss", "Recall / F1-score", "Epoch count"],
            "correct_answer": "Recall / F1-score",
            "explanation": "When positive cases are rare, high accuracy can hide missed diagnoses. Recall and F1-score measure positive-class performance.",
            "difficulty": "Intermediate",
            "topic": "Metrics",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What is the main purpose of L2 regularization (Ridge penalty) during training?",
            "options": [
                "Increase model complexity",
                "Penalize large weights to reduce overfitting",
                "Convert labels into one-hot vectors",
                "Remove all missing values automatically",
            ],
            "correct_answer": "Penalize large weights to reduce overfitting",
            "explanation": "L2 regularization adds a penalty proportional to the sum of squared weights, keeping parameters smaller and smoother.",
            "difficulty": "Intermediate",
            "topic": "Regularization",
            "points": 1,
        },
        {
            "question_type": "short_answer",
            "prompt": "Explain the bias-variance tradeoff in supervised machine learning.",
            "correct_answer": "Bias is error from overly simplistic assumptions that cause underfitting, while variance is error from sensitivity to small fluctuations in the training set that cause overfitting. Increasing model complexity typically lowers bias but raises variance, so the goal is to find a balanced model complexity that minimizes total generalization error on unseen data.",
            "keywords": ["bias", "variance", "underfitting", "overfitting", "complexity", "generalization", "unseen"],
            "explanation": "Balancing bias and variance produces models that generalize well beyond the training set.",
            "difficulty": "Intermediate",
            "topic": "Generalization",
            "points": 4,
        },
        {
            "question_type": "short_answer",
            "prompt": "Why should data be split into training, validation, and test sets rather than evaluating on training data?",
            "correct_answer": "Evaluating on training data hides overfitting and gives overly optimistic scores. The training set fits model parameters, the validation set tunes hyperparameters and selects models, and the held-out test set provides an unbiased estimate of final performance on unseen real-world data.",
            "keywords": ["overfitting", "validation", "hyperparameters", "test", "unseen", "unbiased", "generalization"],
            "explanation": "Proper dataset splits prevent data leakage and give realistic performance estimates.",
            "difficulty": "Beginner",
            "topic": "Model Evaluation",
            "points": 4,
        },
    ],
    "web development": [
        {
            "question_type": "mcq",
            "prompt": "Which HTTP status code indicates that a request succeeded and a new resource was created?",
            "options": ["200 OK", "201 Created", "204 No Content", "301 Moved Permanently"],
            "correct_answer": "201 Created",
            "explanation": "201 Created confirms that the server successfully processed the request and created a new resource.",
            "difficulty": "Beginner",
            "topic": "HTTP & REST",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "Which CSS layout system is specifically designed for two-dimensional rows and columns?",
            "options": ["Flexbox", "CSS Grid", "Position float", "Inline-block"],
            "correct_answer": "CSS Grid",
            "explanation": "CSS Grid handles both rows and columns simultaneously, while Flexbox is primarily one-dimensional.",
            "difficulty": "Beginner",
            "topic": "CSS Layout",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What does CORS (Cross-Origin Resource Sharing) control in web browsers?",
            "options": [
                "Image compression quality",
                "Whether scripts on one origin can read responses from another origin",
                "CSS font rendering speed",
                "Database indexing strategy",
            ],
            "correct_answer": "Whether scripts on one origin can read responses from another origin",
            "explanation": "CORS uses HTTP headers to let servers declare which external origins are allowed to access their resources.",
            "difficulty": "Intermediate",
            "topic": "Web Security",
            "points": 1,
        },
        {
            "question_type": "short_answer",
            "prompt": "Explain the difference between synchronous and asynchronous JavaScript execution and how async/await helps.",
            "correct_answer": "Synchronous code executes line by line and blocks subsequent tasks until each operation completes. Asynchronous code lets long-running operations like network fetch requests proceed in the background without freezing the browser UI. Async/await is syntactic sugar over Promises that lets asynchronous code read cleanly like synchronous steps while remaining non-blocking.",
            "keywords": ["blocking", "non-blocking", "promises", "fetch", "event", "readable", "background", "ui"],
            "explanation": "Async/await improves readability and error handling (try/catch) on top of Promises.",
            "difficulty": "Intermediate",
            "topic": "JavaScript",
            "points": 4,
        },
    ],
    "data structures": [
        {
            "question_type": "mcq",
            "prompt": "Which data structure operates strictly on a First-In, First-Out (FIFO) principle?",
            "options": ["Stack", "Queue", "Binary Heap", "Hash Set"],
            "correct_answer": "Queue",
            "explanation": "A queue dequeues the earliest enqueued item first (FIFO), while a stack is Last-In, First-Out (LIFO).",
            "difficulty": "Beginner",
            "topic": "Linear Structures",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What is the worst-case time complexity of binary search on a sorted array of n elements?",
            "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"],
            "correct_answer": "O(log n)",
            "explanation": "Binary search halves the remaining search space on every comparison, taking O(log n) steps.",
            "difficulty": "Beginner",
            "topic": "Algorithms",
            "points": 1,
        },
        {
            "question_type": "short_answer",
            "prompt": "Compare Depth-First Search (DFS) and Breadth-First Search (BFS) for traversing a graph.",
            "correct_answer": "DFS explores as far down a branch as possible before backtracking and typically uses a stack or recursion, making it suitable for cycle detection and topological sorting. BFS explores neighbors level by level using a queue, guaranteeing the shortest path in unweighted graphs.",
            "keywords": ["stack", "recursion", "queue", "level", "shortest", "path", "backtracking", "unweighted"],
            "explanation": "Knowing which auxiliary structure each traversal uses clarifies its guarantees and ideal use cases.",
            "difficulty": "Intermediate",
            "topic": "Graphs",
            "points": 4,
        },
    ],
    "sql": [
        {
            "question_type": "mcq",
            "prompt": "Which SQL clause is used to filter grouped aggregate results?",
            "options": ["WHERE", "HAVING", "ORDER BY", "DISTINCT"],
            "correct_answer": "HAVING",
            "explanation": "WHERE filters rows before grouping, whereas HAVING filters groups created by GROUP BY.",
            "difficulty": "Beginner",
            "topic": "SQL Queries",
            "points": 1,
        },
        {
            "question_type": "mcq",
            "prompt": "What is the primary purpose of creating an index on a database table column?",
            "options": [
                "Encrypt the column values",
                "Speed up read queries and lookups at the cost of extra write/storage overhead",
                "Automatically back up the table",
                "Delete duplicate rows permanently",
            ],
            "correct_answer": "Speed up read queries and lookups at the cost of extra write/storage overhead",
            "explanation": "Indexes (commonly B-trees) accelerate SELECT filtering and joins while slightly slowing INSERT/UPDATE operations.",
            "difficulty": "Intermediate",
            "topic": "Indexing",
            "points": 1,
        },
        {
            "question_type": "short_answer",
            "prompt": "Explain the difference between INNER JOIN and LEFT JOIN in SQL.",
            "correct_answer": "An INNER JOIN returns only rows that have matching values in both tables. A LEFT JOIN returns all rows from the left table along with matched rows from the right table, filling unmatched right-table columns with NULL values.",
            "keywords": ["matching", "both", "all", "left", "null", "unmatched", "right"],
            "explanation": "LEFT JOIN preserves unmatched records from the driving (left) table using NULL placeholders.",
            "difficulty": "Beginner",
            "topic": "Joins",
            "points": 4,
        },
    ],
}


# ---------------------------------------------------------------------------
# Gemini AI Helpers
# ---------------------------------------------------------------------------

def _call_gemini(prompt: str) -> str:
    """Invoke Gemini API using google-genai SDK."""
    from google import genai

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
    )
    text = getattr(response, "text", None)
    if not text:
        raise RuntimeError("Gemini returned an empty response.")
    return text.strip()


def test_gemini_connection() -> Tuple[bool, str]:
    if not settings.gemini_api_key:
        return False, "No Gemini API key is configured. Running in Local NLP mode."
    try:
        out = _call_gemini('Reply with exact text: OK')
        return True, f"Connected to Gemini ({settings.gemini_model}). Response: {out[:40]}"
    except Exception as exc:
        return False, f"Gemini connection failed: {exc}"


# ---------------------------------------------------------------------------
# Question Generation
# ---------------------------------------------------------------------------

def _generate_from_notes_local(
    topic: str,
    notes: str,
    difficulty: str,
    mcq_count: int,
    short_count: int,
) -> List[Dict[str, Any]]:
    sentences = _split_sentences(notes)
    if not sentences:
        return []

    global_keywords = _extract_keywords(notes, limit=40)
    rng = random.Random(hash((topic, difficulty, len(notes))) & 0xFFFFFFFF)
    questions: List[Dict[str, Any]] = []
    used_indices = set()

    # Create MCQs via intelligent fill-in-the-blank from informative sentences
    scored_sents = sorted(
        enumerate(sentences),
        key=lambda item: len(_extract_keywords(item[1], limit=10)),
        reverse=True,
    )

    for idx, sent in scored_sents:
        if len(questions) >= mcq_count:
            break
        sent_keywords = [
            k for k in _extract_keywords(sent, limit=8)
            if len(k) >= 4 and re.search(rf"\b{re.escape(k)}\b", sent, flags=re.IGNORECASE)
        ]
        if not sent_keywords:
            continue
        target = sent_keywords[0]
        distractor_pool = [
            k for k in global_keywords
            if k.lower() != target.lower() and k.lower() not in sent.lower() and len(k) >= 4
        ]
        if len(distractor_pool) < 3:
            distractor_pool.extend(["architecture", "abstraction", "protocol", "recursion", "heuristic"])
        distractors = rng.sample(distractor_pool, k=min(3, len(distractor_pool)))

        # Format answer cleanly matching original sentence casing if available
        m = re.search(rf"\b({re.escape(target)})\b", sent, flags=re.IGNORECASE)
        correct = m.group(1) if m else target
        blanked = re.sub(rf"\b{re.escape(correct)}\b", "________", sent, count=1)

        options = [correct] + [d.capitalize() if correct[0].isupper() else d for d in distractors]
        rng.shuffle(options)

        questions.append({
            "question_type": "mcq",
            "prompt": f"Based on the study material, complete the statement: \"{blanked}\"",
            "options": options[:4],
            "correct_answer": correct,
            "keywords": sent_keywords[:5],
            "explanation": f"From the source notes: {sent}",
            "points": 1,
            "difficulty": difficulty,
            "topic": topic or "Study Notes",
        })
        used_indices.add(idx)

    # Create Short Answer questions from remaining rich sentences
    short_added = 0
    for idx, sent in scored_sents:
        if short_added >= short_count:
            break
        if idx in used_indices:
            continue
        kws = _extract_keywords(sent, limit=6)
        if len(kws) < 2:
            continue
        focus_term = kws[0]
        questions.append({
            "question_type": "short_answer",
            "prompt": f"In your own words, explain how '{focus_term}' works or why it matters in the context of {topic or 'this topic'}.",
            "options": None,
            "correct_answer": sent,
            "keywords": kws[:6],
            "explanation": f"Key concepts expected: {', '.join(kws[:6])}. Reference: {sent}",
            "points": 4,
            "difficulty": difficulty,
            "topic": topic or "Study Notes",
        })
        short_added += 1

    return questions


def _generate_from_topic_local(
    topic: str,
    difficulty: str,
    mcq_count: int,
    short_count: int,
) -> List[Dict[str, Any]]:
    t_lower = topic.lower()
    matched_bank: List[Dict[str, Any]] = []
    for bank_key, items in LOCAL_TOPIC_BANK.items():
        if bank_key in t_lower or any(w in bank_key for w in t_lower.split() if len(w) > 2):
            matched_bank.extend(items)

    # Fallback: search across all items if topic mentions partial keyword
    if not matched_bank:
        all_items = [item for items in LOCAL_TOPIC_BANK.values() for item in items]
        matched_bank = [
            item for item in all_items
            if any(w in item["prompt"].lower() or w in item["topic"].lower() for w in t_lower.split() if len(w) > 2)
        ]

    mcqs = [dict(q) for q in matched_bank if q["question_type"] == "mcq"]
    shorts = [dict(q) for q in matched_bank if q["question_type"] == "short_answer"]

    results: List[Dict[str, Any]] = []
    results.extend(mcqs[:mcq_count])

    # Synthesize extra MCQs if requested count exceeds bank
    clean_topic = topic.strip() or "Computer Science"
    generic_mcqs = [
        {
            "question_type": "mcq",
            "prompt": f"When designing a reliable solution using {clean_topic}, which practice is MOST important?",
            "options": [
                "Clear modular design, testing, and validation against edge cases",
                "Skipping documentation and error handling to save time",
                "Hardcoding all configuration values inside core logic",
                "Avoiding peer review and performance measurement",
            ],
            "correct_answer": "Clear modular design, testing, and validation against edge cases",
            "explanation": f"Modular design and thorough validation are foundational engineering practices in {clean_topic}.",
            "points": 1,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
        {
            "question_type": "mcq",
            "prompt": f"Which approach best evaluates whether a {clean_topic} solution generalizes well in real-world use?",
            "options": [
                "Testing only with the simplest happy-path input",
                "Benchmarking on diverse, unseen scenarios and measuring relevant metrics",
                "Checking only that the code runs once without crashing",
                "Ignoring user feedback after initial deployment",
            ],
            "correct_answer": "Benchmarking on diverse, unseen scenarios and measuring relevant metrics",
            "explanation": f"Real-world readiness in {clean_topic} requires testing across diverse scenarios and objective metrics.",
            "points": 1,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
        {
            "question_type": "mcq",
            "prompt": f"In {clean_topic}, what is a common trade-off engineers must balance?",
            "options": [
                "Complexity and maintainability versus performance and flexibility",
                "Increasing bugs to reduce execution time",
                "Removing security controls to simplify backups",
                "Eliminating all abstractions regardless of project scale",
            ],
            "correct_answer": "Complexity and maintainability versus performance and flexibility",
            "explanation": "Engineering decisions consistently balance simplicity, maintainability, speed, and scalability.",
            "points": 1,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
        {
            "question_type": "mcq",
            "prompt": f"What should be the first step when troubleshooting a failure in a {clean_topic} workflow?",
            "options": [
                "Reproduce the issue reliably and inspect logs or error details",
                "Rewrite the entire project from scratch immediately",
                "Disable monitoring alerts permanently",
                "Change multiple unrelated components at once",
            ],
            "correct_answer": "Reproduce the issue reliably and inspect logs or error details",
            "explanation": "Systematic debugging begins with reliable reproduction and examining diagnostic evidence.",
            "points": 1,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
    ]

    generic_idx = 0
    while len([q for q in results if q["question_type"] == "mcq"]) < mcq_count and generic_idx < len(generic_mcqs):
        results.append(generic_mcqs[generic_idx])
        generic_idx += 1

    results.extend(shorts[:short_count])

    generic_shorts = [
        {
            "question_type": "short_answer",
            "prompt": f"Explain the core purpose of {clean_topic} and describe one practical real-world use case.",
            "options": None,
            "correct_answer": f"{clean_topic} solves real-world problems by applying structured principles, systematic workflows, and measurable evaluation. A strong practical use case clearly states the problem, why {clean_topic} is effective, and the benefits or tradeoffs compared to simpler alternatives.",
            "keywords": ["purpose", "problem", "application", "benefits", "tradeoffs", "workflow", "evaluation"],
            "explanation": f"Clear answers define {clean_topic}, show practical application, and mention measurable benefits or tradeoffs.",
            "points": 4,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
        {
            "question_type": "short_answer",
            "prompt": f"Identify two common pitfalls or challenges when working with {clean_topic} and explain how to mitigate them.",
            "options": None,
            "correct_answer": f"Common challenges in {clean_topic} include over-complexity, poor validation or edge-case testing, and scalability bottlenecks. Mitigation strategies include automated testing, modular architecture, clear documentation, monitoring, and iterative benchmarking.",
            "keywords": ["testing", "validation", "complexity", "scalability", "monitoring", "modular", "mitigate"],
            "explanation": "Strong answers connect specific risks to concrete engineering mitigations.",
            "points": 4,
            "difficulty": difficulty,
            "topic": clean_topic,
        },
    ]
    g_short_idx = 0
    while len([q for q in results if q["question_type"] == "short_answer"]) < short_count and g_short_idx < len(generic_shorts):
        results.append(generic_shorts[g_short_idx])
        g_short_idx += 1

    return results


def generate_questions(
    topic: str,
    difficulty: str = "Intermediate",
    mcq_count: int = 4,
    short_count: int = 2,
    source_text: str = "",
) -> Tuple[List[Dict[str, Any]], str]:
    """Generate exam questions. Returns (questions, engine_mode_used)."""
    mcq_count = max(0, min(15, int(mcq_count)))
    short_count = max(0, min(8, int(short_count)))
    if mcq_count == 0 and short_count == 0:
        mcq_count = 3

    # Try Gemini AI first if configured
    if settings.gemini_api_key:
        try:
            source_block = (
                f"\nGround the questions strictly in the following study material:\n\"\"\"\n{source_text[:12000]}\n\"\"\"\n"
                if source_text.strip()
                else ""
            )
            prompt = f"""You are an expert university examiner.
Create an exam on the topic: "{topic}".
Target difficulty: {difficulty}.
Generate EXACTLY {mcq_count} multiple-choice questions ("mcq") and {short_count} short-answer descriptive questions ("short_answer").
{source_block}
Return ONLY a valid JSON array (no markdown prose) where each item matches this exact schema:
{{
  "question_type": "mcq" or "short_answer",
  "prompt": "clear, unambiguous question text",
  "options": ["opt1", "opt2", "opt3", "opt4"] (for mcq; null for short_answer),
  "correct_answer": "exact matching option text for mcq, or a concise model answer for short_answer",
  "keywords": ["key1", "key2", "key3", "key4"] (important grading concepts),
  "explanation": "brief educational explanation",
  "points": 1 (for mcq) or 4 (for short_answer),
  "difficulty": "{difficulty}",
  "topic": "sub-topic name"
}}"""
            raw = _call_gemini(prompt)
            parsed = json.loads(_strip_json_fence(raw))
            if isinstance(parsed, list) and parsed:
                cleaned: List[Dict[str, Any]] = []
                for q in parsed:
                    qtype = q.get("question_type", "mcq")
                    if qtype not in ("mcq", "short_answer"):
                        qtype = "mcq"
                    options = q.get("options") if qtype == "mcq" else None
                    if qtype == "mcq" and (not isinstance(options, list) or len(options) < 2):
                        continue
                    cleaned.append({
                        "question_type": qtype,
                        "prompt": str(q.get("prompt", "")).strip(),
                        "options": [str(o) for o in options] if options else None,
                        "correct_answer": str(q.get("correct_answer", "")).strip(),
                        "keywords": [str(k).lower() for k in (q.get("keywords") or [])][:8],
                        "explanation": str(q.get("explanation", "")).strip(),
                        "points": int(q.get("points") or (1 if qtype == "mcq" else 4)),
                        "difficulty": str(q.get("difficulty") or difficulty),
                        "topic": str(q.get("topic") or topic),
                    })
                if cleaned:
                    return cleaned, "gemini"
        except Exception:
            # Seamlessly fall back to Local NLP Engine
            pass

    # Local NLP Engine
    questions: List[Dict[str, Any]] = []
    if source_text.strip():
        questions.extend(
            _generate_from_notes_local(topic, source_text, difficulty, mcq_count, short_count)
        )
    need_mcq = mcq_count - len([q for q in questions if q["question_type"] == "mcq"])
    need_short = short_count - len([q for q in questions if q["question_type"] == "short_answer"])
    if need_mcq > 0 or need_short > 0:
        questions.extend(
            _generate_from_topic_local(topic, difficulty, max(0, need_mcq), max(0, need_short))
        )

    return questions, "local_nlp"


# ---------------------------------------------------------------------------
# AI Answer Grading
# ---------------------------------------------------------------------------

def grade_mcq(student_answer: str, correct_answer: str, max_points: int, explanation: str) -> Dict[str, Any]:
    s_norm = student_answer.strip().lower()
    c_norm = correct_answer.strip().lower()
    is_correct = bool(s_norm) and s_norm == c_norm
    awarded = float(max_points) if is_correct else 0.0
    if not s_norm:
        feedback = "No option was selected."
    elif is_correct:
        feedback = f"Correct! {explanation}".strip()
    else:
        feedback = f"Incorrect. Expected '{correct_answer}'. {explanation}".strip()
    return {
        "awarded_points": awarded,
        "max_points": float(max_points),
        "is_correct": 1 if is_correct else 0,
        "similarity_score": 1.0 if is_correct else 0.0,
        "matched_keywords": [],
        "missed_keywords": [],
        "feedback": feedback,
        "grading_mode": "exact",
    }


def _grade_short_answer_local(
    student_answer: str,
    model_answer: str,
    keywords: List[str],
    max_points: int,
) -> Dict[str, Any]:
    ans = student_answer.strip()
    if not ans:
        return {
            "awarded_points": 0.0,
            "max_points": float(max_points),
            "is_correct": 0,
            "similarity_score": 0.0,
            "matched_keywords": [],
            "missed_keywords": keywords[:6],
            "feedback": "No answer was submitted. Review the model answer and key concepts to strengthen this area.",
            "grading_mode": "local_nlp",
        }

    # 1. TF-IDF semantic similarity (unigrams + bigrams)
    try:
        vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        tfidf = vectorizer.fit_transform([model_answer.lower(), ans.lower()])
        sim = float(cosine_similarity(tfidf[0:1], tfidf[1:2])[0][0])
    except Exception:
        sim = 0.0

    # 2. Key concept coverage
    if not keywords:
        keywords = _extract_keywords(model_answer, limit=6)
    ans_lower = ans.lower()
    matched: List[str] = []
    missed: List[str] = []
    for kw in keywords:
        kw_clean = kw.strip().lower()
        if not kw_clean:
            continue
        stem = kw_clean[:5] if len(kw_clean) >= 6 else kw_clean
        if kw_clean in ans_lower or (len(stem) >= 4 and re.search(rf"\b{re.escape(stem)}", ans_lower)):
            matched.append(kw_clean)
        else:
            missed.append(kw_clean)

    kw_ratio = (len(matched) / len(keywords)) if keywords else sim

    # 3. Completeness / length calibration
    word_count = len(ans.split())
    if word_count >= 18:
        depth_factor = 1.0
    elif word_count >= 10:
        depth_factor = 0.9
    elif word_count >= 5:
        depth_factor = 0.72
    else:
        depth_factor = 0.45

    # Weighted composite score (calibrated so concise answers hitting all concepts score fairly)
    calibrated_sim = min(1.0, sim * 1.9)
    composite = (0.35 * calibrated_sim + 0.65 * kw_ratio) * depth_factor
    if kw_ratio >= 0.99 and depth_factor >= 0.9:
        composite = max(composite, 0.88)
    elif kw_ratio >= 0.8 and depth_factor >= 0.9:
        composite = max(composite, 0.78)
    composite = max(0.0, min(1.0, composite))

    # Snap cleanly to half-point increments
    raw_score = composite * max_points
    awarded = round(raw_score * 2) / 2.0
    if composite >= 0.85:
        awarded = float(max_points)

    pct = round(composite * 100)
    if composite >= 0.78:
        tone = "Strong answer!"
    elif composite >= 0.48:
        tone = "Good partial understanding."
    else:
        tone = "Needs more conceptual detail."

    parts = [f"{tone} (Semantic match: {pct}%)."]
    if matched:
        parts.append(f"Covered: {', '.join(matched[:5])}.")
    if missed:
        parts.append(f"Consider mentioning: {', '.join(missed[:4])}.")
    if word_count < 8:
        parts.append("Try explaining your reasoning in a full sentence or two.")

    return {
        "awarded_points": min(float(max_points), awarded),
        "max_points": float(max_points),
        "is_correct": 1 if composite >= 0.65 else 0,
        "similarity_score": round(composite, 3),
        "matched_keywords": matched,
        "missed_keywords": missed,
        "feedback": " ".join(parts),
        "grading_mode": "local_nlp",
    }


def grade_short_answer(
    prompt: str,
    student_answer: str,
    model_answer: str,
    keywords: List[str],
    max_points: int,
) -> Dict[str, Any]:
    """Grade a short-answer response using Gemini if configured, else Local NLP."""
    if not student_answer.strip():
        return _grade_short_answer_local(student_answer, model_answer, keywords, max_points)

    if settings.gemini_api_key:
        try:
            rubric_prompt = f"""You are a fair, encouraging university grader.
Question: {prompt}
Model Answer: {model_answer}
Key Concepts: {", ".join(keywords) if keywords else "derived from model answer"}
Max Points: {max_points}

Student Answer:
\"\"\"
{student_answer[:3000]}
\"\"\"

Grade the student answer fairly based on conceptual accuracy, even if phrased differently.
Return ONLY valid JSON (no markdown prose):
{{
  "awarded_points": number between 0 and {max_points} (half points allowed),
  "similarity_score": number between 0 and 1,
  "matched_keywords": ["concepts the student covered"],
  "missed_keywords": ["important concepts missed"],
  "feedback": "2 concise sentences of constructive coaching feedback"
}}"""
            raw = _call_gemini(rubric_prompt)
            data = json.loads(_strip_json_fence(raw))
            awarded = max(0.0, min(float(max_points), float(data.get("awarded_points", 0))))
            sim = max(0.0, min(1.0, float(data.get("similarity_score", awarded / max(max_points, 1)))))
            return {
                "awarded_points": round(awarded * 2) / 2.0,
                "max_points": float(max_points),
                "is_correct": 1 if (awarded / max(max_points, 1)) >= 0.65 else 0,
                "similarity_score": round(sim, 3),
                "matched_keywords": [str(k) for k in (data.get("matched_keywords") or [])][:6],
                "missed_keywords": [str(k) for k in (data.get("missed_keywords") or [])][:6],
                "feedback": str(data.get("feedback", "")).strip() or "Graded by Gemini AI.",
                "grading_mode": "gemini",
            }
        except Exception:
            pass

    return _grade_short_answer_local(student_answer, model_answer, keywords, max_points)


def build_attempt_summary(
    exam_title: str,
    percentage: float,
    passed: bool,
    integrity_score: int,
    topic_breakdown: List[Dict[str, Any]],
) -> str:
    strong = [t["topic"] for t in topic_breakdown if t["percentage"] >= 75]
    weak = [t["topic"] for t in topic_breakdown if t["percentage"] < 55]

    lines = [
        f"You scored {percentage:.1f}% on '{exam_title}' ({'Passed' if passed else 'Did not pass'})."
    ]
    if strong:
        lines.append(f"Strongest areas: {', '.join(strong[:3])}.")
    if weak:
        lines.append(f"Recommended review topics: {', '.join(weak[:3])}.")
    elif not strong:
        lines.append("Solid foundational grasp across topics; reviewing the explanations below will push your score higher.")

    if integrity_score < 85:
        lines.append(f"Proctoring note: integrity score was {integrity_score}% due to recorded focus or clipboard events.")
    else:
        lines.append(f"Session integrity: {integrity_score}% (clean attempt).")
    return " ".join(lines)
