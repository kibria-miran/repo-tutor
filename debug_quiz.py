import sys
sys.path.insert(0, '/home/kibria/repo-tutor/src')

from pathlib import Path
from src.repo_tutor.python_parser import parse_file as parse_python_file
from src.repo_tutor.summarizer import summarize_file
from src.repo_tutor.llm import ask
import json
import random

filepath = Path('/home/kibria/repo-tutor/test_repo/src/greet.py')
repo_path = Path('/home/kibria/repo-tutor/test_repo')
model = 'nvidia/nemotron-3.5-lightning-30b-a3b'
max_tokens = 1500

# Parse the file to get symbols
parsed = parse_python_file(filepath, repo_path)
print(f'Parsed: {parsed}')

symbols = parsed.get('symbols', []) if parsed else []
print(f'Symbols: {symbols}')

if not symbols:
    print('No symbols')
    sys.exit(1)

symbol = random.choice(symbols)
symbol_name = symbol.get('name', 'unknown')
symbol_kind = symbol.get('kind', 'function')
start_line = symbol.get('start_line', 1)
end_line = symbol.get('end_line', start_line)

print(f'Symbol: {symbol_name} ({symbol_kind}, lines {start_line}-{end_line})')

summary_result = summarize_file(filepath, repo_path, model, max_tokens)
print(f'Summary success: {summary_result["success"]}')
summary = summary_result.get('summary', '')

question_types = [
    'multiple_choice',
    'where_is_defined',
    'short_answer',
    'trace_flow',
    'predict_output',
]
question_type = random.choice(question_types)
print(f'Question type: {question_type}')

if question_type == 'multiple_choice':
    prompt = f"""Generate a multiple choice question about this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a multiple choice question about what this {symbol_kind} does.
Provide 4 options (A, B, C, D) where one is correct and three are distractors.
Format as JSON with keys: "question", "answer", "options", "explanation", "file", "start_line", "end_line".
The "answer" must match one of the options exactly."""

    print('Sending multiple_choice prompt')
    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        print(f'Response: {response[:300] if response else "None"}')
        if response:
            question_data = json.loads(response)
            print(f'Parsed: {json.dumps(question_data, indent=2)[:300]}')
    except Exception as e:
        print(f'Error: {e}')

elif question_type == 'where_is_defined':
    prompt = f"""Generate a "where is X defined?" question about code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a "where is {symbol_name} defined?" question.
The answer should be a file path (relative to repo root).
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The "answer" must be a valid file path from the repo."""

    print('Sending where_is_defined prompt')
    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        print(f'Response: {response[:300] if response else "None"}')
        if response:
            question_data = json.loads(response)
            print(f'Parsed: {json.dumps(question_data, indent=2)[:300]}')
    except Exception as e:
        print(f'Error: {e}')

elif question_type == 'short_answer':
    prompt = f"""Generate a short answer question about this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a short answer question about what this {symbol_kind} does or what happens when called.
Keep the answer concise (1-2 sentences).
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The answer should be a brief description."""

    print('Sending short_answer prompt')
    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        print(f'Response: {response[:300] if response else "None"}')
        if response:
            question_data = json.loads(response)
            print(f'Parsed: {json.dumps(question_data, indent=2)[:300]}')
    except Exception as e:
        print(f'Error: {e}')

elif question_type == 'trace_flow':
    prompt = f"""Generate a trace the flow question about this code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

Generate a "trace the flow" question: "Which files are touched when {symbol_name} is called?"
The answer should list file paths that are affected.
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The answer should be a comma-separated list of file paths."""

    print('Sending trace_flow prompt')
    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        print(f'Response: {response[:300] if response else "None"}')
        if response:
            question_data = json.loads(response)
            print(f'Parsed: {json.dumps(question_data, indent=2)[:300]}')
    except Exception as e:
        print(f'Error: {e}')

else:  # predict_output
    prompt = f"""Generate a predict the output question from this Python code.

REPO CONTEXT:
{summary}

SYMBOL: {symbol_kind} {symbol_name} (lines {start_line}-{end_line})

The code for lines {start_line}-{end_line} is:

print("Hello!")

Generate a question predicting the output when this function is called.
Format as JSON with keys: "question", "answer", "explanation", "file", "start_line", "end_line".
The answer should describe the expected output."""

    print('Sending predict_output prompt')
    try:
        response = ask(prompt, model=model, max_tokens=max_tokens)
        print(f'Response: {response[:300] if response else "None"}')
        if response:
            question_data = json.loads(response)
            print(f'Parsed: {json.dumps(question_data, indent=2)[:300]}')
    except Exception as e:
        print(f'Error: {e}')