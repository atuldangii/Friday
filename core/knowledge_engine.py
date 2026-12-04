"""
Real-World Knowledge & Reasoning Engine for FRIDAY AI.
Provides comprehensive, self-contained real-world knowledge without ever opening a web browser.

Capabilities:
1. Offline Deterministic Intelligence (0ms, no internet required):
   - Safe natural-language math, percentages, roots, powers
   - Unit & measurement conversions (length, mass, temp, volume, data, time, speed)
   - World time / timezone lookups for major cities & countries
   - Expanded built-in offline encyclopedia
2. Live Silent Background Knowledge (zero browser windows):
   - Live Weather & Forecasts (Open-Meteo API)
   - Dictionary Definitions (DictionaryAPI)
   - Live Currency Exchange Rates (Open Exchange Rates API)
   - Wikipedia Search & Intro Extracts (MediaWiki API)
   - DuckDuckGo Instant Answer API + Silent Web Snippet Synthesis
3. Multi-Turn Follow-up Resolution & TTL Response Caching
"""

from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import logging
import math
import operator
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse

import requests

logger = logging.getLogger("Friday.Knowledge")


@dataclass
class KnowledgeAnswer:
    """Structured answer returned by RealWorldKnowledgeEngine."""

    text: str
    source: str
    subject: str = ""
    thought: str = ""


# ── Safe Math Evaluator ──────────────────────────────────────────────────────

_MATH_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_MATH_FUNCS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "abs": abs,
    "round": round,
    "factorial": math.factorial,
    "pi": math.pi,
    "e": math.e,
}


def _safe_eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _MATH_OPS:
        left = _safe_eval_ast(node.left)
        right = _safe_eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponent too large")
        return _MATH_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _MATH_OPS:
        return _MATH_OPS[type(node.op)](_safe_eval_ast(node.operand))
    if isinstance(node, ast.Name) and node.id in _MATH_FUNCS:
        val = _MATH_FUNCS[node.id]
        if isinstance(val, (int, float)):
            return val
        raise ValueError("Function must be called")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _MATH_FUNCS:
        fn = _MATH_FUNCS[node.func.id]
        if callable(fn):
            args = [_safe_eval_ast(a) for a in node.args]
            return fn(*args)
    raise ValueError("Unsupported math expression")


def _format_number(val: float) -> str:
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int) or (isinstance(val, float) and val.is_integer()):
        return f"{int(val):,}"
    rounded = round(val, 4)
    if rounded == int(rounded):
        return f"{int(rounded):,}"
    return f"{rounded:,.4f}".rstrip("0").rstrip(".")


# ── Unit Conversion Tables ───────────────────────────────────────────────────

# Each entry maps alias -> (category, factor_to_base)
_UNIT_MAP: Dict[str, Tuple[str, float]] = {
    # Length (base: meter)
    "mm": ("length", 0.001),
    "millimeter": ("length", 0.001),
    "millimeters": ("length", 0.001),
    "cm": ("length", 0.01),
    "centimeter": ("length", 0.01),
    "centimeters": ("length", 0.01),
    "m": ("length", 1.0),
    "meter": ("length", 1.0),
    "meters": ("length", 1.0),
    "metre": ("length", 1.0),
    "metres": ("length", 1.0),
    "km": ("length", 1000.0),
    "kilometer": ("length", 1000.0),
    "kilometers": ("length", 1000.0),
    "kilometre": ("length", 1000.0),
    "kilometres": ("length", 1000.0),
    "in": ("length", 0.0254),
    "inch": ("length", 0.0254),
    "inches": ("length", 0.0254),
    "ft": ("length", 0.3048),
    "foot": ("length", 0.3048),
    "feet": ("length", 0.3048),
    "yd": ("length", 0.9144),
    "yard": ("length", 0.9144),
    "yards": ("length", 0.9144),
    "mi": ("length", 1609.344),
    "mile": ("length", 1609.344),
    "miles": ("length", 1609.344),
    # Mass (base: kilogram)
    "mg": ("mass", 1e-6),
    "milligram": ("mass", 1e-6),
    "milligrams": ("mass", 1e-6),
    "g": ("mass", 0.001),
    "gram": ("mass", 0.001),
    "grams": ("mass", 0.001),
    "kg": ("mass", 1.0),
    "kilogram": ("mass", 1.0),
    "kilograms": ("mass", 1.0),
    "kilo": ("mass", 1.0),
    "kilos": ("mass", 1.0),
    "oz": ("mass", 0.028349523125),
    "ounce": ("mass", 0.028349523125),
    "ounces": ("mass", 0.028349523125),
    "lb": ("mass", 0.45359237),
    "lbs": ("mass", 0.45359237),
    "pound": ("mass", 0.45359237),
    "pounds": ("mass", 0.45359237),
    "ton": ("mass", 907.18474),
    "tons": ("mass", 907.18474),
    "tonne": ("mass", 1000.0),
    "tonnes": ("mass", 1000.0),
    # Volume (base: liter)
    "ml": ("volume", 0.001),
    "milliliter": ("volume", 0.001),
    "milliliters": ("volume", 0.001),
    "l": ("volume", 1.0),
    "liter": ("volume", 1.0),
    "liters": ("volume", 1.0),
    "litre": ("volume", 1.0),
    "litres": ("volume", 1.0),
    "gal": ("volume", 3.785411784),
    "gallon": ("volume", 3.785411784),
    "gallons": ("volume", 3.785411784),
    # Data (base: byte, binary 1024)
    "byte": ("data", 1.0),
    "bytes": ("data", 1.0),
    "kb": ("data", 1024.0),
    "kilobyte": ("data", 1024.0),
    "kilobytes": ("data", 1024.0),
    "mb": ("data", 1024.0 ** 2),
    "megabyte": ("data", 1024.0 ** 2),
    "megabytes": ("data", 1024.0 ** 2),
    "gb": ("data", 1024.0 ** 3),
    "gigabyte": ("data", 1024.0 ** 3),
    "gigabytes": ("data", 1024.0 ** 3),
    "tb": ("data", 1024.0 ** 4),
    "terabyte": ("data", 1024.0 ** 4),
    "terabytes": ("data", 1024.0 ** 4),
    # Time (base: second)
    "sec": ("time", 1.0),
    "second": ("time", 1.0),
    "seconds": ("time", 1.0),
    "min": ("time", 60.0),
    "minute": ("time", 60.0),
    "minutes": ("time", 60.0),
    "hr": ("time", 3600.0),
    "hrs": ("time", 3600.0),
    "hour": ("time", 3600.0),
    "hours": ("time", 3600.0),
    "day": ("time", 86400.0),
    "days": ("time", 86400.0),
    "week": ("time", 604800.0),
    "weeks": ("time", 604800.0),
    "month": ("time", 2592000.0),
    "months": ("time", 2592000.0),
    "year": ("time", 31536000.0),
    "years": ("time", 31536000.0),
    # Speed (base: m/s)
    "m/s": ("speed", 1.0),
    "mps": ("speed", 1.0),
    "km/h": ("speed", 1.0 / 3.6),
    "kmh": ("speed", 1.0 / 3.6),
    "kph": ("speed", 1.0 / 3.6),
    "mph": ("speed", 0.44704),
    "knot": ("speed", 0.514444),
    "knots": ("speed", 0.514444),
    # Temperature (special)
    "c": ("temp", 1.0),
    "celsius": ("temp", 1.0),
    "centigrade": ("temp", 1.0),
    "f": ("temp", 1.0),
    "fahrenheit": ("temp", 1.0),
    "k": ("temp", 1.0),
    "kelvin": ("temp", 1.0),
}

