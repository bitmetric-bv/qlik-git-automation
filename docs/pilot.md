# Pilot: het proces met twee ontwikkelaars

Doel: bewijzen dat het proces werkt met echte Gitoqlok-apps en twee mensen tegelijk, en de punten bevestigen die
in een sandbox niet te testen waren. De pilot draait op een **eigen demo-app van Bitmetric met neppe data**, nooit
op een klantrepo. Zonder een geslaagde pilot wordt PR #9 niet gemerged en komt er geen `v1`-branch.

## Stand van de voorbereiding (2026-12-18)

- **GitHub-pilotrepo staat klaar:** <https://github.com/bitmetric-qlik-git-automation/qlik-pilot-demo> (publiek, neppe
  inhoud, in de sandbox-org). Opnieuw ge-onboard op 2026-12-18 tegen de huidige stand van
  `feature/qlik-process-v4` (was verouderd: stond nog op `main` als standaardbranch en had de oude
  Claude-bestanden). `--check` is schoon.
- **GitLab-pilotproject staat klaar:** <https://gitlab.com/marsh2870248/qlik-pilot-demo> (privé, neppe inhoud,
  in de groep `marsh2870248` naast de echte Marsh-repo's en de automation-kopie — bewust, zie
  [[project-qlik-uitrolstrategie]]). Ge-onboard op 2026-12-18 tegen `AUTOMATION_PROJECT_PATH=marsh2870248/qlik-git-automation`
  en `AUTOMATION_REF=feature/qlik-process-v4`; `--check` is schoon. De groepsvariabele `QLIK_BOT_TOKEN` bedient dit
  project automatisch mee.
- **Cross-org aanroep (GitHub) is getest:** een caller in de sandbox-org die de reusable workflow in `bitmetric-bv` op de
  branch-ref aanroept, draait groen (de stempel-run na een procesupdate).
- **Nog te doen door de ontwikkelaars:** Gitoqlok koppelen (op beide platforms), de Qlik-apps inrichten, de plugin
  installeren en de scenario's doorlopen (zie hieronder).
- **Let op, Free-tier `marsh2870248`:** verplichte MR-approvals zijn hier niet afdwingbaar (besluit 2026-12-18,
  zie [[reference-gitlab-automation-kopie]]); P15/Q7 test je dus alleen op GitHub. Het GitLab-project telt mee in
  de 5 Free-seats van de groep — met de twee pilotontwikkelaars (en evt. een aparte Developer voor P14/Q6) kan dat
  de limiet raken.

## Wat de pilot moet beantwoorden

Open punten uit het plan die alleen met Gitoqlok en echte gebruikers te beantwoorden zijn:

| # | Vraag | Waar vastleggen |
|---|---|---|
| Q1 | Welk bestand leest Gitoqlok-*Update*: de sectiebestanden of `loadScript.qvs`? Mag `loadScript.qvs` uit? | `references/qlik-conventies.md` in de skill, ADR |
| Q2 | Accepteert *Update* een met de hand opgeloste sheet-JSON? | `werkwijze-qlik.md` |
| Q3 | Laat Gitoqlok een branch `hotfix/<naam>` toe en wat doet *To existing branch* met de inhoud van de app? | `werkwijze-qlik.md` |
| Q4 | Werkkopie: langlevend per ontwikkelaar of per feature? | `werkwijze-qlik.md` |
| Q5 | Is een CI-check nodig die terugdraaiingen detecteert, of volstaan Claude en de review? | ADR |
| Q6 | Werkt de rol Developer (geen eigenaar) op GitLab voor een `hotfix/*`-branch en de Releases API? | ADR-0009 |
| Q7 | Telt een goedkeuring door de bot mee bij een verplichte review en CODEOWNERS (alleen met een tweede mens)? | `branch-protection.md` |
| Q8 | Komt er een `vAppVersion` in het Changelog-tabblad? | besluit |

## Wat je nodig hebt

- **Twee ontwikkelaars** (A en B) met elk een Gitoqlok-licentie en toegang tot de Qlik-tenant, en een derde persoon
  als reviewer/Maintainer (mag B zijn als die op een ander moment reviewt).
- **Een demo-app** met neppe data in een Bitmetric-eigen Qlik-tenant, met de spaces voor dev, QA en prd (of
  minimaal dev en QA). Geen klantdata, geen klantnamen.
- **Een repo per platform**, beide met neppe inhoud:
  - GitHub: een **publieke** repo in een org waar jij beheerder bent (de sandbox-org of een eigen demo-org).
    Op GitHub Free heeft een private repo geen branch protection, dus daar zou de pilot `strict` en de gepinde
    check niet testen.
  - GitLab: een privé-project (protection werkt op Free; approvals niet).
