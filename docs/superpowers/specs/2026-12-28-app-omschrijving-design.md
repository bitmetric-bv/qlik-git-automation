# Ontwerp: versie en branch in de app-omschrijving

- Status: goedgekeurd op 2026-12-28
- Datum: 2026-12-28

## Doel

Aan de omschrijving van een Qlik-app is te zien welke versie het is en, bij een werkkopie, van welke branch.
Het gaat om herkenbaarheid voor ontwikkelaars.

## Gedrag

De CI beheert het veld `description` in `objects/properties.json`. In Qlik wordt het zichtbaar na een
Gitoqlok-*Update* (ADR-0001 blijft gelden: de CI schrijft alleen in Git).

| Branch | Omschrijving | Wanneer |
|---|---|---|
| `feature/*` | `v1.2.3 \| feature/omzet-regio` | bij een push, zolang er geen open PR/MR naar `dev` is |
| `dev` | `v1.2.4` (de pending versie; zonder pending werk de laatste release) | in de bestaande stempel |
| `hotfix/*` | `v1.2.4` (de eigen versie) | in de bestaande stempel |
| `main` | de releaseversie | komt mee met de release-PR/MR; de CI pusht niet naar `main` |

- De versie op een feature-branch is de hoogste releasetag die in de branch zit. Na het binnenhalen van een nieuwere
  `dev` schuift die vanzelf mee.
- Na een merge van een feature zet de stempel op `dev` de branchnaam weer weg. Die bereikt `main` dus nooit.
- Alleen de waarde van `description` verandert; de rest van het bestand blijft gelijk. Andere tekst in de
  omschrijving verdwijnt.
- **Ontbreekt het bestand, dan zet de CI het terug.** Een Gitoqlok-commit vanaf een feature-branch verwijdert het (zie
  onder). Op een feature-branch komt de inhoud van `dev`, op `dev` uit de laatste commit waarin het bestond. Heeft het
  nooit bestaan, dan doet de CI niets.

## Technische keuzes

- **Geen stempel bij een open PR/MR.** Een push door de CI start op beide platforms geen nieuwe pipeline. Op GitLab
  zou de MR dan zonder geslaagde pipeline staan en niet te mergen zijn.
- **GitLab:** `QLIK_BOT_TOKEN` is niet beschikbaar op `feature/*` (niet beschermd). De job pusht met `CI_JOB_TOKEN`;
  de onboarding zet `ci_push_repository_for_job_token_allowed` al aan.
- **Een geweigerde push** (de ontwikkelaar pushte net) wordt opnieuw geprobeerd vanaf de actuele stand, nooit met force.
- **Sync `main` naar `dev`:** na een hotfix kan `properties.json` conflicteren. Verschilt alleen `description`, dan
  lost de sync dat zelf op en stempelt `dev` daarna opnieuw. Bij andere verschillen komt er, zoals nu, een sync-PR/MR.

## Wat er wijzigt

- `scripts/core/stamp.py`, `flow.py`, `release.py` en `scripts/qlik_stamp.py`: omschrijving en profiel `feature`.
- GitHub: een reusable workflow en een vijfde caller voor `feature/**`. GitLab: een job in `.gitlab-ci.yml`.
- Tests: de drie soorten branches, een open PR/MR, een verwijderd bestand (feature en `dev`), een bestand dat nooit bestond, een tweede run zonder wijziging, het
  sync-conflict en het aantal callers.
- Docs: `werkwijze-qlik.md`, `onboarding.md`, `README.md` en een korte ADR.
- Bestaande repo's krijgen op GitHub de nieuwe caller pas na opnieuw onboarden.

## Bekende nadelen

- Na het aanmaken van een branch is één *Update* nodig.
- Een open branch krijgt per nieuwe versie één conflict op deze regel bij het binnenhalen van `dev`. Beide kanten
  zijn goed: de CI herstelt de regel daarna.

- Na elke Gitoqlok-commit met app-objecten op een feature-branch volgt een herstelcommit van de CI.
- Commit je vanuit Qlik terwijl de PR/MR al openstaat, dan is het bestand op de branch weg tot na de merge; de stempel op
  `dev` zet het terug. Is het op `dev` intussen gewijzigd, dan geeft dat een conflict: kies de versie van `dev`.

## Buiten scope

De app-naam aanpassen, de Qlik API aanroepen en een instelbaar formaat.

## Overwogen aanpakken

1. **De CI zet het in Git** (gekozen door de gebruiker): werkt voor iedereen en blijft staan na een *Update*, maar geeft
   het conflict hierboven.
2. **Alleen de versie in Git, de branchnaam direct in Qlik:** geen conflicten, maar een *Update* zet de omschrijving
   waarschijnlijk terug.
3. **De CI schrijft via de Qlik API:** afgevallen; vraagt Qlik-toegang per klant en botst met ADR-0001.

## Bevestigd en nog te testen

Bevestigd:

1. Het veld heet `description`, staat op het hoogste niveau van `objects/properties.json` en bevat nu alleen de versie
   (bestand uit een bestaande app, 2026-12-28).
2. Volgens de code van Gitoqlok 2.9.91 stuurt *Update* de properties uit Git naar de app als de app-objecten zijn
   aangevinkt. Op een branch behoudt de app daarbij zijn eigen naam (`qTitle`).

Live getest door de gebruiker op 2026-12-28 (taak 0 van het plan), met als uitkomst dat het werkt:

3. De omschrijving is na zo'n *Update* echt zichtbaar in Qlik.
4. Een Gitoqlok-commit na een commit van de CI op dezelfde branch werkt zonder foutmelding.

## Waarom het bestand verdwijnt

Gemeten in een bestaande repo (2026-12-28): de eerste Gitoqlok-commit met app-objecten op een feature-branch verwijderde
`objects/properties.json`, terwijl het bij het aanmaken van de branch bestond. Dat past bij de standaardinstelling
*Do not commit application name to the branch*, die het bestand op een branch overslaat.

De code van 2.9.91 bevestigt dit: bij een commit met app-objecten verwijdert Gitoqlok elk bestand onder `objects/` dat
niet in de commit zit, en met de instelling aan zit `properties.json` er op een branch niet in. Een commit met alleen
het script laat het staan. In 8 van de 12 repo's waar het bestand ooit bestond, is het door zo'n commit verwijderd.

Die instelling uitzetten is geen oplossing: ze geldt per gebruiker, en dan gaan ook de naam, de space en de
publicatiestatus van de werkkopie mee naar `dev`. Daarom blijft ze aan en herstelt de CI het bestand.
