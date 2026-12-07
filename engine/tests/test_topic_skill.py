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
    assert meta["description"].startswith(MANIFEST["title"] + ". Källbelagd vägledning för analytiker")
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


def test_shorten_cuts_after_a_list_item_or_a_word():
    from kpkit.topic_skill import is_shortened, shorten
    assert shorten("kort", 10) == "kort"
    s = shorten("Använd vid frågor om: helgdagar; aftnar; klämdagar", 40)
    assert s == "Använd vid frågor om: helgdagar; aftnar…" and len(s) <= 40 and is_shortened(s)
    s = shorten("ett två tre fyra fem sex sju åtta", 20)
    assert s == "ett två tre fyra…" and len(s) <= 20
    assert not is_shortened(shorten("x" * 10, 10))


def test_names_follow_copilot_rules():
    assert skill_name("a--b-") == "a-b"
    assert skill_name("x" * 80) == "x" * 64
    assert check_text('---\nname: "A_b"\ndescription: "d"\n---\n', "copilot")


def test_release_and_review_level_are_shown():
    rel = {"release_id": "abc123", "package_id": "p", "built_at": "2026-12-07T10:00:00+00:00",
           "review": {"level": "unreviewed", "facts": 3, "human_approved": 0}}
    assert "Utgåva abc123" in render(MANIFEST, "copilot", rel) and "TESTUTGÅVA" in render(MANIFEST, "copilot", rel)