- **De organisatie-instelling** "Allow GitHub Actions to create and approve pull requests" aan voor de GitHub-org.
- **De plugin**: `/plugin install qlik-git-workflow@bitmetric-plugins` bij A en B.
- **Een tweede GitLab-gebruiker met de rol Developer** voor Q6 (alleen als je dat wilt meten).

## Voorbereiding

1. **Automation-versie.** De callers verwijzen naar `AUTOMATION_REF`. Gebruik tot het mergen de branch
   `feature/qlik-process-v4` (de repo is publiek, dus dat werkt cross-org). Zet dit niet op `main`.
   **GitLab heeft een eigen kopie van de automation-repo nodig.** De GitLab-template (`include`) en de jobs halen de
   scripts uit een GitLab-project, niet uit GitHub. Zet die kopie in **je eigen groep**, naast de projecten die het
   proces gaan gebruiken, en geef bij de onboarding `AUTOMATION_PROJECT_PATH` op (verplicht op GitLab; de onboarding
   weigert zonder). Een privé-kopie is de normale keuze: zet dan op de groep de gemaskeerde variabele
   `AUTOMATION_TOKEN` (deploy token met alleen `read_repository` op dat project). Is de kopie publiek, dan kan
   `AUTOMATION_TOKEN` weg en kloont de job zonder authenticatie.

   Werk je voor meerdere klanten op GitLab, geef elke groep dan een **eigen kopie**: dan hangt de CI van de ene
   klant niet aan de groep van de andere. Updates duw je per groep door (`git push` van de automation-branch).
2. **Repo's aanmaken** met `%gitoqlok_repo%` in de beschrijving, en op GitHub een eerste commit zodat `main` bestaat
   (bijvoorbeeld een README).
3. **Onboarding draaien** vanaf een eigen machine, voor die ene repo (geen scan van de hele org):

   ```bash
   # GitHub (token met repo-, workflow- en administration-rechten op de demo-org)
   AUTOMATION_REF=feature/qlik-process-v4 AUTOMATION_ORG=bitmetric-bv TARGET_ORGS=<demo-org> \
     GH_TOKEN=<token> python scripts/onboard.py --platform github --repo <demo-org>/<repo>

   # GitLab (token met api-rechten); AUTOMATION_PROJECT_PATH = het project met deze automation-repo
   AUTOMATION_REF=feature/qlik-process-v4 AUTOMATION_PROJECT_PATH=<groep>/qlik-git-automation \
     GITLAB_API_TOKEN=<token> GROUP_ID=<groep> python scripts/onboard.py --platform gitlab --repo <groep>/<project>
   ```

   Zet tokens niet in een commando dat je deelt of bewaart. Draai daarna `--check`: het moet schoon zijn
   (waarschuwingen over niet af te dwingen instellingen zijn alleen toegestaan als je dat bewust accepteert).
4. **Controleer de uitkomst** in de repo: de beheerde bestanden, `dev`, tag `v0.0.0`, de beschermde branches en op
   GitLab de groepsvariabele `QLIK_BOT_TOKEN`.
5. **Gitoqlok koppelen:** de release-app aan `main`, de integratie-app aan `dev`, en voor A en B een werkkopie
   (*Duplicate App*) aan een eigen `feature/<naam>`-branch. Zet *Sort elements on sheet* aan en test daarna Q1 met
   *Do not commit full loadScript.qvs* aan en uit.
6. **Plugin controleren:** open in de repo Claude Code en vraag om een PR; de skill moet de repo herkennen aan
   `.qlik-process.json`.

## Scenario's

Voer ze in volgorde uit. Na elke stap: controleer de invarianten (zie onder) en noteer het resultaat in de tabel.

