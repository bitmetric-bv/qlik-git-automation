"""qlik_stamp.py – stempel dev of een hotfixbranch (GitHub én GitLab; plan v4, B.2).

Berekent het pending-blok in CHANGELOG.md en het Changelog-tabblad, commit en pusht dat alleen als er iets
verandert, werkt de release-PR/MR bij (dev) en zet de check. Idempotent.

  qlik_stamp.py --profile dev
  qlik_stamp.py --profile hotfix [--branch hotfix/naam]
  qlik_stamp.py --profile feature [--branch feature/naam]   alleen versie en branch in de app-omschrijving

Exitcode 1 bij een probleem alleen op GitLab, omdat daar de pipeline de check is; op GitHub staat het
probleem als rode commit-status op de head.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import flow, stamp
from core.config import load_config
from core.platform import detect_platform


def _branch_from_env() -> str:
    return (os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME")
            or os.environ.get("CI_COMMIT_BRANCH") or os.environ.get("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME") or "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", choices=["dev", "hotfix", "feature"], required=True)
    ap.add_argument("--branch", help="hotfix- of featurebranch (standaard: uit de CI-omgeving)")
    ap.add_argument("--check", action="store_true",
                    help="alleen controleren (MR-pipeline): schrijft niets; exitcode 1 bij een probleem")
    args = ap.parse_args(argv)
    if args.check and args.profile == "feature":
        ap.error("--check bestaat niet voor een featurebranch: daar is geen verplichte stempel")

    config = load_config()
    platform = detect_platform()
    if args.profile == "feature":
        branch = args.branch or _branch_from_env()
        if not branch.startswith("feature/"):
            print(f"✘ '{branch}' is geen featurebranch (feature/*).")
            return 2
        sha = flow.stamp_feature(config, platform, ".", branch)
        print(f"── App-omschrijving ({branch}, {platform.name}): {sha[:7] if sha else 'geen wijziging'} ──")
        return 0
    if args.profile == "dev":
        profile = stamp.dev_profile(config)
    else:
        branch = args.branch or _branch_from_env()
        if not branch.startswith("hotfix/"):
            print(f"✘ '{branch}' is geen hotfixbranch (hotfix/*).")
            return 2
        profile = stamp.hotfix_profile(branch, config)

    if args.check:
        print(f"── Qlik mergecheck ({args.profile}: {profile.branch}, {platform.name}) ──")
        problems = flow.check_branch(config, platform, ".", profile)
        for problem in problems:
            print(f"  ✘ {problem}")
        print("✅ Stempel actueel en main zit in de head." if not problems else "✘ Mergecheck niet groen.")
        return 1 if problems else 0

    print(f"── Qlik stempel ({args.profile}: {profile.branch}, {platform.name}) ──")
    report = flow.stamp_branch(config, platform, ".", profile)
    print(f"  versie : {report.version or '(niets pending)'}")
    committed = report.committed[:7] if report.committed else "geen wijziging"
    print(f"  commit : {committed}   head: {report.head[:7]}")
    if report.pr:
        print(f"  PR/MR  : #{report.pr.number} {report.pr.title}")
    for problem in report.problems:
        print(f"  ✘ {problem}")
    if report.ok:
        print("✅ Stempelcheck groen.")
        return 0
    return 1 if platform.check_is_pipeline else 0


if __name__ == "__main__":
    raise SystemExit(main())
