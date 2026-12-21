---
name: create-knowledge-package
description: Ingången till knowledge-kit. Skapar ett källbelagt kunskapspaket från mallen och fyller det med ett första avgränsat underlag ur angivna källor, med uppgifts-ID, exakta källhänvisningar, öppna frågor, källkonflikter och en ämnesskill. Fortsätter med ett befintligt paket där arbetet slutade, även i en ny session, och visar vilka steg som är klara och hur paketet tas vidare till granskning, MCP och leverans.
argument-hint: <målkatalog> ämne="…" målgrupp="…" avgränsning="…" källor="url …" [organisation=…] [mallversion=<tagg>] [mall=<sökväg>] [id=…]
disable-model-invocation: true
allowed-tools: Bash(kp *) Bash(ls *) Bash(mkdir *) Read Write Edit Glob Grep WebFetch
---

# Skapa ett kunskapspaket

Argument: `$ARGUMENTS`

Tolka argumenten så här:

| Argument | Betydelse |
|---|---|
| Det första ordet | Målkatalogen. Gör om den till en absolut sökväg. |
| `ämne=` | Vad paketet handlar om |
| `målgrupp=` | Vem paketet är till för |
| `avgränsning=` | Vad som ingår och inte ingår |
| `källor=` | Länkar eller filer, separerade med mellanslag |
| `mallversion=` | En git-tagg eller commit i mallen. Utan den används mallens senaste tagg. |
| `mall=` | Mallens mapp |
| `organisation=` | Organisationen som står bakom paketet, till exempel kommunen eller regionen. Skrivs som `owner`. |
| `id=` | Paketets ID |

## Nytt paket eller fortsättning?

Avgör först vilket fall det är:

- **Det finns redan ett paket.** Det gäller om målkatalogen har en `knowledge-package.yaml`, eller om
  argumenten är tomma och den aktuella mappen har en. Då fortsätter du där arbetet slutade:
  1. Kör `kp progress -C <målkatalog>` och visa stegen för användaren. Säger steg 1 att mallen finns i
     en nyare version, föreslår du `kp upgrade-template -C <målkatalog>`. Visa torrkörningen och kör
     den med `--apply` bara om användaren vill. För sedan in det som ska göras för hand, till exempel
     ett nytt avsnitt i README, och kör `kp validate`.
  2. Läs `FORMAT.md`, `CLAUDE.md`, `knowledge-package.yaml`, `kp status -C <målkatalog>` och de
     befintliga uppgifterna.
  3. Gör nästa steg som hör till den här skillen (steg 2–5 nedan) och hoppa över det som är klart.
     Ändra aldrig en befintlig uppgift utan att säga vad du ändrar och varför. Kom ihåg att en ändring
     gör att en mänsklig granskning av uppgiften inte längre gäller.
  `kp progress` och den här skillen numrerar stegen olika. Utgå från namnen i `kp progress`: *Underlag*
  och textkopiorna är steg 3 nedan, *README och ämnesskill* steg 4 och 5, och *Frågorna*, *Citaten* och
  *Utgåvan* steg 5. Står det att textkopior inte är hämtade med `kp snapshot`, hämtar du dem med
  `kp snapshot <käll-id> --force` och kontrollerar uppgifterna mot den riktiga texten.
  4. Är paketets egna steg klara, hänvisar du till nästa steg i `kp progress`: granskningswebben, MCP,
     införandet av en granskning eller `/distribute-knowledge-package`.
- **Det finns inget paket.** Saknas ämne, målgrupp, avgränsning eller källor frågar du användaren innan
  du skapar något. Föreslå gärna ett kort paket-ID med gemener och bindestreck. Fråga också vilken
  organisation som står bakom paketet, om den inte är angiven.

Skillen körs bara när användaren själv skriver kommandot, eftersom den hämtar källor, skriver många
filer och tar tid. I en körning utan gränssnitt startas den med
`claude -p "/create-knowledge-package <målkatalog> ämne=… …"`.

## Var mallen finns och vilken version som används

`kp new` letar efter mallen i den här ordningen:

1. `mall=`, som skickas vidare som `--template`
2. miljövariabeln `KP_TEMPLATE_DIR`
3. `template-dir` i `~/.config/knowledge-kit/config.json`, som `install.sh` sätter

