# Factory-metrics

Genereret: 2026-12-17T13:35:27+01:00 fra `Issa1011/SmartBudget-Factory` og den lokale metrics-database.
Filen er genereret af `factory/runner/metrics.py --write-docs`; ret den ikke i hånden.

## Pr. opgave

| Issue | Done | Første forsøg | Building-forsøg | Svar på spørgsmål | Waiting for you | Stuck | Retries | QA-tilbagesendelser | Arbejdstid (s) | Approved → første Your QA | Approved → Done |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| #2 | ja | ? | 0+? | 0+? | 0+? | 3 | 0+? | 0+? | 0+? | 1 d 14:01 | 1 d 14:15 |
| #3 | ja | ? | 1+? | 0+? | 0+? | 1 | 0+? | 0+? | 0+? | 5 d 11:02 | 5 d 11:10 |
| #7 | ja | ? | 1+? | 1+? | 1 | 0 | 0+? | 0+? | 0+? | 0:54 | 1:03 |
| #9 | ja | nej | 3 | 0 | 0 | 1 | 1 | 1 | 161.77 | 0:06 | 8:01 |
| #11 | ja | ja | 1 | 0 | 0 | 0 | 0 | 0 | 135.758 | 0:04 | 0:12 |
| #17 | ja | ja | 1 | 0 | 0 | 0 | 0 | 0 | 38.769 | 0:02 | 0:31 |

## Samlet

- Done: 6
- Done i første forsøg: 2 (ukendt: #2, #3, #7)
- Building-forsøg: 7 (mangler data for #2, #3, #7)
- Svar på spørgsmål (genoptagelser): 1 (mangler data for #2, #3, #7)
- Waiting for you: 1 (mangler data for #2, #3)
- Stuck: 5
- Retries: 1 (mangler data for #2, #3, #7)
- QA-tilbagesendelser (`/factory qa`): 1 (mangler data for #2, #3, #7)
- Målt arbejdstid: 336.297 s (mangler data for #2, #3, #7)
- Approved → første Your QA: median 0:30, gennemsnit 1 d 4:21 (6 opgaver)
- Approved → Done: median 4:32, gennemsnit 1 d 5:52 (6 opgaver)

## Sådan er tallene beregnet

- **Gennemløbstider** kommer fra GitHubs issue-events (label-tidspunkter), læst med `gh api`. Start er første gang `Approved` blev sat; slut er første `Your QA` henholdsvis `Done` derefter. Tiden er kalendertid og omfatter ventetid på ejeren, Stuck-perioder og retries. Varighed vises som t:mm (og dage, `d`). Median og gennemsnit er kun over opgaver med begge tidspunkter.
- **Building-forsøg** er accepterede runner-forsøg: første forsøg, retries og QA-forsøg. Et svar på agentens spørgsmål genoptager samme forsøg og tælles særskilt som *svar på spørgsmål*.
- **Første forsøg** betyder Done med præcis ét Building-forsøg (spørgsmål/svar tillades) og kendt, komplet forsøgshistorik. Flere Building-forsøg giver *nej*; ufuldstændig historik giver *?*.
- **Waiting for you** tæller agentens spørgsmål (ét pr. runner-forsøg). **Stuck** tæller hver registreret Stuck-hændelse. **QA-tilbagesendelser** er accepterede `/factory qa`-forsøg.
- **Arbejdstid** er runnerens målte tid fra workerstart til slut (Codex, tests og publicering) og udelukker kø, klargøring og menneskelig ventetid.

## Begrænsninger

- `+?` betyder en kendt nedre grænse, hvor historikken mangler; `?` betyder ukendt. Manglende data er ikke nul.
- #2, #3 og #7 blev delvist kørt før metrics-databasen fandtes; deres forsøg og arbejdstid er ufuldstændige. Label-historikken på GitHub er komplet, men ældre manuelle kørsler kan ikke skelnes sikkert, så den bruges kun til gennemløbstider.
- Starten er *første* `Approved`. Hvis `Approved` blev fjernet og først sat igen senere (#2 og #3), tæller hele mellemperioden med; derfor er deres tider lange og trækker gennemsnittet op. Medianen er mere robust.
- #9 indeholder en bevidst fejltest (Stuck og retry) og en QA-rettelse, hvor `Approved` blev sprunget over før QA-forsøget (det oprindelige forløb før rettelsen af QA-flowet).
- Ejer og factory deler GitHub-konto, så label-events viser ikke, om et menneske eller n8n satte labelen.
- Tallene er en lille stikprøve (6 færdige opgaver) og egner sig ikke til statistiske konklusioner.
