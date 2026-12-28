# ADR-0005: Merge-commits, stempelen op `dev` en de invarianten I1 tot en met I5

- Status: geaccepteerd
- Datum: 2026-12-02
- Vervangt: besluit 2 van [ADR-0003](0003-deterministic-versioning-optional-ai.md)

## Context

Eerst werd de changelog bij de merge naar `main` gebouwd en terug-gecommit. Dan wijkt `main` af van `dev`
(`dev` loopt achter of krijgt de release-commit niet), een squash-release maakt dat de volgende changelog al
vrijgegeven regels opnieuw meeneemt, en de gebruiker ziet pas na de release wat er in staat.

## Besluit

- Branchmodel `feature/* → dev → main`, plus `hotfix/* → main`. `main` verandert alleen door een
  release-merge of een hotfix-merge.
- **Alle merges zijn merge-commits.** Squash en rebase staan uit; `required_linear_history` blijft uit. De
  PR/MR-beschrijving staat zo in de merge-commit (GitHub `PR_BODY`, GitLab `%{description}`) en is de bron van
  de changelogregels.
- **De CI pusht nooit naar `main`.** Het stempelt op `dev` (en op `hotfix/*`): `CHANGELOG.md` (het
  *pending*-blok boven de laatste vrijgegeven versie) en het Changelog-tabblad worden volledig herberekend uit
  de commits sinds de laatste tag. De release-PR/MR `dev → main` bevat dus al het eindresultaat.
- De bereik-berekening is een verzamelingsverschil: `rev-list --first-parent <branch>` min `rev-list
  <basis-tag>`, waarbij de basis-tag de hoogste `v*`-tag in `git tag --merged <ref>` is (niet globaal).
- Na een release convergeert de release-job `dev`: `main` in `dev` mergen en `dev` opnieuw stempelen.

Invarianten, bewaakt door de release-guard en de stempelcheck:

| | |
|---|---|
| I1 | `main` is een voorouder van `dev` |
| I2 | de release-merge `M` heeft twee ouders en `tree(M) == tree(M^2)` |
| I3 | de bovenste `CHANGELOG.md`-entry is gelijk aan de tag; het tabblad is gelijk aan de render van `CHANGELOG.md` |
| I4 | de nieuwste tag is een voorouder van `dev` |
| I5 | bij het mergen bevat de PR-head de actuele `main` |

## Gevolgen

- Een squash-release of directe push op `main` wordt door I2 gevangen (rode job, geen tag).
- De stempel is idempotent: dezelfde invoer geeft dezelfde uitvoer en geen commit.
- Een gewijzigde PR/MR-beschrijving na de stempel geeft een rode check totdat opnieuw is gestempeld.
- Een fast-forward van `dev` naar `main` bestaat niet meer; de eerste release gebruikt een baseline-tag
  `v0.0.0` zodat ook die een gewone merge is.
