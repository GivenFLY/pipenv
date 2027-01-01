# NOTE (T3.1 audit): these tests are intentionally FAILING and document
# confirmed bugs found by the subprocess decode audit. They are not meant to
# pass until T3.2 applies the fixes. Do not "fix" them by weakening the
# assertions; T3.2 must fix the underlying source.
# Run with: python -m pytest tests/unit/test_encoding_audit.py
# The rest of the unit suite stays green; this file is the documented
# exception.

import locale
import os
import stat
import sys
import types
from pathlib import Path

import pytest

# b"C:\\Users\\...python.exe" encoded in cp932 — not valid UTF-8.
CP932_PATH = "C:\\Users\\テスト\\python.exe".encode("cp932")


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_where_powershell_legacy_codepage_child(monkeypatch, tmp_path):
    """PEP 686: a native ``where`` child emitting a legacy OEM code page
    must not crash the caller.

    On Windows, ``where.exe`` writes its output in the OEM code page
    (cp932/cp936/cp1252), not UTF-8. Under PEP 686 (or any UTF-8-locale
    host), ``subprocess.run(..., text=True)`` without ``encoding=`` decodes
    as UTF-8, so non-ASCII path bytes raise UnicodeDecodeError. The current
    code only catches (SubprocessError, FileNotFoundError), so the error
    propagates out of ``_get_powershell_path()``.

    Skips on hosts whose default text encoding is not UTF-8 (the mismatch
    cannot manifest there).
    """
    if (locale.getencoding() or "").lower().replace("-", "") != "utf8":
        pytest.skip("host does not decode subprocess text as UTF-8")

    fake_dir = tmp_path / "bin"
    fake_dir.mkdir()
    fake = fake_dir / "where"
    _write_executable(
        fake,
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.stdout.buffer.write({CP932_PATH!r} + b'\\n')\n",
    )
    monkeypatch.setenv("PATH", f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    from pipenv.utils.funktools import _get_powershell_path

    # Must not raise UnicodeDecodeError; any non-crashing outcome is fine.
    _get_powershell_path()


def test_py_launcher_list_paths_legacy_codepage(monkeypatch, tmp_path):
    """PEP 686: ``py --list-paths`` on a localized Windows emits the OEM
    code page; pipenv's subprocess_run forces encoding='utf-8', so a
    non-ASCII path raises UnicodeDecodeError and find_python_from_py_launcher()
    silently returns None (the broad ``except Exception`` swallows it).

    Simulated cross-platform by faking the ``py`` launcher and forcing
    os.name='nt'. Deterministic on every host because subprocess_run always
    decodes UTF-8.
    """
    from pipenv.utils import virtualenv

    fake_dir = tmp_path / "winbin"
    fake_dir.mkdir()
    fake_py = fake_dir / "py"
    line = b"-V:3.12 *  " + CP932_PATH + b"\n"
    _write_executable(
        fake_py,
        f"#!{sys.executable}\nimport sys\nsys.stdout.buffer.write({line!r})\n",
    )

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setenv("PATH", f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    result = virtualenv.find_python_from_py_launcher("3.12")
    # A correct implementation returns the decoded path (possibly with
    # replacement characters); returning None means the launcher output was
    # dropped on the floor.
    assert result is not None


def test_icacls_invocation_uses_os_codepage_not_preferredencoding(monkeypatch, tmp_path):
    """PEP 686 semantics: locale.getpreferredencoding() returns UTF-8 under
    UTF-8 mode, while icacls.exe emits the OEM/ANSI code page. The encoding
    handed to subprocess must be locale.getencoding().

    Simulates PEP 686 (getpreferredencoding -> 'utf-8') against a Japanese
    Windows box (getencoding -> 'cp932').
    """
    from pipenv.utils import funktools

    monkeypatch.setattr(locale, "getpreferredencoding", lambda *a, **k: "utf-8")
    monkeypatch.setattr(locale, "getencoding", lambda *a, **k: "cp932")

    class FakeOs:
        name = "nt"

        def __getattr__(self, name):
            return getattr(os, name)

    monkeypatch.setattr(funktools, "os", FakeOs())
    monkeypatch.setattr(funktools, "_get_current_user", lambda: "S-1-5-fake")
    monkeypatch.setattr(funktools, "_find_icacls_exe", lambda: "icacls")

    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["encoding"] = kwargs.get("encoding")
        return types.SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("subprocess.run", fake_run)

    target = tmp_path / "somefile"
    target.write_text("x")
    funktools.set_write_bit(target)

    assert recorded["encoding"] == "cp932"
