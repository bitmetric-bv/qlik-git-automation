# App-omschrijving met versie en branch: implementatieplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** De omschrijving van een Qlik-app toont de versie en, op een feature-branch, ook de branchnaam.

**Architecture:** De CI beheert `description` in `objects/properties.json`. `dev` en `hotfix/*` krijgen dit in de bestaande stempel (`stamp.compute`), `feature/*` krijgt een eigen, kleinere stap zonder changelog, check of PR/MR. Een door Gitoqlok verwijderd bestand wordt teruggezet.

**Tech Stack:** Python 3.12 (standaardbibliotheek), git, pytest, GitHub Actions, GitLab CI.

**Spec:** [docs/superpowers/specs/2026-12-28-app-omschrijving-design.md](../specs/2026-12-28-app-omschrijving-design.md)

## Global Constraints

- Formaat op een feature-branch: `v1.2.3 | feature/omzet-regio`. Op `dev` en `hotfix/*`: alleen `v1.2.4`.
- Versie op een feature-branch: hoogste `v*`-tag die in de branch zit. Zonder tag: `v0.0.0`.
- Pad: `objects/properties.json`. Alleen de waarde van `description` op het hoogste niveau verandert.
- Heeft het bestand nooit bestaan, dan doet de CI niets.
- Geen stempel op een feature-branch met een open PR/MR naar `dev`. Nooit force-pushen, nooit naar `main` pushen.
- De CI roept geen Qlik API aan (ADR-0001). Geen nieuwe dependencies.
- Codecommentaar, meldingen en docs in het Nederlands, in de stijl van de omliggende code.
- Commits lokaal op `feature/qlik-process-v4`, zonder attributieregels. Niet pushen zonder akkoord van de gebruiker.

## Review Focus

1. Een branchnaam met `"` of een accent: het bestand blijft geldige JSON en de naam blijft leesbaar (taak 1).
2. Een compact JSON-bestand, CRLF of een geneste `description`: alleen de juiste waarde verandert (taak 1).
3. Een hotfix waarvan de Gitoqlok-commit het bestand verwijderde: het bestand komt terug vóór de release (taak 2).
4. Het Changelog-tabblad met emoji en spatie in de naam (`📖 Changelog.qvs`): de sync lost het zelf op (taak 3).
5. De feature-branch is verwijderd terwijl de job wachtte: de job stopt netjes en maakt de branch niet opnieuw aan (taak 4).

## Bestanden

| Bestand | Verantwoordelijkheid |
|---|---|
| `scripts/core/app_description.py` (nieuw) | `description` lezen en vervangen, een verwijderd bestand terugvinden |
| `scripts/core/stamp.py` | de omschrijving in de stempel van `dev`/`hotfix`; `compute_feature` |
| `scripts/core/release.py` | sync-conflict dat alleen `description` raakt |
| `scripts/core/flow.py`, `scripts/qlik_stamp.py` | feature-stap en `--profile feature` |
| `.github/workflows/stamp-feature.yml`, `templates/callers/github/qlik-stamp-feature.yml` (nieuw), `.gitlab-ci.yml` | de triggers |
| `tests/test_app_description.py` (nieuw), `tests/test_ci_files.py` | tests |

---

### Task 0: Test in Qlik (door de gebruiker, vóór er code wordt geschreven)

**Files:** geen.

Gebruik een testrepo met een gekoppelde app, geen productie-app.

- [ ] **Step 1:** Koppel een kopie van de app aan een nieuwe branch `feature/test-omschrijving`.
- [ ] **Step 2:** Zet in GitLab of GitHub op die branch in `objects/properties.json` de regel `"description": "v0.0.0 | feature/test-omschrijving",` en commit. Ontbreekt het bestand, kopieer het dan eerst van `dev`.
- [ ] **Step 3:** Doe in Qlik een Gitoqlok-*Update* naar die commit, met app-objecten aangevinkt. Verwacht: de omschrijving is zichtbaar in de hub en de app-naam is niet veranderd.
- [ ] **Step 4:** Wijzig een sheet en commit met app-objecten vanuit Qlik. Verwacht: geen foutmelding; `properties.json` is op de branch verdwenen (instelling aan) of ongewijzigd qua omschrijving.
- [ ] **Step 5:** Noteer de uitkomst in de spec onder "Bevestigd en nog te testen".

