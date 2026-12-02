# ADR-0007: Beheerde bestanden en procesversie

- Status: geaccepteerd
- Datum: 2026-12-02

## Context

Het proces bestaat uit bestanden in elke Qlik-repo (callers, templates, conventies) en uit instellingen op het
platform. Het moet zonder handwerk uitrolbaar en bij te werken zijn, zonder lokale aanpassingen stilzwijgend
te overschrijven.

## Besluit

- Eén platformneutrale onboarding (`scripts/onboard.py`) met een adapter per platform. Toepassen en
  controleren delen één codepad: dezelfde vergelijking geeft bij toepassen een actie en bij `--check` een
  afwijking.
- `.qlik-process.json` is het manifest met de sha256 van elk beheerd bestand zoals de onboarding het schreef.
  Is het bestand ongewijzigd, dan wordt het bijgewerkt; is het lokaal gewijzigd, dan wordt het **gemeld en niet
  overschreven** (`--force <pad>` herstelt).
- Eigenaarschap per bestand:

| Bestand | Eigenaar | Bij update |
|---|---|---|
| callers, PR/MR-template, `.claude/qlik-conventions.md` | centraal | overschrijven als onveranderd |
| `.claude/settings.json` | repo | alleen de beheerde sleutels samenvoegen; een afwijking melden |
| `qlik-release.yml`, stub `CLAUDE.md` | repo | nooit overschrijven |
| `CHANGELOG.md`, het Changelog-tabblad | CI (stempel) | alleen de stempel |

- Updates gaan als `chore(qlik-process):`-commit naar `dev`, niet naar het beschermde `main`. Alleen de eerste
  seeding schrijft naar de standaardbranch. Die commits tellen niet als release-inhoud.
- De callers verwijzen naar `AUTOMATION_REF`. Het plan is een beschermde, meebewegende branch `v1` (alleen
  fast-forward naar een vrijgegeven tag) met `v2` bij een breaking wijziging; die branch is nog niet ingericht.
- Compatibiliteit binnen een major: nieuwe configsleutels altijd met een default; caller-inputs alleen
  toevoegen; de parser blijft oude `CHANGELOG.md`- en tagformaten lezen.

## Gevolgen

- Een procesupdate bereikt elke repo via de dagelijkse scan of direct bij een wijziging van `templates/**`.
- Lokale aanpassingen van beheerde bestanden blijven zichtbaar als drift in plaats van te verdwijnen.
