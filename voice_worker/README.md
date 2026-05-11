# Voice Worker

Python subprocess spawned by the Ruby `VoiceListener` to handle the local
audio pipeline (wake-word detection, VAD, STT, TTS). Communicates with
Ruby over stdin/stdout using one JSON object per line (NDJSON).

## Status

**Phase 2 (current):** input path works. Worker captures from the
default microphone, listens for "hey jarvis", records the following
utterance until Silero VAD reports silence, and transcribes via
faster-whisper in pt-BR. TTS lands in Phase 3 and full Ruby integration
in Phase 4.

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

2. Speak `"hey jarvis"` — a `wake` event arrives:

   ```json
   {"event":"wake","score":0.81}
   ```

3. Speak your utterance ("que horas são"), then stop. After ~600 ms of
   silence (or up to 15 s if you keep going), a `transcript` event:

   ```json
   {"event":"transcript","text":"que horas são","no_speech_prob":0.05,"duration_s":1.42}
   ```

Empty transcripts (Whisper hallucinations on silence or near-silence) are
filtered before reaching stdout — you'll see `"filtered":"too_short"`,
`"high_no_speech_prob"`, or `"hallucination:<pattern>"`.

Shut down with Ctrl-D (closes stdin) or by sending on stdin:

```json
{"action":"shutdown"}
```

## Layout

| File | Phase | Responsibility |
|---|---|---|
| `main.py` | 1 → 2 | Event loop, state machine (IDLE ↔ CAPTURING). |
| `audio_io.py` | 2 | `sounddevice.RawInputStream` mic capture into a queue. |
| `wake_word.py` | 2 | `OpenWakeWordEngine` (pretrained `hey_jarvis` model). |
| `vad.py` | 2 | `SileroVad` end-of-speech detector (512-sample frames). |
| `stt.py` | 2 | `WhisperTranscriber` + hallucination filter. |
| `tts.py` | 3 | Piper TTS playback (not yet implemented). |
| `events.py` | 1 → 2 | NDJSON framing helpers (`emit`, `log`, `parse_command`). |

## Tuning

| Knob | Where | Default | Effect |
|---|---|---|---|
| Wake-word threshold | `wake_word.OpenWakeWordEngine.DEFAULT_THRESHOLD` | 0.5 | Raise (e.g. 0.6) to cut false positives; lower (0.4) if it doesn't hear you. |
| End-of-speech silence | `vad.SileroVad(min_silence_ms=…)` | 400 ms | Higher = more pause tolerance, more capture-end latency. |
| Wake pre-roll discard | `main.WAKE_PRE_ROLL_DISCARD_S` | 0.6 s | Frames dropped right after wake detection so the tail of "hey jarvis" itself doesn't leak into the transcript. Reduce if the start of your utterance gets cut off. |
| Capture timeout | `main.CAPTURE_TIMEOUT_S` | 15.0 s | Hard cap so a wake-word that never gets followed by speech doesn't hold forever. |
| Whisper model size | `stt.WhisperTranscriber.DEFAULT_MODEL_SIZE` | `small` | `base` faster (~250 ms) but less accurate; `medium` slower (~5 s) more accurate. |
| Hallucination patterns | `stt.HALLUCINATION_PATTERNS` | tuple of strings | Add common ghost transcripts you encounter. |
