# Granskningswebben (`kp review-web`)

Det finns en enda granskningsapp för alla paket. Den ligger i motorn (`src/kpkit/review_web/`) och har
alltså samma version som reglerna. Appen läser paketets export och räknar inte ut någon granskningsstatus
själv. Det enda den räknar ut är om granskningsdatumet har passerat och om uppgiften gäller. Där använder
den samma testfall som motorn, i `tests/vectors/recheck.json`.

```sh
kp build -C <paket>
kp review-web -C <paket> [--port 8765]      # http://127.0.0.1:8765/
kp review-web -C <paket> --site <mapp>      # statisk kopia (app + export.json) att publicera senare
```

## Det här kan granskaren göra

- **Söka och filtrera.** Det går att söka i fritext och filtrera efter ämne, status och mänsklig
  granskning. Filtret *Behöver granskas igen* visar uppgifter som har ändrats sedan granskningen eller vars
  granskningsdatum har passerat. Det går också att filtrera på egna markeringar.
- **Se allt om en uppgift.** Det gäller texten, det strukturerade värdet och källorna med utgivare, länk,
  exakt plats, utgåva och citat. Texten visas med enkel Markdown: stycken, punktlistor, numrerade listor,
  fet och kursiv stil. Det syns också om uppgiften sammanställer flera källhänvisningar och om den
  beskriver läget en viss dag. Granskaren ser också källkontrollen och verifieringshistoriken, där det
  framgår om varje post gäller den aktuella versionen eller en tidigare. Dessutom visas giltighet,
  fingeravtryck, öppna frågor och källkonflikter. En direktlänk har formen `#uppgift/<id>`.
- **Markera uppgifter.** Varje uppgift kan markeras **Stämmer**, **Fel** eller **Oklart**, med en
  kommentar. Markeringarna sparas i webbläsaren (localStorage) tillsammans med uppgiftens fingeravtryck.
  Ändras uppgiften efteråt står det att markeringen gällde en tidigare version. Den markeringen
  exporteras inte.
- **Exportera och läsa in.** *Exportera bedömningar* laddar ner en `knowledge-review-export`. Exporten
  kräver att granskaren har skrivit sitt namn. *Läs in bedömningar* öppnar en sådan fil i en annan
  webbläsare.

Sidhuvudet visar utgåve-ID, när exporten byggdes och dagens datum. Utgåve-ID:t är samma som i
MCP-servern när båda läser samma export. Med `?idag=ÅÅÅÅ-MM-DD` i adressen kan du prova ett annat datum.

## Från markering till status

```sh
kp review import granskning-<paket>-<datum>.json     # torrkörning: vad kan föras in, vad behöver granskas igen
kp review import granskning-<paket>-<datum>.json --apply
kp build                                             # nästa utgåva; ladda om sidan
```

## Säkerhet

Servern lyssnar bara på 127.0.0.1. Allt innehåll från exporten sätts in som text och aldrig som HTML.
Markdown-tolken bygger listor och betoningar som element i koden, så text i en uppgift kan aldrig bli
markup.
Sidan skickas med en strikt Content-Security-Policy. Publik vägledning och chatt ingår inte.
