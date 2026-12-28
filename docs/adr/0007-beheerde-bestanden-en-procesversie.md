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
| callers, PR/MR-template | centraal | overschrijven als onveranderd |
| `qlik-release.yml` | repo | nooit overschrijven |

Besluit 2026-12-16: het proces zet **geen Claude-bestanden** meer in een Qlik-repo. `CLAUDE.md`,
`.claude/qlik-conventions.md` en `.claude/settings.json` zijn eruit; de conventies horen in de skill
`qlik-git-workflow`, die de repo al herkent aan `.qlik-process.json`. Proceskennis staat zo op één plek in
plaats van gekopieerd in elke repo. Staan die bestanden er nog en zijn ze onveranderd, dan verwijdert de
onboarding ze; zijn ze lokaal aangepast, dan blijven ze staan met een melding.

Wat daarmee vervalt: de deny-lijst in `.claude/settings.json` (`git push --force`, `git tag`, `gh pr merge`
en dergelijke). Een skill kan instrueren maar niets afdwingen. Wil je die rem houden, zet hem dan in de
eigen `~/.claude/settings.json` van de ontwikkelaar.
| `CHANGELOG.md`, het Changelog-tabblad | CI (stempel) | alleen de stempel |

- Updates gaan als `chore(qlik-process):`-commit naar `dev`, niet naar het beschermde `main`. Alleen de eerste
  seeding schrijft naar de standaardbranch. Die commits tellen niet als release-inhoud.
- De callers verwijzen naar `AUTOMATION_REF`. Het plan is een beschermde, meebewegende branch `v1` (alleen
  fast-forward naar een vrijgegeven tag) met `v2` bij een breaking wijziging; die branch is nog niet ingericht.
- Compatibiliteit binnen een major: nieuwe configsleutels altijd met een default; caller-inputs alleen
  toevoegen; de parser blijft oude `CHANGELOG.md`- en tagformaten lezen.

## Gevolgen

- Een wijziging in een beheerd bestand bereikt een repo pas als iemand de onboarding voor die repo draait. Op
  GitHub is er sinds 2026-12-28 geen automatische scan meer: repo's worden bewust één voor één overgezet.
  Wijzigingen in de workflows en scripts zelf gelden wel direct voor elke repo die naar die `AUTOMATION_REF` verwijst.
- Lokale aanpassingen van beheerde bestanden blijven zichtbaar als drift in plaats van te verdwijnen.

## Standaardbranch is `dev` (2026-12-16)

GitHub en GitLab stellen de standaardbranch voor als doel van een nieuwe MR/PR. Met `main` als standaard krijgt
een ontwikkelaar dus de branch voorgesteld waar alleen de CI een release-MR naartoe mag maken. De onboarding zet
de standaardbranch daarom op `dev`; de CI raakt dat niet, want die leest `QLIK_MAIN_BRANCH`/`QLIK_DEV_BRANCH` en
`qlik-release.yml` en nooit de standaardbranch van het platform.

Gevolg voor de onboarding: de hoofdbranch kwam uit het platform (`default_branch`) en dat kan niet meer, want dat
veld wijst straks naar `dev`. De hoofdbranch komt nu uit `main_branch` in `qlik-release.yml`, met de
standaardbranch als startwaarde bij een repo die het proces nog niet kent. Zijn beide onbruikbaar — de
standaardbranch is al `dev` en er is geen `qlik-release.yml` — dan stopt de onboarding met een melding in plaats
van te raden; hetzelfde bij een `main_branch` die niet bestaat of gelijk is aan de dev-branch. Zonder die
ontkoppeling zou een tweede run `dev` als hoofdbranch zien en hem op push-niveau 0 zetten, waarmee de
stempelbot zou vastlopen.
