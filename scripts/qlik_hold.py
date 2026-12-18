"""qlik_hold.py – blokkeer verouderde release-/hotfix-PR's meteen na een wijziging van main (GitLab; B.1).

Draait bij elke push naar main, buiten de writer-lock: snel en idempotent. Een open MR naar main vanaf dev of
hotfix/* waarvan de head main niet (meer) bevat krijgt ``Draft: [hold]``; zodra I5 weer waar is gaat die
prefix eraf. Een Draft van een mens blijft ongemoeid. Op GitHub doet dit niets: daar blokkeert ``strict``.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import flow
from core.config import load_config
from core.platform import detect_platform


def main() -> int:
    config = load_config()
    platform = detect_platform()
    print(f"── Qlik hold ({platform.name}: {platform.repo_slug}) ──")
    acted = flow.hold(config, platform, ".")
    print("  " + ("; ".join(acted) if acted else "geen wijzigingen"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