**Stop** als de omschrijving in stap 3 niet verschijnt of als stap 4 een fout geeft. Overleg dan eerst.

---

### Task 1: `description` vervangen en het bestand terugvinden

**Files:**
- Create: `scripts/core/app_description.py`
- Test: `tests/test_app_description.py`

**Interfaces:**
- Consumes: `gitutil._run(args, cwd) -> str`
- Produces:
  - `PATH = "objects/properties.json"`
  - `set_description(text: str, value: str) -> str`
  - `only_description_differs(a: str, b: str) -> bool`
  - `last_known(cwd: str, ref: str = "HEAD") -> str | None`: inhoud van vlak voor de verwijdering op de first-parent-lijn van `ref`, met `\n`

- [ ] **Step 1: Schrijf de falende tests**

```python
PROPS = '{\n  "qTitle": "Demo",\n  "stream": {\n    "description": "genest"\n  },\n  "description": "v0.0.0",\n  "dynamicColor": ""\n}'

def test_alleen_de_waarde_op_het_hoogste_niveau_verandert():
    assert ad.set_description(PROPS, "v0.0.1") == PROPS.replace('"v0.0.0"', '"v0.0.1"')

def test_compacte_json_en_crlf_houden_hun_opmaak():
    assert ad.set_description('{"a":[],"description":"x"}', "v1.0.0") == '{"a":[],"description":"v1.0.0"}'
    crlf = PROPS.replace("\n", "\r\n")
    assert ad.set_description(crlf, "v0.0.1") == crlf.replace('"v0.0.0"', '"v0.0.1"')

def test_een_bijzondere_branchnaam_geeft_geldige_en_leesbare_json():
    value = 'v0.0.1 | feature/café-"x"'
    out = ad.set_description(PROPS, value)
    assert json.loads(out)["description"] == value and "café" in out

def test_een_ontbrekend_veld_wordt_toegevoegd():
    assert json.loads(ad.set_description('{"qTitle": "Demo"}', "v0.0.1")) == {"qTitle": "Demo", "description": "v0.0.1"}

def test_ongeldige_json_geeft_een_duidelijke_fout():
    with pytest.raises(RuntimeError, match="objects/properties.json"):
        ad.set_description("<<<<<<< HEAD", "v0.0.1")

def test_only_description_differs():
    assert ad.only_description_differs(PROPS, ad.set_description(PROPS, "v9.9.9"))
    assert not ad.only_description_differs(PROPS, PROPS.replace("Demo", "Anders"))
    assert not ad.only_description_differs(PROPS, "")
```

Voeg met `gitrepo.Repo` ook toe: `test_last_known_vindt_het_bestand_terug_na_een_merge_die_het_verwijderde` (bestand op `dev`, verwijderd op een feature-branch, `dev` krijgt eerst een andere commit, daarna een merge-commit; `last_known(repo.path) == PROPS`) en `test_last_known_is_none_als_het_nooit_bestond`.

- [ ] **Step 2:** Run `python -m pytest tests/test_app_description.py -q`. Expected: FAIL, module `app_description` ontbreekt.

- [ ] **Step 3: Implementeer de drie functies**

`set_description` mag het bestand niet opnieuw serialiseren. Zo vind je de juiste plek zonder eigen parser:

```python
_FIELD = re.compile(r'"description"\s*:\s*("(?:[^"\\]|\\.)*")')

want = {**data, "description": value}                 # data = json.loads(text)
new = json.dumps(value, ensure_ascii=False)
for m in _FIELD.finditer(text):
    candidate = text[:m.start(1)] + new + text[m.end(1):]
    if json.loads(candidate) == want:                 # een geneste description valt hier af
        return candidate
return json.dumps(want, ensure_ascii=False, indent=2)
```

