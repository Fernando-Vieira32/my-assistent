"""Speech-to-text via faster-whisper (MIT).

Single responsibility: take an int16 mono 16 kHz audio buffer and return
the transcribed text plus confidence metadata. Applies a hallucination
filter so Whisper's well-known silence-induced repetitions (e.g.
'. . . obrigado.' in pt-BR) never reach the upstream model.

Runs fully offline once the model weights are cached (first
`WhisperModel(...)` constructor call downloads `small int8` from
HuggingFace; subsequent runs are instant).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from faster_whisper import WhisperModel

HALLUCINATION_PATTERNS: tuple[str, ...] = (
    "obrigado.",
    ". . .",
    "...",
    "subscribe",
    "thanks for watching",
    "legendas pela comunidade",
)

MIN_DURATION_S = 0.4
MAX_NO_SPEECH_PROB = 0.6


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    no_speech_prob: float
    duration_s: float
    filtered_reason: str | None = None


class WhisperTranscriber:
    DEFAULT_MODEL_SIZE = "small"
    DEFAULT_COMPUTE_TYPE = "int8"
    DEFAULT_LANGUAGE = "pt"

    def __init__(
        self,
        model_size: str = DEFAULT_MODEL_SIZE,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        language: str = DEFAULT_LANGUAGE,
    ) -> None:
        self._model = WhisperModel(model_size, device="cpu", compute_type=compute_type)
        self._model_size = model_size
        self._compute_type = compute_type
        self._language = language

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
            return TranscriptionResult(
                text="",
                no_speech_prob=1.0,
                duration_s=duration_s,
                filtered_reason="too_short",
            )

        segments, _info = self._model.transcribe(
            samples,
            language=self._language,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        segments_list = list(segments)
        text = " ".join(seg.text for seg in segments_list).strip()

        if not segments_list:
            return TranscriptionResult(
                text="",
                no_speech_prob=1.0,
                duration_s=duration_s,
                filtered_reason="no_segments",
            )

        max_no_speech_prob = max(float(seg.no_speech_prob) for seg in segments_list)
        if max_no_speech_prob > MAX_NO_SPEECH_PROB:
            return TranscriptionResult(
                text="",
                no_speech_prob=max_no_speech_prob,
                duration_s=duration_s,
                filtered_reason="high_no_speech_prob",
            )

        text_lower = text.lower()
        for pattern in HALLUCINATION_PATTERNS:
            if pattern in text_lower:
                return TranscriptionResult(
                    text="",
                    no_speech_prob=max_no_speech_prob,
                    duration_s=duration_s,
                    filtered_reason=f"hallucination:{pattern}",
                )

        return TranscriptionResult(
            text=text,
            no_speech_prob=max_no_speech_prob,
            duration_s=duration_s,
        )
