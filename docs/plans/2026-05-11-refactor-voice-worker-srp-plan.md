---
title: Refator voice_worker/main.py em serviços com responsabilidade única
type: refactor
status: active
date: 2026-05-11
---

# Refator de `voice_worker/main.py` em serviços SRP

## Por que refatorar

O arquivo `voice_worker/main.py` cresceu para ~320 linhas e mistura ~10
responsabilidades em uma única função `main()` de 110 linhas: carrega
modelos, inicia áudio, lê stdin, despacha comandos, gerencia a thread
de fala, executa a máquina de 4 estados, emite transcripts, faz drain
de shutdown, controla a janela de follow-up e registra constantes.

Ao mesmo tempo, todos os 6 arquivos Python existentes vivem soltos na
raiz de `voice_worker/` — vão virar 13+ arquivos com este refator. Sem
agrupamento, a pasta vira lixeira.

Este refator faz duas coisas: **(1) agrupa arquivos em subpastas por
preocupação**, e **(2) extrai 7 classes** (6 serviços SRP + 1
composition root) reduzindo `main.py` para ~25 linhas de wiring puro.
Espelha a estrutura do `bin/assistant` no lado Ruby (41 linhas, só
composição).

**Não é mudança de feature** — comportamento permanece idêntico. Cada
fase fecha com teste manual de voz funcionando como antes.

## Escopo

### O que ENTRA

- Reorganização dos arquivos Python existentes em subpastas
  (`audio/`, `state/`, `ipc/`).
- Extração de 7 classes Python novas em `voice_worker/`.
- `main.py` reduzido a wiring (~25 linhas).
- `threading.Lock` explícito no `FollowupWindow` (hoje a deadline é
  compartilhada entre threads dependendo da atomicidade implícita do GIL).
- Fix latente: `WakeCueScheduler` cancela Timer pendente antes de
  agendar novo (hoje, em wake flap, múltiplos Timers acumulam).
- Teste manual de voz entre cada fase.

### O que NÃO entra

- Infraestrutura de pytest, ruff, ou linter Python.
- Specs unitárias do lado Python.
- Mudanças no `Rakefile`.
- `docs/solutions/`.
- Type hints / mypy.
- Mudança de comportamento visível.

## Arquitetura final

```
voice_worker/
├── main.py                    bootstrap (~25 linhas) — só constrói e roda
├── worker.py                  composition root + loop principal
├── audio/                     blocos do pipeline de áudio
│   ├── __init__.py
│   ├── audio_io.py            sounddevice (mic + chime playback)
│   ├── wake_word.py           OpenWakeWord
│   ├── vad.py                 Silero VAD
│   ├── stt.py                 faster-whisper
│   └── tts.py                 Piper
├── state/                     máquina de estados e state holders
│   ├── __init__.py
│   ├── turn_state_machine.py  máquina de 4 estados (a grande)
│   ├── followup_window.py     deadline + Lock
│   ├── wake_cue_scheduler.py  Timer + cancel-on-re-schedule
│   └── speaker_controller.py  thread de TTS + drain
├── ipc/                       bridge NDJSON com o Ruby
│   ├── __init__.py
│   ├── events.py              emit / log / parse_command
│   ├── command_pump.py        daemon de stdin → queue
│   └── command_dispatcher.py  roteamento puro
└── requirements.txt
```

### Justificativa dos grupos

- **`audio/`**: tudo que MEXE com bytes de áudio ou modelos de áudio.
  Wake word, VAD, STT, TTS são todos componentes do pipeline. Mais
  fácil achar tudo num lugar e fácil de testar isoladamente no futuro.
- **`state/`**: a máquina de estados e tudo que ela coordena no tempo
  — janela de follow-up (deadline), agendador de chime (Timer),
  controller do speaker (thread de fala). Esses 4 arquivos têm uma
  coisa em comum: gerenciam state que evolui durante o turno.
- **`ipc/`**: a fronteira com o Ruby (NDJSON via stdin/stdout). Emit
  de eventos, parse de comandos, pump de stdin, dispatcher. Se um dia
  mudar pra socket ou outra forma de IPC, fica isolado aqui.
