import hashlib
import json
import time
from pathlib import Path
from collections import defaultdict

from src.repo_tutor.llm import ask
from src.repo_tutor.python_parser import parse_file as parse_python_file
from src.repo_tutor.generic_parser import parse_file as parse_generic_file


def _file_sha256(filepath: Path) -> str:
    """Compute sha256 hash of a file for cache keying."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_summary_prompt(filepath: Path, repo_path: Path, max_tokens: int = 1500) -> str:
    """Build a prompt for summarizing a file's purpose and structure."""
    parsed = None
    language = "unknown"

    try:
        parsed = parse_python_file(filepath, repo_path)
        language = "python"
    except Exception:
        try:
            parsed = parse_generic_file(filepath)
            language = parsed.get("language", "unknown")
        except Exception:
            parsed = None

    # Extract symbol info
    symbol_info = []
    docstring = ""
    if parsed and "symbols" in parsed:
        for s in parsed["symbols"]:
            kind = s.get("kind", s.get("type", "unknown"))
            name = s.get("name", s.get("class_name", s.get("func", "unknown")))
            start = s.get("start_line", s.get("line", 0))
            end = s.get("end_line", start)
            doc = s.get("docstring", "")
            dec = s.get("decorators", [])
            symbol_info.append(f"{kind} {name} (lines {start}-{end})" + (f": {dec}" if dec else ""))
            if not docstring and doc:
                docstring = doc

    # Get code snippet (first 20 lines if too long)
    code_snippet = ""
    lines = []
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if len(lines) > 30:
            code_snippet = "\n".join(lines[:30]) + "\n... [truncated, total " + str(len(lines)) + " lines]"
        else:
            code_snippet = "".join(lines)
    except Exception:
        code_snippet = "[could not read file]"

    prompt = f"""You are summarizing a code file for a codebase tutor tool.

FILE: {filepath}
LANGUAGE: {language}
LINE COUNT: {len(lines) if lines else 'unknown'}

SYMBOLS:
""" + "\n".join(symbol_info if symbol_info else ["None"]) + f"""

DOCSTRING:
{docstring}

CODE SNIPPET:
{code_snippet}

Please provide:
1. A one-sentence purpose summary of this file.
2. Key responsibilities or main functions it provides.
3. What this file depends on (imports, other files, external packages).

Keep the summary concise and code-focused. Do not include generic trivia.
"""

    return prompt


def summarize_file(filepath: Path, repo_path: Path, model: str = "nvidia/nemotron-3.5-lightning-30b-a3b", max_tokens: int = 1500) -> dict:
    """Summarize a single file using the LLM with caching.

    Args:
        filepath: Path to the file to summarize.
        repo_path: Root path of the repo.
        model: LLM model ID.
        max_tokens: Maximum tokens for the LLM response.

    Returns:
        dict with summary, or error info.
    """
    sha = _file_sha256(filepath)

    prompt = _build_summary_prompt(filepath, repo_path, max_tokens)

    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        return {
            "filepath": str(filepath),
            "summary": response,
            "sha256": sha,
            "success": True,
        }
    except Exception as e:
        return {
            "filepath": str(filepath),
            "summary": f"ERROR: {str(e)}",
            "sha256": sha,
            "success": False,
        }


def summarize_repo(repo_path: Path, model: str = "nvidia/nemotron-3.5-lightning-30b-a3b", max_tokens: int = 1500) -> dict:
    """Summarize all files in a repo.

    Args:
        repo_path: Root path of the repo.
        model: LLM model ID.
        max_tokens: Maximum tokens for LLM calls.

    Returns:
        dict with summarization results.
    """
    repo_path = Path(repo_path).resolve()
    from src.repo_tutor.scanner import scan_repo

    # Ensure files are scanned
    scan_repo(str(repo_path))

    # Get all tracked files
    from src.repo_tutor.db import get_all_files
    files = get_all_files(repo_path)

    results = {
        "total": len(files),
        "successful": 0,
        "failed": 0,
        "results": [],
        "errors": [],
    }

    for i, file_info in enumerate(files):
        filepath = Path(file_info["path"])
        if not filepath.exists():
            results["errors"].append(f"File not found: {filepath}")
            results["failed"] += 1
            continue

        # Summarize the file
        result = summarize_file(filepath, repo_path, model, max_tokens)
        results["results"].append(result)

        if result["success"]:
            results["successful"] += 1
        else:
            results["failed"] += 1

        # Progress indicator
        if (i + 1) % 10 == 0 or i == len(files) - 1:
            print(f"Progress: {i + 1}/{len(files)} files summarized "
                  f"({results['successful']} success, {results['failed']} failed)")

    return results