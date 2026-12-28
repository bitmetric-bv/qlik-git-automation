# Werkwijze voor Qlik-ontwikkelaars (Gitoqlok, GitHub en GitLab)

Voor BI-ontwikkelaars. De werkwijze is op GitHub en GitLab gelijk; alleen de namen verschillen (PR of MR).
Punten die nog niet in de praktijk zijn bevestigd, staan als **nog te bevestigen** in de pilot.

## Hoe apps en branches samenhangen

In Gitoqlok **is een app een branch**: een app kan niet van branch wisselen. Daarom heb je meerdere apps
per Git-repo:

| App | Gekoppeld aan | Doel |
|---|---|---|
| Release-app | `main` | wordt alleen bijgewerkt na een release; bron voor publicatie naar QA |
| Integratie-app | `dev` | na elke merge naar `dev` een *Update*; hier test je samen |
| Werkkopie per ontwikkelaar | `feature/<naam>` | *Duplicate App* met `dev` als startbranch |
| Hotfix-app | `hotfix/<naam>` | tijdelijke kopie van de release-app |

Aanbevolen Gitoqlok-instellingen: *Sort elements on sheet* aan en *Do not commit full loadScript.qvs* aan.
Zonder `loadScript.qvs` staat het laadscript, en dus het Changelog-tabblad, maar op één plek.

## Een wijziging opleveren

1. **Start** een `feature/<korte-naam>`-branch vanaf `dev` en een werkkopie van de app.
   De CI zet binnen een paar minuten de versie en de branchnaam in de app-omschrijving
   (`v1.2.3 | feature/<korte-naam>`). Je ziet dat in Qlik na een Gitoqlok-*Update* met app-objecten aangevinkt.
   Staat er een PR/MR naar `dev` open, dan werkt de CI de omschrijving op je branch niet meer bij.
2. **Commit eerst je eigen werk** in Gitoqlok.
3. **Haal `dev` binnen:** merge `dev` in je branch (niet rebasen) en doe in Qlik direct een Gitoqlok
   *Update* naar de nieuwste commit van je branch, voor alle categorieën. *Update* met app-objecten
   verwijdert objecten die niet in de commit staan, dus controleer de waarschuwing bij niet-gecommitte
   wijzigingen. Wie dit overslaat en commit, draait het werk van collega's terug op zijn eigen branch.
4. Ontwikkel verder en commit via Gitoqlok. Laat de tags in het commitbericht (`[%_OBJECTS_%%_SCRIPT_%]`)
   staan. Het commitbericht heeft geen voorgeschreven vorm: de changelog komt uit de PR/MR-beschrijving, niet
   uit de commits. Commit je rechtstreeks op `dev` (bijvoorbeeld vanuit de integratie-app), dan staat die
   commit wél op de first-parent-lijn en wordt het onderwerp zelf een changelogregel, mét die tags erin.
   Werk daarom via een `feature/*`-branch.
5. **Maak een PR/MR naar `dev`** met een sectie `## Changelog`: één regel per wijziging als
   `type: omschrijving`. De reviewer merget met een merge-commit en past het merge-bericht niet aan.

```markdown
## Changelog
- feat: omzet per regio toegevoegd aan dashboard Sales
- fix: KPI Marge gebruikte de verkeerde valutakoers
- feat!: veld Klantnr hernoemd naar KlantID (downstream QVD's aanpassen)
```

| Type | Kop in de changelog | Opmerking |
|---|---|---|
| `feat` | Toegevoegd | nieuwe functionaliteit |
| `fix` | Opgelost | correctie |
| `feat!` of een regel `BREAKING CHANGE: …` | Niet-compatibel | een verwijderd of hernoemd veld, QVD of master item dat downstream wordt gebruikt, of een gewijzigde KPI-definitie |
| `perf`, `revert` | Gewijzigd, Teruggedraaid | |
| `refactor`, `docs`, `style`, `test`, `build`, `ci`, `chore` | alleen in de release-notes (Technisch) | geen gebruikersimpact |
| zonder prefix | Overig | |

