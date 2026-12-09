"""Fetch / verify the CV model weights used by GuardVision AI.

    .venv\\Scripts\\python.exe scripts\\download_models.py            # pose model + verify detector
    .venv\\Scripts\\python.exe scripts\\download_models.py --weapon-url https://.../best.pt

Models:
  * yolo26n.pt (fallback yolo11n.pt)  - primary COCO detector (person, bags, laptop, phone, knife, scissors, bat)
  * yolo11n-pose.pt                   - 17-keypoint pose estimator (wrist proximity + fight kinematics)
  * models/weapon_detector.pt         - OPTIONAL custom detector trained on gun / knife / sharp_object / stone.
                                         Not distributed with Ultralytics; supply your own weights with
                                         --weapon-url or --weapon-file. When absent, the detector falls back to
                                         COCO knife / scissors / baseball-bat classes on person crops.
"""
import argparse
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "models")
WEAPON_PATH = os.path.join(MODELS_DIR, "weapon_detector.pt")

os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(tempfile.gettempdir(), "Ultralytics"))


def _fetch_ultralytics(name: str) -> bool:
    """Ultralytics auto-downloads official assets (GitHub releases) on first construction."""
    target = os.path.join(ROOT, name)
    if os.path.isfile(target):
        print(f"[ok] {name} already present ({os.path.getsize(target) / 1e6:.1f} MB)")
        return True
    try:
        from ultralytics import YOLO

        cwd = os.getcwd()
        os.chdir(ROOT)  # weights are saved next to the working directory
        try:
            YOLO(name)
        finally:
            os.chdir(cwd)
        ok = os.path.isfile(target)
        print(f"[{'ok' if ok else 'warn'}] {name} {'downloaded' if ok else 'loaded from Ultralytics cache'}")
        return True
    except Exception as exc:
        print(f"[fail] could not fetch {name}: {exc}")
        return False


def _install_weapon(url: str = "", file: str = "") -> bool:
    os.makedirs(MODELS_DIR, exist_ok=True)
    try:
        if file:
            shutil.copyfile(file, WEAPON_PATH)
        elif url:
            print(f"Downloading weapon detector from {url} ...")
            urllib.request.urlretrieve(url, WEAPON_PATH)
        else:
            return False
        from ultralytics import YOLO

        names = YOLO(WEAPON_PATH).names
        print(f"[ok] weapon detector installed -> {WEAPON_PATH} classes={names}")
        return True
    except Exception as exc:
        print(f"[fail] weapon detector install failed: {exc}")
        if os.path.isfile(WEAPON_PATH):
            os.remove(WEAPON_PATH)
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weapon-url", default=os.getenv("WEAPON_MODEL_URL", ""), help="URL of custom weapon .pt weights")
    ap.add_argument("--weapon-file", default="", help="Local path of custom weapon .pt weights to install")
    ap.add_argument("--skip-detector", action="store_true", help="Do not verify the primary detector")
    args = ap.parse_args()

    ok = True
    if not args.skip_detector and not _fetch_ultralytics("yolo26n.pt"):
        ok = _fetch_ultralytics("yolo11n.pt") and ok
    ok = _fetch_ultralytics(os.getenv("POSE_MODEL_PATH", "yolo11n-pose.pt")) and ok

    if args.weapon_url or args.weapon_file:
        ok = _install_weapon(args.weapon_url, args.weapon_file) and ok
    elif os.path.isfile(WEAPON_PATH):
        print(f"[ok] custom weapon detector present: {WEAPON_PATH}")
    else:
        print(
            "[info] no custom weapon detector at models/weapon_detector.pt - WEAPON_DETECTED will use COCO "
            "knife/scissors/baseball-bat classes on person crops. Provide --weapon-url/--weapon-file to upgrade."
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
