import json
import sqlite3
import time
from pathlib import Path


def _get_db(repo_path: Path) -> sqlite3.Connection:
    """Get database connection and ensure schema exists."""
    db_path = repo_path.parent / "repo_tutor.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER,
            given_answer TEXT,
            correct INTEGER,
            score INTEGER,
            created_at REAL
        )
    """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mastery (
            topic TEXT PRIMARY KEY,
            box INTEGER DEFAULT 1,
            next_review_at REAL
        )
    """
    )
    conn.commit()
    return conn


def record_attempt(question_id: int, given_answer: str, is_correct: bool,
                   score: int, repo_path: Path) -> dict:
    """Record a quiz attempt in the attempts table.

    Args:
        question_id: The ID of the question being answered.
        given_answer: The student's answer.
        is_correct: Whether the answer was correct.
        score: The score (0-2) for this attempt.
        repo_path: Path to the repo.

    Returns:
        dict with attempt info.
    """
    conn = _get_db(repo_path)
    created_at = time.time()

    conn.execute(
        """
        INSERT INTO attempts (question_id, given_answer, correct, score, created_at)
        VALUES (?, ?, ?, ?, ?)
    """,
        (question_id, given_answer, 1 if is_correct else 0, score, created_at),
    )
    conn.commit()

    # Update mastery using Leitner box algorithm
    _update_mastery(conn, question_id, is_correct)

    conn.close()

    return {
        "question_id": question_id,
        "is_correct": is_correct,
        "score": score,
        "recorded_at": created_at,
    }


def _update_mastery(conn: sqlite3.Connection, question_id: int,
                    is_correct: bool):
    """Update Leitner box mastery state.

    - Correct answer: move topic up one box (max 5)
    - Wrong answer: send topic back to box 1
    - Next review time grows with the box
    """
    # Get the topic from the question
    topic_row = conn.execute(
        "SELECT topic FROM questions WHERE id = ?", (question_id,)
    ).fetchone()

    if topic is None:
        return

    topic = topic[0]

    # Get current mastery state
    mastery_row = conn.execute(
        "SELECT box, next_review_at FROM mastery WHERE topic = ?",
        (topic,),
    ).fetchone()

    if mastery_row is None:
        # New topic - start at box 1
        box = 1
        if is_correct:
            box = 2
        next_review = time.time() + 86400  # 1 day
    else:
        current_box = mastery_row[0]
        next_review = mastery_row[1]

        if is_correct:
            # Move up one box, max 5
            new_box = min(current_box + 1, 5)
            # Grow review interval: box 1 = 1 day, 2 = 2 days, 3 = 4 days, 4 = 8 days, 5 = 16 days
            interval_days = 2 ** (new_box - 1)
            next_review = time.time() + interval_days * 86400
            box = new_box
        else:
            # Send back to box 1
            box = 1
            next_review = time.time() + 86400  # 1 day

    conn.execute(
        """
        INSERT OR REPLACE INTO mastery (topic, box, next_review_at)
        VALUES (?, ?, ?)
    """,
        (topic, box, next_review),
    )
    conn.commit()


def get_stats(repo_path: Path) -> dict:
    """Get progress stats for the repo.

    Returns dict with accuracy per folder, weakest topics, streak info.
    """
    conn = _get_db(repo_path)

    # Total attempts
    total_attempts = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]

    # Correct attempts
    correct_attempts = conn.execute(
        "SELECT COUNT(*) FROM attempts WHERE correct = 1"
    ).fetchone()[0]

    # Overall accuracy
    accuracy = (correct_attempts / total_attempts * 100) if total_attempts > 0 else 0

    # Accuracy per folder
    folder_accuracy = {}
    folders = conn.execute(
        "SELECT DISTINCT folder FROM files"
    ).fetchall()

    for (folder,) in folders:
        # Get question IDs for this folder
        question_ids = conn.execute(
            "SELECT DISTINCT question_id FROM attempts WHERE question_id IN "
            "(SELECT id FROM questions WHERE file_id IN "
            "(SELECT id FROM files WHERE path LIKE ?))",
            (f"%{folder}%",),
        ).fetchall()

        if question_ids:
            folder_correct = conn.execute(
                "SELECT COUNT(*) FROM attempts WHERE correct = 1 AND question_id IN "
                "(SELECT id FROM questions WHERE file_id IN "
                "(SELECT id FROM files WHERE path LIKE ?))",
                (f"%{folder}%",),
            ).fetchone()[0]

            folder_total = len(question_ids)
            folder_accuracy[folder] = {
                "accuracy": round(folder_correct / folder_total * 100, 1)
                if folder_total > 0 else 0,
                "total": folder_total,
                "correct": folder_correct,
            }

    # Weakest 5 topics (lowest box = needs most review)
    weakest_topics = conn.execute(
        "SELECT topic, box, next_review_at FROM mastery ORDER BY box ASC, next_review_at ASC LIMIT 5"
    ).fetchall()

    weakest = []
    for topic, box, next_review in weakest_topics:
        weakest.append({
            "topic": topic,
            "box": box,
            "next_review_at": next_review,
        })

    # Streak calculation
    attempts_rows = conn.execute(
        "SELECT given_answer, correct, created_at FROM attempts ORDER BY created_at DESC LIMIT 10"
    ).fetchall()

    streak = 0
    prev_time = None
    for given_answer, correct, created_at in reversed(attempts_rows):
        if prev_time is None:
            streak = 1 if correct else 0
        elif correct:
            streak += 1
        else:
            break
        prev_time = created_at

    conn.close()

    return {
        "accuracy": round(accuracy, 1),
        "total_attempts": total_attempts,
        "folder_accuracy": folder_accuracy,
        "weakest_topics": weakest,
        "streak": streak,
    }


def get_next_quiz(repo_path: Path, num_questions: int = 5) -> dict:
    """Select questions for the next quiz session.

    Policy: 60% due or weak topics, 30% new material, 10% random review.
    """
    conn = _get_db(repo_path)

    # Get all topics and their box levels
    all_topics = conn.execute(
        "SELECT topic, box FROM mastery"
    ).fetchall()

    # 60%: due or weak topics (box 1-2)
    weak_topics = [topic for topic, box in all_topics if box <= 2]
    weak_count = max(1, int(num_questions * 0.6))

    # 30%: new material (topics not yet in mastery or box 5)
    # For simplicity, select from questions that haven't been attempted recently
    new_material_count = max(1, int(num_questions * 0.3))

    # 10%: random review
    random_count = max(1, int(num_questions * 0.1))

    conn.close()

    return {
        "weak_topics": weak_topics[:weak_count],
        "new_material_count": new_material_count,
        "random_count": random_count,
    }