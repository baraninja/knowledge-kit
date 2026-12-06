---
name: create-knowledge-package
description: Skapar ett källbelagt kunskapspaket från mallen knowledge-package-template och fyller det med ett första avgränsat underlag ur angivna källor, med uppgifts-ID, exakta källhänvisningar, öppna frågor, källkonflikter och en enkel ämnesskill. Validerar, bygger exporten och redovisar täckningen.
argument-hint: <målkatalog> ämne="…" målgrupp="…" avgränsning="…" källor="url …" [mallversion=v0.1.0] [mall=<sökväg>]
disable-model-invocation: true
allowed-tools: Bash(kp *) Bash(ls *) Bash(mkdir *) Read Write Edit Glob Grep WebFetch
---

# Skapa ett kunskapspaket

Argument: `$ARGUMENTS`

Tolka argumenten så här:

| Argument | Betydelse |
|---|---|
| Det första ordet | Målkatalogen. Gör om den till en absolut sökväg. |
| `ämne=` | Vad paketet handlar om |
| `målgrupp=` | Vem paketet är till för |
| `avgränsning=` | Vad som ingår och inte ingår |
| `källor=` | Länkar eller filer, separerade med mellanslag |
| `mallversion=` | En git-tagg eller commit i mallen. Utan den används mallens senaste tagg. |
| `mall=` | Mallens mapp |
| `id=` | Paketets ID |

Saknas ämne, målgrupp, avgränsning eller källor frågar du användaren innan du skapar något. Föreslå
gärna ett kort paket-ID med gemener och bindestreck.

## Var mallen finns och vilken version som används

`kp new` letar efter mallen i den här ordningen:

1. `mall=`, som skickas vidare som `--template`
2. miljövariabeln `KP_TEMPLATE_DIR`
3. `template-dir` i `~/.config/knowledge-kit/config.json`, som `install.sh` sätter

Kör `kp config get` för att se vilken mall som gäller. Mallen läses vid en git-tagg eller commit: den
som anges med `mallversion=`, annars mallens senaste tagg. Ändringar i mallen som inte är committade
följer därför aldrig med. Den version som användes skrivs i manifestet som `template_version` och
`template_source` (sökväg, ref och commit).

## Steg

### 0. Kontrollera verktyget

Kör `kp --version` och `kp config get`. Saknas `kp` säger du åt användaren att köra
`install.sh` i knowledge-kit och avbryter.

### 1. Skapa paketet

```sh
kp new <målkatalog> --id <id> --title "<titel>" --language sv [--ref <mallversion>] [--template <mall>]
```

Om kommandot slutar med kod 3 finns det redan ett paket i katalogen. Då gäller detta:

- Skapa ingenting nytt.
- Läs `knowledge-package.yaml`, `kp status -C <målkatalog>` och de befintliga uppgifterna.
- Fortsätt bara med det som saknas. Ändra aldrig en befintlig uppgift utan att säga vad du ändrar och
  varför. Kom ihåg att en ändring gör att en mänsklig granskning av uppgiften inte längre gäller.

Läs `<målkatalog>/README.md` och `<målkatalog>/CLAUDE.md`. De beskriver formatet och reglerna.

### 2. Bestäm frågor och uppgiftstyper

Redigera `knowledge-package.yaml`:

- **`title`, `purpose`, `audience`:** utifrån ämne och målgrupp.
- **`coverage.questions`:** 3–8 konkreta frågor som paketet ska kunna besvara.
- **`coverage.in_scope`:** vad som ingår.
- **`coverage.out_of_scope`:** vad som inte ingår, med `refer_to` (namn och helst länk) dit man kan
  vända sig i stället.
- **`coverage.refer_to`:** vart man hänvisas i övrigt.
- **`topics`:** de ämnen som uppgifterna ska sorteras under.
- **`fact_types`:** behåll de typer som passar och lägg till egna. Ge en typ ett `value_schema` när
  uppgifterna har ett strukturerat värde som kan kontrolleras, till exempel ett belopp med enhet, en
  formel eller en population. Sätt `value_required: true` om alla uppgifter av typen måste ha ett värde.

