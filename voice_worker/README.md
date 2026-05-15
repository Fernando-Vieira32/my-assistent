# Voice Worker

Python subprocess spawned by the Ruby `VoiceListener` to handle the local
audio pipeline (wake-word detection, VAD, STT, TTS). Communicates with
Ruby over stdin/stdout using one JSON object per line (NDJSON).

## Status

**Phase 3 (current):** input + output paths both work. Worker captures
from the default microphone, listens for "hey jarvis", records and
transcribes the user's utterance, and can synthesize text back to the
speakers via Piper. Full Ruby integration lands in Phase 4.

See `docs/plans/2026-05-11-feat-voice-mode-jarvis-plan.md` for the full
roadmap, IPC protocol, and state machine.

## License & dependency policy

Every dependency is open-source (Apache-2.0, MIT, or BSD), works offline at
runtime, requires no signup or API key, and has no usage limit. Network is
used only during one-time `bin/setup-voice` to download model files from
public mirrors. See the "License & Network Audit" section of the plan for
the full table.

## System prerequisites

Before running `bin/setup-voice`, install:

```bash
sudo apt install python3-venv libportaudio2 alsa-utils
```

(`python3-venv` is what provides the `venv` module; on some Ubuntu builds
it ships as the version-specific `python3.10-venv` / `python3.12-venv`.)

`libportaudio2` is the runtime library that `sounddevice` (and thus the
mic capture) depends on. `alsa-utils` is used in Phase 6 for the
echo-cancel setup helper.

## Run standalone (for debugging)

After `bin/setup-voice` has provisioned the venv and pre-loaded the
models:

```bash
voice_worker/venv/bin/python -u voice_worker/main.py
```

Expected sequence on stdout:

1. One `ready` event once models and the mic stream are up:

   ```json
   {"event":"ready","stt":"faster-whisper:small:int8:pt","tts":"not_loaded","wake":"openwakeword:hey_jarvis"}
   ```

2. Speak `"hey jarvis"` — a `wake` event arrives immediately, and ~1 s
   later a short two-tone chime (~200 ms) plays through your speakers
   signaling "I'm listening". The delay gives you time to finish saying
   "jarvis" before the cue overlaps your voice.

   ```json
   {"event":"wake","score":0.81}
   ```

3. After the chime, speak your utterance ("que horas são"), then stop.
   After ~400 ms of silence (or up to 15 s if you keep going), a
   `transcript` event:

   ```json
   {"event":"transcript","text":"que horas são","no_speech_prob":0.05,"duration_s":1.42}
   ```

Empty transcripts (Whisper hallucinations on silence or near-silence) are
filtered before reaching stdout. The `filtered` field in a transcript
event names which rule caught it:

| Reason | Meaning |
|---|---|
| `too_short` | Audio buffer shorter than `MIN_DURATION_S` (400 ms). |
| `low_energy:<rms>` | RMS energy below `MIN_RMS_ENERGY` (~ambient noise, no real speech). |
| `high_no_speech_prob` | Whisper itself reported low confidence that the segment is speech. |
| `empty` / `punctuation_only` | Whisper produced no text or only punctuation. |
| `wake_echo:<normalized>` | Transcript is EXACTLY the wake-word echo (e.g. just "Hey, Jarvis!"). |
| `hallucination:<pattern>` | Known training-corpus hallucination (e.g. repeated "obrigado", "subscribe"). |

### Speaking (Phase 3)

Type or pipe a `speak` command on stdin while the worker is running:

```json
{"action":"speak","text":"Olá. Como posso ajudar você?"}
```

Sequence emitted back:

```json
{"event":"speaking_start"}
{"event":"speaking_end","aborted":false}
```

Long text is split on sentence boundaries (`.`, `!`, `?`, `;`, newline)
so the first sentence starts playing while later ones are synthesized.

To stop playback mid-utterance, send:

```json
{"action":"interrupt"}
```

The worker emits `speaking_end` with `"aborted":true`.

### Shutdown

Shut down with Ctrl-D (closes stdin) or by sending on stdin:

```json
{"action":"shutdown"}
```

## Layout

Files are grouped by concern. Three subpackages plus the top-level
entry point and (eventually) the composition root.

| Path | Responsibility |
|---|---|
| `main.py` | Bootstrap + event loop + state machine. Will shrink during the ongoing SRP refactor. |
| `audio/audio_io.py` | `sounddevice.RawInputStream` mic capture + `play_wake_cue` chime. |
| `audio/wake_word.py` | `OpenWakeWordEngine` (pretrained `hey_jarvis` model). |
| `audio/vad.py` | `SileroVad` end-of-speech detector (512-sample frames). |
| `audio/stt.py` | `WhisperTranscriber` + hallucination filter. |
| `audio/tts.py` | `PiperSpeaker`: subprocess-per-sentence synthesis, OutputStream playback, interrupt() from another thread. |
| `ipc/events.py` | NDJSON framing helpers (`emit`, `log`, `parse_command`) — the Ruby ↔ Python contract. |
| `state/` | (Reserved for the upcoming `TurnStateMachine`, `FollowupWindow`, `WakeCueScheduler`, `SpeakerController` classes.) |
| `ipc/` | (Will also host the upcoming `CommandPump`, `CommandDispatcher`.) |

## Tuning

| Knob | Where | Default | Effect |
|---|---|---|---|
| Wake-word threshold | `audio.wake_word.OpenWakeWordEngine.DEFAULT_THRESHOLD` | 0.5 | Raise (e.g. 0.6) to cut false positives; lower (0.4) if it doesn't hear you. |
| End-of-speech silence | `audio.vad.SileroVad(min_silence_ms=…)` | 400 ms | Higher = more pause tolerance, more capture-end latency. |
| Wake cue delay | `main.WAKE_CUE_DELAY_S` | 1.0 s | How long after wake fires before the "I'm listening" chime plays. Tuned so the cue doesn't overlap the user still finishing "jarvis". |
| Wake pre-roll discard | `main.WAKE_PRE_ROLL_DISCARD_S` | 1.4 s | Frames dropped right after wake detection. Covers the wake-word tail, the cue delay, and the cue itself so none of that leaks into the transcript. |
| No-speech-after-wake timeout | `main.NO_SPEECH_AFTER_WAKE_TIMEOUT_S` | 3.0 s | If you say "hey jarvis" and then stay silent this long, the turn is discarded — no STT call. Raise if you want more thinking time before speaking. |
| Capture timeout | `main.CAPTURE_TIMEOUT_S` | 15.0 s | Hard cap after speech actually started, so a runaway utterance doesn't hold forever. |
| Whisper model size | `audio.stt.WhisperTranscriber.DEFAULT_MODEL_SIZE` | `medium` | Drop to `small` for ~3x faster transcription at the cost of pt-BR accuracy on short utterances. |
| Whisper hotwords | `audio.stt.DEFAULT_HOTWORDS` | "ubuntu linux terminal navegador comando assistente" | Space-separated vocabulary boost. Unlike a prompt, hotwords don't bias the style or invent words on silence — they only raise the chance of recognizing these specific tokens. Add domain words you see being mis-transcribed. |
| Hallucination patterns | `audio.stt.HALLUCINATION_EMBEDDED_PATTERNS` + `WAKE_ECHO_PATTERNS` | tuples of strings | Add common ghost transcripts you encounter. Match is done on normalized (lowercase, no punctuation) form. |