Is de waarde al gelijk, geef dan `text` ongewijzigd terug. Geen JSON-object: `RuntimeError` met het pad erin. `only_description_differs` geeft `False` bij ongeldige of lege invoer.

`last_known`: `git log -1 --first-parent -m --diff-filter=D --format=%H <ref> -- objects/properties.json`, daarna `git show <sha>^1:objects/properties.json`.

- [ ] **Step 4:** Run `python -m pytest tests/test_app_description.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(omschrijving): app-omschrijving lezen, vervangen en terugvinden`

---

### Task 2: Omschrijving in de stempel van `dev` en `hotfix/*`

**Files:**
- Modify: `scripts/core/stamp.py` (`compute`, `commit_stamp`)
- Test: `tests/test_app_description.py`

**Interfaces:**
- Consumes: taak 1
- Produces: `_plan_description(res: StampResult, value: str, cwd: str, fallback: str | None) -> None`; zet zo nodig `res.files[ad.PATH]`. `fallback` is de inhoud als het bestand in de werkmap ontbreekt.

- [ ] **Step 1: Schrijf de falende tests** met een `repo`-fixture zoals in `tests/test_stamp.py`, plus `PROPS` in de eerste commit

| Test | Assertie |
|---|---|
| `test_dev_krijgt_de_pending_versie` | na een feature-merge en stempel is `description` `v0.0.1`; een tweede stempel geeft `commit_stamp(...) is None` |
| `test_dev_zonder_pending_werk_krijgt_de_laatste_release` | zet `description` op `v0.0.0 \| feature/x` met onderwerp `chore(qlik-process): test`; na de stempel is hij `v0.0.0` en is het commitonderwerp `chore(release): app-omschrijving bijgewerkt` |
| `test_dev_zet_een_door_een_feature_verwijderd_bestand_terug` | de feature verwijdert het bestand; na merge en stempel is het gelijk aan `set_description(PROPS, "v0.0.1")` |
| `test_hotfix_zet_het_verwijderde_bestand_terug_met_de_eigen_versie` | profiel `hotfix_profile("hotfix/x", CFG)`, `pr_text=("fix: x", "## Changelog\n- fix: x")`; inhoud is `set_description(PROPS, "v0.0.1")` |
| `test_zonder_properties_bestand_verandert_er_niets` | een repo zonder `PROPS`: `ad.PATH not in res.files` |
| `test_check_meldt_een_verkeerde_omschrijving` | `stamp.check(...)` bevat een melding met `objects/properties.json` |

- [ ] **Step 2:** Run `python -m pytest tests/test_app_description.py -q`. Expected: de nieuwe tests falen, behalve die zonder propertiesbestand.

- [ ] **Step 3: Implementeer**

Roep in `compute` na `_plan_files` aan: `_plan_description(res, version or base or "v0.0.0", cwd, ad.last_known(cwd, ref))`. Doe dit buiten `_plan_files`, want die stopt vroeg zonder changelog. Lees met `_read_lf` en schrijf terug in het bestaande regeleinde. In `commit_stamp`: is `ad.PATH` het enige bestand, dan is het onderwerp `chore(release): app-omschrijving bijgewerkt`.

- [ ] **Step 4:** Run `python -m pytest tests/test_app_description.py tests/test_stamp.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(stamp): versie in de app-omschrijving op dev en hotfix`

---

### Task 3: Sync van `main` naar `dev`

**Files:**
- Modify: `scripts/core/release.py` (`sync_main_into_dev`)
- Test: `tests/test_app_description.py`

**Interfaces:**
- Consumes: `ad.PATH`, `ad.only_description_differs`

- [ ] **Step 1: Schrijf de falende tests** met `World` en `LocalPlatform` uit `tests/world.py`; zet `PROPS` eerst via een gezamenlijke commit op `main` en `dev`

