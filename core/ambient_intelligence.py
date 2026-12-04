"""
Ambient & Proactive Intelligence Services for FRIDAY AI.
Provides signature capabilities that set FRIDAY apart from generic chatbots:
1. Executive Workstation & Environmental Briefing (CPU/RAM/Disk/Battery + live Weather/AQI)
2. Live Clipboard Intelligence (read, summarize, define, or compute copied content)
3. Non-Blocking Background Voice/HUD Timers & Reminders
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import psutil


@dataclass
class ActiveReminder:
    reminder_id: int
    message: str
    trigger_at: datetime
    timer: threading.Timer


class ReminderManager:
    """Thread-safe non-blocking timer and reminder scheduler."""

    def __init__(self, on_fire: Optional[Callable[[str], None]] = None):
        self._on_fire = on_fire
        self._lock = threading.RLock()
        self._reminders: Dict[int, ActiveReminder] = {}
        self._next_id = 1

    def set_callback(self, callback: Callable[[str], None]):
        self._on_fire = callback

    def schedule_from_text(self, text: str) -> Optional[Tuple[int, str, str]]:
        """
        Parses natural reminder/timer commands like:
          'remind me in 10 minutes to join standup'
          'set a timer for 30 seconds'
          'remind me to drink water in 5 minutes'
        Returns (reminder_id, human_delay, message) or None if not a reminder command.
        """
        t_lower = (text or "").strip().lower()

        # Pattern 1: "remind me in <N> <unit> to <task>"
        m1 = re.search(
            r"remind\s+me\s+in\s+(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr)s?\s+(?:to|about)\s+(.+)$",
            t_lower,
        )
        # Pattern 2: "remind me to <task> in <N> <unit>"
        m2 = re.search(
            r"remind\s+me\s+(?:to|about)\s+(.+?)\s+in\s+(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr)s?[\.\!\?]*$",
            t_lower,
        )
        # Pattern 3: "set (a )?timer for <N> <unit> (for/to <label>)?"
        m3 = re.search(
            r"(?:set|start)\s+(?:a\s+)?(?:timer|alarm|reminder)\s+(?:for|in)\s+(\d+(?:\.\d+)?)\s*(second|sec|minute|min|hour|hr)s?(?:\s+(?:for|to|about)\s+(.+))?$",
            t_lower,
        )

        amount: Optional[float] = None
        unit: str = ""
        task_msg: str = ""

        if m1:
            amount = float(m1.group(1))
            unit = m1.group(2)
            task_msg = m1.group(3).strip(" .!?")
        elif m2:
            task_msg = m2.group(1).strip(" .!?")
            amount = float(m2.group(2))
            unit = m2.group(3)
        elif m3:
            amount = float(m3.group(1))
            unit = m3.group(2)
            task_msg = (m3.group(3) or "Your timer is complete").strip(" .!?")
        else:
            return None

        if amount is None or amount <= 0:
            return None

        multiplier = 1.0
        unit_label = "second"
        if "min" in unit:
            multiplier = 60.0
            unit_label = "minute"
        elif "hour" in unit or "hr" in unit:
            multiplier = 3600.0
            unit_label = "hour"

        delay_seconds = amount * multiplier
        plural = "" if amount == 1 else "s"
        amt_str = str(int(amount)) if amount.is_integer() else str(amount)
        human_delay = f"{amt_str} {unit_label}{plural}"

        rid = self.add_reminder(task_msg, delay_seconds)
        return rid, human_delay, task_msg

    def add_reminder(self, message: str, delay_seconds: float) -> int:
        with self._lock:
            rid = self._next_id
            self._next_id += 1
            trigger_at = datetime.now() + timedelta(seconds=delay_seconds)
            timer = threading.Timer(delay_seconds, self._fire, args=(rid,))
            timer.daemon = True
            self._reminders[rid] = ActiveReminder(
                reminder_id=rid,
                message=message,
                trigger_at=trigger_at,
                timer=timer,
            )
            timer.start()
            return rid

    def _fire(self, rid: int):
        with self._lock:
            rem = self._reminders.pop(rid, None)
        if rem and self._on_fire:
            try:
                self._on_fire(rem.message)
            except Exception:
                pass

    def list_active(self) -> List[Dict[str, str]]:
        with self._lock:
            now = datetime.now()
            items = []
            for rem in sorted(self._reminders.values(), key=lambda r: r.trigger_at):
                remaining = max(0, int((rem.trigger_at - now).total_seconds()))
                items.append(
                    {
                        "id": str(rem.reminder_id),
                        "message": rem.message,
                        "trigger_at": rem.trigger_at.strftime("%I:%M %p"),
                        "remaining_seconds": str(remaining),
                    }
                )
            return items

    def cancel_all(self) -> int:
        with self._lock:
            count = len(self._reminders)
            for rem in self._reminders.values():
                rem.timer.cancel()
            self._reminders.clear()
            return count


class WorkstationBriefingService:
    """Synthesizes real-time PC diagnostics and environmental status into a Stark-style briefing."""

    def __init__(self, knowledge_engine: Any = None):
        self.knowledge = knowledge_engine

    def get_system_diagnostics(self) -> Dict[str, Any]:
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        ram_used_gb = mem.used / (1024 ** 3)
        ram_total_gb = mem.total / (1024 ** 3)

        disk_pct = None
        try:
            disk_pct = psutil.disk_usage("/").percent
        except Exception:
            pass

        battery_info = None
        try:
            bat = psutil.sensors_battery()
            if bat is not None:
                status = "charging" if bat.power_plugged else "on battery"
                battery_info = f"{int(bat.percent)}% ({status})"
        except Exception:
            pass

        top_proc = None
        try:
            procs = []
            for p in psutil.process_iter(["name", "memory_percent"]):
                info = p.info
                if info.get("name") and info.get("memory_percent") is not None:
                    procs.append((info["memory_percent"], info["name"]))
            if procs:
                procs.sort(reverse=True)
                top_proc = procs[0][1]
        except Exception:
            pass

        return {
            "cpu_percent": cpu,
            "ram_percent": mem.percent,
            "ram_used_gb": round(ram_used_gb, 1),
            "ram_total_gb": round(ram_total_gb, 1),
            "disk_percent": disk_pct,
            "battery": battery_info,
            "top_process": top_proc,
        }

    def generate_briefing(
        self,
        user_name: str = "Boss",
        include_environment: bool = True,
        active_reminders_count: int = 0,
    ) -> str:
        now = datetime.now()
        hour = now.hour
        salutation = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
        diag = self.get_system_diagnostics()

        parts = [
            f"{salutation}, {user_name}. Today is {now.strftime('%A, %B %d')} at {now.strftime('%I:%M %p')}."
        ]

        # Optional live weather & AQI summary
        if include_environment and self.knowledge is not None:
            try:
                weather = self.knowledge._try_weather("weather in my current location")
                if weather and weather.text:
                    parts.append(weather.text)
                aqi = self.knowledge._try_air_quality("air quality index of my current location")
                if aqi and aqi.text:
                    parts.append(aqi.text)
            except Exception:
                pass

        # Workstation telemetry
        sys_line = (
            f"Workstation telemetry: CPU is at {diag['cpu_percent']}%, "
            f"RAM at {diag['ram_percent']}% ({diag['ram_used_gb']} of {diag['ram_total_gb']} GB)"
        )
        if diag["disk_percent"] is not None:
            sys_line += f", disk usage at {diag['disk_percent']}%"
        if diag["battery"]:
            sys_line += f", and power at {diag['battery']}"
        sys_line += "."
        if diag["top_process"]:
            sys_line += f" Highest memory consumer is {diag['top_process']}."
        parts.append(sys_line)

        if active_reminders_count > 0:
            noun = "reminder" if active_reminders_count == 1 else "reminders"
            parts.append(f"You also have {active_reminders_count} active {noun} scheduled.")

        return " ".join(parts)


class ClipboardIntelligenceService:
    """Reads and intelligently analyzes the user's Windows clipboard content."""

    def __init__(self, knowledge_engine: Any = None):
        self.knowledge = knowledge_engine

    @staticmethod
    def read_clipboard() -> str:
        try:
            import pyperclip
            return (pyperclip.paste() or "").strip()
        except Exception:
            return ""

    def analyze_clipboard(self, query_lower: str) -> str:
        clip = self.read_clipboard()
        if not clip:
            return "Your clipboard is currently empty."

        preview = clip if len(clip) <= 240 else clip[:240].rstrip() + "..."

        # Pure readback request
        if any(p in query_lower for p in ("read my clipboard", "what did i copy", "what's on my clipboard", "whats on my clipboard", "show my clipboard")):
            return f"On your clipboard, you have: \"{preview}\""

        # Explain / summarize / define / calculate
        if self.knowledge is not None:
            # 1. Math?
            math_ans = self.knowledge._try_math(clip.lower())
            if math_ans:
                return f"From your clipboard ({preview}): {math_ans.text}"

            # 2. Single word -> dictionary or encyclopedia
            words = clip.split()
            if len(words) == 1 and re.fullmatch(r"[A-Za-z\-]{2,30}", words[0]):
                dict_ans = self.knowledge.answer(f"define {words[0]}")
                if dict_ans:
                    return dict_ans.text

            # 3. Short phrase -> knowledge answer
            if len(words) <= 10:
                k_ans = self.knowledge.answer(f"tell me about {clip}")
                if k_ans:
                    return k_ans.text

        # 4. Longer text / code / error trace -> structured local summary
        lines = [ln.strip() for ln in clip.splitlines() if ln.strip()]
        word_count = len(clip.split())
        if any(err in clip.lower() for err in ("traceback", "exception", "error:", "syntaxerror", "typeerror", "valueerror")):
            last_line = lines[-1] if lines else preview
            return f"Your clipboard contains an error log ({len(lines)} lines). The key error line is: {last_line[:200]}"

        first_sentence = re.split(r"(?<=[.!?])\s+", " ".join(lines))[0]
        if len(first_sentence) > 220:
            first_sentence = first_sentence[:220].rstrip() + "..."
        return f"Your clipboard holds {word_count} words across {len(lines)} line(s). Key summary: {first_sentence}"


