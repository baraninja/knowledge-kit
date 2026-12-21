# knowledge-kit

**Svenska** · [English](README.en.md)

En verktygslåda för källbelagda kunskapspaket. Ett kunskapspaket samlar uppgifter om ett avgränsat
ämne, och varje uppgift har en exakt källhänvisning, ett granskningsdatum och en spårbar
granskningsstatus. Arbetssättet kommer från ett tidigare projekt med källbelagd vägledning om
arbetstillstånd.

| Del | Plats |
|---|---|
| Motorn `kp`: validering, regler, export, granskningsimport, MCP-server och granskningswebb | `engine/` |
| Mallen, som kan bli ett GitHub Template Repository | [knowledge-package-template](https://github.com/baraninja/knowledge-package-template) (eget repo) |
| Skills: `/create-knowledge-package`, `/create-knowledge-review-web`, `/create-knowledge-mcp`, `/distribute-knowledge-package`, `/maintain-knowledge-package` | `skills/` |
| Ett testskript för hela granskningscykeln, med MCP och webben | `scripts/e2e_review_cycle.py` |

Mallen ligger i ett eget repo, eftersom ett Template Repository måste ha mallen i repots rot.

## Från idé till leverans

```text
/create-knowledge-package   →  underlag med källor, frågor och ämnesskill     (ingången, och för att fortsätta)
/create-knowledge-review-web →  en sakkunnig granskar; kp review import för in bedömningarna
/create-knowledge-mcp        →  MCP-server för Claude Code i paketet
/distribute-knowledge-package →  Copilot-ZIP, Claude Code-plugin eller fjärr-MCP, byggd och kontrollerad
                                 publicering som ett eget steg
/maintain-knowledge-package  →  uppgifterna kontrolleras mot källorna igen, manuellt eller schemalagt;
                                 ändringar blir förslag för sakkunnig granskning
```

`kp progress -C <paket>` visar när som helst vilka steg som är klara och vad som är nästa steg. Läget
läses ur paketet, så arbetet kan fortsätta i en ny Claude Code-session eller av en annan person. Se
[snabbstarten](docs/snabbstart.md). Hur ett paket hålls aktuellt står i [underhåll](docs/underhall.md).

## Installera

Du behöver [uv](https://docs.astral.sh/uv/) och git. Klona båda repona bredvid varandra:

```sh
git clone https://github.com/baraninja/knowledge-kit.git
git clone https://github.com/baraninja/knowledge-package-template.git
cd knowledge-kit
```

| | macOS och Linux | Windows (PowerShell) |
|---|---|---|
| Installera | `./install.sh` | `pwsh -File install.ps1` |
| Avinstallera | `./uninstall.sh` | `pwsh -File uninstall.ps1` |

Skriptet installerar `kp` med MCP-servern via `uv tool`, sparar mallens sökväg och länkar in skillsen i
`~/.claude/skills`. På Windows blir länkarna katalogkopplingar, som inte kräver administratörsrätt.
Git Bash kan inte göra länkarna, så använd PowerShell där. Ligger mallen någon annanstans anger du
sökvägen: `./install.sh <mallens-sökväg>` eller `install.ps1 -Template <sökväg>`. Avinstallationen tar
bort länkarna och `kp`, men rör inga paket.

Behöver du bara motorn, till exempel i CI, räcker
`uv tool install "git+https://github.com/baraninja/knowledge-kit@v0.1.11#subdirectory=engine"`.

Skriptet kan köras igen utan att något dubbleras. En befintlig skill med samma namn som inte är vår
länk lämnas orörd. Starta en ny Claude Code-session för att se kommandona.

**Vem som kan köra skillsen.** `/create-knowledge-package` körs bara när du själv skriver kommandot
(`disable-model-invocation: true`), eftersom den hämtar källor, skriver många filer och tar tid. I en
körning utan gränssnitt startar du den med `claude -p "/create-knowledge-package …"`.
`/create-knowledge-mcp`, `/create-knowledge-review-web` och `/distribute-knowledge-package` kan också
köras av Claude när du uttryckligen ber om att koppla MCP, granskningswebben eller göra en leverans. De
ändrar bara paketet och dess `dist/`, ger samma resultat när de körs igen och publicerar ingenting utan
att du ber om det. `/maintain-knowledge-package` kan köras av Claude när du ber om underhåll eller
källkontroll, och av ett schemalagt jobb. Den ändrar bara datum utan att fråga, och bara där källstödet är
verifierat. Allt annat blir förslag.

## Kommandona

```text
/create-knowledge-package <målkatalog> ämne="…" målgrupp="…" avgränsning="…" källor="url …" [mallversion=<tagg>] [mall=<sökväg>] [id=…]
/create-knowledge-mcp <paketsökväg>
/create-knowledge-review-web <paketsökväg> [port=8765]
/distribute-knowledge-package <paketsökväg> [form=copilot|claude-plugin|fjärr-mcp] [publicera]
/maintain-knowledge-package <paketsökväg> [schemalagd] [max-källor=N] [käll-, uppgifts- eller bevaknings-ID]
```

| Kommando | Resultat | Om det körs igen |
|---|---|---|
| `create-knowledge-package` | Ett paket från mallen med `template_version` och `template_source`, frågor kopplade till sina svar och uppgiftstyper i manifestet, källor med textkopior, uppgifter med exakta källhänvisningar, öppna frågor och källkonflikter, och en README för paketet. Dessutom en ämnesskill i `.claude/skills/<id>/`, som Claude Code ber dig godkänna. Därefter validering, kontroll av citaten, export och en redovisning av täckningen. | `kp new` gör ingenting. Skillen fortsätter bara med det som saknas. |
| `create-knowledge-mcp` | En export, servern `kp-<id>` i paketets `.mcp.json`, ett avsnitt i README och en provkörning med riktiga MCP-anrop (`kp mcp-check`). Posten innehåller inga sökvägar från datorn och kan checkas in. | Konfigurationen ändras inte. En post som har ändrats för hand lämnas orörd, om du inte ger `--force`. En post från en äldre `kp`, med sökvägar från en viss dator, byts ut. |
| `create-knowledge-review-web` | En export, ett avsnitt om granskning i README, en rad i `.gitignore`, en provkörning (`kp review-web --check`) och, om du ber om det, webben startad lokalt. För in en sakkunnigs granskning efter en torrkörning. | README och `.gitignore` ändras inte. |
| `distribute-knowledge-package` | En leverans av den aktuella utgåvan i vald form, i `dist/leveranser/<utgåva>/`, med maskinella kontroller. Publicerar bara om du väljer det, och för då in publiceringen i paketet. | Leveransen byggs om från samma utgåva. En publicering förs in en gång. |
| `maintain-knowledge-package` | Källor valda efter granskningsdatum och bevakningspunkter, en agent per källa som jämför uppgifterna med källans text, nya kontrolldatum där källstödet är verifierat (`kp recheck import`), förslag för ändringar i sak, en rapport i `maintenance/` och, om det är inställt, en utkast-PR. | Källor som redan är kontrollerade kommer inte med i kön förrän deras granskningsdatum närmar sig igen. |

MCP-servern och granskningswebben kan kopplas in var för sig. Båda läser samma export och använder
samma regler i motorn.

## Motorn `kp` i korthet

```sh
kp new <katalog> [--ref <tagg>]          kp validate | build | status | show <id> | search "<fråga>"
kp progress [--json]                     kp topic-skill [--target package|plugin|copilot|remote]
kp package copilot|claude-plugin|remote-mcp   kp check-delivery <leverans> [--docker]
kp record-publication <leverans> --where "…"  kp mcp-http [--export-dir <mapp>] [--port N]
kp verify-quotes [--allow-missing]       kp review import <fil> [--apply]
kp review-web [--port N | --check | --site <mapp>]
kp mcp | mcp-config [--write] [--absolute] | mcp-check
kp connect mcp|review-web                kp config get|set template-dir <sökväg>
kp snapshot <käll-id> [--url|--file|--doi]   kp upgrade-template [--ref <tagg>] [--apply]
kp recheck queue | brief <källa> | import <fil> [--apply] [--markdown]
```

Till större paket och flera agenter, alla valfria:

```sh
kp fact-types [<namn> …] [--add]         # färdiga uppgiftstyper: forskning, mått, rättsregel, samlad bild
kp agent-review queue | import <fil> | status   # oberoende AI-granskning, skild från den mänskliga
kp basis [<id>] [--record]               # uppgifter som bygger på andra uppgifter, och om underlaget har ändrats
kp diff <tagg|mapp>                      # nya, ändrade och borttagna uppgifter mellan två versioner
kp merge <kopia> … [--base <tagg|mapp>] [--apply]   # arbetskopior från parallella agenter
kp test run | lock | questions | blind | tally      # testfrågor och låsta jämförelsefrågor
```

Mer finns i `engine/README.md`, `engine/docs/mcp.md`, `engine/docs/review-web.md`,
`engine/docs/distribution.md`, `docs/stora-paket.md` och mallens `FORMAT.md`. Vad som är nytt och vad
befintliga paket behöver göra står i [CHANGELOG.md](CHANGELOG.md).

## Tester

```sh
cd engine && uv run --extra mcp --group browser pytest && node --test "tests/js/*.test.mjs"
uv run --project engine --extra mcp --group browser python scripts/e2e_review_cycle.py <paket> <uppgifts-id> <arbetskatalog>
```

## Att förvalta verktygslådan

- **Tre versionsnummer.** Mallversionen (`TEMPLATE_VERSION` och en git-tagg i mallen), motorversionen
  (`engine/pyproject.toml`) och schemaversionen (`schema_version` och `schemas/`). Varje paket anger
  vilka motorversioner det fungerar med (`engine: ">=0.1.3,<0.2"`). Höj schemaversionen bara när gamla
  paket inte längre validerar, och skriv i så fall en migrering. Nya, frivilliga fält läggs till utan
  att höja schemaversionen, men paket som använder dem behöver en motor som känner till dem.
- **En ny mallversion** blir till när du committar i mallen och sätter en tagg (`git tag -a v0.3.0`).
  `kp new` använder den senaste taggen. Paket som redan finns uppdateras inte automatiskt.
- **Fingeravtrycket och utgåve-ID:t är kontrakt.** Om du ändrar vad som ingår i dem (`rules.py`)
  behöver alla befintliga mänskliga granskningar göras om. Undvik det, eller höj exportformatet.
- **Windows och Linux testas i CI.** Både testerna och installationsskripten körs på Ubuntu och Windows
  vid varje push.
- **Reglerna finns bara i motorn.** Webbappen räknar bara ut datum, och då med samma testfall
  (`tests/vectors/recheck.json`). Lägg nya regler i `rules.py` och skicka resultatet via exporten.
- **Verktygslådan publicerar ingenting själv.** `kp package` bygger och kontrollerar leveranser, och
  fjärr-MCP-kitet är en mall för drift. Var och hur något publiceras bestämmer organisationen, och
  `kp record-publication` för in beslutet i paketet.

## Bidra

Bidrag är välkomna. Läs [CONTRIBUTING.md](CONTRIBUTING.md) innan du öppnar en pull request.

## Licens

Verktygslådan har licensen [Apache-2.0](LICENSE). Mallen har en egen licens, CC0, så att den som skapar
ett paket själv väljer licens för sitt innehåll.
