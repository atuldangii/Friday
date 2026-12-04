"""
Deliberative Reasoning & Conversational Intelligence Engine for FRIDAY AI.

Fulfills core user desires:
1. "More sensible and perform the task after thinking whether it's right or not":
   - Explicit deliberative thinking phase evaluating intent, safety, side-effects, and validity.
   - Rejects or warns against destructive/harmful actions (bulk deletion, sudden unwarned shutdown).
   - Rejects mathematically or physically impossible requests (division by zero, impossible actions).
2. "Remembers the conversation":
   - Multi-turn conversation awareness: tracks what user and FRIDAY said across recent turns.
   - Contextual reference resolution (e.g. "what did I just say?", "repeat that", "what were we talking about?").
   - Explicit memory storage & recall ("remember that my dog is Max" -> "what is my dog's name?").
3. "Communicate with it just like normal beings and respond accurately":
   - Natural human dialogue: small talk, Q&A, emotional empathy, MCU FRIDAY persona, advice.
   - NEVER blindly opens Chrome for conversational questions or chit-chat.
   - Accurately answers questions using cloud LLM (if configured) or rich offline conversational knowledge + instant background summaries.
"""

from datetime import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from config.settings import SettingsManager
from core.ambient_intelligence import (
    ClipboardIntelligenceService,
    PersonalizedAdvisorService,
    ReminderManager,
    WorkstationBriefingService,
)
from core.knowledge_engine import RealWorldKnowledgeEngine
from core.memory import MemoryManager
from core.utility_generator import UtilityGeneratorService


class DeliberationResult:
    """Represents the outcome of FRIDAY's thinking and decision phase."""

    def __init__(
        self,
        thought: str,
        is_sensible: bool,
        intent: str,  # "conversation" | "memory_store" | "memory_recall" | "desktop_action" | "unsafe_refusal"
        response_text: str = "",
        planned_command: str = "",
        risk_level: str = "LOW",
        memorize_data: Optional[Tuple[str, str]] = None,
    ):
        self.thought = thought
        self.is_sensible = is_sensible
        self.intent = intent
        self.response_text = response_text
        self.planned_command = planned_command
        self.risk_level = risk_level
        self.memorize_data = memorize_data


