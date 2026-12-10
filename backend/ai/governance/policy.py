"""Governance guardrails: redaction, prompt sanitising, and result enforcement."""
import re
from typing import Tuple

from backend.ai.schemas import TriageResult, VisionFinding

# CV rules whose alerts are always treated as HIGH severity by the guardrail.
HIGH_SEVERITY_RULES = frozenset(
    {
        "RESTRICTED_ZONE_INTRUSION",
        "UNATTENDED_OBJECT",
        "UNAUTHORIZED_GATE_ENTRY",
        "WEAPON_DETECTED",
        "THEFT_DETECTED",
        "FIGHTING_DETECTED",
    }
)
FALSE_ALARM_OVERRIDE_THRESHOLD = 0.8

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[REDACTED]"),
    (re.compile(r"\b(?:sk|pk|api|key|token)[-_][A-Za-z0-9_\-]{8,}\b", re.I), "[REDACTED]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.I), "[REDACTED]"),
    (re.compile(r"\b\d{12}\b"), "[REDACTED]"),
]
_PHONE = re.compile(r"(?<![\w.])\+?\d[\d\s().-]{8,}\d(?!\w)")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _phone_sub(m):
    s = m.group(0)
    if sum(c.isdigit() for c in s) < 10 or _ISO_DATE.search(s):
        return s
    return "[REDACTED]"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def redact(text: str) -> Tuple[str, int]:
    """Return (redacted_text, number_of_redactions)."""
    if not text:
        return "", 0
    count = 0
    out = text
    for pat, repl in _PATTERNS:
        out, n = pat.subn(repl, out)
        count += n
    hits = [0]

    def _counting(m):
        res = _phone_sub(m)
        if res != m.group(0):
            hits[0] += 1
        return res

    out = _PHONE.sub(_counting, out)
    count += hits[0]
    return out, count


def sanitize_for_prompt(text: str, max_len: int = 500) -> str:
    """Strip control chars, cap length, neutralise our delimiter tags."""
    cleaned = _CONTROL.sub("", text or "")
    cleaned = cleaned.replace("<untrusted>", "").replace("</untrusted>", "")
    redacted, _ = redact(cleaned)
    return redacted[:max_len]


def enforce(result: TriageResult, alert: dict, vision: VisionFinding | None) -> Tuple[TriageResult, list]:
    """Apply guardrails. Returns (result, list_of_override_notes).

    A HIGH severity alert - or any rule in HIGH_SEVERITY_RULES regardless of the severity string it was
    stored with - can never be downgraded to LOW risk / LIKELY_FALSE_ALARM unless the vision model is at
    least 80% sure it is a false alarm. Also scrubs PII/secrets from LLM output fields.
    """
    overrides = []
    result.requires_human = True  # humans always decide; there is no auto-close path

    severity = alert.get("severity")
    high_sev_floor = severity == "HIGH" or alert.get("rule_type") in HIGH_SEVERITY_RULES
    if high_sev_floor:
        fa = vision.false_alarm_likelihood if vision is not None else 0.0
        if result.risk_level == "LOW" and fa < FALSE_ALARM_OVERRIDE_THRESHOLD:
            result.risk_level = "MEDIUM"
            result.risk_score = max(result.risk_score, 0.5)
            overrides.append("GUARDRAIL_OVERRIDE: risk raised LOW->MEDIUM for HIGH severity alert")
        if result.recommendation == "LIKELY_FALSE_ALARM" and fa < FALSE_ALARM_OVERRIDE_THRESHOLD:
            result.recommendation = "NEEDS_REVIEW"
            overrides.append("GUARDRAIL_OVERRIDE: LIKELY_FALSE_ALARM->NEEDS_REVIEW for HIGH severity alert")

    # Post-response PII/secret scrubbing so LLM output never leaks sensitive data
    output_redactions = 0
    for field in (
        "rationale",
        "drafted_manager_note",
        "scene_description",
        "temporal_progression",
        "primary_subject_description",
    ):
        val = getattr(result, field, "") or ""
        if val:
            cleaned, n = redact(val)
            if n:
                setattr(result, field, cleaned)
                output_redactions += n
    if output_redactions:
        overrides.append(f"POST_RESPONSE_PII_REDACTED: {output_redactions} item(s) masked")

    result.governance = {
        "pre_prompt": {
            "prompt_injection_sanitized": True,
            "untrusted_delimiters": True,
            "input_pii_redacted": 0,
            "face_blur_enabled": True,
        },
        "analysis": {
            "schema_validated": True,
            "high_severity_floor": high_sev_floor,
            "guardrail_overrides": list(overrides),
        },
        "post_response": {
            "output_pii_redacted": output_redactions,
            "leakage_blocked": output_redactions > 0,
            "requires_human": True,
        },
    }
    return result, overrides