| Test | Assertie |
|---|---|
| `test_sync_lost_een_conflict_op_dat_alleen_de_omschrijving_raakt` | `main` heeft `v0.0.2`, `dev` heeft `v0.0.3`: status `merged` en `dev` heeft de inhoud van `main` |
| `test_sync_laat_andere_verschillen_in_properties_aan_een_mens` | ook `qTitle` verschilt aan beide kanten: status `conflict`, `conflicts == ["objects/properties.json"]`, `dev` ongewijzigd |
| `test_sync_herkent_een_tabblad_met_emoji_en_spatie` | conflict in `data_load_script/📖 Changelog.qvs` (inhoud begint met `///$tab 📖 Changelog`): status `merged` |

- [ ] **Step 2:** Run `python -m pytest tests/test_app_description.py -q -k sync`. Expected: de eerste en derde test falen met status `conflict`.

- [ ] **Step 3: Implementeer**

Lees de conflictlijst met `git diff --name-only -z --diff-filter=U` en splits op `\0`; de huidige `.split()` breekt op spaties en op de quoting van niet-ASCII-namen. `ad.PATH` telt als oplosbaar als `only_description_differs` waar is voor `git show :2:<pad>` en `:3:<pad>`. Oplossen gaat zoals bij de andere bestanden, met `--theirs`; de stempel op `dev` zet daarna de juiste versie. Let op: `_git` decodeert met de systeemcodering. Geef `encoding="utf-8"` mee, anders faalt dit op Windows.

- [ ] **Step 4:** Run `python -m pytest tests/test_app_description.py -q` en, tegelijk in een tweede proces, `python -m pytest tests/test_release_machine.py -q`. Expected: beide PASS.
- [ ] **Step 5:** Commit: `fix(sync): omschrijving en tabbladen met emoji automatisch oplossen`

---

### Task 4: De feature-stap

**Files:**
- Modify: `scripts/core/stamp.py`, `scripts/core/flow.py`, `scripts/qlik_stamp.py`
- Test: `tests/test_app_description.py`

**Interfaces:**
- Consumes: `_plan_description` (taak 2), `Platform.find_open_pr`, `Platform.push`
- Produces:
  - `stamp.compute_feature(branch: str, config: dict, cwd: str = ".") -> StampResult` (profiel `feature`, status `ok`)
  - `flow.stamp_feature(config: dict, platform: Platform, cwd: str, branch: str) -> str | None`: sha van de commit, of `None`
  - CLI: `qlik_stamp.py --profile feature [--branch feature/naam]`

- [ ] **Step 1: Schrijf de falende tests** met `World` (met `PROPS`) en `LocalPlatform`

| Test | Assertie |
|---|---|
| `test_feature_krijgt_versie_en_branchnaam` | `description == "v0.0.0 \| feature/omzet"`; een tweede run geeft `None`; `platform.checks == []` en `platform.prs == []` |
| `test_feature_zet_het_verwijderde_bestand_terug_vanaf_dev` | de branch verwijdert het bestand; het komt terug met de inhoud van `dev` en de feature-omschrijving |
| `test_feature_volgt_de_nieuwste_release_in_de_branch` | na tag `v0.0.1` op `main`, gesynct naar `dev` en gemerged in de branch: `v0.0.1 \| feature/omzet` |
| `test_feature_met_open_pr_blijft_ongemoeid` | `PullRequest("1", "feature/omzet", "dev", "x", "")` open: resultaat `None`, head ongewijzigd |
| `test_feature_probeert_opnieuw_na_een_push_race` | zelfde opzet als `Racy` in `tests/test_flow.py`: twee pushes, de commit van de ander blijft staan |
| `test_een_verwijderde_feature_branch_is_geen_fout` | de branch bestaat niet op origin: resultaat `None`, `platform.pushes == []` |
| `test_na_de_merge_staat_er_geen_branchnaam_op_dev` | gestempelde feature gemerged in `dev`, daarna `flow.stamp_branch` met `dev_profile`: `description == "v0.0.1"` |
| `test_cli_weigert_een_branch_buiten_feature` | `qlik_stamp.main(["--profile", "feature", "--branch", "dev"]) == 2`, met `detect_platform` vervangen via `monkeypatch` |

