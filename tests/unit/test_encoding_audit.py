"""Pipenv on systems whose locale encoding is not UTF-8."""

import contextlib
import io
import locale
import os
import subprocess
import sys
import types
from unittest import mock

import pytest

from pipenv import environments
from pipenv.cli.command import cmd_activate
from pipenv.routines.shell import do_shell
from pipenv.utils import PipenvConsole, funktools, virtualenv
from pipenv.utils.venv_locator import VenvLocator


@pytest.mark.parametrize(
    "codepage, output_encoding, path",
    [
        # The launcher bundled with Python writes UTF-8 on every system.
        ("cp1252", "utf-8", "C:\\Users\\José\\python.exe"),
        ("cp932", "utf-8", "C:\\Users\\テスト\\python.exe"),
        # The Python install manager writes the ANSI code page.
        ("cp1252", "cp1252", "C:\\Users\\José\\python.exe"),
        ("cp932", "cp932", "C:\\Users\\テスト\\python.exe"),
    ],
)
def test_py_launcher_path_is_decoded(monkeypatch, codepage, output_encoding, path):
    stdout = f" -V:3.12 *        {path}\r\n".encode(output_encoding)
    monkeypatch.setattr(locale, "getencoding", lambda: codepage)
    monkeypatch.setattr(
        virtualenv, "os", types.SimpleNamespace(name="nt", environ=os.environ)
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: subprocess.CompletedProcess(args, 0, stdout, b""),
    )

    assert virtualenv.find_python_from_py_launcher("3.12") == path


def test_powershell_is_found_on_path_without_decoding_output(monkeypatch):
    path = "C:\\ツール\\powershell.exe"
    monkeypatch.setattr(funktools, "_walk_for_powershell", lambda path: None)
    monkeypatch.setattr(funktools.shutil, "which", {"powershell": path}.get)
    monkeypatch.setattr(subprocess, "run", mock.Mock(side_effect=AssertionError))

    assert funktools._get_powershell_path() == path


def test_icacls_output_uses_the_locale_encoding_in_utf8_mode(monkeypatch, tmp_path):
    # In UTF-8 mode, the default from Python 3.15 on, only getencoding()
    # still returns the code page.
    monkeypatch.setattr(locale, "getpreferredencoding", lambda *args: "utf-8")
    monkeypatch.setattr(locale, "getencoding", lambda: "cp932")

    class WindowsOs:
        name = "nt"

        def __getattr__(self, name):
            return getattr(os, name)

    monkeypatch.setattr(funktools, "os", WindowsOs())
    monkeypatch.setattr(funktools, "_get_current_user", lambda: "S-1-5-fake")
    monkeypatch.setattr(funktools, "_find_icacls_exe", lambda: "icacls")
    run = mock.Mock(return_value=types.SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setattr(subprocess, "run", run)

    target = tmp_path / "somefile"
    target.write_text("x")
    funktools.set_write_bit(target)

    assert run.call_args.kwargs["encoding"] == "cp932"
    assert run.call_args.kwargs["errors"] == "replace"


@pytest.mark.parametrize(
    "script, exists", [("activate_this.py", True), ("python", False)]
)
def test_virtualenv_without_shell_scripts_exists(monkeypatch, tmp_path, script, exists):
    # virtualenv writes only activate_this.py when the filesystem encoding
    # cannot represent the path as UTF-8.
    scripts = tmp_path / "bin"
    scripts.mkdir()
    (scripts / script).touch()
    monkeypatch.setattr(VenvLocator, "location", tmp_path)
    monkeypatch.setattr(VenvLocator, "scripts_location", scripts)

    assert VenvLocator(mock.Mock()).exists is exists


@pytest.fixture
def venv_without_shell_scripts(monkeypatch, tmp_path):
    (tmp_path / "activate_this.py").touch()
    monkeypatch.setattr(VenvLocator, "location", tmp_path)
    monkeypatch.setattr(VenvLocator, "scripts_location", tmp_path)
    project = mock.Mock()
    project.s.PIPENV_SHELL_FANCY = False
    project.venv_locator = VenvLocator(project)
    return project


def test_activate_refuses_a_missing_script(
    monkeypatch, capsys, venv_without_shell_scripts
):
    monkeypatch.setattr("pipenv.utils.project.ensure_project", mock.Mock())
    state = mock.Mock(project=venv_without_shell_scripts)

    with pytest.raises(SystemExit) as error:
        cmd_activate(mock.Mock(), state)

    assert error.value.code == 1
    out, stderr = capsys.readouterr()
    assert out == ""
    assert "pipenv run" in stderr


@pytest.mark.parametrize("fancy", [False, True])
def test_only_fancy_shell_works_without_scripts(
    monkeypatch, venv_without_shell_scripts, fancy
):
    shell = mock.Mock()
    monkeypatch.setattr("pipenv.routines.shell.ensure_project", mock.Mock())
    monkeypatch.setattr("pipenv.shells.choose_shell", lambda project: shell)
    monkeypatch.setattr(os, "environ", os.environ.copy())

    expected = contextlib.nullcontext() if fancy else pytest.raises(SystemExit)
    with expected:
        do_shell(venv_without_shell_scripts, fancy=fancy)

    assert shell.fork.called is fancy
    assert not shell.fork_compat.called


@pytest.mark.parametrize(
    "encodings, expected",
    [
        (("utf-8", "utf-8"), True),
        (("iso8859-1", "utf-8"), False),
        (("utf-8", "cp1252"), False),
    ],
)
def test_can_encode_requires_every_stream(encodings, expected):
    streams = [io.TextIOWrapper(io.BytesIO(), encoding=name) for name in encodings]
    assert environments._can_encode("✔✘", *streams) is expected


def test_can_encode_accepts_missing_streams():
    # pythonw.exe sets sys.stdout and sys.stderr to None.
    assert environments._can_encode("✔", None, io.StringIO())


@pytest.mark.parametrize("encoding, marker", [("iso8859-1", ""), ("utf-8", "✔ ")])
@pytest.mark.skipif(os.name == "nt", reason="Windows never shows emojis by default")
def test_status_text_fits_the_output_encoding(encoding, marker):
    drop = {"CI", "TF_BUILD", "PIPENV_HIDE_EMOJIS"}
    env = {k: v for k, v in os.environ.items() if k not in drop}
    code = "from pipenv import environments as e; print(e.PIPENV_SPINNER_OK_TEXT.format('ok'))"
    result = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        env={**env, "PYTHONIOENCODING": encoding},
    )
    assert result.stdout.decode(encoding).strip() == f"{marker}ok"


