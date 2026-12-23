<div align="center">

# 🎓 Scaffold

**An agentic study app that plans your semester, teaches you from your own materials, and never just hands you the answer.**

*Built for Clash Reply · Student Tech Clash 2026: AI on Campus*

`Planner` → `Tutor` ⇄ `Reviewer` → `Notes` + `Memory`

<br>

<img src="assets/screenshots/reviewer.png" alt="A Scaffold tutor chat where the Reviewer sent the lesson back for a missing step before the student saw it" width="900">

<sub>The <b>Reviewer</b> caught a missing step and sent the lesson back before the student saw it. Expand <i>Reviewed</i> to see exactly what it fixed.</sub>

</div>

---

## ✨ What it does

| | |
| --- | --- |
| 🗓️ **Study planner** | Just talk to it. Pick your materials folder; the Planner reads every past exam and *asks you* about exam dates, hours per day and weekends. Then it writes **Quick Plan**, **Study Plan**, **Time Estimates** and **Context** as markdown files you keep. |
| ⏱️ **Real time estimates** | Minutes come from the material itself (points, exam length, question type, how new the topic is), not "90 min per block". Logging progress recalibrates them. |
| ✅ **Daily check-in** | Mark a task *Done*, *Did part* or *Not today*. It is saved at once without AI: the tick, a line in the plan's Done list and your minutes. **Undo** takes it back. Press **Update my plan** (or tell the Planner in its chat) only when the coming days should be rearranged. **Study this** opens a tutor chat on that exact exercise. |
| 🧑‍🏫 **Tutor** | Groups routine work, pauses at decisions and gives direct solutions on request. The exercise workspace keeps your current solution and next step visible. Pin a field to keep it through automatic updates. |
| 🔍 **Reviewer** | Checks substantive replies for mistakes before you see them. It only sends back what is wrong, never a reply for helping too much. Disable the fast path in Settings to review short routine continuations too. |
| **Solo and practice** | Work alone with a timer and an answer box. Help stays closed until you hand in or press “I'm stuck”; then the tutor marks every part and names the type of mistake. Revisit skills from your chats, retry questions you lost points on in graded exams, and run timed exams with a penalty for wrong answers. A later independent success marks a skill retained. Multiple-choice rounds use a compatible local PDF with a numbered answer key. |
| **Topics** | An optional topic pack turns the quiz into short sessions: repeat what is due, read a one-page lesson, answer that topic's questions, and see why each answer is right. *Not sure* and *I guessed* are recorded honestly. Missed and guessed questions come back after 1, 3 and 7 days, and a topic counts as ready only when its questions were right on two different days. |
| **Flexible days** | Today follows the order of your plan. Choose the planned hours or one or two more, which adds the tasks marked `extra`. Partial work counts, and what you miss goes back in its queue: there is no backlog. |
| **Labs and projects** | A task whose file is in a code project gets its own new Codex chat inside that project, and no automatic notes unless you want them. |
| **Drills** | Short exercises that check themselves at once, without a model: write SQL and build relational algebra against small tables and 60 hidden sets, or answer newly generated questions on computer architecture, computer networks, Analysis II, processes and semaphores. |
| 🧠 **Personal memory** | Criticise the teaching ("you skipped why this works") and it becomes a lasting rule for **you**: general rules, plus a separate memory for each course. |
| 📝 **Notes agent per course** | After every reviewed answer, the course's own Notes agent updates your notes (section by section, so nothing you wrote is lost) and a Notes reviewer checks the change. A card under the answer shows what changed; reply to it ("put the derivation first") and the note is fixed and the preference remembered. |
| 🔗 **Your Codex chats** | Continue the chats you already have in the Codex app or CLI, not copies. Scaffold sends your messages into the same thread, the Reviewer checks Codex's answers, and the Notes agent takes the notes. |
| 💬 **Smooth chatting** | Queue a follow-up while it answers (↵) or steer the current answer (⌘↵), stop it, attach screenshots and files anywhere (planner included), and type `/` for commands like `/compact`. A context meter shows when the chat gets compacted. |
| ✍️ **Live-preview editor** | Formatting, math, tables, callouts, properties and tags render as you type; raw markdown appears only on the line you're editing. Autosaves. |
| 🔌 **Any model, also mid-chat** | ChatGPT (Codex CLI), Claude (Claude Code CLI) and Google Antigravity (`agy` CLI) subscriptions, or OpenAI and Anthropic API keys. Pick a model per agent, move every agent at once, or change the model of an open chat: the new one gets the conversation, and going back only sends what is new. The pickers show what is left of each plan, and a chat that hits a limit offers to continue with another one. |
| 🎛️ **You're in control** | Every system prompt and the memory are editable in Settings. Point Scaffold at your existing notes vault, plan folder and course materials. |

<div align="center">

<img src="assets/screenshots/study-plan.png" alt="Scaffold's study plan page showing this week's tasks with time estimates per exam question" width="900">

<sub>The <b>study plan</b>: built from a conversation, with real time estimates for every exam question and a daily check-in.</sub>

</div>

Practice history, chat workspaces and settings live in the ignored `workspace/` directory. Keep that directory private. The local quiz scores choices without calling a model. Asking the tutor for help, or handing in an answer for marking, sends the question, the saved answer and your answer to the configured tutor. The planner receives summaries of logged study sessions.

