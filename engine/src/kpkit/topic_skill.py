"""The topic skill: answer rules for one knowledge package, rendered for each place it is used.

One text, so the rules are the same in the package's own `.claude/skills/<id>/`, in a Claude Code plugin,
in a Copilot skill ZIP and next to a remote MCP server. Only the part on how to find the facts differs:

package   in the package folder, with the MCP server `kp-<id>` or the `kp` command
plugin    in a Claude Code plugin, with the plugin's MCP server and the bundled data as fallback
copilot   in Microsoft 365 Copilot, with the bundled reference files only (no MCP, no scripts)
remote    in any client connected to a remote MCP server
"""

from __future__ import annotations

import json
import re
from typing import Any

TARGETS = ("package", "plugin", "copilot", "remote")
# Microsoft 365 Copilot: 1–64 lowercase letters, digits and single hyphens; description at most 1024, counted
# here in UTF-8 bytes (see size); instructions under 20 000 characters. Claude Code accepts the same.
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_DESCRIPTION = 1024
MAX_SKILL_CHARS = 20000


def skill_name(package_id: str) -> str:
    name = re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", package_id.lower())).strip("-")[:64].strip("-")
    return name or "kunskapspaket"


MCP_TOOLS = ("get_package_info", "search_facts", "get_fact", "get_source", "get_note")


def mcp_tools(server: str) -> str:
    """The package's read-only MCP tools, for allowed-tools, so that they need no approval of their own."""
    return " ".join(f"mcp__{server}__{t}" for t in MCP_TOOLS)


def _q(value: str) -> str:
    """A double-quoted YAML scalar (JSON strings are valid YAML)."""
    return json.dumps(value, ensure_ascii=False)


def _questions(manifest: dict[str, Any]) -> list[str]:
    out = []
    for q in (manifest.get("coverage") or {}).get("questions") or []:
        out.append(q if isinstance(q, str) else q.get("text", ""))
    return [q for q in out if q]


def _out_of_scope(manifest: dict[str, Any]) -> list[str]:
    cov = manifest.get("coverage") or {}
    lines = []
    for item in cov.get("out_of_scope") or []:
        if isinstance(item, str):
            lines.append(item)
            continue
        text = item.get("topic") or item.get("text") or item.get("what") or ""
        ref = item.get("refer_to")
        if isinstance(ref, dict):
            ref = " ".join(x for x in (ref.get("name"), ref.get("url")) if x)
        lines.append(f"{text} – hänvisa till {ref}" if ref else text)
    for ref in cov.get("refer_to") or []:
        if isinstance(ref, dict):
            ref = " ".join(x for x in (ref.get("name"), ref.get("url"), ref.get("for")) if x)
        lines.append(f"Hänvisa i övrigt till {ref}")
    return [x for x in lines if x]


def full_description(manifest: dict[str, Any], target: str) -> str:
    """The skill's description before it is fitted to the limit. The default is short on purpose: the title, what
    the skill does and, for Copilot, which has no when_to_use, the words that should make it choose the skill.
    distribution.description and distribution.when_to_use in the manifest replace the defaults."""
    dist = manifest.get("distribution") or {}
    text = dist.get("description") or (
        f"{manifest['title']}. Källbelagd vägledning ur kunskapspaketet {manifest['id']}: svarar med uppgifts-ID "
        f"och källor och hänvisar vidare när underlaget inte räcker.")
    if target == "copilot":  # Copilot has no when_to_use: the description alone decides when the skill is used
        text = f"{text} Använd vid frågor om: {when_to_use(manifest)}"
    return text


def description(manifest: dict[str, Any], target: str) -> str:
    return shorten(full_description(manifest, target), MAX_DESCRIPTION)


def description_was_shortened(manifest: dict[str, Any], target: str) -> bool:
    """True when kp had to cut the description to fit the limit."""
    return size(full_description(manifest, target)) > MAX_DESCRIPTION


SHORTENED = "…"


def size(text: str) -> int:
    """Length in UTF-8 bytes. Copilot's limit may be counted in bytes, and å, ä and ö take two bytes each, so a
    text that fits in characters can still be too long. Bytes are the safe measure in either case."""
    return len(text.encode("utf-8"))