- **Raiz**: só `main.py` (bootstrap) e `worker.py` (orquestrador
  top-level). Simétrico com `bin/assistant` no Ruby.

### Mapa das classes

| Classe | Local | Responsabilidade | API pública |
|---|---|---|---|
| `FollowupWindow` | `state/followup_window.py` | Deadline da escuta pós-TTS. Thread-safe via `Lock`. | `arm()`, `disarm()`, `active()`, `expired()` |
| `WakeCueScheduler` | `state/wake_cue_scheduler.py` | Toca o chime ~1s após wake; cancela Timer anterior. | `schedule()`, `cancel()` |
| `SpeakerController` | `state/speaker_controller.py` | Thread de TTS, emite eventos `speaking_*`, arma follow-up, drena no shutdown. Absorve `speaker is None`. | `speak(text)`, `interrupt()`, `drain()` |
| `TurnStateMachine` | `state/turn_state_machine.py` | Máquina de 4 estados. Um `tick()` por chunk. Assertiva de thread única. | `tick(chunk)` |
| `CommandPump` | `ipc/command_pump.py` | Daemon que lê stdin → queue. Injeta `shutdown` no EOF. | `start()`, `next()`, `stop()` |
| `CommandDispatcher` | `ipc/command_dispatcher.py` | Roteamento puro de comandos. Sem I/O, sem threads. | `dispatch(cmd) -> bool` |
| `Worker` | `worker.py` | Composition root + loop principal. Shutdown ordenado. | `run() -> int`, `stop()` |

### Forma de `main.py` pós-refator

Aproximadamente 25 linhas, símile do `bin/assistant`:

```python
import sys
import time
from audio.audio_io import AudioInput
from audio.stt import WhisperTranscriber
from audio.tts import PiperSpeaker
from audio.vad import SileroVad
from audio.wake_word import OpenWakeWordEngine
from ipc.command_dispatcher import CommandDispatcher
from ipc.command_pump import CommandPump
from ipc.events import emit
from state.followup_window import FollowupWindow
from state.speaker_controller import SpeakerController
from state.turn_state_machine import TurnStateMachine
from state.wake_cue_scheduler import WakeCueScheduler
from worker import Worker


def build() -> Worker:
    clock = time.monotonic
    wake = OpenWakeWordEngine()
    vad = SileroVad()
    stt = WhisperTranscriber()
    try:
        speaker = PiperSpeaker()
    except Exception:
        speaker = None
    window = FollowupWindow(clock=clock)
    cue = WakeCueScheduler()
    audio_q = ...  # queue.Queue(maxsize=50)
    audio = AudioInput(audio_q)
    speaker_ctl = SpeakerController(speaker=speaker, followup=window, emit=emit, clock=clock)
    machine = TurnStateMachine(wake=wake, vad=vad, stt=stt, cue=cue,
                                followup=window, emit=emit, clock=clock)
    pump = CommandPump()
    dispatcher = CommandDispatcher(speaker_ctl=speaker_ctl, emit=emit)
    return Worker(audio=audio, audio_q=audio_q, pump=pump,
                  dispatcher=dispatcher, machine=machine,
                  speaker_ctl=speaker_ctl, emit=emit)


if __name__ == "__main__":
    sys.exit(build().run())
```

Zero lógica de negócio. Só wiring e bootstrap.

## Estratégia de imports

Hoje os arquivos usam imports flat (`from audio_io import AudioInput`)
porque a invocação `python voice_worker/main.py` adiciona
`voice_worker/` ao `sys.path[0]`. Com subpastas como pacotes (cada uma
com `__init__.py`), os imports viram:

```python
from audio.audio_io import AudioInput
from state.followup_window import FollowupWindow
from ipc.events import emit
```

Continua funcionando porque `sys.path[0]` ainda é `voice_worker/`. Os
imports dentro das subpastas seguem o mesmo padrão (absolutos a partir
de `voice_worker/`).

## Concorrência

O sistema atual tem 4 threads em jogo. O refator preserva todas, sem
introduzir novas:

