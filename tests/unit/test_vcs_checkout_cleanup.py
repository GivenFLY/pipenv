import subprocess
import tempfile

import pytest

from pipenv.patched.pip._internal.req.constructors import install_req_from_line
from pipenv.utils.dependencies import determine_vcs_revision_hash


@pytest.fixture
def repository(tmp_path):
    path = tmp_path / "repository"
    path.mkdir()
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*git, "init", "-q"], check=True)
    (path / "setup.py").write_text("")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "--no-gpg-sign", "-m", "x"], check=True)
    return path


@pytest.mark.parametrize("ref", [None, "missing"])
def test_revision_lookup_deletes_the_checkout(tmp_path, monkeypatch, repository, ref):
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_dir))
    head = subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"], text=True
    ).strip()
    url = f"git+{repository.as_uri()}" + (f"@{ref}" if ref else "")
    package = install_req_from_line(f"demo @ {url}")

    revision = determine_vcs_revision_hash(package, "git", ref)

    # A failed checkout falls back to the requested revision.
    assert revision == (ref or head)
    assert not list(temp_dir.iterdir())
