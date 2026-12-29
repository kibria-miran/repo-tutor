import hashlib
import os
import sqlite3
from pathlib import Path

IGNORE_PATTERNS = [".git", "node_modules", "venv", ".venv", "__pycache__", "build", "dist"]
BINARY_THRESHOLD = 0.1  # ratio of null bytes to total bytes that triggers skip
SIZE_LIMIT = 1 * 1024 * 1024  # 1 MB default


def _is_binary(filepath: Path) -> bool:
    """Detect if a file is binary by checking for null bytes."""
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(8192)
            if not chunk:
                return False
            null_count = chunk.count(b"\x00")
            return null_count / len(chunk) > BINARY_THRESHOLD
    except (OSError, IOError):
        return True


def _get_language(extension: str) -> str:
    """Determine language from file extension."""
    ext_map = {
        ".py": "python",
        ".js": "javascript",
        ".ts": "typescript",
        ".jsx": "javascriptreact",
        ".tsx": "typescriptreact",
        ".html": "html",
        ".css": "css",
        ".json": "json",
        ".sh": "bash",
        ".bat": "batch",
        ".md": "markdown",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".toml": "toml",
        ".cfg": "ini",
        ".ini": "ini",
        ".dockerfile": "dockerfile",
        ".rb": "ruby",
        ".go": "go",
        ".rs": "rust",
        ".java": "java",
        ".c": "c",
        ".cpp": "cpp",
        ".h": "c",
        ".hpp": "cpp",
        ".php": "php",
        ".swift": "swift",
        ".kt": "kotlin",
        ".scala": "scala",
        ".r": "r",
        ".R": "r",
    }
    return ext_map.get(extension.lower(), "unknown")


def _init_db(conn: sqlite3.Connection):
    """Create the files table if it doesn't exist."""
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
    conn.commit()


def _sha256_file(filepath: Path) -> str:
    """Compute sha256 hash of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _count_lines(filepath: Path) -> int:
    """Count the number of lines in a file."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)
    except (OSError, IOError):
        return 0


def _should_skip(path: Path, repo_path: Path) -> bool:
    """Check if a path should be skipped based on ignore patterns."""
    if path.name == "repo_tutor.db":
        return True
    parts = path.parts
    # Check against ignore patterns
    for pattern in IGNORE_PATTERNS:
        if pattern in parts:
            return True
    # Simple .gitignore respect - check if any parent dir matches
    try:
        rel = path.relative_to(repo_path)
        parts = rel.parts
        for pattern in IGNORE_PATTERNS:
            if pattern in parts:
                return True
    except ValueError:
        pass
    return False


def scan_repo(repo_path: str):
    """Walk a repo recursively, skip ignored paths, and record file metadata.

    Args:
        repo_path: Path to the repository to scan.
    """
    repo_path = Path(repo_path).resolve()
    db_path = repo_path / "repo_tutor.db"
    # Ensure parent directory exists
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    _init_db(conn)

    # Get existing sha256s for incremental rescan
    existing_rows = conn.execute("SELECT path, sha256 FROM files").fetchall()
    existing_sha256 = {row[0]: row[1] for row in existing_rows}

    files_data = []
    skipped_counts = {"ignored": 0, "binary": 0, "oversized": 0, "existing": 0}

    for dirpath, dirnames, filenames in os.walk(repo_path):
        dirpath = Path(dirpath)

        # Filter out ignored directories (modify dirnames in-place to prevent os.walk from descending)
        filtered_dirs = []
        for d in dirnames:
            dpath = dirpath / d
            if _should_skip(dpath, repo_path):
                skipped_counts["ignored"] += 1
            else:
                filtered_dirs.append(d)
        dirnames[:] = filtered_dirs

        for filename in filenames:
            filepath = dirpath / filename

            # Skip if path matches ignore patterns
            if _should_skip(filepath, repo_path):
                skipped_counts["ignored"] += 1
                continue

            # Skip binary files
            if _is_binary(filepath):
                skipped_counts["binary"] += 1
                continue

            # Skip files over size limit
            if filepath.stat().st_size > SIZE_LIMIT:
                skipped_counts["oversized"] += 1
                continue

            # Incremental rescan: skip if sha256 unchanged
            file_sha256 = _sha256_file(filepath)
            filepath_str = str(filepath)
            if filepath_str in existing_sha256 and existing_sha256[filepath_str] == file_sha256:
                skipped_counts["existing"] += 1
                continue

            # Determine language and metadata
            extension = filepath.suffix
            language = _get_language(extension)
            size = filepath.stat().st_size
            line_count = _count_lines(filepath)

            files_data.append(
                (str(filepath), language, size, line_count, file_sha256)
            )

    # Insert new files into the database
    for path, language, size, line_count, sha256 in files_data:
        conn.execute(
            "INSERT OR REPLACE INTO files (path, language, size, line_count, sha256, summary) VALUES (?, ?, ?, ?, ?, ?)",
            (path, language, size, line_count, sha256, None),
        )
    conn.commit()

    # Print summary
    _print_summary(conn)

    conn.close()


def _print_summary(conn: sqlite3.Connection):
    """Print a summary of files per language and total lines."""
    rows = conn.execute(
        "SELECT language, COUNT(*) as num_files, SUM(line_count) as total_lines FROM files WHERE language != ? GROUP BY language",
        ("unknown",),
    ).fetchall()

    print("=== Scanner Summary ===")
    total_cmd = "SELECT COUNT(*) FROM files WHERE language != ?"
    total_unknown_cmd = "SELECT COUNT(*) FROM files WHERE language = ?"
    total_unknown_rows = conn.execute(total_unknown_cmd, ("unknown",)).fetchone()
    known_count = conn.execute(total_cmd, ("unknown",)).fetchone()[0]
    total_rows = known_count + total_unknown_rows[0]
    print(f"Total files tracked: {total_rows}")
    print()
    print("Files per language:")
    for language, num_files, total_lines in sorted(rows, key=lambda x: -x[1]):
        print(f"  {language:>15s}: {num_files} files, {total_lines} lines")
    print()

    # Total lines across all languages
    total_row = conn.execute(
        "SELECT SUM(line_count) as total FROM files WHERE language != 'unknown'"
    ).fetchone()
    print(f"Total lines (all languages): {total_row[0] or 0}")

    # Show skipped summary
    # Note: skipped counts are not stored in DB, just printed during scan
    # We'll re-display from the scan context if needed


if __name__ == "__main__":
    import sys
    repo_path = sys.argv[1] if len(sys.argv) > 1 else "test_repo"
    scan_repo(repo_path)