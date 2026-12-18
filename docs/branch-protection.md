# Branchmodel en beveiliging

De onboarding zet alles hieronder zelf en controleert het dagelijks (drift). Dit document legt uit wat er
staat, waarom, en waar de grenzen liggen.

## Branches

| Branch | Doel | Wie schrijft |
|---|---|---|
| `main` | releases | alleen via een release-PR/MR (`dev → main`) of een hotfix-PR/MR; nooit rechtstreeks |
| `dev` | integratie | feature-PR/MR's met een merge-commit; de CI (stempel, sync) |
| `feature/*` | losse wijzigingen | de ontwikkelaar, via Gitoqlok |
| `hotfix/*` | spoedfix vanaf de laatste release-tag | de ontwikkelaar; de CI stempelt de changelog |

Alle merges zijn merge-commits. Squash en rebase staan uit, `required_linear_history` staat uit (die
verbiedt merge-commits). De CI pusht nooit naar `main`.

## GitHub

Wat de onboarding instelt (classic branch protection):

| Onderdeel | Instelling |
|---|---|
| Repo | alleen merge-commits (`PR_TITLE` en `PR_BODY`), squash en rebase uit, bronbranch blijft bestaan |
| `main` | PR verplicht met 1 goedkeuring; verouderde goedkeuringen vervallen; "up to date" verplicht (`strict`); check `qlik-stamp` gepind op de GitHub Actions-App; admins niet uitgezonderd; geen force-push; niet verwijderbaar |
| `dev` | niet verwijderbaar, geen force-push, geen PR-verplichting (de CI schrijft er rechtstreeks naar); "up to date" verplicht (`strict`, zonder gepinde check) |
| Tags `v*` | ruleset `qlik-release-tags`: aanpassen en verwijderen verboden (aanmaken niet) |
| Actions | mogen PR's aanmaken (de stempel maakt de release-PR) |

**De check.** De stempel zet met `GITHUB_TOKEN` een commit-status `qlik-stamp` op de head van de
release-PR (`success` of `failure`). Gemeten: een status van `GITHUB_TOKEN` is toegekend aan de Actions-App
(id 15368) en voldoet aan een check die op die App is gepind; dezelfde context met een personal access
token voldoet niet. Een check-run (via `workflow_dispatch` of de REST API) voldoet nooit aan een verplichte
check, daarom is het een commit-status.

**Verouderde release-PR (I5).** Met `strict` wordt een release-PR direct "out of date" zodra `main`
verandert (bijvoorbeeld door een hotfix). Hij is pas weer te mergen nadat de sync `main` in `dev` heeft
gezet en de stempel een nieuwe groene status op de nieuwe head heeft gezet. Gemeten: binnen ongeveer 12
seconden na de hotfix-merge.

**Wat dit niet bewijst.** Een schrijver met een eigen workflow kan dezelfde status als `github-actions[bot]`
zetten, en een goedkeuring door `github-actions[bot]` telt mee voor een verplichte review (gemeten, zie
[onboarding.md](onboarding.md)). De check en de goedkeuring zijn daarmee een procesafspraak met technische
ondersteuning, geen beveiligingsgrens tegen iemand met schrijfrechten. Wie dat wél wil afdwingen, heeft een
GitHub App voor PR-aanmaak nodig met de sleutel als environment-secret, en een PR-verplichting op `dev`.
Een CODEOWNERS-regel op `.github/workflows/**` is een mogelijke versterking, maar is niet bewezen.

**Abonnement.** Op GitHub Free hebben private repo's geen branch protection en geen rulesets. De
onboarding meldt dat als "niet af te dwingen".

**Geclaimde tags.** Een tag aanmaken is op GitHub niet te beperken zonder een App. Iemand met
schrijfrechten kan dus een versienummer claimen; de release-job faalt dan rood op een bestaande tag
(nooit overschrijven) en een beheerder verwijdert de claim. Automatische detectie van geclaimde tags in de
scan is nog niet gebouwd.

## GitLab

| Onderdeel | Instelling |
|---|---|
| Merge | methode *merge commit*; squash `never`; template `%{title}\n\n%{description}` (de beschrijving staat zo in de commit); bronbranch blijft bestaan; "Pipelines must succeed" aan |
| `main` | push: niemand; merge: Maintainers |
| `dev` | push en merge: Developers en Maintainers; geen force-push; actualiteit via de job `qlik_uptodate` (GitLab kent `strict` niet) |
| `hotfix/*` | wildcard: push en merge Developers en Maintainers; een nieuwe `hotfix/x` is direct beschermd |
| Tags `v*` | aanmaken: Maintainers |
| Pipelines | `protect_merge_request_pipelines=false`; `ci_default_git_depth=0`; resource group `qlik-writer` (`oldest_first`) |
| Token | group access token `qlik-bot` (Developer) als beschermde **groeps**variabele `QLIK_BOT_TOKEN` |

