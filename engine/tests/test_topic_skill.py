"""The topic skill that kp renders: valid frontmatter for every target, also with awkward characters."""

import pytest
import yaml

from kpkit.loader import parse_frontmatter
from kpkit.topic_skill import TARGETS, check_text, render, skill_name

MANIFEST = {
    "id": "sysselsattningsgrad", "title": 'Sysselsättningsgrad: definitioner och "faktisk" grad',
    "purpose": "p", "audience": ["Analytiker, HR – kommuner & regioner"],
    "coverage": {"questions": [{"id": "a", "text": "Vad är N00242?"}, "a\\b # inte en kommentar"],
                 "out_of_scope": [{"topic": "Lön", "refer_to": {"name": "SKR", "url": "https://skr.se"}}]},
    "topics": [{"id": "def", "label": "Definitioner"}],
}


@pytest.mark.parametrize("target", TARGETS)
def test_frontmatter_survives_colons_quotes_and_backslashes(target):
    text = render(MANIFEST, target, None)
    meta, body = parse_frontmatter(text, "SKILL.md")
    assert meta["name"] == "sysselsattningsgrad"
    assert meta["description"].startswith(MANIFEST["title"] + ". Källbelagd vägledning ur kunskapspaketet")
    assert ("when_to_use" in meta) == (target != "copilot")
    assert check_text(text, target) == []
    assert "{{" not in yaml.safe_dump(meta, allow_unicode=True)
    assert "Lön – hänvisa till SKR https://skr.se" in body


def test_only_the_package_skill_may_run_kp_and_both_may_use_the_mcp_tools():
    pid = MANIFEST["id"]
    package = parse_frontmatter(render(MANIFEST, "package"), "x")[0]["allowed-tools"].split()
    assert package[:2] == ["Bash(kp", "*)"] and f"mcp__kp-{pid}__search_facts" in package
    plugin = parse_frontmatter(render(MANIFEST, "plugin"), "x")[0]["allowed-tools"]
    assert "Bash" not in plugin and f"mcp__plugin_{pid}_kp-{pid}__get_fact" in plugin
    for target in ("copilot", "remote"):
        assert "allowed-tools" not in parse_frontmatter(render(MANIFEST, target), "x")[0]


def test_shorten_counts_bytes_and_cuts_after_a_list_item_or_a_word():
    from kpkit.topic_skill import is_shortened, shorten, size
    assert shorten("kort", 10) == "kort"
    assert shorten("words: one; two; three", 20) == "words: one; two…"
    assert shorten("a, bb, ccc, dddd", 12) == "a, bb…"
    s = shorten("ett två tre fyra fem sex sju åtta", 20)
    assert s == "ett två tre fyra…" and size(s) <= 20
    # 15 characters fit in 20, but 27 bytes do not: å, ä and ö take two bytes each in UTF-8
    s = shorten("åäö åäö åäö åäö", 20)
    assert s == "åäö åäö…" and size(s) <= 20 and is_shortened(s)
    assert not is_shortened(shorten("x" * 10, 10))


def test_description_limit_is_counted_in_bytes():
    from kpkit.topic_skill import MAX_DESCRIPTION
    desc = "ä" * (MAX_DESCRIPTION // 2 + 1)  # under the limit in characters, over it in bytes
    problems = check_text(f'---\nname: "a"\ndescription: "{desc}"\n---\n', "copilot")
    assert problems and "byte" in problems[0]


def test_default_description_is_short_and_names_topics_and_search_words():
    m = {**MANIFEST, "audience": ["Chef i kommunal äldreomsorg (enhetschef, verksamhetschef, äldreomsorgschef)"],
         "search_aliases": [["lön", "lönekostnad"], ["Lön", "personalkostnad"]]}
    meta = parse_frontmatter(render(m, "copilot"), "x")[0]
    assert "Definitioner" in meta["description"] and "lönekostnad, personalkostnad" in meta["description"]
    assert meta["description"].count("lön,") == 1  # each word once, whatever its case
    assert "N00242" not in meta["description"]  # no whole questions
    assert "enhetschef" not in meta["description"]  # not the whole audience
    assert meta["description"].count(MANIFEST["title"]) == 1  # the title once, not again in the list
    plugin = parse_frontmatter(render(m, "plugin"), "x")[0]
    assert "Definitioner" in plugin["when_to_use"] and "Använd vid frågor om" not in plugin["description"]
    bare = {k: v for k, v in MANIFEST.items() if k != "topics"}
    assert parse_frontmatter(render(bare, "plugin"), "x")[0]["when_to_use"] == MANIFEST["title"]


def test_names_follow_copilot_rules():
    assert skill_name("a--b-") == "a-b"
    assert skill_name("x" * 80) == "x" * 64
    assert check_text('---\nname: "A_b"\ndescription: "d"\n---\n', "copilot")


def test_release_and_review_level_are_shown():
    rel = {"release_id": "abc123", "package_id": "p", "built_at": "2026-12-07T10:00:00+00:00",
           "review": {"level": "unreviewed", "facts": 3, "human_approved": 0}}
    assert "Utgåva abc123" in render(MANIFEST, "copilot", rel) and "TESTUTGÅVA" in render(MANIFEST, "copilot", rel)


def test_answer_rules_give_a_short_and_a_long_form_and_keep_own_conclusions_recognisable():
    from kpkit.topic_skill import ANSWER_RULES
    text = render(MANIFEST, "package")
    assert ANSWER_RULES in text
    assert "**Korta svar**" in text and "utanför paketet" not in text
    assert "”underlaget” eller ”källorna”" in text
    assert "Sammanfattningen och huvudslutsatserna följer samma regler" in text and "ska den ändå ha sin" in text
    assert "**Längre texter**" in text and "läsanvisning" in text and text.count("*(egen bedömning)*") == 1
    for mark in ("*(egen beräkning)*", "*(egen bedömning)*", "*(hypotes)*"):
        assert mark in text
    assert "Varje sakpåstående ska ha en egen hänvisning" in text


@pytest.mark.parametrize("target", TARGETS)
def test_package_guidance_follows_every_target(target, tmp_path):
    from kpkit.topic_skill import GUIDANCE_FILE, GUIDANCE_HEADING, read_guidance
    assert read_guidance(tmp_path) is None
    (tmp_path / GUIDANCE_FILE).write_text("   \n", encoding="utf-8")
    assert read_guidance(tmp_path) is None  # an empty file adds nothing
    (tmp_path / GUIDANCE_FILE).write_text("1. **Sök brett först.** Läs de samlade bilderna.\n", encoding="utf-8")
    text = render(MANIFEST, target, None, read_guidance(tmp_path))
    assert text.rstrip().endswith("1. **Sök brett först.** Läs de samlade bilderna.")
    assert text.count(GUIDANCE_HEADING) == 1 and check_text(text, target) == []
    assert GUIDANCE_HEADING not in render(MANIFEST, target, None)
