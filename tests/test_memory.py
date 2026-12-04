"""
Unit tests for MemoryManager SQLite store.
"""

import pytest
from core.memory import MemoryManager


@pytest.fixture
def memory():
    mem = MemoryManager()
    mem.clear_all()
    return mem


def test_set_and_get_memory(memory):
    memory.set_memory("preferences", "favorite_browser", "chrome")
    val = memory.get_memory("favorite_browser")
    assert val == "chrome"


def test_delete_memory(memory):
    memory.set_memory("facts", "project_dir", "C:/Projects")
    assert memory.get_memory("project_dir") == "C:/Projects"
    memory.delete_memory("project_dir")
    assert memory.get_memory("project_dir") is None


def test_interaction_history(memory):
    memory.log_interaction("open calculator", "Launched calculator successfully.")
    history = memory.get_recent_interactions(limit=5)
    assert len(history) >= 1
    assert history[0]["command"] == "open calculator"


def test_ranked_conversation_search_across_many_turns(memory):
    """Verifies searching earlier conversations finds the exact older topic among many turns."""
    memory.log_turn("user", "tell me the air quality index of Delhi")
    memory.log_turn("assistant", "The current Air Quality Index in Delhi is 175 (Unhealthy).")
    for i in range(6):
        memory.log_turn("user", f"random filler message {i}")
        memory.log_turn("assistant", f"filler response {i}")

    matches = memory.search_conversation_history("what did we talk about air quality")
    assert len(matches) >= 1
    assert any("175" in m["content"] or "air quality" in m["content"].lower() for m in matches)


def test_deliberative_topic_and_earlier_conversation_recall(memory):
    from core.deliberative_engine import DeliberativeReasoningEngine

    memory.log_turn("user", "generate a strong password")
    memory.log_turn("assistant", "Here is a secure 16-character random password: X9#kL2!pQ7@mZ1$w")
    memory.log_turn("user", "what is the capital of Japan")
    memory.log_turn("assistant", "Tokyo is the capital of Japan.")

    engine = DeliberativeReasoningEngine(memory_manager=memory)

    r_topic = engine.deliberate("what was the password you generated?")
    assert "X9#kL2!pQ7@mZ1$w" in r_topic.response_text

    r_japan = engine.deliberate("what did we talk about Japan?")
    assert "Tokyo" in r_japan.response_text

    r_recap = engine.deliberate("what did we talk about earlier?")
    assert "Japan" in r_recap.response_text or "password" in r_recap.response_text

    r_mem = engine.deliberate("do you remember our earlier conversation?")
    assert "Tokyo" in r_mem.response_text or "password" in r_mem.response_text


def test_implicit_personal_fact_capture_and_recall(memory):
    from core.deliberative_engine import DeliberativeReasoningEngine

    engine = DeliberativeReasoningEngine(memory_manager=memory)

    r1 = engine.deliberate("I live in Pune")
    assert r1.intent == "memory_store"
    r1_q = engine.deliberate("Where do I live?")
    assert r1_q.intent == "memory_recall"
    assert "pune" in r1_q.response_text.lower()

    r2 = engine.deliberate("I am working on an autonomous drone")
    assert r2.intent == "memory_store"
    r2_q = engine.deliberate("What am I working on?")
    assert r2_q.intent == "memory_recall"
    assert "autonomous drone" in r2_q.response_text.lower()
