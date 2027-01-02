"""Project files give a certain package name or none (#7248)."""

from pathlib import Path

import pytest

from pipenv.utils.dependencies import find_package_name_from_directory


@pytest.mark.parametrize(
    "files, expected",
    [
        ({"setup.py": "setup(name='py')", "setup.cfg": "[metadata]\nname = cfg"}, "py"),
        ({"setup.py": "setup()", "setup.cfg": "[metadata]\nname = cfg"}, "cfg"),
        ({"setup.py": "setup(name=x)", "setup.cfg": "[metadata]\nname = cfg"}, None),
        ({"setup.cfg": "[metadata]\nname = cfg"}, "cfg"),
        ({"pyproject.toml": "[project]\nname = 'a'", "setup.py": "setup(name='b')"}, "a"),
        ({"PKG-INFO": "Name: a\n", "setup.py": "setup(name=x)"}, "a"),
        ({}, None),
    ],
)
def test_order_of_files(tmp_path, files, expected):
    for name, text in files.items():
        (tmp_path / name).write_text(text)

    assert find_package_name_from_directory(tmp_path) == expected


@pytest.mark.parametrize(
    "filename, template",
    [
        ("PKG-INFO", b"Name: %s\nAuthor: caf\xe9\n"),
        ("setup.cfg", b"[metadata]\nname = %s\nauthor = caf\xe9\n"),
        ("pyproject.toml", b"[project]\nname = '%s'\ndescription = 'caf\xe9'\n"),
    ],
)
def test_undecodable_bytes_matter_only_in_the_name(tmp_path, filename, template):
    (tmp_path / filename).write_bytes(template % b"mypkg")
    assert find_package_name_from_directory(tmp_path) == "mypkg"
    (tmp_path / filename).write_bytes(template % b"caf\xe9")
    assert find_package_name_from_directory(tmp_path) is None


def test_unreadable_file_gives_no_name(tmp_path, monkeypatch):
    (tmp_path / "setup.py").write_text("setup(name='py')")
    (tmp_path / "setup.cfg").write_text("[metadata]\nname = cfg")
    read_bytes = Path.read_bytes

    def read(path):
        if path.name == "setup.py":
            raise PermissionError(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    assert find_package_name_from_directory(tmp_path) is None