| # | Scenario | Verwacht |
|---|---|---|
| P1 | A wijzigt de sectie Main en voegt een measure toe; B voegt een sheet toe en wijzigt een andere sectie. Beide maken een PR/MR naar `dev` en mergen kort na elkaar. | Een pending-blok in `CHANGELOG.md`, beide wijzigingen erin, geen dubbele regels, een release-PR/MR met de juiste titel. |
| P2 | A en B wijzigen dezelfde laadscriptsectie. | Regelconflict in de PR/MR; oplossen met Claude of in de UI; na *Update* laadt de app. |
| P3 | A en B wijzigen dezelfde sheet. | Conflict in de sheet-JSON. Volg de werkwijze (een kant kiezen); noteer **Q2**. |
| P4 | B commit vanuit een app die niet is bijgewerkt met `dev`. | De PR-analyse van Claude meldt verwijderde objecten (**Q5**): werd het gezien? Zo niet, noteer wat de reviewer zag. |
| P5 | Update van de integratie-app na elke merge naar `dev`; test samen. | App klopt met `dev`. |
| P6 | Merge de release-PR/MR terwijl er tegelijk een nieuwe commit op `dev` landt. | De sync maakt een merge-commit, `dev` wordt opnieuw gestempeld, geen dubbele regels. |
| P7 | Update de release-app naar de korte SHA uit de release-notes, publiceer naar QA, registreer. | Deployment `qa` op de tagcommit; het Changelog-tabblad in de app is gelijk aan de tag en `CHANGELOG.md`. Noteer **Q1** en **Q8**. |
| P8 | Hotfix zonder pending werk op `dev`. | Eigen versie (+1), alleen de hotfixregels, geen `dev`-wijzigingen. Noteer **Q3**. |
| P9 | Hotfix terwijl er pending werk op `dev` staat, met een conflict in dezelfde sectie. | Tag op `main`, `dev` houdt zijn pending werk, de sync-PR/MR staat klaar en de oplossing werkt. |
| P10 | Een verouderde release-PR/MR na de hotfix proberen te mergen. | Niet te mergen (GitHub: out of date; GitLab: `Draft: [hold]`) tot de sync klaar is. |
| P11 | De beschrijving van een hotfix-PR/MR wijzigen na de stempel. | Nieuwe tekst in de changelog, geen oude of dubbele regels. Op GitLab: pipeline op de branch starten. |
| P12 | Een mislukte QA-publicatie registreren, daarna slagen en terugrollen. | De QA-stand blijft de vorige tot `success`; terugrollen vraagt `allow_older`. |
| P13 | De 13 testcases van de plugin (`testcases.md` in de plugin). | Zie daar; noteer afwijkingen. |
| P14 | GitLab met een tweede gebruiker met de rol Developer: een `hotfix/*`-branch aanmaken en een retry van de release-job door die gebruiker. | **Q6**: wat lukt en wat niet. |
| P15 | Een tweede mens keurt een release-PR goed met en zonder CODEOWNERS (GitHub). | **Q7**. |
| P16 | App-omschrijving: na een Gitoqlok-commit op een feature-branch, na de merge naar `dev`, na een release en na een hotfix. Doe steeds een *Update*. | Feature-app: `vX.Y.Z \| feature/<naam>`; integratie-, release- en hotfix-app: alleen de versie. De app-naam verandert niet. |

## Invarianten na elke stap

Draai in een clone (`git fetch --tags origin`):

```bash
git merge-base --is-ancestor origin/main origin/dev && echo "I1 ok"          # main zit in dev
git rev-list --parents -n 1 origin/main                                       # I2: twee ouders op de release-merge
git diff --quiet origin/main^2 origin/main && echo "I2 boom gelijk"
git log -1 --format=%s origin/main                                            # I3: bovenste CHANGELOG-entry gelijk aan de tag
git tag --list 'v*' --sort=-version:refname | head -1
```

Of laat de CI het doen: een rode release-job of een rode stempelcheck betekent dat een invariant niet klopt.

## Wat vastleggen

Per scenario: datum, wie, platform, uitkomst (klopt / klopt niet / anders dan verwacht), en bij afwijking wat je
zag (screenshot of logregel, zonder tokens). Beantwoorde vragen Q1 tot en met Q8 gaan naar de docs of een ADR.
Een afwijking is een bevinding, geen mislukking: noteer wat het proces of de docs moeten veranderen.

## Wanneer is de pilot geslaagd?

- P1 t/m P12 voldoen aan het verwachte resultaat of de afwijking is verwerkt in de code of de docs.
- Q1 t/m Q5 zijn beantwoord en vastgelegd; Q6 en Q7 zijn beantwoord of bewust uitgesteld.
- Een collega die niet aan de bouw heeft meegewerkt heeft de plugin-testcases (P13) doorlopen.
- Geen enkele invariant is onbedoeld geschonden.

Pas dan: PR #9 mergen, de beschermde `v1`-branch aanmaken (alleen fast-forward naar een vrijgegeven tag), de callers
op `v1` zetten en de pluginversie naar `1.0.0`.

## Opruimen of terugdraaien

De demo-repo's bevatten alleen neppe inhoud en mogen daarna weg. Het proces zet niets buiten de repo, behalve op
GitLab geen projecttoken meer: `QLIK_BOT_TOKEN` staat op de groep en bedient alle repo's. Wil je het proces
in één repo uitzetten, verwijder dan de beheerde bestanden uit `.qlik-process.json`; de groepsvariabele laat
je staan zolang andere repo's het proces nog gebruiken.
