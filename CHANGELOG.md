# Ändringar

## 0.1.11

Underlaget är en praktisk utvärdering av sjukfrånvaropaketet v0.3.0. Opus och Sonnet skrev där tio långa
utredningsunderlag med paketet som enda källa. Regeln att märka varje egen mening med ”(utanför paketet)” gjorde
texterna svårlästa: upp till 32 markeringar i ett underlag. Granskarna bedömde det som ett fel i instruktionen.

**Behöver befintliga paket göra något? Nej.** Schemaversionen och utgåve-ID:n är oförändrade. Kör `kp topic-skill`
och byt ut filen om du vill ha de nya svarsreglerna i paketet. Leveranser får dem när de byggs.

### Nytt

- **Egna slutsatser märks med vad de är:** *(egen bedömning)*, *(egen beräkning)* eller *(hypotes)*. Markeringen
  ”(utanför paketet)” är borttagen. Den förutsatte att läsaren visste vad paketet var. Skillen säger också åt
  modellen att kalla paketet ”underlaget” eller ”källorna” när den skriver till användaren.
- **Två svarsformer i ämnesskillen.** Korta svar märks mening för mening. Längre texter, som underlag, PM och
  rapporter, får en läsanvisning och hänvisning med författare, år och uppgifts-ID i samma parentes. Ett stycke som
  bara är eget märks en gång, men uppgifter som står där har ändå sin hänvisning. Sammanfattningen följer samma regler. Kravet är
  detsamma: läsaren ska alltid kunna skilja paketets uppgifter från egna slutsatser, och varje påstående ska gå att
  spåra till en uppgift.
- **Slutkontrollen i skillen** frågar också om grupp, mått och period för varje siffra, och om det som talar emot
  slutsatserna är nämnt.
- **Paketets egna svarsråd.** En fil `answer-guidance.md` i paketets rot läggs sist i ämnesskillen, under rubriken
  ”Paketets egna svarsråd”. Den följer med i `kp topic-skill` och i alla leveranser, så att ett paket inte förlorar
  sina råd när skillen skapas om. Copilots gräns för skillens längd kontrolleras som förut.
- **MCP-serverns instruktioner** beskriver samma två former.

## 0.1.10

Underlaget är erfarenheterna från ett stort kunskapspaket med 440 uppgifter och 408 källor. Bedömningen av varje
förslag står i [docs/utvecklingsplan-0.1.10.md](docs/utvecklingsplan-0.1.10.md).

**Behöver befintliga paket göra något? Nej.** Schemaversionen är fortfarande 1.0. Alla nya fält är frivilliga.
Fingeravtryck, mänskliga granskningar och utgåve-ID är oförändrade för ett paket som inte använder dem.

Det här märks ändå utan att du gör något:

- Sökningen rangordnar på ett annat sätt och är snabbare.
- Sökträffar har fler fält: förbehåll, källkonflikter och öppna frågor. Inga fält är borttagna.
- `kp validate` kan ge nya varningar, men inga nya fel för fält som fanns tidigare. En källa som bara används i en
  källkonflikt eller öppen fråga ger inte längre någon varning.
- `kp verify-quotes` varnar när ett citat står på en annan sida eller i en annan paragraf. Med `--strict-places` blir
  det ett fel.
- `kp snapshot` sparar inte längre en spärr- eller inloggningssida. `--accept-short` sparar ändå.
- Ämnesskillens text är ny. Kör `kp topic-skill` och byt ut filen om du vill ha den i paketet. Leveranser får den när
  de byggs.

**Kör `install.sh` eller `install.ps1` igen** om motorn redan är installerad. Den har ett nytt beroende, `truststore`.
Utan det fungerar motorn som förut, med Pythons egna certifikat.

Använder du de nya fälten ska manifestet ange `engine: ">=0.1.10,<0.2"`, eftersom en äldre motor inte känner till dem.

### Nytt

- **Sökning:** BM25 över fält, `search_weight` per uppgiftstyp och lägre vikt för synonymer.
- **Förbehåll i träffar:** `search_fields`, `check_note`, källkonflikter, öppna frågor, `interest`, `assessment`.
- **Samlade bilder:** `fact_refs`, `kp basis` och färdiga typer i `kp fact-types`.
- **Källor:** `kp snapshot --doi`, artikel-XML med tabeller, operativsystemets certifikat, stora PDF:er,
  `snapshot_url`, `interest`, `licence`, `study` och `notes/searches.yaml`.
- **Granskning:** `kp agent-review` och `agent-reviews/`, skilt från den mänskliga granskningen.
- **Parallellt arbete:** fillås för textkopiornas logg, `kp merge` och `kp diff`.
- **Test:** `kp test` med utvecklingsfrågor, låsta jämförelsefrågor och blind bedömning.
- **MCP:** verktyget `get_note`. `kp show` visar också källkonflikter och öppna frågor, och flera ID på en gång.

### Rättat

- `kp validate` kraschade på ett ogiltigt datum i `sources.yaml`.
- `kp snapshot` kraschade utan förklaring när `pypdf` saknades.
- `kp new` skrev mallens lokala sökväg i manifestet, även när mallen har en publik adress.
