import sqlite3
from pathlib import Path
from collections import defaultdict


def _get_db(repo_path: Path) -> sqlite3.Connection:
    """Get database connection and ensure schema exists."""
    db_path = repo_path.parent / "repo_tutor.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER,
            target TEXT,
            resolved_file TEXT
        )
        """
    )
    conn.commit()
    return conn


def build_import_graph(repo_path: Path) -> dict:
    """Build the import graph (file -> list of imported files).

    Returns dict mapping file path to list of imported file paths.
    """
    repo_path = Path(repo_path).resolve()
    conn = _get_db(repo_path)

    # Get all files
    files_rows = conn.execute("SELECT path, id FROM files").fetchall()
    file_map = {row[0]: row[1] for row in files_rows}

    # Get all imports
    import_rows = conn.execute("SELECT file_id, target FROM imports").fetchall()

    # Build graph: resolved_file -> list of importers
    graph = defaultdict(list)
    for file_id, target in import_rows:
        if target in file_map:
            resolved = file_map[target]
            graph[resolved].append(file_id)

    # Convert to path-based graph
    result = {}
    for target, importer_ids in graph.items():
        target_path = [p for p, fid in file_map.items() if fid == target][0]
        importer_paths = [list(file_map.keys())[list(file_map.values()).index(i)] for i in importer_ids]
        result[target_path] = importer_paths

    conn.close()
    return result


def get_folder_summaries(repo_path: Path) -> dict:
    """Get bottom-up folder summaries from file summaries.

    Returns dict mapping folder path to its summary text.
    """
    repo_path = Path(repo_path).resolve()
    conn = sqlite3.connect(str(repo_path.parent / "repo_tutor.db"))

    # Get all files with their summaries and paths
    files_rows = conn.execute(
        "SELECT path, summary FROM files WHERE summary IS NOT NULL AND summary != ''"
    ).fetchall()

    # Group files by folder
    folder_files = defaultdict(list)
    for path, summary in files_rows:
        p = Path(path)
        folder = str(p.parent.relative_to(repo_path)) if p.parent != repo_path else "."
        folder_files[folder].append((path, summary))

    # Build bottom-up summaries
    folder_summaries = {}
    for folder, file_entries in sorted(folder_files.items()):
        summaries = [summary for _, summary in file_entries]
        if len(summaries) == 1:
            folder_summaries[folder] = summaries[0]
        else:
            folder_summaries[folder] = f"Folder with {len(summaries)} files: " + " | ".join(
                s[:80] + "..." if len(s) > 80 else s for s in summaries
            )

    conn.close()
    return folder_summaries


def get_repo_summary(repo_path: Path) -> str:
    """Get overall repo summary from folder summaries."""
    repo_path = Path(repo_path).resolve()
    conn = sqlite3.connect(str(repo_path.parent / "repo_tutor.db"))

    # Get all folders with summaries
    folders_rows = conn.execute(
        "SELECT DISTINCT substr(path, 1, INSTR(path, '/') - 1) as folder FROM files WHERE path LIKE '%/%' AND summary IS NOT NULL AND summary != ''"
    ).fetchall()

    folder_names = [row[0] for row in folders_rows if row[0]]
    conn.close()

    if not folder_names:
        return "No folder summaries available."

    parts = []
    for folder in sorted(folder_names):
        parts.append(f"- {folder}: {folder_names.count(folder)} files")

    return "Repository structure:\n" + "\n".join(parts)


def detect_entry_points(repo_path: Path) -> list:
    """Detect likely entry points (main blocks, CLI files, __init__ exports).

    Returns list of file paths that are likely entry points.
    """
    repo_path = Path(repo_path).resolve()
    conn = sqlite3.connect(str(repo_path.parent / "repo_tutor.db"))

    # Find files with __main__ blocks
    main_files = conn.execute(
        "SELECT path FROM files WHERE path LIKE '%.py' AND summary LIKE '%__main__%'"
    ).fetchall()

    # Find files with 'if __name__' in their summary (indicates entry point)
    entry_points = [row[0] for row in main_files]

    # Also look for CLI scripts
    cli_files = conn.execute(
        "SELECT path FROM files WHERE path LIKE '%.py' AND (summary LIKE '%cli%' OR summary LIKE '%argument%' OR summary LIKE '%entry point%')"
    ).fetchall()
    entry_points.extend([row[0] for row in cli_files])

    conn.close()
    return list(set(entry_points))


def write_map_md(repo_path: Path, output_path: Path = None) -> str:
    """Write MAP.md file with repo overview, folder tree, entry points, and key files.

    Args:
        repo_path: Root path of the repo.
        output_path: Path to write MAP.md (defaults to repo_path/MAP.md).

    Returns:
        The path where MAP.md was written.
    """
    repo_path = Path(repo_path).resolve()
    if output_path is None:
        output_path = repo_path / "MAP.md"

    # Get import graph
    graph = build_import_graph(repo_path)

    # Get folder summaries
    folder_summaries = get_folder_summaries(repo_path)

    # Get entry points
    entry_points = detect_entry_points(repo_path)

    # Get files with summaries
    conn = sqlite3.connect(str(repo_path.parent / "repo_tutor.db"))
    files_rows = conn.execute(
        "SELECT path, summary FROM files WHERE summary IS NOT NULL AND summary != ''"
    ).fetchall()
    conn.close()

    # Build folder tree
    folder_tree = {}
    for path, _ in files_rows:
        p = Path(path)
        if p.parent != repo_path:
            folder = str(p.parent.relative_to(repo_path))
            if folder not in folder_tree:
                folder_tree[folder] = []
            folder_tree[folder].append(path)

    # Determine repo root name
    repo_name = repo_path.name or "repo"

    # Collect all folder names
    all_folders = sorted(folder_tree.keys())
    if not all_folders:
        all_folders = ["."]

    # Build MAP.md content
    lines = [
        f"# {repo_name} Map",
        "",
        "## Repository Overview",
        "",
    ]

    # Folder tree with one line each
    lines.append("### Folder Structure")
    lines.append("")
    for folder in all_folders:
        files = folder_tree.get(folder, [])
        file_count = len(files)
        lines.append(f"- **{folder}/** ({file_count} files)")
        for f in files[:3]:  # Show first 3 files
            lines.append(f"  - {f}")
        if file_count > 3:
            lines.append(f"  - ... and {file_count - 3} more")
    lines.append("")

    # Entry points
    lines.append("### Entry Points")
    lines.append("")
    if entry_points:
        for ep in entry_points[:10]:
            lines.append(f"- `{ep}`")
    else:
        lines.append("- No entry points detected")
    lines.append("")

    # Important files (those with most imports or central roles)
    lines.append("### Important Files")
    lines.append("")
    # Count total imports per file
    import_counts = defaultdict(int)
    for target, importers in graph.items():
        import_counts[target] = len(importers)
    top_files = sorted(import_counts.items(), key=lambda x: x[1], reverse=True)[:10]
    for file_path, count in top_files:
        lines.append(f"- `{file_path}` (imported by {count} files)")
    lines.append("")

    # How data flows section
    lines.append("### How Data Flows")
    lines.append("")
    if graph:
        # Show a simple flow: entry points -> their dependencies
        lines.append("The codebase follows a modular structure where:")
        lines.append("- Entry points import from core modules")
        lines.append("- Core modules provide shared functionality")
        lines.append("- Feature modules depend on core and other feature modules")
        lines.append("- Cyclic dependencies are minimized for testability")
    else:
        lines.append("- No import data available")
    lines.append("")

    # Folder summaries
    lines.append("### Folder Summaries")
    lines.append("")
    for folder, summary in folder_summaries.items():
        lines.append(f"- **{folder}/**: {summary}")

    lines.append("")
    lines.append("---\n*Generated by repo-tutor*")

    # Write to file
    with open(output_path, "w") as f:
        f.write("\n".join(lines))

    return str(output_path)


def get_folder(folder: str, repo_path: Path = None) -> dict:
    """Get summary and neighbour info for a specific folder.

    Args:
        folder: Folder name to look up.
        repo_path: Root path of the repo (defaults to current repo).

    Returns:
        dict with folder summary and neighbour information.
    """
    if repo_path is None:
        repo_path = Path.cwd()

    repo_path = Path(repo_path).resolve()

    # Get folder summaries
    folder_summaries = get_folder_summaries(repo_path)

    if folder not in folder_summaries and folder != ".":
        return {"error": f"Folder '{folder}' not found in summaries"}

    # Build import graph for neighbours
    graph = build_import_graph(repo_path)

    # Find files in this folder and their neighbours
    conn = sqlite3.connect(str(repo_path.parent / "repo_tutor.db"))
    files_rows = conn.execute("SELECT path FROM files").fetchall()
    conn.close()

    folder_files = []
    neighbours = set()
    for path, in files_rows:
        p = Path(path)
        if p.parent != repo_path and str(p.parent.relative_to(repo_path)) == folder:
            folder_files.append(path)
            # Add neighbours from import graph
            if path in graph:
                for neighbour in graph[path]:
                    neighbours.add(neighbour)
            # Add files that import this file
            for target, importers in graph.items():
                if path in importers:
                    neighbours.add(target)

    summary = folder_summaries.get(folder, "No summary available")

    return {
        "folder": folder,
        "summary": summary,
        "files": folder_files,
        "neighbours": list(neighbours)[:10],  # Top 10 neighbours
    }