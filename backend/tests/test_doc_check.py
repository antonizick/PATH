"""The docs lint (scripts/doc_check.py, Phase 15): it passes on the shipped docs and
catches the mistakes it exists for. Pure file checks; no database, no network."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("doc_check", ROOT / "scripts/doc_check.py")
doc_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doc_check)


def test_shipped_docs_are_clean(capsys):
    assert doc_check.main([]) == 0, capsys.readouterr().out


def test_slugs_match_github():
    assert (
        doc_check.slug("macOS and Windows (WSL2): best effort")
        == "macos-and-windows-wsl2-best-effort"
    )
    assert (
        doc_check.slug("6 Model router answers · 18 Every model")
        == "6-model-router-answers--18-every-model"
    )
    assert doc_check.slug("`docker-group`") == "docker-group"


def test_catches_broken_links_and_commands(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text(
        "See [x](nope.md) and [y](../README.md#no-such-heading).\n"
        "Run `./manage.sh frobnicate`, `./deploy.sh fly` and `bash install.sh --nope`.\n"
        "```\n[ignored](inside-a-fence.md)\n```\n"
    )
    links = doc_check.check_links([str(bad)])
    assert any("nope.md: no such file" in p for p in links)
    assert not any("inside-a-fence" in p for p in links)
    cmds = doc_check.check_commands([str(bad)])
    assert any("frobnicate" in p for p in cmds)
    assert any("./deploy.sh fly" in p for p in cmds)
    assert any("--nope" in p for p in cmds)


def test_readme_quickstart_is_the_install_guides_local_block():
    # scripts/incus-docs.sh runs the INSTALL.md block; the README must say the same.
    assert doc_check.block("README.md", "quickstart") == doc_check.block(
        "docs/guides/INSTALL.md", "local-install"
    )
    assert "bash install.sh" in doc_check.block("docs/guides/INSTALL.md", "server-install")


def test_every_failure_key_has_a_troubleshooting_section():
    assert doc_check.check_failure_keys() == []
