---
date: 2026-05-11
topic: voice-mode
---

# Voice Mode (Wake-Word Triggered, Always Listening)

## What We're Building

An always-on voice channel that runs alongside the existing text REPL, in the
same process. A background `VoiceListener` thread continuously monitors the
microphone and waits for the wake word `"jarvis"`. On detection, it captures
the user's utterance (VAD-bounded), transcribes it (STT), feeds the text into
the existing `Assistant` (shared `ConversationHistory`), and plays the reply
through TTS. Each voice turn is transactional — wake word starts it, end of
TTS ends it. There is no persistent "voice mode": every voice turn begins with
a fresh wake word.

The whole stack runs 100% locally (no cloud STT/TTS), matching the project's
local-first stance (local Ollama, `.env` chmod 600).

## Why This Approach

Three alternatives were considered for how voice coexists with text: (a)
replace the REPL entirely, (b) separate binary, (c) flag on the same binary.
The user rejected all three: voice should not be a "mode" the user enters or
exits, it should be an asynchronous channel that activates by hearing the wake
word, while the text REPL stays primary and synchronous. This preserves the
current single-binary workflow (`bin/assistant`), keeps text-typing as the
default interaction, and lets voice "drop in" only when explicitly summoned.

Sharing one `ConversationHistory` (with a mutex) ensures both channels feed
the same `Assistant` — voice and text are the same conversation, just two
input/output surfaces. This honors SRP: the `Assistant`, `OllamaClient`,
`ToolRegistry`, and `Tool` classes don't change at all.

## Key Decisions

- **STT + TTS (full duplex voice)** — both directions, not just input.
  Rationale: user explicitly asked for "Alexa-like" experience.
- **100% local stack** — fits the project's local-first model; no cloud
  dependency, no API keys, no per-call cost.
- **Wake word: `"jarvis"`** — pre-existing keyword (no custom training).
  Concrete engine (Porcupine vs openWakeWord) deferred to planning phase.
- **End-of-utterance: pure VAD (silence detection)** — natural, no fixed
  windows, no explicit "done" word required.
- **Barge-in: re-saying `"jarvis"` interrupts TTS** and opens a new capture.
  Avoids false positives from arbitrary background noise.
- **Coexistence: single process, two frontends, one shared history.** The
  `VoiceListener` runs as a daemon thread; the `REPL` runs in the
  foreground. `ConversationHistory` gains a mutex.
- **Pre-emption: voice wins over half-typed text.** When `"jarvis"` fires
  while the user is mid-typing (Enter not pressed yet), the REPL discards
  the unconfirmed buffer and yields to voice. After the voice turn ends,
  the REPL returns with a clean prompt. Implementation implication: REPL
  must move from blocking `gets` to non-blocking input (e.g. `IO.select` +
  `io/console` raw mode) so it can be aborted.
- **Terminal mirroring**: every voice turn is also printed to the terminal
  with prefixes `🎙 você: <transcript>` / `🔊 jarvis: <reply>`. Keeps a
  visible audit trail and helps diagnose STT errors.
- **No prompt change for voice turns.** The model receives the same
  history and same system prompt as a text turn. Reply length and style
  are not adjusted by channel.
- **Tools are channel-agnostic.** Voice has the same tool-calling powers as
  text, no per-tool confirmation, no whitelist. This is acceptable because
  the assistant is single-user and locally-controlled.
- **Audio failure degrades gracefully.** If wake-word/STT/TTS dependencies
  fail to initialize at boot, the app still starts in text-only mode and
  prints a one-line notice explaining the failure. Audio failure never
  prevents text usage.
- **No `/mic on|off` slash command.** Voice is always armed when the
  process is running. Silencing voice = muting the mic at the OS level.

## Architectural Impact

