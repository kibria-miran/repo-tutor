import ast
import os
from pathlib import Path
from collections import defaultdict

IGNORE_EXTENSIONS = {".pyc", ".pyo", ".db", ".env", ".gitignore"}


def _is_ignored_path(filepath: Path) -> bool:
    """Check if a file path should be ignored based on extension."""
    return filepath.suffix.lower() in IGNORE_EXTENSIONS


def _resolve_import(import_line: str, repo_path: Path) -> tuple:
    """Try to resolve an import to a file within the repo.

    Returns (resolved_file, is_external) tuple.
    """
    # Parse the import line to get the module name
    # Handle: "import x", "from x import y", "import x.y.z"
    module = None
    target = None

    if import_line.startswith("from "):
        # "from x import y"
        parts = import_line.replace("from ", "").replace(" import ", "|").split("|")
        if len(parts) == 2:
            module = parts[0].strip()
            target = parts[1].strip()
    elif import_line.startswith("import "):
        # "import x" or "import x.y.z"
        mod = import_line.replace("import ", "").strip()
        module = mod.split(".")[0]
        target = mod

    if not module:
        return None, False

    # Get the base package directory from the first component
    base_package = module.split(".")[0]
    possible_paths = []

    # Check if it's a relative import within the repo
    if module.startswith("."):
        return None, False

    # Try to find the module as a file within the repo
    repo_py_files = list(repo_path.rglob("*.py"))

    # Look for exact file match
    exact_match = repo_path / f"{module}.py"
    if exact_match.is_file():
        rel = exact_match.relative_to(repo_path)
        return str(rel), False

    # Check if any py file in repo matches the module name
    for py_file in repo_py_files:
        if py_file.stem == base_package or py_file.name == f"{module}.py":
            rel = py_file.relative_to(repo_path)
            return str(rel), False

    # Could not resolve - likely external
    return module, True


def parse_file(filepath: Path, repo_path: Path) -> dict:
    """Parse a Python file using ast and extract symbols.

    Args:
        filepath: Path to the Python file to parse.
        repo_path: Root path of the repo for import resolution.

    Returns:
        dict with extracted symbols and metadata, or None if parsing fails.
    """
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            source_code = f.read()
    except (OSError, IOError):
        return None

    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        # File has syntax errors - record and return None
        return {"error": str(filepath), "error_type": "syntax_error"}

    symbols = []
    imports = []
    external_imports = []

    for node in ast.walk(tree):
        # Extract classes
        if isinstance(node, ast.ClassDef):
            docstring = ast.get_docstring(node) or ""
            decorators = [ast.unparse(d) for d in node.decorator_list]
            symbols.append({
                "kind": "class",
                "name": node.name,
                "start_line": node.lineno,
                "end_line": node.end_lineno if hasattr(node, 'end_lineno') else node.lineno,
                "docstring": docstring,
                "decorators": decorators,
            })

        # Extract functions/methods
        if isinstance(node, ast.FunctionDef):
            docstring = ast.get_docstring(node) or ""
            decorators = [ast.unparse(d) for d in node.decorator_list]
            symbols.append({
                "kind": "function",
                "name": node.name,
                "start_line": node.lineno,
                "end_line": node.end_lineno if hasattr(node, 'end_lineno') else node.lineno,
                "docstring": docstring,
                "decorators": decorators,
            })

        # Extract import statements
        if isinstance(node, ast.Import):
            for alias in node.names:
                import_str = alias.name
                resolved, is_external = _resolve_import(import_str, repo_path)
                imports.append({
                    "raw": import_str,
                    "resolved": resolved or import_str,
                    "is_external": is_external,
                })
                if is_external:
                    external_imports.append(import_str)

        if isinstance(node, ast.ImportFrom):
            if node.module:
                import_str = node.module
                # Handle "from x import y" - the module is x
                resolved, is_external = _resolve_import(import_str, repo_path)
                imports.append({
                    "raw": f"from {import_str} import ...",
                    "resolved": resolved or import_str,
                    "is_external": is_external,
                })
                if is_external:
                    external_imports.append(import_str)

    return {
        "filepath": str(filepath),
        "symbols": symbols,
        "imports": imports,
        "external_imports": external_imports,
    }


def scan_repo_for_structure(repo_path: Path) -> dict:
    """Scan a repo and parse all Python files for structure.

    Args:
        repo_path: Root path of the repo to scan.

    Returns:
        dict with parsed file structures and overall import statistics.
    """
    repo_path = Path(repo_path).resolve()
    results = {
        "files": [],
        "import_stats": defaultdict(int),
        "errors": [],
    }

    py_files = list(repo_path.rglob("*.py"))

    for filepath in py_files:
        if _is_ignored_path(filepath):
            continue

        parsed = parse_file(filepath, repo_path)

        if parsed is None:
            results["errors"].append(str(filepath))
            continue

        if parsed.get("error"):
            results["errors"].append(parsed)
            continue

        results["files"].append(parsed)

        # Track import statistics
        for imp in parsed["imports"]:
            resolved = imp["resolved"]
            if resolved and resolved != "unknown":
                results["import_stats"][resolved] += 1

    return results


if __name__ == "__main__":
    import sys
    repo_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test_repo")
    results = scan_repo_for_structure(repo_path)

    print("=== Python Parser Summary ===")
    print(f"Total Python files parsed: {len(results['files'])}")
    print(f"Errors: {len(results['errors'])}")

    # Print symbol counts per file
    print("\nFile symbols:")
    for f in results["files"]:
        symbol_kinds = {}
        for s in f["symbols"]:
            kind = s["kind"]
            symbol_kinds[kind] = symbol_kinds.get(kind, 0) + 1
        print(f"  {Path(f['filepath']).name}: {symbol_kinds}")

    # Print top imported files
    print("\nTop imported files/modules:")
    sorted_imports = sorted(results["import_stats"].items(), key=lambda x: -x[1])
    for mod, count in sorted_imports[:10]:
        print(f"  {mod}: {count} imports")