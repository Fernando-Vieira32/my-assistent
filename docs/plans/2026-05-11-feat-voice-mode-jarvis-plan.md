---
title: Voice Mode (Jarvis Wake-Word, Always Listening)
type: feat
status: active
date: 2026-05-11
origin: docs/brainstorms/2026-05-11-voice-mode-brainstorm.md
---

# Voice Mode (Jarvis Wake-Word, Always Listening)

## Overview

Add an always-on background voice channel that runs **inside the same Ruby
process** as the existing text REPL. A daemon thread supervises a long-lived
Python audio worker (subprocess via `Open3.popen2e`, NDJSON over stdio). The
worker continuously listens on the microphone for the wake word, captures the
user's utterance bounded by VAD, transcribes it locally (pt-BR), and feeds the
transcript into the **existing** `Assistant`. Replies are synthesized by Piper
and played through `sounddevice.OutputStream` from inside the same worker, so
re-saying the wake word can abort playback with sub-100 ms latency.

Voice and text share one `ConversationHistory` and one `Assistant`. There is
no persistent "voice mode" — every voice turn begins with a fresh wake word
and ends when TTS finishes. When the wake fires while the user is mid-typing
in the REPL, the unconfirmed input buffer is discarded and the prompt yields;
when the voice turn ends, the prompt redraws.

All ML and audio dependencies are local (no cloud, no API keys for the
default config). Audio failure at boot degrades cleanly to text-only with a
one-line notice — the text REPL never depends on audio working.

## Problem Statement / Motivation

Today the assistant is text-only (`bin/assistant`). The user wants a "Alexa-
like" experience: speak `hey jarvis, …`, the assistant answers out loud, and
the conversation is the same one as the typed REPL. Text-only fails as the
primary UX when the user's hands are busy or the screen is not in focus.

Adding voice as a separate binary or replacing the REPL was explicitly
rejected during brainstorm (see brainstorm § "Why This Approach"). The user
wants the text REPL to remain primary and synchronous, with voice as an
asynchronous channel that "drops in" only on wake word.

## Proposed Solution

**One process, two frontends, one shared `Assistant`.**

- The existing text `REPL` continues to own the foreground (stdin/stdout).
- A new `VoiceListener` runs on a daemon thread. It consumes NDJSON events
  from a Python audio worker subprocess and drives one voice turn per
  wake-word event.
- Both frontends acquire a single `TurnLock` (a `Monitor`) before pushing
  to `ConversationHistory` and calling `Assistant#chat`, so only one turn
  runs at a time. Whichever channel waits, waits.
- Audio I/O (capture + playback), wake-word detection, VAD, STT, and TTS
  all live **inside one Python worker**. This colocation is the key to
  responsive barge-in: when the worker re-detects the wake word during its
  own playback, it calls `sounddevice.OutputStream.abort()` synchronously
  — no IPC round-trip, no subprocess kill, no audible tail. (see brainstorm:
  barge-in decision 4b.)

## Wake-Word Engine

**Final choice: openWakeWord with the pretrained `hey_jarvis` model.**

- **Recognized phrase:** `"hey jarvis"`. The pretrained model does not respond
  to the bare word "jarvis"; that would require a custom-trained model,
  deferred to future work.
- **License:** Apache-2.0 (engine + model weights).
- **Network at runtime:** none. Model is downloaded once during
  `bin/setup-voice` from the public GitHub release and lives under
  `voice_worker/models/`. All subsequent runs are fully offline.
- **No signup, no AccessKey, no usage limit.**

**Porcupine (Picovoice) was evaluated and rejected.** Even though detection
runs offline, it requires creating an account at console.picovoice.ai and
embedding an AccessKey in `.env`. This conflicts with the project's "free,
open-source, offline, no signup, no usage limit" policy (see memory:
`feedback_open_source_only`). Porcupine is not exposed as an opt-in either.

