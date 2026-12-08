"""Insert demo alerts (with thumbnails) so the dashboard can be tried without a camera.

    .venv\\Scripts\\python.exe -m scripts.seed_demo            # adds 4 PENDING alerts
    .venv\\Scripts\\python.exe -m scripts.seed_demo --triage   # also queues AI triage via the running API (rerun)

With AI_ENABLED=true on the server, `--triage` makes the dashboard show AI triage badges.
"""
import argparse
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.database import SessionLocal, init_db  # noqa: E402
from backend.models import Alert  # noqa: E402

DEMO = [
    ("RESTRICTED_ZONE_INTRUSION", "HIGH", "Person #3 entered Restricted Zone A and remained for 2.1s (5 consecutive frames)."),
    ("UNATTENDED_OBJECT", "HIGH", "Unattended backpack #7 detected for 9.4s (nearest person 420px away, threshold >180px)."),
    ("LOITERING_DETECTED", "MEDIUM", "Person #5 remained in the monitored scene for 12.3s (threshold: 10s)."),
    ("LOITERING_DETECTED", "MEDIUM", "Person #6 remained in the monitored scene for 31.0s (threshold: 10s)."),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--triage", action="store_true", help="queue AI triage through the running API")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()

    os.makedirs("storage/clips", exist_ok=True)
    init_db()
    db = SessionLocal()
    ids = []
    try:
        for i, (rule, sev, summary) in enumerate(DEMO, start=1):
            alert = Alert(rule_type=rule, severity=sev, camera_source="Demo Camera", tracker_id=i, confidence=0.88,
                          summary=summary, thumbnail_url="", status="PENDING")
            db.add(alert)
            db.flush()
            img = np.full((360, 640, 3), (60 + 30 * i, 50, 40), dtype=np.uint8)
            cv2.putText(img, f"DEMO ALERT #{alert.id}", (30, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2)
            cv2.putText(img, rule, (30, 140), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 220, 255), 2)
            cv2.imwrite(f"storage/clips/alert_{alert.id}.jpg", img)
            alert.thumbnail_url = f"/storage/clips/alert_{alert.id}.jpg"
            ids.append(alert.id)
        db.commit()
    finally:
        db.close()
    print(f"Seeded alerts: {ids}")

    if args.triage:
        import httpx

        for alert_id in ids:
            r = httpx.post(f"{args.api}/api/ai/triage/{alert_id}/rerun", timeout=10)
            print(alert_id, r.status_code, r.text[:80])


if __name__ == "__main__":
    main()