@pytest.mark.parametrize(
    "encoding, expected",
    [("cp1252", "\\u2714 José \\u6570"), ("utf-8", "✔ José 数")],
)
def test_console_escapes_what_stdout_cannot_encode(monkeypatch, encoding, expected):
    stdout = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
    monkeypatch.setattr(sys, "stdout", stdout)

    PipenvConsole(highlight=False).print("✔ José 数")

    assert stdout.buffer.getvalue().decode(encoding).strip() == expected


@pytest.mark.parametrize(
    "encoding, spinner", [("iso8859-1", "bouncingBar"), ("utf-8", "dots")]
)
@pytest.mark.skipif(os.name == "nt", reason="Windows always uses the ASCII spinner")
def test_default_spinner_fits_stdout(monkeypatch, encoding, spinner):
    for name in ("PIPENV_NOSPIN", "PIPENV_SPINNER", "CI", "TF_BUILD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(environments, "PIPENV_IS_CI", False)
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding=encoding))

    assert environments.Setting().PIPENV_SPINNER == spinner


def test_console_escapes_text_for_legacy_windows_consoles(monkeypatch):
    # On a Windows console without VT support, Rich writes the segments
    # directly instead of rendering them to one string first.
    from pipenv.patched.pip._vendor.rich import console as rich_console

    written = []
    package = "pipenv.patched.pip._vendor.rich"
    monkeypatch.setitem(
        sys.modules,
        f"{package}._win32_console",
        types.SimpleNamespace(LegacyWindowsTerm=lambda file: file),
    )
    monkeypatch.setitem(
        sys.modules,
        f"{package}._windows_renderer",
        types.SimpleNamespace(
            legacy_windows_render=lambda buffer, term: written.extend(buffer)
        ),
    )
    monkeypatch.setattr(rich_console, "WINDOWS", True)
    monkeypatch.setattr(rich_console, "get_fileno", lambda file: 1)
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    console = PipenvConsole(file=stdout, highlight=False, legacy_windows=True)

    console.print("José 数", style="bold")

    assert "".join(segment.text for segment in written) == "José \\u6570\n"
