# Onboarding: een Qlik-repo aansluiten zonder handwerk

Doel: een nieuwe Gitoqlok-repo werkt zonder bestanden te kopiëren en zonder per-repo secrets. Je richt
één keer per organisatie (GitHub) of groep (GitLab) de toegang in. Daarna zet je `%gitoqlok_repo%` in de
beschrijving van een repo en draai je de onboarding voor die repo.

## Wat de onboarding doet

`scripts/onboard.py` loopt alle repo's met de marker `%gitoqlok_repo%` af en brengt ze in lijn met het
proces. Elke stap controleert eerst of het doel al bereikt is, dus herhalen is veilig.

| Onderdeel | Wat er gebeurt |
|---|---|
| Beheerde bestanden | callers (GitHub: vijf workflows, GitLab: `.gitlab-ci.yml` met een include), PR/MR-template, `.qlik-process.json` (manifest met een hash per bestand) |
| Eenmalig, nooit overschreven | `qlik-release.yml` (hierin staat welke branch de hoofdbranch is) |
| Standaardbranch | `dev`: een nieuwe MR/PR richt zich daarop, niet op de beschermde hoofdbranch |
| Opgeruimd | `CLAUDE.md`, `.claude/qlik-conventions.md`, `.claude/settings.json` van het oude proces: verwijderd als ze onveranderd zijn, anders een melding |
| `dev`-branch | aangemaakt vanaf `main` als hij ontbreekt; staat `main` niet in `dev`, dan komt er een afwijking in plaats van een gok |
| Baseline-tag | `v0.0.0` op de tip van `main` als er nog geen `v*`-tag is, of de versie uit `--start-version` |
| Merge-instellingen | alleen merge-commits met PR/MR-titel en -beschrijving; squash en rebase uit |
| Bescherming | zie [branch-protection.md](branch-protection.md) |
| GitLab-token | group access token (rol Developer) als beschermde, gemaskeerde **groeps**variabele `QLIK_BOT_TOKEN` |
| Drift | één issue per repo met de afwijkingen; het issue wordt bijgewerkt of gesloten |

Updates van het proces gaan naar `dev` met een commit `chore(qlik-process):`, niet naar het beschermde
`main`. Alleen de eerste keer (bij een repo zonder de beheerde bestanden) schrijft de onboarding naar de
standaardbranch.

**Lokaal gewijzigd beheerd bestand.** Een bestand waarvan de hash afwijkt van het manifest wordt niet
overschreven, maar gemeld. Herstel door het bestand te verwijderen (dan komt het terug) of met
`python scripts/onboard.py --platform <p> --repo <r> --force <pad>`.

## Waar staat de automation-repo?

| Model | Wanneer | `AUTOMATION_ORG` | `TARGET_ORGS` | Zichtbaarheid |
|---|---|---|---|---|
| **A, centraal** | eigen orgs binnen één GitHub Enterprise | `bitmetric-bv` | `orgA,orgB,…` | public, of private met Enterprise-sharing aan |
| **B, per org** | losstaande (klant-)orgs | die org zelf | die org zelf | private mag |

Een private reusable workflow in org A kan niet cross-org worden aangeroepen vanuit org B, tenzij beide in
dezelfde Enterprise zitten met workflow-sharing aan. Model B omzeilt dit met een kopie van de
automation-repo per org (fork met "Sync fork", of een workflow die bij een release naar de kopieën pusht).
De callers in de Qlik-repo's verwijzen naar de kopie in hún org, dus een update bereikt ze zodra de kopie
is bijgewerkt.

De callers verwijzen naar `AUTOMATION_REF` (standaard `main`). Een beschermde `v1`-branch voor meebewegende
major-versies is nog niet ingericht; tot die er is gaan wijzigingen op `main` direct naar alle repo's.

## Eenmalig op GitHub

Op de **automation-repo**, onder *Settings → Secrets and variables → Actions*:

