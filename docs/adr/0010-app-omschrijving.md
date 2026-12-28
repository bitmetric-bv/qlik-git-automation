# ADR-0010: Versie en branch in de app-omschrijving

- Status: geaccepteerd
- Datum: 2026-12-28

## Context

In de Qlik-hub is niet te zien welke versie een app is en bij welke branch een werkkopie hoort. Gitoqlok bewaart de
app-properties, met de omschrijving, in `objects/properties.json` en zet ze bij een *Update* terug in de app.

Een Gitoqlok-commit met app-objecten verwijdert dat bestand op een branch: de standaardinstelling *Do not commit
application name to the branch* laat het uit de commit, en alles onder `objects/` dat niet in de commit zit, wordt
verwijderd. Dit is gezien in de code van versie 2.9.91 en in bestaande repo's.

## Besluit

De CI beheert `description` in `objects/properties.json`; de rest van het bestand blijft ongewijzigd.

| Branch | Omschrijving | Door |
|---|---|---|
| `dev` | de pending versie, anders de laatste release | de bestaande stempel |
| `hotfix/*` | de eigen versie | de bestaande stempel |
| `feature/*` | `<laatste release in de branch> \| <branchnaam>` | een eigen job bij elke push |

- Ontbreekt het bestand, dan zet de CI het terug: op een feature-branch vanaf `dev`, elders uit de eigen historie.
  Heeft het nooit bestaan, dan doet de CI niets.
- Op een feature-branch met een open PR/MR naar `dev` doet de CI niets. Een push door de CI start geen pipeline, en een
  GitLab-MR zonder pipeline op de laatste commit is niet te mergen.
- De feature-job heeft een eigen lock per branch, als uitzondering op de gedeelde writer-lock van
  [ADR-0008](0008-hotfix-stempelprofielen-en-release-state-machine.md): hij schrijft alleen naar zijn eigen branch en
  mag een release niet laten wachten.
- Een sync-conflict `main → dev` dat alleen de omschrijving raakt, lost de release-job zelf op.

## Gevolgen

- De omschrijving in Qlik verandert pas na een *Update* ([ADR-0001](0001-gitoqlok-writeback-boundary.md)).
- Andere tekst in de omschrijving verdwijnt.
- Een open branch krijgt per nieuwe versie één conflict op deze regel bij het binnenhalen van `dev`.
