"""``pipenv --where``, ``--venv`` and ``--py`` print any path when stdout is redirected."""

import io
import os
import subprocess
import sys
from unittest import mock

import pytest

from pipenv.cli import command
from pipenv.utils import virtualenv
from pipenv.utils.display import print_path

# cp1252 (the ANSI code page of Western European Windows) has no "Ł" or "数".
UNENCODABLE = os.path.join("C:\\", "Users", "Łukasz", "数据")


def _cp1252_stdout(monkeypatch):
    # On Windows, piped or redirected stdout uses the ANSI code page, e.g. cp1252.
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    return stdout


def _written(stdout):
    stdout.flush()
    return stdout.buffer.getvalue()


def _line(path, encoding="utf-8"):
    # A text stream ends the line with os.linesep, which is CRLF on Windows.
    return f"{path}{os.linesep}".encode(encoding)


def test_print_path_writes_a_path_stdout_cannot_encode_as_utf8(monkeypatch):
    stdout = _cp1252_stdout(monkeypatch)
    print_path(UNENCODABLE)
    assert _written(stdout) == _line(UNENCODABLE)


def test_print_path_keeps_the_stdout_encoding_when_it_can(monkeypatch):
    stdout = _cp1252_stdout(monkeypatch)
    print_path("C:\\Users\\José")
    assert _written(stdout) == _line("C:\\Users\\José", "cp1252")


@pytest.mark.parametrize("in_virtualenv", [False, True])
def test_do_where_bare_prints_a_path_stdout_cannot_encode(monkeypatch, in_virtualenv):
    stdout = _cp1252_stdout(monkeypatch)
    project = mock.MagicMock()
    project.pipfile.exists = True
    project.pipfile.project_directory = UNENCODABLE
    project.venv_locator.location = UNENCODABLE
    virtualenv.do_where(project, virtualenv=in_virtualenv, bare=True)
    assert _written(stdout) == _line(UNENCODABLE)


def test_do_py_bare_prints_a_path_stdout_cannot_encode(monkeypatch):
    stdout = _cp1252_stdout(monkeypatch)
    python = os.path.join(UNENCODABLE, "Scripts", "python.exe")
    project = mock.MagicMock()
    project.venv_locator.exists = True
    project.venv_locator._which.return_value = python
    command.do_py(project, bare=True)
    assert _written(stdout) == _line(python)


@pytest.mark.parametrize("flag", ["--where", "--venv"])
def test_flag_prints_a_path_stdout_cannot_encode(tmp_path, flag):
    project_dir = tmp_path / "数据"
    project_dir.mkdir()
    (project_dir / "Pipfile").write_text("[packages]\n", encoding="utf-8")
    # ``--venv`` only needs an activate script to find the virtualenv.
    for scripts, activate in (("Scripts", "activate.bat"), ("bin", "activate")):
        (project_dir / ".venv" / scripts).mkdir(parents=True)
        (project_dir / ".venv" / scripts / activate).write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PIPENV_PIPFILE": str(project_dir / "Pipfile"),
        "PIPENV_VENV_IN_PROJECT": "1",
        "PIPENV_IGNORE_VIRTUALENVS": "1",
        # What a redirected stdout gets on Windows, on any platform.
        "PYTHONIOENCODING": "cp1252",
    }
    result = subprocess.run(
        [sys.executable, "-c", "from pipenv import cli; cli()", flag],
        check=False,
        capture_output=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    expected = project_dir.resolve()
    if flag == "--venv":
        expected = expected / ".venv"
    assert result.stdout.decode("utf-8").strip() == str(expected)
