"""qlik_release.py – de release na een merge naar main (GitHub én GitLab; plan v4, B.2).

Dunne CLI over ``core.release.run``: guard, tag, release, sync, stempel van dev en verificatie. Elke stap
is herhaalbaar; een herstart na een crash gaat verder vanaf de bestaande toestand.

Werkt op de merge-commit uit de gebeurtenis (``GITHUB_SHA`` / ``CI_COMMIT_SHA`` of het eerste argument),
niet op main HEAD. Schrijft nooit naar ``main``.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import release
from core.config import load_config
from core.platform import detect_platform


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    merge_sha = (argv[0] if argv else "") or os.environ.get("GITHUB_SHA") or os.environ.get("CI_COMMIT_SHA") or ""
    if not merge_sha:
        print("✘ Geen merge-commit: geef een SHA mee of zet GITHUB_SHA / CI_COMMIT_SHA.")
        return 2

    config = load_config()
    platform = detect_platform()
    print(f"── Qlik release ({platform.name}: {platform.repo_slug}, {merge_sha[:7]}) ──")
    try:
        steps = release.run(config, ".", merge_sha, platform)
    except release.ReleaseError as exc:
        print(f"✘ Release niet afgerond: {exc}")
        return 1
    if not steps:
        print("⏭  Geen release nodig: proces-commit op main (onboarding, sync of Gitoqlok-housekeeping).")
        return 0
    print("✅ Release voltooid: " + " → ".join(steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
