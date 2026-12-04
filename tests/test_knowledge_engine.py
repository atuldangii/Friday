"""
Tests for RealWorldKnowledgeEngine and browser-free real-world Q&A in FRIDAY AI.
Verifies offline math, unit conversions, world time, mocked live APIs (weather,
currency, dictionary, Wikipedia, DuckDuckGo), follow-up context resolution,
and that real-world questions NEVER open a web browser.
"""

from unittest.mock import MagicMock, patch
import pytest

from core.assistant import FridayCore
from core.deliberative_engine import DeliberativeReasoningEngine
from core.knowledge_engine import RealWorldKnowledgeEngine
from core.memory import MemoryManager


@pytest.fixture
def ke():
    return RealWorldKnowledgeEngine()


@pytest.fixture
def engine():
    mem = MemoryManager()
    mem.clear_all()
    return DeliberativeReasoningEngine(memory_manager=mem)


# ── Offline Deterministic Intelligence ────────────────────────────────────────

def test_offline_math_percentages_roots_powers(ke):
    a1 = ke.answer("what is 15% of 240", allow_network=False)
    assert a1 is not None and "36" in a1.text

    a2 = ke.answer("what is the square root of 144", allow_network=False)
    assert a2 is not None and "12" in a2.text

    a3 = ke.answer("2 to the power of 10", allow_network=False)
    assert a3 is not None and "1,024" in a3.text

    a4 = ke.answer("what is 25 plus 17", allow_network=False)
    assert a4 is not None and "42" in a4.text


def test_offline_unit_conversions(ke):
    c_to_f = ke.answer("convert 100 celsius to fahrenheit", allow_network=False)
    assert c_to_f is not None and "212" in c_to_f.text

    km_to_mi = ke.answer("convert 10 km to miles", allow_network=False)
    assert km_to_mi is not None and "6.21" in km_to_mi.text

    days_to_hrs = ke.answer("how many hours in 3 days", allow_network=False)
    assert days_to_hrs is not None and "72" in days_to_hrs.text

    gb_to_mb = ke.answer("2 gb in mb", allow_network=False)
    assert gb_to_mb is not None and "2,048" in gb_to_mb.text


def test_offline_world_time(ke):
    ans = ke.answer("what is the current time in Tokyo", allow_network=False)
    assert ans is not None
    assert ans.source == "world_time"
    assert "Tokyo" in ans.text


def test_offline_encyclopedia_broad_vs_specific(ke):
    # Broad topic matches offline encyclopedia immediately
    broad = ke.answer("what is a black hole", allow_network=False)
    assert broad is not None
    assert "event horizon" in broad.text.lower()

    # Specific sub-question should NOT return generic Mars overview offline
    specific = ke.answer("what is the surface temperature of mars", allow_network=False)
    assert specific is None


# ── Live Silent APIs (Mocked HTTP, Zero Browser) ─────────────────────────────

def test_live_weather_lookup(ke):
    geo_resp = MagicMock(status_code=200)
    geo_resp.json.return_value = {
        "results": [{"name": "New Delhi", "country": "India", "latitude": 28.61, "longitude": 77.20}]
    }
    fc_resp = MagicMock(status_code=200)
    fc_resp.json.return_value = {
        "current": {
            "temperature_2m": 26.5,
            "apparent_temperature": 27.0,
            "relative_humidity_2m": 42,
            "weather_code": 0,
            "wind_speed_10m": 10.2,
        }
    }
    with patch("core.knowledge_engine.requests.get", side_effect=[geo_resp, fc_resp]):
        ans = ke.answer("what is the weather in Delhi")
        assert ans is not None
        assert ans.source == "weather"
        assert "26.5°C" in ans.text
        assert "clear skies" in ans.text


def test_live_currency_conversion(ke):
    rate_resp = MagicMock(status_code=200)
    rate_resp.json.return_value = {"rates": {"INR": 84.5}}
    with patch("core.knowledge_engine.requests.get", return_value=rate_resp):
        ans = ke.answer("convert 100 usd to inr")
        assert ans is not None
        assert ans.source == "currency"
        assert "8,450" in ans.text
        assert "INR" in ans.text


