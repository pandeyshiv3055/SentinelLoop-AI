"""Pydantic models for AI inputs/outputs."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class SopCitation(BaseModel):
    doc_id: str
    section: str = ""
    snippet: str = ""
    score: float = 0.0


class VisionFinding(BaseModel):
    scene_description: str = Field(default="", max_length=400)
    is_person_authorized_likely: Optional[bool] = None
    object_correctly_identified: Optional[bool] = None
    false_alarm_likelihood: float = 0.5

    @field_validator("scene_description", mode="before")
    @classmethod
    def _trim_desc(cls, v):
        return (v or "")[:400]

    @field_validator("false_alarm_likelihood")
    @classmethod
    def _clamp_fa(cls, v):
        return max(0.0, min(1.0, float(v)))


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
    model_used: str = ""
    prompt_version: str = ""
    degraded: bool = False
    requires_human: bool = True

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

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.model_used)
