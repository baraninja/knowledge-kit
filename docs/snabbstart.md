# Snabbstart: från kloning till en första testbar leverans

För en kommun, en region eller en annan organisation som vill ta fram ett källbelagt kunskapspaket och
lämna det till sina användare. Räkna med en förmiddag för ett litet paket.

## 1. Installera (en gång per dator)

Du behöver [uv](https://docs.astral.sh/uv/), git och [Claude Code](https://claude.com/claude-code).

```sh
git clone https://github.com/baraninja/knowledge-kit.git
git clone https://github.com/baraninja/knowledge-package-template.git
cd knowledge-kit
./install.sh                     # Windows (PowerShell): pwsh -File install.ps1
kp --version
```

Starta en ny Claude Code-session efteråt, så att de fem kommandona syns.

## 2. Skapa paketet

Starta Claude Code i den mapp där paketet ska ligga och skriv:

```text
/create-knowledge-package ./mitt-paket ämne="…" målgrupp="…" avgränsning="…" källor="https://… https://…" organisation="Exempelkommunen"
```

Skillen skapar paketet från mallen och hämtar källornas egen text, även PDF, med `kp snapshot`. Den
skriver 5–15 uppgifter med exakta källhänvisningar och citat, kontrollerar citaten mot textkopiorna och
bygger en första utgåva. Alla uppgifter är då kontrollerade av en AI-agent, men inte granskade av en
människa. Ange startsidor som källor. Skillen följer länkarna till de sidor och dokument som behövs.

## 3. Se var arbetet står

```sh
kp progress -C ./mitt-paket
```

Kommandot visar vilka steg som är klara och vad som är nästa steg. Du kan sluta efter vilket steg som
helst. Starta en ny Claude Code-session i paketmappen och skriv `/create-knowledge-package` för att
fortsätta där arbetet slutade.

## 4. Granskning av en sakkunnig

```text
/create-knowledge-review-web ./mitt-paket
```

1. Den sakkunniga öppnar granskningswebben, markerar varje uppgift **Stämmer**, **Fel** eller
   **Oklart** och väljer *Exportera bedömningar*.
2. Spara filen i paketmappen som `granskning-<namn>.json`. `kp progress` ser då att den inte är införd.
3. Be Claude föra in granskningen. Claude visar då först en torrkörning och granskarens namn. Du kan
   också köra kommandona själv:

   ```sh
   kp review import granskning-<namn>.json -C ./mitt-paket            # torrkörning
   kp review import granskning-<namn>.json -C ./mitt-paket --apply
   kp build -C ./mitt-paket
   ```

4. Uppgifter som markerats Fel eller Oklart rättas med `/create-knowledge-package ./mitt-paket` och
   granskas igen.

## 5. MCP i Claude Code (valfritt)

```text
/create-knowledge-mcp ./mitt-paket
```

## 6. En första testbar leverans

```text
/distribute-knowledge-package ./mitt-paket form=copilot
```

Andra former är `form=claude-plugin` och `form=fjärr-mcp`. Leveransen byggs från den aktuella utgåvan
och kontrolleras maskinellt. Den hamnar i `mitt-paket/dist/leveranser/<utgåve-ID>/`, med en README om
hur den installeras. Före granskningen blir den en *testutgåva*, och ämnesskillen säger det i varje svar.

| Form | Så provar ni |
|---|---|
| Copilot-ZIP | Ladda upp ZIP-filen i Copilot Chat: Agenter > Fler agenter > Lägg till > Ladda upp skill |
| Claude Code-plugin | `claude plugin marketplace add <leverans>/marketplace` och `claude plugin install <paket-id>@<paket-id>-katalog`. Mottagaren behöver uv. Motorn hämtas från GitHub vid första starten. |
| Fjärr-MCP | `docker compose up -d --build` i `<leverans>/kit`, och anslut med `connect/claude-code.mcp.json` |

Utgåve-ID:t står i leveransen och i varje svar från MCP-servern. Det visar exakt vilket innehåll
användarna får.

## 7. Publicera, när ni är redo

Publiceringen är ett eget steg som ni väljer: `/distribute-knowledge-package ./mitt-paket publicera`.
Då kontrolleras leveransen igen, och publiceringen förs in i `distribution/publiceringar.yaml`. Checka in
paketet i git, så att det syns vilken utgåva som är publicerad och var.

## 8. Håll paketet aktuellt

`/maintain-knowledge-package ./mitt-paket` kontrollerar uppgifterna mot källorna igen när granskningsdatumen
närmar sig. Den kan också köras schemalagt. Se [underhåll](underhall.md).