Een lege sectie of ontbrekende sectie geeft de PR/MR-titel als regel. Een merge-bericht dat bij het mergen
is aangepast, valt ook terug op de titel; laat het daarom staan zoals het is.

## Conflicten

| Bestand | Aanpak |
|---|---|
| `data_load_script/<sectie>.qvs`, verschillende secties | Git merget automatisch |
| dezelfde sectie | regelconflict: oplossen in de UI of met Claude, daarna *Update* in Qlik en de app laden ter controle |
| `tab_order.txt` | beide sectielijsten combineren |
| `objects/sheets/<id>.json`, verschillende sheets | automatisch |
| dezelfde sheet | niet met de hand JSON samenvoegen: kies één kant en maak de andere wijziging opnieuw in Qlik. Afspraak: één persoon per sheet |
| `objects/properties.json` | verschilt alleen `description`, dan zijn beide kanten goed: de CI zet hem daarna juist. Is het bestand op jouw branch verwijderd, kies dan de versie van `dev` (Gitoqlok verwijdert het bij een commit vanaf een branch; de CI zet het terug) |
| `CHANGELOG.md` en het Changelog-tabblad | gegenereerd; nooit lokaal bewerken (bij een conflict: kant van de brontak, de stempel rendert opnieuw) |

**Nog te bevestigen:** of Gitoqlok-*Update* een met de hand opgeloste sheet-JSON accepteert.

## Wat de CI voor je doet

