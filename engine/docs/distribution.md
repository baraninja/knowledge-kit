# Leveranser (`kp package`)

En leverans är en utgåva av ett kunskapspaket i en form som mottagaren kan installera eller ansluta
till. `kp package` validerar paketet, bygger exporten (`dist/knowledge-export.json`), kopierar exakt den
filen till leveransen och kontrollerar resultatet. Publiceringen är ett eget steg.

```sh
kp progress -C <paket>                                # var arbetet står och vad som är nästa steg
kp package copilot -C <paket>                         # Copilot-ZIP
kp package claude-plugin -C <paket> [--runner kp]     # Claude Code-plugin med lokal MCP
kp package claude-plugin -C <paket> --mcp-url <url>   # Claude Code-plugin mot en fjärr-MCP
kp package remote-mcp -C <paket> [--url <url>] [--docker]
kp check-delivery <leverans>                          # kontrollera igen, till exempel före publicering
kp record-publication <leverans> -C <paket> --where "<var>"
kp mcp-http --export-dir <mapp> [--host 0.0.0.0] [--port 8000]
```

Leveranserna hamnar i `dist/leveranser/<utgåve-ID>/<form>/`, med `leverans.json` och `kontroll.json`:

- `leverans.json` anger utgåvan, granskningsläget, git-commit och kontrollsumman för varje fil.
- `kontroll.json` har resultatet av kontrollerna.

Det som publiceras får inte visa något om datorn där leveransen byggdes. `release.json` anger därför
commit och, om repot har en, adressen till `origin` utan användarnamn eller token, men aldrig en lokal
sökväg. En kontroll i varje form letar efter hemkatalogens och paketmappens sökväg i alla filer som
publiceras.

`--require-reviewed` bygger bara när alla uppgifter är granskade och godkända av en människa. Annars blir
leveransen en *testutgåva*, och ämnesskillen säger det i varje svar.

## Samma utgåva överallt

| Var | Utgåve-ID:t |
|---|---|
| Exporten | `release_id` |
| Ämnesskillen | Raden *Utgåva …* i `SKILL.md` |
| `release.json` | `release_id` och `export_sha256` |
| MCP-servern | `release_id` i varje svar |
| Fjärrtjänsten | `/healthz` |

Utgåve-ID:t är en hash av paketets innehåll, granskningarna inräknade. Samma innehåll ger alltid samma
ID.

## Copilot-ZIP

```text
<paket-id>-<utgåva>.zip
├── SKILL.md                     ämnesskillen (name, description), högst 20 000 tecken
└── references/
    ├── kunskap.md               alla uppgifter med status, granskningsdatum och källhänvisningar
    ├── kallor.md                källregistret
    ├── oppna-fragor.md          öppna frågor, källkonflikter och frågornas läge
    ├── knowledge-export.json    exporten, byte för byte
    └── release.json
```

Microsoft 365 Copilot läser skillen och referensfilerna, men kör ingen MCP-server och inga nätanrop.
Underlaget följer därför med som filer. Status och granskningsdatum gäller den dag utgåvan byggdes.
Skillen säger åt Copilot att själv jämföra granskningsdatumen med dagens datum.

Kontrollerna gäller Copilots regler:

- namnet: gemener, siffror och bindestreck, högst 64 tecken
- beskrivningen: högst 1 024 byte i UTF-8. Det är okänt om Copilot räknar tecken eller byte. Å, ä och ö
  tar två byte var, så byte är det säkra måttet.
- `SKILL.md` i roten, utan omslutande mapp
- bara filtyperna `.md` och `.json`
- ZIP-filen under 50 MB

Dessutom kontrolleras att varje uppgift i exporten finns i `kunskap.md`.

**Beskrivningen.** Copilot har inget `when_to_use`. Den väljer skillen bara utifrån beskrivningen, som
därför räknar upp vad skillen används till. Standardtexten innehåller:

- titeln
- en mening om vad skillen gör
- *Använd vid frågor om:* följt av ämnenas namn och orden i `search_aliases`

Hela frågor och målgruppen tas inte med, så att texten håller sig kort.

Blir den ändå för lång kortas den efter ett helt ord och slutar med "…". **Då faller kontrollen**, och
leveransen godkänns inte. Copilot ska inte välja skillen utifrån en text som har kapats på måfå. Skriv i
stället en kort `distribution.description` och `distribution.when_to_use` i manifestet:

