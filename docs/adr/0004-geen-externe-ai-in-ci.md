# ADR-0004: Geen externe AI in de CI

- Status: geaccepteerd
- Datum: 2026-12-02
- Vervangt: besluit 3 van [ADR-0003](0003-deterministic-versioning-optional-ai.md)

## Context

De eerste opzet liet Google Gemini de release-notes en de mutatietekst herformuleren, optioneel met een
`GEMINI_API_KEY`. Dat vroeg een secret per repo, was niet reproduceerbaar en gaf klanten een extra
dataverwerker. Tegelijk is goede changelogtekst wel waardevol, en de ontwikkelaars werken al met Claude.

## Besluit

1. De CI gebruikt **geen** externe AI. Alles wat de CI schrijft (`CHANGELOG.md`, het Changelog-tabblad, de
   release-notes, de PR/MR-tekst van de release) is een deterministische functie van de git-toestand.
2. **Claude schrijft lokaal** de tekst van de feature- en hotfix-PR/MR, met een sectie `## Changelog`
   (plugin `qlik-git-workflow`, skill `qlik-git-workflow`). De CI leest die sectie alleen uit.
3. Zonder Claude werkt het proces ook: een PR/MR zonder `## Changelog` levert de titel als changelogregel.
   Klantmedewerkers hoeven Claude dus niet te gebruiken.

## Gevolgen

- Geen secret voor AI; een run is reproduceerbaar en idempotent.
- De kwaliteit van de changelog hangt af van de PR/MR-tekst, niet van de CI.
- `gemini.py`, `GEMINI_API_KEY` en de `ai`-sleutel in `qlik-release.yml` zijn verwijderd.
- De plugin `qlik-git-workflow` bestaat nog niet; tot die er is schrijft de ontwikkelaar de sectie zelf.