**Brainstorm vs plan deviation:** the brainstorm (decision #3) named the
wake word as `"jarvis"`. The plan refines it to `"hey jarvis"` because the
pretrained openWakeWord model is the only path that satisfies the
open-source policy without a training step. A custom-trained `"jarvis"`
model using the same engine is documented under Future Considerations.

## Technical Approach

### Architecture

```
┌─────────────────────────────────────────── Ruby process ───────────────────────────────────────────┐
│                                                                                                     │
│  ┌────────────────────┐                              ┌─────────────────────────────────┐            │
│  │       REPL         │  ───── push_user ─────►      │       ConversationHistory       │            │
│  │ (main thread,      │  ◄──── messages ──────       │  (Monitor-protected, +mutation) │            │
│  │  raw stdin,        │                              └─────────────────────────────────┘            │
│  │  IO.select poll)   │                                            ▲    ▲                           │
│  └────────────────────┘                                            │    │                           │
│           ▲ pre-empt notify                                        │    │                           │
│           │                                                        │    │                           │
│  ┌────────────────────┐    chat(msg)           ┌──────────────┐    │    │                           │
│  │  VoiceListener     │  ────────────────►     │  Assistant   │ ───┘    │                           │
│  │ (daemon thread,    │  ◄──────deltas──────   │  (unchanged) │ ────────┘                           │
│  │  state machine)    │                        └──────────────┘                                     │
│  │                    │                                                                             │
│  │  speak(text)  ──►  │                                                                             │
│  │  events <──────    │                                                                             │
│  └────────────────────┘                                                                             │
│           │                                                                                         │
│           │ stdin/stdout NDJSON via Open3.popen2e (pgroup: true)                                    │
│           ▼                                                                                         │
└─────── Python audio worker (subprocess, voice_worker/main.py) ──────────────────────────────────────┘
    │
    ├── audio_io.py      sounddevice RawInputStream (16 kHz mono int16) + OutputStream (22.05 kHz)
    ├── wake_word.py     openWakeWord pretrained `hey_jarvis` model (Apache-2.0, offline)
    ├── vad.py           Silero VAD v5 streaming, 512-sample chunks, 600 ms tail
    ├── stt.py           faster-whisper small int8, language="pt", beam_size=1
    ├── tts.py           Piper pt_BR-faber-medium, sentence-by-sentence streaming → OutputStream
    └── events.py        JSON event/command framing (one object per line, flush=True)
```

### Ruby Class Map

Six Ruby surfaces — four new, two modified. Brainstorm proposed five new
(see brainstorm: "Architectural Impact"); we collapse three of them
(`WakeWordDetector`, `VoiceCaptureVad`, `SpeechToText`) into the single
`VoiceWorker` adapter because the Python worker owns those steps internally.
This honors SRP at the Ruby boundary (each Ruby class has one reason to
change) and avoids fake adapters that just forward to a single process.

| File | New/Mod | Single responsibility |
|---|---|---|
| `lib/voice_worker.rb` | new | Spawn, supervise, and NDJSON-IPC with the Python audio worker process. Yields decoded events to a block; accepts commands via `#speak`, `#interrupt`, `#shutdown`. Mirrors `OllamaClient#stream_request` (lib/ollama_client.rb:48-65) shape. |
| `lib/voice_listener.rb` | new | Drive one voice turn end-to-end: consume worker events, run the state machine (IDLE → CAPTURING → THINKING → SPEAKING → IDLE), acquire `TurnLock`, call `Assistant#chat`, hand reply text to `VoiceWorker#speak`, handle barge-in and pre-emption. Owns the daemon thread lifecycle. |
| `lib/voice_mirror.rb` | new | Print voice transcript and reply to terminal with `🎙 você:` / `🔊 jarvis:` prefixes (brainstorm decision 7). Single point that formats voice-channel output for the screen, so REPL and VoiceListener never duplicate this code. |
| `lib/turn_lock.rb` | new | `Monitor` wrapping the conversation. Both REPL and VoiceListener call `TurnLock#synchronize { … }` around a turn. Holds the lock for the entire duration of `Assistant#chat`. Re-entrant (Monitor, not Mutex), so nested operations inside a turn don't deadlock. |
| `lib/conversation_history.rb` | **modified** | Wrap every mutation and read in `@monitor.synchronize`. `@messages.map(&:dup)` already returns copies, so readers are safe under the monitor without further work. |
| `lib/repl.rb` | **modified** | Switch from blocking `$stdin.gets` to `io/console` raw mode + `IO.select` polling. Hold a soft reference to `VoiceListener` to query "is a voice turn active?" and yield the prompt when so. Restore cooked mode on every exit path (normal exit, exception, signal). Detect non-TTY (`$stdin.tty?`) and skip raw-mode setup. |
| `bin/assistant` | **modified** | Compose graph: build `TurnLock`, `ConversationHistory`, `Assistant`, `VoiceMirror`. If voice prerequisites OK, build `VoiceWorker` + `VoiceListener` and start its thread. Install `at_exit` SIGTERM-to-pgroup for the worker. Run `REPL#run`. |

No other existing file changes. `Assistant`, `OllamaClient`, `Tool`,
`ToolLoader`, `ToolRegistry`, and every `tools/*.rb` remain untouched. The
`Modelfile` is **not** changed (brainstorm decision 9 — no per-channel prompt).

### Python Module Map (voice_worker/)

| File | Single responsibility |
|---|---|
| `main.py` | Event loop. Reads commands from stdin, dispatches to modules, emits events to stdout. Owns the worker state machine. |
| `audio_io.py` | Open `RawInputStream` (16 kHz mono int16, blocksize=1280 frames) and `OutputStream` (22.05 kHz). Push input frames to a bounded `Queue`. Provide playback helpers (`play_pcm_chunks`, `abort_playback`). |
| `wake_word.py` | `WakeWordEngine` abstract interface + `OpenWakeWordEngine` (loads the pretrained `hey_jarvis` model). The interface stays in place so a future custom-trained model can plug in without changing the rest of the worker, but there is no second concrete engine in v1. Exposes `predict(frame) -> bool`. |
| `vad.py` | `SileroVad` wrapper: feed 512-sample int16 chunks, return `True` once trailing silence exceeds threshold. Resets state between utterances. |
| `stt.py` | `WhisperTranscriber`: takes int16 buffer (the captured utterance), returns `{text, no_speech_prob, duration_s}`. Loads `small int8` once. Includes hallucination filter (`no_speech_prob > 0.6` → empty; deny-list of pt-BR repetition patterns). |
| `tts.py` | `PiperSpeaker`: takes a text sentence, generates 22.05 kHz int16 chunks, pushes to `OutputStream`. Splits multi-sentence input on `[.!?\n]` boundaries so first sentence plays while later ones synthesize. Supports `abort()`. |
| `events.py` | JSON framing helpers: `emit(event_type, **kwargs)` writes one line with `flush=True`; `read_command()` parses one line from stdin. Tag log lines with `# ` prefix so Ruby can drop them. |
| `requirements.txt` | Pinned deps (see Resource Requirements). |

### State Machine (governs Python worker AND VoiceListener)

```
       ┌───── wake_received ─────┐
       │                          ▼
  ┌─────────┐                ┌──────────┐
  │  IDLE   │                │CAPTURING │
  └─────────┘                └──────────┘
       ▲                          │
       │ turn_done                │ vad_end_of_speech / capture_timeout
       │                          ▼
  ┌──────────┐ tts_finished  ┌──────────┐
  │ SPEAKING │ ◄──────────── │ THINKING │
  └──────────┘ ───wake_received(barge-in)───►─┐
       │                          ▲          │
       │ ────────── wake_received ────────► CAPTURING (abort current TTS first)
       │                          │
       │ chat_completed           │
       │ ─────────────────────────┘
       │
       ▼ if any phase exceeds watchdog or worker emits error
  ┌────────────┐
  │  DEGRADED  │  (text-only mode, voice subsystem disabled,
  └────────────┘   one-line notice printed, REPL keeps working)
```

**Transition rules:**

- `wake_received` only triggers a state change from `IDLE` or `SPEAKING`.
  Wake events during `CAPTURING` or `THINKING` are dropped (logged at debug
  level). This prevents wake-spam from queueing turns.
- A wake during `SPEAKING` is barge-in: `tts.abort()` runs synchronously
  in Python, the worker emits `speaking_aborted`, and the state goes
  directly to `CAPTURING`. The aborted turn's `Assistant#chat` is *not*
  cancelled — its reply text is just truncated in playback. The reply was
  still pushed to history.
- `DEGRADED` is terminal for the voice subsystem; the user must restart
  the process to re-enable voice.

### IPC Protocol (NDJSON, one JSON object per line)

**Events (Python → Ruby, on stdout):**

| Event | Payload | When |
|---|---|---|
| `ready` | `{stt: "ok", tts: "ok", wake: "openwakeword:hey_jarvis"}` | All models/devices initialized. **Required** before VoiceListener accepts wake events. |
| `wake` | `{score: 0.72}` | Wake word detected. |
| `transcript` | `{text: "que horas são", duration_s: 1.4, no_speech_prob: 0.05}` | After VAD end-of-speech + Whisper completes. Empty `text` = filtered (silence or hallucination). |
| `speaking_start` | `{}` | First TTS audio chunk pushed to output stream. |
| `speaking_end` | `{aborted: false}` | All TTS audio finished playing (or aborted). |
| `error` | `{phase: "stt", message: "…", recoverable: true}` | Per-phase error. `recoverable: false` → worker exits, supervisor enters DEGRADED. |
| `mic_lost` | `{message: "…"}` | Input stream raised PortAudio error mid-session. |

**Commands (Ruby → Python, on stdin):**

| Command | Payload | Effect |
|---|---|---|
| `speak` | `{text: "olá, tudo bem"}` | Synthesize and play. Splits on sentence boundaries internally. |
| `interrupt` | `{}` | Force `OutputStream.abort()`. Worker emits `speaking_end {aborted: true}`. |
| `shutdown` | `{}` | Close streams, exit cleanly. Worker also exits on stdin EOF. |

**Framing rule:** every JSON line ends with `\n`, every emit calls
`flush=True`, Python runs under `PYTHONUNBUFFERED=1`. Any line starting
with `# ` is a log line (Python's diagnostic output) and is dropped by
Ruby. Malformed JSON lines are warned to stderr and skipped.

### Concurrency Model

Three threads in the Ruby process:

1. **Main thread**: `REPL` event loop. Raw mode, `IO.select` with 100 ms
   poll. Calls `Assistant#chat` synchronously when the user hits Enter.
   Polls `VoiceListener#state` between input characters; on
   `state != :idle`, clears the current line buffer and waits for state
   to return to `:idle` before redrawing the prompt.
2. **Voice listener thread** (daemon): runs `VoiceWorker#each_event do |evt|`
   which iterates events via `IO.select` on the worker's stdout. Dispatches
   each event through the state machine. Acquires `TurnLock` before calling
   `Assistant#chat`.
3. **Stderr drain thread** (daemon): a tiny reader that drains the worker's
   stderr to avoid the famous Open3 deadlock. With `popen2e` we merge into
   stdout — but we still spawn a watchdog thread that exits when the worker
   process exits (used for crash detection).

**Shared state:**
- `ConversationHistory` — Monitor-protected. Always read/written under the
  monitor.
- `TurnLock` — Monitor that wraps the conversation turn semantically. Held
  for the duration of `Assistant#chat` (and its tool-call iterations) by
  whichever channel is in the turn. Re-entrant (Monitor, not Mutex) so a
  voice turn that internally needs nested locking doesn't deadlock.
- `VoiceListener#state` — atomic accessor (Monitor-protected), read by
  REPL each poll cycle.

**No `Queue` between worker and listener.** Events are consumed sequentially
in the listener thread via the `each_event` iterator. Adding a queue is a
common reflex but it would only add latency and an unbounded buffer for
events that should be processed in order.

### Per-Phase Watchdogs

| Phase | Timeout | On timeout |
|---|---|---|
| `CAPTURING` (mic active, waiting for VAD end) | 15 s | Worker aborts capture, emits `transcript {text: "", duration_s: 15.0}`. VoiceListener treats empty transcript as no-op (returns to IDLE without calling Assistant). |
| `THINKING` (`Assistant#chat` is running) | 60 s | VoiceListener interrupts the Net::HTTP request (closes the socket), emits a short error message via TTS ("não consegui responder"), returns to IDLE. |
| `SPEAKING` (TTS playback) | 20 s | Worker aborts playback, emits `speaking_end {aborted: true, reason: "timeout"}`. Plan path: extremely long replies should never happen in practice; if they do, this prevents infinite TTS. |
| Worker stdout silence (no event for 30 s while worker is alive) | 30 s | Supervisor sends `SIGTERM` to worker pgroup, attempts one restart with 5 s delay, then enters DEGRADED. |

## Implementation Phases

Each phase ends with `bundle exec rake` (rubocop + rspec) green. Each phase
is shippable as a partial product — voice can be disabled per-phase by
removing the worker thread from `bin/assistant`.

### Phase 1: Scaffold & ConversationHistory Mutex

**Goal:** infrastructure ready, no behavior change yet.

**Deliverables:**

```
lib/turn_lock.rb                   # new — wraps a Monitor + the conversation
lib/conversation_history.rb        # modified — Monitor inside, all methods synchronized
voice_worker/                      # new top-level dir (sibling to lib/, tools/)
voice_worker/main.py               # placeholder: print({ready: true}) then exit
voice_worker/requirements.txt      # pinned deps (see Resource Requirements)
voice_worker/README.md             # how to run worker standalone for debugging
bin/setup-voice                    # creates python venv, installs deps, downloads models
.env.example                       # new env vars documented (see Configuration)
.gitignore                         # voice_worker/venv/, voice_worker/models/

spec/turn_lock_spec.rb             # test re-entrance, mutual exclusion
spec/conversation_history_spec.rb  # already exists, add concurrency tests
```

**Acceptance criteria:**

- [x] `bundle exec rake` is green. (44 examples, 0 failures, 0 RuboCop offenses.)
- [x] Two threads pushing to `ConversationHistory` concurrently never corrupt
  the array (test with `Thread.new × 50` racing on `push_user`). (See
  `spec/conversation_history_spec.rb` "thread safety" group.)
- [x] `TurnLock#synchronize` is re-entrant on the same thread (no deadlock).
  (See `spec/turn_lock_spec.rb`.)
- [x] `bin/setup-voice` succeeds on Ubuntu 22.04 (jammy) with Python 3.10.12.
  Idempotent. Verified: created venv, upgraded pip, installed all 5 pinned
  dependencies (openwakeword, silero-vad, faster-whisper, sounddevice,
  numpy), sanity-checked the placeholder worker (`ready` event emitted).
  Note: plan originally assumed Ubuntu 24.04; PipeWire AEC config in
  Phase 6 may need a small adjustment for jammy — revisit when that
  phase lands.
- [x] `voice_worker/main.py` runs standalone (`python -u voice_worker/main.py`)
  and emits one `ready` JSON line then exits on stdin close. (Smoke-tested:
  `printf '{"action":"shutdown"}\n' | python3 -u voice_worker/main.py` →
  `{"event": "ready", "stt": "placeholder", ...}`.)

### Phase 2: Python Worker — Input Path

**Goal:** worker captures audio, detects wake, transcribes; no TTS yet.

**Deliverables:**

```
voice_worker/main.py               # state machine: IDLE → CAPTURING → IDLE (no THINKING/SPEAKING yet)
voice_worker/audio_io.py           # RawInputStream wiring
voice_worker/wake_word.py          # WakeWordEngine interface + OpenWakeWordEngine (loads pretrained hey_jarvis)
voice_worker/vad.py                # Silero wrapper
voice_worker/stt.py                # faster-whisper wrapper with hallucination filter
voice_worker/events.py             # JSON framing helpers
voice_worker/test_fixtures/        # canned wav: "hey jarvis que horas sao", silence, hallucination-trigger
voice_worker/tests/                # Python unit tests (pytest, optional — see Testing Strategy)
```

**Manual verification (cannot be automated cheaply):**

- [x] Run `python -u voice_worker/main.py` in a terminal, speak "hey jarvis,
  que horas são", confirm sequence of stdout events: `ready` → `wake` →
  `transcript {text: "que horas são"}`. Verified end-to-end.
- [x] Say "hey jarvis" then stay silent: turn is silently discarded with a
  `# discarding turn: no speech within 3.0s after wake` log line (refined
  from the original plan — discard before STT is cleaner than emitting an
  empty transcript). Verified.
- [x] No false wakes during normal pt-BR conversation. Verified across
  several minutes of natural speech.

**Out of scope additions discovered during manual verification (included in
the same commit as polish, see `0a2d6dd`):**

- [x] Audio chime (~200 ms, 660 → 880 Hz, fade in/out) plays ~1 s after
  wake so the user knows the system is listening, without overlapping
  the tail of their own "jarvis" utterance.
- [x] Lookback buffer (~380 ms) prepended on `SPEECH_STARTED` so the
  leading phoneme isn't clipped by Silero's detection latency.
- [x] Hotwords bias for tech vocabulary so "ubuntu", "linux", "terminal",
  etc. aren't rewritten as "mundo", "linho", etc.
- [x] Whisper internal thresholds tightened plus pt-BR YouTube
  hallucination patterns added to the deny-list.
- [x] Whisper default model size raised from `small` to `medium` for
  meaningful pt-BR accuracy improvement.

### Phase 3: Python Worker — Output Path

**Goal:** worker can speak on demand. Still no Ruby integration.

**Deliverables:**

```
voice_worker/tts.py                # PiperSpeaker, sentence streaming, abort()
voice_worker/main.py               # extends state machine: accepts speak/interrupt commands
voice_worker/audio_io.py           # OutputStream added
```

**Manual verification:**

- [ ] Worker running, send `{"action":"speak","text":"olá, tudo bem"}` on
  stdin, audio plays through default sink, `speaking_start` and
  `speaking_end {aborted: false}` events arrive.
- [ ] Send `speak` with a 4-sentence paragraph, then `interrupt` after
  first sentence — playback stops within ~50 ms.
- [ ] Default voice is `pt_BR-faber-medium` and sample rate matches the
  voice config file.

### Phase 4: Ruby Bridge + VoiceListener + Full Turn

**Goal:** one full voice turn works end-to-end (no barge-in, no REPL pre-emption).

**Deliverables:**

```
lib/voice_worker.rb                # new — Open3.popen2e, NDJSON streaming, supervisor
lib/voice_listener.rb              # new — state machine, TurnLock acquisition, calls Assistant
lib/voice_mirror.rb                # new — prints 🎙 você: / 🔊 jarvis:
bin/assistant                      # modified — wire voice subsystem, at_exit pgroup kill

spec/voice_worker_spec.rb          # tests with Open3 stubbed (StringIO for stdio, fake wait_thr)
spec/voice_listener_spec.rb        # tests with VoiceWorker double + Assistant double
spec/voice_mirror_spec.rb          # tests output formatting with StringIO
```

**Acceptance criteria:**

- [ ] `bundle exec rake` green.
- [ ] Every new spec exercises the full method body with all collaborators
  stubbed — no real subprocess, no real audio (brainstorm Quality Bar
  litmus test).
- [ ] End-to-end manual: launch `./bin/assistant`, say "hey jarvis, que
  horas são", get a spoken pt-BR answer. Terminal shows:
  ```
  🎙 você: que horas são
  🔊 jarvis: São 14:32.
  >
  ```
- [ ] Voice turn correctly pushes user transcript and assistant reply into
  shared `ConversationHistory`. Typing a follow-up text question references
  the voice turn ("e que dia é hoje?" works correctly because Ollama sees
  the voice exchange in history).
- [ ] If voice worker fails to start (no Python, no models, etc.), REPL
  still works and prints a one-line `[voz indisponível: <reason>. Modo
  texto ativo.]` notice (brainstorm decision 11).

### Phase 5: REPL Pre-emption + TTY Hardening

**Goal:** REPL gracefully yields when wake fires during typing.

**Deliverables:**

```
lib/repl.rb                        # modified — raw mode, IO.select polling, pre-emption
spec/repl_spec.rb                  # new — drive REPL with StringIO and fake VoiceListener
```

**Acceptance criteria:**

- [ ] Typing "abra o nav" and then saying "hey jarvis, …" discards the
  unconfirmed buffer; after the voice turn, the prompt redraws blank
  (brainstorm decision 6).
- [ ] Hitting Enter on a normal line still works exactly as before for
  text-only operation.
- [ ] Ctrl-C in raw mode is caught (detected as `"\u0003"`), restores
  cooked mode, kills voice worker pgroup, exits cleanly.
- [ ] If `$stdin.tty?` is false (piped/redirected stdin, SSH without TTY,
  etc.), REPL skips raw mode and behaves exactly like the original
  blocking-`gets` implementation. Voice still runs.
- [ ] `at_exit { $stdin.cooked! }` and `trap("INT") { … }` / `trap("TERM") { … }`
  guarantee no leftover broken terminal on crash.

### Phase 6: Barge-in

**Goal:** re-saying wake during TTS aborts playback and starts a new capture.

**Deliverables:**

- Python worker: `wake_word` already runs continuously during `SPEAKING`;
  on detect, calls `tts.abort()` and transitions to `CAPTURING`. Sends
  `speaking_end {aborted: true}` then `wake` event.
- Ruby `VoiceListener`: handles `speaking_end {aborted: true}` by clearing
  any pending state; handles the subsequent `wake` event normally.
- Echo handling: worker subscribes to the AEC-cancelled source if
  `99-echo-cancel.conf` is present (auto-detect by listing PipeWire nodes).
  If not present, fall back to **suppressing wake for the entire `SPEAKING`
  duration plus 300 ms tail** — barge-in is then disabled but self-loop is
  prevented. Documented limitation.

**Acceptance criteria:**

- [ ] With AEC configured: re-saying "hey jarvis" mid-reply aborts the TTS
  in <100 ms and opens a new capture.
- [ ] Without AEC configured: TTS playback never self-triggers wake. The
  300 ms tail is enough to absorb the audio queue drain.
- [ ] In both modes, the aborted reply is **still in `ConversationHistory`**
  (correctness — the model thinks it spoke fully; this matches the user's
  mental model "the assistant said its piece, but I interrupted").
- [ ] `bin/setup-aec` script: detects PipeWire, writes
  `~/.config/pipewire/pipewire.conf.d/99-echo-cancel.conf` (after
  confirmation), restarts pipewire-pulse. Idempotent. Has a `--dry-run`
  mode that prints the planned config without writing.

### Phase 7: Hardening + Docs

**Goal:** all SpecFlow edge cases addressed; production-grade behavior.

**Deliverables:**

- Per-phase watchdogs (`CAPTURING` 15 s, `THINKING` 60 s, `SPEAKING` 20 s,
  worker silence 30 s) — implemented in `VoiceListener`.
- Supervisor restart: on worker EOF or `error {recoverable: false}`,
  `VoiceListener` attempts one restart with 5 s backoff. On second failure,
  enters `DEGRADED` permanently for the rest of the session.
- `/reset` during a voice turn: REPL blocks until `state == :idle`, then
  proceeds. Print a "(aguardando turno de voz terminar)" notice if the wait
  exceeds 1 s.
- Long-output truncation: in `VoiceListener`, if the assistant reply
  exceeds 800 characters, the `speak` command is given only the first
  paragraph plus the literal append "Resposta completa no terminal." —
  the full text is still printed by `VoiceMirror`.
- `update_ubuntu`-like long tools: before invoking any tool, the listener
  speaks a fixed bridge utterance — "executando, aguarde". (Trigger is per-
  tool-call, not per-tool — applies to every tool the model invokes within
  a voice turn.)
- `README.md` updated with a "Voice mode" section, prerequisites, troubleshooting,
  and an explicit limitations list.
- `docs/solutions/2026-05-11-ruby-python-audio-bridge.md` — institutional
  knowledge file documenting the threading model, IPC protocol, AEC setup,
  and the brainstorm-decided trade-offs. This is the first entry in the
  (newly created) solutions directory.

**Acceptance criteria:**

- [ ] All 16 SpecFlow scenarios from "System-Wide Impact / Failure Propagation"
  below are exercised by integration tests or documented as out-of-scope.
- [ ] Killing the Python worker manually mid-turn: VoiceListener prints
  notice, attempts one restart, recovers (or enters DEGRADED on second fail).
- [ ] Unplugging the USB mic mid-session: worker emits `mic_lost`,
  VoiceListener prints notice, enters DEGRADED.
- [ ] `bundle exec rake` green. New cop offenses: zero.

## Alternative Approaches Considered

### Pure Ruby (CLI tools per turn, no Python worker)

**Rejected.** Spawning whisper.cpp + piper per turn adds 200-800 ms of model
load latency to every turn. Wake-word detection still requires a long-running
process (continuous mic stream + ML inference). Splitting wake into a
separate Ruby process and STT/TTS into one-shot CLIs is more moving parts,
not fewer. Barge-in requires killing `aplay` subprocess (~50-200 ms tail) vs
in-process `OutputStream.abort()` (~10 ms).

### Two Python workers (capture process + tts process)

**Rejected.** Two subprocesses doubles the IPC surface and adds cross-process
coordination for barge-in (capture proc detects wake → must IPC to tts proc
→ tts proc aborts). Single worker keeps wake-detection and tts-output on the
same thread, so abort is a local method call.

### Porcupine + bare "jarvis"

**Rejected outright.** Better detection quality for `"jarvis"` without the
"hey" prefix, but requires creating an account at console.picovoice.ai and
embedding an AccessKey. Even though detection itself runs offline, the
signup violates the project's "free, open-source, offline, no signup, no
usage limit" policy (see memory: `feedback_open_source_only`). Not exposed
as an opt-in either — users who want bare `"jarvis"` should pursue the
custom-trained openWakeWord path below.

### Custom-trained openWakeWord "jarvis" model as v1 default

**Considered, deferred to future work.** Same engine as our default
(openWakeWord, Apache-2.0), but with a model we train ourselves to
recognize bare `"jarvis"`. Stays fully open-source and offline. Cost: a
~10-30 minute one-time training step in `bin/setup-voice` that generates
synthetic positives via Piper (the multiple pt-BR voices) and pulls
public-domain negatives from Mozilla Common Voice (CC0). Out of v1 scope
because the pretrained `hey_jarvis` model is sufficient and ships without
training risk. The `WakeWordEngine` abstraction is kept in place so this
upgrade is purely additive when it lands.

### Inject "this turn will be spoken" hint into the system prompt for voice turns

**Considered during brainstorm, rejected explicitly by user (decision 9).**
The user wants voice turns to share the exact same prompt as text turns.

### Replace REPL entirely or add `--voice` flag

**Considered during brainstorm, rejected explicitly by user.** The user wants
voice as an asynchronous channel that drops in on wake word, while the text
REPL remains primary.

## System-Wide Impact

### Interaction Graph

A voice turn triggers this chain:

1. **Python worker** detects `hey jarvis` → emits `wake` event.
2. **VoiceListener** reads event → transitions IDLE → CAPTURING → REPL
   (polling) sees `state != idle` and clears its line buffer.
3. Worker emits `transcript {text}` → VoiceListener acquires **TurnLock**
   (REPL would now wait if it had Enter pending) → calls
   **ConversationHistory#push_user** (synchronized) → calls
   **Assistant#chat** which streams via **OllamaClient** → may invoke
   **ToolRegistry#invoke** (e.g. `update_ubuntu`) → pushes assistant
   message + any tool results to history.
4. VoiceListener feeds the streamed reply to **VoiceWorker#speak** in
   sentence chunks → worker plays via **Piper → OutputStream**.
5. Worker emits `speaking_end` → VoiceListener releases TurnLock →
   transitions back to IDLE → REPL polling sees IDLE and redraws prompt.

### Error Propagation

| Layer | Failure | Caught at | Resulting state |
|---|---|---|---|
| Python worker (`stt`, `tts`, `wake`) | Recoverable error (e.g. transient PortAudio glitch) | Worker emits `error {recoverable: true}` | Listener logs, returns to IDLE. |
| Python worker | Unrecoverable error (model load failed at runtime, library import error) | Worker emits `error {recoverable: false}` then exits | Listener attempts 1 restart; if still failing, enters DEGRADED. |
| Worker process | Crash without event (SIGKILL, segfault) | Listener detects EOF on stdout | Same as unrecoverable error. |
| `Assistant#chat` | `Net::HTTPError`, Ollama 4xx/5xx | Caught in VoiceListener#run | Listener says "não consegui responder" via TTS, returns to IDLE. Voice subsystem stays alive. |
| `ToolRegistry#invoke` | Already returns string with "Error:" prefix | Unchanged behavior | Model interprets the error string and replies normally. |
| `ConversationHistory#push_*` (under monitor) | Cannot fail | n/a | n/a |
| Watchdog timeout | Per-phase exceeded | Listener forces phase abort | Returns to IDLE with notice. |

### State Lifecycle Risks

| Risk | Mitigation |
|---|---|
| Voice turn pushes `user` message, then `Assistant#chat` crashes before pushing `assistant` reply. | `Assistant#chat` already does this without protection (existing risk). Voice does not add new risk. Future improvement: wrap each chat call in a transaction-like helper. Out of scope for v1. |
| `/reset` is called from text while voice turn is mid-flight. | REPL blocks on `TurnLock#synchronize { history.reset }`; voice turn finishes first. |
| Worker dies after pushing user transcript but before reply. | The user message stays in history; next turn (text or voice) sees an unanswered user message at the end. Ollama tolerates this (will generate a reply). Acceptable. |
| Barge-in mid-TTS: full reply is in history but user only heard part. | By design (see brainstorm: model thinks it spoke fully; user knows they interrupted). |
| Tool call mid-voice-turn (e.g. `update_ubuntu` runs 20s). | Bridge utterance "executando, aguarde" played before tool invocation (Phase 7). Tool runs synchronously; user hears silence after the bridge, then the tool result is read out. |

### API Surface Parity

The voice channel reuses **every** existing surface (`Assistant`, `Tool*`,
`OllamaClient`, `Modelfile`). The user-facing surface gains:

- Wake-word triggered turn ("hey jarvis, …").
- Same `/reset` / `/exit` REPL commands (no new slash commands per
  brainstorm decision — no `/mic on|off`).
- Same `tools/*.rb` are available to the voice channel with identical
  behavior (brainstorm decision 10).

No new tools are added in this plan. Future tools work transparently for
both channels.

### Integration Test Scenarios

These five cross-layer scenarios are out of scope for fully-automated
testing (they touch real audio devices and ML models). They are listed as
**manual acceptance criteria** to run before merge:

1. **Happy path**: launch, say "hey jarvis, que horas são", get spoken
   reply, terminal mirrors transcript and reply.
2. **Barge-in**: launch, say "hey jarvis, conta uma piada", interrupt
   mid-reply with another "hey jarvis, ok obrigado" — first reply aborts
   cleanly, second turn proceeds.
3. **Pre-emption**: launch, start typing "abra o n", say "hey jarvis,
   abra o navegador" — typed buffer is discarded, browser opens, no leftover
   text on the prompt.
4. **Mixed channels**: type one question, get text reply; immediately say
   "hey jarvis, e quantas pessoas moram aqui?" — voice turn correctly
   references the prior text answer (history sharing works).
5. **Worker crash**: launch, manually `kill -9` the python process, attempt
   another wake-word — listener detects EOF, restarts once, recovers.

## Acceptance Criteria

### Functional Requirements

- [ ] Wake word "hey jarvis" (default) triggers a voice turn with end-to-end
  latency (wake detection → first audio of reply) under 4 s on a modern
  CPU-only laptop.
- [ ] Reply is played through default audio sink in Brazilian Portuguese
  via Piper `pt_BR-faber-medium`.
- [ ] Voice turn correctly invokes existing tools (`open_browser`,
  `update_ubuntu`) just like text turns.
- [ ] Voice and text share `ConversationHistory` — multi-turn conversation
  works across channels.
- [ ] Barge-in: re-saying wake interrupts TTS within 100 ms (with AEC) or
  is gracefully disabled with self-loop prevention (without AEC).
- [ ] REPL pre-emption: typed-but-unsent input is discarded when wake fires.
- [ ] `🎙 você: <transcript>` and `🔊 jarvis: <reply>` print to terminal.
- [ ] On boot failure of any voice dependency, REPL still works and prints
  `[voz indisponível: <reason>. Modo texto ativo.]` once.

### Non-Functional Requirements

- [ ] **Performance**: Whisper transcription of a 10-second pt-BR utterance
  completes in <2 s on a 4-core CPU at int8. Piper first-audio-byte latency
  under 250 ms.
- [ ] **Resource budget**: <2 GB RAM peak with Ollama running. <600 MB disk
  for all model files.
- [ ] **Privacy / network policy**: zero outbound network traffic from the
  voice subsystem **at runtime** (verified by `tcpdump` test in Phase 7).
  Network access is permitted only during one-time `bin/setup-voice`
  to download models from public mirrors (HuggingFace, GitHub releases) —
  no accounts, no API keys, no rate limits.
- [ ] **Robustness**: 30 minutes of continuous "hey jarvis" turns with no
  memory leak, no zombie processes, no audio glitches.
- [ ] **Pre-existing functionality**: every existing spec still passes.
  Text-only behavior is bit-identical to today when voice is disabled.

### Quality Gates (Non-Negotiable, per brainstorm Quality Bar)

- [ ] `bundle exec rubocop` exits with zero offenses. No `rubocop:disable`
  added without a justification comment.
- [ ] `bundle exec rspec` exits 0. New specs for every new class.
- [ ] **DI litmus test** (brainstorm): every new orchestrator class can be
  instantiated in a spec with all collaborators stubbed, and exercise its
  full method without touching a real microphone, real STT/TTS binary, or
  real Ollama HTTP. Specifically:
  - `VoiceWorker` accepts a `spawner:` kwarg (default `Open3`) that can be
    replaced with a fake returning `StringIO`-based IO objects.
  - `VoiceListener` accepts `worker:`, `assistant:`, `history:`, `mirror:`,
    `lock:` — all injected.
  - `VoiceMirror` accepts an `output:` IO kwarg.
- [ ] **DRY check**: no duplication between `VoiceListener` and `REPL` —
  `VoiceMirror` exists specifically to deduplicate formatting concerns.
- [ ] **SRP check**: each new class has a 3-6 line docstring stating its
  single responsibility (matches existing repo style — see
  lib/ollama_client.rb:5-9).
- [ ] No `# frozen_string_literal: true` headers (project convention).
- [ ] Method length ≤20, class length ≤100, line length ≤120 (existing
  RuboCop limits).

## Success Metrics

| Metric | Target |
|---|---|
| Time from wake detection to first reply audio | < 4 s (typical), < 6 s (worst case) |
| Wake-word false positive rate in conversational ambient noise | < 1 per hour |
| Wake-word false negative rate (saying "hey jarvis" clearly) | < 5% |
| pt-BR STT word error rate on conversational utterances | < 15% |
| Process zombie / leak count after 1 hour | 0 |
| Memory growth after 30 min continuous use | < 50 MB |

These will not be automated in CI for v1. Manual measurement during
Phase 7 verification.

## Dependencies & Prerequisites

### System Packages (Ubuntu 24.04+ assumed)

```bash
sudo apt install libportaudio2 alsa-utils python3-venv python3-pip
# Optional but recommended for barge-in:
sudo apt install pipewire pipewire-pulse wireplumber  # default on 24.04
```

### Python Dependencies (pinned in `voice_worker/requirements.txt`)

```
openwakeword==0.6.0
silero-vad==5.1.2
faster-whisper==1.0.3
sounddevice==0.4.6
numpy==1.26.4
```

Versions are confirmed live in 2026; the setup script may pin to slightly
newer minor versions if the pin fails to install.

### Binary Downloads (handled by `bin/setup-voice`)

| Resource | Source | Disk |
|---|---|---|
| Piper binary | `https://github.com/rhasspy/piper/releases/latest/download/piper_linux_x86_64.tar.gz` | ~50 MB |
| Piper voice `pt_BR-faber-medium.onnx` + `.onnx.json` | `huggingface.co/rhasspy/piper-voices` | ~60 MB |
| Whisper `small` int8 (auto-downloaded by faster-whisper on first use) | HuggingFace | ~250 MB |
| openWakeWord `hey_jarvis` model (auto via `openwakeword.utils.download_models()`) | GitHub release | ~10 MB |

Total disk: ~600 MB. All under `voice_worker/models/` (gitignored).

### Ruby Dependencies

**None new.** `Open3`, `IO.select`, `io/console`, `JSON`, `Monitor`, `Thread`
are all stdlib. The Gemfile is unchanged.

### License & Network Audit (Non-Negotiable Policy)

Every voice-subsystem dependency passes the 4-rule open-source policy:
**(1) open-source permissive license, (2) offline at runtime, (3) no signup
or account, (4) no usage limit.** Network is permitted **only** during
`bin/setup-voice` for one-time downloads from public mirrors.

| Dependency | License | Offline at runtime | Signup? | Limit? |
|---|---|---|---|---|
| openWakeWord (engine + `hey_jarvis` model) | Apache-2.0 | ✅ | No | None |
| Silero VAD | MIT | ✅ | No | None |
| faster-whisper (CTranslate2) | MIT | ✅ | No | None |
| Whisper `small` model weights | MIT | ✅ | No | None |
| Piper TTS (rhasspy/piper, NOT the GPL-3 fork) | MIT | ✅ | No | None |
| Piper voice `pt_BR-faber-medium` | MIT (LJSpeech-derived) | ✅ | No | None |
| sounddevice (Python binding) | MIT | ✅ | No | None |
| libportaudio2 (apt) | MIT-like | ✅ | No | None |
| numpy | BSD | ✅ | No | None |
| PipeWire `module-echo-cancel` (optional, Phase 6) | LGPL | ✅ | No | None |

**Explicitly rejected** (do not re-introduce in any future phase):

- Porcupine / Picovoice — signup required.
- Any commercial STT/TTS API (OpenAI, ElevenLabs, Google, Azure) — signup +
  network + usage limit.
- Any model whose distribution requires accepting an EULA or HF gated access.

### Optional: PipeWire Echo Cancellation

Run `bin/setup-aec` (Phase 6) to install:
`~/.config/pipewire/pipewire.conf.d/99-echo-cancel.conf`. Restart pipewire-pulse
to activate. Without this, barge-in is disabled but the assistant still
functions (self-loop is suppressed via 300 ms wake-mute during TTS).

### Configuration (.env.example additions)

```bash
# Voice subsystem
VOICE_ENABLED=true                              # set false to skip voice subsystem entirely
WAKE_WORD_MODEL=hey_jarvis                      # openwakeword pretrained model name
PIPER_MODEL=pt_BR-faber-medium                  # voice file under voice_worker/models/
WHISPER_MODEL_SIZE=small                        # tiny|base|small|medium
WHISPER_COMPUTE_TYPE=int8                       # int8|float32
VOICE_WORKER_LOG_LEVEL=INFO                     # DEBUG|INFO|WARNING|ERROR
```

## Risk Analysis & Mitigation

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Whisper hallucinates pt-BR text on silence (". obrigado. obrigado.") | Medium | Confusing replies | Hallucination filter: `no_speech_prob > 0.6` + deny-list of known repetition patterns + minimum 400 ms duration. (Phase 2.) |
| TTS audio self-triggers wake word | High without AEC | Self-loop, bad UX | AEC via PipeWire `module-echo-cancel` (Phase 6); fallback: suppress wake during own speech, 300 ms tail. |
| Python worker hangs (faster-whisper deadlock on bad buffer) | Low | Voice freezes silently | Per-phase watchdog timeouts + worker stdout-silence watchdog 30 s. (Phase 7.) |
| Mic unplugged / Bluetooth disconnect mid-session | Medium | Voice dies silently | Worker emits `mic_lost`; listener prints notice, enters DEGRADED. (Phase 7.) |
| Worker zombification on Ruby crash | High if not handled | Mic busy on next launch | `Process.spawn(..., pgroup: true)` + `at_exit { Process.kill('-TERM', pgid) }`. (Phase 4.) |
| Two `wake` events race ("hey jarvis hey jarvis") | High | Stacked turns / wasted compute | State machine drops wake events in `CAPTURING` and `THINKING`. (Phase 4.) |
| Open3 deadlock if Python logs heavily to stderr | Medium | Worker hangs | Use `popen2e` (merge stderr+stdout); drop log lines via `# ` prefix. (Phase 4.) |
| User runs over SSH without audio device | Low | Voice can't init | Skip voice subsystem entirely if `$stdin.tty?` is false OR audio device enumeration fails. Text-only stays available. (Phase 5.) |
| Ctrl+C leaves terminal in raw mode | Medium | Broken shell after exit | `at_exit { $stdin.cooked! }` + trap INT/TERM. (Phase 5.) |
| pt-BR speaker's "hey jarvis" misdetected | Medium | Wake misses | Tune threshold (start 0.5, lower to 0.4 if frequent misses); if miss rate stays high, train a custom pt-BR-tuned openWakeWord model (Future Considerations). No Porcupine fallback — see memory: `feedback_open_source_only`. |
| Ollama is slow (>20 s for reply) | Medium | User says wake again | Watchdog at 60 s; wake events during THINKING are dropped (state machine). User can retry after timeout. |
| Long reply or tool output → minute-long TTS | Medium | Tedious UX | 800-char truncation in `VoiceListener`, append "Resposta completa no terminal." (Phase 7.) |
| User pastes multi-line content during wake | Low | Lost paste | Documented limitation. Paste buffer is flushed on pre-emption. |

## Resource Requirements

**Implementation effort estimate:** ~5-8 working days for a single
developer fluent in Ruby + Python.

- Phase 1: 0.5 day
- Phase 2: 1.5 days (most ML library wiring)
- Phase 3: 0.5 day
- Phase 4: 1.5 days (Ruby bridge + first end-to-end)
- Phase 5: 1 day (raw-mode REPL is fiddly)
- Phase 6: 1 day
- Phase 7: 1-2 days (hardening + docs + integration testing)

**Runtime resources** (with Ollama qwen3:14b also running):

- RAM: ~6 GB Ollama + ~1.2 GB voice worker = ~7.2 GB peak
- Disk: ~600 MB voice models (~9 GB total with Ollama model)
- CPU: 1-2 cores during a voice turn, ~0.5 core idle (wake-word continuous)

## Future Considerations

These are explicitly out of scope for v1 but informed the architecture:

- **Custom-trained "jarvis"-only wake word.** Train an openWakeWord model
  with Piper-pt-BR-generated positive samples. Drops the "hey" prefix
  without requiring Porcupine. The `WakeWordEngine` abstraction in
  `voice_worker/wake_word.py` already supports it.
- **Streaming STT (partial transcripts).** faster-whisper supports
  word-level timestamps; emit incremental `partial_transcript` events
  for a "live caption" feel. Requires UI changes to the mirror.
- **Voice commands for the REPL itself.** "hey jarvis, /reset", "hey
  jarvis, sair". Easy to add as a pre-filter in `VoiceListener` before
  the transcript reaches `Assistant`.
- **Voice profiles per user.** Speaker identification + per-speaker
  history. Significant scope.
- **Push-to-talk fallback.** Hold a hotkey instead of wake word, for
  noisy environments where wake-word accuracy fails.
- **TTS personality differentiation.** A second Modelfile
  (`assistant-voice`) with a shorter / more conversational system prompt,
  optionally chosen per turn — this was Option (c) in brainstorm question 9
  and rejected by the user, but could be revisited if voice replies feel
  too text-formatted in practice.

## Documentation Plan

- [ ] **README.md**: add a "Voice mode" section after "Run", documenting:
  installation steps (`bin/setup-voice`), default wake word, optional AEC
  setup (`bin/setup-aec`), environment variables, known limitations
  (no barge-in without AEC, paste-during-wake is lost).
- [ ] **docs/solutions/2026-05-11-ruby-python-audio-bridge.md**: institutional
  knowledge entry. Topics: why a Python worker (one IPC boundary, not many);
  threading model (main + listener + stderr drain); IPC protocol details;
  hallucination filter rationale; AEC trade-offs; what to do if the worker
  hangs.
- [ ] **voice_worker/README.md**: how to run the worker standalone for
  debugging, including manual JSON commands to send.
- [ ] **.env.example**: documented voice env vars with defaults.

## Sources & References

### Origin

- **Brainstorm document**: [docs/brainstorms/2026-05-11-voice-mode-brainstorm.md](../brainstorms/2026-05-11-voice-mode-brainstorm.md)
  - Key decisions carried forward: STT+TTS full duplex, 100% local stack,
    wake word "jarvis" → "hey jarvis" (engine-driven refinement), VAD-pure
    end-of-utterance, wake-during-TTS barge-in, single process + shared
    history with mutex, voice pre-empts unconfirmed REPL buffer, terminal
    mirroring, no per-channel prompt change, channel-agnostic tools,
    graceful degrade on audio failure.
  - Quality bar: RuboCop clean, RSpec coverage per class, DRY, DI litmus
    test for every new orchestrator.
  - Open questions resolved here: wake-word engine (openWakeWord default,
    Porcupine opt-in); STT engine (faster-whisper small int8); TTS engine
    (Piper pt_BR-faber-medium); audio bridge (Python worker via NDJSON
    stdio); REPL non-blocking mechanism (io/console raw + IO.select polling);
    TTS streaming (sentence-level, not token-level).

### Internal References

- `lib/ollama_client.rb:48-65` — NDJSON streaming template for `VoiceWorker`.
- `lib/assistant.rb:19-31` — chat orchestration loop, unchanged by this plan.
- `lib/conversation_history.rb` — entire file becomes monitor-protected.
- `lib/repl.rb` — entire file rewritten in Phase 5 for raw mode.
- `tools/update_ubuntu.rb:16-20` — example of `Open3.capture2e` (one-shot).
  `VoiceWorker` uses `popen2e` (long-lived) — different shape.
- `spec/assistant_spec.rb:7-14` — canonical pattern for stubbing a streaming
  worker via yielding double.
- `.rubocop.yml` — class length 100, method length 20, line length 120,
  no `frozen_string_literal`.
- `Rakefile` — `bundle exec rake` runs rubocop then rspec.

### External References

- [openWakeWord (GitHub)](https://github.com/dscripka/openWakeWord) — wake-word model and Python API.
- [Picovoice Porcupine](https://github.com/Picovoice/porcupine) — opt-in alternative wake-word engine.
- [Silero VAD (v5+)](https://github.com/snakers4/silero-vad) — VAD model, must feed 512-sample chunks.
- [faster-whisper (SYSTRAN)](https://github.com/SYSTRAN/faster-whisper) — STT engine, CTranslate2 backend.
- [Piper TTS (rhasspy)](https://github.com/rhasspy/piper) — TTS binary and voices; note 2025 fork to OHF-Voice/piper1-gpl.
- [Piper voices list](https://github.com/rhasspy/piper/blob/master/VOICES.md) — pt-BR voices.
- [sounddevice (PortAudio)](https://github.com/spatialaudio/python-sounddevice) — audio I/O.
- [PipeWire echo-cancel](https://docs.pipewire.org/page_module_echo_cancel.html) — AEC config.
- [Ruby Open3 docs](https://docs.ruby-lang.org/en/3.3/Open3.html) — subprocess management.

### Related Work

- None in this repo. Voice mode is a new subsystem.
