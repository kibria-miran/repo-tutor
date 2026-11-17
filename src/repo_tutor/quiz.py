import json
import re
import sqlite3
from pathlib import Path

from src.repo_tutor.db import get_all_files, get_file_sha256
from src.repo_tutor.summarizer import summarize_file
from src.repo_tutor.llm import ask


def _validate_question(question_data: dict, db_conn) -> bool:
    """Validate a generated question against the database.

    Checks:
    - JSON parses (handled before calling this)
    - The file exists in the database
    - The line range exists in the file
    - For "where is X defined", X really appears in that file

    Returns True if valid, False otherwise.
    """
    try:
        question_type = question_data.get("type", "")
        answer = question_data.get("answer", "")
        file_id = question_data.get("file_id", None)
        start_line = question_data.get("start_line", None)
        end_line = question_data.get("end_line", None)
        question_text = question_data.get("question", "")

        # Check file exists in database
        # Support both "file_id" (int) and "file" (path string) keys
        actual_file_id = file_id
        actual_file_path = None
        
        if "file_id" in question_data and file_id is None:
            actual_file_id = question_data.get("file_id")
        if "file" in question_data and actual_file_id is None:
            file_path = question_data.get("file")
            if file_path:
                file_row = db_conn.execute(
                    "SELECT id FROM files WHERE path = ?", (file_path,)
                ).fetchone()
                if file_row:
                    actual_file_id = file_row[0]
                else:
                    return False
        
        # Check file exists in database
        if actual_file_id is not None:
            file_row = db_conn.execute(
                "SELECT path FROM files WHERE id = ?", (actual_file_id,)
            ).fetchone()
            if file_row is None:
                return False

        # Check line range exists if provided
        if start_line is not None and end_line is not None:
            file_path = (
                db_conn.execute("SELECT path FROM files WHERE id = ?", (file_id,))
                if file_id is not None
                else None
            )
            if file_path:
                path = file_path[0]
                if Path(path).exists():
                    with open(path, "r", encoding="utf-8", errors="replace") as f:
                        lines = f.readlines()
                        if start_line < 1 or end_line > len(lines):
                            return False
                        # For "where is X defined", verify X appears in the range
                        if question_type == "where_is_defined":
                            section = "".join(lines[start_line - 1:end_line])
                            if answer not in section:
                                return False

        return True
    except Exception:
        return False


