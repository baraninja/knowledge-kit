# MCP-servern (`kp mcp`)

Servern är skrivskyddad och körs lokalt över stdio. Den läser bara paketets validerade export
(`dist/knowledge-export.json`) och aldrig paketfilerna direkt.

```sh
kp mcp -C <paket>                  # startar servern (används av klienten, inte för hand)
kp mcp-config -C <paket>           # torrkörning: visar posten för <paket>/.mcp.json
kp mcp-config -C <paket> --write   # skriver posten, och rör inga andra servrar i filen
kp mcp-check -C <paket> --query "…" --fact <id>   # startar servern från .mcp.json och gör riktiga MCP-anrop
kp mcp-config -C <paket> --absolute --config <fil> # en post med absoluta sökvägar, för klienter utanför paketet
```

**Posten i `.mcp.json`** är densamma på alla datorer:

```json
"kp-<paket-id>": { "type": "stdio", "command": "kp", "args": ["mcp", "-C", "${CLAUDE_PROJECT_DIR:-.}"] }
```

Claude Code startar servern i projektets mapp och sätter `CLAUDE_PROJECT_DIR` i serverns miljö, men inte i
sin egen. Därför behövs standardvärdet `:-.` när variabeln används i projektets `.mcp.json`. Filen kan
checkas in, och den som klonar paketet behöver bara ha `kp` i `PATH`. `kp mcp` expanderar själv
variabeln om en klient skickar den vidare oexpanderad.

Claude Desktop och användarens egen konfiguration startar inte servern i paketets mapp. För dem ger
`--absolute` en post med Python-tolken som har `kp` installerat och paketets absoluta sökväg.

Om kommandot körs igen med samma inställningar ändras ingenting. Finns det redan en post med samma namn
som skiljer sig, till exempel en som har ändrats för hand, lämnas den orörd och kommandot avslutas med
kod 3. Använd `--force` för att skriva över den. En post som `kp` 0.1.0–0.1.1 skrev, med en Python-sökväg
och paketets sökväg från en viss dator, byts ut automatiskt.

**Att ta en ny utgåva i bruk.** Kör `kp build`. Servern kontrollerar exportfilens ändringstid före varje
anrop och läser in filen igen när den har ändrats. Du behöver alltså inte starta om servern. Exporten
skrivs till en tillfällig fil som sedan byter namn, så servern läser aldrig en halvskriven fil.

**Dagens datum.** Servern räknar ut `needs_recheck` och `validity` vid varje anrop, utifrån dagens datum
i paketets tidszon. Den använder samma funktioner som `kp`. Med miljövariabeln `KP_TODAY=ÅÅÅÅ-MM-DD`
kan du prova ett annat datum.

## Över HTTP (`kp mcp-http`)

Samma server, med samma verktyg och svar, kan köras över streamable HTTP för en fjärrtjänst:

```sh
KP_MCP_TOKEN=<token> kp mcp-http --export-dir <mapp> --host 0.0.0.0 --port 8000
```

- **Slutpunkter.** Varje export under `<mapp>/<paket-id>/knowledge-export.json` får en egen slutpunkt,
  `/<paket-id>/mcp`. `--export <fil>` kan anges flera gånger.
- **`/healthz`** visar paketen med utgåve-ID.
- **Token.** Med `KP_MCP_TOKEN` krävs `Authorization: Bearer <token>`.
- **Utan sessioner.** Servern sparar inga sessioner och svarar med JSON.

Driftsättningsmallen kommer från `kp package remote-mcp`, som beskrivs i
[distribution.md](distribution.md).

## Fält som finns i alla svar

| Fält | Betydelse |
|---|---|
| `package_id` | Paketets ID |
| `release_id` | Utgåvan av underlaget, en hash av innehållet. Granskningswebben visar samma ID när den läser samma export. |
| `built_at` | När exporten byggdes |
| `today` | Det datum som `needs_recheck` och `validity` räknades mot |

## Verktyg

### `get_package_info()`

Visar paketets syfte, målgrupp och språk, och dess täckning (`coverage`):

- `questions`: frågorna paketet ska kunna besvara
- `in_scope` och `out_of_scope`: vad som ingår och inte ingår, med vart man hänvisas
- `refer_to`: vart andra frågor kan hänvisas

`questions` (utanför `coverage`) har varje fråga med de uppgifter och öppna frågor som besvarar den, och
ett läge: `answered`, `partly`, `unanswered` eller `not_linked` när frågan är vanlig text utan koppling.

Svaret innehåller också `topics`, `fact_types` och en sammanfattning (`summary`). Sammanfattningen har
antal per status, `needs_rereview` och `needs_recheck_today`. Dessutom finns öppna frågor
(`open_questions`), källkonflikter (`conflicts`), mallversion och motorversion.

### `search_facts(query="", topic?, type?, status?, needs_review?, limit=10)`

Sökningen letar i ID, titel, text, ämnen, strukturerat värde och uppgiftens `aliases`. Stora och små
bokstäver spelar ingen roll, och småord som "vad", "är" och "för" räknas inte. Ett eller två sökord räcker med
en träff. Vid längre frågor måste hälften av orden matcha, dock högst tre. Ett ord matchar:

- helt eller som en del av ett ord
- efter att en vanlig svensk ändelse har tagits bort (helgdagarna – helgdag)
- genom en grupp i manifestets `search_aliases`
- med lägre vikt, när ordet och ett ord i uppgiften har samma efterled och var sin förled
  (lönekostnader – personalkostnader)

