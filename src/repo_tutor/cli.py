import argparse
import sys
from pathlib import Path

from src.repo_tutor.scanner import scan_repo
from src.repo_tutor.summarizer import summarize_repo
from src.repo_tutor.mapper import (
    build_import_graph,
    get_folder_summaries,
    get_repo_summary,
    detect_entry_points,
    write_map_md,
    get_folder,
)
from src.repo_tutor.quiz import generate_questions
from src.repo_tutor.grader import grade_attempt
from src.repo_tutor.progress import record_attempt, get_stats, get_next_quiz


def cmd_scan(args):
    """Scan a repo and build the database."""
    scan_repo(args.path)
    print(f"Scanned {args.path}")


def cmd_summarize(args):
    """Run file and folder summaries."""
    repo_path = Path(args.path).resolve() if args.path else Path.cwd()
    results = summarize_repo(repo_path, model=args.model, max_tokens=args.max_tokens)
    print(f"Summary complete: {results['successful']}/{results['total']} files successful")
    if results['failed'] > 0:
        print(f"Failed: {results['failed']} files")


def cmd_map(args):
    """Show the import graph and MAP.md, or a specific folder's summary."""
    repo_path = Path(args.path).resolve() if args.path else Path.cwd()

    if args.folder:
        # Show specific folder
        result = get_folder(args.folder, repo_path)
        if "error" in result:
            print(f"Error: {result['error']}")
            return
        print(f"Folder: {result['folder']}")
        print(f"Summary: {result['summary']}")
        print(f"Files: {len(result['files'])}")
        print("Neighbours (imports/imported by):")
        for n in result['neighbours'][:10]:
            print(f"  - {n}")
    else:
        # Write full MAP.md
        output_path = write_map_md(repo_path)
        print(f"MAP.md written to {output_path}")


def cmd_quiz(args):
    """Generate and run quiz questions."""
    repo_path = Path(args.path).resolve() if args.path else Path.cwd()

    # Generate questions
    results = generate_questions(
        repo_path=str(repo_path),
        count=args.count,
        model=args.model,
        max_tokens=args.max_tokens,
    )

    print(f"Generated {results['generated']} questions (first_try: {results['first_try']}, "
          f"regenerated: {results['regenerated']}, rejected: {results['rejected']})")

    if not results['questions']:
        print("No questions generated. Check if the repo has been scanned and has files.")
        return

    # Select questions for this session
    quiz_questions = results['questions'][:args.count]

    score = 0
    total = len(quiz_questions)

    for i, question in enumerate(quiz_questions, 1):
        question_type = question.get("type", "short_answer")
        question_text = question.get("question", "")
        correct_answer = question.get("answer", "")
        file_path = question.get("file", "")
        start_line = question.get("start_line", 1)
        end_line = question.get("end_line", 1)

        print(f"\nQuestion {i}/{total} [{question_type}]")
        print(f"File: {file_path} (lines {start_line}-{end_line})")
        print(f"Q: {question_text}")

        # Get user answer
        given_answer = input("Your answer: ").strip()

        # Grade the attempt
        from_path = Path(repo_path)
        score_result, explanation = grade_attempt(question, given_answer, from_path, use_model=True)

        print(f"Score: {score_result}/2 - {explanation}")
        score += score_result

    print(f"\nFinal score: {score}/{total * 2}")


def cmd_stats(args):
    """Show progress statistics."""
    repo_path = Path(args.path).resolve() if args.path else Path.cwd()
    stats = get_stats(repo_path)

    print(f"Progress Stats for {repo_path}")
    print(f"Accuracy: {stats['accuracy']}%")
    print(f"Total attempts: {stats['total_attempts']}")
    print(f"Streak: {stats['streak']}")

    print("\nFolder accuracy:")
    for folder, info in stats.get('folder_accuracy', {}).items():
        print(f"  {folder}: {info['accuracy']}% ({info['correct']}/{info['total']})")

    print("\nWeakest topics (box 1-2):")
    for topic_info in stats.get('weakest_topics', [])[:5]:
        print(f"  {topic_info['topic']}: Box {topic_info['box']}, next review at {topic_info['next_review_at']}")


def cmd_ask(args):
    """Free-form question using the map (stretch)."""
    print("Ask mode - coming soon in a future phase")


def main():
    parser = argparse.ArgumentParser(
        prog="repo-tutor",
        description="A codebase tutor that reads every file, builds a map, "
                     "quizzes you, and tracks your progress."
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # scan command
    scan_parser = subparsers.add_parser("scan", help="Scan a repo and build the database")
    scan_parser.add_argument("path", help="Path to the repository")

    # summarize command
    summarize_parser = subparsers.add_parser("summarize", help="Run file and folder summaries")
    summarize_parser.add_argument("--path", default="", help="Path to the repository")
    summarize_parser.add_argument("--model", default="nvidia/nemotron-3.5-lightning-30b-a3b", help="LLM model")
    summarize_parser.add_argument("--max-tokens", type=int, default=1500, help="Maximum tokens")

    # map command
    map_parser = subparsers.add_parser("map", help="Show the import graph and MAP.md")
    map_parser.add_argument("folder", nargs="?", default=None, help="Specific folder to show")
    map_parser.add_argument("--path", default="", help="Path to the repository")

    # quiz command
    quiz_parser = subparsers.add_parser("quiz", help="Generate and run quiz questions")
    quiz_parser.add_argument("--path", default="", help="Path to the repository")
    quiz_parser.add_argument("--count", type=int, default=20, help="Number of questions")
    quiz_parser.add_argument("--model", default="nvidia/nemotron-3.5-lightning-30b-a3b", help="LLM model")
    quiz_parser.add_argument("--max-tokens", type=int, default=1500, help="Maximum tokens")

    # stats command
    stats_parser = subparsers.add_parser("stats", help="Show progress statistics")
    stats_parser.add_argument("--path", default="", help="Path to the repository")

    # ask command
    ask_parser = subparsers.add_parser("ask", help="Free-form question using the map")
    ask_parser.add_argument("question", help="Your question")
    ask_parser.add_argument("--path", default="", help="Path to the repository")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    # Route to command handlers
    # Handle NVIDIA_API_KEY check
    if not args.command == "ask":  # ask may work without key for map lookup
        if not has_nvidia_key():
            print("Warning: NVIDIA_API_KEY not set. Some functionality will be limited.")
            print("Set NVIDIA_API_KEY environment variable for full functionality.")

    handlers = {
        "scan": cmd_scan,
        "summarize": cmd_summarize,
        "map": cmd_map,
        "quiz": cmd_quiz,
        "stats": cmd_stats,
        "ask": cmd_ask,
    }

    handlers[args.command](args)


def has_nvidia_key():
    """Check if NVIDIA_API_KEY is set."""
    import os
    return bool(os.environ.get("NVIDIA_API_KEY", ""))


if __name__ == "__main__":
    main()