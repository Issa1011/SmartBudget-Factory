# Runner – API til n8n

Runneren kører på `0.0.0.0:8000`. n8n i Docker Desktop på samme Mac kan bruge
`http://host.docker.internal:8000`. Lokalt bruges `http://127.0.0.1:8000`.

## Start og adgangsbeskyttelse

```sh
python -m pip install -r factory/runner/requirements-dev.txt
# Indstil RUNNER_API_KEY sikkert i processens miljø; gem den ikke i Git.
python factory/runner/runner.py
```

Alle endpoints kræver headeren `X-API-Key`, som skal matche `RUNNER_API_KEY`.
Gem nøglen som en Header Auth credential i n8n. Manglende/forkert nøgle giver
HTTP 401. Manglende serverkonfiguration giver HTTP 503. Nøglen returneres ikke
og gives ikke videre som miljøvariabel til Codex eller projekttests.

Kør præcis én runner-proces, uden Flask-reloader eller flere WSGI-workers.
Låsen beskytter threads i denne proces, ikke flere serverprocesser.
API'et har ikke TLS; brug kun et betroet lokalt netværk eller en TLS-proxy.

## Endpoints

Alle JSON-responses har `Content-Type: application/json`. POST kræver JSON.
Eksemplerne bruger issue 5, men starter ikke nogen opgave i sig selv.

### GET /health

Request: `GET /health`, header `X-API-Key: <nøgle>`, ingen body.

HTTP 200:
```json
{"status":"ok"}
```

Dette er en liveness-kontrol, ikke en kontrol af Codex-login eller GitHub-adgang.

### POST /tasks – ny opgave

Request: `POST /tasks`, headers `X-API-Key: <nøgle>` og
`Content-Type: application/json`.

```json
{"issue_number":5,"title":"Add expense validation","specification":"Validate positive expense amounts."}
```

`issue_number` er et positivt heltal. `title` og `specification` skal være
ikke-tomme strenge. HTTP 202 returnerer et nyt task-objekt:

```json
{
  "task_id":"<uuid>",
  "issue_number":5,
  "title":"Add expense validation",
  "specification":"Validate positive expense amounts.",
  "status":"queued",
  "workspace":"/tmp/smartbudget-factory-workspaces/issue-5",
  "previous_task_id":null,
  "retry_publish":null,
  "clarifications":[],
  "started_at":null,
  "finished_at":null,
  "result":null,
  "error":null
}
```

Den faktiske workspace-sti afhænger af systemets temp-mappe.
Kloning/Git-kontrol sker før HTTP 202 og kan tage tid. Codex, tests og push
kører derefter asynkront. Poll task-id'et; gentag ikke en ny POST blindt ved
HTTP-timeout. GET /tasks kan bruges til at finde en allerede accepteret opgave.

### GET /tasks/<task_id>

Request: `GET /tasks/<uuid>`, header `X-API-Key: <nøgle>`, ingen body.
HTTP 200 returnerer task-objektet ovenfor med opdateret status og resultat.
Et eksempel på de ændrede felter ved et spørgsmål:

```json
{
  "status":"waiting_for_you",
  "result":{
    "outcome":"question",
    "message":"Which categories should be accepted?",
    "stdout":"...",
    "stderr":"",
    "base_commit":"<sha>",
    "workspace_state":"<fingerprint>"
  },
  "error":null
}
```

Resten af task-felterne er stadig med i response. Tidsstempler er ISO 8601 i UTC.
`started_at` sættes ved start; `finished_at` sættes ved afslutning, spørgsmål
eller fejl. Ukendt task-id giver HTTP 404.

### GET /tasks

Request: `GET /tasks`, header `X-API-Key: <nøgle>`, ingen body.
HTTP 200 returnerer en JSON-liste med de samme fulde task-objekter som detail-
endpointet, inklusive spørgsmål og fejl. Før første opgave:

```json
[]
```

### POST /tasks – svar eller genstart

