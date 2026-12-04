# FRIDAY — Autonomous Cognitive Desktop AI for Windows 11

![Python](https://img.shields.io/badge/Python-3.11%20|%203.12-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%2011-0078D4.svg)
![GUI](https://img.shields.io/badge/GUI-PySide6%20Qt6-FF7900.svg)
![Tests](https://img.shields.io/badge/Tests-136%20Passing-22C55E.svg)
![Architecture](https://img.shields.io/badge/AI-Zero--Browser%20Knowledge%20%2B%20Deliberative%20Brain-00E5FF.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)

> *"Good day, Boss. FRIDAY MARK VII online and standing by."*  
> Inspired by Tony Stark's **FRIDAY** from the MCU, **FRIDAY** is an autonomous, deliberative Windows 11 desktop AI that **thinks before acting**, answers **real-world questions directly without opening a web browser**, monitors **workstation telemetry & local environment**, understands your **clipboard**, runs **non-blocking background reminders**, and lives in an **animated 60FPS Arc Reactor HUD + cross-app floating overlay**.

---

## Why FRIDAY Stands Out

| Capability | Typical Voice Assistant Scripts | **FRIDAY MARK VII** |
|---|---|---|
| **Real-World Knowledge** | Opens Chrome / Google for every question or fails without an API key | **Zero-Browser Knowledge Engine**: live AQI, weather, IP geolocation, currency, dictionary, world time, Wikipedia + web snippet synthesis with strict relevance scoring |
| **Cognitive Reasoning** | Blindly executes regex or raw LLM output | **Deliberative Reasoning Engine**: evaluates safety, physical/math validity, and intent (`💭 THOUGHT` cards) before executing |
| **Desktop & Environment Awareness** | Static greetings only | **Executive Briefing**, live CPU/RAM/Disk/Battery/top-process diagnostics, and **Clipboard Intelligence** |
| **Background UX** | Blocks terminal or requires window focus | **Cross-App Floating HUD Overlay**, 24/7 wake-word thread, non-blocking background timers/reminders, and global Win32 hotkeys (`Ctrl+Alt+F/M/X`) |
| **Security & Reliability** | Uses unsafe `eval()` or raw shell strings | **Typed Pydantic Tool Schemas**, AST math evaluation, risk-gated confirmations, clean mid-task cancellation recovery, and redacted JSONL audit logs |

---

## Architecture

```mermaid
flowchart TD
    Input["Voice Wake-Word ('Hey FRIDAY') / Global Hotkey (Ctrl+Alt+F) / HUD Deck"] --> Core["FridayCore Orchestrator"]
    Core --> Brain["DeliberativeReasoningEngine (Think → Verify → Decide)"]

    Brain -->|Safety / Impossibility| Refusal["Sensible Refusal & Explanation"]
    Brain -->|Memory Store / Recall| Memory["SQLite Multi-Turn & Fact Memory"]
    Brain -->|Briefing / Clipboard / Timers| Ambient["Ambient Intelligence\n(Diagnostics · Clipboard · Reminders)"]
    Brain -->|Real-World Q&A| Knowledge["RealWorldKnowledgeEngine\n(Zero-Browser Synthesis)"]
    Brain -->|Explicit OS Action| Planner["Multi-Step TaskPlanner"]

    Knowledge --> Offline["Offline Engine\n(Math AST · Units · World Time · Encyclopedia)"]
    Knowledge --> Live["Silent Live APIs\n(IP Geolocation · Open-Meteo AQI & Weather ·\nCurrency · Dictionary · Wikipedia · DDG Snippets)"]
    Knowledge -.->|Optional Hybrid Grounding| Cloud["CloudAIClient (Gemini / OpenAI + Vision)"]

    Planner --> Router["Deterministic CommandRouter"]
    Router --> Gate["SecurityManager & Risk Gatekeeper"]
    Gate --> Tools["Windows 11 Automation\n(Apps · Browsers · Files · Power · Media · Screen)"]
```

---

## Key Capabilities

### 1. Zero-Browser Real-World Knowledge Engine (`core/knowledge_engine.py`)
Ask FRIDAY almost anything in natural language and receive a crisp spoken & displayed answer **without launching Chrome or Edge**:
- **Live Air Quality Index (AQI) & Weather:** Uses silent IP geolocation + Open-Meteo APIs for your current location (`"Tell me the air quality index of my current location"`, `"What's the weather here?"`) or any city worldwide, reporting US/European AQI, EPA category, `PM2.5`, `PM10`, temperature, humidity, and wind.
- **Offline Deterministic Intelligence:** Evaluates natural-language math (`"what is 15% of 240"`, `"square root of 144"`), unit conversions (`"convert 100 celsius to fahrenheit"`, `"2 gb in mb"`), world times (`"current time in Tokyo"`), and core encyclopedia concepts instantaneously offline.
- **Silent Multi-Source Q&A:** Queries DuckDuckGo Instant Answer, Wikipedia Intro + Full-Text Search Snippets, DictionaryAPI, Exchange Rate API, and DuckDuckGo HTML/Lite snippets in parallel—with **strict keyword relevance scoring**, citation stripping, and multi-turn pronoun follow-ups (`"Who is Nikola Tesla?"` → `"Tell me more about him"`).
- **Hybrid Cloud Grounding (Optional):** When a Gemini or OpenAI key is configured in Settings, live environmental/real-time context is automatically injected into LLM reasoning.

### 2. Ambient & Proactive Workstation Intelligence (`core/ambient_intelligence.py`)
- **Executive Morning / Status Briefing (`"Give me a morning briefing"`):** Combines live local weather + AQI with real-time CPU load, RAM usage, disk usage, battery status, top memory-consuming process, and active reminders.
- **Live Clipboard Intelligence (`"Explain what I copied"` / `"Summarize my clipboard"` / `"What did I copy"`):** Evaluates copied math, defines copied words, summarizes copied paragraphs or Python error tracebacks, or reads clipboard contents aloud.
- **Personalized Advisor (`"Suggest a movie according to me"` / `"Should I go outside?"` / `"Suggest a coding project"`):** Tailors recommendations using your stored facts/preferences, recent conversation history, workstation load, time of day, and live local weather + AQI.
- **Non-Blocking Background Timers & Reminders (`"Remind me in 10 minutes to join standup"`):** Schedules background daemon timers that alert you via voice and pop up the floating HUD overlay even when minimized.
- **On-Demand Offline QR Code, Image, Video & Utility Generator (`core/utility_generator.py`):** Generates scannable ISO/IEC 18004 QR code PNGs (`"provide me a random qr code image"`, `"qr code for my clipboard"`), tiered AI/procedural images (`"generate an image of a cyberpunk city"` via Gemini Imagen, zero-key AI synthesis, or offline procedural scenes), playable `.avi`/`.gif`/`.mp4` videos (`"create a 4 second video of ocean waves"` via Gemini Veo, Ken Burns AI motion, or procedural motion engine), secure passwords, PINs, UUIDs, and random values.

### 3. Deliberative Cognitive Brain & Multi-Turn Memory (`core/deliberative_engine.py`, `core/memory.py`)
- **Think-Before-Acting (`💭 THOUGHT`):** Emits visible reasoning traces in the HUD before choosing between conversation, memory, or desktop automation.
- **Sensibility Guardrails:** Rejects destructive commands (`"delete everything in C: Windows"`), mathematical impossibilities (`100 / 0`), and physical requests outside desktop scope.
- **Persistent SQLite Memory:** Remembers personal facts (`"Remember that my car is a Tesla"` → `"What is my car?"`) and multi-turn conversation history (`"What did I just say?"`, `"Repeat that"`).

### 4. Futuristic HUD, Cross-App Overlay & Clean Task Cancellation (`ui/main_window.py`, `ui/overlay_window.py`)
- **60FPS Arc Reactor Core:** Reacts visually to `IDLE`, `THINKING`, `LISTENING`, `PROCESSING`, `EXECUTING`, `SPEAKING`, and `STOPPED` states.
- **Floating Cross-App HUD Overlay:** Surfaces automatically in the top-right corner above full-screen browsers, editors, or apps on `"Hey FRIDAY"` or `Ctrl+Alt+F`.
- **Resilient Mid-Task Cancellation:** Clicking **Cancel Task** aborts active speech or multi-step plans while keeping background listening active; **Resume** cleanly restarts the wake-word listener thread after any pause or emergency stop.

### 5. Windows 11 Desktop Control & Risk-Gated Security (`automation/`, `core/permissions.py`)
- **Applications & Browsers:** Launches/focuses Windows apps (reusing existing HWNDs) and targets Chrome, Edge, or Firefox explicitly (`"Open LinkedIn in Chrome"`, `"Play lofi music on YouTube"`).
- **Knowledgeable Note Drafting:** `"Open Notepad and write a short note on quantum computing"` writes a real structured summary synthesized by `RealWorldKnowledgeEngine`.
- **Media & Power Control:** Volume/mute/play-pause/track controls and risk-tiered power management (`lock`, `sleep`, `hibernate`, `restart`, `shutdown`, `cancel_shutdown`).
- **Typed Pydantic Schemas & Audit Logs:** All automated actions validate against `ai/tool_schemas.py` and log to `logs/audit_log.jsonl` with credentials redacted.

---

## Quick Start (Windows 11)

### One-Click Setup & Launch
1. **Install environment & dependencies:** Double-click `setup.bat`
2. **Launch FRIDAY:** Double-click `run_friday.bat`

### Manual Setup
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python friday.py
```

### Launch Modes
```powershell
# Desktop HUD (default)
.venv\Scripts\python.exe friday.py

# Headless CLI mode
.venv\Scripts\python.exe friday.py --cli

# Single command check
.venv\Scripts\python.exe friday.py --test-cmd "What is 15% of 240?"
```

---

## Global Hotkeys & Example Voice Commands

| Shortcut | Action |
|---|---|
| `Ctrl + Alt + F` | Toggle Floating HUD Overlay / Bring FRIDAY to front |
| `Ctrl + Alt + M` | Mute / Unmute Microphone listening |
| `Ctrl + Alt + X` / `Esc` | Emergency Stop |

| Try Saying or Typing | What FRIDAY Does |
|---|---|
| `"Give me a morning briefing"` | Live local weather, AQI, CPU/RAM/Disk/Battery & top process summary |
| `"Tell me the air quality index of my current location"` | Silent IP geolocation + live US AQI, category, PM2.5 & PM10 |
| `"Explain what I copied"` | Analyzes copied math, words, paragraphs, or error tracebacks |
| `"Remind me in 5 minutes to take a break"` | Sets a non-blocking voice + overlay reminder |
| `"What is 15% of 240?"` / `"Convert 10 km to miles"` | Instant offline computation without opening Calculator or Chrome |
| `"Remember that my favorite language is Python"` | Saves personal fact to SQLite memory |
| `"Open Notepad and write a short note on black holes"` | Launches Notepad and types a synthesized knowledge summary |
| `"Play Interstellar soundtrack on YouTube"` | Resolves top video and opens playback directly |

---

## Automated Testing

Run the full test suite:
```powershell
.venv\Scripts\python.exe -m pytest -v
```
**136 automated tests** across 16 test suites verify:
- Real-world knowledge engine (offline math, conversions, world time, live AQI, weather, currency, dictionary, Wikipedia/DDG relevance filtering)
- Ambient intelligence (executive briefing, clipboard analysis, non-blocking reminders)
- Task cancellation recovery & wake-word listener thread restart
- Deliberative reasoning, safety refusals, and multi-turn SQLite memory
- Browser/app automation, risk permissions, AST math, file organization, and PySide6 HUD rendering

---

## Project Layout

```text
Friday/
├── ai/                  # Pydantic tool schemas & optional Gemini/OpenAI multimodal adapter
├── assets/              # Arc reactor icons & SVG/ICO/PNG visual assets
├── automation/          # Windows app, multi-browser, desktop/power, and file controllers
├── config/              # SettingsManager, constants, and risk levels
├── core/                # Assistant orchestrator, deliberative brain, knowledge engine,
│                        # ambient intelligence, command router, task planner, memory, security
├── tests/               # 136 pytest unit & integration tests
├── ui/                  # PySide6 Arc Reactor HUD, floating overlay, chat cards, settings & dialogs
├── voice/               # 24/7 wake-word detector, speech recognition (Vosk/Google), SAPI5 TTS
├── friday.py            # Entry point (GUI & CLI)
├── setup.bat            # Windows 11 automated setup
└── run_friday.bat       # One-click desktop launcher
```