def shorten(text: str, limit: int) -> str:
    """The text, or as much of it as fits in limit UTF-8 bytes, cut after a whole item of a "; " or ", " list or
    else after a whole word, and ended with "…" so that it shows that something was left out."""
    if size(text) <= limit:
        return text
    room, n = limit - size(SHORTENED), 0  # n: the number of characters that fit in room bytes
    for ch in text:
        room -= size(ch)
        if room < 0:
            break
        n += 1
    for sep in ("; ", ", ", " "):
        i = text[:n + len(sep)].rfind(sep)  # a separator right after the room still ends a whole item
        if i > n // 2:
            return text[:i].rstrip(" ;,:") + SHORTENED
    return text[:n] + SHORTENED


def is_shortened(description: str) -> bool:
    return description.endswith(SHORTENED)



def when_to_use(manifest: dict[str, Any]) -> str:
    """The default list of what the skill is for: the topics' names and the words in search_aliases, or the title
    if the package has neither (the description already starts with the title). Short words, not whole
    questions, so that the list fits in Copilot's description."""
    dist = manifest.get("distribution") or {}
    if dist.get("when_to_use"):
        return dist["when_to_use"]
    words = [t if isinstance(t, str) else t.get("label") or t.get("id", "") for t in manifest.get("topics") or []]
    words += [w for group in manifest.get("search_aliases") or [] for w in group if isinstance(w, str)]
    if not any(w.strip() for w in words):
        words = [manifest["title"]]
    seen: set[str] = set()
    out = []
    for w in (w.strip() for w in words):
        if w and w.casefold() not in seen:
            seen.add(w.casefold())
            out.append(w)
    return ", ".join(out)


def _find_section(target: str, pid: str) -> str:
    if target == "package":
        return f"""## Så här hittar du uppgifterna

Om MCP-servern `kp-{pid}` är ansluten använder du `search_facts`, `get_fact`, `get_source` och `get_note`.
Annars använder du kommandoraden:

```sh
kp search "<sökord>" -C "${{CLAUDE_SKILL_DIR}}/../../.."      # hela frågan eller sökord
kp show <id> [<id> …] -C "${{CLAUDE_SKILL_DIR}}/../../.."
kp status -C "${{CLAUDE_SKILL_DIR}}/../../.."                  # täckning, öppna frågor, källkonflikter
```

Om du inte får några träffar söker du igen med andra ord. Använd paketets egna begrepp och ämnena i
`kp status`."""
    if target == "plugin":
        return f"""## Så här hittar du uppgifterna

Använd MCP-servern `kp-{pid}` som följer med pluginet: `get_package_info` för täckningen,
`search_facts` för att hitta uppgifter, `get_fact` för en uppgift med källhänvisningar och granskning,
`get_source` för en källa och `get_note` för en källkonflikt eller öppen fråga. Servern räknar ut granskningsdatum mot dagens datum.

Går servern inte att nå läser du i stället `${{CLAUDE_PLUGIN_ROOT}}/data/kunskap.md`, som har samma
uppgifter, källor och status som utgåvan nedan. Säg då att granskningsdatumen inte har kontrollerats
mot dagens datum.

Om du inte får några träffar söker du igen med andra ord och paketets egna begrepp."""
    if target == "remote":
        return f"""## Så här hittar du uppgifterna

Använd MCP-servern för paketet `{pid}`: `get_package_info` för täckningen, `search_facts` för att hitta
uppgifter, `get_fact` för en uppgift med källhänvisningar och granskning, `get_source` för en källa och `get_note` för
en källkonflikt eller öppen fråga. Kontrollera att `release_id` i svaren är samma utgåva som nedan. Är den en annan har tjänsten fått en
nyare utgåva: lita på serverns svar och nämn utgåvan.

Om du inte får några träffar söker du igen med andra ord och paketets egna begrepp."""
    return """## Så här hittar du uppgifterna

Allt underlag finns i filerna som följer med den här skillen. Läs dem innan du svarar:

- `references/kunskap.md`: alla uppgifter, ordnade efter ämne, med uppgifts-ID, påstående, status,
  granskningsdatum och källhänvisningar med exakt plats och citat. Läs den vid varje fråga i ämnet.
- `references/kallor.md`: källregistret med utgivare, titel, länk och utgåva.
- `references/oppna-fragor.md`: öppna frågor och källkonflikter.
- `references/knowledge-export.json`: samma utgåva i maskinläsbar form. Använd den bara om du behöver
  ett fält som saknas i Markdown-filerna.

Leta efter uppgifter med andra ord och synonymer om de första inte ger träff. Granskningsdatumen är inte
kontrollerade mot dagens datum: jämför själv `Granskas senast` med dagens datum."""


