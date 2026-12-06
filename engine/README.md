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
| `export.py` | Den versionsmärkta exporten (`knowledge-package-export` 1.0) |
| `schemas/` | JSON-scheman för schemaversion 1.0 |

`tests/vectors/recheck.json` innehåller testfall för datumreglerna. Testerna i både Python och
granskningswebben kör dem, så att båda räknar likadant.

```sh
uv run pytest
```

MCP-servern beskrivs i `docs/mcp.md` och granskningswebben i `docs/review-web.md`.

```sh
uv run pytest                          # motor, MCP (riktiga stdio-anrop)
uv run --group browser pytest          # även granskningswebben i Chromium (Playwright)
node --test "tests/js/*.test.mjs"                   # webbappens datumregler mot samma testfall
```
