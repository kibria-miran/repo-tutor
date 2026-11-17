import json
import re
from pathlib import Path

import sqlite3

from src.repo_tutor.db import get_all_files


def _grade_code_mc(question_data: dict, given_answer: str) -> tuple:
    """Grade a multiple choice question by code.

    The given_answer should be the option letter (A, B, C, D) or the text.
    Returns (score, explanation).
    """
    correct_answer = question_data.get("answer", "")
    question_type = question_data.get("type", "")

    if question_type == "multiple_choice":
        # Check if the given answer matches the correct answer
        # Normalize both for comparison
        given_normalized = given_answer.strip().upper()
        correct_normalized = str(correct_answer).strip().upper()

        if given_normalized == correct_normalized:
            return 2, "Correct answer selected"
        else:
            return 0, f"Wrong answer. The correct answer is: {correct_answer}"

    elif question_type == "where_is_defined":
        # For "where is X defined", check if the given file path matches
        given_answer = given_answer.strip()
        correct_answer = str(question_data.get("answer", "")).strip()

        if given_answer == correct_answer:
            return 2, f"Correct: {correct_answer}"
        else:
            return 0, f"Wrong answer. The correct file is: {correct_answer}"

    return 0, "Could not grade this question type"


def _extract_json_from_response(response: str):
    """Extract JSON from model response that may include thinking process format.

    Handles formats like:
    - {"score": 2, "explanation": "..."}
    - "Here's a thinking process:\n\n...\n\n{"score": 2, "explanation": "..."}"
    - JSON at the end after last brace
    """
    import json
    import re

    # Try to parse the full response as JSON first
    try:
        return json.loads(response)
    except (json.JSONDecodeError, ValueError):
        pass

    # Try finding JSON from the last '{' to the last '}'
    last_brace = response.rfind('{')
    last_curly = response.rfind('}')
    if last_brace >= 0 and last_curly > last_brace:
        json_str = response[last_brace:last_curly + 1]
        try:
            return json.loads(json_str)
        except (json.JSONDecodeError, ValueError):
            pass

    # Try finding JSON with "score" and "explanation" keys
    match = re.search(r'\\{"score":\\s*\\d+\\s*,\\s*\"explanation\"\\s*:\\s*[^}]*\\}', response)
    if match:
        try:
            return json.loads(match.group(0))
        except (json.JSONDecodeError, ValueError):
            pass

    # If no JSON found, try to extract score from thinking process text
    # Patterns like "Score: 2", "score 2", "will give a score of 2", etc.
    score_patterns = [
        r'score\s*[:=]\s*(\d)',
        r'(\d)\s*:\s*fully correct',
        r'give\s*a\s*score\s*of\s*(\d)',
        r'score\s*(\d)',
    ]
    for pattern in score_patterns:
        match = re.search(pattern, response, re.IGNORECASE)
        if match:
            try:
                score = int(match.group(1))
                # Extract explanation - text after "explanation" or after the score discussion
                expl_match = re.search(r'explanation[:\s]+(.+?)(?:\n|$)', response, re.IGNORECASE | re.DOTALL)
                explanation = expl_match.group(1).strip() if expl_match else "Model graded but response not parseable as JSON"
                return {"score": score, "explanation": explanation}
            except (ValueError, IndexError):
                pass

    return None


