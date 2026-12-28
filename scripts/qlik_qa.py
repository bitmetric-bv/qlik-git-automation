"""qlik_qa.py – registreer dat een release op QA is gepubliceerd (GitHub én GitLab; plan v4, B.4).

  qlik_qa.py --tag v1.3.0 --result success [--rollback] [--allow-older] [--environment qa]

De tag wordt zelf naar een SHA omgezet; een handmatige run op de verkeerde ref registreert nooit een andere
commit. Het publiceren in Qlik zelf is handmatig: dit script legt alleen vast welke commit het is.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import qa
from core.config import load_config
from core.platform import detect_platform


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--result", choices=["success", "failure"], required=True)
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--allow-older", action="store_true")
    ap.add_argument("--environment", default="qa")
    args = ap.parse_args(argv)

    config = load_config()
    platform = detect_platform()
    try:
        print(qa.register(config, platform, ".", args.tag, args.result,
                          rollback=args.rollback, allow_older=args.allow_older, environment=args.environment))
    except qa.QaError as exc:
        print(f"✘ {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
