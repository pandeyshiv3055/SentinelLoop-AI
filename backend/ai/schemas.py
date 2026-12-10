"""Pydantic models for AI inputs/outputs."""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class SopCitation(BaseModel):
    doc_id: str
    section: str = ""
    snippet: str = ""
    score: float = 0.0


BehavioralIntent = Literal[
    "authorized_entry",
    "unauthorized_or_forced_entry",
    "weapon_or_sharp_object_held",
    "theft_or_unauthorized_removal",
    "physical_fighting_or_assault",
    "suspicious_loitering_or_unattended_bag",
    "benign_normal_activity",
]
BEHAVIORAL_INTENTS = set(BehavioralIntent.__args__)  # type: ignore[attr-defined]
_INTENT_KEYWORDS = (
    ("weapon", "weapon_or_sharp_object_held"),
    ("knife", "weapon_or_sharp_object_held"),
    ("gun", "weapon_or_sharp_object_held"),
    ("theft", "theft_or_unauthorized_removal"),
    ("steal", "theft_or_unauthorized_removal"),
    ("removal", "theft_or_unauthorized_removal"),
    ("fight", "physical_fighting_or_assault"),
    ("assault", "physical_fighting_or_assault"),
    ("forced", "unauthorized_or_forced_entry"),
    ("unauthorized", "unauthorized_or_forced_entry"),
    ("authorized", "authorized_entry"),
    ("loiter", "suspicious_loitering_or_unattended_bag"),
    ("unattended", "suspicious_loitering_or_unattended_bag"),
    ("benign", "benign_normal_activity"),
    ("normal", "benign_normal_activity"),
)


class VisionFinding(BaseModel):
    """Structured VLM verdict over the 5-frame temporal grid (or a single legacy snapshot).

    Lenient by design: legacy payloads ({"scene_description", "false_alarm_likelihood"}) still validate
    and unknown intent spellings are normalised (unmappable -> None, never silently "benign").
    """

    scene_summary: str = Field(default="", max_length=400)
    behavioral_intent: Optional[BehavioralIntent] = None
    temporal_progression: str = Field(default="", max_length=500)  # what changed across frames 1 -> 5
    primary_subject_description: str = Field(default="", max_length=300)
    corroborates_rule: Optional[bool] = None
    false_alarm_likelihood: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    # legacy single-snapshot fields (kept for older prompts / stored triage)
    is_person_authorized_likely: Optional[bool] = None
    object_correctly_identified: Optional[bool] = None

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data):
        if isinstance(data, dict):
            data = dict(data)
            if not data.get("scene_summary") and data.get("scene_description"):
                data["scene_summary"] = data["scene_description"]
            data.pop("scene_description", None)
        return data

    @field_validator("scene_summary", "temporal_progression", "primary_subject_description", mode="before")
    @classmethod
    def _trim_text(cls, v, info):
        limit = {"scene_summary": 400, "temporal_progression": 500, "primary_subject_description": 300}[info.field_name]
        return str(v or "")[:limit]

    @field_validator("behavioral_intent", mode="before")
    @classmethod
    def _intent(cls, v):
        if v is None or v == "":
            return None
        key = str(v).strip().lower().replace(" ", "_").replace("-", "_").replace("/", "_")
        if key in BEHAVIORAL_INTENTS:
            return key
        for word, intent in _INTENT_KEYWORDS:
            if word in key:
                return intent
        return None

    @field_validator("false_alarm_likelihood", "confidence", mode="before")
    @classmethod
    def _clamp_prob(cls, v):
        try:
            return max(0.0, min(1.0, float(v)))
        except (TypeError, ValueError):
            return 0.5

    @property
    def scene_description(self) -> str:  # backward-compatible accessor
        return self.scene_summary


class LLMTriageOutput(BaseModel):
    """What the text LLM is asked to return (validated JSON)."""

    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    risk_score: float
    recommendation: Literal["LIKELY_FALSE_ALARM", "NEEDS_REVIEW", "ESCALATE"]
    rationale: str = ""
    drafted_manager_note: str = ""
    cited_sections: List[str] = Field(default_factory=list)  # ["doc_id#section"]

    @field_validator("risk_score")
    @classmethod
    def _clamp(cls, v):
        return max(0.0, min(1.0, float(v)))

    @field_validator("drafted_manager_note", mode="before")
    @classmethod
    def _trim_note(cls, v):
        return (v or "")[:500]


class TriageResult(BaseModel):
    alert_id: int
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    risk_score: float
    recommendation: Literal["LIKELY_FALSE_ALARM", "NEEDS_REVIEW", "ESCALATE"]
    rationale: str = ""
    drafted_manager_note: str = ""
    sop_citations: List[SopCitation] = Field(default_factory=list)
    scene_description: str = ""
    behavioral_intent: Optional[str] = None
    temporal_progression: str = ""
    primary_subject_description: str = ""
    corroborates_rule: Optional[bool] = None
    vision_confidence: Optional[float] = None
    vision_frames: int = 0
    model_used: str = ""
    prompt_version: str = ""
    degraded: bool = False
    requires_human: bool = True
    governance: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("risk_score")
    @classmethod
    def _clamp(cls, v):
        return max(0.0, min(1.0, float(v)))

    @field_validator("drafted_manager_note", mode="before")
    @classmethod
    def _trim_note(cls, v):
        return (v or "")[:500]


class GatewayResult(BaseModel):
    text: str = ""
    parsed: Optional[dict] = None
    model_used: str = ""
    fallback_used: bool = False
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    error: Optional[str] = None
    error_detail: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.model_used)
