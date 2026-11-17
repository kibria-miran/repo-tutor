import re
from pathlib import Path
from collections import defaultdict


IGNORE_EXTENSIONS = {".pyc", ".pyo", ".db", ".env", ".gitignore"}


def _is_ignored_path(filepath: Path) -> bool:
    """Check if a file path should be ignored based on extension."""
    return filepath.suffix.lower() in IGNORE_EXTENSIONS


def _classify_language(extension: str) -> str:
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


def _count_null_bytes(filepath: Path) -> float:
    """Count null bytes in a file to determine if it's binary."""
    try:
        with open(filepath, "rb") as f:
            chunk = f.read(8192)
            if not chunk:
                return 0
            return chunk.count(b"\x00")
    except (OSError, IOError):
        return -1


def parse_file(filepath: Path) -> dict:
    """Fallback parser for non-Python files or files that fail AST parsing.

    Uses simple regex patterns to extract:
    - Import/include lines
    - Class-like structures (regex-based)
    - Function-like structures (regex-based)

    Args:
        filepath: Path to the file to parse.

    Returns:
        dict with extracted symbols and metadata, or empty dict if no symbols found.
    """
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except (OSError, IOError):
        return {"filepath": str(filepath), "error": "read_error", "symbols": [], "imports": []}

    null_count = _count_null_bytes(filepath)
    # If more than 10% null bytes, treat as binary
    if null_count / max(len(content.encode()), 1) > 0.1:
        return {"filepath": str(filepath), "language": _classify_language(filepath.suffix), "symbols": [], "imports": [], "is_binary": True}

    symbols = []
    imports = []

    # Extract import lines (language-specific patterns)
    lines = content.split("\n")
    for i, line in enumerate(lines, 1):
        stripped = line.strip()

        # Python-style: "import x" or "from x import y"
        if re.match(r'^(import|from)\s+\w', stripped):
            imports.append({"line": i, "content": stripped})
        # Shell-style: "import x" or keyword patterns
        elif stripped.startswith("import ") or stripped.startswith("from "):
            imports.append({"line": i, "content": stripped})
        # CSS @import
        elif stripped.startswith("@import"):
            imports.append({"line": i, "content": stripped})

    # Extract "function-like" patterns using regex (varies by language)
    # For now, just track line numbers with significant content
    if not imports and len(lines) > 0:
        # If no imports found, look for def-like patterns
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if re.match(r'^\w+\([^)]*\):', stripped) or re.match(r'^\w+:', stripped):
                symbols.append({
                    "type": "function",
                    "name": stripped.rstrip(":").split("(")[0] if "(" in stripped else stripped.rstrip(":"),
                    "line": i,
                })

    return {
        "filepath": str(filepath),
        "language": _classify_language(filepath.suffix),
        "symbols": symbols,
        "imports": imports,
        "is_binary": False,
    }


def scan_repo(repo_path: Path) -> dict:
    """Scan a repo and parse all files using the fallback parser.

    Args:
        repo_path: Root path of the repo to scan.

    Returns:
        dict with parsed file structures.
    """
    repo_path = Path(repo_path).resolve()
    results = {"files": [], "language_stats": defaultdict(int), "errors": []}

    # Collect all non-ignored files
    all_files = []
    for dirpath, dirnames, filenames in __import__("os").walk(repo_path):
        dirpath = Path(dirpath)
        # Filter ignored directories
        dirnames[:] = [d for d in dirnames if not _is_ignored_path(dirpath / d)]

        for filename in filenames:
            filepath = dirpath / filename
            if _is_ignored_path(filepath):
                continue
            all_files.append(filepath)

    for filepath in all_files:
        try:
            parsed = parse_file(filepath)
            results["files"].append(parsed)
            results["language_stats"][parsed["language"]] += 1
        except Exception as e:
            results["errors"].append({"file": str(filepath), "error": str(e)})

    return results


if __name__ == "__main__":
    import sys
    import os
    repo_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test_repo")
    results = scan_repo(repo_path)

    print("=== Generic Parser Summary ===")
    print(f"Total files parsed: {len(results['files'])}")
    print(f"Errors: {len(results['errors'])}")

    # Language distribution
    print("\nFiles per language:")
    for lang, count in sorted(results["language_stats"].items(), key=lambda x: -x[1]):
        print(f"  {lang}: {count} files")

    # Show errors
    if results["errors"]:
        print("\nErrors:")
        for err in results["errors"][:5]:
            print(f"  {err['file']}: {err['error']}")