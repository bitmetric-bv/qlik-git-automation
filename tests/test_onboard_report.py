"""De kop van het rapport volgt het ernstigste niveau: waarschuwingen zijn geen afwijking."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import onboarding as ob  # noqa: E402


def _report(*findings):
    r = ob.RepoReport("org/repo")
    for level, msg in findings:
        r.finding(level, msg)
    return r


def test_kop_ok_zonder_bevindingen():
    assert "org/repo: OK\n" in ob.render_report([_report()]) + "\n"


def test_kop_waarschuwing_is_geen_afwijking():
    out = ob.render_report([_report(("waarschuwing", "niet af te dwingen"))])
    assert "org/repo: OK (met waarschuwingen)" in out and "AFWIJKINGEN" not in out


def test_kop_afwijking():
    out = ob.render_report([_report(("waarschuwing", "w"), ("afwijking", "a"))])
    assert "org/repo: AFWIJKINGEN" in out