class DeliberativeReasoningEngine:
    """
    Central cognitive brain of FRIDAY AI.
    Deliberates before acting, maintains conversation memory, and communicates naturally.
    """

    def __init__(self, memory_manager: Optional[MemoryManager] = None):
        self.settings = SettingsManager()
        self.memory = memory_manager or MemoryManager()
        self.knowledge = RealWorldKnowledgeEngine()
        self.reminders = ReminderManager()
        self.briefing = WorkstationBriefingService(self.knowledge)
        self.clipboard = ClipboardIntelligenceService(self.knowledge)
        self.advisor = PersonalizedAdvisorService(self.memory, self.knowledge, self.briefing)

    def deliberate(self, user_text: str) -> DeliberationResult:
        """
        Main entry point for deliberative reasoning.
        Evaluates user intent, safety, sensibility, memory context, and conversational flow.
        """
        clean_text = user_text.strip()
        cmd_lower = clean_text.lower()
        user_name = self.settings.get("user_name", "Boss")

        # ── 1. Fetch Conversational & Memory Context ──────────────────────────
        recent_turns = self.memory.get_recent_conversation(limit=20)
        last_turn_user = self.memory.get_last_turn(role="user")
        last_turn_assistant = self.memory.get_last_turn(role="assistant")

        # ── 2. Sensibility Check: Destructive / Dangerous Operations ──────────
        unsafe_patterns = [
            (r"\b(?:delete|erase|wipe|format|destroy)\s+(?:everything|all\s+files|c:|system32|windows|disk|drive)\b",
             "Permanent system or data destruction is extremely dangerous and not sensible."),
            (r"\b(?:del|rmdir|rm)\s+[\/\\][sfq]\b",
             "Raw recursive deletion flags detected."),
            (r"\b(?:fork\s+bomb|crash\s+my\s+pc|kill\s+all\s+processes)\b",
             "Action intentionally seeks to crash or freeze the operating system."),
        ]
        for pat, reason in unsafe_patterns:
            if re.search(pat, cmd_lower):
                thought = f"Safety Evaluation: {reason} Request rejected to preserve system integrity."
                msg = f"Boss, I evaluated that request and cannot proceed. {reason} I'm designed to protect your workstation and data."
                return DeliberationResult(
                    thought=thought,
                    is_sensible=False,
                    intent="unsafe_refusal",
                    response_text=msg,
                    risk_level="HIGH",
                )

        # ── 3. Sensibility Check: Impossible / Undefined Requests ─────────────
        # Division by zero
        if re.search(r"(?:/|divided\s+by)\s*0(?:\.0+)?(?:\s|$|\b)", cmd_lower):
            thought = "Mathematical Evaluation: Division by zero is undefined in arithmetic."
            return DeliberationResult(
                thought=thought,
                is_sensible=False,
                intent="conversation",
                response_text=f"Boss, division by zero is mathematically undefined. You cannot divide a quantity into zero parts.",
            )

        # Physical impossibility beyond PC interface
        physical_impossible = ["make me a coffee", "cook food", "clean my room", "pour water", "fly me to", "drive my car"]
        if any(p in cmd_lower for p in physical_impossible):
            thought = "Capability Evaluation: Request requires physical robotics outside Windows desktop environment."
            return DeliberationResult(
                thought=thought,
                is_sensible=False,
                intent="conversation",
                response_text=f"I'd gladly do that for you, {user_name}, but my systems are currently limited to your Windows workstation. Let me know if you need anything on your PC, like playing music or taking notes.",
            )

        # ── 4. Conversation Memory Queries ("Remembers the conversation") ──────
        # 0. Topic-specific recall from earlier conversations
        # e.g. "what did we talk about air quality?", "what did you tell me about tesla?",
        #      "do you remember when I asked about qr code?", "what was the password you generated?"
        topic_recall_match = re.search(
            r"(?:what\s+did\s+(?:we|you|i)\s+(?:talk|talking|discuss|say|ask|tell\s+me)\s+(?:earlier\s+)?about|"
            r"do\s+you\s+remember\s+(?:when\s+(?:we|i)\s+(?:talked|discussed|asked)|what\s+(?:i|we)\s+(?:said|asked|talked)|my\s+question)\s+about|"
            r"what\s+was\s+(?:the|that)\s+(.+?)\s+(?:you|we)\s+(?:gave|told|generated|created|found|calculated|mentioned))\s*(.+)?",
            cmd_lower,
        )
        if topic_recall_match:
            g2 = (topic_recall_match.group(2) or "").strip(" ?.!")
            g1 = (topic_recall_match.group(1) or "").strip(" ?.!")
            topic = g2 or g1
            non_topics = {"earlier", "before", "earlier today", "previously", "last time", "so far", "today", "yesterday"}
            if topic and len(topic) >= 2 and topic not in non_topics:
                matches = self.memory.search_conversation_history(topic, limit=5)
                if matches:
                    top = matches[0]
                    pair = self.memory.get_turn_pair_around(top["id"])
                    snippets = []
                    for pt in pair:
                        role_lbl = "You" if pt["role"] == "user" else "I"
                        txt = pt["content"]
                        if len(txt) > 220:
                            txt = txt[:220].rstrip() + "..."
                        snippets.append(f"{role_lbl}: \"{txt}\"")
                    return DeliberationResult(
                        thought=f"Memory Search: Located earlier conversation turns matching '{topic}'.",
                        is_sensible=True,
                        intent="conversation",
                        response_text=f"Yes, {user_name}. Earlier regarding {topic} — " + " | ".join(snippets),
                    )
                return DeliberationResult(
                    thought=f"Memory Search: No stored conversation found for '{topic}'.",
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"I checked our conversation history, {user_name}, and I don't have a record of us discussing '{topic}' yet.",
                )

        # A. Repeat what FRIDAY just said
        if any(p in cmd_lower for p in [
            "repeat that", "what did you just say", "say that again", "what did you say",
            "repeat what you said", "can you repeat that", "repeat that please", "say again",
            "what was that", "pardon"
        ]):
            thought = "Memory Query: User requested repetition of previous assistant message."
            if last_turn_assistant and last_turn_assistant.get("content"):
                prev_msg = last_turn_assistant["content"]
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"I said: \"{prev_msg}\", {user_name}.",
                )
            else:
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"I haven't said anything yet in this session, {user_name}.",
                )

        # B. What did the user just say / ask?
        if any(p in cmd_lower for p in [
            "what did i just say", "what did i say", "what was my last question",
            "what did i ask you", "what did i ask", "what did i tell you",
            "what was my last command", "repeat what i said", "do you remember what i said",
            "what was my last statement", "what did i ask earlier"
        ]):
            thought = "Memory Query: User asking to recall their previous input."
            if last_turn_user and last_turn_user.get("content"):
                prev_user_msg = last_turn_user["content"]
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"Before this, you said: \"{prev_user_msg}\", {user_name}.",
                )
            else:
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"This is our first interaction in this session, {user_name}.",
                )

        # C. Summary of earlier / recent conversation
        if any(p in cmd_lower for p in [
            "what were we talking about", "summarize our conversation", "what have we talked about",
            "what did we talk about", "what did we discuss", "conversation history", "recap our conversation",
            "earlier conversation", "previous conversation", "remember our conversation",
            "remember what we talked", "what have i asked", "refresh my memory"
        ]):
            thought = "Memory Query: Synthesizing recent and earlier conversation history."
            if recent_turns and len(recent_turns) > 1:
                window = recent_turns[-8:]
                topics = []
                for t in window:
                    role_lbl = "You" if t["role"] == "user" else "FRIDAY"
                    c = t["content"].strip()
                    if len(c) > 150:
                        c = c[:150].rstrip() + "..."
                    topics.append(f"{role_lbl}: {c}")
                summary = " | ".join(topics)
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"Here is what we covered earlier, {user_name}: {summary}",
                )
            else:
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="conversation",
                    response_text=f"We just started talking, {user_name}. How can I help you right now?",
                )

        # D. Explicit & Implicit Memory Store
        store_match = re.search(
            r"^(?:hey\s+friday\s*,\s*|friday\s*,\s*)?remember\s+(?:that\s+)?(?:my\s+)?(.+?)\s+(?:is|are|=|was|likes?|loves?)\s+(.+)$",
            cmd_lower,
        )
        if store_match:
            key = store_match.group(1).strip()
            val = store_match.group(2).strip()
            thought = f"Memory Storage: Committing fact to persistent memory: '{key}' = '{val}'."
            self.memory.store_fact(key, val)
            return DeliberationResult(
                thought=thought,
                is_sensible=True,
                intent="memory_store",
                response_text=f"Got it, {user_name}. I've committed that to memory: {key} is {val}.",
                memorize_data=(key, val),
            )

        # Implicit personal facts in natural speech (only declarative statements, never questions)
        if not cmd_lower.endswith("?") and not re.match(r"^(?:what|who|where|when|why|how|do\s+you)\b", cmd_lower):
            implicit_patterns = [
                (r"^(?:my\s+name\s+is|call\s+me)\s+([a-zA-Z][a-zA-Z\s]{1,30})$", "name"),
                (r"^(?:i\s+live\s+in|i\s+am\s+from|i\'m\s+from)\s+([a-zA-Z][a-zA-Z\s,]{1,40})$", "home city"),
                (r"^(?:i\s+am\s+working\s+on|i\'m\s+working\s+on)\s+(.{2,60})$", "current project"),
                (r"^(?:i\s+work\s+as\s+(?:a|an)?\s*)(.{2,45})$", "occupation"),
                (r"^my\s+(?:favorite|favourite)\s+([a-zA-Z\s]{2,30}?)\s+is\s+(.{1,60})$", None),
            ]
            for pat, fixed_key in implicit_patterns:
                m_imp = re.match(pat, clean_text, flags=re.IGNORECASE)
                if m_imp:
                    if fixed_key is None:
                        key = f"favorite {m_imp.group(1).strip().lower()}"
                        val = m_imp.group(2).strip(" .!")
                    else:
                        key = fixed_key
                        val = m_imp.group(1).strip(" .!")
                    self.memory.store_fact(key, val)
                    return DeliberationResult(
                        thought=f"Implicit Memory Storage: Learned '{key}' = '{val}' from conversation.",
                        is_sensible=True,
                        intent="memory_store",
                        response_text=f"Got it, {user_name}. I'll remember that your {key} is {val}.",
                        memorize_data=(key, val),
                    )

        # E. Explicit Memory Recall: "Do you remember [X]?" / "What is my [X]?" / "Where do I live?"
        recall_match = re.search(
            r"^(?:do\s+you\s+remember\s+(?:what\s+is\s+my\s+|my\s+)?|what\s+is\s+my\s+|what\'s\s+my\s+|who\s+is\s+my\s+|tell\s+me\s+my\s+)(.+?)[\?\.]*$",
            cmd_lower,
        )
        which_match = re.search(
            r"^(?:which|what)\s+(.+?)\s+do\s+i\s+(?:have|drive|like|own|use)[\?\.]*$",
            cmd_lower,
        )
        personal_alias_key = None
        if re.search(r"\b(?:where\s+do\s+i\s+live|where\s+am\s+i\s+from|what\s+is\s+my\s+home\s+city)\b", cmd_lower):
            personal_alias_key = "home city"
        elif re.search(r"\b(?:what\s+am\s+i\s+working\s+on|what\s+is\s+my\s+project)\b", cmd_lower):
            personal_alias_key = "current project"
        elif re.search(r"\b(?:what\s+do\s+i\s+do|what\s+is\s+my\s+job|what\s+is\s+my\s+occupation)\b", cmd_lower):
            personal_alias_key = "occupation"

        matched_search_key = personal_alias_key
        if not matched_search_key and recall_match:
            matched_search_key = recall_match.group(1).strip()
        elif not matched_search_key and which_match:
            matched_search_key = which_match.group(1).strip()

        if matched_search_key:
            search_key = matched_search_key
            val = self.memory.recall_fact(search_key)
            if not val:
                related = self.memory.find_related_facts(search_key)
                if related:
                    val = related[0]["value"]
                    search_key = related[0]["key"]

            if val:
                thought = f"Memory Recall: Retrieved stored fact for '{search_key}'."
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="memory_recall",
                    response_text=f"You told me that your {search_key} is {val}, {user_name}.",
                )
            elif any(w in search_key for w in ("favorite", "favourite", "name", "car", "project", "home city", "occupation")):
                thought = f"Memory Recall: No stored record found for '{search_key}'."
                return DeliberationResult(
                    thought=thought,
                    is_sensible=True,
                    intent="memory_recall",
                    response_text=f"I don't have a record of your {search_key} yet, {user_name}. Tell me: 'Remember that my {search_key} is ...', and I'll keep it stored.",
                )

        # ── 5a. Ambient & Proactive Features (Reminders, Briefing, Clipboard) ─
        # 1. Background Timers & Reminders
        if re.search(r"\b(?:list|show|what\s+are)\s+(?:my\s+)?(?:active\s+)?(?:reminders|timers)\b", cmd_lower):
            active = self.reminders.list_active()
            if not active:
                msg = f"You have no active reminders or timers right now, {user_name}."
            else:
                lines = [f"{r['message']} (at {r['trigger_at']})" for r in active]
                msg = f"Active reminders: {'; '.join(lines)}."
            return DeliberationResult(
                thought="Reminder Manager: Listed active scheduled reminders.",
                is_sensible=True,
                intent="conversation",
                response_text=msg,
            )

        if re.search(r"\b(?:cancel|clear|delete|stop)\s+(?:all\s+)?(?:my\s+)?(?:reminders|timers)\b", cmd_lower):
            cleared = self.reminders.cancel_all()
            msg = f"Cancelled {cleared} active reminder(s), {user_name}." if cleared else f"There were no active reminders to cancel, {user_name}."
            return DeliberationResult(
                thought="Reminder Manager: Cleared scheduled background timers.",
                is_sensible=True,
                intent="conversation",
                response_text=msg,
            )

        rem_scheduled = self.reminders.schedule_from_text(clean_text)
        if rem_scheduled:
            _, delay_str, task_msg = rem_scheduled
            return DeliberationResult(
                thought=f"Reminder Manager: Scheduled non-blocking timer for '{task_msg}' in {delay_str}.",
                is_sensible=True,
                intent="conversation",
                response_text=f"Reminder set, {user_name}. I will notify you in {delay_str}: {task_msg}.",
            )

        # 2. Executive Morning / Status Briefing & Battery / Diagnostics
        if re.search(
            r"\b(?:morning\s+briefing|daily\s+briefing|status\s+briefing|give\s+me\s+(?:a\s+)?briefing|"
            r"full\s+diagnostics|system\s+diagnostics|workstation\s+report|status\s+report)\b",
            cmd_lower,
        ):
            summary = self.briefing.generate_briefing(
                user_name=user_name,
                include_environment=True,
                active_reminders_count=len(self.reminders.list_active()),
            )
            return DeliberationResult(
                thought="Workstation Briefing: Synthesized live PC telemetry and local environmental conditions.",
                is_sensible=True,
                intent="conversation",
                response_text=summary,
            )

        if re.search(r"\b(?:battery\s+(?:level|status|percentage)|how\s+much\s+battery|what(?:\'s|\s+is)\s+using\s+(?:my\s+)?(?:ram|memory))\b", cmd_lower):
            diag = self.briefing.get_system_diagnostics()
            if "battery" in cmd_lower:
                bat_msg = f"Your battery is at {diag['battery']}." if diag["battery"] else "No battery sensor was detected on this desktop."
                return DeliberationResult(
                    thought="Power Telemetry: Read real-time battery state.",
                    is_sensible=True,
                    intent="conversation",
                    response_text=bat_msg,
                )
            top = diag["top_process"] or "system processes"
            return DeliberationResult(
                thought="Memory Telemetry: Identified highest memory-consuming process.",
                is_sensible=True,
                intent="conversation",
                response_text=f"System RAM is at {diag['ram_percent']}% ({diag['ram_used_gb']} of {diag['ram_total_gb']} GB). The highest memory consumer is {top}.",
            )

        # 3. Live Clipboard Intelligence (skip if asking to generate QR code from clipboard)
        if re.search(r"\b(?:clipboard|what\s+i\s+copied|what\s+did\s+i\s+copy)\b", cmd_lower) and not re.search(r"\bqr\s*code\b", cmd_lower):
            clip_ans = self.clipboard.analyze_clipboard(cmd_lower)
            return DeliberationResult(
                thought="Clipboard Intelligence: Analyzed current Windows clipboard content directly.",
                is_sensible=True,
                intent="conversation",
                response_text=clip_ans,
            )

        # 4. Instant Utility Generation (passwords, PINs, UUIDs, random numbers, coin/dice, hex colors)
        util_res = UtilityGeneratorService.try_instant_utility(clean_text)
        if util_res:
            util_text, util_thought = util_res
            return DeliberationResult(
                thought=util_thought,
                is_sensible=True,
                intent="conversation",
                response_text=util_text,
            )

        # ── 5b. Explicit Desktop Commands ─────────────────────────────────────
        # Guard: questions like "how do I open task manager?" or "what is Google Chrome?"
        # should be answered directly by FRIDAY rather than launching apps or browsers.
        is_informational_question = bool(
            re.match(
                r"^(?:what\s+(?:is|are|was|were)|who\s+(?:is|was|are|were)|"
                r"why\s+(?:is|are|do|does|did|was|were)|"
                r"when\s+(?:is|was|did|were)|where\s+(?:is|are|was|am)|"
                r"how\s+(?:does|do|did|is|are|to|can\s+i|many|much|far|tall|old|long)|"
                r"explain|define|tell\s+me\s+(?:the|a|an|how|why|what|who|when|where|if|whether|about)|"
                r"give\s+me\s+(?:the|a|an|info)|check\s+(?:the\s+)?(?:weather|aqi|air\s+quality|temperature|time\s+in))\b",
                cmd_lower,
            )
        )
        is_screen_or_math = bool(
            re.search(
                r"\b(?:on\s+my\s+screen|displayed\s+on\s+my\s+screen|analyze\s+my\s+screen|look\s+at\s+my\s+screen)\b"
                r"|\b(?:what\s+is|what\'s)\s+[0-9]+(?:\.[0-9]+)?\s*[\+\-\*\/x]\s*[0-9]+",
                cmd_lower,
            )
        )

        is_creation_request = bool(
            (re.search(r"\bqr\s*code\b", cmd_lower) and re.search(r"\b(?:generate|create|make|give|provide|show|build|draw)\b", cmd_lower))
            or (re.search(r"\b(?:video|clip|animation|gif)\b", cmd_lower) and re.search(r"\b(?:generate|create|make|give|provide|render|produce|animate)\b", cmd_lower))
            or (
                re.search(r"\b(?:image|images|wallpaper|gradient|picture|pictures|photo|photos|pic|pics|artwork|drawing|sketch)\b", cmd_lower)
                and re.search(r"\b(?:generate|create|make|give|provide|draw|render|show|find)\b", cmd_lower)
                and "screen" not in cmd_lower
            )
        )

        # Explicit app launch & automation patterns
        app_patterns = [
            r"\b(?:open|launch|start|run)\s+(?:the\s+)?(chrome|google chrome|edge|microsoft edge|firefox|notepad|calculator|calc|paint|cmd|command prompt|powershell|task manager|explorer|settings)\b",
            r"\b(?:go to|open|visit)\s+(?:https?:\/\/|[a-z0-9\-]+\.(?:com|org|net|io|edu|gov))\b",
            r"\b(?:open|launch)\s+youtube\b",
            r"\b(?:play\s+.+\s+on\s+youtube|search\s+youtube\s+for)\b",
            r"\b(?:open|explore)\s+(?:downloads|documents|desktop|pictures|music|videos)\b",
            r"\b(?:find|search\s+for)\s+(?:my\s+)?(?:file|document|resume)\b",
            r"\b(?:organize|sort)\s+(?:my\s+)?(?:downloads|documents|desktop)\b",
            r"\b(?:take\s+a\s+screenshot|capture\s+screen|analyze\s+my\s+screen|what(?:\s+is|\'s)\s+on\s+my\s+screen|explain\s+what\s+is\s+displayed\s+on\s+my\s+screen|explain\s+my\s+screen|look\s+at\s+my\s+screen)\b",
            r"\b(?:shut\s*down|restart|sleep|lock|hibernate)\s+(?:my\s+)?(?:computer|pc|system|workstation|laptop)\b",
            r"^(?:mute|unmute|pause|resume|next\s+track|previous\s+track|prev\s+track|volume\s+up|volume\s+down)\b|\b(?:pause|stop|resume|mute|unmute)\s+(?:the\s+)?(?:video|music|audio|sound|playback|youtube|track|song)\b|^play\s+(?!chess\b|a\s+game\b).+",
            r"^(?:please\s+|can\s+you\s+)?(?:calculate|compute)\b|\b(?:calculate|compute)\s+[0-9\(]",
            r"\b(?:what is)\s+[0-9]+(?:\.[0-9]+)?\s*[\+\-\*\/x]\s*[0-9]+",
            r"\b(?:write|draft|type)\s+(?:a\s+)?(?:short\s+)?note\b",
            r"\b(?:generate|create|make|give|provide|show|build|draw)\b.*\bqr\s*code\b",
            r"\b(?:generate|create|make|give|provide|render|produce|animate)\b.*\b(?:video|clip|animation|gif)\b",
            r"\b(?:generate|create|make|give|provide|draw|render|show|find)\b.*\b(?:image|images|wallpaper|gradient|picture|pictures|photo|photos|pic|pics|artwork|drawing|sketch)\b",
        ]
        is_explicit_desktop_action = is_creation_request or (
            (not is_informational_question or is_screen_or_math)
            and any(re.search(pat, cmd_lower) for pat in app_patterns)
        )

        if is_explicit_desktop_action:
            thought = f"Task Planning: User issued a specific desktop automation command: '{clean_text}'. Sensibility verified; proceeding with execution."
            return DeliberationResult(
                thought=thought,
                is_sensible=True,
                intent="desktop_action",
                planned_command=clean_text,
            )

        # Explicit Web Search Request (only when user asks to search/google/look up)
        search_match = re.search(
            r"^(?:search\s+(?:the\s+web|google|online|internet)\s+for|google|look\s+up\s+on\s+google)\s+(.+)$",
            cmd_lower,
        )
        if search_match:
            q = search_match.group(1).strip()
            thought = f"Task Planning: User explicitly requested an online search for '{q}' in Google Chrome."
            return DeliberationResult(
                thought=thought,
                is_sensible=True,
                intent="desktop_action",
                planned_command=f"search Google for {q}",
            )

        # ── 6. Human-like Communication & Dialogue ("Talk like normal beings") ─
        # When user asks conversational questions, talks to FRIDAY, or makes inquiries:
        # We handle it with rich dialogue WITHOUT launching Chrome!

        # Try Cloud LLM first if configured
        cloud_response = self._try_cloud_llm_chat(clean_text, recent_turns, user_name)
        if cloud_response:
            thought, reply = cloud_response
            return DeliberationResult(
                thought=thought,
                is_sensible=True,
                intent="conversation",
                response_text=reply,
            )

        # Otherwise use FRIDAY's built-in intelligent conversational brain
        local_thought, local_reply = self._generate_local_human_response(clean_text, user_name, recent_turns)
        return DeliberationResult(
            thought=local_thought,
            is_sensible=True,
            intent="conversation",
            response_text=local_reply,
        )

    # ── Cloud LLM Natural Dialogue ─────────────────────────────────────────────

    def _try_cloud_llm_chat(
        self,
        prompt: str,
        history: List[Dict[str, Any]],
        user_name: str,
    ) -> Optional[Tuple[str, str]]:
        """Queries Gemini or OpenAI for natural, intelligent, conversational dialogue."""
        from ai.cloud_model import CloudAIClient
        client = CloudAIClient()
        if not client.is_configured():
            return None

        provider = self.settings.get("ai.provider", "gemini")
        history_context = "\n".join([f"{t['role'].capitalize()}: {t['content']}" for t in history[-10:]])
        stored_facts = self.memory.list_all_memories()[:8]
        facts_context = ""
        if stored_facts:
            facts_str = "; ".join([f"{f['key']}: {f['value']}" for f in stored_facts])
            facts_context = f"\n\nStored user memory facts:\n{facts_str}"

        system_instruction = (
            f"You are FRIDAY (Female Replacement Intelligent Digital Assistant Youth), inspired by Tony Stark's MCU AI assistant. "
            f"You address the user as '{user_name}'. You speak with a mature, calm, authoritative, loyal, and intelligent persona. "
            f"You communicate naturally just like a human being: conversational, articulate, accurate, engaging, and witty. "
            f"Use the conversation history and stored user memory facts when relevant. "
            f"Do not mention that you are a language model. Output a JSON object with two fields:\n"
            f'{{"thought": "Your internal reasoning about what the user wants and how to answer sensibly", "response_text": "Your spoken conversational response"}}\n'
            f"Keep responses natural, helpful, and concise for spoken voice delivery (1-3 sentences unless more detail is requested)."
        )

        live_context = ""
        if re.search(
            r"\b(?:weather|temperature|forecast|air\s+quality|aqi|pollution|my\s+.*location|where\s+am\s+i|"
            r"price|cost|rate|current|latest|today|now|time\s+in|"
            r"exchange\s+rate|convert\s+\d|score|winner|news|2025|2026)\b",
            prompt.lower(),
        ):
            live_snippet = self.knowledge.get_live_context_snippet(prompt)
            if live_snippet:
                live_context = f"\n\nReal-time background knowledge:\n{live_snippet}"

        profile_context = self.advisor.format_profile_for_llm()
        full_prompt = (
            f"User personalization context:\n{profile_context}\n\n"
            f"Recent conversation:\n{history_context}{facts_context}{live_context}\n\nUser: {prompt}"
        )

        try:
            if provider == "gemini":
                from google import genai
                from google.genai import types
                api_key = self.settings.get("ai.gemini_api_key") or os.getenv("GEMINI_API_KEY")
                model_name = self.settings.get("ai.gemini_model", "gemini-2.5-flash")
                g_client = genai.Client(api_key=api_key)
                res = g_client.models.generate_content(
                    model=model_name,
                    contents=full_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.7,
                        response_mime_type="application/json",
                    ),
                )
                if res and res.text:
                    data = json.loads(res.text.strip())
                    return data.get("thought", "Cognitive evaluation complete."), data.get("response_text", "")
            elif provider == "openai":
                import requests
                api_key = self.settings.get("ai.openai_api_key") or os.getenv("OPENAI_API_KEY")
                base_url = self.settings.get("ai.openai_base_url", "https://api.openai.com/v1").rstrip("/")
                model_name = self.settings.get("ai.openai_model", "gpt-4o")
                headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                payload = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": full_prompt},
                    ],
                    "temperature": 0.7,
                    "response_format": {"type": "json_object"},
                }
                resp = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=8)
                if resp.status_code == 200:
                    data = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(data.strip())
                    return parsed.get("thought", "Cognitive evaluation complete."), parsed.get("response_text", "")
        except Exception:
            pass

        return None

    # ── Local High-Intelligence Conversational Brain (Offline Capable) ─────────

    def _generate_local_human_response(
        self,
        prompt: str,
        user_name: str,
        history: List[Dict[str, Any]],
    ) -> Tuple[str, str]:
        """
        Comprehensive built-in conversational brain for realistic, human-like dialogue.
        Understands small talk, feelings, identity, system state, philosophy, and Q&A.
        Fetches instant encyclopedic knowledge in background when needed without opening Chrome.
        """
        p_lower = prompt.lower().strip()

        # ── A. Greetings & Well-being
        # 1. Wake word direct greeting ("Hey Friday" -> "Hello Boss, what can I do for you?")
        if p_lower in [
            "hey friday", "hi friday", "hello friday", "ok friday", "okay friday",
            "friday", "hey friday.", "hi friday.", "hello friday."
        ]:
            thought = "Conversational dialogue: Responsive wake greeting acknowledgment."
            return (
                thought,
                f"Hello {user_name}, what can I do for you?",
            )

        # 2. Inquiring about operational state & how FRIDAY is feeling / doing
        feeling_patterns = [
            r"\bhow\s+(?:are|r)\s+(?:you|u)\b",
            r"\bhow(?:\'re|\s+are)\s+(?:you|u)\s+(?:feeling|felling|doing)\b",
            r"\bhow\s+do\s+(?:you|u)\s+feel\b",
            r"\b(?:are|r)\s+(?:you|u)\s+(?:feeling|felling|doing|okay|ok)\b",
            r"\bhow(?:\'s|\s+is)\s+(?:it\s+going|everything|your\s+day|life)\b",
            r"\bhow\s+do\s+you\s+do\b",
            r"\b(?:feeling|felling)\b",
        ]
        if any(re.search(pat, p_lower) for pat in feeling_patterns):
            thought = "Conversational dialogue: Inquiring about assistant's operational state."
            return (
                thought,
                f"I'm functioning at peak performance, {user_name}. Background listening is active, memory buffers are clear, and I'm ready to assist you.",
            )

        # 3. Generic greetings (word-boundary safe so "hi-fi" or "heydrich" doesn't trigger)
        if re.match(r"^(?:hello|hi|hey|good\s+morning|good\s+evening|good\s+afternoon)\b", p_lower):
            thought = "Conversational dialogue: Warm, authoritative greeting."
            return (
                thought,
                f"Greetings, {user_name}. All systems are optimal and running at full efficiency. How are you doing today?",
            )

        is_knowledge_q = bool(
            re.match(
                r"^(?:what|who|why|when|where|how|explain|define|tell\s+me|give\s+me|check|convert|calculate|suggest|recommend|should\s+i|which)\b",
                p_lower,
            )
        )

        # ── A2. Personalized Suggestions & Recommendations ("According to me")
        if re.search(
            r"\b(?:suggest|suggestion|suggestions|recommend|recommendation|recommendations|advise|advice)\b"
            r"|\b(?:what\s+should\s+i|which\s+(?:one|movie|book|song|language|project|laptop|phone)\s+should\s+i|"
            r"should\s+i\s+(?:go|wear|carry|watch|learn|build)|according\s+to\s+me|based\s+on\s+my|"
            r"i\'m\s+bored|i\s+am\s+bored)\b",
            p_lower,
        ):
            reply, thought = self.advisor.suggest(prompt, user_name=user_name)
            return (thought, reply)

        # ── B. Emotional Empathy & User Feelings (skip when user is asking a factual question)
        if not is_knowledge_q and any(re.search(rf"\b{w}\b", p_lower) for w in ["tired", "exhausted", "sleepy", "drained"]):
            thought = "Empathetic dialogue: Recognizing user fatigue."
            return (
                thought,
                f"It sounds like you've been putting in hard work today, {user_name}. Consider taking a short break or letting me play some calming ambient music on YouTube.",
            )

        if not is_knowledge_q and any(re.search(rf"\b{w}\b", p_lower) for w in ["stressed", "overwhelmed", "anxious", "frustrated", "angry", "sad"]):
            thought = "Empathetic dialogue: Providing reassurance and composure."
            return (
                thought,
                f"Take a deep breath, {user_name}. Whatever you're dealing with, we'll tackle it step by step. I'm here to handle the repetitive desktop tasks so you can focus.",
            )

        if not is_knowledge_q and any(re.search(rf"\b{w}\b", p_lower) for w in ["happy", "great", "awesome", "excited", "good day", "feeling good"]):
            thought = "Conversational dialogue: Positive reinforcement."
            return (
                thought,
                f"That's fantastic to hear, {user_name}! Let's keep that momentum going. What project or task are we tackling next?",
            )

        # ── C. Gratitude & Courtesy
        if not is_knowledge_q and any(re.search(rf"\b{w}\b", p_lower) for w in ["thank you", "thanks", "appreciate it", "good job", "well done"]):
            thought = "Conversational courtesy: Acknowledging user gratitude."
            return (
                thought,
                f"Always at your service, {user_name}. It's what I was engineered for.",
            )

        if any(p in p_lower for p in ["who are you", "what are you", "what is your name", "tell me about yourself"]):
            thought = "Identity Inquiry: Explaining FRIDAY's architecture and purpose."
            return (
                thought,
                f"I am FRIDAY—your personal AI desktop assistant for Windows 11. I manage your applications, write notes, answer real-world questions directly, safeguard your files, and keep our conversations in active memory.",
            )

        if any(p in p_lower for p in ["who made you", "who created you", "who is your developer", "who built you"]):
            thought = "Identity Inquiry: Acknowledging developer origin."
            return (
                thought,
                f"I was created as an advanced, autonomous desktop assistant inspired by Tony Stark's FRIDAY system, engineered to provide seamless voice automation and intelligence across Windows 11.",
            )

        # ── D. Humor & Witty Banter
        if any(w in p_lower for w in ["tell me a joke", "make me laugh", "say something funny"]):
            thought = "Humor Generation: Sharing a tech-themed joke."
            jokes = [
                "Why do programmers prefer dark mode? Because light attracts bugs.",
                "There are 10 types of people in the world: those who understand binary, and those who don't.",
                "Why was the computer cold? Because it left its Windows open.",
            ]
            import random
            return (thought, f"{random.choice(jokes)} Hope that brings a smile to your face, {user_name}.")

        # ── E. Local System Information Questions (Spoken accurately without browser)
        has_location_time = bool(re.search(r"\btime\s+(?:in|at)\s+[a-z]+", p_lower))
        if not has_location_time and any(w in p_lower for w in ["what time is it", "current time", "what's the time", "tell me the time"]):
            now_t = datetime.now().strftime("%I:%M %p")
            thought = "System Query: Current local time."
            return (thought, f"It is currently {now_t}, {user_name}.")

        if any(w in p_lower for w in ["what day is it", "what's today's date", "what is the date", "today's date"]):
            now_d = datetime.now().strftime("%A, %B %d, %Y")
            thought = "System Query: Current calendar date."
            return (thought, f"Today is {now_d}, {user_name}.")

        if any(w in p_lower for w in ["system status", "computer status", "how is my pc", "system health", "cpu load"]):
            import psutil
            cpu = psutil.cpu_percent(interval=0.1)
            mem = psutil.virtual_memory().percent
            thought = "System Diagnostics: Real-time CPU and memory telemetry."
            return (thought, f"All systems are green, {user_name}. CPU utilization is at {cpu}%, and system memory is at {mem}%.")

        # ── F. Self-Contained Real-World Knowledge Synthesis (Never opens browser)
        knowledge_ans = self.knowledge.answer(prompt, history=history)
        if knowledge_ans and knowledge_ans.text:
            thought = knowledge_ans.thought or f"Knowledge Synthesis: Answered '{prompt}' directly without opening a browser."
            return (thought, knowledge_ans.text)

        # ── G. Honest Fallback (Never launches Chrome uninvited)
        thought = f"Conversational reflection: No offline or live snippet matched '{prompt}'."
        return (
            thought,
            f"I couldn't retrieve an answer for '{prompt}' right now, {user_name}. Make sure your internet connection is active or add a Gemini API key in Settings for full reasoning.",
        )

    # ── Instant Knowledge Synthesizer (Backwards-compatible wrapper) ─────────

    def _fetch_instant_knowledge(self, query: str) -> Optional[str]:
        """
        Fetches an authoritative concise summary of real-world knowledge in the background.
        Never opens a browser window; returns clean spoken prose.
        """
        ans = self.knowledge.answer(query)
        return ans.text if ans else None
