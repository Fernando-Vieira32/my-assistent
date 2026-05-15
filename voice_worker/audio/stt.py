"""Speech-to-text via faster-whisper (MIT).

Single responsibility: take an int16 mono 16 kHz audio buffer and return
the transcribed text plus confidence metadata. Applies a multi-stage
hallucination filter so Whisper's well-known silence-induced quirks
never reach the upstream model:

  - too-short audio (< MIN_DURATION_S)
  - low-energy audio (RMS < MIN_RMS_ENERGY)  — ambient noise, not speech
  - high no_speech_prob from Whisper itself
  - empty post-segment text or punctuation-only output
  - exact wake-word echo (transcript IS just "hey jarvis", nothing more)
  - embedded hallucination patterns (repeated "obrigado", YouTube
    training corpus leftovers, etc.)

Runs fully offline once the model weights are cached (first
`WhisperModel(...)` call downloads `small int8` from HuggingFace).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from faster_whisper import WhisperModel

# Patterns whose appearance ANYWHERE in the (normalized) transcript means
# Whisper is hallucinating from training-corpus leftovers or pt-BR
# silence-repetition artefacts.
HALLUCINATION_EMBEDDED_PATTERNS: tuple[str, ...] = (
    "obrigado obrigado",
    # YouTube training corpus artefacts (English).
    "subscribe",
    "thanks for watching",
    "legendas pela comunidade",
    # YouTube training corpus artefacts (pt-BR — common video outros).
    "se inscreva no canal",
    "se inscreve no canal",
    "deixe seu like",
    "deixa o like",
    "ativar o sininho",
    "comente aqui embaixo",
    "tchau pessoal",
    "ate a proxima",
    "ate a próxima",
)

# Wake-word variants. The state machine in main.py should keep
# silence-only audio from reaching here, but if Whisper still hallucinates
# the wake phrase on a quiet capture, drop the transcript ONLY when it is
# EXACTLY one of these (i.e. the user said nothing real). A legitimate
# turn like "Ei, Jarvis, que hora é a sua?" stays untouched because its
# normalized form is longer than any pattern below.
WAKE_ECHO_PATTERNS: tuple[str, ...] = (
    "hey jarvis",
    "ei jarvis",
    "hi jarvis",
    "hey jards",
    "hey jairus",
    "hey jorgas",
    "hey jarls",
    "ei jards",
    "hey jair",
    "jarvis",
)

MIN_DURATION_S = 0.4
MIN_RMS_ENERGY = 0.003  # below this is ambient noise / line hum, not speech
MAX_NO_SPEECH_PROB = 0.6

# Tighter-than-default Whisper-internal hallucination rejection. These knobs
# control how aggressively Whisper itself discards segments that look like
# silence-induced hallucinations or repetitive ghost output. Defaults are
# 0.6 / 2.4 / -1.0 — we pull them in so Whisper rejects more on the
# source side and our pattern filters become a safety net.
WHISPER_NO_SPEECH_THRESHOLD = 0.4
WHISPER_COMPRESSION_RATIO_THRESHOLD = 2.0
WHISPER_LOG_PROB_THRESHOLD = -0.5

# Hotwords bias the decoder toward specific tokens WITHOUT injecting them
# as prompt context — unlike `initial_prompt`, this does not poison the
# overall style or invent these words on silent audio. Use for vocabulary
# that Whisper consistently mis-renders, like product/brand names.
DEFAULT_HOTWORDS = "ubuntu linux terminal navegador comando assistente"

_NON_WORD_RE = re.compile(r"[^\w\s]")
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_for_matching(text: str) -> str:
    """Lowercase + strip punctuation + collapse whitespace, for filter matching."""
    cleaned = _NON_WORD_RE.sub(" ", text.lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    no_speech_prob: float
    duration_s: float
    filtered_reason: str | None = None


class WhisperTranscriber:
    DEFAULT_MODEL_SIZE = "medium"
    DEFAULT_COMPUTE_TYPE = "int8"
    DEFAULT_LANGUAGE = "pt"

    def __init__(
        self,
        model_size: str = DEFAULT_MODEL_SIZE,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        language: str = DEFAULT_LANGUAGE,
        hotwords: str = DEFAULT_HOTWORDS,
    ) -> None:
        self._model = WhisperModel(model_size, device="cpu", compute_type=compute_type)
        self._model_size = model_size
        self._compute_type = compute_type
        self._language = language
        self._hotwords = hotwords

    @property
    def language(self) -> str:
        return self._language

    @property
    def description(self) -> str:
        return f"faster-whisper:{self._model_size}:{self._compute_type}:{self._language}"

    def transcribe(self, audio_int16: bytes, sample_rate: int = 16_000) -> TranscriptionResult:
        samples = np.frombuffer(audio_int16, dtype=np.int16).astype(np.float32) / 32768.0
        duration_s = float(len(samples)) / float(sample_rate)

        if duration_s < MIN_DURATION_S:
            return TranscriptionResult(text="", no_speech_prob=1.0, duration_s=duration_s, filtered_reason="too_short")

        rms_energy = float(np.sqrt(np.mean(samples ** 2)))
        if rms_energy < MIN_RMS_ENERGY:
            return TranscriptionResult(
                text="",
                no_speech_prob=1.0,
                duration_s=duration_s,
                filtered_reason=f"low_energy:{rms_energy:.4f}",
            )

        segments, _info = self._model.transcribe(
            samples,
            language=self._language,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            no_speech_threshold=WHISPER_NO_SPEECH_THRESHOLD,
            compression_ratio_threshold=WHISPER_COMPRESSION_RATIO_THRESHOLD,
            log_prob_threshold=WHISPER_LOG_PROB_THRESHOLD,
            hotwords=self._hotwords,
        )
        segments_list = list(segments)
        text = " ".join(seg.text for seg in segments_list).strip()

        if not segments_list or not text:
            return TranscriptionResult(text="", no_speech_prob=1.0, duration_s=duration_s, filtered_reason="empty")

        max_no_speech_prob = max(float(seg.no_speech_prob) for seg in segments_list)
        if max_no_speech_prob > MAX_NO_SPEECH_PROB:
            return TranscriptionResult(
                text="",
                no_speech_prob=max_no_speech_prob,
                duration_s=duration_s,
                filtered_reason="high_no_speech_prob",
            )

        normalized = _normalize_for_matching(text)
        if not normalized:
            return TranscriptionResult(
                text="",
                no_speech_prob=max_no_speech_prob,
                duration_s=duration_s,
                filtered_reason="punctuation_only",
            )

        if normalized in WAKE_ECHO_PATTERNS:
            return TranscriptionResult(
                text="",
                no_speech_prob=max_no_speech_prob,
                duration_s=duration_s,
                filtered_reason=f"wake_echo:{normalized}",
            )

        for pattern in HALLUCINATION_EMBEDDED_PATTERNS:
            if pattern in normalized:
                return TranscriptionResult(
                    text="",
                    no_speech_prob=max_no_speech_prob,
                    duration_s=duration_s,
                    filtered_reason=f"hallucination:{pattern}",
                )

        return TranscriptionResult(text=text, no_speech_prob=max_no_speech_prob, duration_s=duration_s)