def test_live_dictionary_lookup(ke):
    dict_resp = MagicMock(status_code=200)
    dict_resp.json.return_value = [
        {
            "word": "serendipity",
            "meanings": [
                {
                    "partOfSpeech": "noun",
                    "definitions": [{"definition": "The occurrence of finding valuable things by luck."}],
                }
            ],
        }
    ]
    with patch("core.knowledge_engine.requests.get", return_value=dict_resp):
        ans = ke.answer("define serendipity")
        assert ans is not None
        assert ans.source == "dictionary"
        assert "valuable things by luck" in ans.text


def test_live_wikipedia_and_citation_cleaning(ke):
    def fake_get(url, **kwargs):
        resp = MagicMock(status_code=200)
        if "wikipedia.org" in url:
            params = kwargs.get("params") or {}
            if params.get("list") == "search":
                resp.json.return_value = {"query": {"search": []}}
            else:
                resp.json.return_value = {
                    "query": {
                        "pages": {
                            "123": {
                                "index": 1,
                                "title": "Jupiter",
                                "extract": "Jupiter (/ˈdʒuːpɪtər/ listen) is the fifth planet from the Sun [1]. It is a gas giant with a mass more than two and a half times that of all the other planets combined [2].",
                            }
                        }
                    }
                }
        else:
            resp.json.return_value = {}
        return resp

    html_empty = MagicMock(status_code=200, text="")

    with patch("core.knowledge_engine.requests.get", side_effect=fake_get), \
         patch("core.knowledge_engine.requests.post", return_value=html_empty):
        ans = ke.answer("how big is Jupiter")
        assert ans is not None
        assert "[1]" not in ans.text
        assert "listen" not in ans.text
        assert "gas giant" in ans.text


def test_live_ddg_web_snippets_for_specific_price_query(ke):
    def fake_get(url, **kwargs):
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"query": {"pages": {}, "search": []}}
        return resp

    html_resp = MagicMock(
        status_code=200,
        text='<a class="result__snippet">The Maruti Suzuki Fronx price in India starts at Rs. 7.52 Lakh and goes up to Rs. 13.04 Lakh ex-showroom.</a>',
    )

    with patch("core.knowledge_engine.requests.get", side_effect=fake_get), \
         patch("core.knowledge_engine.requests.post", return_value=html_resp):
        ans = ke.answer("what is the on road price of suzuki fronx")
        assert ans is not None
        assert ans.source == "web_knowledge"
        assert "7.52" in ans.text


def test_air_quality_index_current_location_and_typo(ke):
    """'tell me the air quality index of my corrent location' resolves IP location + live AQI."""
    def fake_get(url, **kwargs):
        resp = MagicMock(status_code=200)
        if "ipwho.is" in url:
            resp.json.return_value = {
                "success": True,
                "city": "Gurugram",
                "region": "Haryana",
                "country": "India",
                "latitude": 28.4595,
                "longitude": 77.0266,
            }
        elif "air-quality-api.open-meteo.com" in url:
            resp.json.return_value = {
                "current": {
                    "us_aqi": 168,
                    "european_aqi": 92,
                    "pm2_5": 84.2,
                    "pm10": 142.5,
                }
            }
        else:
            resp.status_code = 404
        return resp

    with patch("core.knowledge_engine.requests.get", side_effect=fake_get):
        ans = ke.answer("tell me the air quality index of my corrent location")
        assert ans is not None
        assert ans.source == "air_quality"
        assert "Gurugram" in ans.text
        assert "168" in ans.text
        assert "Unhealthy" in ans.text
        assert "PM2.5" in ans.text


def test_weather_current_location(ke):
    def fake_get(url, **kwargs):
        resp = MagicMock(status_code=200)
        if "ipwho.is" in url:
            resp.json.return_value = {
                "success": True,
                "city": "Mumbai",
                "region": "Maharashtra",
                "country": "India",
                "latitude": 19.076,
                "longitude": 72.8777,
            }
        elif "api.open-meteo.com" in url:
            resp.json.return_value = {
                "current": {
                    "temperature_2m": 31.2,
                    "apparent_temperature": 34.0,
                    "relative_humidity_2m": 68,
                    "weather_code": 2,
                    "wind_speed_10m": 14.0,
                }
            }
        return resp

    with patch("core.knowledge_engine.requests.get", side_effect=fake_get):
        ans = ke.answer("what is the weather in my current location")
        assert ans is not None
        assert ans.source == "weather"
        assert "Mumbai" in ans.text
        assert "31.2°C" in ans.text