| Thread | Quem cria | Papel |
|---|---|---|
| Main | entrada do processo | Loop em `Worker.run()` — drena `cmd_q` + `audio_q`, chama `machine.tick()` |
| Stdin daemon | `CommandPump.start()` | Bloqueia em `for line in sys.stdin`, empurra pra queue |
| Speak daemon (1 por utterance) | `SpeakerController.speak()` | Roda `speaker.speak()` blocking; arma `FollowupWindow` no fim |
| PortAudio capture callback (RT) | `AudioInput.start()` | Escreve frames no `audio_q`; nunca bloqueia |

**Único shared state cross-thread sensível:** `FollowupWindow._deadline`.
Hoje é um float bare compartilhado entre speak daemon (write) e main
thread (read). Funciona por acidente da atomicidade de atribuição de
float no CPython. Refator adiciona `threading.Lock` explícito — bate
com o precedente do `TurnLock` no Ruby.

## Fases

Cada fase = um commit focado. Encerra com **teste manual de voz**
(rodar `./bin/assistant`, falar "hey jarvis, que horas são?",
verificar chime + transcript + áudio + janela de follow-up).
Se algo regredir, é fácil de reverter (uma fase por commit).

### Fase 0 — Reorganização em subpastas

Mover os 6 arquivos Python existentes para suas subpastas, sem
mudança de lógica. Atualizar todos os imports em `main.py`. Adicionar
`__init__.py` vazios em cada subpasta.

**Entregas:**
- Criar `voice_worker/audio/`, `voice_worker/state/`,
  `voice_worker/ipc/` (cada uma com `__init__.py` vazio).
- Mover (via `git mv` pra preservar histórico):
  - `audio_io.py`, `wake_word.py`, `vad.py`, `stt.py`, `tts.py` →
    `audio/`
  - `events.py` → `ipc/`
- Atualizar `main.py` imports:
  - `from audio_io import AudioInput` → `from audio.audio_io import AudioInput`
  - `from wake_word import OpenWakeWordEngine` → `from audio.wake_word import OpenWakeWordEngine`
  - `from vad import SileroVad, VadEvent` → `from audio.vad import SileroVad, VadEvent`
  - `from stt import WhisperTranscriber` → `from audio.stt import WhisperTranscriber`
  - `from tts import PiperSpeaker` → `from audio.tts import PiperSpeaker`
  - `from events import emit, log, parse_command` → `from ipc.events import emit, log, parse_command`
- Verificar que cada arquivo movido continua importando seus pares
  via path absoluto (provavelmente nenhum precisa mudar, mas conferir).

**Aceite:**
- [x] Subpastas criadas com `__init__.py` vazio.
- [x] `git mv` usado (não delete + create) — histórico preservado.
- [x] `python -m py_compile voice_worker/main.py` passa sem warnings
  de import.
- [x] Teste manual: `./bin/assistant`, fala "hey jarvis, que horas
  são?", áudio sai como hoje. **Verificado pelo usuário.**
- [x] `bundle exec rake` verde (Ruby intocado). 79 specs, 0 offenses.

### Fase 1 — `FollowupWindow` (leaf, sem deps)

Primeira classe nova. Mora em `state/followup_window.py`. É leaf
porque ninguém depende dela ainda e ela não depende de outra classe
nova.

**Entregas:**
- `voice_worker/state/followup_window.py`: classe com
  `DEFAULT_WINDOW_S = 30.0` como class attribute. Construtor
  `(window_s=DEFAULT_WINDOW_S, clock=time.monotonic)`. Lock interno
  `threading.Lock()`. API: `arm()`, `disarm()`, `active()`,
  `expired()`.
- `voice_worker/main.py`: remover `FOLLOWUP_WINDOW_S` global, remover
  campo `followup_deadline` do `WorkerState`. Injetar **uma única**
  instância em `_start_speak` (chama `window.arm()`) E no main loop
  (lê `window.active()` no IDLE, `window.expired()` no
  AWAITING_FOLLOWUP, `window.disarm()` na entrada do RECORDING + no
  wake explícito).
- Writer e readers migram **na mesma commit**.

**Aceite:**
- [x] `bundle exec rake` verde. 79 specs, 0 offenses.
- [x] Teste manual: wake → fala → resposta → janela de 30s abre →
  silêncio expira → próximo turno exige wake. **Verificado pelo
  usuário.**
