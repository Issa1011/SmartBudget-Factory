# Advanced – rådgivende AI-review af pull requests

Dato: 16. december 2026. Udvidelse oven på Basic B-commit `363872a`.
Reviewet er en ekstra gren i **Collect runner results**, med den eksisterende
Ollama-model `llama3.2:latest`. Der tilføjes ingen service, runner-endpoint eller
femte workflow. SmartBudget-appkoden og de fem færdige opgaver ændres ikke.

## Forløb og menneskelig kontrol

1. Factoryen opretter eller opdaterer en PR efter completed/pushed.
2. PR-head, branch, repository, task-ID og runnerens testede commit matches.
   Den godkendte specifikation hentes fra netop dette runner-forsøg.
3. PR-kommentarerne læses. En eksisterende ejerkommentar med markøren
   `<!-- FACTORY-AI-REVIEW commit:<head-sha> -->` stopper gentaget behandling.
4. En kommentar reserverer reviewet før modelkaldet. Ved konkurrerende kørsler
   beholdes den tidligste observerede reservation; en ekstra placeholder slettes.
5. GitHubs PR-files-endpoint leverer de faktiske patches. Modellens input er
   specifikation/acceptance criteria, commit og begrænsede kodeændringer – ikke
   en påstand fra agenten om, hvad den har implementeret.
6. Ollama returnerer struktureret JSON med potentielt opfyldte krav, mulige
   mangler og usikkerheder. Godkendelser, merge og testudførelse er forbudt i
   prompten. Modellen får ingen tools eller credentials.
7. Output valideres, og PR-head/base kontrolleres igen. Kommentarens placeholder
   opdateres med rådgivningen eller en neutral unavailable/skipped-meddelelse.

Kommentaren er en almindelig PR-kommentar, **ikke** en GitHub APPROVE-review.
Ingen node i reviewgrenen ændrer labels eller merger. Den eksisterende,
uafhængige **Track Pull request** flytter fortsat det aktuelle resultat til
Your QA. Kun ejeren godkender og merger.

## Hvad kommentarerne betyder

- **Potentially satisfied criteria:** statiske fortolkninger med filnavn og
  et citat, der faktisk findes i den medsendte patch.
- **Possible gaps:** mulige mangler; fravær af en mangel er ikke bevis for
  fuldstændighed.
- **Uncertainties:** ubekræftede forhold og manglende evidens.
- **Coverage limits:** konkret afkortning eller manglende patches samt at
  uændrede filer og runtimeadfærd ikke er gennemgået.

Overskriften fastslår altid, at modellen ikke har kørt tests, og at kommentaren
ikke er en godkendelse. Runnerens testlogs og lokale kommandoer sendes ikke til
modellen. Tidligere runner-tests kan fortsat findes i det autentificerede API;
de er ikke AI-reviewets egne testresultater.

## Fejlhåndtering og gentagelser

Ollama har 120 sekunders HTTP-timeout. GitHub-kald i reviewgrenen har 15 sekunder.
HTTP- og Code-noder fortsætter på fejl; der er ingen fejlforbindelse fra denne
gren til Stuck, Approved eller merge.

Ugyldigt JSON, manglende felter, opdigtede citater, åbenlyse påstande om udførte
tests/godkendelse og nøglelignende output afvises. En timeout/model-fejl giver
en unavailable-kommentar uden rå fejlbesked. Hvis GitHub ikke kan læses eller
skrives, kan kommentaren mangle eller forblive en tydeligt uafsluttet reservation.
Det stopper ikke menneskelig QA.

Reservationen er vedvarende på GitHub, også efter n8n-genstart. Et fejlet eller
afbrudt review forsøges ikke automatisk igen på samme head-commit. En ny commit
kan få et nyt review. Der er ikke indført en manuel retry-knap eller automatisk
oprydning i historiske kommentarer. Sletning af en markør fjerner deduplication-
evidensen; gør ikke dette som en rutinemæssig del af QA.

Ved en ændret head/base eller lukket PR under reviewet publiceres ingen gammel
vurdering. Den eksisterende placeholder får alene en skipped-meddelelse.

## Inputgrænser

- Første 100 PR-kommentarer læses. Ved 100 eller pagination-link stoppes reviewet
  sikkert, fordi komplet kontrol af tidligere markører ikke kan garanteres.