Na elke merge naar `dev` werkt de CI `CHANGELOG.md`, het Changelog-tabblad en de **release-PR/MR
`dev → main`** bij. Pas die nooit handmatig aan en bepaal zelf geen versienummer: het nummer is altijd de
vorige versie +1 (zie de [README](../README.md#versienummers)). De CI zet het ook in de app-omschrijving; doe dat
niet meer met de hand.

## Release en QA

Drie toestanden, elk met een eigen moment:

| Toestand | Wat | Waar zichtbaar |
|---|---|---|
| Goedgekeurd | de release-PR/MR is gemerged; de tag `vX.Y.Z` staat op de merge-commit; de release bestaat | tags en releases |
| Release-app bijgewerkt | in Gitoqlok *Update* van de release-app naar de commit uit de release-notes (Gitoqlok selecteert commits, geen tags; de release-notes noemen daarom de korte SHA) | Gitoqlok-commitlijst |
| Gepubliceerd op QA | in Qlik *Publish App* met *Replace existing app* naar de QA-space (handmatig); daarna registreer je dit | deployment `qa` |

Registreren doe je met de workflow *Qlik QA gepubliceerd* (GitHub, `workflow_dispatch`) of met een
handmatige pipeline op de tag (GitLab), met `tag` en `result` (`success` of `failure`). De registratie
gebruikt altijd de exacte tagcommit, ongeacht vanaf welke ref je start. Een mislukte publicatie registreer je
als `failure`; de QA-stand blijft dan de vorige versie. Een oudere tag registreren (terugrollen) vraagt
`allow_older` en `rollback`.

De **prd-app** werk je alleen bij met een Gitoqlok-*pull* van `main`. Vanuit prd wordt nooit gecommit.

## Hotfix

Voor een spoedfix op de huidige release, zonder het pending werk van `dev` mee te nemen. Een hotfix bevat
alleen fixes: een `feat` of breaking regel maakt de stempel rood.

1. Maak `hotfix/<naam>` vanaf de **tagcommit van de laatste release** (dus `main`), in GitLab/GitHub zelf —
   via de skill of de UI, niet met een lokale push (op GitLab is de branch dan direct beschermd).
   **Dit kan niet vanuit Qlik.** Gitoqlok maakt een nieuwe branch altijd vanaf de standaardbranch, en dat is
   `dev`; een hotfix moet juist het pending werk van `dev` ontwijken. De branch moet er dus eerst zijn.
2. In Qlik: *Duplicate App* op de release-app, in Gitoqlok koppelen aan de **bestaande** branch
   `hotfix/<naam>`, en daarna een Gitoqlok *Update* zodat de app gelijkloopt met de kop van die branch.
   Sla die update niet over: zonder dat staat de app nog op de inhoud waarvan je dupliceerde.
3. Fix in de hotfix-app en commit via Gitoqlok. Meerdere commits mag: de stempel leest de changelogregels
   alleen uit de open PR/MR, nooit uit de commitberichten.
4. Maak een PR/MR `hotfix/<naam> → main` met titel `fix: …` en een `## Changelog`. De stempel op de
   hotfixbranch draait bij elke push en bij elke wijziging van de PR-beschrijving. Tot die PR/MR bestaat is
   de stempel rood met "geen open PR/MR naar main"; dat hoort zo, hij heeft de beschrijving nodig. Op GitLab start een
   gewijzigde MR-beschrijving geen pipeline: start na het bewerken een pipeline op de hotfixbranch (de skill
   doet dit; in de UI via *Run pipeline*). `qlik_mergecheck` is rood zolang de beschrijving afwijkt.
5. Na goedkeuring en merge maakt de CI de release (een eigen versie, +1). Daarna komt `main` in `dev` en
   wordt `dev` opnieuw gestempeld.
6. Doe in de release-app *Update*, publiceer naar QA en registreer. In de integratie-app doe je *Update* op
   `dev`. Werkkopieën krijgen de hotfix via stap 3 van de normale werkwijze.
7. Opruimen in deze volgorde: eerst de hotfix-app in Qlik, dan pas de branch. Een app blijft aan een
   branchnaam gebonden, dus verdwijnt de branch eerder, dan loopt de eerstvolgende Commit of Update vanuit
   die app vast. De CI heeft de branch na de release niet meer nodig: de tag en `main` dragen de inhoud.
   Een `hotfix/*`-branch is beschermd, dus GitLab ruimt hem niet op bij de merge; alleen een Maintainer kan
   hem verwijderen.

Is `main` verder dan de basis van je hotfix (een nieuwere release of een andere hotfix), dan is de check rood
met "merge main in de hotfixbranch". Een hotfix op een oudere release wordt niet ondersteund.

## Wat te doen als de CI rood is

| Melding | Betekenis en actie |
|---|---|
| release-guard: I2, een merge zonder twee ouders | er is gesquasht of rechtstreeks gepusht; er komt geen tag. Herstel via een revert-hotfix, met een beheerder |
| release-guard: tag bestaat al op een andere commit | iemand claimde het versienummer; een beheerder verwijdert de tag, daarna de job opnieuw starten |
| sync-conflict buiten gegenereerde bestanden | de release is al klaar (tag en release staan), alleen de sync naar `dev` faalde. De CI zet een PR/MR `sync/<tag> → dev` klaar met de conflicterende bestanden in de beschrijving. Los het conflict op (in de UI of door `dev` in die branch te mergen; voor `CHANGELOG.md` en het Changelog-tabblad kies je de inhoud uit `main`) en merge met een merge-commit. De stempel op `dev` draait daarna vanzelf. Is het al op een andere manier opgelost, sluit de PR/MR dan |
| stempel rood: hotfix bevat `feat` of breaking | haal die regel weg; een hotfix is alleen een fix |
| `QLIK_BOT_TOKEN` ontbreekt (GitLab) | de onboarding kon het groepstoken niet aanmaken; vraag een beheerder een servicegebruiker te koppelen (rol Developer op de groep, met leesrechten op de automation-repo) |
| pipeline faalt direct, zonder jobs, met *Project … not found or access denied* | de pipeline is gestart door een identiteit die de automation-repo niet mag lezen. Controleer of `QLIK_BOT_TOKEN` een **groeps**variabele is en niet per project is overschreven |

Een job opnieuw starten is veilig: elke stap controleert eerst of het doel al bereikt is.
