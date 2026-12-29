# repo-tutor: Codebase Tutor

**repo-tutor** points at any code repository, reads every file, builds a map of how the code fits together, then quizzes you on the real code and tracks what you still do not understand.

---

## Table of Contents

1. [Project Setup](#project-setup)
2. [Model Comparison](#model-comparison-table)
3. [Phases and Checkpoints](#phases-and-checkpoints)
4. [Practice Repos](#practice-repos)
5. [Risks and How to Handle Them](#risks-and-how-to-handle-them)
6. [Definition of Done](#definition-of-done-version-10)
7. [Daily Workflow](#daily-workflow)
8. [Progress Log](#progress-log)

---

## Project Setup

```bash
# Create the project directory
mkdir -p ~/repo-tutor
cd ~/repo-tutor

# Initialize git and virtual environment
git init
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install openai pytest

# Set API key (environment variable only!)
export NVIDIA_API_KEY="your-key-here"

# Verify access
python -c "import openai; print('openai OK')"
```

**.gitignore** must include:
```
.env
*.db
__pycache__
.venv
```

**config.toml** contains model IDs, ignore patterns, and limits:

```toml
# Model configuration
primary_model = "nvidia/nemotron-3.5-lightning-30b-a3b"
quiz_model = "mistralai/mistral-large-4-1t-a52b"
summarizer_model = "nvidia/nemotron-3.5-lightning-30b-a3b"

# Repository limits
max_file_size = 1048576  # 1 MB
max_line_count = 5000

# Ignore patterns
ignore_patterns = [".git", "node_modules", ".venv", "__pycache__", "build", "dist"]
```

---

## Model Comparison Table

| Task | Model | Notes |
|------|-------|-------|
| Summaries (bulk work) | `nvidia/nemotron-3.5-lightning-30b-a3b` | Fast, good for large-scale processing |
| Quiz writing/grading | `mistralai/mistral-large-4-1t-a52b` | Slower, generates better questions |
| Free-tier note | `llama-3.3-70b-instruct` | Retired (returns HTTP 410) |

**IMPORTANT API NOTES:**
- Reasoning models may return `content = null` with text in `reasoning_content` when `max_tokens` is too small. Use `max_tokens` of 1500 or more, and handle `content` being `None`.
- Always set a request timeout (60 to 120 seconds) and retry with backoff.
- Keep model IDs in `config.toml`, never hardcode in logic.

---

## Phases and Checkpoints

The project is divided into 11 phases, each ending with a **CHECKPOINT** that must pass before moving on. Commit after each checkpoint with message format: `"phase N: <what>"`.

### Phase 0 - Project Setup and First LLM Call
- Create project structure, install openai and pytest
- Confirm NVIDIA_API_KEY is set
- Write and run a 15-line script that sends "say hi" to Nemotron 3.5 Lightning

### Phase 1 - LLM Wrapper with Cache
- llm.py with `ask(prompt, model, max_tokens) -> str`
- Timeout, retry with exponential backoff (3 tries)
- SQLite cache keyed by hash of (model + prompt + max_tokens)

### Phase 2 - The Scanner (Stage 1: Read Everything)
- Walk repo recursively, skip ignored directories/binary files
- Record path, language, size, line count, sha256 for each file
- Incremental rescan unchanged by sha256

### Phase 3 - Structure Extraction
- python_parser.py using ast: classes, functions, methods, lines, docstrings, decorators, imports
- Resolve imports to files inside the repo
- generic_parser.py fallback for other languages

### Phase 4 - File and Symbol Summaries
- Per-file and per-folder summaries using LLM
- Cache by file sha256 so unchanged files are never re-summarised
- Concurrent requests (2-4 at once), stop cleanly on rate limits

### Phase 5 - The Repo Map (Stage 2)
- Build import graph (file to file)
- Summarize each folder bottom-up
- Write MAP.md: repo overview, folder tree, entry points, data flow
- Add "map" CLI command

### Phase 6 - Quiz Generator (Stage 3)
- Question types: multiple choice, where-is-defined, short answer, trace flow, predict output
- **VALIDATE before showing**: JSON parses, file exists in DB, line range exists
- For "where is X defined": X must really appear in that file
- Store accepted questions in questions table

### Phase 7 - Answer Grading
- Multiple choice and "where is X" graded by code, not model
- Short answers graded by model: score 0-2 with explanation
- Always show reference answer and file/line range

### Phase 8 - Progress Tracking
- Save every attempt in attempts table
- Leitner boxes for topic mastery (correct moves up, wrong returns to box 1)
- Quiz picks: 60% due/weak, 30% new, 10% random review

### Phase 9 - The CLI
- Commands: scan, summarize, map, quiz, stats
- Install in editable mode so command works from any folder
- Missing NVIDIA_API_KEY produces helpful message, not a trace

### Phase 10 - Evaluation and Quality
- Build test set: 30 questions about one repo
- Measure each model: validation pass rate, answer accuracy, time per question
- Compare Nemotron 3.5 Lightning, Mistral Large 4, and others
- Record results in README table

### Phase 11 - Stretch Goals
- GDScript parser for Godot projects
- Ask mode: free-form questions by walking the map
- Incremental updates after "git pull"
- Export questions to Anki
- Difficulty levels and learning path

---

## Practice Repos

Develop against these repos, from smallest to largest:

1. **A tiny repo you wrote yourself** (under 20 files) - for fast testing
2. **smolagents** (medium, Python, well structured)
3. **A small open source Godot project** - for Phase 11 GDScript work

Always develop against repo 1, and only run full tools on repo 2 once earlier checkpoints pass.

---

## Risks and How to Handle Them

| Risk | Mitigation |
|------|-----------|
| Slow or overloaded free-tier models | Cache everything, small concurrency, resumable runs |
| Model invents facts about the code | Validate file and line references in code; grade by code when possible; always show source location |
| Huge files or repos | Size limits, chunking, bottom-up summaries |
| Wrong or vague summaries | Measure them (Checkpoint 4), improve prompts, include real code and symbol lists |
| Costs of retired or changed models | Model IDs live in config.toml; list models with `/v1/models` endpoint |
| Leaked API key | Environment variable only, .env in .gitignore, never paste keys in chat or shell commands |

---

## Definition of Done (Version 1.0)

- [ ] scan reads every non-ignored file in a repo
- [ ] map and per-folder summaries exist and are mostly accurate
- [ ] quizzes are generated from real code and validated by code
- [ ] grading works and always shows the source
- [ ] progress persists and drives what you are asked next
- [ ] README has setup steps and a model comparison table
- [ ] tests pass and the work is committed with a clear history

---

## Daily Workflow

1. Open this file, find the current phase
2. Do the phase tasks in small steps, run each one, check the output
3. When all checkpoint boxes are ticked, commit and note the date here
4. If a checkpoint fails, fix it before moving on. Do not stack unverified work.

---

## Progress Log

| Phase | Done on |
|-------|---------|
| Phase 0 | |
| Phase 1 | |
| Phase 2 | |
| Phase 3 | |
| Phase 4 | |
| Phase 5 | |
| Phase 6 | |
| Phase 7 | |
| Phase 8 | |
| Phase 9 | |
| Phase 10 | |

---

## Quick Start

```bash
# From the repo-tutor directory
repo-tutor scan /path/to/code
repo-tutor summarize
repo-tutor map
repo-tutor quiz --count 5
repo-tutor stats
```