- Op til 100 filposter hentes; højst 20 indgår i prompten.
- Højst 4.000 tegn per patch og 16.000 patchtegn i alt.
- Specifikationen begrænses til 6.000 tegn; manglende Acceptance Criteria-heading
  eller afkortning fremgår af begrænsningerne.
- Modelkontekst: 8.192 tokens; outputloft: 1.000 tokens; temperature=0.
- Evidensfeltet begrænses til højst 20 bogstavelige patchlinjer (højst 200 tegn
  hver, op til to per fil). Et krav uden passende citat skal være usikkert.
- Binære eller udeladte patches er ikke læst som kildekode. Manglende/afkortet
  evidens kan ikke bruges til en fuldstændig konklusion.

Grænserne beskytter den lokale model og gør afgrænsningen synlig. De er ikke
et løfte om, at alle store PR'er kan vurderes tilstrækkeligt.

## Isolerede tests

Testene bruger den eksisterende disposable n8n 2.44.5 og HTTP-fixtures. Alle
GitHub-/runner-skrivninger rammer syntetiske issues/PR'er; ingen rigtig opgave
bliver oprettet, ændret eller reopened. Kun `--real` sender syntetisk kode og
specifikation til den allerede installerede lokale Ollama.

Start fixture-serveren fra repository-roden:

```sh
.venv/bin/python factory/tests/workflow_harness.py
```

Brug testcontaineren fra [Basic B-testvejledningen](basic-b-qa.md). Eksportér og
importér fixture-varianter uden credentials. Kør derefter:

```sh
.venv/bin/python factory/tests/run_review_tests.py
.venv/bin/python factory/tests/run_review_tests.py --real
.venv/bin/python factory/tests/run_workflow_tests.py
.venv/bin/python factory/tests/run_workflow_chain.py
.venv/bin/python -m pytest -q -p no:cacheprovider
node factory/tests/test_review_output.js
```

Timeout-testen bruger samme HTTP-node og fejlhåndtering med en fixture-timeout
på 500 ms og et bevidst svar efter 2 sekunder. Produktionsfilen beholder 120.000 ms:

```sh
qa_dir=$(mktemp -d)
.venv/bin/python factory/tests/workflow_harness.py export "$qa_dir" 500
docker cp "$qa_dir/." smartbudget-basic-b-qa:/tmp/workflows
docker exec smartbudget-basic-b-qa n8n import:workflow --separate --input=/tmp/workflows
.venv/bin/python factory/tests/run_review_tests.py --timeout
rm -r "$qa_dir"
```

Genimportér standard-fixtures før `--real`, så den rigtige model får sit normale
budget. Stop fixture-server og testcontainer efter testen. Fixture-varianter
må aldrig importeres i produktions-n8n.

De automatiske kontroller omfatter 18 scenarier for reviewet, en faktisk
HTTP-timeout-test, en separat test med den rigtige lokale model, de eksisterende
25 Basic B-scenarier og det sammenhængende forløb med 13 workflow-kørsler.
Python-testsuiten har fortsat 116 tests og 44 deltests. En supplerende JavaScript-
regressionstest kontrollerer, at Markdown-escaping bevarer arrayindekser,
operatorer og understregninger i de faktiske kodecitater og filnavne.

## Observeret modelbegrænsning og kontrol

Den første rigtige modeltest overså et manglende testkrav. Efter præcisering af
prompten angav et svar filnavnet i stedet for et kodecitat; valideringen afviste
svaret. Evidensfeltet blev derefter begrænset til konkrete patchlinjer via
JSON-schema. Modellen påstod alligevel, at en almindelig produktionslinje var
en ny regressionstest. Det var en falsk positiv, ikke et bestået krav.

Den endelige formatter har derfor en ekstra kontrol: en testrelateret påstand
uden henvisning til en ændret testfil flyttes fra opfyldt til usikker. Hvis
specifikationen efterspørger tests og diffen ikke indeholder testfilændringer,
tilføjes en mulig mangel. Den rigtige modeltest efter rettelsen viser denne
mangel og ingen påstand om at have tilføjet eller udført en regressionstest.

