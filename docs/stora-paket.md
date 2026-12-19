# Stora paket och flera agenter

Allt här är valfritt. Ett litet paket klarar sig med stegen i [snabbstarten](snabbstart.md).

## Svar som håller ihop: samlade bilder

Ett paket med många enskilda uppgifter svarar dåligt på breda frågor. Skriv då uppgifter av typen `synthesis`
(`kp fact-types synthesis --add`). En sådan uppgift svarar på en fråga, säger vad man vet och vad som är okänt, och
anger för varje slutsats vilka uppgifter den bygger på.

- `kp validate` kontrollerar att uppgifterna finns. Vilka fält som är uppgifts-ID anger typen med `fact_refs`.
- `kp basis --record` noterar underlaget när du har kontrollerat slutsatsen. Ändras en uppgift under den varnar
  `kp validate`, och klienten ser det i svaret.
- `search_weight` på typen lyfter de samlade bilderna i sökningen. Prova med `kp test run` före och efter, eftersom
  en högre vikt också kan tränga undan den uppgift som svarar på en smalare fråga.

## Evidens och förbehåll

En användare som bara läser sökträffen ska inte missa att något är ett samband, är osäkert eller är omtvistat. Därför
följer förbehållen med: fälten i `search_fields`, anteckningen från källkontrollen, källkonflikter, öppna frågor och
avsändarens intresse. Har en översikt olika säkerhet för olika utfall anger du den per källhänvisning, i `assessment`.

## Flera agenter samtidigt

| Arbete | Så undviks krockar |
|---|---|
| Hämta källor | `kp snapshot` kan köras samtidigt i samma mapp. Loggen skrivs av en i taget. |
| Skriva uppgifter | En kopia av paketet per agent, med eget område och ID-prefix. Sedan `kp merge`. |
| Granska | `kp agent-review queue --parts N` delar upp uppgifterna så att varje källa läses av så få agenter som möjligt. |

`kp merge` skriver ingenting om två versioner av samma uppgift har olika innehåll. Med `--base` vet kommandot vilken
sida som har ändrat något. Manifestet, mänskliga granskningar och borttagna uppgifter slås inte ihop. Kommandot säger
till när en kopia har sådana.

## Oberoende AI-granskning

Posterna ligger i `agent-reviews/`, skilda från `reviews/`. De säger vem som läste, när och vilken version, och ändrar
aldrig en uppgifts status. En rättad uppgift kommer tillbaka i kön tills den nya versionen är läst.
`kp agent-review status` visar bedömningarna före och efter rättningen.

Verktyget kan inte veta vem som skrev en uppgift. Att granskaren är oberoende är den ansvarigas löfte.

## Testfrågor

**Utvecklingsfrågor** i `tests/fragor.yaml` används medan paketet förbättras. `kp test run` provar om sökningen hittar
rätt uppgifter.

**Jämförelsefrågor** i till exempel `tests/jamforelse/fragor.yaml` används bara för att jämföra två utgåvor. Lås filen
med `kp test lock`. Ändras den säger `kp test run` ifrån. Den som förbättrar paketet ska inte läsa den, så `kp` visar
bara summor för en låst fil.

Så jämförs två utgåvor:

```sh
kp test questions --file <frågor> --out arbete --parts 4        # bara id och fråga, till agenterna som svarar
# varje agent svarar i Markdown, med rubriken "## <id>" före varje svar, en omgång per utgåva
kp test blind --file <frågor> --a gammal/*.md --b ny/*.md --out arbete
# ge mappen arbete/bedomare till en eller flera bedömare, men inte arbete/nyckel.json
kp test tally --file <frågor> --key arbete/nyckel.json --grades betyg-1.yaml betyg-2.yaml
```

Vill du mäta vad en ny motor gör, och inte nytt innehåll, låter du båda omgångarna använda samma utgåva av paketet men
olika versioner av `kp`. Utgåve-ID:t ska vara lika i båda.
