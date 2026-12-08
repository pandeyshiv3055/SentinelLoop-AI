from fastapi import APIRouter

from backend.ai.ops import telemetry as ops

router = APIRouter(prefix="/api/ops", tags=["ops"])


@router.get("/telemetry")
def get_telemetry():
    return ops.telemetry()


@router.get("/drift")
def get_drift():
    return ops.drift()


@router.post("/drift/propose", status_code=201)
def propose_from_drift():
    """Create PENDING rule-change proposals for flagged drift. Humans approve via /api/governance."""
    return {"created": ops.create_drift_proposals()}
