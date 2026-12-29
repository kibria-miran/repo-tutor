import sqlite3
from pathlib import Path


def init_db(db_path: str):
    """Initialize the database with all required tables.

    Args:
        db_path: Path to the SQLite database file.
    """
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE,
            language TEXT,
            size INTEGER,
            line_count INTEGER,
            sha256 TEXT,
            summary TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER,
            target TEXT,
            FOREIGN KEY (file_id) REFERENCES files (id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT,
            prompt TEXT,
            answer TEXT,
            file_id INTEGER,
            start_line INTEGER,
            end_line INTEGER,
            topic TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER,
            given_answer TEXT,
            correct INTEGER,
            score INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (question_id) REFERENCES questions (id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mastery (
            topic TEXT PRIMARY KEY,
            box INTEGER DEFAULT 1,
            next_review_at TIMESTAMP DEFAULT (datetime('now', '+7 days')),
            correct_count INTEGER DEFAULT 0,
            wrong_count INTEGER DEFAULT 0
        )
        """
    )
    conn.commit()
    conn.close()


def get_all_files(repo_path: Path) -> list:
    """Get all tracked files from the repo database.

    Args:
        repo_path: Root path of the repo.

    Returns:
        List of dicts with file info (path, language, size, line_count, sha256, summary).
    """
    db_path = repo_path / "repo_tutor.db"
    conn = sqlite3.connect(str(db_path))
    rows = conn.execute(
        "SELECT path, language, size, line_count, sha256, summary FROM files"
    ).fetchall()
    conn.close()
    return [
        {"path": row[0], "language": row[1], "size": row[2], "line_count": row[3], "sha256": row[4], "summary": row[5]}
        for row in rows
    ]


def get_file_sha256(repo_path: Path, filepath: Path) -> str:
    """Get the sha256 hash of a file from the database.

    Args:
        repo_path: Root path of the repo.
        filepath: Path to the file.

    Returns:
        SHA256 hash string, or None if file not found.
    """
    db_path = repo_path / "repo_tutor.db"
    conn = sqlite3.connect(str(db_path))
    row = conn.execute(
        "SELECT sha256 FROM files WHERE path = ?", (str(filepath),)
    ).fetchone()
    conn.close()
    return row[0] if row else None


def update_file_summary(repo_path: Path, filepath: Path, summary: str):
    """Update the summary of a file in the database.

    Args:
        repo_path: Root path of the repo.
        filepath: Path to the file.
        summary: The summary to store.
    """
    db_path = repo_path / "repo_tutor.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "UPDATE files SET summary = ? WHERE path = ?",
        (summary, str(filepath)),
    )
    conn.commit()
    conn.close()