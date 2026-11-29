"""ClassEvidence contract (signal-engineer -> assessment-engineer).

Mirrors the JSON contract in the `recording-ingestion` skill. Every field of the
contract is present with the same name and type. Additional fields are *additive*
and optional (marked "extension" below); consumers that only know the contract can
ignore them.

All names inside this object are pseudonyms (TUTOR, S1..Sn). Nothing in here may
contain a real participant name.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TimedText(BaseModel):
    """A timestamped, anonymised transcript snippet."""

    t: str = Field(description="mm:ss (minutes may exceed 59)")
    text: str
    speaker: str | None = Field(default=None, description="extension: TUTOR / S1.. / None")


class Segment(BaseModel):
    """A time range in the recording."""

    start: str
    end: str
    duration_s: float


class ClosingElements(BaseModel):
    """The 4 closing elements, detected in tutor speech in the final ~10 min of the class."""

    count: int = 0  # number of elements present (0-4)
    window_start: str | None = None  # mm:ss start of the closing window
    recap: list[TimedText] = Field(default_factory=list)
    homework: list[TimedText] = Field(default_factory=list)
    preview: list[TimedText] = Field(default_factory=list)
    goodbye: list[TimedText] = Field(default_factory=list)  # tutor-led *group* goodbye only


class PersonalQuestions(BaseModel):
    """Tutor questions about the students personally (not chess) in the first 10 min."""

    count: int = 0
    items: list[TimedText] = Field(default_factory=list)


class Participants(BaseModel):
    tutor: str = "TUTOR"
    students: list[str] = Field(default_factory=list)


class Metrics(BaseModel):
    model_config = ConfigDict(extra="allow")

    # --- contract fields -------------------------------------------------
    tutor_questions: int = 0
    named_questions: int = 0
    students_addressed: int = 0
    students_spoke: int = 0
    homework_mentions: list[TimedText] = Field(default_factory=list)
    video_share_segments: list[Segment] = Field(default_factory=list)
    game_play_gaps: list[Segment] = Field(default_factory=list)
    av_issue_cues: list[TimedText] = Field(default_factory=list)
    pitch_std_hz: float | None = 0.0
    rms_db_mean: float | None = 0.0

    # --- extensions (optional, additive) ---------------------------------
    tutor_question_rate_per_min: float | None = None
    student_turns: dict[str, int] = Field(default_factory=dict)
    students_addressed_by_tutor: list[str] = Field(default_factory=list)
    greeting_cues: list[TimedText] = Field(default_factory=list)
    self_intro_cues: list[TimedText] = Field(default_factory=list)
    recap_goodbye_cues: list[TimedText] = Field(default_factory=list)
    understanding_checks: list[TimedText] = Field(default_factory=list)
    praise_count: int = 0
    pitch_std_semitones: float | None = None
    pitch_median_hz: float | None = None
    silence_ratio: float | None = None
    tutor_speech_s: float | None = None
    low_coherence_ratio: float | None = None
    tutor_id_confidence: float | None = None

    # --- additions requested by the assessment layer (2026-11-29) ---------
    closing_elements: ClosingElements = Field(default_factory=ClosingElements)
    personal_questions_first10: PersonalQuestions = Field(default_factory=PersonalQuestions)
    video_through_mic_segments: list[Segment] = Field(
        default_factory=list,
        description="tutor-labelled stretches that are really played video audio; excluded from tutor metrics",
    )
    student_wpm: float | None = Field(default=None, description="student words per minute of class time")


class Visual(BaseModel):
    """Computed locally from sampled frames (classq.signals.visual). None = could not be measured."""

    frames_sampled: int = 0
    camera_on_ratio: float | None = None
    face_visible_ratio: float | None = None
    branded_background_ratio: float | None = None
    lighting_ok_ratio: float | None = None
    notes: list[str] = Field(default_factory=list)

    # --- extensions (optional, additive) ---------------------------------
    screen_share_ratio: float | None = None
    camera_off_times: list[str] = Field(default_factory=list)
    camera_off_segments: list[str] = Field(
        default_factory=list, description="'mm:ss-mm:ss' runs of camera-off / static-placeholder frames"
    )
    no_face_times: list[str] = Field(default_factory=list)
    face_luma_median: float | None = None
    frames_in_focus: int | None = None


class KeyMoment(BaseModel):
    t: str
    dimension: str
    text: str


class ClassEvidence(BaseModel):
    recording_id: str
    duration_s: float = 0.0
    transcript_source: Literal["vtt", "groq_whisper", "local_asr", "none"]
    language_notes: str = ""
    participants: Participants = Field(default_factory=Participants)
    opening_excerpt: str = ""
    closing_excerpt: str = ""
    metrics: Metrics = Field(default_factory=Metrics)
    visual: Visual = Field(default_factory=Visual)
    key_moments: list[KeyMoment] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SampledFrame(BaseModel):
    """A JPEG frame on disk with its timestamp (not part of ClassEvidence)."""

    path: str
    t_s: float
    t: str
