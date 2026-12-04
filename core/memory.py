"""
Memory and Personalization Engine for FRIDAY AI.
Stores facts, preferences, multi-turn conversation history, and action history in a local SQLite database.
"""

import json
from pathlib import Path
import re
import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config.constants import MEMORY_DB_FILE

_MEMORY_STOP_WORDS = {
    "what", "did", "we", "you", "i", "me", "my", "our", "the", "a", "an",
    "talk", "talking", "discuss", "discussed", "say", "said", "ask", "asked",
    "tell", "told", "about", "earlier", "before", "remember", "when", "was",
    "were", "is", "are", "have", "had", "do", "does", "that", "this", "for",
    "in", "on", "at", "to", "of", "and", "or", "with", "from", "please",
}


class MemoryManager:
    _instance = None
    _lock = threading.RLock()

    def __new__(cls, db_file: Optional[Path] = None):
        if db_file is not None:
            inst = super(MemoryManager, cls).__new__(cls)
            inst._db_file = Path(db_file)
            inst._init_db()
            return inst
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(MemoryManager, cls).__new__(cls)
                cls._instance._db_file = MEMORY_DB_FILE
                cls._instance._init_db()
            return cls._instance

    def _connect(self) -> sqlite3.Connection:
        db_path = getattr(self, "_db_file", MEMORY_DB_FILE)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(db_path)

    def _init_db(self):
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()

            # Key-Value preferences and user facts
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL UNIQUE,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

            # Frequent command / interaction history
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS interaction_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    command TEXT NOT NULL,
                    action_taken TEXT,
                    created_at TEXT NOT NULL
                )
            """)

            # Multi-turn conversation history with reasoning thoughts
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    thought TEXT,
                    action_type TEXT,
                    created_at TEXT NOT NULL
                )
            """)

            conn.commit()
            conn.close()

    def set_memory(self, category: str, key: str, value: Any):
        """Saves or updates a memory item."""
        with self._lock:
            val_str = json.dumps(value) if not isinstance(value, str) else value
            now = datetime.now().isoformat()
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO user_memory (category, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    category=excluded.category,
                    value=excluded.value,
                    updated_at=excluded.updated_at
            """, (category, key.strip().lower(), val_str, now))
            conn.commit()
            conn.close()

    def get_memory(self, key: str, default: Any = None) -> Any:
        """Retrieves a memory item by key."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM user_memory WHERE key = ?", (key.strip().lower(),))
            row = cursor.fetchone()
            conn.close()
            if row:
                try:
                    return json.loads(row[0])
                except Exception:
                    return row[0]
            return default

    def delete_memory(self, key: str) -> bool:
        """Deletes a specific memory item."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM user_memory WHERE key = ?", (key.strip().lower(),))
            deleted = cursor.rowcount > 0
            conn.commit()
            conn.close()
            return deleted

    def list_all_memories(self) -> List[Dict[str, Any]]:
        """Returns all stored user memories."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("SELECT id, category, key, value, updated_at FROM user_memory ORDER BY category, key")
            rows = cursor.fetchall()
            conn.close()
            return [
                {"id": r[0], "category": r[1], "key": r[2], "value": r[3], "updated_at": r[4]}
                for r in rows
            ]

    def clear_all(self):
        """Clears all stored memories and conversation turns."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("DELETE FROM user_memory")
            cursor.execute("DELETE FROM interaction_history")
            cursor.execute("DELETE FROM conversation_turns")
            conn.commit()
            conn.close()

    def log_interaction(self, command: str, action_taken: str):
        with self._lock:
            now = datetime.now().isoformat()
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO interaction_history (command, action_taken, created_at)
                VALUES (?, ?, ?)
            """, (command, action_taken, now))
            conn.commit()
            conn.close()

    def get_recent_interactions(self, limit: int = 10) -> List[Dict[str, str]]:
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("SELECT command, action_taken, created_at FROM interaction_history ORDER BY id DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            conn.close()
            return [{"command": r[0], "action_taken": r[1], "created_at": r[2]} for r in rows]

    # ── Multi-Turn Conversation Memory ──────────────────────────────────────────

    def log_turn(self, role: str, content: str, thought: Optional[str] = None, action_type: Optional[str] = None):
        """Records a single conversation turn from user or assistant with associated thought."""
        if not content or not content.strip():
            return
        with self._lock:
            now = datetime.now().isoformat()
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO conversation_turns (role, content, thought, action_type, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (role.lower(), content.strip(), thought.strip() if thought else None, action_type, now))
            conn.commit()
            conn.close()

    def get_recent_conversation(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Returns the most recent conversation turns in chronological order."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, role, content, thought, action_type, created_at
                FROM conversation_turns
                ORDER BY id DESC LIMIT ?
            """, (limit,))
            rows = cursor.fetchall()
            conn.close()
            turns = [
                {
                    "id": r[0],
                    "role": r[1],
                    "content": r[2],
                    "thought": r[3],
                    "action_type": r[4],
                    "created_at": r[5],
                }
                for r in reversed(rows)
            ]
            return turns

    def get_last_turn(self, role: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves the most recent turn, optionally filtered by role ('user' or 'assistant')."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            if role:
                cursor.execute("""
                    SELECT id, role, content, thought, action_type, created_at
                    FROM conversation_turns
                    WHERE role = ?
                    ORDER BY id DESC LIMIT 1
                """, (role.lower(),))
            else:
                cursor.execute("""
                    SELECT id, role, content, thought, action_type, created_at
                    FROM conversation_turns
                    ORDER BY id DESC LIMIT 1
                """)
            row = cursor.fetchone()
            conn.close()
            if row:
                return {
                    "id": row[0],
                    "role": row[1],
                    "content": row[2],
                    "thought": row[3],
                    "action_type": row[4],
                    "created_at": row[5],
                }
            return None

    def get_turn_pair_around(self, turn_id: int) -> List[Dict[str, Any]]:
        """Fetches the surrounding user+assistant exchange for a matched turn ID."""
        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, role, content, thought, action_type, created_at
                FROM conversation_turns
                WHERE id BETWEEN ? AND ?
                ORDER BY id ASC
            """, (max(1, turn_id - 1), turn_id + 1))
            rows = cursor.fetchall()
            conn.close()
            return [
                {"id": r[0], "role": r[1], "content": r[2], "thought": r[3], "action_type": r[4], "created_at": r[5]}
                for r in rows
            ]

    def search_conversation_history(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """
        Searches past conversation content using ranked keyword relevance (excluding stop-words).
        """
        if not query or not query.strip():
            return []
        raw_tokens = re.findall(r"[a-z0-9]+", query.lower())
        tokens = [t for t in raw_tokens if len(t) >= 2 and t not in _MEMORY_STOP_WORDS]
        if not tokens:
            tokens = [t for t in raw_tokens if len(t) >= 2]
        if not tokens:
            return []

        with self._lock:
            conn = self._connect()
            cursor = conn.cursor()
            conditions = " OR ".join(["content LIKE ?" for _ in tokens])
            params = [f"%{tok}%" for tok in tokens]
            cursor.execute(f"""
                SELECT id, role, content, thought, created_at
                FROM conversation_turns
                WHERE {conditions}
                ORDER BY id DESC LIMIT 60
            """, params)
            rows = cursor.fetchall()
            conn.close()

        scored: List[Tuple[int, int, Dict[str, Any]]] = []
        for r in rows:
            content_lower = (r[2] or "").lower()
            # Skip meta recall questions so we surface the actual past content
            if any(
                phrase in content_lower
                for phrase in (
                    "what did we talk about",
                    "what did i ask",
                    "do you remember",
                    "earlier conversation",
                    "summarize our conversation",
                )
            ):
                continue
            hits = sum(1 for tok in tokens if tok in content_lower)
            if hits > 0:
                scored.append((
                    hits,
                    r[0],
                    {"id": r[0], "role": r[1], "content": r[2], "thought": r[3], "created_at": r[4]},
                ))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item[2] for item in scored[:limit]]

    # ── User Facts & Personalization Memory ─────────────────────────────────────

    def store_fact(self, key: str, value: str, category: str = "user_fact"):
        """Stores a personalized user fact (e.g. 'favorite programming language', 'pet name')."""
        self.set_memory(category, key, value)

    def recall_fact(self, key: str) -> Optional[str]:
        """Recalls a user fact by exact or normalized key."""
        clean_key = key.strip().lower()
        res = self.get_memory(clean_key)
        if res is not None:
            return str(res)
        # Try without 'favorite ' / trailing 's'
        for alt in (
            re.sub(r"\b(?:favorite|favourite)\s+", "", clean_key),
            clean_key.rstrip("s"),
        ):
            if alt and alt != clean_key:
                res = self.get_memory(alt)
                if res is not None:
                    return str(res)
        return None

    def find_related_facts(self, query: str) -> List[Dict[str, Any]]:
        """Finds any stored user facts matching terms in the query."""
        all_mem = self.list_all_memories()
        q_lower = query.lower()
        q_tokens = {w for w in re.findall(r"[a-z0-9]+", q_lower) if len(w) > 2}
        matches = []
        for m in all_mem:
            k = m["key"].lower()
            k_tokens = {w for w in re.findall(r"[a-z0-9]+", k) if len(w) > 2}
            if k in q_lower or q_lower in k or (q_tokens and k_tokens and q_tokens & k_tokens):
                matches.append(m)
        return matches
