# knowledge-kit

En verktygslåda för källbelagda kunskapspaket. Ett kunskapspaket samlar uppgifter om ett avgränsat
ämne, och varje uppgift har en exakt källhänvisning, ett granskningsdatum och en spårbar
granskningsstatus. Arbetssättet kommer från ett tidigare projekt med källbelagd vägledning om
arbetstillstånd.

| Del | Plats |
|---|---|
| Motorn `kp`: validering, regler, export, granskningsimport, MCP-server och granskningswebb | `engine/` |
| Mallen, som kan bli ett GitHub Template Repository | [knowledge-package-template](https://github.com/baraninja/knowledge-package-template) (eget repo) |
| Skills: `/create-knowledge-package`, `/create-knowledge-mcp`, `/create-knowledge-review-web` | `skills/` |
| Ett testskript för hela granskningscykeln, med MCP och webben | `scripts/e2e_review_cycle.py` |

Mallen ligger i ett eget repo, eftersom ett Template Repository måste ha mallen i repots rot.

## Installera

Du behöver [uv](https://docs.astral.sh/uv/) och git. Klona båda repona bredvid varandra:

```sh
git clone https://github.com/baraninja/knowledge-kit.git
git clone https://github.com/baraninja/knowledge-package-template.git
cd knowledge-kit
./install.sh            # kp (med MCP) via uv tool, mallens sökväg, och skills som länkar i ~/.claude/skills
./uninstall.sh          # tar bort länkarna och kp, men rör inga paket
```

Ligger mallen någon annanstans anger du sökvägen: `./install.sh <mallens-sökväg>`. Behöver du bara
motorn, till exempel i CI, räcker
`uv tool install "git+https://github.com/baraninja/knowledge-kit@v0.1.1#subdirectory=engine"`.

`install.sh` kan köras igen utan att något dubbleras. En befintlig skill med samma namn som inte är vår
länk lämnas orörd. Starta en ny Claude Code-session för att se kommandona. Alla tre har
`disable-model-invocation: true`, så de körs bara när du själv skriver dem.

## Kommandona

```text
/create-knowledge-package <målkatalog> ämne="…" målgrupp="…" avgränsning="…" källor="url …" [mallversion=v0.1.0] [mall=<sökväg>] [id=…]
/create-knowledge-mcp <paketsökväg>
/create-knowledge-review-web <paketsökväg> [port=8765]
```

| Kommando | Resultat | Om det körs igen |
|---|---|---|
| `create-knowledge-package` | Ett paket från mallen med `template_version` och `template_source`, frågor och uppgiftstyper i manifestet, källor och uppgifter med exakta källhänvisningar, öppna frågor och källkonflikter. Dessutom en ämnesskill i `.claude/skills/<id>/`, som Claude Code ber dig godkänna. Därefter validering, export och en redovisning av täckningen. | `kp new` gör ingenting. Skillen fortsätter bara med det som saknas. |
| `create-knowledge-mcp` | En export, servern `kp-<id>` i paketets `.mcp.json`, ett avsnitt i README och en provkörning med riktiga MCP-anrop (`kp mcp-check`) | Konfigurationen ändras inte. En post som har ändrats för hand lämnas orörd, om du inte ger `--force`. |
| `create-knowledge-review-web` | En export, ett avsnitt om granskning i README, en rad i `.gitignore`, en provkörning (`kp review-web --check`) och webben startad lokalt | README och `.gitignore` ändras inte. |

MCP-servern och granskningswebben kan kopplas in var för sig. Båda läser samma export och använder
samma regler i motorn.

## Motorn `kp` i korthet

```sh
kp new <katalog> [--ref v0.1.0]          kp validate | build | status | show <id> | search "<fråga>"
kp review import <fil> [--apply]         kp review-web [--port N | --check | --site <mapp>]
kp mcp | mcp-config [--write] | mcp-check   kp connect mcp|review-web   kp config get|set template-dir <sökväg>
```

Mer finns i `engine/README.md`, `engine/docs/mcp.md`, `engine/docs/review-web.md` och mallens README.

## Tester

```sh
cd engine && uv run --group browser pytest && node --test "tests/js/*.test.mjs"
uv run --project engine --group browser python scripts/e2e_review_cycle.py <paket> <uppgifts-id> <arbetskatalog>
```

## Att förvalta verktygslådan

- **Tre versionsnummer.** Mallversionen (`TEMPLATE_VERSION` och en git-tagg i mallen), motorversionen
  (`engine/pyproject.toml`) och schemaversionen (`schema_version` och `schemas/`). Varje paket anger
  vilka motorversioner det fungerar med (`engine: ">=0.1,<0.2"`). Höj schemaversionen bara när gamla
  paket inte längre validerar, och skriv i så fall en migrering.
- **En ny mallversion** blir till när du committar i mallen och sätter en tagg (`git tag -a v0.2.0`).
  `kp new` använder den senaste taggen. Paket som redan finns uppdateras inte automatiskt.
- **Fingeravtrycket och utgåve-ID:t är kontrakt.** Om du ändrar vad som ingår i dem (`rules.py`)
  behöver alla befintliga mänskliga granskningar göras om. Undvik det, eller höj exportformatet.
- **Reglerna finns bara i motorn.** Webbappen räknar bara ut datum, och då med samma testfall
  (`tests/vectors/recheck.json`). Lägg nya regler i `rules.py` och skicka resultatet via exporten.
- **Webben och MCP-tjänsten publiceras inte av verktygslådan.** `kp review-web --site` ger en statisk
  kopia av webben, men var den ska ligga bestämmer du för varje paket. MCP-servern körs i dag lokalt
  över stdio. En publik tjänst kräver ett beslut om drift och transport.

## Bidra

Bidrag är välkomna. Läs [CONTRIBUTING.md](CONTRIBUTING.md) innan du öppnar en pull request.

## Licens

Verktygslådan har licensen [Apache-2.0](LICENSE). Mallen har en egen licens, CC0, så att den som skapar
ett paket själv väljer licens för sitt innehåll.
