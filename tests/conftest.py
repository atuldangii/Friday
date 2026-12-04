"""
Global pytest configuration for FRIDAY AI.
Ensures automated tests always run against an isolated temporary SQLite memory database
so the user's real persisted conversation history in data/friday_memory.db is never wiped.
"""

import pytest


@pytest.fixture(autouse=True)
def isolated_memory_db(tmp_path, monkeypatch):
    import config.constants as consts
    import core.memory as mem_mod

    test_db = tmp_path / "test_friday_memory.db"
    monkeypatch.setattr(consts, "MEMORY_DB_FILE", test_db)
    monkeypatch.setattr(mem_mod, "MEMORY_DB_FILE", test_db)
    mem_mod.MemoryManager._instance = None
    yield test_db
    mem_mod.MemoryManager._instance = None
