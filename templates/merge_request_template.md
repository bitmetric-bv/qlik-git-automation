<!-- Beheerd door qlik-git-automation: niet aanpassen in dit project (wordt bij de volgende scan bijgewerkt). -->

## Wat verandert er?

<!-- Korte omschrijving van de wijziging in de Qlik-app (sheets, measures, script, ...) -->

## Changelog

<!--
Eén regel per wijziging die een gebruiker of beheerder moet weten, in de vorm `type: omschrijving`.
Dit wordt de changelog in CHANGELOG.md en in de Changelog-tab van de app.

  feat:        nieuwe functionaliteit                                (kop: Toegevoegd)
  fix:         correctie van bestaande functionaliteit               (kop: Opgelost)         
  feat!:       niet-compatibel (veld/QVD/KPI-definitie wijzigt)      (kop: Niet-compatibel)
  chore:/docs: technisch, zonder gebruikersimpact                    (alleen in de release-notes)

Laat je dit leeg, dan wordt de MR-titel de changelogregel.
-->

- feat:

## Checklist

- [ ] Gericht op **`dev`** (een hotfix gaat naar `main`, vanaf de laatste release-tag, in een `hotfix/*`-branch)
- [ ] Ik heb `dev` in mijn branch gemerged en in Qlik een Gitoqlok **Update** gedaan vóór ik verder werkte
- [ ] Merge met een **merge-commit** en pas het merge-bericht niet aan: titel en beschrijving worden de changelog
- [ ] **Hotfix-MR's:** wijzig je de beschrijving, start dan de pipeline op de hotfixbranch opnieuw ("Run pipeline"): een wijziging van de beschrijving start zelf geen pipeline