- [x] Teste manual: dentro dos 30s, segundo turno sem wake funciona.
  **Verificado pelo usuário.**

### Fase 2 — `WakeCueScheduler` (leaf, sem deps)

Pequena e corrige bug latente: hoje `Timer(WAKE_CUE_DELAY_S,
play_wake_cue)` é criado novo a cada wake; em wake flap acumulam
Timers que tocam chimes sobrepostos.

**Entregas:**
- `voice_worker/state/wake_cue_scheduler.py`: classe com
  `DEFAULT_DELAY_S = 1.0`. Construtor
  `(delay_s=DEFAULT_DELAY_S, player=play_wake_cue)`. API:
  `schedule()`, `cancel()`. `schedule()` chama `cancel()` no Timer
  pendente antes de armar o novo.
- `main.py`: remover criação inline de `Timer` no branch de wake,
  remover constante `WAKE_CUE_DELAY_S`. Wire `cue.schedule()`.

**Aceite:**
- [x] `bundle exec rake` verde. 79 specs, 0 offenses.
- [x] Teste manual: 1 wake → 1 chime ~1s depois. **Verificado.**
- [x] Teste manual: 3 wakes rápidos seguidos → **1** chime (não 3
  sobrepostos). Smoke test (player fake) cobre o caso de cancel-on-
  re-schedule.

### Fase 3 — `SpeakerController` (depende de `FollowupWindow`)

Encapsula tudo relacionado ao Piper: spawn da thread, emissão dos
eventos `speaking_*`, drain no shutdown, e o caso especial de
`speaker is None`.

**Entregas:**
- `voice_worker/state/speaker_controller.py`:
  - Class attribute `SHUTDOWN_TTS_JOIN_TIMEOUT_S = 2.0`.
  - Construtor `(speaker: PiperSpeaker | None, followup: FollowupWindow,
    emit, clock=time.monotonic)`.
  - `speak(text)`: se `speaker is None`, emite
    `error phase=speak message="tts not loaded" recoverable=True`
    (preserve payload exatamente). Senão, spawna daemon thread que
    emite `speaking_start`, chama `speaker.speak(text)`, no fim emite
    `speaking_end {aborted}`, chama `followup.arm()`. Em exception:
    emite `error phase=tts` + `speaking_end aborted=True` + arma
    follow-up.
  - `interrupt()`: forward pra `speaker.interrupt()` se não-None.
  - `drain(timeout=SHUTDOWN_TTS_JOIN_TIMEOUT_S)`: se thread de speak
    viva, chama `speaker.interrupt()` e `thread.join(timeout)`.
- `main.py`: remove `_start_speak`, `_wait_for_tts_shutdown`,
  `SHUTDOWN_TTS_JOIN_TIMEOUT_S`, `WorkerState` (vestigial agora).
  Wire `speaker_ctl = SpeakerController(speaker, window, emit)`.
  `_process_commands` chama `speaker_ctl.speak/interrupt`. Shutdown
  chama `speaker_ctl.drain()`.

**Aceite:**
- [x] `bundle exec rake` verde. 79 specs, 0 offenses.
- [x] Teste manual: pergunta → áudio sai → `speaking_end` emitido →
  janela abre. **Verificado pelo usuário.**
- [x] Teste manual: drain ordenado no shutdown (smoke test cobre
  speaker.interrupt + thread.join com timeout).

### Fase 4 — `CommandPump` + `CommandDispatcher`

Os dois andam juntos: pump entrega comandos, dispatcher roteia.
Extraem o `_drain_stdin` + `_process_commands` + ownership do `cmd_q`.

**Entregas:**
- `voice_worker/ipc/command_pump.py`:
  - Construtor `(stream=sys.stdin, parser=parse_command)`.
  - `start()`: spawna daemon thread com `for line in self._stream` →
    parse → push pro Queue interno. EOF → injeta
    `{"action": "shutdown"}`.
  - `next() -> dict | None`: não-bloqueante.
  - `stop()`: documentado como no-op (depende de `daemon=True` +
    process exit).