**Waarom `protect_merge_request_pipelines=false`.** De standaard is `true`: dan krijgt een
MR-pipeline van `dev` of `hotfix/*` naar `main` de beschermde variabelen, dus het bot-token. De stempel
draait daarom als branch-pipeline en de MR-pipeline (`qlik_mergecheck`) is read-only zonder token.

**Welke pipeline krijgt het token.** Gemeten: branch-pipelines op `main`, `dev` en `hotfix/*` ja;
`feature/*` en alle MR-pipelines nee (met de instelling uit). Een Developer die naar `dev` of `hotfix/*`
mag pushen kan het token via `.gitlab-ci.yml` lezen; de rol Developer begrenst wat dat oplevert.

**Verouderde release-MR (I5).** Voor de methode *merge commit* blokkeert GitLab een achterlopende bronbranch
niet. Daarom zet `qlik_hold` bij elke push naar `main` de titel van een open release- of hotfix-MR op
`Draft: [hold] …` als die MR de actuele `main` niet bevat. Een Draft-MR kan niet worden gemerged. De stempel
haalt de prefix er weer af zodra de MR de actuele `main` bevat en de check groen is. Een Draft die een mens
zelf zette blijft staan.

**Pipelines must succeed.** Die instelling telt een MR zonder pipeline als niet geslaagd. Daarom draait op
elke MR naar `dev` de job `qlik_mr_lint`, die alleen waarschuwt en nooit faalt.

**Actualiteit van een feature-branch.** Een commit uit Gitoqlok schrijft de volledige staat van de app. Werk je
verder in een app die het werk van een collega niet kent, dan verwijdert jouw commit dat werk op jouw branch —
zonder conflict, want Git ziet een geldige verwijdering. Daarom moet een feature-PR/MR de huidige `dev` bevatten:
op GitHub met `strict` in de branch protection, op GitLab met de job `qlik_uptodate`, die faalt en in het log
zet hoe je het oplost (`dev` mergen, Gitoqlok **Update**, opnieuw committen). Beide blokkeren de merge.

Wat dit **niet** vangt: merg je `dev` wel in je branch maar doe je in Qlik geen Update, dan is de branch bij en
gaat de controle groen terwijl de volgende commit het werk alsnog wist. Of daar een extra controle op verwijderde
objecten voor nodig is, moet scenario P4 van de pilot uitwijzen.

**Goedkeuringen.** Op GitLab Free zijn goedkeuringen niet afdwingbaar. De controle bestaat dan uit de
rolgrens (alleen Maintainers mergen naar `main`), de verplichte pipeline en de hold: geen vier-ogen-controle.
Bij Premium en hoger zet je zelf (de onboarding doet dit niet): "Prevent approval by merge request creator"
aan, "Remove all approvals when commits are added to the source branch" aan, en "Prevent approvals by users
who add commits" uit voor `main` (de release-MR bevat de commits van het hele team).

**Tags.** Een beschermde tag kan alleen door Maintainers worden aangemaakt of verwijderd. De release-job maakt
tag en release in één keer met de Releases API en de `CI_JOB_TOKEN` (de Tags API is voor dat token dicht); de
rechten zijn die van de gebruiker die de pipeline startte.

## Wat Claude mag

Claude werkt met de eigen `gh`/`glab`-login van de ontwikkelaar; er is geen apart botaccount. De onboarding
zet in `.claude/settings.json` de plugin en deze permissieregels (patronen, dus geen beveiligingsgrens):

- **`deny`:** `gh pr merge`, `glab mr merge`, force-push, `git tag`, `gh release create`,
  `glab release create` en `gh api`/`glab api` met `-X PUT`, `-X PATCH` of `-X DELETE`.
- **`ask`:** `git push`.
- **Alles anders** valt onder de gewone toestemmingsvragen van Claude Code. De skill `qlik-git-workflow` (nog te
  bouwen) legt daarnaast vast dat Claude nooit naar `main` of `dev` pusht en geen branches verwijdert.

De harde afdwinging blijft server-side: Claude mag niet meer dan de gebruiker zelf.

## Drift

De dagelijkse scan vergelijkt elke repo met bovenstaande tabellen en werkt per repo één issue bij met de
afwijkingen. Waarschuwingen ("niet af te dwingen", een token dat bijna verloopt) tellen niet als afwijking.
