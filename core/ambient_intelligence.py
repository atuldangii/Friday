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
