"""kp new, kp connect and kp search."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from kpkit.cli import main
from kpkit.scaffold import connect_review_web, new_package

TEMPLATE = Path(__file__).parents[3] / "knowledge-package-template"
needs_template = pytest.mark.skipif(not (TEMPLATE / ".git").exists(), reason="mallens git-repo ligger inte bredvid verktygslådan")


@pytest.fixture
def git_template(tmp_path):
    """A small git template with two versions, independent of the real template."""
    t = tmp_path / "tpl"
    t.mkdir()
    (t / "knowledge-package.yaml").write_text((Path(__file__).parent / "fixtures" / "helgdagar" / "knowledge-package.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (t / "sources.yaml").write_text("[]\n", encoding="utf-8")
    (t / "TEMPLATE_VERSION").write_text("0.1.0\n", encoding="utf-8")
    (t / "LICENSE").write_text("mallens licens", encoding="utf-8")
    (t / "examples").mkdir()
    (t / "examples" / "x.md").write_text("exempel", encoding="utf-8")

    def run(*a):
        subprocess.run(["git", "-C", str(t), *a], check=True, capture_output=True)

    def commit(msg):
        run("add", "-A")
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)

    run("init", "-q")
    commit("v1")
    run("tag", "v0.1.0")
    (t / "TEMPLATE_VERSION").write_text("0.2.0\n", encoding="utf-8")
    (t / "NEW.md").write_text("ny", encoding="utf-8")
    commit("v2")
    run("tag", "v0.2.0")
    (t / "UNCOMMITTED.md").write_text("ska inte följa med", encoding="utf-8")
    return t


def test_new_from_tag(git_template, tmp_path):
    res = new_package(tmp_path / "a", git_template, "v0.1.0", {"id": "mitt-paket", "title": "Mitt paket"})
    a = tmp_path / "a"
    assert res["state"] == "created" and res["template_version"] == "0.1.0"
    m = yaml.safe_load((a / "knowledge-package.yaml").read_text(encoding="utf-8"))
    assert m["id"] == "mitt-paket" and m["title"] == "Mitt paket" and m["template_version"] == "0.1.0"
    assert m["template_source"]["ref"] == "v0.1.0" and len(m["template_source"]["commit"]) == 40
    assert not (a / "examples").exists() and not (a / "NEW.md").exists() and not (a / "TEMPLATE_VERSION").exists()
    assert not (a / "LICENSE").exists()  # the template's licence does not follow into a package


def test_new_defaults_to_newest_tag_and_ignores_uncommitted(git_template, tmp_path):
    res = new_package(tmp_path / "b", git_template)
    assert res["template_version"] == "0.2.0" and (tmp_path / "b" / "NEW.md").exists()
    assert not (tmp_path / "b" / "UNCOMMITTED.md").exists()


def test_new_twice_changes_nothing(git_template, tmp_path):
    new_package(tmp_path / "c", git_template, "v0.1.0", {"id": "c"})
    f = tmp_path / "c" / "sources.yaml"
    f.write_text("# min ändring\n[]\n", encoding="utf-8")
    assert new_package(tmp_path / "c", git_template, "v0.2.0")["state"] == "exists"
    assert f.read_text(encoding="utf-8") == "# min ändring\n[]\n"


def test_unknown_ref(git_template, tmp_path):
    with pytest.raises(ValueError, match="v9"):
        new_package(tmp_path / "d", git_template, "v9")


@needs_template
def test_new_from_real_template_validates(tmp_path):
    assert main(["new", str(tmp_path / "p"), "--template", str(TEMPLATE), "--ref", "v0.1.0", "--id", "test-paket"]) == 0
    assert main(["validate", "-C", str(tmp_path / "p")]) == 0
    assert main(["new", str(tmp_path / "p"), "--template", str(TEMPLATE)]) == 3


def test_connect_is_idempotent_and_keeps_edits(tmp_path):
    (tmp_path / "README.md").write_text("# Paket\n", encoding="utf-8")
    assert connect_review_web(tmp_path) == {"readme": "added", "gitignore": "added"}
    text = (tmp_path / "README.md").read_text(encoding="utf-8").replace("Granskaren markerar", "Granskaren (min text) markerar")
    (tmp_path / "README.md").write_text(text, encoding="utf-8")
    assert connect_review_web(tmp_path) == {"readme": "unchanged", "gitignore": "unchanged"}
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == text
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8").count("granskning-*.json") == 1


def test_search_cli(tmp_path, capsys):
    import shutil
    shutil.copytree(Path(__file__).parent / "fixtures" / "helgdagar", tmp_path / "p")
    assert main(["search", "påskdagen fullmåne", "-C", str(tmp_path / "p"), "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["results"][0]["id"] == "datum-paskdagen"
    assert main(["search", "semesterersättning", "-C", str(tmp_path / "p"), "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["total"] == 0 and res["out_of_scope"]


def test_review_web_check(tmp_path):
    import shutil

    from kpkit.review_web_server import check
    shutil.copytree(Path(__file__).parent / "fixtures" / "helgdagar", tmp_path / "p")
    assert main(["build", "-C", str(tmp_path / "p"), "--today", "2026-12-06"]) == 0
    res = check(tmp_path / "p" / "dist" / "knowledge-export.json")
    assert res["ok"] and res["release_id_served"] == res["release_id_export"] and res["facts"] == 6


def test_git_template_reached_through_another_path_is_still_git(git_template, tmp_path):
    """git prints the work tree in its own form (C:/Users/... on Windows, the real path behind a link here);
    the template must still be read at a tag."""
    link = tmp_path / "lank-till-mallen"
    link.symlink_to(git_template, target_is_directory=True)
    res = new_package(tmp_path / "c", link, "v0.1.0")
    assert res["template_source"]["ref"] == "v0.1.0" and res["template_source"]["commit"]
    assert not (tmp_path / "c" / "UNCOMMITTED.md").exists()


def test_plain_folder_template_gives_its_version(tmp_path):
    t = tmp_path / "mall"
    t.mkdir()
    (t / "knowledge-package.yaml").write_text((Path(__file__).parent / "fixtures" / "helgdagar" / "knowledge-package.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (t / "TEMPLATE_VERSION").write_text("0.9.0\n", encoding="utf-8")
    res = new_package(tmp_path / "p", t)
    assert res["template_version"] == "0.9.0" and res["template_source"]["ref"] is None
    assert not (tmp_path / "p" / "TEMPLATE_VERSION").exists()
    assert yaml.safe_load((tmp_path / "p" / "knowledge-package.yaml").read_text(encoding="utf-8"))["template_version"] == "0.9.0"


def _template_with_readmes(tmp_path):
    t = tmp_path / "mall"
    t.mkdir()
    (t / "knowledge-package.yaml").write_text((Path(__file__).parent / "fixtures" / "helgdagar" / "knowledge-package.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (t / "README.md").write_text("# Mall för källbelagda kunskapspaket\n", encoding="utf-8")
    (t / "PACKAGE_README.md").write_text("# {{title}}\n\nPaket-ID: `{{id}}`.\n", encoding="utf-8")
    (t / "FORMAT.md").write_text("# Formatet\n", encoding="utf-8")
    return t


def test_package_readme_comes_from_package_readme(tmp_path):
    t = _template_with_readmes(tmp_path)
    res = new_package(tmp_path / "p", t, fields={"id": "mitt-paket", "title": "Mitt paket"})
    p = tmp_path / "p"
    assert (p / "README.md").read_text(encoding="utf-8") == "# Mitt paket\n\nPaket-ID: `mitt-paket`.\n"
    assert (p / "FORMAT.md").exists() and not (p / "PACKAGE_README.md").exists()
    assert "README.md" in res["copied"]


def test_template_readme_from_use_this_template_is_replaced_but_own_readme_kept(tmp_path):
    t = _template_with_readmes(tmp_path)
    a = tmp_path / "a"
    a.mkdir()
    (a / "README.md").write_text("# Mall för källbelagda kunskapspaket\n", encoding="utf-8")  # unchanged template README
    new_package(a, t, fields={"id": "a", "title": "Paket A"})
    assert (a / "README.md").read_text(encoding="utf-8").startswith("# Paket A")
    b = tmp_path / "b"
    b.mkdir()
    (b / "README.md").write_text("# Min egen text\n", encoding="utf-8")
    res = new_package(b, t, fields={"id": "b", "title": "Paket B"})
    assert (b / "README.md").read_text(encoding="utf-8") == "# Min egen text\n" and "README.md" in res["kept"]
