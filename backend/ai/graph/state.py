from typing import Any, Dict, List, Optional, TypedDict


class TriageState(TypedDict, total=False):
    alert: Dict[str, Any]
    image_b64: Optional[str]
    temporal: bool
    vision_frames: int
    vision: Optional[Dict[str, Any]]
    policy_chunks: List[Dict[str, Any]]
    result: Optional[Dict[str, Any]]
    degraded: bool
    overrides: List[str]
    prompt_text: str
    vision_model: str
    human_decision: Optional[Dict[str, Any]]