def _generate_question_from_file(
    filepath: Path, repo_path: Path, model: str, max_tokens: int,
    db_conn
) -> dict | None:
    """Generate a question from a single file's summary and code."""

    # Parse the file to get symbols
    from src.repo_tutor.python_parser import parse_file as parse_python_file
    from src.repo_tutor.generic_parser import parse_file as parse_generic_file

    language = "python"
    parsed = None
    try:
        parsed = parse_python_file(filepath, repo_path)
        # Check for error dict returned by parser (not exception)
        if parsed and parsed.get("error"):
            parsed = None
        else:
            language = "python"
    except Exception:
        try:
            parsed = parse_generic_file(filepath)
            language = parsed.get("language", "unknown") if parsed else "unknown"
        except Exception:
            parsed = None

    # Build symbol list
    symbols = []
    if parsed and "symbols" in parsed:
        symbols = parsed["symbols"]

    if not symbols:
        return None

    # Get a random symbol for the question
    import random
    symbol = random.choice(symbols)
    symbol_name = symbol.get("name", "unknown")
    symbol_kind = symbol.get("kind", "function")
    start_line = symbol.get("start_line", 1)
    end_line = symbol.get("end_line", start_line)

    # Build prompt for question generation
    summary_result = summarize_file(filepath, repo_path, model, max_tokens)

    if not summary_result["success"]:
        return None

    summary = summary_result["summary"]

    # Determine question type based on symbol kind
    question_types = [
        "multiple_choice",
        "where_is_defined",
        "short_answer",
        "trace_flow",
        "predict_output",
    ]
    question_type = random.choice(question_types)

    if question_type == "multiple_choice":
        # Generate multiple choice question - options set after LLM response
        other_symbols = [s for s in symbols if s.get("name") != symbol_name]

        prompt = f"""Generate a multiple choice question about this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a multiple choice question about what this {symbol_kind} does.
Provide 4 options (A, B, C, D) where one is correct and three are distractors.
Format as JSON with keys: "question", "answer", "options", "explanation", "file", "start_line", "end_line".
The "answer" must match one of the options exactly.
"""

    elif question_type == "where_is_defined":
        # Generate "where is X defined?" question
        prompt = f"""Generate a "where is X defined?" question about code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a "where is {symbol_name} defined?" question.
The answer should be a file path (relative to repo root).
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The "answer" must be a valid file path from the repo.
"""

    elif question_type == "short_answer":
        # Generate short answer question
        prompt = f"""Generate a short answer question about this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a short answer question about what this {symbol_kind} does or what happens when called.
Keep the answer concise (1-2 sentences).
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The "answer" should be a brief description.
"""

    elif question_type == "trace_flow":
        # Generate trace the flow question
        prompt = f"""Generate a trace the flow question about this code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a "trace the flow" question: "Which files are touched when {symbol_name} is called?"
The answer should list file paths that are affected.
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The "answer" should be a comma-separated list of file paths.
"""

    else:  # predict_output
        # Generate predict output question
        prompt = f"""Generate a predict the output question from this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

The code for lines {start_line}-{end_line} is:
```python
{symbol.get("name", "")}()
```

Generate a question predicting the output when this function is called.
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The "answer" should describe the expected output.
"""

    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        # Handle "thinking process" format from some models
        # The format is: "Here's a thinking process:\n\n1. ...\n\n{"json":...}"
        # Strategy: find the last '{' in the response (JSON is at the end)
        # and try to parse from there to the last '}'
        json_start = None
        json_end = None
        question_data = None
        
        # Find the last occurrence of '{'
        last_brace = response.rfind('{')
        if last_brace >= 0:
            # Try to extract from last '{' to end of response
            potential_json = response[last_brace:]
            # Remove trailing whitespace/newlines
            potential_json = potential_json.rstrip()
            # Try to find the closing '}' and extract just the JSON
            last_curly = potential_json.rfind('}')
            if last_curly >= 0:
                json_str = potential_json[:last_curly + 1]
                try:
                    question_data = json.loads(json_str)
                    # Check required keys
                    required_keys = ["question", "answer", "explanation", "file", "start_line", "end_line"]
                    if all(k in question_data for k in required_keys):
                        json_start = last_brace
                        json_end = last_brace + len(json_str)
                    else:
                        question_data = None
                except json.JSONDecodeError:
                    question_data = None
        
        # If that didn't work, try finding JSON by searching for "question" key
        # and extracting from the nearest preceding { to the nearest following }
        if question_data is None:
            question_pos = response.find('"question"')
            if question_pos >= 0:
                # Find the nearest { before the "question" key
                brace_start = response.rfind("{", 0, question_pos)
                # Find the nearest } after the "question" key
                brace_end = response.find("}", question_pos)
                if brace_start >= 0 and brace_end >= 0:
                    json_str = response[brace_start:brace_end + 1]
                    try:
                        question_data = json.loads(json_str)
                        required_keys = ["question", "answer", "explanation", "file", "start_line", "end_line"]
                        if all(k in question_data for k in required_keys):
                            json_start = brace_start
                            json_end = brace_end + 1
                    except json.JSONDecodeError:
                        question_data = None
        
        # If still no valid JSON, try all { to } combinations looking for valid question JSON
        if question_data is None:
            all_braces = [(i, c) for i, c in enumerate(response) if c in '{}']
            open_positions = [i for i, c in all_braces if c == '{']
            close_positions = [i for i, c in all_braces if c == '}']
            # Try combinations from the end of the response
            for i in range(len(open_positions) - 1, -1, -1):
                for j in range(len(close_positions) - 1, -1, -1):
                    start = open_positions[i]
                    end = close_positions[j] + 1
                    if start < end:
                        candidate = response[start:end]
                        try:
                            candidate_data = json.loads(candidate)
                            required_keys = ["question", "answer", "explanation", "file", "start_line", "end_line"]
                            if all(k in candidate_data for k in required_keys):
                                json_start = start
                                json_end = end
                                question_data = candidate_data
                                break
                        except json.JSONDecodeError:
                            continue
                if question_data is not None:
                    break
        
        if question_data is not None:
            # Already loaded above, just ensure json_str is set
            if json_start is not None and json_end is not None:
                json_str = response[json_start:json_end]
            else:
                # Find json_str from question_data
                json_str = json.dumps(question_data)
            
            # Normalize file path to absolute path (DB stores absolute paths)
            if "file" in question_data:
                file_path = question_data["file"]
                repo_path_str = str(repo_path)
                if not Path(file_path).is_absolute():
                    question_data["file"] = str(repo_path / file_path)

        # Validate the question
        if _validate_question(question_data, db_conn):
            return question_data
        else:
            return None
    except (json.JSONDecodeError, Exception):
        return None


