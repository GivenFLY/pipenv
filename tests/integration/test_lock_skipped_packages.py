"""The lock pins packages that a marker excludes on the locking platform."""

import os
import shutil
import sys
import tomllib
from hashlib import sha256

import pytest

from pipenv.patched.pip._vendor.packaging.markers import Marker
from pipenv.utils.pylock import PylockFile
from tests.integration.package_fixtures import add_to_index

pytestmark = [pytest.mark.lock, pytest.mark.markers]

OTHER = "darwin" if sys.platform == "win32" else "win32"


def _add_packages(index, packages):
    for args, kwargs in packages:
        wheel = add_to_index(index, *args, **kwargs)
        # pylock.toml needs the hashes from the index.
        page = wheel.with_name("index.html")
        for file in wheel.parent.glob("*.whl"):
            digest = sha256(file.read_bytes()).hexdigest()
            link = f'href="{file.name}"'
            hashed = f'href="{file.name}#sha256={digest}"'
            page.write_text(page.read_text().replace(link, hashed))


@pytest.fixture(params=["pip", "pure-python", "uv"])
def resolver_backend(request):
    if request.param == "uv" and shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    return request.param


@pytest.fixture
def lock(
    resolver_backend, pipenv_instance_pypi, local_package_server, tmp_path, monkeypatch
):
    monkeypatch.setenv("PIPENV_CACHE_DIR", str(tmp_path / "cache"))
    index, url = local_package_server

    def run(packages, sections, settings="", *, released=(), command=None, verify=False):
        _add_packages(index, packages)
        with pipenv_instance_pypi(index_url=url) as p:
            source = p.pipfile_path.read_text().partition("[packages]")[0]
            p.pipfile_path.write_text(f"{source}\n{sections}\n[pipenv]\n{settings}\n")
            result = p.pipenv(f"lock --resolver {resolver_backend}")
            assert result.returncode == 0, result.stderr
            if command:
                _add_packages(index, released)
                # Do not read the index pages from before the release.
                monkeypatch.setenv("PIPENV_CACHE_DIR", str(tmp_path / "new-cache"))
                monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "new-uv-cache"))
                result = p.pipenv(f"{command} --resolver {resolver_backend}")
                assert result.returncode == 0, result.stderr
            if verify:
                result = p.pipenv("verify")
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
        command="lock --categories packages",
        verify=True,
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