The practice starter bank can be supplied as JSON at `workspace/starter-questions.json`; without it, add a question or start a tutor chat. Optional quiz notes can be stored in `workspace/quiz-notes/<fingerprint>.json` and are shown after answering. Prepared past-exam questions can go in `workspace/exam-notes/*.json`: after you hand one in, the app adds the question, its official solution and one line about your mistake to your own past-exam note, with Undo, and never changes your text. `backend/app/examnotes.py` describes the format. A topic pack goes in `workspace/topics/<fingerprint>.json`: lessons, the questions of each topic, explanations, corrections of a wrong answer key and extra questions. `backend/app/topics.py` describes the format.

## 🚀 How to run

```bash
./run.sh          # web version: open http://127.0.0.1:8765 in any browser
./run.sh --app    # desktop app: the same thing in its own native window
./run.sh --demo   # the demo semester, in its own workspace-demo/ folder on port 8766 (add --app for the window)
```

**As a real Mac app** (Spotlight, Launchpad, Dock): run `scripts/make-mac-app.sh` once. It installs **Scaffold.app** into `~/Applications`, so ⌘Space → "Scaffold" opens it.
> macOS protects `~/Documents`, `~/Desktop` and iCloud Drive from apps you made yourself. Allow Scaffold once: System Settings → Privacy & Security → **Full Disk Access** → **+** → choose `~/Applications/Scaffold.app` → turn it on. (Running `./run.sh` from Terminal needs nothing extra.)

The script creates the Python env, installs the frontend packages, builds the UI and starts the server (with `--demo`, it also generates the demo semester).

**You need:** Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 20+, and at least one model provider:

- **ChatGPT subscription:** install the Codex CLI and run `codex login` *(default and used for the demo)*
- **Claude subscription:** install Claude Code and log in
- **Google Antigravity subscription:** install the Antigravity CLI and run `agy login`. Scaffold runs the official CLI and never touches its sign-in. Google may use what you send to improve its products, see its [terms](https://antigravity.google/terms)
- **API keys:** paste an OpenAI or Anthropic key in **Settings → Models**

<details>
<summary><b>Development mode (hot reload)</b></summary>

```bash
# terminal 1: backend
cd backend && .venv/bin/python -m uvicorn app.main:app --port 8765 --reload --timeout-graceful-shutdown 2
# terminal 2: frontend on http://localhost:5173 (proxies /api to the backend)
cd frontend && npm run dev
```
</details>

## 🎬 Demo data

No materials at hand? Run `./run.sh --demo` (add `--app` for the window). It opens a separate demo workspace (`workspace-demo/`, on port 8766) with 3 courses of synthetic past exams (`demo-materials/`), finished notes, demo chats, a pre-built study plan and the Reviewer test reports. Demo data is only loaded from the command line and only into that demo workspace: it never touches your own notes, chats or settings.

## 🧪 Does the Reviewer actually help?

```bash
cd backend && .venv/bin/python -m harness.followups
```

This runs scripted student conversations through the real app, with the Reviewer **off** and **on**: start from zero → "just tell me the answer" → a wrong attempt → "you skipped why" → the correct answer. A judge agent grades every tutor reply (gave the answer early? found the first wrong step? taught the prerequisites? one clear next step?). The report is written to `notes/Evaluation/Reviewer Follow-up Test.md`.

### Agent audit

```bash
cd backend && .venv/bin/python -m harness.agent_audit --runs 3 --model=gpt-6-luna --reviewer-model=gpt-6.1-terra
```

28 cases, each run several times, check the mistakes students hate: a Reviewer that blocks a correct answer, asks for shorter answers, can't see an earlier screenshot or wants notes written; a Notes agent that loses or deletes content or writes answers the student has not reached; a memory that saves one-off requests. It uses a throwaway workspace, never your data.

## 🧭 Architecture

```
frontend/  React + Vite · KaTeX math · dark/light theme
backend/   FastAPI · PyMuPDF (PDF text + page images)
  app/llm.py        one interface for every provider: complete(system, messages, images) → text
  app/planner.py    setup → inventory → Planner → 4 plan files; log progress → Plan updater
  app/materials.py  scan, classify (exam / solution / slides / exercises), course-aware search, render pages
  app/chat.py       Tutor ⇄ Reviewer loop, queue / steer / stop, /commands, compaction, memory
  app/notesagent.py one Notes agent per course: section edits, Notes reviewer, correction cards
  app/codexlink.py  read Codex threads from ~/.codex and continue them with `codex exec resume`
  app/agents.py     run Codex, Claude Code or Antigravity on a chat turn, and read what is left of each plan
  app/handoff.py    what a model still has to be told when a chat changes hands
  app/topics.py     topic sessions: lesson, questions, and what is due again
  app/drills.py     SQL and relational algebra exercises that check themselves
  app/prompts/      default prompts (overridable in Settings)
workspace/          your data, local only: settings, memory, notes, chats, prompt overrides
```

Everything stays on your computer. Notes are plain `.md`, so you can point the notes folder at an Obsidian vault.

## 🗂️ What the planner writes

```
notes/Study Plan/
  Quick Plan.md      this week as a checklist: file link · question range · ~minutes
  Study Plan.md      weekly hours per course, assignments by week, coverage, mock exams
  Time Estimates.md  exam anchors, per-question estimates with reasons, does-it-fit, calibration
  Context.md         material inventory, exam rules, preferences, unknowns, dated updates
```

## 📄 License

[MIT](LICENSE): free to use, modify and share.
