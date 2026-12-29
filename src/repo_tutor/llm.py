import hashlib
import sqlite3
import time
import logging
import os
from pathlib import Path

import openai

logger = logging.getLogger(__name__)

CACHE_DB = Path(os.environ.get("REPO_TUTOR_DB", Path.cwd() / "repo_tutor.db"))


def _get_db():
    conn = sqlite3.connect(str(CACHE_DB))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS llm_cache (key TEXT PRIMARY KEY, response TEXT, created_at REAL)"
    )
    conn.commit()
    return conn


def _cache_key(model: str, prompt: str, max_tokens: int) -> str:
    data = f"{model}|{prompt}|{max_tokens}"
    return hashlib.sha256(data.encode()).hexdigest()


def _make_client():
    """Create an OpenAI client configured for NVIDIA API."""
    api_key = os.environ.get("NVIDIA_API_KEY", "")
    return openai.OpenAI(base_url="https://integrate.api.nvidia.com/v1", api_key=api_key)


def ask(
    prompt: str,
    model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
    max_tokens: int = 500,
) -> str:
    """Ask the LLM with caching, timeout, retry, and error handling.

    Args:
        prompt: The prompt to send to the LLM.
        model: The model ID to use (defaults to Nemotron 3.5 Lightning).
        max_tokens: Maximum tokens in the response.

    Returns:
        The model's response text.

    Raises:
        ValueError: If the model ID is invalid or the API call fails after retries.
    """
    cache = _get_db()
    key = _cache_key(model, prompt, max_tokens)

    # Check cache first
    row = cache.execute("SELECT response FROM llm_cache WHERE key = ?", (key,)).fetchone()
    if row:
        logger.info("Cache hit for prompt")
        return row[0]

    # Retry with exponential backoff
    last_error = None
    client = _make_client()
    for attempt in range(3):
        try:
            start = time.time()
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                timeout=60,
            )
            elapsed = time.time() - start

            # Handle content = None
            content = response.choices[0].message.content
            if content is None:
                reasoning = getattr(response.choices[0].message, "reasoning_content", None)
                if reasoning is not None:
                    content = reasoning
                else:
                    raise ValueError("Model returned null content with no reasoning_content")

            cache.execute(
                "INSERT OR REPLACE INTO llm_cache (key, response, created_at) VALUES (?, ?, ?)",
                (key, content, time.time()),
            )
            cache.commit()

            logger.info(f"LLM call took {elapsed:.2f}s")
            return content

        except openai.AuthenticationError as e:
            last_error = e
            raise ValueError(
                "Invalid NVIDIA API key (401). Check NVIDIA_API_KEY environment variable."
            ) from e
        except openai.RateLimitError as e:
            last_error = e
            if attempt < 2:
                wait = 2 ** attempt
                time.sleep(wait)
                continue
            raise ValueError(f"Rate limit exceeded after 3 retries: {e}") from e
        except openai.APIStatusError as e:
            last_error = e
            status_code = e.status_code
            if status_code == 410:
                raise ValueError(f"Model {model} is retired (410). Choose a different model.") from e
            if status_code == 429:
                if attempt < 2:
                    wait = 2 ** attempt
                    time.sleep(wait)
                    continue
                raise ValueError(f"Rate limit exceeded after 3 retries: {e}") from e
            if status_code == 401:
                raise ValueError("Invalid NVIDIA API key (401).") from e
            wait = 2 ** attempt
            time.sleep(wait)
            continue
        except openai.APIConnectionError as e:
            last_error = e
            wait = 2 ** attempt
            time.sleep(wait)
            continue
        except openai.Timeout as e:
            last_error = e
            wait = 2 ** attempt
            time.sleep(wait)
            continue

    raise ValueError(f"LLM call failed after 3 retries: {last_error}")