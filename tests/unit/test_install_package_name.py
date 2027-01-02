"""An install may ask the build backend for a missing Pipfile key (#7248)."""

import io
import tarfile
import zipfile
from types import SimpleNamespace

import pytest

from pipenv.project import Project
from pipenv.utils.dependencies import (
    PackageNameError,
    determine_package_name,
    expansive_install_req_from_line,
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "Pipfile").write_text("[packages]\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PIPENV_PIPFILE", raising=False)
    return Project(chdir=False)


@pytest.mark.parametrize("kind", ["dir", "tgz", "tar", "tar.xz"])
def test_name_from_backend(project, tmp_path, monkeypatch, kind):
    source = tmp_path / "source"
    source.mkdir()
    (source / "setup.py").write_text("setup(name=read_name())\n")
    calls = []

    def build(root, *, quiet):
        assert quiet
        assert (root / "setup.py").is_file()
        calls.append(root)
        return SimpleNamespace(name="actual")

    monkeypatch.setattr("pipenv.resolver.direct_refs._build_tree_metadata", build)
    line = "./source"
    if kind != "dir":
        line = f"./source.{kind}"
        with tarfile.open(
            line, {"tgz": "w:gz", "tar": "w", "tar.xz": "w:xz"}[kind]
        ) as archive:
            archive.add(source, arcname="release")

    package, _ = expansive_install_req_from_line(line)
    _, _, name = project.pipfile.add_package(package, line)
    assert name == "actual"
    # The update pass parses the same line into a new requirement.
    assert project.pipfile.generate_entry(line, line, category="packages")[1] == "actual"
    assert len(calls) == 1


@pytest.mark.parametrize("vcs", [False, True])
def test_name_from_subdirectory(tmp_path, monkeypatch, vcs):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "outer"\n')
    sub = tmp_path / "sub project"
    sub.mkdir()
    (sub / "pyproject.toml").write_text('[project]\nname = "inner"\n')
    url = tmp_path.as_uri() + "#subdirectory=sub%20project"
    if vcs:
        url = "git+" + url
        monkeypatch.setattr(
            "pipenv.utils.unpack.unpack_url",
            lambda **kwargs: SimpleNamespace(path=str(tmp_path)),
        )
    package, _ = expansive_install_req_from_line(url)
    assert determine_package_name(package) == "inner"


def test_lookup_does_not_run_build_hooks(project, tmp_path, monkeypatch):
    # The same entry lookup is used by uninstall.
    (tmp_path / "setup.py").write_text("setup(name=read_name())\n")
    monkeypatch.setattr(
        "pipenv.resolver.direct_refs._build_tree_metadata",
        lambda *args, **kwargs: pytest.fail("unexpected build"),
    )
    with pytest.raises(ValueError):
        project.pipfile.generate_entry(".", ".", category="packages")
    line = f"actual @ {tmp_path.as_uri()}"
    assert project.pipfile.add_package(line, line)[2] == "actual"
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "actual"\n')
    assert project.pipfile.add_package(".", ".")[2] == "actual"


@pytest.mark.parametrize("suffix", ["TGZ", "Tar.Gz", "TAR.XZ", "ZIP"])
def test_archive_suffix_ignores_case(tmp_path, monkeypatch, suffix):
    monkeypatch.chdir(tmp_path)
    content = b'[project]\nname = "actual"\n'
    if suffix == "ZIP":
        with zipfile.ZipFile("Dep.ZIP", "w") as archive:
            archive.writestr("dep/pyproject.toml", content)
    else:
        mode = "w:xz" if suffix == "TAR.XZ" else "w:gz"
        with tarfile.open(f"Dep.{suffix}", mode) as archive:
            info = tarfile.TarInfo("dep/pyproject.toml")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    package, _ = expansive_install_req_from_line(f"./Dep.{suffix}")
    assert determine_package_name(package) == "actual"


@pytest.mark.parametrize("suffix", ["tar.gz", "tar.xz"])
def test_truncated_archive_reports_name_error(tmp_path, monkeypatch, suffix):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / f"dep.{suffix}"
    with tarfile.open(path, f"w:{suffix[4:]}") as archive:
        archive.addfile(tarfile.TarInfo("dep/pyproject.toml"))
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    package, _ = expansive_install_req_from_line(f"./dep.{suffix}")
    with pytest.raises(PackageNameError, match="Name it explicitly"):
        determine_package_name(package)


@pytest.mark.parametrize("compression", [zipfile.ZIP_DEFLATED, zipfile.ZIP_LZMA])
def test_corrupt_archive_reports_name_error(tmp_path, monkeypatch, compression):
    monkeypatch.chdir(tmp_path)
    name = "dep/pyproject.toml"
    path = tmp_path / "dep.zip"
    with zipfile.ZipFile(path, "w", compression) as archive:
        archive.writestr(name, '[project]\nname = "actual"\n')
        size = archive.getinfo(name).compress_size
    data = bytearray(path.read_bytes())
    start = 30 + len(name)  # The local file header precedes the member's data.
    if compression == zipfile.ZIP_LZMA:
        start += 9  # Keep the LZMA properties valid.
        size -= 9
    data[start : start + size] = b"\xff" * size
    path.write_bytes(data)
    package, _ = expansive_install_req_from_line("./dep.zip")
    with pytest.raises(PackageNameError, match="Name it explicitly"):
        determine_package_name(package)
