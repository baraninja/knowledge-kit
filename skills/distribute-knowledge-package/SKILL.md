---
name: distribute-knowledge-package
description: Bygger och kontrollerar en leverans av ett kunskapspaket (en mapp med knowledge-package.yaml) från en validerad utgåva med utgåve-ID. Formerna är en Copilot-ZIP med ämnesskill och källunderlag, ett Claude Code-plugin med ämnesskill och MCP-konfiguration, och fjärr-MCP för en gemensam tjänst eller egen drift. Publicerar bara som ett separat steg som användaren väljer. Använd när användaren ber om att distribuera, paketera, leverera eller publicera ett kunskapspaket.
argument-hint: <paketsökväg> [form=copilot|claude-plugin|fjärr-mcp] [publicera]
allowed-tools: Bash(kp *) Bash(ls *) Bash(unzip -l *) Read
---

# Distribuera ett kunskapspaket

Argument: `$ARGUMENTS`. Det första ordet är paketets sökväg. Är det tomt använder du den aktuella
mappen. Gör om sökvägen till en absolut sökväg och kalla den `P` nedan. `form=` väljer
distributionsform. Ordet `publicera` betyder att användaren vill publicera en leverans som redan är
byggd och kontrollerad.

Allt bygger på **en utgåva**: `kp package` validerar paketet, bygger exporten
`P/dist/knowledge-export.json` och kopierar exakt den filen till leveransen. Utgåve-ID:t står i
ämnesskillen, i `release.json` och i `leverans.json`, och MCP-servern svarar med samma ID. Att bygga och
kontrollera är ett steg. Att publicera är ett annat, som användaren själv väljer.

## 0. Läget

```sh
kp --version
kp progress -C P
```

Saknas `kp` hänvisar du till installationen i knowledge-kit och avbryter. Visa användaren stegen från
`kp progress`.

- **Valideringen går inte igenom eller citaten hittas inte:** stanna, redovisa och hänvisa till
  `/create-knowledge-package P`.
- **Uppgifter markerade Fel eller Oklart, eller ändrade sedan granskningen:** säg det och rekommendera
  att de rättas och granskas igen innan något publiceras. En testleverans går ändå att bygga.
- **Inte alla uppgifter granskade och godkända av en människa:** leveransen blir en **testutgåva**, även
  om några är granskade (`partly_reviewed`). Ämnesskillen säger det då i varje svar. Säg det till
  användaren innan du bygger.
- **Textkopior som inte är hämtade med `kp snapshot`, eller `content_hash` som saknas:** en testleverans
  går att bygga, men säg att källarbetet ska göras klart med `/create-knowledge-package P` innan något
  publiceras.

## 1. Välj distributionsform

Om `form=` saknas frågar du användaren och beskriver alternativen så här:

| Form | Passar när | Mottagaren behöver |
|---|---|---|
| **Copilot-ZIP** (`copilot`) | Organisationen använder Microsoft 365 Copilot | Copilot-licens. Underlaget följer med som filer. Ingen MCP. |
| **Claude Code-plugin** (`claude-plugin`) | Användarna har Claude Code | `uv` för den lokala MCP-servern, eller en fjärr-MCP |
| **Fjärr-MCP** (`fjärr-mcp`) | Många klienter ska använda samma tjänst, eller organisationen vill driva den själv | En server med Docker eller Python, alternativt en befintlig gemensam tjänst |

I en körning utan gränssnitt utan `form=` bygger du ingenting. Skriv i stället ut alternativen.

Följdfrågor:

- **Claude Code-plugin.** Finns det en fjärr-MCP för paketet? Ja: `--mcp-url <adress>/<paket-id>/mcp`,
  och `--token-env KP_MCP_TOKEN` om tjänsten kräver token. Nej, eller inget svar: MCP-servern startas
  lokalt med `uvx` (standard). `--runner kp` passar om alla användare har knowledge-kit installerat.
  `uvx` hämtar motorn från GitHub första gången. I ett slutet nät behövs `--engine-source` mot en intern
  kopia.
- **Fjärr-MCP.** Finns det redan en gemensam tjänst? Ja: ange dess adress med `--url`. Nej: leveransen är
  en driftsättningsmall för egen drift.
- **Utgivare.** Står varken `owner` eller `distribution.publisher` i `P/knowledge-package.yaml`, eller
  står mallens platshållare kvar i `owner`, frågar
  du vilken organisation som står bakom paketet. Skriv namnet som `owner`. Säg att det ger ett nytt
  utgåve-ID, men att granskningarna fortfarande gäller.

## 2. Bygg och kontrollera

```sh
kp package copilot -C P
kp package claude-plugin -C P [--runner kp | --mcp-url <url> --token-env KP_MCP_TOKEN]
kp package remote-mcp -C P [--url <tjänstens adress>] [--docker]
```