Kör `kp config get` för att se vilken mall som gäller. Mallen läses vid en git-tagg eller commit: den
som anges med `mallversion=`, annars mallens senaste tagg. Ändringar i mallen som inte är committade
följer därför aldrig med. Den version som användes skrivs i manifestet som `template_version` och
`template_source` (sökväg, ref och commit).

## Steg

### 0. Kontrollera verktyget

Kör `kp --version` och `kp config get`. Saknas `kp` säger du åt användaren att köra
`install.sh` i knowledge-kit och avbryter.

### 1. Skapa paketet

```sh
kp new <målkatalog> --id <id> --title "<titel>" --language sv [--ref <mallversion>] [--template <mall>]
```

Om kommandot slutar med kod 3 finns det redan ett paket i katalogen. Skapa då ingenting nytt, utan gå
till *fortsättningen* ovan.

Läs `<målkatalog>/FORMAT.md` och `<målkatalog>/CLAUDE.md`. De beskriver formatet och reglerna.
`README.md` är paketets egen och fylls i i steg 5.

### 2. Bestäm frågor och uppgiftstyper

Redigera `knowledge-package.yaml`:

- **`title`, `purpose`, `audience`:** utifrån ämne och målgrupp.
- **`owner`:** organisationen som står bakom paketet. Leveranserna visar den som utgivare.
- **`coverage.questions`:** 3–8 konkreta frågor som paketet ska kunna besvara. Skriv dem som objekt med
  ett kort ID, `{id: …, text: "…"}`. I steg 5 kopplar du dem till de uppgifter och öppna frågor som
  besvarar dem.
- **`coverage.in_scope`:** vad som ingår.
- **`coverage.out_of_scope`:** vad som inte ingår, med `refer_to` (namn och helst länk) dit man kan
  vända sig i stället.
- **`coverage.refer_to`:** vart man hänvisas i övrigt.
- **`topics`:** de ämnen som uppgifterna ska sorteras under.
- **`search_aliases`:** grupper av ord som betyder samma sak i ämnet, till exempel
  `[[lönekostnad, personalkostnad]]`, så att sökningen hittar uppgiften med båda orden.
- **`fact_types`:** behåll de typer som passar och lägg till egna. Ge en typ ett `value_schema` när
  uppgifterna har ett strukturerat värde som kan kontrolleras, till exempel ett belopp med enhet, en
  formel eller en population. Sätt `value_required: true` om alla uppgifter av typen måste ha ett värde.
  `kp fact-types` visar färdiga typer för forskningsresultat, mått, rättsregler och samlade bilder.
  `kp fact-types finding synthesis --add -C <målkatalog>` för in dem, och de får ändras i manifestet.

**Stora ämnen.** Ett första underlag är 5–15 uppgifter. Behövs många fler delar du upp ämnet i områden och
gör klart ett i taget, eller låter en agent per område arbeta i en egen kopia av paketet. Se *Parallellt
arbete* nedan. Handlar delarna om olika målgrupper eller underhålls av olika personer är flera paket bättre.

### 3. Läs källorna och skriv ett första underlag

Hitta de sidor och dokument som faktiskt säger det du behöver. WebFetch duger för att leta och följa
länkar, men den ger en sammanfattning och inte källans ordagranna text, och den kan inte läsa PDF.
Hämta därför varje källa med motorn och läs **textkopian**:

```sh
kp snapshot <käll-id> --url <adress> -C <målkatalog>      # HTML eller PDF -> snapshots/<käll-id>.txt
kp snapshot <käll-id> --doi <doi> -C <målkatalog>         # en öppen vetenskaplig artikel, med tabellerna
```

Läs sedan `snapshots/<käll-id>.txt` med Read och citera bara ur den. En PDF får sidmarkeringar,
`[sida N]`, som du kan använda som plats. Ger kommandot ingen text, till exempel för en skannad PDF eller
en sida som byggs med JavaScript, behandlar du källan som en källa som inte går att läsa. Lokala filer
läser du med Read. Säger kommandot att sidan ser ut som en spärrsida, eller att texten är kort, läser du den
innan du går vidare. Använd `--accept-short` bara när texten verkligen är källan.

Därefter:

