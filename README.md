# Qlik Git Automation

Versienummers, changelog en releases voor **Gitoqlok**-beheerde Qlik Sense-apps, identiek op
**GitHub** en **GitLab**.

Gitoqlok (de Motio-extensie) commit vanuit de Qlik-UI het laadscript en de app-objecten naar Git.
Deze automatisering bouwt daarop voort: ze houdt `CHANGELOG.md` en het Changelog-tabblad in het
laadscript bij, maakt een release-PR/MR van `dev` naar `main` en maakt bij het mergen daarvan de tag en
de release. De CI is deterministisch en gebruikt geen externe AI. Claude schrijft de PR/MR-tekst lokaal
(plugin `qlik-git-workflow`); de CI leest die tekst alleen uit.

> **Write-back grens:** de CI raakt alleen bestanden in Git aan. De app bijwerken doe je via Gitoqlok in
> de browser, nooit vanuit CI. Zie [ADR-0001](docs/adr/0001-gitoqlok-writeback-boundary.md).

## Inhoud

- [Hoe het werkt](#hoe-het-werkt)
- [Versienummers](#versienummers)
- [Een repo aansluiten](#een-repo-aansluiten)
- [Configuratie](#configuratie)
- [Wat de CI zelf bewaakt](#wat-de-ci-zelf-bewaakt)
- [Architectuur](#architectuur)
- [Tests](#tests)
- [Documentatie](#documentatie)
- [FAQ](#faq)

## Hoe het werkt

```
feature/*  --PR/MR-->  dev  --release-PR/MR-->  main   (merge = release, tag vX.Y.Z)
hotfix/*   ------------PR/MR----------------->  main
```

1. **Feature naar `dev`.** Een ontwikkelaar maakt een PR/MR met een sectie `## Changelog` (één regel per
   wijziging als `type: omschrijving`). Merge altijd met een merge-commit.
2. **Stempel op `dev`.** Na elke push naar `dev` herberekent de CI het *pending*-blok in `CHANGELOG.md` en
   het Changelog-tabblad, commit dat alleen als er iets verandert en werkt de release-PR/MR `dev → main` bij.
   GitHub krijgt daarbij een commit-status `qlik-stamp`; op GitLab is de pipeline de check.
3. **Release.** Een mens keurt de release-PR/MR goed en merget met een merge-commit. Dat is de release. De
   release-job controleert de merge (guard), maakt de tag en de release, voegt `main` weer samen in `dev` en
   stempelt `dev` opnieuw.
4. **Hotfix.** Een `hotfix/<naam>`-branch vanaf de laatste release-tag met een eigen PR/MR naar `main`. De
   stempel schrijft alleen de hotfix-regels; na de release komt de hotfix vanzelf terug in `dev`.
5. **QA-publicatie.** In Qlik publiceren naar QA is handmatig. Daarna registreert de workflow/job *Qlik QA
   gepubliceerd* dat de tag op QA staat (deployment `qa`).

6. **App-omschrijving.** De CI zet de versie in `description` van `objects/properties.json`, op een
   `feature/*`-branch met de branchnaam erbij (`v1.2.3 | feature/omzet-regio`). In Qlik zie je dat na een
   Gitoqlok-*Update*. Zie [ADR-0010](docs/adr/0010-app-omschrijving.md).

CI schrijft nooit naar `main`; alleen naar `dev`, `hotfix/*` en `feature/*`, en het maakt tags. Squash en rebase staan
uit: elke merge is een merge-commit, zodat de PR/MR-beschrijving in de commit staat.

## Versienummers

Elke release telt het laatste segment met 1 op; elk segment rolt over bij 9
([ADR-0003](docs/adr/0003-deterministic-versioning-optional-ai.md)):

```
v0.0.1 → v0.0.2 → … → v0.0.9 → v0.1.0 → … → v0.1.9 → v0.2.0 → … → v0.9.9 → v1.0.0
```

- De basis is de hoogste `v*`-tag die vanaf de branch bereikbaar is. Zonder tag geldt de baseline `v0.0.0`
  (de onboarding zet die op `main`), dus de eerste release is `v0.0.1`.
- Het type van een regel (`feat`, `fix`, `feat!`) bepaalt de kop in de changelog (Toegevoegd, Opgelost,
  Niet-compatibel), niet het nummer. Een hotfix mag geen `feat` of breaking regel bevatten; de stempel is
  dan rood.

## Een repo aansluiten

Zet **`%gitoqlok_repo%`** in de beschrijving van de repo of het project. De dagelijkse scan
([`scheduled-init.yml`](.github/workflows/scheduled-init.yml) op GitHub, job `qlik_onboard_scan` op GitLab)
doet de rest: beheerde bestanden, `dev`-branch, baseline-tag, merge-instellingen, branch- en
tagbescherming en op GitLab het bot-token. Herhalen kan geen kwaad. Eenmalige inrichting per org of
groep: [docs/onboarding.md](docs/onboarding.md).

Handmatig, voor één repo of alleen controleren (exitcode 1 bij afwijkingen):

```bash
python scripts/onboard.py --platform github --repo org/repo --check
python scripts/onboard.py --platform gitlab --repo groep/project
python scripts/onboard.py --platform github --repo org/repo --force .github/workflows/qlik-stamp.yml
```

Een lokaal gewijzigd beheerd bestand wordt niet overschreven maar gemeld; `--force` herstelt het.

## Configuratie

Alles is optioneel. De onboarding maakt [`qlik-release.yml`](templates/qlik-release.yml) één keer aan en
overschrijft het nooit. Alle sleutels met uitleg staan in
[`qlik-release.example.yml`](qlik-release.example.yml): de branchnamen, waar het Changelog-tabblad staat
en welke Gitoqlok-housekeeping-commits nooit als inhoud tellen.

## Wat de CI zelf bewaakt

De release-job faalt (rood, geen tag) als een van deze invarianten niet klopt:

| | Invariant |
|---|---|
| I1 | `main` is een voorouder van `dev` |
| I2 | de release-merge heeft twee ouders en dezelfde boom als de goedgekeurde PR-head (geen squash, geen directe push) |
| I3 | de bovenste `CHANGELOG.md`-entry is gelijk aan de tag en het tabblad is gelijk aan de render van `CHANGELOG.md` |
| I4 | de nieuwste tag is een voorouder van `dev` |
| I5 | bij het mergen bevat de PR-head de actuele `main` (op GitHub via `strict`, op GitLab via een `Draft: [hold]`-titel) |

Elke stap van de release (guard, tag, release, sync, stempel) controleert eerst of het doel al bereikt is.
Een herstart na een crash geeft daarom hetzelfde resultaat als een ononderbroken run.

## Architectuur

```
scripts/
├── onboard.py            # zero-touch onboarding en driftcontrole
├── qlik_stamp.py         # stempel (--profile dev|hotfix|feature, --check)
├── qlik_release.py       # release-state-machine na een merge naar main
├── qlik_hold.py          # GitLab: Draft-hold op verouderde release-MR's
├── qlik_qa.py            # QA-registratie op de exacte tagcommit
└── core/
    ├── changelog.py      # regels uit de PR/MR-tekst, kopjes, pending-blok
    ├── semver.py         # rolling-digit versienummers
    ├── gitutil.py        # git-wrappers, bereik, guard
    ├── qlik_block.py     # Log & Version-blok in het tabblad
    ├── app_description.py # versie en branch in de app-omschrijving
    ├── stamp.py          # de stempelengine (profielen dev en hotfix)
    ├── release.py        # release-state-machine S1-S6
    ├── flow.py           # stempelen en controleren inclusief PR/MR en check
    ├── qa.py             # QA-registratie
    ├── onboarding.py     # platformneutrale onboarding en driftrapport
    ├── platform*.py      # adapters voor GitHub en GitLab (stempel en release)
    └── onboard_*.py      # adapters voor GitHub en GitLab (onboarding)
.github/workflows/        # herbruikbare workflows (stamp, stamp-hotfix, stamp-feature, release, qa, test) en de scan
.gitlab-ci.yml            # GitLab-template (via include) en de scan-job
templates/                # wat de onboarding in de Qlik-repo's zet (callers, templates, conventies)
docs/                     # onboarding, beveiliging, werkwijze, ADRs
```

Qlik-specifieke aannames zitten achter `core/qlik_block.py` en de config; platformverschillen achter de
adapters.

## Tests

```bash
python -m pytest tests/ -q      # draait ongeveer 7 minuten
```

De gitlogica draait tegen echte tijdelijke git-repo's (`tests/gitrepo.py`, `tests/world.py`), de adapters
tegen een nagemaakte HTTP-laag (`tests/httpfake.py`). Dezelfde suite draait als `qlik_selftest` op GitLab en
als `test.yml` op GitHub.

## Documentatie

| | |
|---|---|
| [docs/onboarding.md](docs/onboarding.md) | eenmalige inrichting en de scan |
| [docs/branch-protection.md](docs/branch-protection.md) | wat de onboarding afdwingt, per platform en abonnement |
| [docs/werkwijze-qlik.md](docs/werkwijze-qlik.md) | werkwijze voor BI-ontwikkelaars: apps, Gitoqlok, hotfix, QA |
| [docs/adr/](docs/adr/) | ontwerpbeslissingen |

## FAQ

**Heb ik AI-keys nodig?** Nee. De CI is deterministisch en gebruikt geen externe AI.

**De CI vindt mijn Changelog-tabblad niet.** Zet `load_script.path` in `qlik-release.yml`, of zorg voor een
door git gevolgd `.qvs`-bestand met een `///$tab ...Changelog`-regel.

**Mag de CI de app zelf bijwerken?** Nee. Dat doe je met een Gitoqlok-*Update*. Zie
[ADR-0001](docs/adr/0001-gitoqlok-writeback-boundary.md).

**Waarom veroorzaakt de stempel zelf geen nieuwe runs?** Pushes met `GITHUB_TOKEN` starten op GitHub geen
workflows. De stempel is bovendien idempotent: een tweede run op dezelfde invoer maakt geen commit.

**Welke commits tellen niet als inhoud?** Commits met het onderwerp `chore(release):`, `chore(sync):` of
`chore(qlik-process):` en de patronen uit `skip_release_when` (standaard de Gitoqlok-housekeeping).