Använd `--docker` bara om Docker finns och användaren vill att containern provkörs. Kommandot:

1. bygger utgåvan
2. skriver leveransen till `P/dist/leveranser/<utgåve-ID>/<form>/`
3. kör de maskinella kontrollerna och sparar resultatet i `kontroll.json`

Kontrollerna:

- **Alla former:** att filerna är oförändrade, och att inget som publiceras innehåller en sökväg till
  hemkatalogen eller paketets mapp.
- **Copilot-ZIP:** att `SKILL.md` ligger i roten och följer Copilots regler för namn, beskrivning och
  längd, att alla filer finns och har tillåtna filtyper, att exporten är byte för byte densamma som
  utgåvans och att varje uppgift finns med.
- **Om beskrivningen kortades** faller kontrollen. Beskrivningen får vara högst 1 024 byte i UTF-8.
  Föreslå en kort `distribution.description` och `distribution.when_to_use` i manifestet, med paketets
  viktigaste begrepp, och bygg om. Ändra manifestet bara om användaren godkänner texten.
- **Claude Code-plugin:** att filerna går att läsa, att MCP-servern startar från pluginets egen
  `.mcp.json` och svarar med utgåvans ID, och `claude plugin validate` om Claude Code finns på datorn.
- **Fjärr-MCP:** att tjänsten startar lokalt över HTTP, att `/healthz` visar utgåvan, att ett anrop utan
  token avvisas och att riktiga MCP-anrop svarar med utgåvans ID. Med `--docker` görs detsamma i
  containern. Faller kontrollen för att containern inte startar i tid, är det oftast Docker på datorn
  som inte fungerar. Säg det, och bygg om utan `--docker`.

Slutar kommandot med kod 1 är leveransen inte godkänd. Redovisa vilka kontroller som föll, och rätta det
som går att rätta i paketet. Ändra aldrig filerna i en byggd leverans för hand, utan bygg om den.

## 3. Prova leveransen (om användaren vill)

- **Claude Code-plugin:** visa kommandona i leveransens `marketplace/README.md`
  (`claude plugin marketplace add …` och `claude plugin install …`). Kör dem bara om användaren ber om
  det, eftersom de ändrar användarens inställningar i Claude Code.
- **Copilot-ZIP:** Copilot går inte att provköra härifrån. Visa var filen ligger och hur den laddas upp.
  Det står i leveransens `README.md`.
- **Fjärr-MCP:** `kp mcp-http --export-dir <kit>/data` startar tjänsten lokalt. Starta den bara som en
  bakgrundsprocess och bara om användaren ber om det.

## 4. Redovisa

- Utgåve-ID:t och om utgåvan är granskad, delvis granskad eller en testutgåva.
- Var leveransen ligger, och resultatet av kontrollerna (OK och obs).
- Hur mottagaren installerar eller ansluter, ur leveransens README.
- Att leveransen **inte är publicerad**, och vad publiceringen innebär för den här formen.
- `kp progress -C P`, så att användaren ser vilka steg som är klara.

## 5. Publicera (bara om användaren väljer det)

Publicera aldrig i samma steg som bygget, om inte användaren uttryckligen har bett om det. Före
publiceringen:

```sh
kp check-delivery P/dist/leveranser/<utgåve-ID>/<form>
```

Kontrollera att leveransen gäller den aktuella utgåvan i `kp progress`. Är utgåvan inte granskad, eller
har paketet ändringar som inte är incheckade, säger du det och frågar om användaren ändå vill publicera.

| Form | Publiceringen |
|---|---|
| Copilot-ZIP | Användaren laddar själv upp ZIP-filen i Copilot. Du kan inte göra det härifrån. |
| Claude Code-plugin | Innehållet i `marketplace/` läggs i ett git-repo som användarna kan läsa. Fråga vilket repo. Kopiera, committa och pusha bara efter ett uttryckligt ja. |
| Fjärr-MCP, gemensam tjänst | Mappen `kit/data/<paket-id>/` lämnas till den som driver tjänsten |
| Fjärr-MCP, egen drift | `docker compose up -d --build` på organisationens server, eller en avbildning i organisationens register. Bara efter ett uttryckligt ja och med användarens egna uppgifter om var. |

När publiceringen är gjord och användaren har bekräftat den, för du in den i paketet:

```sh
kp record-publication P/dist/leveranser/<utgåve-ID>/<form> -C P --where "<repo, adress eller kanal>"
```

Filen `P/distribution/publiceringar.yaml` ska checkas in, så att nästa session ser vad som är publicerat.
För fjärr-MCP kontrollerar du efteråt att `<adress>/healthz` visar utgåve-ID:t.

## Om kommandot körs igen

En leverans byggs alltid om från utgåvan. Samma innehåll ger samma utgåve-ID. En publicering förs bara in
en gång per utgåva, form och plats.