class PersonalizedAdvisorService:
    """
    Generates tailored suggestions and recommendations based on the user's stored profile,
    recent conversations, workstation telemetry, time of day, and live local environment.
    """

    def __init__(self, memory_manager: Any = None, knowledge_engine: Any = None, briefing_service: Any = None):
        self.memory = memory_manager
        self.knowledge = knowledge_engine
        self.briefing = briefing_service

    def gather_profile(self) -> Dict[str, Any]:
        facts: Dict[str, str] = {}
        recent_topics: List[str] = []
        recent_assistant: List[str] = []

        if self.memory is not None:
            try:
                for m in self.memory.list_all_memories():
                    facts[m["key"].lower()] = str(m["value"])
            except Exception:
                pass
            try:
                for t in self.memory.get_recent_conversation(limit=14):
                    if t.get("role") == "user":
                        recent_topics.append(t.get("content", "").lower())
                    elif t.get("role") == "assistant":
                        recent_assistant.append(t.get("content", "").lower())
            except Exception:
                pass

        return {
            "facts": facts,
            "recent_topics": recent_topics,
            "recent_assistant": recent_assistant,
        }

    def format_profile_for_llm(self) -> str:
        """Builds a compact personalization summary for Cloud AI prompts."""
        prof = self.gather_profile()
        facts = prof["facts"]
        now = datetime.now()
        lines = [f"Current local time: {now.strftime('%A, %I:%M %p')}."]
        if facts:
            lines.append("User preferences & facts: " + "; ".join(f"{k}: {v}" for k, v in list(facts.items())[:12]))
        if prof["recent_topics"]:
            lines.append("Recent user topics: " + " | ".join(prof["recent_topics"][-5:]))
        return "\n".join(lines)

    @staticmethod
    def _pick_fresh(candidates: List[Tuple[str, str]], recent_assistant: List[str]) -> Tuple[str, str]:
        """Picks the first recommendation not recently mentioned in assistant turns."""
        joined_recent = " ".join(recent_assistant[-4:])
        for title, why in candidates:
            if title.lower() not in joined_recent:
                return title, why
        return candidates[0]

    def suggest(
        self,
        query: str,
        user_name: str = "Boss",
        allow_network: bool = True,
    ) -> Tuple[str, str]:
        """
        Produces a personalized suggestion tailored to the user.
        Returns (response_text, thought).
        """
        q_lower = (query or "").lower().strip()
        prof = self.gather_profile()
        facts = prof["facts"]
        recent_topics_text = " ".join(prof["recent_topics"])
        recent_assistant = prof["recent_assistant"]
        profile_Blob = " ".join(list(facts.values()) + prof["recent_topics"]).lower()

        now = datetime.now()
        hour = now.hour
        day_part = "morning" if hour < 12 else ("afternoon" if hour < 17 else ("evening" if hour < 22 else "late night"))

        city = facts.get("home city") or facts.get("city") or facts.get("location") or ""
        project = facts.get("current project") or facts.get("project") or ""
        occupation = facts.get("occupation") or facts.get("job") or ""
        fav_lang = facts.get("favorite programming language") or facts.get("favorite language") or ""
        fav_movie = facts.get("favorite movie") or facts.get("favorite movie genre") or facts.get("favorite genre") or ""
        fav_music = facts.get("favorite music") or facts.get("favorite music artist") or facts.get("favorite song") or ""
        hobby = facts.get("hobby") or facts.get("favorite hobby") or ""

        # 1. Outdoor / Weather / Wear / Walk / Commute Advice
        if re.search(r"\b(?:outside|walk|jog|run|wear|outfit|clothes|jacket|umbrella|go\s+out|picnic|trip\s+today)\b", q_lower):
            loc_target = city if city else "my current location"
            weather_txt = ""
            aqi_txt = ""
            if allow_network and self.knowledge is not None:
                try:
                    w = self.knowledge._try_weather(f"weather in {loc_target}")
                    if w:
                        weather_txt = w.text
                except Exception:
                    pass
                try:
                    a = self.knowledge._try_air_quality(f"air quality in {loc_target}")
                    if a:
                        aqi_txt = a.text
                except Exception:
                    pass

            advice_bits = []
            if aqi_txt:
                m_aqi = re.search(r"is\s+(\d+)", aqi_txt)
                aqi_num = int(m_aqi.group(1)) if m_aqi else 0
                if aqi_num > 150:
                    advice_bits.append("Air quality is currently unhealthy, so I recommend staying indoors or wearing an N95 mask if you must step out.")
                elif aqi_num > 100:
                    advice_bits.append("Air quality is moderate-to-sensitive, so keep strenuous outdoor exercise brief.")
                else:
                    advice_bits.append("Air quality looks good for heading outdoors.")
            if weather_txt:
                if any(r in weather_txt.lower() for r in ("rain", "drizzle", "shower", "thunderstorm")):
                    advice_bits.append("Carry an umbrella or waterproof jacket because rain is reported.")
                else:
                    m_temp = re.search(r"(-?\d+(?:\.\d+)?)\s*°\s*C", weather_txt)
                    if m_temp:
                        tc = float(m_temp.group(1))
                        if tc <= 14:
                            advice_bits.append(f"It's chilly at {tc}°C, so wear a warm jacket or layered clothing.")
                        elif tc >= 30:
                            advice_bits.append(f"It's warm at {tc}°C, so go with light breathable cotton and stay hydrated.")
                        else:
                            advice_bits.append(f"At {tc}°C, light comfortable layers are ideal.")

            if advice_bits:
                ctx = f" ({weather_txt} {aqi_txt})".strip()
                loc_note = f" for {city}" if city else ""
                return (
                    f"Based on current conditions{loc_note}, {user_name}: {' '.join(advice_bits)}{ctx}",
                    "Personalized Advisor: Evaluated live local weather and air quality against user request.",
                )

        # 2. Movies / Shows
        if re.search(r"\b(?:movie|film|series|show|watch|netflix)\b", q_lower):
            if any(k in profile_Blob for k in ("sci-fi", "scifi", "space", "ai", "quantum", "interstellar", "iron man", "stark", "tech", "python", "coding")):
                picks = [
                    ("Interstellar", "matches your interest in space, science, and deep storytelling"),
                    ("Ex Machina", "fits your interest in artificial intelligence and sharp sci-fi thrillers"),
                    ("The Martian", "combines engineering problem-solving with smart sci-fi optimism"),
                ]
            elif any(k in profile_Blob for k in ("action", "thriller", "marvel", "avenger")):
                picks = [
                    ("Iron Man", "matches the Stark-tech energy and fast-paced action you enjoy"),
                    ("Inception", "blends high-stakes action with clever layered storytelling"),
                    ("Edge of Tomorrow", "offers crisp sci-fi action with great pacing"),
                ]
            else:
                picks = [
                    ("The Social Network", "sharp, motivating, and great if you enjoy tech and building things"),
                    ("Inception", "an engaging mind-bending thriller for your " + day_part),
                    ("The Secret Life of Walter Mitty", "uplifting and visually refreshing"),
                ]
            title, why = self._pick_fresh(picks, recent_assistant)
            pref_note = f" (knowing your preference for {fav_movie})" if fav_movie else ""
            return (
                f"For you this {day_part}{pref_note}, {user_name}, I suggest watching '{title}' — it {why}. Tell me your favorite genre anytime to fine-tune future picks.",
                f"Personalized Advisor: Selected '{title}' aligned with user profile and recent topics.",
            )

        # 3. Music / Songs
        if re.search(r"\b(?:music|song|songs|playlist|listen|track|tracks)\b", q_lower):
            if fav_music:
                return (
                    f"Since you enjoy {fav_music}, {user_name}, I recommend queuing a {fav_music} mix or instrumental soundtrack for this {day_part}. Say 'Play {fav_music} on YouTube' whenever you're ready.",
                    f"Personalized Advisor: Tailored music recommendation to stored preference '{fav_music}'.",
                )
            if project or occupation or "code" in profile_Blob or "python" in profile_Blob:
                picks = [
                    ("Hans Zimmer Interstellar Focus Mix", "ideal deep-focus ambient music while you work"),
                    ("Lofi Synthwave Chill Beats", "keeps steady momentum without distracting lyrics"),
                ]
            else:
                picks = [
                    ("Acoustic Evening Mix", f"relaxed and balanced for a {day_part} reset"),
                    ("Atmospheric Electronic Chill", "smooth background energy for focus or unwinding"),
                ]
            title, why = self._pick_fresh(picks, recent_assistant)
            return (
                f"I'd suggest '{title}' for this {day_part}, {user_name} — {why}. Would you like me to play it on YouTube?",
                "Personalized Advisor: Recommended music matched to user's context and time of day.",
            )

        # 4. Books / Reading
        if re.search(r"\b(?:book|books|read|reading|novel)\b", q_lower):
            if any(k in profile_Blob for k in ("ai", "code", "python", "engineer", "developer", "tech", "friday", "project")):
                picks = [
                    ("Atomic Habits by James Clear", "practical systems for compounding daily engineering & personal progress"),
                    ("The Pragmatic Programmer", "timeless insights tailored to builders and software creators"),
                    ("Project Hail Mary by Andy Weir", "fun, science-driven fiction full of clever problem-solving"),
                ]
            else:
                picks = [
                    ("Atomic Habits by James Clear", "actionable and easy to apply right away"),
                    ("Deep Work by Cal Newport", "great for sharpening focus and creative output"),
                    ("The Alchemist by Paulo Coelho", "a short, inspiring read for any mood"),
                ]
            title, why = self._pick_fresh(picks, recent_assistant)
            return (
                f"I recommend '{title}', {user_name} — it offers {why}.",
                "Personalized Advisor: Matched book suggestion to user profile.",
            )

        # 5. Learning / Coding / Project Ideas
        if re.search(r"\b(?:learn|skill|project|build|coding|programming|career|tech\s+stack|app\s+idea)\b", q_lower):
            lang_hint = fav_lang or ("Python" if "python" in profile_Blob or not occupation else occupation)
            proj_ctx = f" alongside your work on {project}" if project else ""
            if "python" in lang_hint.lower() or "ai" in profile_Blob:
                picks = [
                    ("Build a Local RAG Document Assistant", f"pairs naturally with {lang_hint}{proj_ctx} using embeddings and local files"),
                    ("Create an Automated Daily Workflow Agent", f"sharpens your {lang_hint} automation and API orchestration skills"),
                    ("Experiment with Real-Time Voice/Vision Pipelines", "builds directly on multimodal AI engineering"),
                ]
            else:
                picks = [
                    ("Build a Full-Stack AI Productivity Dashboard", f"practical portfolio piece tailored to {lang_hint}{proj_ctx}"),
                    ("Automate a Repetitive Daily Task with Clean Tests", "high-leverage engineering practice"),
                ]
            title, why = self._pick_fresh(picks, recent_assistant)
            return (
                f"According to your background{proj_ctx}, {user_name}, I suggest: {title} — it {why}.",
                "Personalized Advisor: Synthesized technical/learning suggestion from user profile.",
            )

        # 6. Product / Real-World Buying Advice (enriched with user context + live knowledge)
        if re.search(r"\b(?:laptop|phone|smartphone|headphone|earbuds|monitor|keyboard|mouse|bike|car|gift)\b", q_lower):
            enriched = query
            if occupation and occupation.lower() not in q_lower:
                enriched = f"{query} for {occupation}"
            elif project and "laptop" in q_lower:
                enriched = f"{query} for {project}"
            if allow_network and self.knowledge is not None:
                k_ans = self.knowledge.answer(enriched)
                if k_ans and k_ans.text:
                    return (
                        f"Tailored for you{f' ({occupation})' if occupation else ''}, {user_name}: {k_ans.text}",
                        f"Personalized Advisor: Enriched recommendation query with user profile ('{enriched}').",
                    )

        # 7. General "What should I do?" / "Give me a suggestion according to me"
        notes: List[str] = []
        if self.briefing is not None:
            try:
                diag = self.briefing.get_system_diagnostics()
                if diag["ram_percent"] >= 85:
                    notes.append(f"Your system RAM is high ({diag['ram_percent']}%), so closing unused tabs or {diag.get('top_process') or 'heavy apps'} first would speed things up.")
            except Exception:
                pass

        if project:
            notes.append(f"Since you're working on {project}, this {day_part} is a great window to knock out one focused 25-minute milestone on it—I can set a timer if you'd like.")
        elif hobby:
            notes.append(f"Since you enjoy {hobby}, taking a short {day_part} session for {hobby} would be a great recharge.")
        elif occupation:
            notes.append(f"With your background in {occupation}, you could spend 20 minutes exploring a new tool or automating one repetitive task.")
        elif recent_topics_text:
            if any(w in recent_topics_text for w in ("air quality", "weather", "aqi")):
                notes.append("Earlier you checked local air quality/weather—if you're planning to step out, I can give you a quick outdoor readiness check.")
            elif any(w in recent_topics_text for w in ("image", "video", "qr")):
                notes.append("You've been experimenting with media creation—try asking me to generate an animated GIF or cinematic scene video.")

        if not notes:
            if hour < 12:
                notes.append("Start with a quick Daily Briefing to check local weather, AQI, and system health, then tackle your top priority for 25 minutes.")
            elif hour < 17:
                notes.append("Take a quick stretch break, hydrate, and focus on one concrete task—I can set a 25-minute Pomodoro timer for you.")
            else:
                notes.append("Unwind this evening with some ambient music, a good sci-fi film like Interstellar, or let me set tomorrow's reminders.")

        profile_Summary = []
        if city:
            profile_Summary.append(f"city: {city}")
        if occupation:
            profile_Summary.append(f"role: {occupation}")
        if project:
            profile_Summary.append(f"project: {project}")
        ctx_tag = f" (considering {', '.join(profile_Summary)})" if profile_Summary else ""

        return (
            f"Here is my suggestion for you{ctx_tag}, {user_name}: {' '.join(notes)} If you share more preferences—like 'My favorite hobby is photography'—my suggestions will adapt even more closely.",
            "Personalized Advisor: Generated tailored recommendation from user memory, time of day, and recent context.",
        )
