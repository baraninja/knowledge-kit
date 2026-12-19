# Utvecklingsplan för motor 0.1.10 och mall 0.5.0

Underlaget är de 22 förslagen från arbetet med ett paket om sjukfrånvaro (440 uppgifter, 408 källor). Varje förslag är
bedömt för sig. Förslagen kom från ett enda paket, så frågan har varit om de löser ett allmänt problem.

## Principer

1. Ett litet paket ska inte märka att funktionerna finns. Allt nytt är frivilligt.
2. Fingeravtryck, mänskliga granskningar och utgåve-ID ändras inte för befintliga paket.
3. Motorn får inga begrepp från ett visst ämne. Paketet anger i sin uppgiftstyp vad som är viktigt.
4. Ett nytt beroende behöver ett påvisat fel som inte går att lösa utan det.
5. Det som mäter kvalitet hålls isär från det som förbättrar den.

## Överlappningar och beroenden

- **6, 8, 10 och 13** gäller samma sak: ett förbehåll som finns i paketet når inte den som läser svaret. De är lösta
  tillsammans, i sökträffen.
- **7 och 16** är båda färdiga typer. **16** behövde dessutom att motorn vet vilka fält som är uppgifts-ID. Det är också
  grunden för att varna när ett underlag ändras.
- **18 och 19** är samma mekanism: en granskning gäller ett fingeravtryck, så en rättad uppgift kommer tillbaka i kön.
- **11 och 22** är ett verktyg med två sorters filer.
- **17** behövde **11** först, eftersom en ny rangordning måste kunna mätas.
- **1, 2, 3, 5, 9 (hämtningsadress), 12 (fillås) och 15** ändrar alla `kp snapshot` och gjordes i ett sammanhang.
- **4** bygger på att textkopian har sidmarkeringar, alltså på **2** och **15**.

## Ordning

| Prio | Område | Förslag | Skäl |
|---|---|---|---|
| 1 | Källhämtning och kontroll | 1–5, 9, 12 (lås), 15 | Fel i källtexten följer med in i allt annat |
| 2 | Sökning | 17 | Det som inte hittas finns inte för användaren |
| 3 | Förbehåll och samlade bilder | 6, 8, 10, 13, 16, 20 | Fel slutsats är värre än inget svar |
| 4 | Testfrågor | 11, 22 | Behövs för att mäta 2 och 3 |
| 5 | Granskning och parallellt arbete | 12 (merge), 18, 19 | Sparar arbete i stora paket |
| 6 | Dokumentation och mall | 7, 14, 21 | Gör det övriga användbart |

## Beslut per förslag

| Nr | Förslag | Beslut | Lösning och skäl |
|---|---|---|---|
| 1 | Begripligt fel utan `pypdf` | Infört | Felet säger att `install.sh` ska köras igen. Ingen kontroll i `kp --version`, eftersom felet nu räcker. |
| 2 | Stora PDF:er | Infört | Gränsen höjs i läsaren. En sida som inte går att läsa märks ut, och resten sparas. Ingen övre versionsgräns, eftersom den skulle stänga ute säkerhetsrättningar. |
| 3 | Spärrsidor | Ändrat | En kort sida med en spärrfras stoppas. En sida som bara är kort sparas med en varning. Många lagrum och myndighetssidor är korta på riktigt, så ett stopp vid 1 000 tecken skulle träffa fel. |
| 4 | Kontroll av platsen | Infört, utökat | Både sida och paragraf. Varning som standard, fel med `--strict-places`, så att befintliga flöden inte går sönder. |
| 5 | Certifikat | Infört | `truststore`, utan egna beroenden. Saknas det används Pythons certifikat. |
| 6 | Värden i sökträffar | Infört, utökat | `search_fields`. Utan inställning följer uppräkningar och ja/nej-fält med, så befintliga paket får nyttan direkt. |
| 7 | Färdiga typer | Ändrat | `kp fact-types` i stället för i mallen. I mallen skulle alla paket få typer de inte använder. Rubrikkontrollen står i skillen. |
| 8 | Bedömning per källhänvisning | Infört | `citations[].assessment`, med paketets eget schema. Ingår inte i fingeravtrycket förrän det används. |
| 9 | Fält på källan | Infört | `interest`, `licence`, `snapshot_url`. Bara `interest` visas i träffar. |
| 10 | Påhittade räkneexempel | Infört | `example`. Det söks inte och är alltid märkt som påhittat. |
| 11 | Testfrågor | Infört | `kp test run`. Svaren bedöms av agenter eller människor, inte av motorn. Då behövs ingen modell eller nyckel i motorn. |
| 12 | Parallellt arbete | Infört | Fillås och `kp merge`. Manifestet slås inte ihop, eftersom det kräver ett omdöme. |
| 13 | Konflikter och frågor via ID | Infört | `kp show` och MCP-verktyget `get_note`. |
| 14 | Mindre saker | Infört | Mallens publika adress i manifestet, rätt motorversion i CI, ingen varning för källor i anteckningar, råd om stora paket. |
| 15 | Artiklar med tabeller | Ändrat | Artikel-XML och `--doi` via PubMed Central. Andra arkiv är inte med, eftersom de svarar olika och långsamt. Tabeller i PDF är fortfarande ren text. |
| 16 | Samlade bilder | Infört, ändrat | Färdig typ, `fact_refs` och `kp basis`. Att uppgifterna *bär* slutsatsen kan bara en läsare avgöra. |
| 17 | Skalbar sökning | Infört | BM25 utan nya beroenden. Semantisk sökning är inte med: den kräver en modell och ger olika svar över tid. |
| 18 | Oberoende AI-granskning | Infört | `agent-reviews/`, skilt från `reviews/`. Ändrar aldrig uppgiftens status. |
| 19 | Omgranskning efter rättelser | Infört | Rättade uppgifter kommer tillbaka i kön. `kp diff` listar dem. |
| 20 | Samma studie i flera källor | Infört | `study`. Varningen gäller bara sammanställningar och försvinner när anteckningen förklarar räkningen. |
| 21 | Sparade sökningar | Infört | `notes/searches.yaml`. Påverkar inte utgåve-ID:t, eftersom det är dokumentation och inte innehåll. |
| 22 | Två sorters testfrågor | Infört | Låsning med SHA256. `kp` visar bara summor för en låst fil. |

Inget förslag är avvisat i sin helhet.

## Uppskjutet

- **Semantisk sökning.** Prövas om testfrågor visar att ordsökningen inte räcker. Hela frågor som sökning är
  fortfarande svagare än sökord.
- **Tabeller ur PDF** och **fler artikelarkiv.**
- **AI-granskning i granskningswebben.** Den sakkunniga ska göra en egen bedömning och inte påverkas av maskinens. Det
  behöver prövas med granskare först.
- **Automatisk ändring av ID vid `kp merge`.** Två olika uppgifter med samma ID är en krock som en människa eller agent
  ska läsa.