- [ ] **Step 2:** Run `python -m pytest tests/test_app_description.py -q -k "feature or cli or merge"`. Expected: FAIL, `stamp_feature` ontbreekt.

- [ ] **Step 3: Implementeer**

`compute_feature`: `require_full_history`, dan `_plan_description` met `f"{tag or 'v0.0.0'} | {branch}"`. De terugval is de inhoud op `origin/<dev_branch>`, of `None` als het bestand daar ontbreekt.

`stamp_feature` volgt de lus van `stamp_branch` (`MAX_ATTEMPTS`, `_fetch`, `checkout -B`), zonder I5, check, PR/MR of hold. Kijk eerst of `origin/<branch>` bestaat. Vraag de open PR/MR in elke poging opnieuw op, vlak voor het berekenen: wie direct na een commit een MR opent, mag geen extra commit zonder pipeline krijgen. Na drie geweigerde pushes: `RuntimeError`, zoals in `stamp_branch`.

`qlik_stamp.py`: `feature` als derde keuze; een branch die niet met `feature/` begint geeft exitcode 2; `--check` met `feature` geeft een argparse-fout.

- [ ] **Step 4:** Run `python -m pytest tests/test_app_description.py -q` en, tegelijk in een tweede proces, `python -m pytest tests/test_flow.py -q`. Expected: beide PASS.
- [ ] **Step 5:** Commit: `feat(stamp): versie en branchnaam in de omschrijving op een feature-branch`

---

### Task 5: Workflows

**Files:**
- Create: `.github/workflows/stamp-feature.yml`, `templates/callers/github/qlik-stamp-feature.yml`
- Modify: `.gitlab-ci.yml`
- Test: `tests/test_ci_files.py`

**Interfaces:**
- Consumes: `qlik_stamp.py --profile feature --branch "$FEATURE_BRANCH"`
- Produces: GitLab-job `qlik_stamp_feature`

- [ ] **Step 1: Pas de tests aan zodat ze falen**

- `REUSABLE` krijgt `stamp-feature.yml`; `WRITERS` niet.
- `test_er_zijn_vier_callers` wordt `test_er_zijn_vijf_callers`, met `qlik-stamp-feature.yml` tussen `qlik-release.yml` en `qlik-stamp-hotfix.yml`.
- `CONSUMER_JOBS` krijgt `qlik_stamp_feature`.
- Nieuw:

```python
def test_feature_stempel_houdt_een_release_niet_op():
    job = load(os.path.join(WF, "stamp-feature.yml"))["jobs"]["stamp"]
    assert job["concurrency"]["group"] == "qlik-feature-${{ github.repository }}-${{ github.ref_name }}"
    assert load(os.path.join(CALLERS, "qlik-stamp-feature.yml"))["on"] == {"push": {"branches": ["feature/**"]}}
    gitlab = resolve(gl(), "qlik_stamp_feature")
    assert gitlab["resource_group"] == "qlik-feature-$CI_COMMIT_REF_SLUG"
    assert gitlab["allow_failure"] is True             # een omschrijving mag nooit een merge blokkeren
    assert r"=~ /^feature\//" in gitlab["rules"][-1]["if"] and '"push"' in gitlab["rules"][-1]["if"]
```

- [ ] **Step 2:** Run `python -m pytest tests/test_ci_files.py -q`. Expected: FAIL, bestand en job ontbreken.

- [ ] **Step 3: Schrijf de workflows** naar het model van `stamp-hotfix.yml` en `qlik_stamp_hotfix`