def generate_questions(
    repo_path: str = "test_repo",
    count: int = 20,
    model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
    max_tokens: int = 1500,
) -> dict:
    """Generate quiz questions from a repo.

    Args:
        repo_path: Path to the repository.
        count: Number of questions to generate.
        model: LLM model ID.
        max_tokens: Maximum tokens for LLM calls.

    Returns:
        dict with generation stats and generated questions.
    """
    repo_path = Path(repo_path).resolve()

    # Ensure repo is scanned
    from src.repo_tutor.scanner import scan_repo
    scan_repo(str(repo_path))

    # Get all files from database
    from src.repo_tutor.db import get_all_files
    files = get_all_files(repo_path)

    if not files:
        return {
            "total": 0,
            "generated": 0,
            "first_try": 0,
            "regenerated": 0,
            "rejected": 0,
            "questions": [],
        }

    # Connect to database for validation
    db_path = repo_path / "repo_tutor.db"
    db_conn = sqlite3.connect(str(db_path))

    generated = 0
    first_try = 0
    regenerated = 0
    rejected = 0
    questions = []

    # Shuffle files for variety
    import random
    random.shuffle(files)

    for file_info in files:
        if len(questions) >= count:
            break

        filepath = Path(file_info["path"])
        if not filepath.exists():
            continue

        # Generate question from this file
        question = _generate_question_from_file(
            filepath, repo_path, model, max_tokens, db_conn
        )

        if question is not None:
            # Check if already generated
            existing = db_conn.execute(
                "SELECT id FROM questions WHERE question = ? AND file_id = ?",
                (question.get("question", ""), file_info.get("id", None)),
            ).fetchone()

            if existing is None:
                # Store the question
                try:
                    db_conn.execute(
                        """
                        INSERT INTO questions (kind, prompt, answer, explanation, file_id, start_line, end_line, topic, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                        (
                            question.get("type", "short_answer"),
                            question.get("question", ""),
                            question.get("answer", ""),
                            question.get("explanation", ""),
                            file_info.get("id", None),
                            question.get("start_line", 1),
                            question.get("end_line", 1),
                            "general",
                            __import__("time").time(),
                        ),
                    )
                    db_conn.commit()

                    questions.append(question)
                    generated += 1
                    first_try += 1
                except Exception as e:
                    rejected += 1
            else:
                regenerated += 1
        else:
            rejected += 1

    db_conn.close()

    return {
        "total": len(files),
        "generated": generated,
        "first_try": first_try,
        "regenerated": regenerated,
        "rejected": rejected,
        "questions": questions,
    }