def test_irrelevant_web_and_wiki_results_are_rejected(ke):
    """Off-topic snippets must be rejected instead of answering about something unrelated."""
    def fake_get(url, **kwargs):
        resp = MagicMock(status_code=200)
        if "wikipedia.org" in url:
            resp.json.return_value = {
                "query": {
                    "pages": {
                        "999": {
                            "index": 1,
                            "title": "Banana",
                            "extract": "A banana is an elongated, edible fruit produced by several kinds of large herbaceous flowering plants.",
                        }
                    },
                    "search": [],
                }
            }
        else:
            resp.json.return_value = {}
        return resp

    html_irrelevant = MagicMock(
        status_code=200,
        text='<a class="result__snippet">Please enable cookies and JavaScript to view this privacy policy.</a>',
    )

    with patch("core.knowledge_engine.requests.get", side_effect=fake_get), \
         patch("core.knowledge_engine.requests.post", return_value=html_irrelevant):
        ans = ke.answer("what is quantum chromodynamics coupling constant")
        assert ans is None


def test_clean_speech_text_units():
    from voice.text_to_speech import clean_speech_text

    spoken = clean_speech_text("AQI is 168 with PM2.5 at 84.2 µg/m³ and temperature 26°C.")
    assert "micrograms per cubic meter" in spoken
    assert "degrees Celsius" in spoken


def test_followup_pronoun_resolution(ke):
    history = [
        {"role": "user", "content": "Who is Nikola Tesla?"},
        {"role": "assistant", "content": "Nikola Tesla was an inventor."},
    ]
    resolved, subj = ke._resolve_followup("Tell me more about him", history)
    assert "nikola tesla" in resolved.lower()
    assert "nikola tesla" in subj.lower()


# ── Deliberative Engine & Browser-Free Guarantees ─────────────────────────────

def test_real_world_questions_never_trigger_desktop_or_browser(engine):
    """Questions like 'why is the great wall famous' or 'what did he play in Iron Man' must stay conversational."""
    # Mock live network so offline tests stay deterministic & fast
    with patch.object(engine.knowledge, "_fetch_live_general_knowledge", return_value=None), \
         patch.object(engine.knowledge, "_try_weather", return_value=None), \
         patch.object(engine.knowledge, "_try_currency", return_value=None), \
         patch.object(engine.knowledge, "_try_dictionary", return_value=None):

        # Should NOT falsely match 'great' emotion or 'play' media control or 'open' app
        r1 = engine.deliberate("why is the Great Wall of China famous?")
        assert r1.intent == "conversation"

        r2 = engine.deliberate("what role did Robert Downey Jr play in Iron Man?")
        assert r2.intent == "conversation"

        r3 = engine.deliberate("how do i open task manager?")
        assert r3.intent == "conversation"

        r4 = engine.deliberate("what is hi-fi audio?")
        assert r4.intent == "conversation"
        assert "greetings" not in r4.response_text.lower()

        r5 = engine.deliberate("what is the current time in Tokyo?")
        assert r5.intent == "conversation"
        assert "Tokyo" in r5.response_text


def test_explicit_google_search_still_works(engine):
    res = engine.deliberate("search Google for Python 3.13 release notes")
    assert res.intent == "desktop_action"
    assert "search google for" in res.planned_command.lower()


def test_friday_core_answers_without_opening_browser():
    core = FridayCore()
    core.tts = MagicMock()
    core.browser_ctrl.open_url = MagicMock()
    core.browser_ctrl.search_web = MagicMock()

    with patch.object(
        core.intelligence.knowledge,
        "_fetch_live_general_knowledge",
        return_value=MagicMock(
            text="Tokyo is the capital and most populous city of Japan.",
            source="wikipedia",
            subject="Tokyo",
            thought="Real-World Knowledge Synthesis: Answered directly.",
        ),
    ):
        reply = core.process_command("what is the capital of Japan?")

    assert "Tokyo" in reply
    core.browser_ctrl.open_url.assert_not_called()
    core.browser_ctrl.search_web.assert_not_called()