# ── Currency Map ─────────────────────────────────────────────────────────────

_CURRENCY_MAP: Dict[str, str] = {
    "usd": "USD", "dollar": "USD", "dollars": "USD", "us dollar": "USD", "us dollars": "USD", "$": "USD",
    "inr": "INR", "rupee": "INR", "rupees": "INR", "indian rupee": "INR", "indian rupees": "INR", "rs": "INR", "₹": "INR",
    "eur": "EUR", "euro": "EUR", "euros": "EUR", "€": "EUR",
    "gbp": "GBP", "pound": "GBP", "pounds": "GBP", "british pound": "GBP", "£": "GBP",
    "jpy": "JPY", "yen": "JPY", "japanese yen": "JPY", "¥": "JPY",
    "cny": "CNY", "yuan": "CNY", "rmb": "CNY",
    "aed": "AED", "dirham": "AED", "dirhams": "AED",
    "cad": "CAD", "canadian dollar": "CAD", "canadian dollars": "CAD",
    "aud": "AUD", "australian dollar": "AUD", "australian dollars": "AUD",
    "sgd": "SGD", "singapore dollar": "SGD",
    "chf": "CHF", "swiss franc": "CHF",
    "krw": "KRW", "won": "KRW",
    "sar": "SAR", "riyal": "SAR",
    "rub": "RUB", "ruble": "RUB", "rubles": "RUB",
    "brl": "BRL", "real": "BRL",
    "mxn": "MXN", "peso": "MXN",
    "zar": "ZAR", "rand": "ZAR",
}

# ── World City / Timezone Offsets (Offline Fallback) ─────────────────────────

_CITY_UTC_OFFSETS: Dict[str, Tuple[str, float]] = {
    "utc": ("UTC", 0.0),
    "gmt": ("GMT", 0.0),
    "london": ("London", 0.0),
    "uk": ("London", 0.0),
    "united kingdom": ("London", 0.0),
    "paris": ("Paris", 1.0),
    "berlin": ("Berlin", 1.0),
    "rome": ("Rome", 1.0),
    "madrid": ("Madrid", 1.0),
    "amsterdam": ("Amsterdam", 1.0),
    "zurich": ("Zurich", 1.0),
    "cairo": ("Cairo", 2.0),
    "athens": ("Athens", 2.0),
    "istanbul": ("Istanbul", 3.0),
    "moscow": ("Moscow", 3.0),
    "riyadh": ("Riyadh", 3.0),
    "dubai": ("Dubai", 4.0),
    "abu dhabi": ("Abu Dhabi", 4.0),
    "uae": ("Dubai", 4.0),
    "karachi": ("Karachi", 5.0),
    "islamabad": ("Islamabad", 5.0),
    "india": ("India (IST)", 5.5),
    "ist": ("India (IST)", 5.5),
    "delhi": ("New Delhi", 5.5),
    "new delhi": ("New Delhi", 5.5),
    "mumbai": ("Mumbai", 5.5),
    "bangalore": ("Bengaluru", 5.5),
    "bengaluru": ("Bengaluru", 5.5),
    "chennai": ("Chennai", 5.5),
    "kolkata": ("Kolkata", 5.5),
    "hyderabad": ("Hyderabad", 5.5),
    "kathmandu": ("Kathmandu", 5.75),
    "dhaka": ("Dhaka", 6.0),
    "bangkok": ("Bangkok", 7.0),
    "jakarta": ("Jakarta", 7.0),
    "singapore": ("Singapore", 8.0),
    "beijing": ("Beijing", 8.0),
    "shanghai": ("Shanghai", 8.0),
    "hong kong": ("Hong Kong", 8.0),
    "taipei": ("Taipei", 8.0),
    "perth": ("Perth", 8.0),
    "tokyo": ("Tokyo", 9.0),
    "japan": ("Tokyo", 9.0),
    "seoul": ("Seoul", 9.0),
    "south korea": ("Seoul", 9.0),
    "sydney": ("Sydney", 10.0),
    "melbourne": ("Melbourne", 10.0),
    "auckland": ("Auckland", 12.0),
    "new york": ("New York", -5.0),
    "nyc": ("New York", -5.0),
    "est": ("US Eastern (EST)", -5.0),
    "washington": ("Washington D.C.", -5.0),
    "toronto": ("Toronto", -5.0),
    "boston": ("Boston", -5.0),
    "miami": ("Miami", -5.0),
    "chicago": ("Chicago", -6.0),
    "cst": ("US Central (CST)", -6.0),
    "mexico city": ("Mexico City", -6.0),
    "denver": ("Denver", -7.0),
    "los angeles": ("Los Angeles", -8.0),
    "san francisco": ("San Francisco", -8.0),
    "seattle": ("Seattle", -8.0),
    "pst": ("US Pacific (PST)", -8.0),
    "vancouver": ("Vancouver", -8.0),
    "sao paulo": ("São Paulo", -3.0),
    "buenos aires": ("Buenos Aires", -3.0),
}

# ── WMO Weather Code Descriptions ────────────────────────────────────────────