- **Källor som inte går att nå.** Ger en länk ett fel, till exempel 404, eller går källan inte att läsa,
  hänvisar du inte till den. Lägg i stället en öppen fråga i `notes/open-questions.yaml` med länken och
  felet i `note`, och sök en annan källa för samma sak.
- **Textkopior.** `kp snapshot` sparar källans hela text. Skriv inte själv en textkopia ur minnet eller ur
  en sammanfattning. Mappen checkas inte in som standard, eftersom rapporter och liknande har
  utgivarens upphovsrätt. Lagtext och myndighetsbeslut är fria och får checkas in.
- **Källregistret.** Lägg in varje källa i `sources.yaml`, med fälten som `FORMAT.md` beskriver. Den ska
  ha ett stabilt ID (kort, gemener och bindestreck), utgivare, titel, länk, typ och utgåva om källan har
  en (år, version, SFS-ändring). Uppgifter, källor, öppna frågor och konflikter delar namnrymd: ett ID får
  bara användas en gång i hela paketet. Ge därför gärna käll-ID ett prefix efter utgivaren
  (`csn-…`, `skr-…`) och uppgifterna beskrivande namn utan prefix. Ange
  `accessed_on` som dagens datum och `review_by`, normalt dagens datum plus
  `review_policy.default_review_interval_days`.
  - **Kommentarer och vägledning** registreras som egna källor, skilda från de författningar, avtal
    eller beslut som de tolkar. Säger en kommentar något annat än en nyare primärkälla, för du in det i
    `notes/conflicts.yaml` med primärkällan som `preferred_source` och förklarar varför.
- **Uppgifterna.** Skriv en uppgift per fil, `facts/<id>.md`. ID:t är kort och beskrivande och blir
  filnamnet. Påståendet står i Markdown-delen.
  - Varje källhänvisning ska ha en **exakt plats** (`locator`): avsnitt, bestämmelse (lagrum eller avtalspunkt), tabell, API-fält,
    sida eller stycke. Lägg till ett kort ordagrant citat (`quote`) när det går.
  - Ange alltid i vilket sammanhang och för vilken population uppgiften gäller, till exempel vilken
    statistik, vilket register, vilken sektor eller vilket år. Lägg det helst i det strukturerade värdet.
  - **Tid.** Gäller ett belopp eller en regel under en viss period anger du `valid_from` och `valid_to`,
    till exempel ett belopp för 2026. Beskriver uppgiften läget en viss dag, till exempel att en
    ansökan var stängd, anger du `observed_on`. `review_by` anger bara när uppgiften ska kontrolleras
    igen.
    Ett läge som kan ändras, till exempel att en ansökan är stängd, kan få en egen uppgiftstyp, till
    exempel `observation`, så att sådana uppgifter syns för sig.
  - **Rubriken** kontrolleras för sig. Den får inte säga mer än texten, till exempel "X minskar Y" när källan
    visar ett samband.
  - **Räkneexempel** med påhittade tal skriver du i fältet `example`, inte i påståendet.
  - **`aliases`:** andra ord som människor använder för det uppgiften handlar om. De används bara av
    sökningen.
- **Källkontrollen.** Sätt `check.checked_by: agent` och `check.checked_on` till dagens datum. Statusen
  sätts så här:
  - `supported`: källan säger det uttryckligen på den angivna platsen.
  - `partially_supported`: uppgiften är en slutsats eller en sammanfattning som källan inte bär fullt
    ut. Förklara i `check.note`. En slutsats som inte står i källan, till exempel att en regel gäller
    just paketets målgrupp, skriver du hellre som en egen uppgift med `partially_supported`, eller som
    en öppen fråga, än som en bisats i en uppgift som annars har fullt stöd.
  - En uppgift som sammanställer flera källhänvisningar som var och en har fullt stöd, till exempel en
    jämförelse, får `check.basis: synthesis` och status `supported`. Den kräver minst två
    källhänvisningar och en förklaring i `check.note` av hur de hänger ihop. Det gäller också när
    hänvisningarna kommer från samma utgivare. Använd inte `partially_supported` för sådana uppgifter.
  - `unsupported`: du hittar inget verifierbart stöd. Förklara i `check.note`. Skriv hellre en öppen
    fråga än en uppgift utan stöd.
  - `conflict`: källorna säger olika. Lägg också in konflikten i `notes/conflicts.yaml`, med vad varje
    källa säger och var. Låt konflikten stå som `open` om ingen källa tydligt har företräde.