- Rechten op GitHub: `contents: write`, `pull-requests: read`. `cancel-in-progress: false`.
- De branchnaam gaat via `env: FEATURE_BRANCH: ${{ github.ref_name }}`, nooit direct in een `run`-regel.
- GitLab: stage `stamp`, geen `QLIK_BOT_TOKEN`. Zet in een commentaar waarom: `feature/*` is niet beschermd, en een push met `CI_JOB_TOKEN` start geen pipeline.

- [ ] **Step 4:** Run `python -m pytest tests/test_ci_files.py -q` en, tegelijk in een tweede proces, `python -m pytest tests/test_onboarding.py tests/test_onboard_report.py -q`. Expected: beide PASS. De onboarding neemt elk bestand uit de callersmap vanzelf mee.
- [ ] **Step 5:** Commit: `feat(ci): workflow en job voor de feature-omschrijving`

---

### Task 6: Documentatie en volledige controle

**Files:**
- Create: `docs/adr/0010-app-omschrijving.md`
- Modify: `docs/werkwijze-qlik.md`, `docs/onboarding.md`, `docs/pilot.md`, `README.md`

- [ ] **Step 1: ADR-0010** in de vorm van de andere ADR's. Leg vast: de CI beheert `description`; waarom Gitoqlok het bestand verwijdert en de CI het terugzet; geen stempel bij een open PR/MR; een eigen lock per feature-branch, als uitzondering op de gedeelde writer-lock van ADR-0008, omdat de job alleen naar de eigen branch schrijft.
- [ ] **Step 2: `werkwijze-qlik.md`.** Bij stap 1 van een wijziging: na het aanmaken van de branch één *Update* met app-objecten. In de conflicttabel een rij voor `objects/properties.json`: verschilt alleen de omschrijving, dan zijn beide kanten goed; is het bestand op de branch verwijderd, kies dan de versie van `dev`. Bij de release: het versienummer niet meer met de hand in de omschrijving zetten.
- [ ] **Step 3: Overige docs.** `onboarding.md`: vijf workflows, en bestaande GitHub-repo's opnieuw onboarden. `README.md`: de CI schrijft ook naar `feature/*`, en `app_description.py` in de architectuurlijst. `pilot.md`: scenario P16, "omschrijving op een feature-branch, na een merge, na een release en na een hotfix".
- [ ] **Step 4: Draai de volledige suite in vier gelijktijdige processen** (samen dezelfde tests als `python -m pytest tests/ -q`)

```bash
python -m pytest tests/test_release_machine.py -q > "$TEMP/t1.log" 2>&1 & p1=$!
python -m pytest tests/test_flow.py tests/test_app_description.py -q > "$TEMP/t2.log" 2>&1 & p2=$!
python -m pytest tests/test_stamp.py tests/test_gitutil_release.py -q > "$TEMP/t3.log" 2>&1 & p3=$!
python -m pytest tests -q --ignore=tests/test_release_machine.py --ignore=tests/test_flow.py --ignore=tests/test_app_description.py --ignore=tests/test_stamp.py --ignore=tests/test_gitutil_release.py > "$TEMP/t4.log" 2>&1 & p4=$!
rc=0; for p in $p1 $p2 $p3 $p4; do wait $p || rc=1; done; tail -n 3 "$TEMP"/t[1-4].log; exit $rc
```

Expected: alle vier zonder fouten, exitcode 0.

- [ ] **Step 5:** Commit: `docs: app-omschrijving met versie en branch`

---

## Na de uitvoering (elk met apart akkoord van de gebruiker)

1. Push naar GitHub en naar de GitLab-kopie. **Let op:** GitLab-repo's die al ge-onboard zijn en naar `feature/qlik-process-v4` verwijzen, gebruiken de wijziging direct na de push naar de kopie.
2. Doorloop P16 eerst in de pilotrepo.
3. Een al openstaande release-MR kan rood worden tot `dev` één keer opnieuw is gestempeld.
4. Onboard bestaande GitHub-repo's opnieuw, één voor één met `--repo`.
5. Werk de skill `qlik-git-workflow` in de marketplace-repo bij.
