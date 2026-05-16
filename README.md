# my-assistent

A local conversational assistant for Ubuntu, with optional voice mode.

Talks to a local [Ollama](https://ollama.com) model (`qwen3:8b` by default)
and uses native tool calling to run a controlled set of system actions
(open the default browser, run `sudo apt update`, report the current
time/date). The assistant always replies in Brazilian Portuguese; the code,
schemas, system prompt, and tool names are in English.

Two ways to interact:

- **Text mode** — type at the prompt, read the stream. No extra setup.
- **Voice mode** — say `"hey jarvis"`, speak your question, hear the answer
  spoken back. Wake-word + STT + TTS run **fully offline** on your machine;
  no API keys, no signup, no rate limits.

The voice pipeline is a Python sidecar (`voice_worker/`) spawned by the Ruby
REPL and driven over NDJSON on stdin/stdout. Text and voice share one
conversation history.

## Requirements

- **Ruby** 3.3.4 (matches `.ruby-version`)
- **Bundler** 2.7+
- **[Ollama](https://ollama.com)** 0.20+ running locally on
  `http://localhost:11434`
- A pulled base model — default is `qwen3:8b`
- For voice mode: **Python 3.10+** with the `venv` module, plus PortAudio.

System packages for voice mode (Debian/Ubuntu):

```bash
sudo apt install python3-venv libportaudio2 alsa-utils
```

## Quick start — text mode only

```bash
bundle install
cp .env.example .env && chmod 600 .env
# Edit .env and set SUDO_PASSWORD if you want the update_ubuntu tool to work.

ollama create assistant-local -f Modelfile
bin/assistant
```

You should see:

```
Assistente local pronto. Comandos: /reset  /exit
>
```

Type `oi` and you'll get a streamed reply in pt-BR.

## Voice mode setup

The voice worker has its own Python virtual environment and pulls a few
hundred megabytes of models (wake word, VAD, STT, TTS) on first run.
`bin/setup-voice` automates the whole thing:

```bash
bin/setup-voice
```

This script:

1. Creates `voice_worker/venv/` with Python deps from
   `voice_worker/requirements.txt`.
2. Downloads the Piper TTS binary into `voice_worker/models/piper/`.
3. Downloads the `pt_BR-faber-medium` voice into
   `voice_worker/models/voices/`.
4. Pre-loads the wake-word, VAD, STT, and TTS models so the first real
   run starts instantly.
5. Runs a Piper synthesis sanity check.

It's idempotent — safe to re-run after pulling updates.

After it finishes, just run `bin/assistant`. If the voice subsystem comes
up, you'll see a line like:

```
[voz] pronto — wake=openwakeword:hey_jarvis stt=faster-whisper:medium tts=piper:pt_BR-faber-medium
```

If voice startup fails for any reason (no mic, missing PortAudio, etc.),
the REPL stays fully functional — text mode is the fallback.

### Audio output (PulseAudio)

If Piper plays but you hear nothing, the active PulseAudio sink may be
suspended or pointed at the wrong device. List your sinks:

```bash
pactl list short sinks
```

Pick the one that's actually wired up and set it in `.env`:

```bash
PULSE_SINK=alsa_output.usb-Jieli_Technology_USB_Composite_Device_...
```

The voice worker honors `PULSE_SINK` and routes its playback there
without changing your system default.

## Run

```bash
bin/assistant
```

REPL commands:

| Command  | Effect                                           |
|----------|--------------------------------------------------|
| `/reset` | Clear the conversation history (text and voice).|
| `/exit`  | Quit the REPL.                                   |

Example session — mixed text and voice:

```text
> olá, tudo bem?
Estou aqui, pronto para ajudar.
🎙 você: que horas são
🔊 jarvis: São 14 horas, 32 minutos e 7 segundos.
🎙 você: abra o navegador
🔊 jarvis: O navegador foi aberto com sucesso.
> /reset
histórico apagado.
> /exit
até logo!
```

### Voice mode flow

1. Worker streams 512-sample chunks from your default mic at 16 kHz.
2. **openWakeWord** scores each chunk against the pretrained `hey_jarvis`
   model. When the score crosses 0.5, a `wake` event fires.
3. After ~1 s a short two-tone chime plays — the "I'm listening" cue.
4. **Silero VAD** watches for the start of speech, then for ~400 ms of
   silence to mark the end.
5. The captured buffer goes to **faster-whisper** (`medium` int8, pt-BR)
   for transcription. Hallucinations (silence echoes, training-corpus
   artifacts, wake-word echo, etc.) are filtered before reaching the
   model.
6. The Ruby `Assistant` runs one chat turn against Ollama; tool calls
   are executed and looped back.
7. The reply is normalized (Markdown stripped, emojis removed, length
   capped) and sent to **Piper** for TTS playback.
8. A 30 s follow-up window opens after `speaking_end`: during that
   window, you can speak again **without** the wake word.

## Available tools

Tools live in `tools/*.rb` and are auto-loaded on boot.

| Tool name       | Arguments | What it does                                                    |
|-----------------|-----------|-----------------------------------------------------------------|
| `current_time`  | —         | Returns `Time.now` as hour/minute/second in pt-BR.              |
| `current_date`  | —         | Returns `Date.today` as day/month-name/year in pt-BR.           |
| `open_browser`  | —         | Runs `xdg-open about:blank`.                                    |
| `update_ubuntu` | —         | Runs `sudo apt update` non-interactively via `SUDO_PASSWORD`. The password is fed on stdin to `sudo -S` and never enters argv or the message stream. |

### Adding a new tool

Drop a new file in `tools/` and restart the REPL. No registry edits, no
boot-code changes — `ToolLoader` discovers the file, `ToolRegistry` exposes
the schema to the model, and the `Assistant` orchestrates the tool-calling
loop.

```ruby
# tools/show_uptime.rb
class ShowUptime < Tool
  tool_name "show_uptime"
  tool_description "Returns the system uptime."

  def call(**)
    `uptime`.strip
  end
end
```

To accept arguments, declare a JSON Schema via `tool_parameters`:

```ruby
tool_parameters(
  type: "object",
  properties: { name: { type: "string" } },
  required: ["name"]
)

def call(name:)
  "hello, #{name}"
end
```

The class must subclass `Tool`, declare `tool_name` and
`tool_description`, and implement `#call(**args)` returning a `String`.

## Configuration

`.env` is loaded by `dotenv`. Variables:

| Variable        | Default                    | Purpose                                       |
|-----------------|----------------------------|-----------------------------------------------|
| `SUDO_PASSWORD` | _(required by `update_ubuntu`)_ | Fed via stdin to `sudo -S`. Never argv. |
| `PULSE_SINK`    | _(unset)_                  | PulseAudio sink for TTS playback.             |
| `OLLAMA_URL`    | `http://localhost:11434`   | Base URL of the Ollama daemon.                |
| `OLLAMA_MODEL`  | `assistant-local`          | Model used for chat completions.              |

### Tuning the voice pipeline

Constants you may want to adjust. All are deliberately set as class-level
defaults so subclassing/DI is easy.

| Knob | Where | Default | Effect |
|---|---|---|---|
| Wake-word threshold | `voice_worker/audio/wake_word.py::OpenWakeWordEngine.DEFAULT_THRESHOLD` | 0.5 | Raise to cut false positives; lower if it doesn't hear you. |
| End-of-speech silence | `voice_worker/audio/vad.py::SileroVad(min_silence_ms=…)` | 400 ms | Higher = more pause tolerance, more end latency. |
| Wake pre-roll discard | `TurnStateMachine.WAKE_PRE_ROLL_DISCARD_S` | 1.4 s | Frames dropped right after wake fires so the wake-word tail and chime don't leak into the transcript. |
| No-speech-after-wake timeout | `TurnStateMachine.NO_SPEECH_AFTER_WAKE_TIMEOUT_S` | 3.0 s | If you stay silent after the wake word, the turn is discarded. |
| Capture timeout | `TurnStateMachine.CAPTURE_TIMEOUT_S` | 15.0 s | Hard cap after speech starts. |
| Follow-up window | `FollowupWindow.DEFAULT_WINDOW_S` | 30.0 s | How long after the assistant stops speaking you can talk again without a wake word. |
| Whisper model size | `voice_worker/audio/stt.py::WhisperTranscriber.DEFAULT_MODEL_SIZE` | `medium` | Drop to `small` for ~3× faster transcription with some pt-BR accuracy loss. |
| Whisper hotwords | `voice_worker/audio/stt.py::DEFAULT_HOTWORDS` | `ubuntu linux terminal navegador comando assistente` | Vocabulary boost — add domain words you see mis-transcribed. |

## Project structure

```
.
├── bin/
│   ├── assistant         # entry point: text + voice REPL
│   ├── setup-voice       # provision Python venv + download voice models
│   └── test              # run all tests (RuboCop + RSpec + pytest)
├── lib/                  # Ruby — one responsibility per file
│   ├── assistant.rb      # chat-turn orchestration (tool-calling loop)
│   ├── conversation_history.rb # in-memory message store (Monitor-protected)
│   ├── ollama_client.rb  # streaming HTTP client for /api/chat
│   ├── repl.rb           # terminal I/O loop + slash commands
│   ├── tool.rb           # base class + DSL for tools
│   ├── tool_loader.rb    # file discovery in tools/
│   ├── tool_registry.rb  # name → class map + schemas + invocation
│   ├── turn_lock.rb      # serializes text and voice turns (Monitor)
│   ├── voice_listener.rb # consumes worker events, drives one voice turn
│   ├── voice_mirror.rb   # terminal output formatting for voice events
│   ├── voice_text_normalizer.rb # strips Markdown/emojis before TTS
│   └── voice_worker.rb   # spawns Python sidecar + NDJSON IPC
├── tools/                # auto-loaded tools (one class per file)
├── voice_worker/         # Python sidecar (own venv, own tests)
│   ├── main.py           # bootstrap + composition root
│   ├── worker.py         # main loop
│   ├── audio/            # mic, wake word, VAD, STT, TTS
│   ├── state/            # FollowupWindow, WakeCueScheduler, SpeakerController, TurnStateMachine
│   ├── ipc/              # events.py, CommandPump, CommandDispatcher
│   ├── tests/            # pytest mirroring state/ and ipc/
│   ├── conftest.py       # shared fixtures (FakeClock, EventRecorder)
│   ├── pyproject.toml    # pytest config
│   ├── requirements.txt  # production deps
│   └── requirements-dev.txt # adds pytest + pytest-timeout
├── spec/                 # RSpec for Ruby (mirrors lib/ + tools/)
├── docs/                 # plans, brainstorms, task notes
├── Modelfile             # Ollama model definition (qwen3:8b + system prompt)
├── Rakefile              # rubocop + rspec + pytest
└── .env.example          # SUDO_PASSWORD, PULSE_SINK
```

The Ruby layer keeps strict Single Responsibility — each file in `lib/`
owns exactly one concern. The Python layer mirrors that, with the
`audio/`, `state/`, and `ipc/` subpackages.

## How text and voice share state

A single `ConversationHistory` is shared between the REPL and the
`VoiceListener`. A `TurnLock` (Ruby `Monitor`) serializes turns so the
text REPL and voice channel never race on the conversation. While voice
mid-turn, typing at the REPL waits for `Enter`; while you're typing,
voice events arrive but only one turn at a time talks to the model.

## Development

### Running tests

```bash
bin/test          # everything: RuboCop + RSpec + pytest
bin/test ruby     # skip pytest
bin/test python   # skip RuboCop + RSpec

# or, via rake:
bundle exec rake          # same as bin/test
bundle exec rake spec     # RSpec only
bundle exec rake rubocop  # lint only
bundle exec rake pytest   # Python tests only

# pytest direct (more control):
cd voice_worker && venv/bin/pytest -v
cd voice_worker && venv/bin/pytest tests/state/test_followup_window.py
```

The `pytest` rake task is opt-in: if `voice_worker/venv/bin/pytest`
isn't installed it skips with an install hint, so people who haven't run
`bin/setup-voice` aren't forced to set up Python just to run Ruby tests.

To install the Python test deps:

```bash
voice_worker/venv/bin/pip install -r voice_worker/requirements-dev.txt
```

### Test layout

Ruby specs in `spec/` follow our house style: `it { expect(x).to eq(y) }`
(no inline description), one assertion per example, setup in `before`/`let`.

Python tests in `voice_worker/tests/` use pytest with `pytest-timeout`
(default 5 s per test — fails noisily on deadlock). Time-dependent classes
get a `FakeClock` fixture; structured event sinks get an `EventRecorder`.

```
spec/                              voice_worker/tests/
├── *_spec.rb                      ├── state/test_*.py
└── tools/                         └── ipc/test_*.py
```

## Open-source / offline policy

Every runtime dependency satisfies four checks:

1. Permissive open-source license (Apache-2.0, MIT, BSD).
2. Works fully offline at runtime.
3. No signup, no account, no API key.
4. No usage limit, no free tier.

Network is used only **once**, during `bin/setup-voice`, to download the
model files from their public mirrors. After that the worker runs with
no outbound connections of any kind. The Ollama daemon is local.

Components and licenses:

| Component | License | Source |
|---|---|---|
| Ollama | MIT | https://ollama.com |
| openWakeWord (`hey_jarvis`) | Apache-2.0 | https://github.com/dscripka/openWakeWord |
| Silero VAD | MIT | https://github.com/snakers4/silero-vad |
| faster-whisper | MIT | https://github.com/SYSTRAN/faster-whisper |
| Piper TTS (`pt_BR-faber-medium`) | MIT | https://github.com/rhasspy/piper |
| sounddevice / PortAudio | MIT / BSD | https://python-sounddevice.readthedocs.io |

## Security notes

- The model can only invoke tools registered in `tools/*.rb`. There is
  no arbitrary shell execution path.
- `SUDO_PASSWORD` is read inside `update_ubuntu` and fed via stdin to
  `sudo -S`. It is never placed in argv (where `ps` could see it) and
  never enters the message stream sent to the model.
- `.env` is in `.gitignore` and documented as `chmod 600`.
- `open_browser` never interpolates model-supplied text into the
  command; it always opens `about:blank`.
- The Python worker runs in its own process group (`pgroup: true`) so a
  Ctrl-C in the Ruby parent doesn't strand it.
- All voice audio stays on the machine: nothing is uploaded.
