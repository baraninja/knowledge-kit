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
    assert connect_review_web(tmp_path) == {"readme": "edited", "gitignore": "unchanged"}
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
    (t / "README.en.md").write_text("# Template for source-backed knowledge packages\n", encoding="utf-8")
    (t / "PACKAGE_README.md").write_text("# {{title}}\n\nPaket-ID: `{{id}}`.\n", encoding="utf-8")
    (t / "FORMAT.md").write_text("# Formatet\n", encoding="utf-8")
    return t


def test_package_readme_comes_from_package_readme(tmp_path):
    t = _template_with_readmes(tmp_path)
    res = new_package(tmp_path / "p", t, fields={"id": "mitt-paket", "title": "Mitt paket"})
    p = tmp_path / "p"
    assert (p / "README.md").read_text(encoding="utf-8") == "# Mitt paket\n\nPaket-ID: `mitt-paket`.\n"
    assert (p / "FORMAT.md").exists() and not (p / "PACKAGE_README.md").exists()
    assert not (p / "README.en.md").exists()                    # the template's English README stays behind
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


def test_upgrade_template_replaces_merges_adds_and_leaves_edits(tmp_path):
    from kpkit.upgrade import apply, plan
    t = tmp_path / "tpl2"
    t.mkdir()
    manifest = (Path(__file__).parent / "fixtures" / "helgdagar" / "knowledge-package.yaml").read_text(encoding="utf-8")
    files = {"knowledge-package.yaml": manifest, "sources.yaml": "[]\n", "TEMPLATE_VERSION": "0.1.0\n",
             "CLAUDE.md": "regler 1\n", "FORMAT.md": "format 1\n", ".gitignore": "dist/\n",
             "PACKAGE_README.md": "# {{title}}\n", "facts/.gitkeep": ""}

    def write(**changes):
        for name, text in {**files, **changes}.items():
            (t / name).parent.mkdir(parents=True, exist_ok=True)
            (t / name).write_text(text, encoding="utf-8")

    def git(*a):
        subprocess.run(["git", "-C", str(t), *a], check=True, capture_output=True)

    write()
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v1")
    git("tag", "v0.1.0")
    pkg = tmp_path / "pkg"
    new_package(pkg, t, "v0.1.0", {"id": "mitt-paket"})
    (pkg / "FORMAT.md").write_text("format 1\negen rad\n", encoding="utf-8")       # the package's own edit
    (pkg / ".gitignore").write_text("dist/\negen/\n", encoding="utf-8")
    (pkg / "facts" / "egen.md").write_text("paketets uppgift", encoding="utf-8")
    old_engine = yaml.safe_load(manifest)["engine"]
    write(**{"TEMPLATE_VERSION": "0.2.0\n", "CLAUDE.md": "regler 2\n", "FORMAT.md": "format 2\n",
             ".gitignore": "dist/\nny/\n", "NY.md": "ny fil\n", "PACKAGE_README.md": "# {{title}}\n\n## Läget\n",
             "knowledge-package.yaml": manifest.replace(f'engine: "{old_engine}"', 'engine: ">=0.1.4,<0.2"')})
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v2")
    git("tag", "v0.2.0")

    res = plan(pkg, t)
    actions = {c["path"]: c["action"] for c in res["changes"]}
    assert actions == {"CLAUDE.md": "replace", "FORMAT.md": "manual", ".gitignore": "merge", "NY.md": "add",
                       "README.md": "manual"}
    fmt = next(c for c in res["changes"] if c["path"] == "FORMAT.md")
    assert "-format 1" in fmt["diff"] and "+format 2" in fmt["diff"]
    assert res["manifest"]["template_version"] == "0.2.0" and res["manifest"]["engine"] == ">=0.1.4,<0.2"
    assert (pkg / "CLAUDE.md").read_text(encoding="utf-8") == "regler 1\n"   # a dry run writes nothing

    apply(res, t)
    assert (pkg / "CLAUDE.md").read_text(encoding="utf-8") == "regler 2\n"
    assert (pkg / "FORMAT.md").read_text(encoding="utf-8") == "format 1\negen rad\n"
    assert (pkg / ".gitignore").read_text(encoding="utf-8") == "dist/\negen/\nny/\n"
    assert (pkg / "NY.md").exists() and (pkg / "facts" / "egen.md").exists()
    m = yaml.safe_load((pkg / "knowledge-package.yaml").read_text(encoding="utf-8"))
    assert m["id"] == "mitt-paket" and m["template_version"] == "0.2.0" and m["engine"] == ">=0.1.4,<0.2"
    assert m["template_source"]["ref"] == "v0.2.0"
    assert plan(pkg, t)["up_to_date"]