| Soort | Naam | Waarde |
|---|---|---|
| Secret | `AUTOMATION_PAT` | token dat in elke doelorg repo-instellingen, branch protection, rulesets, bestanden en issues mag schrijven (de onboarding is de enige die dit gebruikt; de Qlik-repo's zelf gebruiken `GITHUB_TOKEN`) |
| Variable | `TARGET_ORGS` | komma-gescheiden orgs om te scannen (leeg = eigen org) |
| Variable | `AUTOMATION_ORG` | alleen model A: waar de automation-repo staat |
| Variable | `AUTOMATION_REF` | optioneel; standaard `main` |

Per **doelorg** (*Settings → Actions → General → Workflow permissions*): zet
**"Allow GitHub Actions to create and approve pull requests"** aan. Zonder dat kan de stempel de
release-PR niet aanmaken (HTTP 403, de foutmelding noemt deze instelling). GitHub heeft één vinkje voor
aanmaken én goedkeuren: een goedkeuring door `github-actions[bot]` telt dus mee voor een verplichte
review. De menselijke goedkeuring is daarom een procesafspraak, geen beveiligingsgrens (zie
[branch-protection.md](branch-protection.md)).

De scan ([`scheduled-init.yml`](../.github/workflows/scheduled-init.yml)) draait nooit vanzelf. Handmatig
starten: *Actions → Repo Onboarding (scan) → Run workflow*, eventueel met `check` aan (niets schrijven).
**Let op:** zonder `check` past hij álle gemarkeerde repo's in `TARGET_ORGS` aan. Eén repo direct onboarden
kan met een `repository_dispatch` naar [`init-new-repo.yml`](../.github/workflows/init-new-repo.yml).

## Eenmalig op GitLab

Alleen als je de hele groep automatisch wilt onboarden: maak in het **automation-project** een
pipeline-schedule (*Build → Pipeline schedules*) met de variabele `GROUP_ID` (groepspad of -id). Zonder schedule
draait er geen scan; onboard dan per project met `--repo`. Zet in dat project (niet in de groep):

| Variabele | Waarde |
|---|---|
| `GITLAB_API_TOKEN` | onboarding-token (rol Maintainer, scope `api`), beschermd en alleen beschikbaar voor schedule-pipelines op `main` |

De onboarding vraagt op GitLab om `AUTOMATION_PROJECT_PATH`: het pad van het project met deze automation-repo.
De jobs klonen dat project en de caller includet hetzelfde pad, dus de twee kunnen niet uit elkaar lopen.

Is het automation-project **privé**, zet dan op de **groep** van de Qlik-projecten de gemaskeerde variabele
`AUTOMATION_TOKEN`: een deploy token of project access token met alleen `read_repository` op het
automation-project. De jobs klonen de automation-repo daarmee; zonder die variabele klonen ze zonder
authenticatie, wat alleen werkt bij een publiek automation-project. Lees-rechten volstaan: geef er geen
schrijfscopes aan.

Een bestaande **groepsvariabele** `GITLAB_API_TOKEN` is een afwijking: die staat in elk project en geeft
elke ontwikkelaar met pipeline-rechten een brede token. De onboarding meldt hem; verwijder hem en trek de
oude token in.

Per groep maakt de onboarding één group access token `qlik-bot` (rol Developer, scopes `api` en
`write_repository`, 12 maanden) en zet hem als beschermde, gemaskeerde **groepsvariabele**
`QLIK_BOT_TOKEN`. Dat token is nodig voor het aanmaken van de release-MR en voor pushes die een pipeline
starten. De rol Developer is bewust het maximum: een Developer die naar `dev` of `hotfix/*` mag pushen
kan het token via `.gitlab-ci.yml` toch lezen.

**Waarom een groepstoken en geen token per project.** De `include: project:` in de caller wordt opgelost
met de rechten van de gebruiker die de pipeline start, niet met de job-token. De bot van een project
access token is alleen lid van zijn eigen project ("cannot be added directly to any other groups or
projects") en kan de automation-repo dus niet lezen. Elke pipeline die de bot zelf start — de stempel op
`dev`, de release-MR, de sync na een release — faalt dan al vóór de eerste job met *Project … not found
or access denied*. De bot van een groepstoken is lid van de groep en leest de automation-kopie in die
groep wel. De automation-kopie moet daarom in dezelfde groep staan als de Qlik-repo's.

Stond er van een eerdere onboarding nog een `QLIK_BOT_TOKEN` als **project**variabele, dan ruimt de
onboarding die op: een projectvariabele wint van de groepsvariabele, en het bijbehorende `qlik-bot`-token
van het project wordt ingetrokken.

**Welke identiteit kan wat.** De keuze wordt beperkt door het abonnement:

| Identiteit | Abonnement | Leest de automation-repo (`include`) | Pusht + MR-acties |
|---|---|---|---|
| project access token | Premium/Ultimate (tijdens een trial: maximaal één) | nee | ja |
| group access token | Premium/Ultimate, **niet tijdens een trial** | ja | ja |
| personal access token van een servicegebruiker in de groep | elk abonnement, ook Free | ja | ja |

Een personal access token van een servicegebruiker werkt dus altijd en is de terugval wanneer een
groepstoken niet kan. Geef die gebruiker de rol Developer op de groep; dan leest hij de automation-kopie
en mag hij naar `dev` en `hotfix/*` pushen, maar niet naar `main`.

Lukt het aanmaken niet (sommige abonnementen staan group access tokens niet toe, het antwoord is dan 400,
401, 403 of 404; tijdens een trial kan het nooit, en in een persoonlijke namespace bestaan ze niet), dan meldt de onboarding dat en is de terugval
een **servicegebruiker** met een personal access token (rol Developer op de groep, en leesrechten op de
automation-repo), door een beheerder als `QLIK_BOT_TOKEN` gezet. Het token verloopt na 12 maanden; de
onboarding waarschuwt daarvoor maar roteert niet zelf.

## Beginnen bij de versie die de app al heeft

Staat de Qlik-app al op bijvoorbeeld 3.2.1, dan is `v0.0.0` als startpunt verwarrend: de eerstvolgende release
zou `v0.0.1` worden terwijl de app 3.2.2 hoort te worden. Geef daarom de beginversie mee:

```bash
python scripts/onboard.py --platform gitlab --repo <groep>/<project> --start-version v3.2.1
```

- Alleen samen met `--repo`: één versie slaat nergens op bij een scan over meerdere repo's.
- Alleen als de repo nog **geen** `v*`-tag heeft. Heeft hij die wel, dan blijft die leidend en meldt de
  onboarding dat de opgegeven startversie is genegeerd.
- Het formaat is `vX.Y.Z`; de `v` mag je weglaten. Een Qlik-appversie als `2024.3` of `1.2` past niet in het
  schema van [ADR-0006](adr/0006-versienummers-rolling-digit.md) — kies dan zelf het dichtstbijzijnde drietal.
- De eerstvolgende release telt één op vanaf deze tag: `v3.2.1` wordt `v3.2.2`.

## Per nieuwe repo

1. Maak de repo of het project aan.
2. Zet `%gitoqlok_repo%` in de beschrijving.
3. Draai de onboarding voor die ene repo
   (`python scripts/onboard.py --platform github --repo org/repo`). Daarna staat alles klaar.

Of laat een webhook op "repository
created" een `repository_dispatch` sturen.

**Al ge-onboarde GitHub-repo's** krijgen de workflow voor de app-omschrijving op `feature/*` pas als je ze opnieuw
onboardt met `--repo`. Op GitLab komt de job vanzelf mee via de include.

## Afwijken van de defaults

Pas `qlik-release.yml` in de repo aan (alleen wat afwijkt). Alle sleutels met uitleg:
[`qlik-release.example.yml`](../qlik-release.example.yml).

## Wat de onboarding niet kan afdwingen

- **GitHub Free, private repo's:** geen branch protection en geen rulesets. De onboarding meldt dit als
  waarschuwing ("niet af te dwingen"); het proces blijft een afspraak.
- **GitLab Free:** geen verplichte goedkeuringen. De rolgrens (alleen Maintainers mergen naar `main`), de
  verplichte pipeline en de hold vormen samen de controle. Dit is geen vier-ogen-controle.
- **Per klant:** het abonnement bepaalt wat er kan. Leg dat vast per klant voordat je uitrolt.