**Rangordningen** (från motor 0.1.10) följer BM25. Ett ord som bara finns i några få uppgifter väger mer än ett som
finns i nästan alla. En träff i titeln eller i `aliases` väger mer än en i texten, ett exakt ord mer än en del av ett
ord, och ordet självt mer än en synonym. En uppgiftstyp kan få högre vikt med `search_weight` i manifestet.

Svaret innehåller `query`, `filters`, `total` och `results[]`. Varje träff har:

- `id`, `title`, `type`, `topics` och `statement`
- `sources[]` med `source` och `locator`
- `verification` (se nedan)

En träff har dessutom de förbehåll som gäller den, så att en klient som bara söker inte missar dem:

- `value`: de fält i det strukturerade värdet som typens `search_fields` anger. Utan `search_fields` är det alla fält
  på första nivån som är en uppräkning (`enum`) eller ja/nej i `value_schema`. `search_fields: []` stänger av det.
- `check_note`: anteckningen från källkontrollen, när källan inte bär uppgiften fullt ut
- `conflicts` och `open_questions`: ID, rubrik och läge för dem som nämner uppgiften
- `builds_on`: uppgifterna som en samlad bild bygger på
- `sources[].interest`: avsändarens eget intresse, och `sources[].assessment`: bedömningen i just den källan

`notes[]` är de källkonflikter och öppna frågor som själva sökningen träffar, högst tre. Läs dem med `get_note`.

**Tom träfflista.** Då är `total: 0`, och svaret har också `note`, `out_of_scope` och `refer_to`. En tom
träfflista betyder bara att paketet saknar uppgiften, inte att uppgiften inte finns.

**`needs_review: true`.** Ger bara uppgifter som är ändrade sedan den mänskliga granskningen eller vars
granskningsdatum har passerat.

### `get_fact(fact_id)`

Svaret innehåller:

- `fact`: `id`, `title`, `type`, `topics`, `statement`, `value` och `related`
- `citations[]`: `source`, `locator`, `quote` och `source_entry` (utgivare, titel, länk, typ, utgåva och
  när källan lästes)
- `verification` med alla fält (se nedan)
- `open_questions[]` och `conflicts[]` som gäller uppgiften
- `builds_on[]` och `used_by[]`: uppgifterna den bygger på, och de som bygger på den
- `fact.example`: ett räkneexempel med påhittade tal. Det är aldrig en uppgift ur källan.

**Okänt ID.** Servern svarar med ett verktygsfel (`isError: true`). Felet anger utgåvan och upp till tre
liknande ID:n.

### `get_source(source_id)`

Svaret innehåller:

- `source`: posten ur källregistret
- `needs_recheck`: om källans `review_by` har passerat
- `cited_by[]`: varje uppgift som hänvisar till källan, med `locator`, `quote` och `status`

**Okänt ID.** Servern svarar med ett verktygsfel (`isError: true`).

### `get_note(note_id)`

Visar en källkonflikt eller en öppen fråga i sin helhet: vad varje källa säger och var, hur konflikten är löst och
varför, eller vad som saknas för att frågan ska kunna besvaras. Ett okänt ID ger ett verktygsfel.

## `verification`

| Fält | Betydelse |
|---|---|
| `status`, `status_label` | `human_approved`, `human_disputed`, `human_unclear`, `agent_supported`, `agent_partially_supported`, `unsupported`, `source_conflict` eller `not_checked` |
| `human_approved` | Den senaste mänskliga granskningen av den aktuella versionen sa **Stämmer** |
| `needs_rereview` | Uppgiften eller dess källstöd har ändrats sedan den mänskliga granskningen, så granskningen gäller inte längre. Svaret har då också `needs_rereview_label`. |
| `needs_recheck` | Granskningsdatumet har passerat: kontrollera uppgiften mot källan igen. Det betyder inte att uppgiften har slutat gälla. |
| `review_by` | Uppgiftens eget granskningsdatum, annars det tidigaste bland dess källor |
| `validity` | `valid`, `not_yet_valid`, `expired` eller `unbounded`, räknat mot dagens datum |
| `basis`, `basis_label` | `direct`, eller `synthesis` när uppgiften sammanställer flera källhänvisningar. `basis_label` finns bara för `synthesis`. |
| `observed_on` | Finns när uppgiften beskriver läget en viss dag |
| `agent_review` | Finns när en AI-agent som inte skrev uppgiften har läst den mot källan: `ok`, `remark` eller `changed` (ändrad sedan dess). Det är aldrig en mänsklig granskning. |
| `basis_changed` | Finns när en uppgift som den här bygger på har ändrats sedan slutsatsen kontrollerades |
| `source_check` | Bara i `get_fact`: `check` ur uppgiften, alltså status, datum, vem som kontrollerade och anteckning |
| `human_review` | Bara i `get_fact`: `state`, `label`, `latest` och hela historiken (`history`). Varje post har `concerns_current_version`. |
| `fingerprint` | Bara i `get_fact`: uppgiftens aktuella fingeravtryck |

En uppgift som behöver granskas igen visas fortfarande. Den markeras med `needs_rereview` eller
`needs_recheck`, och serverns instruktioner säger att klienten ska nämna det när uppgiften återges.
