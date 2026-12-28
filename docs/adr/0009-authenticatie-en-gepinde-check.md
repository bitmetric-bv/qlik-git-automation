# ADR-0009: Authenticatie per platform en de gepinde check

- Status: geaccepteerd
- Datum: 2026-12-02

## Context

De CI moet naar `dev` en `hotfix/*` pushen, PR/MR's bijwerken en tags maken, met zo weinig rechten als kan.
GitHub en GitLab geven daarvoor verschillende tokens, en de verplichte check mag niet door een gebruiker na te
maken zijn. Alle punten hieronder zijn in een sandbox gemeten, tenzij anders vermeld.

## Besluit

**GitHub.** De Qlik-repo's gebruiken `GITHUB_TOKEN`; de callers geven expliciet `permissions:`
(`contents`, `pull-requests`, `statuses` write), anders start de run niet (`startup_failure`).
- Pushes met `GITHUB_TOKEN` starten geen workflows (gewenste lusbeveiliging).
- De check is een **commit-status** `qlik-stamp`, gezet door de stempeljob. De status is toegekend aan de
  Actions-App (id 15368) en voldoet aan een check die op die App is gepind; een status van een personal
  access token voldoet niet. Een check-run voldoet nooit aan een verplichte check.
- De org-instelling "Allow GitHub Actions to create and approve pull requests" moet aan staan. Dat laat ook
  goedkeuringen door de bot meetellen; de menselijke goedkeuring is daarom een procesafspraak. Een GitHub App
  is alleen nodig als een klant dat niet accepteert.
- Restrisico: een schrijver met een eigen workflow kan dezelfde status zetten. De release-guard (I2, I3)
  rekent daarom na met de scripts van `AUTOMATION_REF`, niet met scripts uit de repo.

**GitLab.**
- `CI_JOB_TOKEN` voor lezen, de Releases API (maakt tag en release), deployments en pushen naar beschermde
  branches (met `ci_push_repository_for_job_token_allowed`). Het kan geen MR aanmaken en een push ermee
  start geen pipeline, waardoor een MR zonder bruikbare check blijft staan.
- Voor MR-acties en pushes die een pipeline starten: één **group access token per groep** (rol
  Developer, scopes `api` en `write_repository`, 12 maanden) als beschermde, gemaskeerde *groeps*variabele
  `QLIK_BOT_TOKEN`. Niet een token per project: `include: project:` wordt opgelost met de rechten van wie de
  pipeline start, en een projectbot is alleen lid van zijn eigen project — die kan de automation-repo niet
  lezen, waardoor elke door de bot gestarte pipeline vóór de eerste job faalt (gemeten op
  `NL_Victor_Revenue-Master`, 16-12-2026). Valt het aanmaken af (tier, persoonlijke namespace), dan een
  servicegebruiker met een personal access token. Het onboarding-token (Maintainer) staat alleen in het automation-project en is alleen beschikbaar
  voor schedule-pipelines op `main`.
- De stempel draait als branch-pipeline, nooit als MR-pipeline; `protect_merge_request_pipelines` staat uit,
  zodat MR-pipelines het token niet krijgen.

**Tags.** GitLab: beschermde tag `v*` voor Maintainers. GitHub: ruleset tegen aanpassen en verwijderen;
aanmaken is zonder App niet te beperken, dus een geclaimd versienummer wordt als rode release gedetecteerd.

## Gevolgen

- Geen long-lived token in de Qlik-repo's op GitHub; op GitLab één token per project met rol Developer.
- Tokenrotatie op GitLab is handmatig; de onboarding waarschuwt alleen.
- De beveiligingsgrens is de menselijke review plus server-side protection, niet de check alleen.
- Gemeten met een echt project access token (rol Developer) in een sandbox: een push van het bot-token naar de
  beschermde `dev` en naar `hotfix/*` start een pipeline op de stempelcommit, de release-MR blijft daardoor
  mergeable (met alleen de job-token werd hij `ci_must_pass`), en de hold zet en verwijdert de `Draft`-prefix.
- Nog niet gemeten: de rol Developer van een echte gebruiker voor het aanmaken van `hotfix/*`-branches en voor
  de Releases API (de sandbox heeft één gebruiker).
