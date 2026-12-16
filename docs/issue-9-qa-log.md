# Issue #9 - menneskelig QA og automatisk revision

De indledende afsnit nedenfor er historiske observationer før ejerens feedback.
Se den afsluttende opdatering nederst for det gennemførte forløb og slutstatus.

## Før ejerens QA-kommentar - 15. december 2026

- Issue: https://github.com/Issa1011/SmartBudget-Factory/issues/9
- PR: https://github.com/Issa1011/SmartBudget-Factory/pull/10
- Runner task: 06217071-fa39-4002-a6db-e30518461140 (completed, pushed=true).
- Testet commit: f19921d5dbf25187cb244a064feb2d319fbed890.
- Godkendt specifikation: kommentar 7717674915; samme tekst findes i runner-tasken.
- PR ændrer kun smartbudget/app.py og smartbudget/tests/test_app.py.
- Runnerens uafhængige testkørsel: 30 passed, returncode=0, timed_out=false.
- QA-genkørsel af de samme tests i en separat kodekopi: 30 passed.

Testmetode: en uændret kopi af SmartBudget-koden blev kørt fra chatarbejdsområdet
med eksisterende .venv og separat database. Original issue-9-workspace blev ikke
brugt til UI-skrivninger eller pytest-caches. Fingeraftryk af alle filer uden for
.git blev sammenlignet før/efter og var uændret, så retry-checkpointet bevares.
Runneren blev ikke genstartet. Ingen labels, PR'er eller kommentarer blev ændret.

## Resultater

- Streamlit viser financial overview øverst på den eksisterende side.
- Tom database: Total income 0.00, Total expenses 0.00, Remaining balance 0.00.
- Registrering af udgift 12.50: saldo opdateres til -12.50 uden manuel reload.
- Registrering af indtægt 1234567.89: indtægt 1234567.89, udgift 12.50,
  saldo 1234555.39. Tallene bevares efter browser-reload.
- Store beløb var læsbare; ved 620 px vinduesbredde stables felterne korrekt.
  Den mistænkte visningsmangel blev derfor IKKE bekræftet.
- Supplerende ekstern AppTest: månedens første/sidste dag med indtægter 20.10
  og 0.20 samt udgifter 12.50 og 1.30 giver 20.30 / 13.80 / 6.50.
- Både indtægter og udgifter dagen før og dagen efter måneden udelades.
- En ny AppTest-session mod samme database viser samme 20.30 / 13.80 / 6.50.
- December/januar-årsskiftet indgik via den aktuelle måned december 2026.

Konklusion: godkendte funktionskrav opfyldes i de afprøvede tilfælde. Ingen
bekræftet funktionsfejl. Relevant lille QA-forbedring er regressionstestdækning:
PR'ens nye overview-test bruger samme session og mangler en dedikeret kontrol af
alle tre overview-metrics i en ny session med begge transaktionstyper på begge
månedsgrænser. Eksisterende persistence-tests kontrollerer tabeller, ikke disse
metrics. Forbedringen tilføjer ingen ny produktfunktion.

## Foreslået ejerkommentar (IKKE sendt)

```text
/factory qa 06217071-fa39-4002-a6db-e30518461140

The financial overview works in manual QA. Please close a small regression-test gap within the approved scope: add a focused Streamlit AppTest test that verifies all three overview metrics after opening a fresh app session against the same SQLite database.

Use income 20.10 and 0.20 and expenses 12.50 and 1.30 on the first and last day of the current month. Include both income and expense entries immediately before and after the month and verify that they are excluded. Both before and after the new session, expect Total income 20.30, Total expenses 13.80 and Remaining balance 6.50. Derive dates from the current month so the test also works across year boundaries.

Reuse the existing isolated database fixture, keep all current tests passing, and do not add features or change application behavior unless this test exposes a real bug.
```

## Historisk status før ejerens afsendelse

Ejeren skal selv godkende og sende kommentaren på ISSUE #9. Der er endnu ikke
startet en ny QA-iteration. Dette er foreløbige testnoter, ikke dokumentation for
et allerede gennemført automatisk QA-loop.

Efter afsendelse skal følgende observeres uden manuelle labels eller merge:
1. Nyt runner task-ID med previous_task_id lig det ovenstående ID.
2. QA-feedback i clarifications og status Building.
3. completed, beståede tests og pushed=true på en ny commit.
4. Opdatering af eksisterende PR #10 med nyt task-ID og commit.
5. Automatisk tilbagevenden til Your QA.
6. Kontrol af den faktiske ændring og nye testresultater; fejl noteres her.

## Afsluttende opdatering – 16. december 2026

Ejeren sendte QA-kommentar 7746107647 den 15. december kl. 19:50:42 dansk tid.
Factoryen startede task `bce015cf-a652-464c-9960-639ac2ae543d`, knyttet til det
tidligere task-ID via previous_task_id. Feedbacken blev bevaret i clarifications.
Revisionen tilføjede den beskrevne regressionstest uden ændring af appadfærd.
31 SmartBudget-tests bestod. Runner-commit, PR-head og PR-beskrivelsens commit
var alle `29566b02c3bbff5c1350381bdf5df8cf63a7e627`. Den eksisterende PR #10 blev
opdateret, og opgaven vendte tilbage til Your QA kl. 19:53:54.

Den reelle iteration gik direkte Your QA → Building → Your QA, uden Approved.
Denne procesafvigelse er bevaret i evidensen. Den endelige workflow-rettelse
registrerer nu ejerens QA-kommando som Approved før næste forsøg og er testet
isoleret, se [slutkontrollen](final-technical-check.md).

PR #10 blev efterfølgende merged af ejeren kl. 19:57:50 den 15. december. Issue
#9 er lukket med Done-label. Slutkontrollen læste kun GitHub-status og genåbnede
ikke opgaven eller PR'en.

Kilder: [ejerens kommentar](https://github.com/Issa1011/SmartBudget-Factory/issues/9#issuecomment-7746107647),
[PR #10](https://github.com/Issa1011/SmartBudget-Factory/pull/10) og
[issue #9](https://github.com/Issa1011/SmartBudget-Factory/issues/9).