```yaml
distribution:
  description: "Källbelagd vägledning för chefer och HR i kommunal äldreomsorg om förebyggande omställning."
  when_to_use: "KOM-KR, Omställningsfonden, förebyggande insatser, studieledighet, validering, Äldreomsorgslyftet"
```

Filen laddas upp i Copilot Chat under *Agenter > Fler agenter > Lägg till > Ladda upp skill*, eller i
Agent Builder under *Konfigurera > Skills*. Det kräver en Microsoft 365 Copilot-licens.

## Claude Code-plugin

```text
marketplace/
├── .claude-plugin/marketplace.json       katalogen <paket-id>-katalog
├── README.md
└── plugins/<paket-id>/
    ├── .claude-plugin/plugin.json         version <datum>+<utgåva>, utgivare från owner
    ├── skills/<paket-id>/SKILL.md         ämnesskillen
    ├── .mcp.json                          MCP-servern kp-<paket-id>
    └── data/                              knowledge-export.json, kunskap.md, release.json
```

MCP-servern startas på ett av tre sätt:

| Val | `.mcp.json` | Mottagaren behöver |
|---|---|---|
| standard | `uvx --from "knowledge-kit-engine[mcp] @ <motor>" kp mcp --export ${CLAUDE_PLUGIN_ROOT}/data/…` | uv |
| `--runner kp` | `kp mcp --export ${CLAUDE_PLUGIN_ROOT}/data/…` | knowledge-kit installerat |
| `--mcp-url <url>` | `{"type": "http", "url": …}` | nätåtkomst till tjänsten |

`<motor>` är som standard arkivet för knowledge-kit-taggen som motsvarar den motorversion som byggde
leveransen. Med `--engine-source` anger du en annan källa.

Kontrollen startar MCP-servern från pluginets egen `.mcp.json`, med `CLAUDE_PLUGIN_ROOT` satt som Claude
Code sätter den, och gör riktiga MCP-anrop. Finns Claude Code på datorn körs också
`claude plugin validate`.

```sh
claude plugin marketplace add ./marketplace
claude plugin install <paket-id>@<paket-id>-katalog
```

## Fjärr-MCP

```text
kit/
├── Dockerfile               python:3.13-slim, motorn från <motor>, användare utan rättigheter, /healthz
├── compose.yaml             kräver KP_MCP_TOKEN
├── data/<paket-id>/knowledge-export.json
├── connect/claude-code.mcp.json
├── connect/skills/<paket-id>/SKILL.md
├── README.md
└── release.json
```

`kp mcp-http` visar ett eller flera paket över streamable HTTP, med en slutpunkt per paket:
`/<paket-id>/mcp`. Servern är tillståndslös och svarar med JSON, så den fungerar bakom en vanlig omvänd
proxy. Med `KP_MCP_TOKEN` satt krävs `Authorization: Bearer <token>` för allt utom `/healthz`.

- **Gemensam tjänst.** Flera paket, även från olika organisationer, läggs bredvid varandra under
  `--export-dir`. En ny utgåva av ett paket läses in vid nästa anrop. Ett nytt paket kräver omstart.
- **Egen drift.** `docker compose up -d --build`, bakom organisationens HTTPS-proxy.

Kontrollen startar tjänsten lokalt och kontrollerar:

- att `/healthz` visar utgåvan
- att ett anrop utan token får svaret 401
- att riktiga MCP-anrop svarar med utgåvans ID

Med `--docker` bygger kontrollen också avbildningen och gör samma kontroller mot containern. Varje
Docker-kommando har en tidsgräns: 900 s för bygget och 120 s för att starta containern. Svarar Docker
inte i tid faller kontrollen, och containern tas bort.

## Publicering

`kp package` publicerar aldrig. Publiceringen beror på formen:

| Form | Publicering |
|---|---|
| Copilot-ZIP | Användaren laddar upp filen |
| Claude Code-plugin | Katalogen läggs i ett git-repo |
| Fjärr-MCP | Kitet driftsätts, eller paketets data lämnas till den gemensamma tjänsten |

När publiceringen är gjord för du in den med `kp record-publication`. Det går bara för en leverans som
har klarat kontrollen. Posten hamnar i `distribution/publiceringar.yaml`, som checkas in, så att
`kp progress` visar vad som är publicerat och om det gäller den aktuella utgåvan.
