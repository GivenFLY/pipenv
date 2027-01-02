"""The lock pins packages that a marker excludes on the locking platform."""

import shutil
import sys
from hashlib import sha256

import pytest

from pipenv.utils.pylock import PylockFile
from tests.integration.package_fixtures import add_to_index

pytestmark = [pytest.mark.lock, pytest.mark.markers]

OTHER = "darwin" if sys.platform == "win32" else "win32"


@pytest.fixture(params=["pip", "pure-python", "uv"])
def lock(request, pipenv_instance_pypi, local_package_server, tmp_path, monkeypatch):
    if request.param == "uv" and shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    monkeypatch.setenv("PIPENV_CACHE_DIR", str(tmp_path / "cache"))
    index, url = local_package_server

    def run(packages, sections, settings=""):
        for args, kwargs in packages:
            wheel = add_to_index(index, *args, **kwargs)
            # pylock.toml needs the hashes from the index.
            page = wheel.with_name("index.html")
            for file in wheel.parent.glob("*.whl"):
                digest = sha256(file.read_bytes()).hexdigest()
                link = f'href="{file.name}"'
                hashed = f'href="{file.name}#sha256={digest}"'
                page.write_text(page.read_text().replace(link, hashed))
        with pipenv_instance_pypi(index_url=url) as p:
            source = p.pipfile_path.read_text().partition("[packages]")[0]
            p.pipfile_path.write_text(f"{source}\n{sections}\n[pipenv]\n{settings}\n")
            result = p.pipenv(f"lock --resolver {request.param}")
            assert result.returncode == 0, result.stderr
            pylock = p.pipfile_path.parent / "pylock.toml"
            return p.lockfile, PylockFile.from_path(pylock) if pylock.exists() else None

    return run


def _package(name, version, **kwargs):
    return (name, version), kwargs


@pytest.mark.parametrize(
    "entry",
    [
        f"""{{version = "1.*", sys_platform = "== '{OTHER}'"}}""",
        f"""{{version = "<2", markers = "sys_platform == '{OTHER}'"}}""",
    ],
)
def test_range_is_pinned_with_hashes(lock, entry):
    packages = [_package("skipped", v) for v in ("1.0", "1.1", "2.0")]
    lockfile, pylock = lock(
        packages, f"[packages]\nskipped = {entry}", "use_pylock = true"
    )
    locked = lockfile["default"]["skipped"]
    assert locked["version"] == "==1.1"
    assert locked["hashes"]
    assert locked["markers"] == f"sys_platform == '{OTHER}'"
    assert [(p["name"], p["version"]) for p in pylock.packages] == [("skipped", "1.1")]


def test_categories_share_a_pin(lock):
    lockfile, _ = lock(
        [_package("skipped", "1.0"), _package("skipped", "2.0")],
        f"""
[packages]
skipped = {{version = "<2", sys_platform = "== '{OTHER}'"}}

[dev-packages]
skipped = {{version = "*", sys_platform = "== '{OTHER}'"}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    assert lockfile["develop"]["skipped"]["version"] == "==1.0"


@pytest.mark.parametrize(
    "marker", ["python_version < '3.5'", f"sys_platform == '{OTHER}'"]
)
def test_pin_does_not_constrain_a_category_on_this_platform(lock, marker):
    lockfile, _ = lock(
        [
            _package("skipped", "1.0"),
            _package("skipped", "2.0"),
            _package("parent", "1.0", requires=["skipped<2"]),
        ],
        f"""
[packages]
skipped = {{version = "*", markers = "{marker}"}}

[dev-packages]
parent = "*"
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==2.0"
    assert lockfile["develop"]["skipped"]["version"] == "==1.0"
    assert "markers" not in lockfile["develop"]["skipped"]


def test_category_keeps_a_shared_package_for_this_platform(lock):
    lockfile, _ = lock(
        [
            _package("skipped", "1.0"),
            _package("skipped", "2.0"),
            _package("parent", "1.0", requires=["skipped"]),
        ],
        f"""
[packages]
skipped = {{version = "<2", sys_platform = "== '{OTHER}'"}}

[dev-packages]
parent = "*"
""",
    )
    # One version for all platforms, but without the marker of [packages].
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    assert lockfile["develop"]["skipped"]["version"] == "==1.0"
    assert "markers" not in lockfile["develop"]["skipped"]


def test_pin_matches_the_version_that_another_package_needs(lock):
    lockfile, _ = lock(
        [
            _package("skipped", "1.0"),
            _package("skipped", "2.0"),
            _package("parent", "1.0", requires=["skipped<2"]),
        ],
        f"""
[packages]
parent = "*"
skipped = {{version = "*", sys_platform = "== '{OTHER}'"}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    assert lockfile["default"]["skipped"]["hashes"]


def test_missing_package_does_not_fail_the_lock(lock):
    lockfile, _ = lock(
        [_package("other", "1.0")],
        f"""
[packages]
other = "*"
missing = {{version = ">=5", sys_platform = "== '{OTHER}'"}}
""",
    )
    assert lockfile["default"]["missing"]["version"] == ">=5"
    assert lockfile["default"]["other"]["version"] == "==1.0"
