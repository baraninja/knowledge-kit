# Bidra till knowledge-kit

Tack för att du vill bidra. Öppna gärna ett ärende först om ändringen är större än en rättelse, så att vi
kan stämma av riktningen innan du lägger tid på den.

## Kom igång

```sh
git clone https://github.com/baraninja/knowledge-kit.git
cd knowledge-kit/engine
uv sync --extra mcp --group browser
uv run playwright install chromium
```

## Innan du öppnar en pull request

```sh
cd engine
uv run --extra mcp --group browser pytest      # motor, MCP över stdio och granskningswebben i Chromium
node --test "tests/js/*.test.mjs"               # webbappens datumregler mot samma testfall som Python
uvx ruff check .
```

Samma kontroller körs automatiskt för varje pull request, på både Ubuntu och Windows. Där körs också
installationsskripten (`install.sh` och `install.ps1`). Testerna som läser mallen behöver
`knowledge-package-template` bredvid `knowledge-kit`.

## Regler för koden

- **Reglerna finns bara i motorn.** Validering, granskningsstatus, fingeravtryck och utgåve-ID hör hemma
  i `engine/src/kpkit/rules.py` och `validate.py`. MCP-servern och granskningswebben visar bara det som
  står i exporten. Webbappen räknar bara ut datum, och då med testfallen i `tests/vectors/recheck.json`.
- **Fingeravtrycket och utgåve-ID:t är kontrakt.** En ändring av vad som ingår i dem gör att alla
  befintliga mänskliga granskningar behöver göras om. Ändra dem bara tillsammans med en ny version av
  exportformatet, och beskriv det i pull requesten.
- **Schemaändringar** som gör att befintliga paket inte längre validerar kräver en ny schemaversion och
  en beskrivning av hur paketen migreras.
- **Granskningsposter läggs bara till.** Ingen kod får ändra eller ta bort filer i ett pakets `reviews/`.
- **Användartexter skrivs på svenska**, med klarspråk. Koden och kommentarerna skrivs på engelska.
- **Filer och processer läses och skrivs som UTF-8**, uttryckligen (`encoding="utf-8"`), så att svenska
  tecken blir rätt på Windows.
- **Nya beteenden behöver tester.** Gäller ändringen MCP-servern eller granskningswebben ska testet gå
  genom det riktiga gränssnittet: stdio-anrop respektive Chromium.

## Licens för bidrag

Projektet har licensen Apache-2.0. Enligt avsnitt 5 i licensen omfattas det du bidrar med av samma
licens, om du inte uttryckligen skriver något annat.

## Säkerhetsproblem

Rapportera säkerhetsproblem via GitHubs funktion för privata säkerhetsrapporter (*Security* → *Report a
vulnerability*) i stället för i ett öppet ärende.
