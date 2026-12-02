# ADR-0008: Stempelprofielen, writer-lock en de release-state-machine

- Status: geaccepteerd
- Datum: 2026-12-02

## Context

Hotfixes en gewone releases gebruiken dezelfde logica maar op een andere branch en met een andere bron voor
de changelogregels. Schrijvende jobs (stempel, release, sync) mogen elkaar niet inhalen. Een release bestaat
uit meerdere stappen die halverwege kunnen crashen.

## Besluit

**Eén stempelengine, twee profielen.** `stamp(profile, state)` is een pure functie van de git-toestand.

| | `dev` | `hotfix/<naam>` |
|---|---|---|
| branch | `dev` | de hotfixbranch |
| regels uit | merge-commit-bodies (`## Changelog`), anders het onderwerp | de beschrijving van de open PR/MR naar `main`, anders de titel |
| grens | geen | alleen fixes (geen `feat` of breaking) |
| PR/MR | `dev → main`, door de CI aangemaakt en bijgewerkt | door de ontwikkelaar aangemaakt; de CI wijzigt hem niet |

**Writer-lock.** Alle schrijvende jobs per repo delen één lock. GitHub: job-niveau `concurrency` met groep
`qlik-writer-<repo>`, `cancel-in-progress: false` en `queue: max` (gemeten: serialiseert). GitLab:
`resource_group: qlik-writer`, `interruptible: false` en `workflow:auto_cancel:on_new_commit: none`. De jobs
`qlik_hold` en `qlik_mergecheck` zijn read-only of idempotent en zitten niet in de lock.

**Release-state-machine.** Elke stap heeft een doelvoorwaarde; staat die al, dan wordt de stap overgeslagen,
en na de actie wordt hij opnieuw gecontroleerd. Een herstart na een crash geeft zo hetzelfde resultaat.

| Stap | Doelvoorwaarde |
|---|---|
| S1 guard | `M` heeft twee ouders, boom gelijk aan de PR-head, I3 en I5 |
| S2 tag | tag `vX` bestaat en wijst naar `M` (een bestaande tag op een andere commit is rood, nooit overschrijven) |
| S3 release | het release-object bestaat |
| S4 sync | I1: `main` zit in `dev` (fast-forward, anders merge; conflict alleen in gegenereerde bestanden wordt automatisch opgelost) |
| S5 stempel | `--check` op `dev` is groen en I1 geldt |
| S6 vrijgave | de `Draft`-hold is weg en I1 tot en met I5 gelden |

Process-commits (`chore(qlik-process):`, `chore(sync):`, Gitoqlok-housekeeping) met hooguit één ouder geven
stil "geen release nodig"; een directe commit met inhoud of een squash faalt op de guard.

## Gevolgen

- Een sync-conflict buiten gegenereerde bestanden maakt de job rood zodra tag en release al staan. De CI zet dan
  een sync-PR/MR `sync/<tag> → dev` klaar: de branch begint op de tip van `main`, de beschrijving noemt de
  conflicterende bestanden en de oplossing. Een mens lost het conflict op en merget; de stempel op `dev` draait
  daarna vanzelf. Een bestaande sync-branch blijft bij een herstart onaangeroerd (er kunnen commits van een mens
  op staan). Een PR/MR die op een andere manier is opgelost, wordt niet automatisch gesloten.
- De stempel op `dev` is een aparte stap die na elke release draait, ook als de sync niet nodig was.
