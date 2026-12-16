# Afsluttende teknisk kontrol – SmartBudget Factory

Dato: 16. december 2026 (Europe/Copenhagen). Baseline: remote/main `aae3213`.
Lokale factory-ændringer er gennemgået, rettet og testet. Der er ikke oprettet
commit eller pushet projektændringer ved denne kontrol. Godkendelse af commit
og push udestår hos ejeren.

## Resultater

| Kontrol | Resultat |
|---|---|
| Drop isoleret | Bestået: autentificering, idempotens, bevaret fil/historik, afvist retry og afvisning af aktive/superseded forsøg |
| QA-statusforløb | Bestået: Your QA → Approved → Building → Your QA, på eksplicit ejerkommando |
| Fælles 30-minutters deadline | Bestået: samme monotonic deadline gennem klargøring og worker; resterende tid og processtop testet |
| Python-tests | 116 passed, 44 subtests passed; heraf 76 runner- og 40 SmartBudget-tests |
| n8n-scenarier | 25 af 25 bestået i separat n8n 2.44.5 med HTTP-fixtures |
| Sammenhængende n8n-forløb | 13 af 13 workflow-kørsler bestået, inklusive fejl/retry, QA og simuleret merge |
| Fire aktive workflows | Noder, forbindelser og indstillinger matcher JSON; publicerede workflowversioner er kontrolleret separat |
| Følsomme oplysninger | Ingen faktiske nøgler fundet i kontrollerede Git-filer/historik; kendt tidligere publicering af lokale filstier dokumenteret nedenfor |
| Dokumentation | README, app-/runner-guide, arkitektur, QA-guide og issue-9-log opdateret |
| Git | Main fast-forwardet til eksisterende remote-commits; ingen konflikter, ingen staged ændringer eller nye commits; diff-kontrol bestået |

## QA-rettelsen og eksamenskravet

Ejeren leverede den præcise eksamenstekst, version 2 fra 25. november 2026:

> You check it: merge it, close it, or send it back to Approved with a comment.

> Only you move a task to Approved. The AI advises, it never approves.

Start Task kræver en `/factory qa <aktuel-task-id>`-kommentar med feedback fra
den konfigurerede ejer, på ejerens issue. Den registrerer ejerens beslutning
som Approved og afslutter kørslen. Ingen ny runner-task oprettes i dette trin.
Ved næste poll valideres kommando og historik igen, og det nye forsøg starter
med Building. Der indføres ikke ekstra manuel godkendelse eller AI-godkendelse.

Isolerede negative tests afviser forkert kommentarforfatter, forkert issue-ejer,
tom feedback, gammelt task-ID, dropped/superseded forsøg og færdige Done-issues.
PR-tracking må hverken overskrive Approved eller bruge en gammel PR til at
flytte en kørende revision til Your QA.

Det oprindelige reelle issue-9-forløb sprang Approved over. Denne historiske
procesafvigelse er ikke skjult eller omskrevet. Rettelsen er demonstreret med
syntetiske opgaver; ingen af de fem færdige opgaver blev genåbnet eller ændret.

## Drop og deadline

Drop-testen anvender det rigtige Flask-endpoint mod en midlertidig opgave og en
reel midlertidig fil. Filens bytes og fejl-/opgavehistorik bevares. Gentaget drop
lykkes uden ekstra arbejde; retry giver 409 og starter ingen worker. Et kald uden
API-nøgle giver 401. n8n-fixturen verificerer også Dropped-labelen.

Deadline etableres før workspace-klargøring. Et testforløb med 120 sekunders
simuleret klargøring efterlader 1.680 sekunder til workerens resterende arbejde.
Derudover testes udløbet deadline, blokeret agent/publicering og procesgruppe-
stop. En kort virkelig subprocess-timeout supplerer de kontrollerede clock-tests.
Der er ikke ventet 30 minutter eller startet rigtig Codex for denne kontrol.

Alle fire n8n-workflows har executionTimeout=1800; Ollama har 120 sekunder per
kald. Workflow-timeout er et særskilt loft og lægger ikke et nyt agent-/testbudget
til runnerens samlede forsøg. Oprydning kan tage en kort ekstra periode.

## Installation og driftsverifikation

Kun Start Task og Collect runner results blev ændret yderligere i denne kontrol.
Start Task fik Approved-trinnet. Collect publicerer fremover kun test-returncode
og timed_out i PR-beskrivelsen; rå testkommandoer, stdout/stderr og interne
fejlbeskeder bliver i det autentificerede runner-API.

De to testede exports blev importeret og publiceret med n8n's CLI. Efter kontrol
af tom listen over aktive kørsler blev n8n genstartet for at indlæse de publicerede
versioner. Runneren blev ikke genstartet. Dens fire eksisterende forsøg blev
bevaret, health svarede OK, og den kontrollerede issue-9-fejlmarkør var inaktiv.

En efterfølgende eksport og en read-only kontrol af den publicerede versions
noder/forbindelser verificerede alle fire workflows. Andre 11 workflowdefinitioner,
versionsreferencer og aktiveringsstatus var uændrede. Ikke-portabel servermetadata
som timestamps er ikke en del af sammenligningen; JSON-filernes versionId er
opdateret til den installerede version.