- **Samma studie i flera källor.** Ge källorna samma `study`. Då varnar `kp validate` när en sammanställning
  räknar studien två gånger. Har avsändaren ett eget intresse i frågan anger du det i `interest`.
- **Hur du letade.** Är urvalet av källor viktigt, till exempel i en forskningsöversikt, för du in varje
  sökning i `notes/searches.yaml`: var, sökord, datum, antal träffar och vad som valdes bort.
- **Uppgifter som bygger på andra uppgifter** (typen `synthesis`): kontrollera att varje slutsats håller mot
  uppgifterna den anger och kör sedan `kp basis --record`. Då varnar `kp validate` när en av dem ändras.
- **Öppna frågor.** Det paketet borde kunna svara på men inte kan ännu skriver du i
  `notes/open-questions.yaml`.
- **Granskningar.** Skriv aldrig i `reviews/` och påstå aldrig att en människa har granskat något. En
  mänsklig granskning förs bara in med `kp review import`. Din kontroll är en agentkontroll.

Håll underlaget avgränsat. Det är bättre att ha få och väl belagda uppgifter än många svaga.

#### Parallellt arbete (valfritt)

`kp snapshot` kan köras av flera agenter samtidigt i samma paket. Ska flera agenter skriva uppgifter får var
och en en egen kopia av paketmappen, med ett eget område och ett eget prefix för nya ID. Spara paketet som det
var när kopiorna gjordes, som en commit eller en mapp. Slå sedan ihop:

```sh
kp merge <kopia1> <kopia2> --base <commit eller mapp> -C <målkatalog>      # torrkörning
kp merge <kopia1> <kopia2> --base <commit eller mapp> --apply -C <målkatalog>
```

Torrkörningen visar krockar och källor med samma adress under olika ID. Med `--unify-sources` används det
käll-ID som paketet redan har. Läs sedan igenom helheten: två agenter kan ha skrivit samma sak på olika sätt.

#### Oberoende AI-granskning (valfritt, rekommenderas för mer än ett tjugotal uppgifter)

Den som har skrivit en uppgift ser sällan sina egna fel. Låt agenter som **inte** har skrivit uppgifterna läsa
dem mot källorna:

```sh
kp agent-review queue --parts 4 --out <arbetsmapp> -C <målkatalog>   # en färdig instruktion per agent
kp agent-review import <svar.json> --apply -C <målkatalog>           # skriver i agent-reviews/
kp agent-review status -C <målkatalog>
```

Skicka varje instruktion oförändrad till en ny agent. För in svaren **innan** du rättar, så att det syns vad som
anmärktes. Rätta sedan och kör `queue` igen: en rättad uppgift kommer tillbaka i kön, eftersom rättelsen kan ha
fört in ett nytt fel. Upprepa tills kön är tom och inga anmärkningar är kvar. Den här granskningen är aldrig
en mänsklig granskning, och uppgifternas status ändras inte av den.

### 4. Skapa ämnesskillen

Ämnesskillen skrivs av motorn, så att den har samma svarsregler som skillen i leveranserna:

```sh
kp topic-skill -C <målkatalog>
```

Skriv utskriften oförändrad till `<målkatalog>/.claude/skills/<id>/SKILL.md`. Vill du styra när
skillen väljs, till exempel med fler sökord, lägger du dem i `distribution.when_to_use` i manifestet och
kör kommandot igen. Håll `distribution.description` och `distribution.when_to_use` korta, tillsammans
under 1 024 byte. I Copilot är de det enda som avgör när skillen används. Ändra inte i den utskrivna
texten. Finns filen redan lämnar du den orörd och säger det.

Har paketet egna råd om hur frågor i ämnet ska besvaras, skriver du dem i `answer-guidance.md` i paketets
rot. Motorn lägger dem sist i ämnesskillen, under rubriken ”Paketets egna svarsråd”, både här och i alla
leveranser. Skriv råden kort, utan egen huvudrubrik, och bara sådant som gäller just det här ämnet. Reglerna om
källor och märkning av egna slutsatser står redan i skillen.

