# ADR-0006: Versienummers: elke release +1, overrol bij 9

- Status: geaccepteerd
- Datum: 2026-12-02
- Bevestigt besluit 1 van [ADR-0003](0003-deterministic-versioning-optional-ai.md)

## Context

Tijdens het herontwerp (plan v4) is voorgesteld het nummer per wijzigingstype te bepalen (SemVer: breaking
geeft major, feat geeft minor, de rest patch). Dat week af van de bewuste keuze in ADR-0003. Qlik-apps hebben
geen API-consumenten die op SemVer-semantiek rekenen, en de gebruiker wil een voorspelbare reeks.

## Besluit

Elke release verhoogt het laatste segment met 1; elk segment rolt over bij 9:
`v0.0.1 → v0.0.2`, `v0.0.9 → v0.1.0`, `v0.1.9 → v0.2.0`, `v0.9.9 → v1.0.0`.

- De basis is de hoogste `v*`-tag die vanaf de branch bereikbaar is (`git tag --merged`); zonder tag de
  baseline `v0.0.0`.
- Het type van een changelogregel bepaalt de kop (Toegevoegd, Opgelost, Niet-compatibel), niet het nummer.
- Een hotfix mag geen `feat` of breaking regel bevatten; de stempel is dan rood. Dat is een procesregel
  (een hotfix is een fix), geen versieregel.

## Gevolgen

- Het versienummer zegt niets over de ernst van de wijziging; breaking changes zijn alleen in de changelog te
  zien.
- Een hotfix en het pending werk op `dev` kunnen kort hetzelfde nummer hebben; de restempel van `dev` na de
  release lost dat op.
- Bestaande tags in het formaat `vX.Y.Z` blijven geldig; een handmatig aangemaakte tag wordt de nieuwe basis.