_WMO_WEATHER_CODES: Dict[int, str] = {
    0: "clear skies",
    1: "mainly clear skies",
    2: "partly cloudy skies",
    3: "overcast skies",
    45: "foggy conditions",
    48: "freezing fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    61: "light rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "moderate snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "a thunderstorm",
    96: "a thunderstorm with slight hail",
    99: "a thunderstorm with heavy hail",
}

# ── Built-in Offline Encyclopedia ────────────────────────────────────────────

_OFFLINE_ENCYCLOPEDIA: Dict[str, str] = {
    "ai": "Artificial Intelligence is the simulation of human intelligence by computer systems, encompassing learning, reasoning, perception, and decision-making.",
    "artificial intelligence": "Artificial Intelligence is the field of computer science dedicated to creating systems capable of performing tasks that typically require human intelligence, such as language understanding, reasoning, and visual perception.",
    "machine learning": "Machine learning is a subset of artificial intelligence where algorithms learn patterns directly from data and improve their predictions without being explicitly programmed for every rule.",
    "deep learning": "Deep learning is a branch of machine learning that uses multi-layered artificial neural networks to model complex patterns in images, audio, and natural language.",
    "neural network": "An artificial neural network is a computing model inspired by biological brains, composed of interconnected layers of nodes that transform inputs into learned representations.",
    "large language model": "A large language model is a deep learning system trained on massive text corpora to understand context, reason over instructions, and generate coherent human-like language.",
    "llm": "An LLM, or Large Language Model, is a transformer-based neural network trained on vast text datasets to perform language comprehension, reasoning, and generation.",
    "quantum computing": "Quantum computing harnesses quantum mechanical phenomena such as superposition and entanglement to perform computations that can solve certain complex problems exponentially faster than classical computers.",
    "quantum mechanics": "Quantum mechanics is the branch of physics describing the behavior of matter and energy at atomic and subatomic scales, where particles exhibit both wave-like and particle-like properties.",
    "relativity": "Albert Einstein's theory of relativity comprises special and general relativity, explaining how space, time, and gravity are interwoven and how massive objects curve spacetime.",
    "gravity": "Gravity is the fundamental force of attraction between objects with mass or energy, governing planetary orbits, tides, and the large-scale structure of the universe.",
    "black hole": "A black hole is a region of spacetime where gravity is so intense that nothing—not even light—can escape once it crosses the event horizon.",
    "big bang": "The Big Bang theory is the prevailing cosmological model explaining that the universe expanded from an extremely hot, dense initial state roughly 13.8 billion years ago.",
    "speed of light": "The speed of light in a vacuum is exactly 299,792,458 meters per second—approximately 300,000 kilometers per second or 186,282 miles per second.",
    "photosynthesis": "Photosynthesis is the biological process in which plants, algae, and certain bacteria use sunlight, water, and carbon dioxide to produce glucose and release oxygen.",
    "dna": "DNA, or deoxyribonucleic acid, is the double-helix molecule that carries the genetic instructions for the growth, development, functioning, and reproduction of all known living organisms.",
    "evolution": "Evolution is the change in the heritable characteristics of biological populations over successive generations, driven primarily by natural selection, mutation, and genetic drift.",
    "atom": "An atom is the basic unit of a chemical element, consisting of a dense nucleus of protons and neutrons surrounded by a cloud of electrons.",
    "thermodynamics": "Thermodynamics is the branch of physics dealing with heat, work, temperature, and energy, governed by four fundamental laws including the conservation of energy and increasing entropy.",
    "python": "Python is a high-level, interpreted programming language prized for its clean readability, rapid development speed, and dominant ecosystem in AI, automation, and web engineering.",
    "javascript": "JavaScript is the core programming language of the web, enabling interactive web applications in browsers and server-side development through runtimes like Node.js.",
    "internet": "The internet is a global network of interconnected computer networks communicating via standardized TCP/IP protocols to exchange information worldwide.",
    "cloud computing": "Cloud computing is the on-demand delivery of computing resources—servers, storage, databases, networking, and AI—over the internet with pay-as-you-go scaling.",
    "blockchain": "A blockchain is a distributed, append-only digital ledger that records transactions across many computers using cryptographic hashes so past records cannot be altered retroactively.",
    "cybersecurity": "Cybersecurity is the practice of protecting computer systems, networks, and data from unauthorized access, disruption, or theft.",
    "cpu": "A Central Processing Unit, or CPU, is the primary processor in a computer that fetches, decodes, and executes instructions from software programs.",
    "gpu": "A Graphics Processing Unit, or GPU, is a specialized processor built for massively parallel math operations, essential for 3D rendering and modern AI training and inference.",
    "ram": "Random Access Memory, or RAM, is high-speed volatile memory that holds active programs and data currently in use by the CPU.",
    "api": "An Application Programming Interface, or API, is a defined set of protocols and contracts that allows different software applications to communicate cleanly.",
    "operating system": "An operating system is core system software that manages computer hardware, memory, processes, and files while providing services and interfaces for user applications.",
    "solar system": "Our Solar System consists of the Sun and all objects bound to it by gravity, including eight planets—Mercury, Venus, Earth, Mars, Jupiter, Saturn, Uranus, and Neptune.",
    "sun": "The Sun is a G-type main-sequence star at the center of our Solar System, generating energy through nuclear fusion of hydrogen into helium in its core.",
    "moon": "The Moon is Earth's only natural satellite, orbiting at an average distance of 384,400 kilometers and driving Earth's ocean tides.",
    "earth": "Earth is the third planet from the Sun and the only known astronomical object harboring liquid surface oceans and life.",
    "mars": "Mars is the fourth planet from the Sun, known as the Red Planet due to iron oxide on its surface, and has two small moons, Phobos and Deimos.",
    "jupiter": "Jupiter is the fifth planet from the Sun and the largest in our Solar System, a gas giant famous for its Great Red Spot storm.",
    "milky way": "The Milky Way is the barred spiral galaxy containing our Solar System, holding an estimated 100 to 400 billion stars.",
    "nikola tesla": "Nikola Tesla was a Serbian-American inventor and electrical engineer best known for designing the modern alternating current electricity supply system and the Tesla coil.",
    "albert einstein": "Albert Einstein was a German-born theoretical physicist who developed the theory of relativity and made foundational contributions to quantum mechanics.",
    "isaac newton": "Sir Isaac Newton was an English mathematician and physicist who formulated the laws of motion, universal gravitation, and co-invented calculus.",
    "marie curie": "Marie Curie was a pioneering physicist and chemist who conducted groundbreaking research on radioactivity and became the first person to win two Nobel Prizes.",
    "alan turing": "Alan Turing was a British mathematician and logician widely regarded as the father of theoretical computer science and artificial intelligence.",
    "stephen hawking": "Stephen Hawking was an English theoretical physicist and cosmologist renowned for his work on black hole radiation and his bestselling book A Brief History of Time.",
    "leonardo da vinci": "Leonardo da Vinci was an Italian Renaissance polymath celebrated as a master painter, engineer, anatomist, and inventor.",
    "taj mahal": "The Taj Mahal is an ivory-white marble mausoleum in Agra, India, commissioned in 1632 by Mughal emperor Shah Jahan and recognized as a UNESCO World Heritage Site.",
    "eiffel tower": "The Eiffel Tower is a 330-meter wrought-iron lattice tower on the Champ de Mars in Paris, built by Gustave Eiffel for the 1889 World's Fair.",
    "great wall of china": "The Great Wall of China is a historic series of fortifications stretching over 21,000 kilometers across northern China, built across multiple dynasties to protect imperial borders.",
}