Send de samme `issue_number`, `title` og `specification` som tidligere, samt
`previous_task_id`. Ved `waiting_for_you` er `owner_answer` obligatorisk:

```json
{
  "issue_number":5,
  "title":"Add expense validation",
  "specification":"Validate positive expense amounts.",
  "previous_task_id":"<ventende-task-id>",
  "owner_answer":"Use free-text categories."
}
```

Ved `failed` er `owner_answer` valgfrit. Ved `completed` er QA-feedback obligatorisk. HTTP 202 returnerer et nyt task-id og
`queued`, med samme workspace og en reference til den tidligere opgave.
Tidligere spørgsmål/svar gemmes i `clarifications`. Den tidligere opgave
bevares og får `resumed_by`, så den ikke genoptages to gange.

Genoptagelse kræver en verificeret, uændret arbejdsmappe og den rigtige branch.
Usikre ændringer, manglende checkpoint eller tabt historik kræver manuel
behandling; runneren sletter eller nulstiller ikke arbejdet. Ved push-fejl
med en allerede testet commit genforsøges kun push af præcis denne commit,
ikke Codex eller en ny commit. Hvis remote allerede har samme commit,
markeres push som lykkedes; en anden remote-commit afvises.

## Statusser og fejl

| Status | Betydning | Optager runneren? |
|---|---|---|
| `queued` | Accepteret, afventer baggrundstråd | Ja |
| `running` | Codex, test eller publicering kører | Ja |
| `waiting_for_you` | Se `result.message`, send ejerens svar | Nej |
| `completed` | Implementering testet og pushed | Nej |
| `failed` | Se `error` og eventuelle `result.tests` | Nej |
| `dropped` | Fravalgt af ejeren; arbejde og historik bevaret | Nej |

HTTP-fejl har formen `{"error":"forklaring"}`:

- 400: ugyldige felter, manglende svar eller forkert opgave ved genoptagelse.
- 401: manglende/forkert API-nøgle.
- 404: ukendt task-id, også ved genoptagelse.
- 409: en aktiv opgave findes, eller tidligere opgave er allerede genoptaget.
- 503: manglende API-nøglekonfiguration eller usikker/utilgængelig arbejdsmappe.

Fejl efter HTTP 202 returneres ved polling med HTTP 200 og status `failed`.

## Oplysninger til senere PR-oprettelse i n8n

Opret først en PR, når `status == "completed"` OG `result.pushed == true`.
Brug GitHub-repository `Issa1011/SmartBudget-Factory` og:

| PR-oplysning | Felt |
|---|---|
| Head branch | `result.branch` (`issue-N`) |
| Base branch | `result.base_branch` (`main`) |
| Commit | `result.commit_hash` |
| Titel | `title` |
| Implementeringsbeskrivelse | `result.message` |
| Testresultater | `result.tests.stdout`, `.stderr`, `.returncode`, `.timed_out` |
| Issue-link | Tilføj `Closes #<issue_number>` til PR-beskrivelsen |

`result.tests.command` indeholder den kørte kommando i det autentificerede API.
Den må ikke kopieres til offentlige PR-beskrivelser: den indeholder lokale stier.
Workflowet publicerer kun testenes returncode og timed_out; rå stdout/stderr og
interne fejlbeskeder forbliver lokale. Agentens resumé/spørgsmål skal være fri for
hemmeligheder, da de indgår i offentlige PR- og issue-tekster.
`result.excluded_files` viser udeladte filer. Ved push-fejl kan `commit_hash`
være sat, selv om `pushed` er false. `result.outcome` er agentens udfald og
må ikke alene bruges som tegn på vellykket publicering.
`retry_checkpoint` og `retry_publish` er interne genstartsoplysninger.
Runneren opretter ingen PR og merger aldrig.

## Kontroller og kendte begrænsninger