**New classes (SRP, mirroring the existing tool/* breakdown):**

- `VoiceListener` — orchestrates one voice turn (wake → capture → STT →
  `Assistant#chat` → TTS). Daemon thread owner.
- `WakeWordDetector` — continuous audio stream → fires an event when
  `"jarvis"` is recognized.
- `VoiceCaptureVad` — records audio after the wake word until VAD reports
  end of utterance.
- `SpeechToText` — bytes → transcript (string).
- `TextToSpeech` — transcript stream → audio playback; supports an
  interrupt signal for barge-in.

**Changes to existing code (minimal):**

- `ConversationHistory` — wrap all mutations and reads in a `Mutex`.
- `REPL` — non-blocking input loop so the listener can pre-empt.
- `bin/assistant` — wire up the daemon thread and the graceful-degradation
  path.

**Unchanged:** `Assistant`, `OllamaClient`, `ToolRegistry`, `ToolLoader`,
`Tool`, `Modelfile`, every existing `tools/*.rb`.

## Quality Bar (Non-Negotiable)

All voice-mode code must ship under the same bar as the rest of the
project. This is part of "done", not a stretch goal.

- **RuboCop clean.** `bundle exec rubocop` must exit with zero offenses.
  `bundle exec rake` (rubocop + rspec) is the gate before any handoff.
  No inline `rubocop:disable` without a concrete reason in a comment.
- **RSpec coverage for every new class.** `VoiceListener`,
  `WakeWordDetector`, `VoiceCaptureVad`, `SpeechToText`, and
  `TextToSpeech` each get a spec file. Cover happy path **and** error
  paths (mic unavailable, STT empty result, TTS process failure,
  wake-word false negative behavior).
- **DRY, but not dogmatic.** Eliminate real duplication; do not invent
  premature abstractions. Two similar lines is not a pattern; three
  often is. No "shared base class" for `WakeWordDetector` /
  `VoiceCaptureVad` just because both touch audio — they have
  different responsibilities.
- **Low coupling ("not engessado").** Every new class takes its
  collaborators through the constructor (DI). No `new` inside a class
  body for a non-trivial collaborator. Every external dependency
  (binary process, audio device, model file) must sit behind an
  **adapter** that the orchestrator receives by injection — so specs
  can drive the whole `VoiceListener` flow with five fakes and zero
  real audio, zero real subprocess, zero real STT/TTS calls.

**Litmus test** before merging any new class: "Can I instantiate this
in a spec with all collaborators stubbed and exercise the full method
without touching the real microphone, real STT binary, real TTS binary,
or real Ollama HTTP?" If no, the class is over-coupled and must be
refactored before it ships.

## Open Questions (Deferred to Planning)

- **Wake-word engine**: Porcupine (free for personal use, very low CPU,
  proprietary, has a built-in `"jarvis"` keyword) vs openWakeWord (fully
  open source, has a `"hey jarvis"` pre-trained model).
- **STT engine**: whisper.cpp (which model size for pt-BR latency/quality
  balance) vs Vosk (smaller, lower quality, faster).
- **TTS engine**: Piper voice selection for pt-BR; check best-available
  Brazilian-Portuguese voice.
- **Audio I/O bridge**: pure Ruby via CLI tools (`arecord`, `aplay`, whisper
  binary, piper binary) vs a long-lived Python audio worker spoken to over
  stdio NDJSON. Trade-off: latency (persistent process) vs simplicity
  (one-shot CLIs per turn).
- **REPL non-blocking input mechanism**: `IO.select` polling vs `Readline`
  with signal handling vs `io/console` raw mode. Affects how cleanly the
  unconfirmed buffer is discarded on pre-emption.
- **TTS streaming**: feed Piper token-deltas from `Assistant#chat` as they
  arrive (start speaking before generation finishes) vs wait for the full
  reply. Streaming gives lower perceived latency but more state to manage
  for barge-in.

## Next Steps

→ `/workflows:plan` to choose concrete engines, design the audio bridge,
specify the non-blocking REPL mechanism, and define the test strategy
(unit tests for each new class; integration test for one full voice turn
using fixture audio).
