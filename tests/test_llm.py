import pytest
import sqlite3
import os
import time
from pathlib import Path

from src.repo_tutor.llm import ask, _cache_key, CACHE_DB


def test_cache_same_prompt_first_slow():
    """First call with a prompt should take seconds (network)."""
    prompt = "cache test prompt alpha " + "x" * 50
    start = time.time()
    ask(prompt, max_tokens=10)
    elapsed = time.time() - start
    assert elapsed > 1, f"First call should take >1s, took {elapsed:.2f}s"


def test_cache_same_prompt_second_fast():
    """Second identical call should be under 50ms (cache)."""
    prompt = "cache test prompt alpha " + "x" * 50
    start = time.time()
    ask(prompt, max_tokens=10)
    elapsed = time.time() - start
    assert elapsed < 0.5, f"Second call should be <0.5s, took {elapsed:.2f}s"


def test_wrong_model_id():
    """Wrong model ID should give readable error, not crash."""
    try:
        ask("test", model="invalid/model-that-does-not-exist")
        pytest.fail("Should have raised ValueError")
    except ValueError as e:
        assert "API key" in str(e) or "retired" in str(e).lower() or "401" in str(e) or "404" in str(e)


def test_cache_db_persists():
    """Cache database should persist entries."""
    prompt = "test cache db persist " + "z" * 50
    key = _cache_key("nvidia/nemotron-3.5-lightning-30b-a3b", prompt, 10)
    # Call ask to populate cache
    ask(prompt, max_tokens=10)
    # Check db directly
    conn = sqlite3.connect(str(CACHE_DB))
    row = conn.execute("SELECT response FROM llm_cache WHERE key = ?", (key,)).fetchone()
    conn.close()
    assert row is not None, "Cache entry should exist in database"
    assert len(row[0]) > 0, "Cache response should not be empty"