Dette er en konservativ kontrol baseret på almindelige testfilnavne. Den beviser
ikke testernes indhold eller kvalitet og kender ikke alle sprog/testkonventioner.
LLM-vurderinger kan stadig være forkerte eller ufuldstændige. Menneskelig QA er
nødvendig; korrekt JSON og et ægte kodecitat beviser ikke, at fortolkningen er rigtig.

## Resterende begrænsninger

- GitHub tilbyder ikke atomisk unik oprettelse af en kommentar. Reservation og
  valg af tidligste markør reducerer gentagelser, men er ikke en exactly-once-
  garanti ved samtidige kørsler og forsinket synlighed af API-svar.
- Fejl efter reservation kan efterlade en pending/unavailable-kommentar. Den
  genkøres ikke automatisk for samme commit, så feedback kan mangle.
- Kode/specifikation er ubetroede data. Prompten og valideringen reducerer
  prompt-injection og uunderbyggede påstande, men gør ikke modellen fejlfri.
- Ingen backfill af færdige opgaver. Store PR'er, uændret kode, runtimeadfærd,
  databaseforhold og faktisk testudførelse ligger uden for dette statiske review.
- Ejer og factory deler fortsat GitHub-konto. Markøren og flowet viser reviewets
  oprindelse, men GitHub-aktørnavnet adskiller ikke menneske og service.


## Endelige resultater og installation

| Kontrol | Resultat |
|---|---|
| Rådgivende review-scenarier | 18/18 bestået |
| Faktisk HTTP-timeout med kort fixture-grænse | Bestået; Your QA fortsætter |
| Rigtig lokal llama3.2, syntetisk PR/specifikation | Bestået efter de dokumenterede kontroller |
| JavaScript-test af kodecitater | 1/1 bestået |
| Eksisterende Basic B-workflow-scenarier | 25/25 bestået |
| Sammenhængende lifecycle | 13/13 workflow-kørsler bestået |
| Python-tests | 116 passed, 44 subtests passed |
| Secret-kontrol | Ingen faktiske nøgler fundet i 44 projektfiler eller kontrolleret Git-historik |

Testene dækker oprettelse/opdatering, samme commit uden ny modelkørsel, ny commit
med nyt review, eksisterende markør, konkurrerende reservation, model-/GitHub-
fejl, timeout, ugyldigt JSON, uunderbyggede citater, testpåstande, manglende/afkortet
diff, comment-pagination, ændret/lukket PR og uændrede Done-opgaver.

Den testede Collect runner results er importeret og publiceret i produktions-n8n.
Der var ingen aktive runner-forsøg eller n8n-kørsler ved vedligeholdelsen. n8n
blev genstartet for at indlæse workflowet; runneren blev ikke genstartet. De
øvrige 14 installerede workflows er uændrede, herunder de øvrige tre factory-
workflows. Alle fire factory-exports matcher aktive/publicerede noder,
forbindelser og indstillinger.

Planlagte kørsler efter installation (16/12/2026, dansk tid):

| Workflow | Execution ID | Tid | Status |
|---|---:|---|---|
| Refine Task | 4629 | 14:56:43 | success |
| Start Task | 4632 | 14:57:30 | success |
| Collect runner results | 4631 | 14:57:19 | success |
| Track Pull request | 4630 | 14:56:52 | success |

Dette er tomgangs-/servicekontroller. Der blev ikke kørt et review på de fem
færdige opgaver. Issues #2, #3, #7, #9 og #11 og PR'er #4, #6, #8, #10 og #12
er kontrolleret før/efter: state, updated_at, labels og kommentartal er uændrede.
Ingen faktisk GitHub-kommentar blev oprettet under de isolerede tests.

Baseline main/origin/main er fortsat `363872a`. Otte lokale filer er ændret eller
tilføjet; ingen appkode eller runnerkode er ændret. Git-diff og nye filer er
gennemgået uden credentials, databaser, logs eller midlertidige fixture-exports.
Der er ikke staged, committed eller pushet. Ejerens godkendelse af commit og
push afventes.

## Tekniske referencer

Ollamas generate-API understøtter struktureret JSON-schema-output og model-options:
[Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md).
HTTP-nodeopsætningen bruger fulde response-data og timeout:
[n8n HTTP Request](https://github.com/n8n-io/n8n-docs/blob/main/docs/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/README.md).
