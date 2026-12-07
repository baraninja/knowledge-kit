---
name: create-knowledge-review-web
description: Kopplar den gemensamma granskningswebben till ett befintligt kunskapspaket, alltså en mapp med knowledge-package.yaml. Bygger exporten, dokumenterar granskningsflödet i paketet och provkör webben lokalt. Granskaren markerar Stämmer, Fel eller Oklart, och bedömningarna förs in med en import som torrkörs först. Använd bara när användaren uttryckligen ber om att granska ett kunskapspaket eller sätta upp granskningswebben för det.
argument-hint: <paketsökväg> [port=8765]
allowed-tools: Bash(kp *) Bash(curl -s http://127.0.0.1:*) Read
---

# Koppla granskningswebben till ett kunskapspaket

Argument: `$ARGUMENTS`. Det första ordet är paketets sökväg. Är det tomt använder du den aktuella
mappen. Gör om sökvägen till en absolut sökväg och kalla den `P` nedan. `port=` väljer port, och
standard är 8765.

Appen är densamma för alla paket. Den finns i motorn (`kp review-web`) och läser paketets export.
Beskrivningen finns i `engine/docs/review-web.md` i knowledge-kit. Publik vägledning och chatt ingår inte.

## Steg

1. **Validera och bygg.**
   ```sh
   kp validate -C P
   kp build -C P
   ```
   Om valideringen misslyckas stannar du och redovisar felen.

2. **Dokumentera granskningsflödet i paketet.**
   ```sh
   kp connect review-web -C P
   ```
   Kommandot lägger till avsnittet *Granskning* i `P/README.md` och `granskning-*.json` i `.gitignore`,
   men bara om de saknas. Ett befintligt avsnitt lämnas orört.

3. **Provkör webben.**
   ```sh
   kp review-web -C P --check
   ```
   Kommandot tar några sekunder och avslutas av sig självt. Det startar webben på en ledig port, hämtar sidan och `export.json`, jämför
   utgåve-ID:t med exporten och stänger sedan. Resultatet ska vara `"ok": true`.

4. **Starta webben för användaren**, men bara om användaren har bett om att få granska nu, och bara i
   en interaktiv session. Kör den som en **bakgrundsprocess**, så att sessionen inte låses:
   ```sh
   kp review-web -C P --port <port>
   ```
   Om porten är upptagen provar du nästa port. Kontrollera att servern svarar med
   `curl -s http://127.0.0.1:<port>/export.json` och att `release_id` är detsamma som i
   `P/dist/knowledge-export.json`. I en körning utan gränssnitt (`claude -p`), eller när du kör skillen
   som en del av ett större uppdrag, startar du inte servern. Ge i stället kommandot till användaren.
   Annars väntar körningen på servern.

## Föra in en granskning

Ber användaren om att föra in en sakkunnigs granskning, eller visar `kp progress -C P` att en
granskningsfil (`granskning-*.json`) i paketmappen inte är införd, gör du så här:

1. `kp review import <fil> -C P`: en torrkörning. Visa vad som förs in, vad som redan finns och vad som
   gäller en äldre version av en uppgift. Visa också **granskarens namn** ur filen och be användaren
   bekräfta att det är den sakkunniga som har granskat. Står det något annat, till exempel att det är en
   test, säger du det tydligt innan något förs in.
2. Kör samma kommando med `--apply` först när användaren har sagt ja, och sedan `kp build -C P`.
3. Visa `kp progress -C P`. Uppgifter som markerats **Fel** eller **Oklart** rättas med
   `/create-knowledge-package P` och granskas sedan igen. När alla är godkända kan paketet levereras med
   `/distribute-knowledge-package P`.

Du skriver aldrig själv i `reviews/` och hittar aldrig på en bedömning.

## Redovisa

Redovisa följande för användaren:

- Adressen (`http://127.0.0.1:<port>/`) och utgåve-ID:t. En direktlänk till en uppgift har formen
  `#uppgift/<id>`.
- **Granskningsflödet:**
  1. Skriv ditt namn som granskare.
  2. Markera **Stämmer**, **Fel** eller **Oklart**, gärna med en kommentar. Markeringarna sparas i
     webbläsaren.
  3. Välj *Exportera bedömningar*.
  4. Läs in filen med `kp review import <fil> -C P`. Det är en torrkörning som visar vad som kan föras
     in och vad som behöver granskas igen.
  5. Kör samma kommando med `--apply` och sedan `kp build -C P`.
  6. Ladda om sidan. Den nya statusen och det nya utgåve-ID:t syns, och samma ID syns i MCP-servern
     om den är kopplad.
- Bara en bedömning **Stämmer** som matchar den aktuella versionen ger status som mänskligt godkänd.
  **Fel** och **Oklart** sparas i historiken. Om uppgiften eller dess källstöd ändras efter granskningen
  flaggas den för ny granskning. En upprepad import ändrar ingenting.
- **Senare publicering.** `kp review-web -C P --site <mapp>` skriver en statisk kopia med appen och
  `export.json`. Publicera ingenting utan att användaren ber om det.
- Nästa steg enligt `kp progress -C P`.

## Om kommandot körs igen

Exporten byggs på nytt, men utgåve-ID:t ändras bara om innehållet har ändrats. README och `.gitignore`
ändras inte. Webben startas igen om användaren har bett om det.
