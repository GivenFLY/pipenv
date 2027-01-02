"""Stage 2 of PEP 832 (#7067): writing and removing ``.venv`` redirects."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from pipenv.exceptions import VirtualenvException
from pipenv.utils import virtualenv


def make_project(tmp_path, venv=None, settings=None):
    project_dir = tmp_path / "project"
    project_dir.mkdir(exist_ok=True)
    venv = venv or (tmp_path / "central" / "env")
    return SimpleNamespace(
        pipfile=SimpleNamespace(project_directory=str(project_dir), parsed={}),
        settings=settings if settings is not None else {},
        venv_locator=SimpleNamespace(location=venv, exists=True),
        s=SimpleNamespace(PIPENV_USE_SYSTEM=False),
    )


@pytest.mark.utils
def test_write_redirect_for_new_outside_environment(tmp_path):
    project = make_project(tmp_path)
    assert virtualenv.write_venv_redirect(project) is True
    redirect = tmp_path / "project" / ".venv"
    assert redirect.read_text(encoding="utf-8") == f"{tmp_path / 'central' / 'env'}\n"


@pytest.mark.utils
@pytest.mark.parametrize("existing", ["file", "dir"])
def test_write_redirect_never_overwrites_existing_dot_venv(tmp_path, existing):
    project = make_project(tmp_path)
    dot_venv = tmp_path / "project" / ".venv"
    if existing == "file":
        dot_venv.write_text("other tool", encoding="utf-8")
    else:
        dot_venv.mkdir()
    assert virtualenv.write_venv_redirect(project) is False
    if existing == "file":
        assert dot_venv.read_text(encoding="utf-8") == "other tool"
    else:
        assert dot_venv.is_dir()


@pytest.mark.utils
def test_write_redirect_opt_out(tmp_path):
    project = make_project(tmp_path, settings={"venv_redirect": False})
    assert virtualenv.write_venv_redirect(project) is False
    assert not (tmp_path / "project" / ".venv").exists()


@pytest.mark.utils
def test_write_redirect_failure_does_not_raise(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    monkeypatch.setattr(Path, "open", mock.Mock(side_effect=PermissionError("read-only")))
    assert virtualenv.write_venv_redirect(project) is False


@pytest.mark.utils
def test_write_redirect_skips_in_project_environment(tmp_path):
    project = make_project(tmp_path, venv=tmp_path / "project" / ".venv")
    assert virtualenv.write_venv_redirect(project) is False
    assert not (tmp_path / "project" / ".venv").exists()


@pytest.mark.utils
def test_reusing_existing_environment_adds_no_redirect(tmp_path):
    project = make_project(tmp_path)
    virtualenv.ensure_virtualenv(project)
    assert not (tmp_path / "project" / ".venv").exists()


@pytest.mark.utils
def test_cleanup_removes_only_own_redirect(tmp_path):
    venv = tmp_path / "central" / "env"
    venv.mkdir(parents=True)
    project = make_project(tmp_path, venv=venv)
    redirect = tmp_path / "project" / ".venv"
    assert virtualenv.write_venv_redirect(project)
    assert virtualenv.cleanup_virtualenv(project) is True
    assert not venv.exists()
    assert not redirect.exists()


@pytest.mark.utils
def test_cleanup_preserves_replaced_redirect_to_same_environment(tmp_path):
    project = make_project(tmp_path)
    project.venv_locator.location.mkdir(parents=True)
    assert virtualenv.write_venv_redirect(project)
    redirect = tmp_path / "project" / ".venv"
    replacement = redirect.with_name("replacement")
    replacement.write_bytes(redirect.read_bytes())
    replacement.replace(redirect)
    assert virtualenv.cleanup_virtualenv(project)
    assert redirect.exists()


@pytest.mark.utils
def test_cleanup_preserves_redirect_without_ownership_record(tmp_path):
    project = make_project(tmp_path)
    venv = project.venv_locator.location
    venv.mkdir(parents=True)
    redirect = tmp_path / "project" / ".venv"
    redirect.write_text(f"{venv}\n", encoding="utf-8")
    assert virtualenv.cleanup_virtualenv(project)
    assert redirect.read_text(encoding="utf-8") == f"{venv}\n"


@pytest.mark.utils
def test_cleanup_leaves_other_tools_redirect(tmp_path):
    venv = tmp_path / "central" / "env"
    venv.mkdir(parents=True)
    project = make_project(tmp_path, venv=venv)
    redirect = tmp_path / "project" / ".venv"
    redirect.write_text(str(tmp_path / "elsewhere"), encoding="utf-8")
    assert virtualenv.cleanup_virtualenv(project) is True
    assert redirect.read_text(encoding="utf-8") == str(tmp_path / "elsewhere")


@pytest.mark.utils
def test_cleanup_leaves_relative_redirect_to_same_environment(tmp_path):
    # Pipenv only writes absolute redirects; a relative one is another
    # tool's, even when it selects the environment being removed.
    venv = tmp_path / "manual-env"
    venv.mkdir()
    project = make_project(tmp_path, venv=venv)
    redirect = tmp_path / "project" / ".venv"
    redirect.write_text("../manual-env\n", encoding="utf-8")
    assert virtualenv.cleanup_virtualenv(project) is True
    assert not venv.exists()
    assert redirect.read_text(encoding="utf-8") == "../manual-env\n"


def git_project(tmp_path, gitignore=None):
    project = make_project(tmp_path)
    project_dir = tmp_path / "project"
    subprocess.run(["git", "init", "-q"], cwd=project_dir, check=True)
    if gitignore is not None:
        (project_dir / ".gitignore").write_text(gitignore, encoding="utf-8")
    return project


@pytest.mark.utils
@pytest.mark.parametrize(
    ("gitignore", "hint"),
    [(None, True), (".venv/\n", True), (".venv\n", False)],
)
def test_git_hint_states(tmp_path, monkeypatch, gitignore, hint):
    project = git_project(tmp_path, gitignore)
    printed = []
    monkeypatch.setattr(
        virtualenv.err, "print", lambda *a, **k: printed.append(" ".join(map(str, a)))
    )
    assert virtualenv.write_venv_redirect(project) is True
    text = "\n".join(printed)
    assert ("Git isn't ignoring it" in text) is hint
    if gitignore is not None:
        assert (tmp_path / "project" / ".gitignore").read_text() == gitignore


@pytest.mark.utils
def test_no_git_hint_outside_repository(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    printed = []
    monkeypatch.setattr(
        virtualenv.err, "print", lambda *a, **k: printed.append(" ".join(map(str, a)))
    )
    assert virtualenv.write_venv_redirect(project) is True
    assert printed == []


def make_redirected_project(tmp_path, content):
    project = make_project(tmp_path, venv=tmp_path / "project" / content)
    project.venv_locator.get_location = lambda: project.venv_locator.location
    project.venv_locator.name = "env"
    (tmp_path / "project" / ".venv").write_text(content, encoding="utf-8")
    return project


@pytest.mark.utils
@pytest.mark.parametrize("content", ["..", "."])
def test_cleanup_keeps_a_directory_with_the_project(tmp_path, capsys, content):
    project = make_redirected_project(tmp_path, content)
    (project.venv_locator.location / "pyvenv.cfg").touch()
    assert virtualenv.cleanup_virtualenv(project) is False
    assert (tmp_path / "project" / ".venv").exists()
    assert (project.venv_locator.location / "pyvenv.cfg").exists()
    assert "contains the project" in " ".join(capsys.readouterr().err.split())


@pytest.mark.utils
@pytest.mark.parametrize("is_virtualenv", [False, True])
def test_cleanup_of_a_redirect_needs_a_virtualenv(tmp_path, is_virtualenv):
    project = make_redirected_project(tmp_path, "../shared")
    shared = tmp_path / "shared"
    (shared / "bin").mkdir(parents=True)
    (shared / "bin" / "activate").touch()
    if is_virtualenv:
        (shared / "pyvenv.cfg").touch()
    assert virtualenv.cleanup_virtualenv(project) is is_virtualenv
    assert shared.exists() is not is_virtualenv


@pytest.mark.utils
@pytest.mark.parametrize("content", ["..", "../shared"])
def test_no_virtualenv_among_other_files(tmp_path, monkeypatch, content):
    project = make_redirected_project(tmp_path, content)
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "notes.txt").touch()
    create = mock.Mock()
    monkeypatch.setattr(virtualenv, "subprocess_run", create)
    with pytest.raises(VirtualenvException, match="other files"):
        virtualenv.do_create_virtualenv(project, python="python")
    create.assert_not_called()


@pytest.mark.utils
@pytest.mark.parametrize("in_ram", [False, True])
def test_leftovers_of_an_own_environment_are_not_foreign(tmp_path, monkeypatch, in_ram):
    """Pipenv writes ``.venv`` itself, and ignores it for a RAM environment."""
    monkeypatch.setenv("WORKON_HOME", str(tmp_path / "central"))
    project = make_project(tmp_path)
    project.s.PIPENV_VENV_IN_RAM = in_ram
    project.pipfile.location = str(tmp_path / "project" / "Pipfile")
    location = tmp_path / ("ram" if in_ram else "central") / "env"
    project.venv_locator = SimpleNamespace(
        name="env", location=location, get_location=lambda: location
    )
    (tmp_path / "project" / ".venv").write_text(f"{tmp_path / 'central' / 'env'}\n")
    # A failed removal can delete pyvenv.cfg and the record first.
    (location / "bin").mkdir(parents=True)
    (location / "bin" / "python").touch()

    assert virtualenv._reason_to_keep(project, location) is None
    create = mock.Mock(side_effect=RuntimeError("reached"))
    monkeypatch.setattr(virtualenv, "python_version", create)
    with pytest.raises(RuntimeError, match="reached"):
        virtualenv.do_create_virtualenv(project, python="python")
    assert virtualenv.cleanup_virtualenv(project) is True
    assert not location.exists()
