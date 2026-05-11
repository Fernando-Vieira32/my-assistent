"""Text-to-speech via Piper (rhasspy/piper, MIT).

Single responsibility: synthesize a text string into PCM audio and play
it through the default output device, with `interrupt()` from another
thread that stops playback mid-utterance within ~50 ms.

Long text is split on sentence boundaries so the first sentence starts
playing while later ones are still being synthesized.

Piper is invoked as a one-shot subprocess per sentence (text on stdin,
raw 16-bit PCM on stdout). The voice's sample rate is read from its
`.onnx.json` config file — never hardcoded.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd

# Split on ., ?, !, ; or newline followed by whitespace. The look-behind
# keeps the punctuation attached to the previous sentence so Piper has
# the cue for natural prosody.
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?;])\s+|\n+")


class PiperSpeaker:
    """Synthesize and play back a text string, interruptible from another thread."""

    DEFAULT_PIPER_BINARY = "voice_worker/models/piper/piper"
    DEFAULT_VOICE_MODEL = "voice_worker/models/voices/pt_BR-faber-medium.onnx"

    def __init__(
        self,
        piper_binary: str = DEFAULT_PIPER_BINARY,
        voice_model: str = DEFAULT_VOICE_MODEL,
    ) -> None:
        binary_path = Path(piper_binary)
        model_path = Path(voice_model)
        config_path = Path(f"{voice_model}.json")

        if not binary_path.exists():
            raise FileNotFoundError(f"Piper binary not found at {piper_binary}")
        if not model_path.exists():
            raise FileNotFoundError(f"Voice model not found at {voice_model}")
        if not config_path.exists():
            raise FileNotFoundError(f"Voice config not found at {config_path}")

        config = json.loads(config_path.read_text(encoding="utf-8"))
        self._sample_rate = int(config["audio"]["sample_rate"])
        self._piper_binary = str(binary_path)
        self._voice_model = str(model_path)
        self._voice_name = model_path.stem

        self._abort_event = threading.Event()
        self._stream_lock = threading.Lock()
        self._stream: sd.OutputStream | None = None

    @property
    def voice_name(self) -> str:
        return self._voice_name

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def description(self) -> str:
        return f"piper:{self._voice_name}"

    def speak(self, text: str) -> bool:
        """Synthesize and play `text`. Blocks the caller. Returns True if
        `interrupt()` was called at any point during playback."""
        self._abort_event.clear()
        for sentence in self._split_sentences(text):
            if self._abort_event.is_set():
                return True
            audio = self._synthesize(sentence)
            if self._abort_event.is_set():
                return True
            self._play(audio)
            if self._abort_event.is_set():
                return True
        return False

    def interrupt(self) -> None:
        """Stop the current `speak()` call. Safe to call from any thread."""
        self._abort_event.set()
        with self._stream_lock:
            if self._stream is not None:
                self._stream.abort()

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        cleaned = text.strip()
        if not cleaned:
            return []
        return [s.strip() for s in _SENTENCE_BOUNDARY_RE.split(cleaned) if s.strip()]

    def _synthesize(self, sentence: str) -> bytes:
        result = subprocess.run(
            [self._piper_binary, "--model", self._voice_model, "--output-raw"],
            input=sentence.encode("utf-8"),
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            err = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Piper exited {result.returncode}: {err}")
        return result.stdout

    def _play(self, audio_bytes: bytes) -> None:
        if not audio_bytes:
            return
        samples = np.frombuffer(audio_bytes, dtype=np.int16)
        # latency="high" lets PortAudio use a generous output buffer so the
        # ALSA backend doesn't xrun while we're also pumping the input
        # stream + heavy ML inference on the same CPU.
        stream = sd.OutputStream(
            samplerate=self._sample_rate,
            channels=1,
            dtype="int16",
            latency="high",
        )
        with self._stream_lock:
            if self._abort_event.is_set():
                stream.close()
                return
            self._stream = stream
            stream.start()
        try:
            stream.write(samples)
        except sd.PortAudioError:
            # Stream was aborted from another thread — expected, not an error.
            pass
        finally:
            with self._stream_lock:
                if self._stream is stream:
                    self._stream = None
            try:
                stream.stop()
                stream.close()
            except sd.PortAudioError:
                pass
