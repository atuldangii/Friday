"""
Tests for FRIDAY's signature ambient intelligence features:
1. Executive Workstation & Environmental Briefing (CPU/RAM/Disk/Battery + Weather/AQI)
2. Live Clipboard Intelligence (readback, math, dictionary, error trace summary)
3. Non-Blocking Background Reminders & Timers
"""

import time
from unittest.mock import MagicMock, patch
import pytest

from core.ambient_intelligence import (
    ClipboardIntelligenceService,
    ReminderManager,
    WorkstationBriefingService,
)
from core.assistant import FridayCore
from core.deliberative_engine import DeliberativeReasoningEngine
from core.knowledge_engine import KnowledgeAnswer, RealWorldKnowledgeEngine
from core.memory import MemoryManager


def test_workstation_briefing_combines_telemetry_and_environment():
    ke = RealWorldKnowledgeEngine()
    ke._try_weather = MagicMock(
        return_value=KnowledgeAnswer(text="Currently in Gurugram, it is 24°C with clear skies.", source="weather")
    )
    ke._try_air_quality = MagicMock(
        return_value=KnowledgeAnswer(text="The current Air Quality Index in Gurugram is 120 (Moderate).", source="air_quality")
    )

    svc = WorkstationBriefingService(ke)
    brief = svc.generate_briefing(user_name="Boss", include_environment=True, active_reminders_count=2)

    assert "Boss" in brief
    assert "24°C" in brief
    assert "Air Quality Index" in brief
    assert "CPU is at" in brief
    assert "RAM at" in brief
    assert "2 active reminders" in brief


def test_clipboard_intelligence_modes():
    ke = RealWorldKnowledgeEngine()
    clip = ClipboardIntelligenceService(ke)

    # 1. Readback
    with patch.object(ClipboardIntelligenceService, "read_clipboard", return_value="Hello Stark"):
        res = clip.analyze_clipboard("what did i copy")
        assert "Hello Stark" in res

    # 2. Math on clipboard
    with patch.object(ClipboardIntelligenceService, "read_clipboard", return_value="250 * 4"):
        res = clip.analyze_clipboard("explain what i copied")
        assert "1,000" in res

    # 3. Traceback summary
    trace = "Traceback (most recent call last):\n  File 'app.py', line 10\nValueError: invalid literal"
    with patch.object(ClipboardIntelligenceService, "read_clipboard", return_value=trace):
        res = clip.analyze_clipboard("summarize my clipboard")
        assert "ValueError" in res


def test_reminder_manager_schedule_list_fire_and_cancel():
    fired = []
    mgr = ReminderManager(on_fire=lambda msg: fired.append(msg))

    # Schedule fast timer
    scheduled = mgr.schedule_from_text("remind me in 0.05 seconds to stretch")
    assert scheduled is not None
    rid, delay_str, msg = scheduled
    assert msg == "stretch"
    assert len(mgr.list_active()) == 1

    time.sleep(0.2)
    assert fired == ["stretch"]
    assert len(mgr.list_active()) == 0

    # Schedule longer timer and cancel
    mgr.schedule_from_text("set a timer for 10 minutes for tea")
    assert len(mgr.list_active()) == 1
    assert mgr.cancel_all() == 1
    assert len(mgr.list_active()) == 0


def test_deliberative_engine_handles_briefing_clipboard_and_reminders():
    mem = MemoryManager()
    mem.clear_all()
    engine = DeliberativeReasoningEngine(memory_manager=mem)

    with patch.object(engine.briefing, "generate_briefing", return_value="Morning briefing ready."):
        r_brief = engine.deliberate("give me a morning briefing")
        assert r_brief.intent == "conversation"
        assert "Morning briefing ready" in r_brief.response_text

    with patch.object(ClipboardIntelligenceService, "read_clipboard", return_value="45 + 55"):
        r_clip = engine.deliberate("calculate what is on my clipboard")
        assert r_clip.intent == "conversation"
        assert "100" in r_clip.response_text

    r_rem = engine.deliberate("remind me in 5 minutes to call Alex")
    assert r_rem.intent == "conversation"
    assert "5 minutes" in r_rem.response_text
    assert "call alex" in r_rem.response_text.lower()
    engine.reminders.cancel_all()


def test_friday_core_reminder_callback_speaks_and_notifies():
    core = FridayCore()
    core.tts = MagicMock()
    chat_events = []
    core.on_chat_message = lambda s, m: chat_events.append((s, m))

    core._on_reminder_fired("join standup")
    assert chat_events == [("FRIDAY", "⏰ Reminder: join standup")]
    core.tts.speak.assert_called_once()


def test_personalized_advisor_suggestions_and_environment():
    from core.ambient_intelligence import PersonalizedAdvisorService

    mem = MemoryManager()
    mem.clear_all()
    mem.store_fact("home city", "Delhi")
    mem.store_fact("occupation", "AI Engineer")
    mem.store_fact("current project", "FRIDAY Assistant")
    mem.store_fact("favorite movie genre", "sci-fi")
    mem.log_turn("user", "I love space and artificial intelligence")

    ke = RealWorldKnowledgeEngine()
    ke._try_weather = MagicMock(
        return_value=KnowledgeAnswer(text="Currently in Delhi, it is 22°C with clear skies.", source="weather")
    )
    ke._try_air_quality = MagicMock(
        return_value=KnowledgeAnswer(text="The current Air Quality Index in Delhi is 185 (Unhealthy).", source="air_quality")
    )

    engine = DeliberativeReasoningEngine(memory_manager=mem)
    engine.knowledge = ke
    engine.advisor.knowledge = ke

    # 1. Outdoor advice considers live AQI
    r_out = engine.deliberate("should I go for a walk outside?")
    assert r_out.intent == "conversation"
    assert "unhealthy" in r_out.response_text.lower() or "indoors" in r_out.response_text.lower()

    # 2. Movie suggestion tailored to sci-fi/AI and never triggers 'sad' empathy
    r_mov = engine.deliberate("suggest a movie according to me")
    assert r_mov.intent == "conversation"
    assert any(m in r_mov.response_text for m in ("Interstellar", "Ex Machina", "The Martian"))

    # 3. Learning / coding idea considers project & occupation
    r_proj = engine.deliberate("suggest a coding project for me")
    assert "FRIDAY Assistant" in r_proj.response_text

    # 4. General 'according to me' suggestion uses stored profile
    r_gen = engine.deliberate("give me a suggestion according to me")
    assert "Delhi" in r_gen.response_text or "FRIDAY Assistant" in r_gen.response_text

    # 5. 'suggest a sad movie' does not falsely trigger sad empathy
    r_sad = engine.deliberate("suggest a good sad movie")
    assert "deep breath" not in r_sad.response_text.lower()