Testcontaineren og fixture-serveren er stoppet efter testen. Ingen testcredentials
blev importeret i produktion. Produktionsservices er fortsat aktive.


### Observerede planlagte kørsler efter installation

| Workflow | Execution ID | Dansk tid, 16/12/2026 | Resultat |
|---|---:|---|---|
| Refine Task | 3634 | 02:09:43 | success |
| Start Task | 3633 | 02:09:30 | success |
| Collect runner results | 3632 | 02:09:19 | success |
| Track Pull request | 3635 | 02:09:52 | success |

Refine Task-kørsel 3630 fejlede kl. 02:08:43 dansk tid ved `Get tasks awaiting
approval`: forbindelsen til GitHub blev lukket uventet. Næste planlagte kørsel
3634 kl. 02:09:43 bestod uden indgreb. Hændelsen er en observeret forbigående
netværksfejl, ikke skjult som en bestået kørsel. Der blev ikke ændret labels
eller oprettet nye opgaver som følge af kontrollen. Servicekørslerne er
tomgangskontroller; QA-forløbet er verificeret i den isolerede integrationstest.

## Sikkerhedskontrol og kendt tidligere eksponering

Kontrollen gennemgik versionsstyrede og ikke-ignorerede nye filer samt alle 52
unikke Git-blobs nåelige fra lokale refs. Den søgte efter almindelige token-/
private-key-mønstre og eksakte værdier af de to konfigurerede servicehemmeligheder.
Ingen faktiske nøgler blev fundet. En første scannerklassifikation medtog også
GitHubs serviceadresse som en hemmelighed; feltfilteret blev korrigeret til
credentialværdier, og genkørslen var ren. Ingen matchede værdier blev udskrevet.

GitHub-opgaver, kommentarer og PR-beskrivelser blev desuden læst og kontrolleret
for almindelige nøglemønstre. Ingen blev fundet. Workflow-JSON indeholder kun
credential-ID/navn-referencer, ingen passwords/tokens, pinned data eller
executiondata. `.gitignore` dækker også .env-varianter, nøglefiler og databaser.

**Resterende privatlivsbegrænsning:** de allerede publicerede PR-beskrivelser for
#10 og #12 indeholder lokale filstier fra testkommandoen, inklusive værtsbrugernavn.
Det er ikke adgangsnøgler, men er unødvendig lokal metadata. De historiske PR'er
blev ikke redigeret, fordi ejeren udtrykkeligt bad om at bevare de fem færdige
opgaver. Den nye test med PRIVATE-sentinel bekræfter, at sådanne testlogs ikke
publiceres i fremtidige PR-oprettelser/-opdateringer. En eventuel oprydning i de
gamle PR-tekster kræver en særskilt opgave; eksisterende GitHub-historik fjernes
ikke nødvendigvis ved at redigere teksten.

Dette er en afgrænset kontrol, ikke en garanti mod alle tænkelige hemmeligheder.
Agentresuméer/spørgsmål og ejerens specifikationer er stadig offentlige tekster
og skal holdes fri for følsomme oplysninger. Test-sandboxen tillader læsning af værtsfiler;
den er ikke en fuldstændig read-isolation af fjendtlig kode.

## Gennemgang før commit og push

- Lokale ændringer omfatter factoryens eksisterende lifecycle/deadline/drop/
  QA-arbejde, test-fixtures, workflow-exports, ignore-regler og dokumentation.
- Ingen nye SmartBudget-funktioner er tilføjet. Appkoden svarer til remote/main;
  kun appens README er ændret lokalt.
- Eksisterende lokale ændringer blev bevaret ved fast-forward til `aae3213`.
  HEAD og origin/main er identiske; ingen nye lokale commits er oprettet.
- Alle nye filer under `docs/`, `factory/runner/` og `factory/tests/` indgår i
  gennemgangen og skal med i den senere commit. Det gælder også `deadline.py`.
- Der er ingen staged ændringer, konfliktmarkører eller whitespace-fejl.
  Testdatabaser, caches, nøgler, n8n-dumps og lokale rapportartefakter er ikke
  med i det foreslåede Git-indhold.
- Ændringerne er teknisk klar til ejerens commit/push-godkendelse med nedenstående
  dokumenterede begrænsninger. Intet er staged, committed eller pushed herfra.

## Resterende begrænsninger

Ingen yderligere funktionsfejl blev konstateret i de testede tilfælde.
Runnerhistorik er fortsat i hukommelsen, og genstart kræver manuel recovery.
Tværgående API-opdateringer er ikke atomiske. Kommentarhistorik over 100 er ikke
fuldt understøttet. Ejer og factory deler GitHub-konto, så aktørattribution er
begrænset. macOS-sandboxing, lokal HTTP og version ranges i afhængighederne
begrænser portabilitet og reproducerbarhed. Opsparing over 100% og Decimal-
afrunding følger den eksisterende implementering. Der er ikke udført load- eller
flerbrugertest. Se [QA-guiden](basic-b-qa.md) for driftsdetaljer.