class RealWorldKnowledgeEngine:
    """
    Self-contained real-world knowledge engine for FRIDAY.
    Combines offline computation/facts with silent background API & snippet retrieval.
    """

    def __init__(self, cache_ttl_seconds: int = 900):
        self._cache: Dict[str, Tuple[float, KnowledgeAnswer]] = {}
        self._cache_ttl = cache_ttl_seconds
        self._lock = threading.RLock()
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }

    # ── Public Entry Point ───────────────────────────────────────────────────

    def answer(
        self,
        query: str,
        history: Optional[List[Dict[str, Any]]] = None,
        allow_network: bool = True,
    ) -> Optional[KnowledgeAnswer]:
        """
        Attempts to answer any real-world query directly without opening a browser.
        Returns a KnowledgeAnswer or None if nothing reliable could be determined.
        """
        if not query or not query.strip():
            return None

        resolved_query, followup_subject = self._resolve_followup(query.strip(), history or [])
        q_lower = resolved_query.lower().strip()

        # 1. Offline Deterministic Intelligence (always fresh, 0ms)
        math_ans = self._try_math(q_lower)
        if math_ans:
            return math_ans

        unit_ans = self._try_unit_conversion(q_lower)
        if unit_ans:
            return unit_ans

        time_ans = self._try_world_time(q_lower, allow_network=allow_network)
        if time_ans:
            return time_ans

        # 2. Check TTL Cache for network/encyclopedia queries
        cache_key = re.sub(r"\s+", " ", q_lower.rstrip("?.! "))
        cached = self._get_cached(cache_key)
        if cached:
            return cached

        # 3. Live Domain-Specific APIs (Weather, Dictionary, Currency)
        if allow_network:
            weather_ans = self._try_weather(q_lower)
            if weather_ans:
                self._set_cached(cache_key, weather_ans)
                return weather_ans

            currency_ans = self._try_currency(q_lower)
            if currency_ans:
                self._set_cached(cache_key, currency_ans)
                return currency_ans

            dict_ans = self._try_dictionary(q_lower)
            if dict_ans:
                self._set_cached(cache_key, dict_ans)
                return dict_ans

        # 4. Offline Encyclopedia (exact/broad topic match for instant offline reliability)
        topic_q = self._extract_topic_query(resolved_query)
        offline_ans = self._try_offline_encyclopedia(topic_q, q_lower)
        if offline_ans:
            return offline_ans

        # 5. Live General Real-World Knowledge (Wikipedia + DDG Instant Answer + DDG Web Snippets)
        if allow_network:
            live_ans = self._fetch_live_general_knowledge(
                resolved_query=resolved_query,
                topic_query=topic_q,
                followup_subject=followup_subject,
            )
            if live_ans:
                self._set_cached(cache_key, live_ans)
                return live_ans

        return None

    def get_live_context_snippet(self, query: str) -> Optional[str]:
        """
        Lightweight helper used to ground Cloud AI (Gemini / OpenAI) with live real-world facts.
        """
        ans = self.answer(query, allow_network=True)
        return ans.text if ans else None

    # ── Cache Helpers ────────────────────────────────────────────────────────

    def _get_cached(self, key: str) -> Optional[KnowledgeAnswer]:
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            ts, ans = entry
            if time.time() - ts > self._cache_ttl:
                del self._cache[key]
                return None
            return ans

    def _set_cached(self, key: str, ans: KnowledgeAnswer):
        with self._lock:
            if len(self._cache) > 200:
                oldest_key = next(iter(self._cache))
                del self._cache[oldest_key]
            self._cache[key] = (time.time(), ans)

    # ── Follow-up Context Resolution ─────────────────────────────────────────

    def _resolve_followup(
        self,
        query: str,
        history: List[Dict[str, Any]],
    ) -> Tuple[str, str]:
        """Resolves pronouns or 'tell me more' using recent conversation history."""
        q_lower = query.lower().strip()
        followup_triggers = (
            "tell me more",
            "more about that",
            "more about it",
            "more details",
            "elaborate",
            "explain that",
            "what about it",
            "what about him",
            "what about her",
            "who is he",
            "who is she",
        )
        has_pronoun = bool(
            re.search(r"\b(?:he|she|him|her|his|it|its|they|them|their|that)\b", q_lower)
        )
        is_followup = any(t in q_lower for t in followup_triggers) or (
            has_pronoun and len(q_lower.split()) <= 8
        )

        if not is_followup or not history:
            return query, ""

        # Extract the most recent user topic from history
        subject = ""
        for turn in reversed(history):
            if turn.get("role") == "user":
                candidate = turn.get("content", "").strip()
                if not candidate:
                    continue
                cand_lower = candidate.lower()
                # Skip meta/greeting turns
                if any(
                    cand_lower.startswith(x)
                    for x in ("hey ", "hi ", "hello ", "repeat", "what did i")
                ):
                    continue
                subject = self._extract_topic_query(candidate)
                if subject and len(subject) >= 2:
                    break

        if not subject:
            return query, ""

        if any(t in q_lower for t in ("tell me more", "more about", "more details", "elaborate")):
            return f"tell me about {subject}", subject

        # Replace standalone pronoun with subject for cleaner search
        rewritten = re.sub(
            r"\b(?:he|she|him|her|it|that)\b",
            subject,
            query,
            count=1,
            flags=re.IGNORECASE,
        )
        return rewritten, subject

    # ── Query Normalization ──────────────────────────────────────────────────

    @staticmethod
    def _extract_topic_query(query: str) -> str:
        """Extracts core subject/noun phrase from a natural language question."""
        q = query.strip().rstrip("?!. ")
        # Strip leading conversational wrappers iteratively
        prefixes = [
            r"^(?:hey\s+friday|friday|ok\s+friday)[,\s]+",
            r"^(?:can\s+you\s+please|could\s+you\s+please|can\s+you|could\s+you|would\s+you|please)\s+",
            r"^(?:tell\s+me\s+about|tell\s+me|do\s+you\s+know\s+about|do\s+you\s+know|i\s+want\s+to\s+know\s+about|i\s+want\s+to\s+know)\s+",
            r"^(?:explain|describe|summarize|give\s+me\s+info\s+on|information\s+about|info\s+on|info\s+about)\s+",
            r"^(?:who\s+is|who\s+was|who\s+are|who\s+were|what\s+is|what\s+are|what\s+was|what\s+were|what\'s|who\'s)\s+",
            r"^(?:the|a|an)\s+",
        ]
        for pat in prefixes:
            q = re.sub(pat, "", q, flags=re.IGNORECASE).strip()
        return q.strip("?!. ")

    # ── 1. Offline Math ──────────────────────────────────────────────────────

    def _try_math(self, q_lower: str) -> Optional[KnowledgeAnswer]:
        # Percentage: "what is 15% of 240" or "15 percent of 240"
        pct_match = re.search(
            r"(?:what\s+is\s+)?(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)",
            q_lower,
        )
        if pct_match:
            pct = float(pct_match.group(1))
            base = float(pct_match.group(2))
            res = (pct / 100.0) * base
            return KnowledgeAnswer(
                text=f"{_format_number(pct)}% of {_format_number(base)} is {_format_number(res)}.",
                source="math",
                subject="percentage calculation",
                thought="Offline Computation: Evaluated percentage expression directly.",
            )

        # Square root / cube root
        sqrt_match = re.search(
            r"(?:what\s+is\s+(?:the\s+)?)?(?:square\s+root|sqrt)\s+(?:of\s+)?(\d+(?:\.\d+)?)",
            q_lower,
        )
        if sqrt_match:
            num = float(sqrt_match.group(1))
            if num < 0:
                return KnowledgeAnswer(
                    text="The square root of a negative number is not a real number.",
                    source="math",
                    thought="Offline Computation: Complex square root detected.",
                )
            return KnowledgeAnswer(
                text=f"The square root of {_format_number(num)} is {_format_number(math.sqrt(num))}.",
                source="math",
                thought="Offline Computation: Evaluated square root.",
            )

        cbrt_match = re.search(
            r"(?:what\s+is\s+(?:the\s+)?)?cube\s+root\s+(?:of\s+)?(\d+(?:\.\d+)?)",
            q_lower,
        )
        if cbrt_match:
            num = float(cbrt_match.group(1))
            res = num ** (1.0 / 3.0)
            return KnowledgeAnswer(
                text=f"The cube root of {_format_number(num)} is {_format_number(res)}.",
                source="math",
                thought="Offline Computation: Evaluated cube root.",
            )

        # Powers: "2 to the power of 10", "5 squared", "3 cubed"
        pow_match = re.search(
            r"(?:what\s+is\s+)?(\d+(?:\.\d+)?)\s+(?:to\s+the\s+power\s+of|raised\s+to)\s+(\d+(?:\.\d+)?)",
            q_lower,
        )
        if pow_match:
            a, b = float(pow_match.group(1)), float(pow_match.group(2))
            if abs(b) <= 1000:
                return KnowledgeAnswer(
                    text=f"{_format_number(a)} to the power of {_format_number(b)} is {_format_number(a ** b)}.",
                    source="math",
                    thought="Offline Computation: Evaluated exponentiation.",
                )

        sq_match = re.search(r"(?:what\s+is\s+)?(\d+(?:\.\d+)?)\s+(squared|cubed)\b", q_lower)
        if sq_match:
            a = float(sq_match.group(1))
            exp = 2 if sq_match.group(2) == "squared" else 3
            return KnowledgeAnswer(
                text=f"{_format_number(a)} {sq_match.group(2)} is {_format_number(a ** exp)}.",
                source="math",
                thought="Offline Computation: Evaluated square/cube.",
            )

        # General arithmetic: "what is 25 plus 17", "144 divided by 12", "45 * 18"
        cleaned = re.sub(
            r"^(?:what\s+is|what\'s|calculate|compute|solve|evaluate)\s+", "", q_lower
        ).strip("? ")
        cleaned = cleaned.replace("multiplied by", "*").replace("times", "*")
        cleaned = cleaned.replace("divided by", "/").replace("plus", "+").replace("minus", "-")
        cleaned = cleaned.replace("^", "**")
        # Only treat 'x' as multiply if between numbers
        cleaned = re.sub(r"(\d)\s*x\s*(\d)", r"\1 * \2", cleaned)

        if re.fullmatch(r"[0-9\.\+\-\*\/\(\)\s]+", cleaned) and any(
            op in cleaned for op in ("+", "-", "*", "/")
        ):
            try:
                tree = ast.parse(cleaned, mode="eval")
                res = _safe_eval_ast(tree.body)
                return KnowledgeAnswer(
                    text=f"The result is {_format_number(res)}.",
                    source="math",
                    thought=f"Offline Computation: Safely evaluated '{cleaned}'.",
                )
            except ZeroDivisionError:
                return KnowledgeAnswer(
                    text="Division by zero is mathematically undefined.",
                    source="math",
                    thought="Offline Computation: Caught division by zero.",
                )
            except Exception:
                pass

        return None

    # ── 2. Offline Unit Conversion ───────────────────────────────────────────

    def _try_unit_conversion(self, q_lower: str) -> Optional[KnowledgeAnswer]:
        patterns = [
            r"(?:convert\s+)?(\-?\d+(?:\.\d+)?)\s*([a-z/°]+)\s+(?:to|in|into)\s+([a-z/°]+)",
            r"how\s+many\s+([a-z/°]+)\s+(?:are\s+)?in\s+(\-?\d+(?:\.\d+)?)\s*([a-z/°]+)",
        ]
        val: Optional[float] = None
        src_u: str = ""
        dst_u: str = ""

        m1 = re.search(patterns[0], q_lower)
        if m1:
            val = float(m1.group(1))
            src_u = m1.group(2).strip("° ")
            dst_u = m1.group(3).strip("° ")
        else:
            m2 = re.search(patterns[1], q_lower)
            if m2:
                dst_u = m2.group(1).strip("° ")
                val = float(m2.group(2))
                src_u = m2.group(3).strip("° ")

        if val is None or src_u not in _UNIT_MAP or dst_u not in _UNIT_MAP:
            return None

        src_cat, src_factor = _UNIT_MAP[src_u]
        dst_cat, dst_factor = _UNIT_MAP[dst_u]
        if src_cat != dst_cat:
            return None

        if src_cat == "temp":
            s = src_u[0]
            d = dst_u[0]
            # Convert to Celsius first
            if s == "c":
                c_val = val
            elif s == "f":
                c_val = (val - 32.0) * 5.0 / 9.0
            else:
                c_val = val - 273.15

            if d == "c":
                out = c_val
            elif d == "f":
                out = c_val * 9.0 / 5.0 + 32.0
            else:
                out = c_val + 273.15
        else:
            out = (val * src_factor) / dst_factor

        return KnowledgeAnswer(
            text=f"{_format_number(val)} {src_u} equals {_format_number(out)} {dst_u}.",
            source="unit_conversion",
            subject=f"{src_u} to {dst_u}",
            thought=f"Offline Unit Conversion: Converted {val} {src_u} -> {dst_u}.",
        )

    # ── 3. World Time Lookup ─────────────────────────────────────────────────

    def _try_world_time(self, q_lower: str, allow_network: bool = True) -> Optional[KnowledgeAnswer]:
        m = re.search(
            r"(?:what(?:\s+is|\'s)?\s+(?:the\s+)?(?:current\s+)?time|current\s+time|time\s+now)\s+(?:in|at)\s+([a-z\s\.]+)",
            q_lower,
        )
        if not m:
            return None

        place = m.group(1).strip("?.! ")
        if not place:
            return None

        # Check online via Open-Meteo geocoding + timezone offset for DST accuracy
        if allow_network:
            try:
                geo = requests.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": place, "count": 1, "language": "en", "format": "json"},
                    timeout=3.0,
                )
                if geo.status_code == 200:
                    results = geo.json().get("results") or []
                    if results:
                        loc = results[0]
                        lat, lon = loc["latitude"], loc["longitude"]
                        fc = requests.get(
                            "https://api.open-meteo.com/v1/forecast",
                            params={
                                "latitude": lat,
                                "longitude": lon,
                                "current": "temperature_2m",
                                "timezone": "auto",
                            },
                            timeout=3.0,
                        )
                        if fc.status_code == 200:
                            fc_data = fc.json()
                            offset_sec = fc_data.get("utc_offset_seconds")
                            if offset_sec is not None:
                                tz = timezone(timedelta(seconds=int(offset_sec)))
                                local_dt = datetime.now(tz)
                                loc_name = loc.get("name", place.title())
                                country = loc.get("country", "")
                                label = f"{loc_name}, {country}".strip(", ")
                                return KnowledgeAnswer(
                                    text=f"It is currently {local_dt.strftime('%I:%M %p')} on {local_dt.strftime('%A')} in {label}.",
                                    source="world_time",
                                    subject=loc_name,
                                    thought=f"World Time Lookup: Resolved timezone offset for {label}.",
                                )
            except Exception:
                pass

        # Offline fallback table
        if place in _CITY_UTC_OFFSETS:
            label, offset_hrs = _CITY_UTC_OFFSETS[place]
            tz = timezone(timedelta(hours=offset_hrs))
            local_dt = datetime.now(tz)
            return KnowledgeAnswer(
                text=f"It is currently {local_dt.strftime('%I:%M %p')} on {local_dt.strftime('%A')} in {label}.",
                source="world_time",
                subject=label,
                thought=f"Offline World Time: Calculated local time for {label} (UTC{offset_hrs:+g}).",
            )

        return None

    # ── 4. Live Weather (Open-Meteo, no API key) ─────────────────────────────

    def _try_weather(self, q_lower: str) -> Optional[KnowledgeAnswer]:
        m = re.search(
            r"(?:weather|temperature|forecast|climate|how\s+(?:hot|cold|warm)\s+is\s+it|is\s+it\s+raining)\s+(?:in|at|for|of)\s+([a-z\s\.,\-]+)",
            q_lower,
        )
        if not m:
            return None

        city = m.group(1).strip("?.! ")
        if not city or len(city) < 2:
            return None

        try:
            geo_resp = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"},
                timeout=3.5,
            )
            if geo_resp.status_code != 200:
                return None
            results = geo_resp.json().get("results") or []
            if not results:
                return None

            loc = results[0]
            lat, lon = loc["latitude"], loc["longitude"]
            loc_name = loc.get("name", city.title())
            country = loc.get("country", "")
            place_label = f"{loc_name}, {country}".strip(", ")

            fc_resp = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "timezone": "auto",
                },
                timeout=3.5,
            )
            if fc_resp.status_code != 200:
                return None
            cur = fc_resp.json().get("current") or {}
            temp = cur.get("temperature_2m")
            feels = cur.get("apparent_temperature")
            hum = cur.get("relative_humidity_2m")
            wind = cur.get("wind_speed_10m")
            code = int(cur.get("weather_code", 0))
            cond = _WMO_WEATHER_CODES.get(code, "fair weather")

            if temp is None:
                return None

            parts = [f"Currently in {place_label}, it is {temp}°C"]
            if feels is not None:
                parts[0] += f" (feels like {feels}°C)"
            parts[0] += f" with {cond}"
            if hum is not None:
                parts.append(f"{hum}% humidity")
            if wind is not None:
                parts.append(f"winds at {wind} km/h")

            summary = ", ".join(parts) + "."
            return KnowledgeAnswer(
                text=summary,
                source="weather",
                subject=loc_name,
                thought=f"Live Weather Retrieval: Fetched real-time conditions for {place_label}.",
            )
        except Exception as e:
            logger.debug(f"[KnowledgeEngine] Weather error: {e}")
            return None

    # ── 5. Live Currency Conversion ──────────────────────────────────────────

    def _try_currency(self, q_lower: str) -> Optional[KnowledgeAnswer]:
        m = re.search(
            r"(?:convert\s+|how\s+much\s+is\s+)?(\d+(?:\.\d+)?)\s*([a-z\$€£₹¥\s]+?)\s+(?:to|in|into)\s+([a-z\$€£₹¥\s]+)$",
            q_lower.strip("?.! "),
        )
        if not m:
            return None

        amount = float(m.group(1))
        raw_src = m.group(2).strip().lower()
        raw_dst = m.group(3).strip().lower()

        src_code = _CURRENCY_MAP.get(raw_src)
        dst_code = _CURRENCY_MAP.get(raw_dst)
        if not src_code or not dst_code:
            return None

        try:
            resp = requests.get(
                f"https://open.er-api.com/v6/latest/{src_code}",
                timeout=3.5,
            )
            if resp.status_code == 200:
                data = resp.json()
                rates = data.get("rates") or {}
                if dst_code in rates:
                    converted = amount * float(rates[dst_code])
                    return KnowledgeAnswer(
                        text=f"{_format_number(amount)} {src_code} is approximately {_format_number(converted)} {dst_code} at current exchange rates.",
                        source="currency",
                        subject=f"{src_code} to {dst_code}",
                        thought=f"Live Exchange Rate: Converted {amount} {src_code} to {dst_code}.",
                    )
        except Exception as e:
            logger.debug(f"[KnowledgeEngine] Currency error: {e}")
        return None

    # ── 6. Live Dictionary ───────────────────────────────────────────────────

    def _try_dictionary(self, q_lower: str) -> Optional[KnowledgeAnswer]:
        m = re.search(
            r"^(?:define|definition\s+of|meaning\s+of|what\s+is\s+the\s+meaning\s+of|what\s+does)\s+([a-zA-Z\-]+)(?:\s+mean)?$",
            q_lower.strip("?.! "),
        )
        if not m:
            return None

        word = m.group(1).strip().lower()
        if len(word) < 2:
            return None

        try:
            resp = requests.get(
                f"https://api.dictionaryapi.dev/api/v2/entries/en/{urllib.parse.quote(word)}",
                timeout=3.0,
            )
            if resp.status_code == 200:
                entries = resp.json()
                if entries and isinstance(entries, list):
                    meanings = entries[0].get("meanings") or []
                    if meanings:
                        pos = meanings[0].get("partOfSpeech", "")
                        defs = meanings[0].get("definitions") or []
                        if defs:
                            defn = defs[0].get("definition", "").strip()
                            if defn:
                                prefix = f"'{word.capitalize()}' ({pos}) means: " if pos else f"'{word.capitalize()}' means: "
                                return KnowledgeAnswer(
                                    text=f"{prefix}{defn}",
                                    source="dictionary",
                                    subject=word,
                                    thought=f"Dictionary Lookup: Retrieved lexical definition for '{word}'.",
                                )
        except Exception as e:
            logger.debug(f"[KnowledgeEngine] Dictionary error: {e}")
        return None

    # ── 7. Offline Encyclopedia ──────────────────────────────────────────────

    def _try_offline_encyclopedia(self, topic_q: str, q_lower: str) -> Optional[KnowledgeAnswer]:
        t_clean = topic_q.lower().strip("?.! ")
        # Only use offline encyclopedia when the user is asking broadly about that topic
        # (so specific questions like "how many moons does mars have" still fetch exact answers!)
        is_broad_overview = bool(
            re.match(
                r"^(?:what\s+is|who\s+is|who\s+was|tell\s+me\s+about|explain|define|what\'s|who\'s)\s+",
                q_lower,
            )
        )
        if t_clean in _OFFLINE_ENCYCLOPEDIA and (is_broad_overview or len(q_lower.split()) <= 4):
            return KnowledgeAnswer(
                text=_OFFLINE_ENCYCLOPEDIA[t_clean],
                source="offline_encyclopedia",
                subject=topic_q,
                thought=f"Knowledge Base: Retrieved core factual overview for '{topic_q}'.",
            )
        return None

    # ── 8. Live General Real-World Knowledge (Parallel Multi-Source) ─────────

    def _fetch_live_general_knowledge(
        self,
        resolved_query: str,
        topic_query: str,
        followup_subject: str = "",
    ) -> Optional[KnowledgeAnswer]:
        """
        Queries Wikipedia, DuckDuckGo Instant Answer, and DuckDuckGo Web Snippets silently in parallel.
        Never launches a browser.
        """
        q_clean = resolved_query.strip("?.! ")
        q_lower = q_clean.lower()

        # Heuristic: specific/current/how-to/why/price questions benefit strongly from web snippets;
        # broad entity/concept questions benefit strongly from Wikipedia & DDG Instant Answer.
        is_specific_or_live = bool(
            re.search(
                r"\b(?:price|cost|rate|current|latest|today|now|won|winner|score|ceo|president|prime minister|"
                r"capital|population|distance|tallest|largest|biggest|fastest|oldest|born|died|age|"
                r"why|how\s+does|how\s+do|how\s+to|how\s+many|how\s+much|when\s+did|when\s+was|where\s+is|vs|versus)\b",
                q_lower,
            )
        )

        search_phrase = q_clean
        if followup_subject and followup_subject.lower() not in q_lower:
            search_phrase = f"{followup_subject} {q_clean}"

        wiki_query = topic_query if (topic_query and len(topic_query) >= 2 and not is_specific_or_live) else search_phrase

        results: Dict[str, Optional[str]] = {
            "ddg_instant": None,
            "wikipedia": None,
            "web_snippet": None,
        }

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {
                pool.submit(self._query_ddg_instant, search_phrase, topic_query): "ddg_instant",
                pool.submit(self._query_wikipedia, wiki_query): "wikipedia",
                pool.submit(self._query_ddg_web_snippets, search_phrase): "web_snippet",
            }
            for fut in as_completed(futures, timeout=5.0):
                key = futures[fut]
                try:
                    results[key] = fut.result()
                except Exception:
                    results[key] = None

        ddg_inst = results["ddg_instant"]
        wiki = results["wikipedia"]
        snippet = results["web_snippet"]

        if is_specific_or_live:
            order = [
                ("web_knowledge", snippet),
                ("duckduckgo_instant", ddg_inst),
                ("wikipedia", wiki),
            ]
        else:
            order = [
                ("duckduckgo_instant", ddg_inst),
                ("wikipedia", wiki),
                ("web_knowledge", snippet),
            ]

        for src_name, raw_text in order:
            if raw_text and len(raw_text.strip()) > 15:
                polished = self._clean_answer_prose(raw_text)
                if polished:
                    return KnowledgeAnswer(
                        text=polished,
                        source=src_name,
                        subject=topic_query or q_clean,
                        thought=f"Real-World Knowledge Synthesis ({src_name}): Answered '{q_clean}' silently without opening a browser.",
                    )

        return None

    def _query_ddg_instant(self, full_query: str, topic_query: str) -> Optional[str]:
        """Queries DuckDuckGo Instant Answer JSON API."""
        for candidate in dict.fromkeys([topic_query, full_query]):
            if not candidate or len(candidate) < 2:
                continue
            try:
                resp = requests.get(
                    "https://api.duckduckgo.com/",
                    params={
                        "q": candidate,
                        "format": "json",
                        "no_html": "1",
                        "skip_disambig": "1",
                    },
                    headers=self._headers,
                    timeout=3.0,
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                for field in ("Answer", "AbstractText", "Definition"):
                    val = (data.get(field) or "").strip()
                    if val and len(val) > 20:
                        return val
                related = data.get("RelatedTopics") or []
                for item in related:
                    if isinstance(item, dict) and item.get("Text"):
                        txt = item["Text"].strip()
                        if len(txt) > 30:
                            return txt
            except Exception:
                continue
        return None

    def _query_wikipedia(self, query: str) -> Optional[str]:
        """Searches Wikipedia and returns a concise intro extract in a single API request."""
        if not query or len(query.strip()) < 2:
            return None
        try:
            resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": query,
                    "gsrlimit": "2",
                    "prop": "extracts",
                    "exintro": "1",
                    "explaintext": "1",
                    "exsentences": "3",
                    "format": "json",
                    "origin": "*",
                },
                headers={"User-Agent": "FridayAIAssistant/1.3 (Windows Desktop)"},
                timeout=3.5,
            )
            if resp.status_code != 200:
                return None
            pages = (resp.json().get("query") or {}).get("pages") or {}
            if not pages:
                return None
            # Sort by Wikipedia search index
            sorted_pages = sorted(pages.values(), key=lambda p: p.get("index", 999))
            for page in sorted_pages:
                extract = (page.get("extract") or "").strip()
                if extract and len(extract) > 30:
                    # Skip disambiguation stubs
                    if "may refer to:" in extract.lower()[:120]:
                        continue
                    return extract
        except Exception:
            pass
        return None

    def _query_ddg_web_snippets(self, query: str) -> Optional[str]:
        """
        Silently fetches top search result snippets from DuckDuckGo HTML/Lite endpoints.
        Extracts clean prose without opening any web browser.
        """
        if not query or len(query.strip()) < 2:
            return None

        # Try DuckDuckGo HTML endpoint first, then Lite endpoint
        snippets = self._scrape_ddg_html(query)
        if not snippets:
            snippets = self._scrape_ddg_lite(query)

        if not snippets:
            return None

        # Pick the richest, cleanest snippet (prefer informative sentences)
        query_words = {
            w for w in re.findall(r"[a-z0-9]+", query.lower())
            if len(w) > 2 and w not in {"what", "who", "when", "where", "why", "how", "the", "is", "are", "was", "for", "and"}
        }

        best_score = -1.0
        best_snippet = ""
        for idx, snip in enumerate(snippets[:5]):
            clean = self._strip_html_noise(snip)
            if len(clean) < 35:
                continue
            s_lower = clean.lower()
            overlap = sum(1 for w in query_words if w in s_lower)
            # Small bonus for top rank and complete sentences
            score = overlap * 2.0 + (5 - idx) * 0.4 + (1.0 if "." in clean else 0.0)
            if score > best_score:
                best_score = score
                best_snippet = clean

        return best_snippet or None

    def _scrape_ddg_html(self, query: str) -> List[str]:
        try:
            resp = requests.post(
                "https://html.duckduckgo.com/html/",
                data={"q": query, "kl": "us-en"},
                headers=self._headers,
                timeout=3.5,
            )
            if resp.status_code != 200 or "result__snippet" not in resp.text:
                return []
            matches = re.findall(
                r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
                resp.text,
                flags=re.DOTALL | re.IGNORECASE,
            )
            return matches
        except Exception:
            return []

    def _scrape_ddg_lite(self, query: str) -> List[str]:
        try:
            resp = requests.post(
                "https://lite.duckduckgo.com/lite/",
                data={"q": query},
                headers=self._headers,
                timeout=3.5,
            )
            if resp.status_code != 200:
                return []
            matches = re.findall(
                r'<td[^>]*class="result-snippet"[^>]*>(.*?)</td>',
                resp.text,
                flags=re.DOTALL | re.IGNORECASE,
            )
            return matches
        except Exception:
            return []

    # ── Prose Cleaning & Formatting ──────────────────────────────────────────

    @staticmethod
    def _strip_html_noise(raw: str) -> str:
        text = re.sub(r"<[^>]+>", " ", raw)
        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def _clean_answer_prose(raw: str, max_sentences: int = 3, max_chars: int = 380) -> str:
        """Formats retrieved text into clean, natural, spoken-friendly prose."""
        text = html.unescape(raw)
        text = re.sub(r"<[^>]+>", " ", text)
        # Remove Wikipedia citations like [1], [note 2], [citation needed]
        text = re.sub(r"\[[^\]]{1,25}\]", "", text)
        # Remove pronunciation / audio parentheticals like (/ˈfɒt.../) or (listen)
        text = re.sub(r"\([^)]*(?:listen|ⓘ|ˈ|ˌ|ə|ː)[^)]*\)", "", text, flags=re.IGNORECASE)
        # Remove URLs
        text = re.sub(r"https?://\S+", "", text)
        # Remove common trailing web snippet clutter
        text = re.sub(r"\b(?:Read more|Learn more|See more|Click here)\b\.?.*$", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"\s+([.,;:!?])", r"\1", text)

        if not text:
            return ""

        # Split into sentences cleanly (avoid splitting on common abbreviations)
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text)
        chosen: List[str] = []
        total_len = 0
        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if chosen and (len(chosen) >= max_sentences or total_len + len(s) > max_chars):
                break
            chosen.append(s)
            total_len += len(s) + 1

        out = " ".join(chosen).strip()
        if len(out) > max_chars + 40:
            cut = out[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:-")
            out = cut + "."

        # Clean trailing ellipsis from web snippets if mid-sentence
        if out.endswith("..."):
            out = out[:-3].rstrip(" ,;:-") + "."
        elif out and out[-1] not in ".!?":
            out += "."

        return out