- `voice_worker/ipc/command_dispatcher.py`:
  - Construtor `(speaker_ctl: SpeakerController, emit)`.
  - `dispatch(cmd: dict) -> bool`: `shutdown` retorna True; `speak`
    extrai e strip `text`, chama `speaker_ctl.speak(text)` se não
    vazio; `interrupt` chama `speaker_ctl.interrupt()`; ações
    desconhecidas são ignoradas (preserva comportamento atual).
- `main.py`: remove `_drain_stdin`, `_process_commands`, criação
  inline de `cmd_q`. Wire `pump = CommandPump(); pump.start()` e
  `dispatcher = CommandDispatcher(speaker_ctl, emit)`. Main loop:
  `cmd = pump.next(); if cmd and dispatcher.dispatch(cmd): break`.

**Aceite:**
- [x] `bundle exec rake` verde. 79 specs, 0 offenses.
- [x] Nenhuma mudança de comportamento observável pelo lado Ruby.
  **Verificado pelo usuário.**
- [x] Comando `speak` continua funcionando, `interrupt` corta TTS,
  `shutdown` encerra limpo. Smoke test (fake stream + fake controller)
  cobre os 4 actions + unknown + texto vazio.

### Fase 5 — `TurnStateMachine` (a grande)

O maior pedaço — a máquina de 4 estados com seus buffers, timeouts e
transições. Vive em `state/turn_state_machine.py`.

**Entregas:**
- `voice_worker/state/turn_state_machine.py`:
  - `State` enum dentro da classe (ou no topo do módulo).
  - Class attributes: `CAPTURE_TIMEOUT_S = 15.0`,
    `AUDIO_POLL_TIMEOUT_S = 0.1`, `WAKE_PRE_ROLL_DISCARD_S = 1.4`,
    `NO_SPEECH_AFTER_WAKE_TIMEOUT_S = 3.0`,
    `LOOKBACK_BUFFER_CHUNKS = 12`.
  - Construtor `(wake, vad, stt, cue: WakeCueScheduler,
    followup: FollowupWindow, emit, clock=time.monotonic)`. Captura
    `self._owner_tid = threading.get_ident()`.
  - `tick(chunk: bytes) -> None`: assertiva
    `assert threading.get_ident() == self._owner_tid` no topo.
    Dispatcha por estado.
  - Helpers privados `_enter_idle()`, `_enter_awaiting_speech()`,
    `_enter_awaiting_followup()`, `_enter_recording()`. Centralizam
    cleanup de `_capture`, `_lookback`, `vad.reset()`, `wake.reset()`
    onde apropriado.
  - `_emit_transcript(result)`: privado, formata payload como hoje.
- `main.py`: remove o corpo gigante do while loop, o `State` enum, as
  constantes relocadas, `_emit_transcript`. Wire
  `machine = TurnStateMachine(wake, vad, stt, cue, window, emit,
  clock)`. Main loop: `chunk = audio_q.get(...); machine.tick(chunk)`.

**Aceite:**
- [x] `bundle exec rake` verde. 79 specs, 0 offenses.
- [x] Conversa completa funciona end-to-end como hoje. **Verificado
  pelo usuário** (wake → chime → fala → resposta → áudio).
- [x] Follow-up dentro de 30s sem wake. **Verificado.**
- [x] Discard de silêncio após wake. **Verificado.**
- [x] Janela expira após 30s. **Verificado.**
- [x] Smoke test scripted cobre o fluxo: IDLE → wake → pre-roll → VAD
  start → RECORDING → VAD end → transcript → IDLE → follow-up → ...

### Fase 6 — `Worker` + `main.py` enxuto

Última. Encapsula o loop principal + shutdown ordenado, e reduz
`main.py` ao bootstrap.

