# MCP-servern (`kp mcp`)

Servern är skrivskyddad och körs lokalt över stdio. Den läser bara paketets validerade export
(`dist/knowledge-export.json`) och aldrig paketfilerna direkt.

```sh
kp mcp -C <paket>                  # startar servern (används av klienten, inte för hand)
kp mcp-config -C <paket>           # torrkörning: visar posten för <paket>/.mcp.json
kp mcp-config -C <paket> --write   # skriver posten, och rör inga andra servrar i filen
kp mcp-check -C <paket> --query "…" --fact <id>   # startar servern och gör riktiga MCP-anrop
```

Om servern körs igen med samma inställningar ändras ingenting. Finns det redan en post med samma namn
som skiljer sig, till exempel en som har ändrats för hand, lämnas den orörd och kommandot avslutas med
kod 3. Använd `--force` för att skriva över den.

**Att ta en ny utgåva i bruk.** Kör `kp build`. Servern kontrollerar exportfilens ändringstid före varje
anrop och läser in filen igen när den har ändrats. Du behöver alltså inte starta om servern. Exporten
skrivs till en tillfällig fil som sedan byter namn, så servern läser aldrig en halvskriven fil.

**Dagens datum.** Servern räknar ut `needs_recheck` och `validity` vid varje anrop, utifrån dagens datum
i paketets tidszon. Den använder samma funktioner som `kp`. Med miljövariabeln `KP_TODAY=ÅÅÅÅ-MM-DD`
kan du prova ett annat datum.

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

Svaret innehåller också `topics`, `fact_types` och en sammanfattning (`summary`). Sammanfattningen har
antal per status, `needs_rereview` och `needs_recheck_today`. Dessutom finns öppna frågor
(`open_questions`), källkonflikter (`conflicts`), mallversion och motorversion.

### `search_facts(query="", topic?, type?, status?, needs_review?, limit=10)`

Sökningen letar i ID, titel, text, ämnen, typ och strukturerat värde. Stora och små bokstäver spelar
ingen roll. Ett eller två sökord räcker med en träff. Vid längre frågor måste minst hälften av orden
matcha. Träffar i titeln rankas högre.

Svaret innehåller `query`, `filters`, `total` och `results[]`. Varje träff har:

- `id`, `title`, `type`, `topics` och `statement`
- `sources[]` med `source` och `locator`
- `verification` (se nedan)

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

**Okänt ID.** Servern svarar med ett verktygsfel (`isError: true`). Felet anger utgåvan och upp till tre
liknande ID:n.

### `get_source(source_id)`

Svaret innehåller:

- `source`: posten ur källregistret
- `needs_recheck`: om källans `review_by` har passerat
- `cited_by[]`: varje uppgift som hänvisar till källan, med `locator`, `quote` och `status`

**Okänt ID.** Servern svarar med ett verktygsfel (`isError: true`).

## `verification`

| Fält | Betydelse |
|---|---|
| `status`, `status_label` | `human_approved`, `human_disputed`, `human_unclear`, `agent_supported`, `agent_partially_supported`, `unsupported`, `source_conflict` eller `not_checked` |
| `human_approved` | Den senaste mänskliga granskningen av den aktuella versionen sa **Stämmer** |
| `needs_rereview` | Uppgiften eller dess källstöd har ändrats sedan den mänskliga granskningen, så granskningen gäller inte längre. Svaret har då också `needs_rereview_label`. |
| `needs_recheck` | Granskningsdatumet har passerat: kontrollera uppgiften mot källan igen. Det betyder inte att uppgiften har slutat gälla. |
| `review_by` | Uppgiftens eget granskningsdatum, annars det tidigaste bland dess källor |
| `validity` | `valid`, `not_yet_valid`, `expired` eller `unbounded`, räknat mot dagens datum |
| `source_check` | Bara i `get_fact`: `check` ur uppgiften, alltså status, datum, vem som kontrollerade och anteckning |
| `human_review` | Bara i `get_fact`: `state`, `label`, `latest` och hela historiken (`history`). Varje post har `concerns_current_version`. |
| `fingerprint` | Bara i `get_fact`: uppgiftens aktuella fingeravtryck |

En uppgift som behöver granskas igen visas fortfarande. Den markeras med `needs_rereview` eller
`needs_recheck`, och serverns instruktioner säger att klienten ska nämna det när uppgiften återges.