- Kilde-repositoryet og dets main deles ikke med klonen. Runneren bruger kun
  eksplicit `issue-N:issue-N` ved push, aldrig force push. Eksisterende arbejde
  overskrives ikke. Codex må ikke committe eller pushe.
- Codex har `workspace-write`-sandbox, ingen ekstra skrivbare mapper og ingen
  netværksadgang. Projekttests kører også i en sandbox uden netværk og uden
  skriveadgang til `.git` eller kilde-repositoryet. Test-sandboxen kræver macOS
  `sandbox-exec`; uden den afvises publicering.
- Hele forsøget deler én 30-minutters deadline, inklusive workspace, Codex, tests
  og Git. Se Basic B lifecycle nedenfor for præcis afgrænsning og oprydning.
- Runnerens Python-miljø skal have Flask, pytest og SmartBudget-afhængigheder.
  Git-identitet, GitHub-adgang og Codex-login skal være konfigureret på værten.
- Kun relevante filtyper i `smartbudget/` stages. Databaser, skjulte filer,
  credentials, virtuelle miljøer og caches filtreres fra. Kendte nøglemarkører
  stopper publicering. Dette er ikke en fuldstændig hemmelighedsscanner:
  indsæt aldrig credentials i specifikationer eller projektfiler, og gennemgå PR.
- Opgaver/checkpoints ligger kun i hukommelsen. Ved servergenstart mistes
  historikken; klonerne bevares og kræver manuel behandling. Genstart ikke
  serveren under en opgave: en ekstern proces kan fortsætte efter serverstop.
- API'et har ingen pagination, annullering eller automatisk oprydning.
  En API-nøgle giver adgang til alle opgaver. Logs/resultater kan indeholde
  projektoplysninger og bør kun være tilgængelige for ejeren.

## Tests

```sh
python -m unittest discover -s factory/runner -v
python -m pytest smartbudget/tests -q -p no:cacheprovider
```

Runner-tests bruger lokale repositories og mocks; de starter ikke rigtig
Codex og ændrer ikke GitHub-repositoryet.

## Basic B lifecycle (15. december 2026)

`POST /tasks` accepterer nu også:

- `request_id`: en stabil reference til godkendelsen/ejerkommentaren. Gentagelse
  med samme body returnerer samme task med HTTP 200; en ændret body med samme ID
  giver 409. Efter genstart afvises et allerede registreret request-ID med 409; den
  tidligere kørsel må gennemgås manuelt, da metrics ikke gendanner workspaces.
- `previous_task_id` for en `completed` opgave sammen med `owner_answer`:
  en ny QA-iteration. Den eksisterende, verificerede workspace genbruges,
  feedback føjes til `clarifications`, og en ny task-ID oprettes.
  Remote skal stadig pege på den tidligere testede commit. Kun almindeligt
  fast-forward push er tilladt; main og merge er fortsat menneskets ansvar.

`POST /tasks/<task_id>/drop` markerer den seneste inaktive opgave som `dropped`.
Gentagelse er ufarlig. Aktive eller allerede genoptagne opgaver giver 409;
ukendt ID giver 404. Historik og arbejdsfiler bevares. Endpointet sletter ikke
branches eller PR'er og kan ikke bruges til at afbryde en kørende agent.
En dropped opgave kan ikke genoptages.

En **fælles 1.800-sekunders monotonic deadline** starter før klargøring af
workspace og følger samme forsøg gennem Codex, tests og Git. Hvert subprocess
får højst den resterende tid (Git stadig højst 120 sekunder per kald).
Procesgruppen dræbes ved timeout. Kontroller af filer og Git stopper også,
når budgettet er brugt. Fejlregistrering og oprydning kan tage en kort ekstra
periode; der startes ikke nye arbejdsfaser efter deadline. Hvert eksplicit
menneskeligt genforsøg får sit eget 30-minutters budget.

Ved udløbet deadline kan runneren ikke altid nå at gemme et verificeret retry-
checkpoint. Et sådant genforsøg afvises sikkert og kræver manuel gennemgang;
runneren omgår aldrig kontrollen for at genbruge en usikker workspace.

