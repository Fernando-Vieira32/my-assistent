# Voice Worker

Python subprocess spawned by the Ruby `VoiceListener` to handle the local
audio pipeline (wake-word detection, VAD, STT, TTS). Communicates with
Ruby over stdin/stdout using one JSON object per line (NDJSON).

## Status

**Phase 1 (current):** placeholder that emits a single `ready` event and
waits for stdin to close. Real audio handling lands in subsequent phases.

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

## Run standalone (for debugging)

After `bin/setup-voice` has provisioned the venv:

```bash
voice_worker/venv/bin/python -u voice_worker/main.py
```

Expected output (one line, then it waits):

```json
{"event":"ready","stt":"placeholder","tts":"placeholder","wake":"placeholder"}
```

Shut it down with Ctrl-D (closes stdin) or by sending:

```json
{"action":"shutdown"}
```

## Layout (target — most files arrive in later phases)

| File | Phase | Responsibility |
|---|---|---|
| `main.py` | 1 | Event loop, command dispatch, state machine. |
| `audio_io.py` | 2 | `sounddevice` input/output streams. |
| `wake_word.py` | 2 | openWakeWord pretrained `hey_jarvis` model. |
| `vad.py` | 2 | Silero VAD streaming. |
| `stt.py` | 2 | faster-whisper transcription. |
| `tts.py` | 3 | Piper TTS playback. |
| `events.py` | 2 | JSON framing helpers. |