@pytest.mark.parametrize(
    "marker",
    [
        f"""sys_platform = "== '{OTHER}'" """,
        f"""markers = "sys_platform == '{OTHER}'" """,
    ],
)
def test_pin_matches_the_version_that_another_package_needs(lock, marker):
    lockfile, _ = lock(
        [
            _package("skipped", "1.0"),
            _package("skipped", "2.0"),
            _package("parent", "1.0", requires=["skipped<2"]),
        ],
        f"""
[packages]
parent = "*"
skipped = {{version = "*", {marker}}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    assert lockfile["default"]["skipped"]["hashes"]
    assert "markers" not in lockfile["default"]["skipped"]


def test_pin_covers_direct_and_transitive_platforms(lock):
    lockfile, pylock = lock(
        [
            _package("skipped", "1.0"),
            _package(
                "parent", "1.0", requires=[f"skipped; sys_platform == '{sys.platform}'"]
            ),
        ],
        f"""
[packages]
parent = {{version = "*", markers = "sys_platform == '{sys.platform}'"}}
skipped = {{version = "*", markers = "sys_platform == '{OTHER}'"}}
""",
        "use_pylock = true",
    )
    pin = lockfile["default"]["skipped"]
    [package] = [package for package in pylock.packages if package["name"] == "skipped"]
    for marker_text in (pin["markers"], package["marker"]):
        marker = Marker(marker_text)
        group = {"dependency_groups": frozenset({"default"})}
        assert marker.evaluate(
            {**group, "sys_platform": sys.platform}, context="lock_file"
        )
        assert marker.evaluate({**group, "sys_platform": OTHER}, context="lock_file")
        assert not marker.evaluate(
            {**group, "sys_platform": "unrelated"}, context="lock_file"
        )
    assert pin["version"] == "==1.0"
    assert pin["hashes"]


@pytest.mark.skipif(sys.platform != "linux", reason="Both requirements must be inactive")
def test_category_keeps_its_pin_for_a_different_platform(lock):
    lockfile, _ = lock(
        [
            _package("skipped", "1.0", tag="py3-none-win_amd64"),
            _package("skipped", "2.0", tag="py3-none-macosx_11_0_arm64"),
        ],
        """
[packages]
skipped = {version = "*", markers = "sys_platform == 'win32'"}

[dev-packages]
skipped = {version = "*", markers = "platform_system == 'Darwin'"}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    pin = lockfile["develop"]["skipped"]
    assert pin["version"] == "==2.0"
    assert pin["markers"] == "platform_system == 'Darwin'"
    assert pin["hashes"]


def test_active_default_pin_does_not_overwrite_an_inactive_category_pin(lock):
    other_system = "Windows" if OTHER == "win32" else "Darwin"
    lockfile, _ = lock(
        [_package("skipped", "1.0"), _package("skipped", "2.0")],
        f"""
[packages]
skipped = {{version = "==1.0", markers = "sys_platform == '{sys.platform}'"}}

[dev-packages]
skipped = {{version = "==2.0", markers = "platform_system == '{other_system}'"}}
""",
        verify=True,
    )
    assert lockfile["develop"]["skipped"]["version"] == "==2.0"
    assert (
        lockfile["develop"]["skipped"]["markers"]
        == f"platform_system == '{other_system}'"
    )


def test_pin_accepts_a_wheel_for_a_later_patch_release(lock, local_package_server):
    root, _ = local_package_server
    target = "win_amd64" if OTHER == "win32" else "macosx_11_0_arm64"
    _add_packages(root, [_package("skipped", "1.0", tag=f"cp311-cp311-{target}")])
    page = root / "skipped" / "index.html"
    page.write_text(
        page.read_text().replace("<a href", '<a data-requires-python="&gt;=3.11.4" href')
    )

    lockfile, pylock = lock(
        [],
        f"""
[packages]
skipped = {{version = "*", markers = "sys_platform == '{OTHER}' and python_version == '3.11'"}}
""",
        "use_pylock = true",
    )
    pin = lockfile["default"]["skipped"]
    assert pin["version"] == "==1.0"
    assert pin["hashes"]
    assert [(p["name"], p["version"]) for p in pylock.packages] == [("skipped", "1.0")]


def test_mixed_case_skipped_name_has_one_pin(lock):
    lockfile, pylock = lock(
        [
            _package("pyyaml", "1.0"),
            _package("pyyaml", "2.0"),
            _package("parent", "1.0", requires=["pyyaml<2"]),
        ],
        f"""
[packages]
parent = "*"
PyYAML = {{version = "*", markers = "sys_platform == '{OTHER}'"}}
""",
        "use_pylock = true",
    )
    assert [
        pin["version"]
        for name, pin in lockfile["default"].items()
        if name.lower() == "pyyaml"
    ] == ["==1.0"]
    assert [p["version"] for p in pylock.packages if p["name"] == "pyyaml"] == ["1.0"]


def test_conflicting_skipped_pin_fails_lock(
    resolver_backend,
    pipenv_instance_pypi,
    local_package_server,
):
    root, url = local_package_server
    _add_packages(
        root,
        [
            _package("skipped", "1.0"),
            _package("skipped", "2.0"),
            _package("parent", "1.0", requires=["skipped<2"]),
        ],
    )
    with pipenv_instance_pypi(index_url=url) as p:
        source = p.pipfile_path.read_text().partition("[packages]")[0]
        p.pipfile_path.write_text(f"""{source}
[packages]
parent = "*"
skipped = {{version = "==2.0", markers = "sys_platform == '{OTHER}'"}}
""")
        result = p.pipenv(f"lock --resolver {resolver_backend}")
        assert result.returncode != 0
        diagnostic = " ".join(result.stderr.split())
        assert "resolved to ==1.0" in diagnostic
        assert "requires '==2.0'" in diagnostic
        assert not p.pipfile_path.with_name("Pipfile.lock").exists()


@pytest.mark.parametrize(
    "wheel",
    [
        "ios_13_0_arm64_iphoneos",
        "android_26_arm64_v8a",
        "pyemscripten_2025_0_wasm32",
        "wasi_wasm32",
    ],
)
def test_mobile_or_wasm_wheel_does_not_match_a_desktop_marker(lock, wheel):
    target = "win_amd64" if OTHER == "win32" else "macosx_11_0_arm64"
    lockfile, _ = lock(
        [
            _package("skipped", "1.0", tag=f"py3-none-{target}"),
            _package("skipped", "2.0", tag=f"py3-none-{wheel}"),
        ],
        f"""
[packages]
skipped = {{version = "*", markers = "sys_platform == '{OTHER}'"}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"


def test_pin_can_skip_excluded_patch_releases(lock, local_package_server):
    root, _ = local_package_server
    _add_packages(root, [_package("skipped", "1.0"), _package("skipped", "2.0")])
    page = root / "skipped" / "index.html"
    page.write_text(
        page.read_text().replace(
            '<a href="skipped-2.0-',
            '<a data-requires-python="&gt;=3.9,!=3.9.0,!=3.9.1" href="skipped-2.0-',
        )
    )
    lockfile, _ = lock(
        [],
        f"""
[packages]
skipped = {{version = "*", markers = "sys_platform == '{OTHER}' and python_version == '3.9'"}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==2.0"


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


def test_pin_has_a_file_for_the_platform_of_the_marker(lock):
    here, other = "manylinux_2_17_x86_64", "win_amd64"
    if OTHER == "darwin":
        here, other = "win_amd64", "macosx_11_0_arm64"
    lockfile, _ = lock(
        [
            _package("skipped", "1.0", tag=f"py3-none-{other}"),
            _package("skipped", "2.0", tag=f"py3-none-{here}"),
        ],
        f"""
[packages]
skipped = {{version = "*", sys_platform = "== '{OTHER}'"}}
""",
    )
    assert lockfile["default"]["skipped"]["version"] == "==1.0"
    assert lockfile["default"]["skipped"]["hashes"]


@pytest.mark.parametrize(
    ("specifier", "marker", "releases", "expected"),
    [
        (
            "*",
            f"sys_platform == '{OTHER}' and python_version == '3.11'",
            [("1.0", "cp311-cp311"), ("2.0", "cp312-cp312")],
            "1.0",
        ),
        (
            ">=1",
            (
                f"sys_platform == '{OTHER}' and python_full_version > '3.11.4' "
                "and python_version == '3.11'"
            ),
            [("1.0", "py3-none")],
            "1.0",
        ),
        (
            ">=1.0rc1",
            f"sys_platform == '{OTHER}'",
            [("1.0rc1", "py3-none"), ("2.0", "py3-none-manylinux_2_17_x86_64")],
            "1.0rc1",
        ),
    ],
)
def test_pin_uses_a_release_compatible_with_the_marker(
    lock, specifier, marker, releases, expected
):
    target = "win_amd64" if OTHER == "win32" else "macosx_11_0_arm64"
    lockfile, pylock = lock(
        [
            _package(
                "skipped", version, tag=f"{tag}-{target}" if tag.count("-") == 1 else tag
            )
            for version, tag in releases
        ],
        f"""
[packages]
skipped = {{version = "{specifier}", markers = "{marker}"}}
""",
        "use_pylock = true",
    )
    assert lockfile["default"]["skipped"]["version"] == f"=={expected}"
    assert lockfile["default"]["skipped"]["hashes"]
    assert [(package["name"], package["version"]) for package in pylock.packages] == [
        ("skipped", expected)
    ]


@pytest.mark.parametrize(
    ("command", "expected"),
    [("upgrade other", "1.0"), ("upgrade skipped", "1.1"), ("update --lock-only", "1.1")],
)
def test_upgrade_moves_only_named_packages(lock, command, expected):
    names = ("skipped", "other")
    lockfile, pylock = lock(
        [_package(name, "1.0") for name in names],
        f"""
[packages]
other = "*"
skipped = {{version = "*", sys_platform = "== '{OTHER}'"}}
""",
        "use_pylock = true",
        released=[_package(name, "1.1") for name in names],
        command=command,
    )
    locked = lockfile["default"]
    assert locked["skipped"]["version"] == f"=={expected}"
    assert locked["other"]["version"] == ("==1.0" if "skipped" in command else "==1.1")
    [package] = [p for p in pylock.packages if p["name"] == "skipped"]
    assert package["version"] == expected
    digests = {f"sha256:{wheel['hashes']['sha256']}" for wheel in package["wheels"]}
    assert digests == set(locked["skipped"]["hashes"])


@pytest.mark.parametrize(
    ("index", "settings"),
    [
        ("", ""),
        (', index = "{name}"', ""),
        ("", 'lock_format = "pylock"'),
    ],
    ids=["implicit-index", "explicit-index", "pylock"],
)
def test_partial_lock_follows_a_pin_that_another_package_needs(
    pipenv_instance_pypi,
    local_package_server,
    tmp_path,
    monkeypatch,
    index,
    settings,
):
    monkeypatch.setenv("PIPENV_CACHE_DIR", str(tmp_path / "cache"))
    root, url = local_package_server
    packages = [
        _package("skipped", "1.0"),
        _package("skipped", "2.0"),
        _package("parent", "1.0", requires=["skipped<2"]),
        _package("consumer", "1.0", requires=["skipped"]),
        _package("consumer", "2.0", requires=["skipped>=2"]),
    ]
    _add_packages(root, packages)
    with pipenv_instance_pypi(index_url=url) as p:
        source = p.pipfile_path.read_text().partition("[packages]")[0]
        name = tomllib.loads(source)["source"][0]["name"]
        pipfile = f"""{source}
[pipenv]
{settings}
[packages]
parent = "*"
skipped = {{version = "*", markers = "sys_platform == '{OTHER}'"{index.format(name=name)}}}
"""
        p.pipfile_path.write_text(pipfile)
        result = p.pipenv("lock")
        assert result.returncode == 0, result.stderr
        p.pipfile_path.write_text(f'{pipfile}[dev-packages]\nconsumer = "*"\n')
        result = p.pipenv("lock --categories dev-packages")
        assert result.returncode == 0, result.stderr
        result = p.pipenv("verify")
        assert result.returncode == 0, result.stderr
        if settings:
            pylock = PylockFile.from_path(p.pipfile_path.parent / "pylock.toml")
            versions = {
                package["name"]: package["version"] for package in pylock.packages
            }
        else:
            versions = {
                name: pin["version"]
                for section in ("default", "develop")
                for name, pin in p.lockfile[section].items()
            }
        # Removing the parent invalidates the recorded transitive requirement.
        p.pipfile_path.write_text(
            p.pipfile_path.read_text().replace('parent = "*"\n', "")
        )
        result = p.pipenv("lock --categories dev-packages")
        assert result.returncode == 0, result.stderr
        assert p.pipenv("verify").returncode != 0
    # consumer 2.0 does not work with the locked version of skipped.
    assert {name: version.removeprefix("==") for name, version in versions.items()} == {
        "parent": "1.0",
        "skipped": "1.0",
        "consumer": "1.0",
    }


@pytest.mark.parametrize("form", ["implicit-index", "explicit-index", "pylock"])
def test_partial_lock_detects_new_inactive_marker(
    resolver_backend,
    pipenv_instance_pypi,
    local_package_server,
    form,
):
    root, url = local_package_server
    _add_packages(root, [_package("skipped", "1.0"), _package("consumer", "1.0")])
    with pipenv_instance_pypi(index_url=url) as p:
        source = p.pipfile_path.read_text().partition("[packages]")[0]
        name = tomllib.loads(source)["source"][0]["name"]
        index = f', index = "{name}"' if form == "explicit-index" else ""
        settings = 'lock_format = "pylock"' if form == "pylock" else ""
        manifest = f"""{source}
[pipenv]
{settings}
[packages]
skipped = {{version = "*"{index}}}
[dev-packages]
consumer = "*"
"""
        p.pipfile_path.write_text(manifest)
        result = p.pipenv(f"lock --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        marker = f"""sys_platform = "== '{OTHER}'" """
        changed = manifest.replace(f'"*"{index}}}', f'"*"{index}, {marker}}}')
        p.pipfile_path.write_text(changed)
        result = p.pipenv(f"lock --categories dev-packages --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        assert p.pipenv("verify").returncode != 0


@pytest.mark.parametrize("settings", ["", 'lock_format = "pylock"'])
def test_upgrade_refreshes_evidence_for_an_unchanged_transitive_pin(
    resolver_backend,
    pipenv_instance_pypi,
    local_package_server,
    settings,
):
    root, url = local_package_server
    _add_packages(
        root,
        [
            _package("skipped", "1.0"),
            _package("parent", "1.0", requires=["skipped<2"]),
            _package("other", "1.0"),
        ],
    )
    with pipenv_instance_pypi(index_url=url) as p:
        source = p.pipfile_path.read_text().partition("[packages]")[0]
        manifest = f"""{source}
[pipenv]
{settings}
[packages]
other = "*"
parent = "*"
skipped = {{version = "*", markers = "sys_platform == '{OTHER}'"}}
"""
        p.pipfile_path.write_text(manifest)
        result = p.pipenv(f"lock --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        p.pipfile_path.write_text(manifest.replace('other = "*"', 'other = ">=1.0"'))
        result = p.pipenv(f"upgrade other --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        result = p.pipenv("verify")
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("lock_format", ["pipfile", "pylock", "both"])
def test_lock_with_a_required_excluded_package_is_portable(
    resolver_backend,
    pipenv_instance_pypi,
    local_package_server,
    tmp_path,
    monkeypatch,
    lock_format,
):
    root, url = local_package_server
    _add_packages(
        root,
        [
            _package("skipped", "1.0"),
            _package("parent", "1.0", requires=["skipped"]),
            _package("consumer", "1.0"),
        ],
    )
    with pipenv_instance_pypi(index_url=url) as p:
        source = p.pipfile_path.read_text().partition("[packages]")[0]
        manifest = f"""{source}
[pipenv]
lock_format = "{lock_format}"
[packages]
parent = "*"
skipped = {{version = "*", markers = "sys_platform == '{OTHER}'"}}
[dev-packages]
consumer = "*"
"""
        p.pipfile_path.write_text(manifest)
        result = p.pipenv(f"lock --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        # An install rejects lock entries with unknown keys.
        for command in ("sync", "install --deploy", "requirements"):
            result = p.pipenv(command)
            assert result.returncode == 0, result.stderr
        result = p.pipenv("run pip list")
        assert "skipped" in result.stdout

        # Lock another category on a machine with another kernel.
        machine = tmp_path / "machine"
        machine.mkdir()
        (machine / "sitecustomize.py").write_text(
            "import platform\nplatform.release = platform.version = lambda: 'other'\n"
        )
        monkeypatch.setenv("PYTHONPATH", str(machine), prepend=os.pathsep)
        p.pipfile_path.write_text(
            manifest.replace('consumer = "*"', 'consumer = ">=1.0"')
        )
        result = p.pipenv(f"lock --categories dev-packages --resolver {resolver_backend}")
        assert result.returncode == 0, result.stderr
        result = p.pipenv("verify")
        assert result.returncode == 0, result.stderr
