---
name: create-knowledge-mcp
description: Kopplar en skrivskyddad MCP-server (search_facts, get_fact, get_source, get_note, get_package_info) till ett befintligt kunskapspaket, alltså en mapp med knowledge-package.yaml. Validerar och bygger exporten, skriver en flyttbar post i paketets .mcp.json utan att dubblera eller skriva över, och provkör servern med riktiga MCP-anrop. Använd bara när användaren uttryckligen ber om att koppla, sätta upp eller provköra MCP för ett kunskapspaket, inte för andra MCP-servrar.
argument-hint: <paketsökväg>
allowed-tools: Bash(kp *) Read
---

# Koppla en MCP-server till ett kunskapspaket

Paketets sökväg: `$ARGUMENTS`. Är den tom använder du den aktuella mappen. Gör om sökvägen till en
absolut sökväg och kalla den `P` nedan. Paketet ska ha en `knowledge-package.yaml`.

Servern är densamma för alla paket. Den finns i motorn (`kp mcp`) och läser bara paketets validerade
export, `P/dist/knowledge-export.json`. Svaren beskrivs i `engine/docs/mcp.md` i knowledge-kit.

## Steg

1. **Validera och bygg.**
   ```sh
   kp validate -C P
   kp build -C P
   ```
   Om valideringen misslyckas stannar du och redovisar felen. Ändra inte paketets innehåll i det här
   kommandot.

2. **Klientkonfigurationen.** Kör först en torrkörning och skriv sedan filen:
   ```sh
   kp mcp-config -C P
   kp mcp-config -C P --write
   ```
   Kommandot lägger servern `kp-<paket-id>` i `P/.mcp.json` och rör inga andra servrar i filen. Posten
   är `kp mcp -C ${CLAUDE_PROJECT_DIR:-.}` och innehåller ingen sökväg från den här datorn. Filen kan
   därför checkas in och fungerar för alla som har `kp` installerat.
   - *finns redan med samma inställningar:* ingenting ändras. Det är det normala när kommandot körs igen.
   - *har skrivits över:* posten kom från en äldre version av `kp` och hade sökvägar från en viss dator.
     Den ersätts automatiskt. Säg det i redovisningen.
   - *skiljer sig (kod 3):* posten har ändrats, kanske för hand. Visa skillnaden och fråga användaren om
     den ska skrivas över (`--force`). Utan ett ja lämnar du den som den är.

3. **Dokumentera kopplingen i paketet.**
   ```sh
   kp connect mcp -C P
   ```
   Kommandot lägger till ett avsnitt i `P/README.md` och `dist/` i `.gitignore`, men bara om de saknas.
   Ett befintligt avsnitt lämnas orört, även om det har redigerats.

4. **Provkör med riktiga MCP-anrop.** Använd ett ord ur en av paketets uppgifter som sökord:
   ```sh
   kp mcp-check -C P --query "<sökord>"
   ```
   Kommandot startar servern som en klient gör och anropar alla fyra verktygen. Det kontrollerar också
   att ett okänt ID ger ett verktygsfel och att en tom träfflista har en förklaring. Om kommandot klagar
   på att modulen `mcp` saknas installerar du motorn med MCP-tillägget
   (`uv tool install --force --editable "<knowledge-kit>/engine[mcp]"`) och kör om.

## Redovisa

Redovisa följande för användaren:

- Serverns namn, konfigurationsfilen och vad som hände med den (tillagd, oförändrad eller lämnad orörd).
- Resultatet av `kp mcp-check`: utgåve-ID, verktyg och ett exempel på ett svar.
- **Att aktivera servern.** Starta Claude Code i `P` och godkänn projektservern, eller öppna `/mcp`.
- **I andra projekt eller i Claude Desktop** behövs absoluta sökvägar, eftersom de klienterna inte
  startar servern i paketet. `kp mcp-config -C P --absolute --config <fil>` skriver en sådan post, och
  `claude mcp add --scope user kp-<id> -- kp mcp -C P` lägger till den för användaren. Gör inte det
  själv utan att användaren ber om det.
- **En ny utgåva.** Efter en ändring räcker det att köra `kp build -C P`. Servern läser den nya exporten
  vid nästa anrop, utan omstart.
- Att servern är skrivskyddad, körs lokalt och inte är publicerad. Ska andra använda den, som ett
  Claude Code-plugin eller en fjärrtjänst, görs det med `/distribute-knowledge-package P`.
- Nästa steg enligt `kp progress -C P`.

## Om kommandot körs igen

Steg 1 bygger exporten på nytt, men utgåve-ID:t ändras bara om innehållet har ändrats. Steg 2 och 3
ändrar ingenting som redan finns, och steg 4 provkör servern igen.