### 3. Läs källorna och skriv ett första underlag

Läs varje källa (WebFetch, eller Read för lokala filer). Därefter:

- **Källregistret.** Lägg in varje källa i `sources.yaml`. Den ska ha ett stabilt ID (kort, gemener och
  bindestreck), utgivare, titel, länk, typ och utgåva om källan har en (år, version, SFS-ändring). Ange
  `accessed_on` som dagens datum och `review_by`, normalt dagens datum plus
  `review_policy.default_review_interval_days`.
- **Uppgifterna.** Skriv en uppgift per fil, `facts/<id>.md`. ID:t är kort och beskrivande och blir
  filnamnet. Påståendet står i Markdown-delen.
  - Varje källhänvisning ska ha en **exakt plats** (`locator`): avsnitt, lagrum, tabell, API-fält,
    sida eller stycke. Lägg till ett kort ordagrant citat (`quote`) när det går.
  - Ange alltid i vilket sammanhang och för vilken population uppgiften gäller, till exempel vilken
    statistik, vilket register, vilken sektor eller vilket år. Lägg det helst i det strukturerade värdet.
- **Källkontrollen.** Sätt `check.checked_by: agent` och `check.checked_on` till dagens datum. Statusen
  sätts så här:
  - `supported`: källan säger det uttryckligen på den angivna platsen.
  - `partially_supported`: uppgiften är en slutsats eller en sammanfattning. Förklara i `check.note`.
  - `unsupported`: du hittar inget verifierbart stöd. Förklara i `check.note`. Skriv hellre en öppen
    fråga än en uppgift utan stöd.
  - `conflict`: källorna säger olika. Lägg också in konflikten i `notes/conflicts.yaml`, med vad varje
    källa säger och var. Låt konflikten stå som `open` om ingen källa tydligt har företräde.
- **Öppna frågor.** Det paketet borde kunna svara på men inte kan ännu skriver du i
  `notes/open-questions.yaml`.
- **Granskningar.** Skriv aldrig i `reviews/` och påstå aldrig att en människa har granskat något. En
  mänsklig granskning förs bara in med `kp review import`. Din kontroll är en agentkontroll.

Håll underlaget avgränsat. Det är bättre att ha få och väl belagda uppgifter än många svaga.

### 4. Skapa ämnesskillen

Skriv `<målkatalog>/.claude/skills/<id>/SKILL.md` från mallen
[`${CLAUDE_SKILL_DIR}/assets/topic-skill.md`](assets/topic-skill.md) och ersätt platshållarna
`{{…}}`. Värdena i frontmatter står inom dubbla citattecken. Skriv därför `\"` för ett
citattecken och `\\` för ett omvänt snedstreck i ett värde. Ämnesskillen ska **inte** ha
`disable-model-invocation`, eftersom den ska kunna väljas automatiskt för frågor i ämnet. Finns filen redan lämnar du den orörd och säger det.

Claude Code skyddar `.claude/`, så skrivningen kräver att användaren godkänner den. Det är avsiktligt,
eftersom filen installerar en skill. Försök inte ta dig runt spärren på något annat sätt. Om
skrivningen nekas, till exempel i en körning utan gränssnitt, skriver du ut det färdiga innehållet och
sökvägen så att användaren kan lägga in filen. Säg det tydligt i redovisningen.

### 5. Validera, bygg och redovisa

```sh
kp validate -C <målkatalog>
kp build -C <målkatalog>
kp status -C <målkatalog>
```

Rätta alla fel och kör sedan om. Redovisa för användaren:

- Var paketet ligger, vilken mallversion som användes och utgåve-ID:t.
- Vilka av frågorna i `coverage.questions` som underlaget kan besvara och vilka som inte kan det.
- Antal uppgifter per status, öppna frågor och källkonflikter.
- Att alla uppgifter bara är kontrollerade av en AI-agent och behöver granskas av en människa. Hänvisa
  till `/create-knowledge-review-web <målkatalog>` för granskningen och till
  `/create-knowledge-mcp <målkatalog>` för MCP-servern.

Föreslå `git init` och en första commit i paketet, men gör det inte utan att användaren ber om det.