Ejerens `/factory qa`-kommando med feedback registreres først som Approved i
n8n; næste poll starter QA-forsøget og ændrer til Building. Godkendelsen er
ejerens eksplicitte beslutning, ikke en AI-beslutning.

De præcise ejerkommandoer, workflow-tests og kendte begrænsninger er beskrevet i
[`docs/basic-b-qa.md`](../../docs/basic-b-qa.md).

## Kontrolleret fejltest kun for issue #9

Valgfri miljøvariabel `RUNNER_ISSUE_9_FAULT_FILE` peger på en lokal markeringsfil.
Kun når filen eksisterer, fejler issue 9 med `[CONTROLLED-TEST issue #9]` før
Codex startes. Andre issues og normal drift uden variablen påvirkes ikke.
Fejlen sker efter almindelig accept/workspace-klargøring og behandles af den
normale failed/checkpoint-kode, så n8n kan vise Building og derefter Stuck.
`GET /health` viser `controlled_test: {issue_number: 9, enabled: true}`, når
markøren er aktiv. Ingen n8n-workflows eller SmartBudget-filer ændres af testen.

Markøren er ikke aktiv ved slutkontrollen. Fjern en eventuel testmarkør efter
observeret Stuck, og genstart ikke runneren: historik og checkpoint skal bevares.
De fem færdige opgaver må ikke genåbnes for at demonstrere testen.
`test_controlled_failure.py` afprøver funktionen isoleret med midlertidige
markeringsfiler og lokale Git-fixtures uden rigtig Codex eller GitHub-skrivning.

## Vedvarende metrics

`FACTORY_METRICS_DB` vælger SQLite-filen (standard: `factory/state/metrics.sqlite3`).
Den skal ligge på vedvarende lokal disk og er udelukket fra Git. `GET /metrics`
kræver samme API-nøgle som øvrige endpoints. `POST /metrics/events` modtager n8n's
Done/Stuck-hændelser med `issue_number`, `kind`, stabilt `event_id` og valgfrit
`occurred_at`. Hændelser giver aldrig godkendelse eller merge.

Kør `python factory/runner/metrics.py` fra repositoryets rod for tekstoversigten.
`--write-docs` læser label-events med `gh api` (kun læsning) og skriver
`docs/metrics.md` og `docs/metrics.json` med gennemløbstider (Approved → første
Your QA og Approved → Done, median og gennemsnit). Svar på agentens spørgsmål
vises særskilt og tæller ikke som et nyt Building-forsøg.
Historisk import, tælledefinitioner, ukendte værdier og begrænsninger er beskrevet i
[Advanced gruppe 1](../../docs/advanced-group1.md). Metrics erstatter ikke den
midlertidige opgavehistorik eller checkpoints. Stop aldrig aktive opgaver for at
demonstrere genstart; brug den isolerede persistens-test.

## Agent i container (`FACTORY_AGENT_MODE`)

`FACTORY_AGENT_MODE=host` (standard) kører Codex på værten som hidtil.
`FACTORY_AGENT_MODE=docker` kører Codex med `docker run --rm` på det lukkede
netværk `factory-agent-net` via egress-proxyen. Kun workspace (`.git` read-only),
Codex-login (read-only), output-skema og en resultatmappe monteres; intet
værtsmiljø, ingen GitHub-token, SSH-nøgler, `~/.gitconfig` eller `RUNNER_API_KEY`.
Ukendte værdier afvises. Valgfrit: `FACTORY_CODEX_AUTH_FILE` og `FACTORY_AGENT_IMAGE`.
Netværk, proxy, grænser og mounts er faste i koden. Ved deadline dræbes og fjernes
containeren. Runneren tester, committer og pusher stadig selv på værten.
Opsætning, `verify.sh` og trusselsmodel: [`factory/agent-container/README.md`](../agent-container/README.md).
