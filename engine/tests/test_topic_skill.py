"""The topic-skill template in skills/create-knowledge-package must give valid frontmatter after filling in."""

import json
from pathlib import Path

import yaml

from kpkit.loader import parse_frontmatter

TEMPLATE = Path(__file__).resolve().parents[2] / "skills" / "create-knowledge-package" / "assets" / "topic-skill.md"


def render(values: dict[str, str]) -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in values.items():
        # Frontmatter values sit in double quotes: escape as the skill instructs (\" and \\).
        text = text.replace("{{" + key + "}}", json.dumps(value, ensure_ascii=False)[1:-1])
    return text


def test_template_frontmatter_is_valid_yaml_before_filling_in():
    meta, _ = parse_frontmatter(TEMPLATE.read_text(encoding="utf-8"), "topic-skill.md")
    assert meta["name"] == "{{package_id}}"


def test_filled_in_frontmatter_survives_colons_quotes_and_backslashes():
    values = {
        "package_id": "sysselsattningsgrad",
        "title": 'Sysselsättningsgrad: definitioner och "faktisk" grad',
        "audience": "analytiker, HR – kommuner & regioner",
        "trigger_phrases": "sysselsättningsgrad, N00242, a\\b # inte en kommentar",
        "purpose": "p", "questions": "q", "out_of_scope": "o",
    }
    meta, _ = parse_frontmatter(render(values), "SKILL.md")
    assert meta["name"] == "sysselsattningsgrad"
    assert meta["description"].startswith(values["title"] + ". Källbelagd")
    assert meta["when_to_use"] == values["trigger_phrases"]
    assert meta["allowed-tools"] == "Bash(kp *) Read"
    assert "{{" not in yaml.safe_dump(meta, allow_unicode=True)