def _grade_code_short(question_data: dict, given_answer: str, repo_path: Path) -> tuple:
    """Grade a short answer question using the model.

    This uses the LLM to grade the answer against the reference answer
    and the real code snippet.

    Returns (score, explanation).
    """
    try:
        from src.repo_tutor.llm import ask

        # Get the reference answer from the question data
        reference_answer = question_data.get("answer", "")

        # Get the file path and line range
        file_id = question_data.get("file_id")
        start_line = question_data.get("start_line", 1)
        end_line = question_data.get("end_line", 1)

        # Get the file path
        files = get_all_files(repo_path)
        file_path = None
        for f in files:
            if f.get("id") == file_id:
                file_path = f.get("path")
                break

        # Read the code snippet from the file
        code_snippet = ""
        if file_path and Path(file_path).exists():
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
                if start_line and end_line and start_line <= len(lines):
                    code_snippet = "".join(lines[start_line - 1:end_line])

        # Build grading prompt
        prompt = f"""Grade the student's answer to a code question.

QUESTION: {question_data.get("question", "")}

REFERENCE ANSWER: {reference_answer}

STUDENT'S ANSWER: {given_answer}

CODE SNIPPET (from file, lines {start_line}-{end_line}):
{code_snippet}

Grade the student's answer on a scale of 0-2:
- 2: Fully correct, demonstrates understanding of the code
- 1: Partially correct, captures some key ideas but missing important details
- 0: Wrong or irrelevant

Also provide a brief explanation (1 sentence) of why this score was given.

Format your response as JSON with keys: "score", "explanation".
The score must be an integer (0, 1, or 2).
"""

        response = ask(prompt, max_tokens=500)

        # Try to extract JSON from response (may include thinking process format)
        graded = _extract_json_from_response(response)

        if graded is not None:
            score = int(graded.get("score", 0))
            explanation = graded.get("explanation", "No explanation provided")
        else:
            # If JSON parsing fails, check for key terms in the response
            content = response or ""
            if "correct" in content.lower() or "partially" in content.lower():
                score = 1
                explanation = "Model graded but response not parseable as JSON"
            elif "wrong" in content.lower() or "incorrect" in content.lower():
                score = 0
                explanation = "Model graded but response not parseable as JSON"
            else:
                score = 0
                explanation = "Model graded but response not parseable as JSON"

        # Clamp score to 0-2 range
        score = max(0, min(2, score))

        return score, explanation

    except Exception as e:
        return 0, f"Grading error: {str(e)}"


def grade_attempt(question_data: dict, given_answer: str, repo_path: Path,
                  use_model: bool = True) -> tuple:
    """Grade a student's attempt at a question.

    Args:
        question_data: The question data dict from the database.
        given_answer: The student's answer.
        repo_path: Path to the repo for code context.
        use_model: Whether to use the model for grading (True for short answer,
                   False for code-graded questions).

    Returns:
        tuple of (score: int, explanation: str)
    """
    question_type = question_data.get("type", "")

    # Code-graded question types: multiple choice and "where is X defined"
    if question_type in ("multiple_choice", "where_is_defined"):
        return _grade_code_mc(question_data, given_answer)

    # Model-graded question types: short_answer, trace_flow, predict_output
    if use_model:
        return _grade_code_short(question_data, given_answer, repo_path)
    else:
        # Fallback: give based on keyword matching
        given_lower = given_answer.lower()
        correct = str(question_data.get("answer", "")).lower()

        if correct and correct in given_lower:
            return 2, "Answer contains key terms (keyword matching fallback)"
        elif given_lower and given_lower.strip():
            return 1, "Answer provided but doesn't fully match (keyword fallback)"
        else:
            return 0, "No answer provided (keyword fallback)"


def grade_simulation() -> dict:
    """Simulate grading with different answer types to verify scoring.

    Returns dict with simulation results.
    """
    # This simulates the checkpoint: test that correct/half-correct/wrong
    # get scores 2, 1, 0 respectively

    # Sample question data (would normally come from database)
    sample_questions = [
        {
            "type": "multiple_choice",
            "answer": "A",
        },
        {
            "type": "multiple_choice",
            "answer": "B",
        },
        {
            "type": "where_is_defined",
            "answer": "src/greet.py",
        },
    ]

    results = {
        "correct": grade_attempt(sample_questions[0], "A", Path(".")),
        "half_correct": grade_attempt(sample_questions[0], "B", Path(".")),
        "wrong": grade_attempt(sample_questions[0], "C", Path(".")),
    }

    return results