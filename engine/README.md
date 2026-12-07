# knowledge-kit-engine (`kp`)

Den gemensamma motorn för källbelagda kunskapspaket. Den ansvarar för alla regler som flera gränssnitt
delar: validering, fingeravtryck, granskningsstatus, granskningsdatum, giltighet och utgåve-ID. Både
kommandoraden, exporten, MCP-servern och granskningsimporten använder samma kod.

```sh
uv tool install --editable .     # gör `kp` tillgängligt överallt
kp --help
```

| Modul | Innehåll |
|---|---|
| `loader.py` | Läser in paketet: manifest, källor, `facts/*.md`, anteckningar och granskningsposter |
| `rules.py` | Fingeravtryck, `review_state`, `status`, `needs_recheck`, `validity`, `release_id` och etiketter |
| `validate.py` | Schema, unika ID:n, hänvisningar, datum, uppgiftstyper (`value_schema`) och motorversion |
| `reviews.py` | Granskningsposter som bara läggs till, och import från granskningswebben |
| `export.py` | Den versionsmärkta exporten (`knowledge-package-export` 1.0), med frågorna kopplade till svaren |
| `query.py` | Sökningen och verifieringsvyn, gemensam för MCP-servern och `kp search` |
| `quotes.py` | `kp verify-quotes`: citaten mot textkopior av källorna, och hashen av texten |
| `mcp_setup.py` | Posten i `.mcp.json` och provkörningen med riktiga MCP-anrop, över stdio och HTTP |
| `http_server.py` | `kp mcp-http`: MCP över streamable HTTP för en eller flera exporter, med token och `/healthz` |
| `topic_skill.py` | Ämnesskillen, med samma svarsregler i paketet, i pluginet, i Copilot och vid fjärr-MCP |
| `distribute.py` | `kp package`: leveranserna, deras kontroller och publiceringsposterna |
| `progress.py` | `kp progress`: stegen från idé till publicerad leverans, och nästa steg |
| `recheck.py` | `kp recheck`: underhållskön, instruktionen till agenten och importen av kontrollresultat |
| `upgrade.py` | `kp upgrade-template`: paketet till en nyare mallversion, med jämförelse mot den gamla |
| `schemas/` | JSON-scheman för schemaversion 1.0 |

`tests/vectors/recheck.json` innehåller testfall för datumreglerna. Testerna i både Python och
granskningswebben kör dem, så att båda räknar likadant.

MCP-servern beskrivs i `docs/mcp.md` och granskningswebben i `docs/review-web.md`.

```sh
uv run --extra mcp pytest                          # motor och MCP (riktiga stdio-anrop)
uv run --extra mcp --group browser pytest          # även granskningswebben i Chromium (Playwright)
node --test "tests/js/*.test.mjs"                   # webbappens datumregler mot samma testfall
```