**Entregas:**
- `voice_worker/worker.py`:
  - Construtor `(audio: AudioInput, audio_q, pump: CommandPump,
    dispatcher, machine: TurnStateMachine, speaker_ctl: SpeakerController,
    emit)`.
  - `run() -> int`: emite `ready`, `audio.start()`, `pump.start()`,
    main loop:
    1. `cmd = pump.next()` — se não-None e
       `dispatcher.dispatch(cmd)` True, break.
    2. `try: chunk = audio_q.get(timeout=AUDIO_POLL_TIMEOUT_S)
       except queue.Empty: continue`
    3. `machine.tick(chunk)`.
    Wrap em `try / finally: self.stop()`. Captura apenas
    `KeyboardInterrupt` (retorna 0). Resto propaga.
  - `stop()`: shutdown ordenado:
    1. `pump.stop()` (no-op, mas ordenado).
    2. `audio.stop()` (sem chunks novos chegando).
    3. `speaker_ctl.drain()` (dá chance pro TTS emitir
       `speaking_end`).
    Ordem documentada em comentário inline.
- `main.py`: ~25 linhas como mostrado na seção "Arquitetura final".

**Aceite:**
- [ ] `bundle exec rake` verde.
- [ ] `main.py` ≤ 30 linhas, zero lógica de negócio.
- [ ] Teste manual: Ctrl-C durante turno → exit limpo (sem traceback,
  `speaking_end` emitido se speak em curso).

## Alternativas consideradas

- **Big-bang num só commit** — rejeitado. Refator de 7 classes + reorg
  num só commit deixa revert como única opção. Fases isoladas permitem
  bisect.
- **Tudo flat na raiz (sem subpastas)** — rejeitado. Já temos 6
  arquivos; com 7 novos seriam 13+ na mesma pasta. Vira lixeira.
- **Subpastas por camada (input/output) em vez de por preocupação
  (audio/state/ipc)** — rejeitado. `audio_io.py` tem input E output;
  separar quebraria coesão sem ganho.
- **Empacotar `events.py` como classe** — rejeitado. São 3 funções
  stateless; virar classe não agrega valor.
- **Trocar threads por asyncio** — rejeitado. Callback do PortAudio é
  real-time, precisa ser sync.
- **Framework de DI tipo `dependency-injector`** — rejeitado.
  Construtor puro como `bin/assistant` faz é suficiente.

## Riscos e mitigações

| Risco | Mitigação |
|---|---|
| `git mv` na Fase 0 atrapalha histórico se feito errado | Usar `git mv` explicitamente; verificar no `git log --follow` que blame segue. |
| Migração de `FollowupWindow` partida em 2 commits deixa shared state com 2 donos | Regra dura na Fase 1: writer e reader migram na mesma commit. |
| `TurnStateMachine.tick()` chamado off-thread corrompe modelo ONNX | `assert threading.get_ident() == self._owner_tid` no topo. |
| `WakeCueScheduler` mantém vazamento de Timer | `schedule()` cancela Timer pendente. |
| Payload NDJSON muda silenciosamente, quebra leitor Ruby | Teste manual de voz entre cada fase. Eyeball no diff antes de commitar. |
| Ordem de shutdown invertida no `Worker.stop()` | Comentário inline documentando pump → audio → speaker. |
| Lookback buffer carrega áudio entre turnos | Helpers `_enter_*()` na Fase 5 centralizam cleanup. |
| Subpasta sem `__init__.py` → import falha | Fase 0 cria os 3 arquivos vazios explicitamente. |

## Tempo estimado

~4-5 horas total:

- Fase 0: 30 min
- Fase 1: 30 min
- Fase 2: 20 min
- Fase 3: 45 min
- Fase 4: 40 min
- Fase 5: 90 min (a grande)
- Fase 6: 30 min

Cada fase tem teste manual de voz no fim.

## Considerações futuras (fora deste plano)

- Fases 5 e 6 do voice brainstorm (pré-empção REPL, barge-in) ficam
  pequenas após este refator — só tocam `TurnStateMachine`.
- pytest + ruff + specs Python: refator separado, se você quiser.
- Type hints + mypy: refator separado.
- Constantes via env var: triviais depois que viram class attributes.

## Referências internas

- `voice_worker/main.py` — o arquivo sendo refatorado.
- `lib/voice_worker.rb`, `lib/voice_listener.rb`, `lib/voice_mirror.rb`,
  `lib/voice_text_normalizer.rb`, `lib/turn_lock.rb` — precedentes Ruby
  de estrutura de classe.
- `bin/assistant` — precedente de composition root (41 linhas).