def test_upgrade_template_cli_dry_run(git_template, tmp_path, capsys):
    new_package(tmp_path / "p", git_template, "v0.1.0", {"id": "p"})
    assert main(["upgrade-template", "-C", str(tmp_path / "p"), "--template", str(git_template)]) == 0
    out = capsys.readouterr().out
    assert "0.1.0" in out and "0.2.0" in out and "NEW.md" in out and "Torrkörning" in out
    assert not (tmp_path / "p" / "NEW.md").exists()
    assert main(["upgrade-template", "-C", str(tmp_path / "p"), "--template", str(git_template), "--apply"]) == 0
    assert (tmp_path / "p" / "NEW.md").exists()


def test_manifest_lines_keep_backslashes():
    """A Windows path in template_source: re.sub must not read its backslashes as escapes."""
    from kpkit.scaffold import _set_line
    from kpkit.upgrade import _set_source
    path = "C:\\Users\\anna\\mall"
    text = _set_source("id: x\ntemplate_source:\n  ref: \"v1\"\n", {"path": path, "ref": "v2"})
    assert yaml.safe_load(text)["template_source"] == {"path": path, "ref": "v2"}
    assert yaml.safe_load(_set_line("title: a\n", "title", "D:\\x\\y"))["title"] == "D:\\x\\y"


OLD_IGNORE = ("dist/\n# Textkopior. Lägg till undantag som !snapshots/sfs-*.txt för dem.\n/snapshots/\n")
NEW_IGNORE = ("dist/\n# Textkopior. Lägg till undantag som !/snapshots/sfs-*.txt för dem.\n"
              "# Skriv /snapshots/* och inte /snapshots/.\n/snapshots/*\n")


@pytest.mark.parametrize("mine,expected", [
    # made from the old version, with an exception of its own: the new line goes before the exception
    (OLD_IGNORE + "!/snapshots/sfs-*.txt\n", NEW_IGNORE + "!/snapshots/sfs-*.txt\n"),
    # the pilot package: its own /snapshots/* and exceptions, and the old line appended by the last upgrade
    ("dist/\n/snapshots/*\n!/snapshots/sfs-*.txt\n# Textkopior. Lägg till undantag som !snapshots/sfs-*.txt för dem.\n/snapshots/\n",
     "dist/\n/snapshots/*\n!/snapshots/sfs-*.txt\n# Textkopior. Lägg till undantag som !/snapshots/sfs-*.txt för dem.\n"
     "# Skriv /snapshots/* och inte /snapshots/.\n"),
    # the package removed a line the template still has unchanged (dist/): it is not brought back
    (OLD_IGNORE.replace("dist/\n", "") + "egen/\n", NEW_IGNORE.replace("dist/\n", "") + "egen/\n"),
])
def test_gitignore_merge_replaces_dropped_lines_in_place(mine, expected):
    from kpkit.upgrade import merge_lines, merged_text
    added, removed = merge_lines(mine, OLD_IGNORE, NEW_IGNORE)
    assert merged_text(mine, added, removed) == expected
    assert merge_lines(expected, NEW_IGNORE, NEW_IGNORE) == ([], [])          # nothing more on the next upgrade


# Template 0.4.0 → 0.4.1: the comment's first line is unchanged, the second changed and a third was added
OLD_3 = "dist/\n# Textkopior, checkas\n# inte in. Undantag som !snapshots/sfs-*.txt.\n/snapshots/\n"
NEW_3 = ("dist/\n# Textkopior, checkas\n# inte in. Undantag som !/snapshots/sfs-*.txt.\n"
         "# Skriv /snapshots/* och inte /snapshots/.\n/snapshots/*\n")


def test_gitignore_merge_adds_no_comment_without_its_rule():
    from kpkit.upgrade import merge_lines, merged_text
    # the pilot package: its own comment and /snapshots/* already, so nothing to add, not half a comment
    mine = "dist/\n# Egen kommentar.\n/snapshots/*\n!/snapshots/sfs-*.txt\n"
    assert merge_lines(mine, OLD_3, NEW_3) == ([], [])
    # made from 0.4.0: the whole new comment comes with the new rule, in place, above the package's exception
    mine = OLD_3 + "!/snapshots/sfs-*.txt\n"
    added, removed = merge_lines(mine, OLD_3, NEW_3)
    assert merged_text(mine, added, removed) == NEW_3 + "!/snapshots/sfs-*.txt\n"
    # a new comment with no new rule under it is not added on its own
    assert merge_lines("dist/\n", "dist/\n", "# Ny förklaring.\ndist/\n") == ([], [])
    # without the old version: a missing rule comes with its comment, a lone comment does not
    assert merge_lines("dist/\n", None, "# Om dist.\ndist/\n# Om x.\nx/\n# Ensam.\n")[0] == ["# Om x.", "x/"]


def test_gitignore_merge_without_old_version_only_adds():
    from kpkit.upgrade import merge_lines
    assert merge_lines("dist/\n/snapshots/\n", None, NEW_IGNORE)[1] == []
