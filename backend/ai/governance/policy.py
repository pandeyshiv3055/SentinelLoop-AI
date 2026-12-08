"""Governance guardrails: redaction, prompt sanitising, and result enforcement."""
import re
from typing import Tuple

from backend.ai.schemas import TriageResult, VisionFinding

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
    """Apply guardrails. Returns (result, list_of_override_notes)."""
    overrides = []
    result.requires_human = True  # humans always decide; there is no auto-close path

    severity = alert.get("severity")
    if severity == "HIGH":
        fa = vision.false_alarm_likelihood if vision is not None else 0.0
        if result.risk_level == "LOW" and fa < 0.8:
            result.risk_level = "MEDIUM"
            result.risk_score = max(result.risk_score, 0.5)
            overrides.append("GUARDRAIL_OVERRIDE: risk raised LOW->MEDIUM for HIGH severity alert")
        if result.recommendation == "LIKELY_FALSE_ALARM" and fa < 0.8:
            result.recommendation = "NEEDS_REVIEW"
            overrides.append("GUARDRAIL_OVERRIDE: LIKELY_FALSE_ALARM->NEEDS_REVIEW for HIGH severity alert")
    return result, overrides