Claude Code skyddar `.claude/`, så skrivningen kräver att användaren godkänner den. Det är avsiktligt,
eftersom filen installerar en skill. Försök inte ta dig runt spärren på något annat sätt. Om
skrivningen nekas, till exempel i en körning utan gränssnitt, skriver du ut det färdiga innehållet och
sökvägen så att användaren kan lägga in filen. Säg det tydligt i redovisningen.

### 5. Koppla frågorna, skriv README, validera och redovisa

- **Frågorna.** Ge varje fråga i `coverage.questions` en lista `answered_by` med de uppgifter som
  besvarar den och en lista `open` med de öppna frågor som står i vägen för ett svar. En fråga vars svar
  *är* de öppna frågorna, till exempel "vad behöver man ta reda på innan man går vidare", får `open` med
  dem och `open_as_answer: true`. Den räknas då som besvarad.
- **README.** Fyll i avsnittet *Om paketet* i `<målkatalog>/README.md` med syfte, målgrupp och frågorna
  med egna ord. Avsnitt som står mellan `<!-- kp:namn … -->` och `<!-- /kp:namn -->` skrivs av `kp connect`,
  som också uppdaterar dem när motorn får en ny text. Ändra dem inte, för då uppdateras de inte längre. Resten av README är ditt.
- **Testfrågor (valfritt).** Skriv i `tests/fragor.yaml` frågor som användarna kan ställa, med sökord och de
  uppgifter som ska hittas, och kör `kp test run`. Ta med frågor med en felaktig förutsättning och frågor som
  paketet inte ska svara på. Formatet står i `FORMAT.md`. Rätta det som inte hittas med `aliases` eller en
  tydligare rubrik. **Läs aldrig låsta jämförelsefrågor** (filer som en `SHA256` i samma mapp låser) när du
  arbetar med innehållet. De mäter bara rätt så länge den som förbättrar paketet inte har sett dem.
- **Öppna frågor som har fått svar.** Gäller inte längre skälet till en öppen fråga, till exempel för att
  en källa nu går att läsa, besvarar du den med uppgifter och sätter `status: answered` och `answer`.
  Annars uppdaterar du `note`.

```sh
kp validate -C <målkatalog>
kp verify-quotes -C <målkatalog>
kp build -C <målkatalog>
kp status -C <målkatalog>
kp progress -C <målkatalog>
```

`kp verify-quotes` letar upp varje citat i textkopiorna och säger till om det står på en annan sida eller i en
annan paragraf än uppgiften anger. Rätta citat som inte hittas och platser som inte stämmer, mot källan. När alla
citat hittas kör du `kp verify-quotes -C <målkatalog> --record-hashes`, som för in `content_hash` i
`sources.yaml` för varje källa som saknar den. Rätta alla fel och kör sedan om.
Redovisa för användaren:

- Var paketet ligger, vilken mallversion som användes och utgåve-ID:t.
- Vilka av frågorna i `coverage.questions` som underlaget kan besvara och vilka som inte kan det, som
  `kp status` visar dem.
- Hur många citat som hittades i textkopiorna, och vilka källor som saknar textkopia.
- Antal uppgifter per status, öppna frågor och källkonflikter.
- Att alla uppgifter bara är kontrollerade av en AI-agent och behöver granskas av en människa.
- **Var paketet står och hur det tas vidare**, med stegen från `kp progress`:
  1. `/create-knowledge-review-web <målkatalog>`: en sakkunnig granskar i granskningswebben och
     exporterar bedömningarna till paketmappen.
  2. `kp review import <fil> -C <målkatalog>` och samma kommando med `--apply`, och sedan `kp build`.
     Uppgifter som markerats Fel eller Oklart rättas med den här skillen och granskas igen.
  3. `/create-knowledge-mcp <målkatalog>`: MCP-servern för Claude Code.
  4. `/distribute-knowledge-package <målkatalog>`: en Copilot-ZIP, ett Claude Code-plugin eller fjärr-MCP.
     En testleverans går att bygga redan före granskningen.
- **Att fortsätta senare.** Arbetet kan avbrytas efter vilket steg som helst. I en ny session startar du
  Claude Code i paketmappen och skriver `/create-knowledge-package`, eller kör `kp progress`.

Föreslå `git init` och en första commit i paketet, men gör det inte utan att användaren ber om det.
Utgåve-ID:t visar vilket innehåll en leverans bygger på. En commit visar dessutom vem som ändrade vad.
