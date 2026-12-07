# Underhåll av ett kunskapspaket

`/maintain-knowledge-package` kontrollerar paketets uppgifter mot källorna igen. Skillen fungerar med alla paket
som följer mallen, oavsett ämne. Den använder paketets egna käll-ID, uppgifts-ID och granskningsregler.

## Så använder ni skillen med ert eget paket

1. **Installera knowledge-kit** (`./install.sh` eller `install.ps1`). Då finns `kp` och skillen. Starta en ny
   Claude Code-session.
2. **Sätt granskningsdatum.** Varje källa i `sources.yaml` kan ha `review_by`. En uppgift utan eget `review_by`
   får källans datum. Intervallet efter en kontroll är `review_policy.default_review_interval_days` i
   manifestet, och annars 365 dagar.
3. **Lägg till bevakningspunkter (valfritt)** i `notes/watch.yaml`, för det som publiceras återkommande och
   ändrar uppgifter, till exempel nästa års belopp:
   ```yaml
   - id: bev-belopp-2028
     what: Nya belopp för 2028
     source: myndighet-belopp      # ett käll-ID i sources.yaml
     facts: [belopp-2027]          # uppgifterna som ändras
     cadence: varje höst
     expected: {from: 2027-10-01, to: 2027-12-15}
   ```
4. **Ställ in underhållet (valfritt)** i `knowledge-package.yaml`:
   ```yaml
   maintenance:
     horizon_days: 30          # källor vars granskningsdatum infaller inom så många dagar kommer med
     max_sources: 8            # högst så många källor per körning (fler om en uppgift citerar flera)
     pull_request: draft       # none (standard) eller draft: förslagen blir en utkast-PR
     base_branch: main
     branch_prefix: underhall/
   ```
   `pull_request: draft` kräver att paketet ligger i ett git-repo med en fjärr och att `gh` är inloggat.
5. **Se vad som står på tur:** `kp recheck queue -C <paket>`.
6. **Kör manuellt:** `/maintain-knowledge-package <paket>`. Skillen visar kön, hämtar källorna, låter en agent
   per källa jämföra uppgifterna med källans text och visar en torrkörning innan något förs in.
7. **Kör schemalagt**, utan frågor:
   ```sh
   claude -p "/maintain-knowledge-package /sökväg/till/paket schemalagd"
   ```
   Kör kommandot från cron, en CI-runner eller ett annat schemaläggningsverktyg, till exempel en gång i veckan.
   I Claude Code kan ni också använda `/schedule`. Ett schemalagt jobb ändrar bara datum utan att fråga. Allt
   annat blir förslag, i en utkast-PR om det är inställt.

## Vad som förs in direkt och vad som blir förslag

| Resultat | Vad som händer |
|---|---|
| Bekräftad och verifierad | Uppgiften får nytt `check.checked_on`, och ett nära förestående `review_by` flyttas fram. Det sker bara när alla källor uppgiften citerar är bekräftade i samma körning, och när källans text hämtades av `kp snapshot` samma dag och uppgiftens citat finns i den. Sakkunnigas granskningar gäller fortfarande, eftersom datumen inte ingår i fingeravtrycket. |
| Bekräftad men inte verifierad | Ingenting ändras. Den kommer med i rapporten med skälet. |
| Ändrad i källan | Ett förslag: uppgiften ändras med ny hänvisning och ett ordagrant citat. Ändringen syns som *ändrad sedan granskningen*, så att en sakkunnig granskar den igen. |
| Källor säger olika | En post i `notes/conflicts.yaml` och ett förslag till sakkunnig granskning. |
| Gick inte att läsa | Ingenting ändras. Källan nämns i rapporten och kommer med igen nästa gång. |

Skillen skriver aldrig i `reviews/`, sätter aldrig en mänsklig granskning och slår aldrig ihop en PR.

## Filer som underhållet skriver

- `maintenance/<datum>.json`: agenternas resultat i formatet `kp-recheck/1`.
- `maintenance/<datum>.md`: rapporten för den sakkunniga, och PR-beskrivningen.
- `maintenance/logg.md`: en post per körning med vad som kontrollerades och vad som fördes in.

## Kommandona i `kp`

```sh
kp recheck queue  [-C <paket>] [--horizon N] [--max-sources N] [--only <ID>] [--all] [--json]
kp recheck brief  <käll-ID> [-C <paket>]                   # instruktionen till agenten för en källa
kp recheck import <fil> [-C <paket>] [--apply] [--markdown] [--json]
```

`kp recheck import` kontrollerar filen mot formatet och mot paketet. Utan `--apply` är det en torrkörning.