ANSWER_RULES = """## Så här svarar du

1. **Håll isär paketets uppgifter och dina egna slutsatser.** Skriv bara det som står i paketets uppgifter
   som fakta, och ange uppgifts-ID och källa (utgivare, titel, exakt plats och länk) för varje sådant
   påstående. Det som inte kommer ur en uppgift, till exempel en egen slutsats, en beräkning eller ett råd,
   ska läsaren alltid kunna känna igen. Märk det med vad det är:
   - *(egen bedömning)*: slutsatser, tolkningar och råd
   - *(egen beräkning)*: uträkningar på talen i uppgifterna. Redovisa talen, så att beräkningen går att
     räkna om
   - *(hypotes)*: möjliga förklaringar som inte är prövade

   Användaren känner inte till paketet. Kalla det därför ”underlaget” eller ”källorna” när du skriver till
   användaren, inte ”paketet”.
2. **Återge villkor som de står.** Villkor, undantag, gränser och belopp återger du så som uppgiften
   uttrycker dem, gärna ordagrant. Sammanfatta inte bort ett villkor och gör inte en regel enklare än den
   är. Gäller ett krav bara i vissa fall, säg vilka.
3. **Population och sammanhang.** Säg vilken population, period och vilket sammanhang uppgiften gäller
   för, när uppgiften anger det.
4. **Status.** Säg vilken status uppgiften har. Är den bara kontrollerad av en AI-agent och inte granskad
   av en människa, säger du det.
   - `needs_rereview`: uppgiften har ändrats sedan granskningen.
   - `needs_recheck` eller ett passerat granskningsdatum: uppgiften ska kontrolleras mot källan igen. Det
     betyder inte att uppgiften har slutat gälla.
   - `basis: synthesis`: uppgiften sammanställer flera källhänvisningar. Säg det, och nämn källorna.
   - `observed_on`: uppgiften beskriver läget en viss dag. Ange datumet.
   - `agent_review`: en annan AI-agent har läst uppgiften. Kalla det aldrig mänsklig granskning.
5. **Förbehåll.** Ta med de förbehåll som följer med en träff (Förbehåll, `value`, `check_note`): om något är
   ett samband eller en effekt, hur säkert det är, om en regel är bindande och vem som har ett eget
   intresse. Skriv aldrig ett samband som en orsak. Ett räkneexempel är påhittat och får inte anges som fakta.
6. **Öppna frågor och källkonflikter.** Om uppgiften har en öppen fråga eller en källkonflikt läser du den
   (`get_note`, `kp show <id>` eller filen med öppna frågor) och återger vad som skiljer källorna åt. Är frågan en sådan som de öppna frågorna besvarar, till exempel vad som behöver tas reda på,
   återger du de öppna frågorna som svaret.
7. **Om underlaget inte räcker** säger du det tydligt. Det gäller när det inte finns några träffar,
   när frågan ligger utanför täckningen eller när uppgiften saknar stöd i källan. Hänvisa då vidare
   enligt paketets avgränsning ovan. Fyll inte i med allmän kunskap som om den kom från underlaget.
8. **Kontrollera innan du svarar.** Har varje sakpåstående ett uppgifts-ID, även i sammanfattningen, och
   går varje egen slutsats att känna igen? Är varje villkor lika snävt eller brett som i uppgiften? Stämmer grupp, mått och period för
   varje siffra? Har du nämnt det i underlaget som talar emot dina slutsatser?
9. Svara på användarens språk. Nämn utgåvan när du hänvisar till underlaget som helhet.

## Svarets form

**Korta svar**, som de flesta frågor får: skriv uppgifts-ID efter varje påstående och märkningen direkt
efter varje egen mening.

**Längre texter**, när någon ber om ett underlag, en PM, en rapport eller en analys:

- Börja med en kort läsanvisning som säger hur källor och egna bedömningar är märkta.
- Hänvisa i löptexten med författare eller utgivare och år, och skriv uppgifts-ID direkt efter, i samma
  parentes: *(Försäkringskassan 2024; uppgifts-ID)*. Varje sakpåstående ska ha en egen hänvisning, inte
  bara en i ett annat stycke eller i källförteckningen.
- Ett stycke eller avsnitt som bara innehåller egna bedömningar, till exempel rekommendationer, märker du
  en gång i rubriken eller i första meningen. Tar du med en uppgift ur underlaget där, ska den ändå ha sin
  hänvisning. Blandar ett stycke underlagets uppgifter och egna slutsatser märker du de egna meningarna.
- Sammanfattningen och huvudslutsatserna följer samma regler som resten av texten: hänvisning efter
  varje sakpåstående och märkning av varje egen slutsats, även om samma sak är märkt längre ner.
- Avsluta med en källförteckning med originalkällorna."""

