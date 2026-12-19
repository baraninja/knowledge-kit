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
| `search.py` | Sökningen: BM25 över fält, svenska ändelser, synonymer och sammansatta ord |
| `query.py` | Träffarna med sina förbehåll och verifieringsvyn, gemensam för MCP-servern och `kp search` |
| `snapshot.py`, `jats.py` | `kp snapshot`: källans text ur HTML, PDF och artikel-XML, och skyddet mot spärrsidor |
| `quotes.py` | `kp verify-quotes`: citaten mot textkopior av källorna, deras plats och hashen av texten |
| `agent_review.py` | `kp agent-review`: oberoende AI-granskning, skild från den mänskliga |
| `fact_types.py`, `fact_types.yaml` | `kp fact-types` och `kp basis`: färdiga uppgiftstyper och uppgifter som bygger på andra |
| `versions.py` | `kp diff` och `kp merge`: två versioner, och arbetskopior som slås ihop |
| `testing.py` | `kp test`: testfrågor, låsta jämförelsefrågor och blind bedömning av svar |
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