GUIDANCE_FILE = "answer-guidance.md"
GUIDANCE_HEADING = "## Paketets egna svarsråd"


def read_guidance(root) -> str | None:
    """The package's own answer guidance, answer-guidance.md in the package root, added to every topic skill."""
    from pathlib import Path
    p = Path(root) / GUIDANCE_FILE
    if not p.is_file():
        return None
    text = p.read_text(encoding="utf-8").strip()
    return text or None


def release_line(release: dict[str, Any] | None) -> str:
    if not release:
        return ""
    r = release["review"]
    level = {"reviewed": "Alla uppgifter är granskade och godkända av en människa.",
             "partly_reviewed": f"TESTUTGÅVA: {r['human_approved']} av {r['facts']} uppgifter är granskade och godkända "
                                "av en människa. Övriga är bara kontrollerade av en AI-agent. Säg i varje svar om "
                                "uppgifterna du använder är granskade.",
             "unreviewed": "TESTUTGÅVA: ingen uppgift är ännu granskad av en människa. Säg det i varje svar."}[r["level"]]
    return (f"\n**Utgåva {release['release_id']}** av paketet `{release['package_id']}`, byggd "
            f"{release['built_at'][:10]}. {level}\n")


def render(manifest: dict[str, Any], target: str, release: dict[str, Any] | None = None,
           guidance: str | None = None) -> str:
    if target not in TARGETS:
        raise ValueError(f"okänt mål {target!r}")
    pid = manifest["id"]
    front = ["---", f"name: {_q(skill_name(pid))}", f"description: {_q(description(manifest, target))}"]
    if target != "copilot":
        front.append(f"when_to_use: {_q(when_to_use(manifest))}")
    if target == "package":
        front.append(f"allowed-tools: Bash(kp *) Read {mcp_tools(f'kp-{pid}')}")
    elif target == "plugin":  # a plugin's MCP tools are named after the plugin and the server
        front.append(f"allowed-tools: Read {mcp_tools(f'plugin_{skill_name(pid)}_kp-{pid}')}")
    front.append("---")
    questions = "\n".join(f"- {q}" for q in _questions(manifest)) or "- (inga frågor angivna)"
    oos = "\n".join(f"- {x}" for x in _out_of_scope(manifest)) or "- (ingen avgränsning angiven)"
    where = "kunskapspaketet i den här mappen" if target == "package" else f"kunskapspaketet `{pid}`"
    body = f"""
# {manifest['title']}

Du vägleder i ämnet **{manifest['title']}** med {where} som enda underlag.
{manifest['purpose'].strip()}
{release_line(release)}
Paketet kan besvara:
{questions}

Utanför täckningen:
{oos}

{_find_section(target, pid)}

{ANSWER_RULES}
"""
    if guidance:
        body += f"\n{GUIDANCE_HEADING}\n\n{guidance.strip()}\n"
    return "\n".join(front) + "\n" + body


def check_text(text: str, target: str) -> list[str]:
    """Problems that would stop the skill from loading, or from being accepted by Copilot."""
    from .loader import parse_frontmatter

    errors = []
    try:
        meta, _ = parse_frontmatter(text, "SKILL.md")
    except Exception as exc:  # noqa: BLE001
        return [f"SKILL.md: frontmatter går inte att läsa: {exc}"]
    name, desc = meta.get("name") or "", meta.get("description") or ""
    if not NAME_RE.fullmatch(name) or len(name) > 64:
        errors.append(f"SKILL.md: name {name!r} ska vara 1–64 gemener, siffror och enkla bindestreck")
    if not desc or size(desc) > MAX_DESCRIPTION:
        errors.append(f"SKILL.md: description har {size(desc)} byte i UTF-8 (1–{MAX_DESCRIPTION})")
    if target == "copilot" and len(text) >= MAX_SKILL_CHARS:
        errors.append(f"SKILL.md: {len(text)} tecken, Copilot kräver under {MAX_SKILL_CHARS}")
    if "{{" in text:
        errors.append("SKILL.md: innehåller en oersatt platshållare {{…}}")
    return errors
