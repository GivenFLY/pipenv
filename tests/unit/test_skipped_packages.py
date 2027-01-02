"""Packages that their marker excludes here are pinned for other platforms."""

from types import SimpleNamespace
from unittest import mock

import pytest

from pipenv.patched.pip._internal.index.package_finder import CandidateEvaluator
from pipenv.patched.pip._internal.models.candidate import InstallationCandidate
from pipenv.patched.pip._internal.models.link import Link
from pipenv.resolver.schema import LockedRequirement
from pipenv.routines.update import _is_required_by_another_package
from pipenv.utils import skipped
from pipenv.utils.locking import (
    pack_transitive_pins,
    transitive_pin_fingerprint,
    unpack_transitive_pins,
)

ENVIRONMENT = skipped._target_environment("3.13.1")
ELSEWHERE = "sys_platform == 'elsewhere'"


def _candidate(
    version, requires_python=None, yanked=False, platform=None, tag="py3-none"
):
    filename = (
        f"pkg-{version}-{tag}-{platform}.whl" if platform else f"pkg-{version}.tar.gz"
    )
    link = Link(
        f"https://example.invalid/{filename}",
        requires_python=requires_python,
        yanked_reason="" if yanked else None,
    )
    return InstallationCandidate("pkg", version, link)


def _resolver(*candidates):
    resolver = mock.Mock()
    resolver.hash_finder.find_all_candidates.return_value = list(candidates)
    resolver.hash_finder.make_candidate_evaluator.side_effect = lambda name, specifier: (
        CandidateEvaluator.create(name, specifier=specifier, ignore_compatibility=True)
    )
    resolver.collect_hashes.return_value = {"sha256:b", "sha256:a"}
    return resolver


@pytest.mark.parametrize(
    ("markers", "expected"),
    [
        (ELSEWHERE, "3.13.1"),
        ("python_version < '3.12'", "3.11.0"),
        ("python_version >= '3.15'", "3.15.0"),
        ("python_version < '3'", "2.7.0"),
        (f"{ELSEWHERE} and python_version < '3.10'", "3.9.0"),
        (f"{ELSEWHERE} or python_version < '3.10'", "3.13.1"),
        (f"({ELSEWHERE} or os_name == 'x') and python_version == '3.14'", "3.14.0"),
        ("'3.11' == python_version", "3.11.0"),
        ("python_full_version == '3.11.4'", "3.11.4"),
        ("python_full_version > '3.11.4' and python_version == '3.11'", "3.11.5"),
        ("python_version < '2'", None),
    ],
)
def test_python_for_marker(markers, expected):
    assert skipped._python_for_marker(markers, ENVIRONMENT) == expected


def test_pin_uses_the_newest_usable_version():
    entry = LockedRequirement(name="pkg", version="*", markers="python_version < '3.12'")
    resolver = _resolver(
        _candidate("1.0"),
        _candidate("2.0", requires_python=">=3.9"),
        _candidate("3.0", yanked=True),
        _candidate("4.0", requires_python=">=3.12"),
    )
    pinned = skipped._pin(resolver, entry, None, ENVIRONMENT)
    assert pinned.version == "==2.0"
    assert pinned.hashes == ("sha256:a", "sha256:b")
    assert pinned.markers == entry.markers


INTEL_MAC = "sys_platform == 'darwin' and platform_machine == 'x86_64'"


@pytest.mark.parametrize(
    ("markers", "platform", "expected"),
    [
        ("sys_platform == 'win32'", "win_amd64", True),
        ("sys_platform == 'win32'", "win32", True),
        ("sys_platform == 'win32'", "any", True),
        ("sys_platform == 'win32'", "manylinux_2_17_x86_64.manylinux2014_x86_64", False),
        ("platform_system == 'Windows'", "macosx_11_0_arm64", False),
        ("os_name == 'nt' and platform_machine == 'ARM64'", "win_amd64", False),
        (INTEL_MAC, "macosx_11_0_arm64", False),
        (INTEL_MAC, "macosx_10_9_x86_64", True),
        (INTEL_MAC, "macosx_10_9_universal2", True),
        ("sys_platform != 'linux'", "musllinux_1_2_aarch64", False),
        ("sys_platform == 'win32' or sys_platform == 'linux'", "linux_x86_64", True),
        ("python_version < '3.12'", "win_amd64", True),
        ("sys_platform == 'freebsd14'", "freebsd_14_0_release_amd64", True),
    ],
)
def test_supports_platform(markers, platform, expected):
    link = _candidate("1.0", platform=platform).link
    assert skipped._supports_wheel(link, markers, "3.11.0") is expected


@pytest.mark.parametrize(
    ("python", "tag", "expected"),
    [
        ("3.11.5", "cp311-cp311", True),
        ("3.11.5", "cp312-cp312", False),
        ("3.11.5", "cp310-abi3", True),
        ("3.11.5", "cp311-cp311t", False),
        ("3.11.5", "py2-none", False),
        ("3.7.0", "cp37-cp37m", True),
        ("2.7.0", "cp27-cp27mu", True),
    ],
)
def test_supports_wheel_interpreter_and_abi(python, tag, expected):
    link = _candidate("1.0", platform="win_amd64", tag=tag).link
    assert skipped._supports_wheel(link, "sys_platform == 'win32'", python) is expected


def test_pin_needs_a_file_for_the_platform():
    entry = LockedRequirement(name="pkg", version="*", markers=INTEL_MAC)
    old = _candidate("1.0", platform="macosx_10_9_x86_64")
    new = _candidate("2.0", platform="macosx_11_0_arm64")
    sdist = _candidate("3.0")
    assert skipped._pin(_resolver(old, new), entry, None, ENVIRONMENT).version == "==1.0"
    assert skipped._pin(_resolver(new), entry, None, ENVIRONMENT) is None
    assert (
        skipped._pin(_resolver(new, sdist), entry, None, ENVIRONMENT).version == "==3.0"
    )


@pytest.mark.parametrize(
    ("version", "expected"), [("*", "==1.5"), ("<2", "==1.5"), (">=2", "==3.0")]
)
def test_pin_shares_the_default_version_if_it_matches(version, expected):
    entry = LockedRequirement(name="pkg", version=version, markers=ELSEWHERE)
    pinned = skipped._pin(
        _resolver(_candidate("1.5"), _candidate("3.0")), entry, "1.5", ENVIRONMENT
    )
    assert pinned.version == expected


def test_pin_rejects_default_version_without_a_compatible_file():
    entry = LockedRequirement(name="pkg", version="*", markers=INTEL_MAC)
    resolver = _resolver(
        _candidate("1.0", platform="win_amd64"),
        _candidate("2.0", platform="macosx_10_9_x86_64"),
    )
    assert skipped._pin(resolver, entry, "1.0", ENVIRONMENT).version == "==2.0"


def test_pin_allows_later_patch_of_current_minor_on_another_platform():
    environment = skipped._target_environment("3.11.0")
    entry = LockedRequirement(
        name="pkg",
        version="*",
        markers="sys_platform == 'win32' and python_version == '3.11'",
    )
    resolver = _resolver(_candidate("1.0", requires_python=">3.11", platform="win_amd64"))
    assert skipped._pin(resolver, entry, None, environment).version == "==1.0"


def test_pin_rejects_artifact_requiring_a_patch_outside_the_marker():
    entry = LockedRequirement(
        name="pkg",
        version="*",
        markers="python_full_version < '3.11.4' and python_version == '3.11'",
    )
    resolver = _resolver(_candidate("1.0", requires_python=">=3.11.4"))
    assert skipped._pin(resolver, entry, None, ENVIRONMENT) is None


@pytest.mark.parametrize(
    ("version", "expected"),
    [("3.*", "==3.*"), ("1.0", "==1.0"), ("==*", "*"), ("*", "*"), (">=1", ">=1")],
)
def test_normalize_version(version, expected):
    entry = LockedRequirement(name="pkg", version=version)
    assert skipped._normalize_version(entry).version == expected


@pytest.mark.parametrize(
    "fields",
    [
        {"version": "==1.0", "markers": "python_version >= '3'"},
        {"version": "==1.0"},
        {"version": "==1.0", "markers": ELSEWHERE, "hashes": ("sha256:a",)},
        {"path": "./pkg", "markers": ELSEWHERE},
        {"file": "https://example.invalid/pkg.zip", "markers": ELSEWHERE},
    ],
)
def test_other_entries_are_not_pinned(fields):
    assert not skipped._needs_pin(LockedRequirement(name="pkg", **fields), ENVIRONMENT)


@pytest.mark.parametrize(
    ("entry", "pin", "recorded", "same_manifest", "expected"),
    [
        ({"markers": ELSEWHERE}, {"version": "==1.0"}, True, True, True),
        ({"markers": ELSEWHERE}, {"version": "==1.0"}, False, True, False),
        ({"markers": ELSEWHERE}, {"version": "==1.0"}, True, False, False),
        (
            {"markers": ELSEWHERE},
            {"version": "==1.0", "markers": ELSEWHERE},
            True,
            True,
            False,
        ),
        ({"markers": "python_version >= '3'"}, {"version": "==1.0"}, True, True, False),
        ("*", {"version": "==1.0"}, True, True, False),
        (
            {"markers": ELSEWHERE, "index": "pypi"},
            {"version": "==1.0", "index": "pypi"},
            True,
            True,
            True,
        ),
    ],
)
def test_is_required_by_another_package(entry, pin, recorded, same_manifest, expected):
    lockfile = SimpleNamespace(_pylock_marker_environment=lambda: ENVIRONMENT)
    project = SimpleNamespace(lockfile=lockfile)
    entries = {"pkg": entry, "parent": "*"}
    if recorded:
        recorded_entries = entries if same_manifest else {"pkg": entry}
        pin = {
            **pin,
            "transitive": transitive_pin_fingerprint(recorded_entries),
        }
    assert _is_required_by_another_package(project, entries, entry, pin) is expected


def test_transitive_evidence_is_kept_out_of_the_lock_entries():
    lockfile = {
        "_meta": {"hash": {"sha256": "abc"}},
        "default": {
            "My.Pkg": {"version": "==1.0", "transitive": "fingerprint"},
            "other": {"version": "==2.0"},
        },
    }
    packed = pack_transitive_pins(lockfile)
    assert packed["default"] == {
        "My.Pkg": {"version": "==1.0"},
        "other": {"version": "==2.0"},
    }
    evidence = {"my-pkg": {"version": "==1.0", "fingerprint": "fingerprint"}}
    assert packed["_meta"]["transitive_pins"] == {"default": evidence}
    # Writing a lock again that was only read, as uninstall does.
    assert pack_transitive_pins(packed) == packed
    assert unpack_transitive_pins(packed) == lockfile


@pytest.mark.parametrize("pins", [{}, {"pkg": {"version": "==2.0"}}])
def test_transitive_evidence_of_a_replaced_pin_is_dropped(pins):
    evidence = {"pkg": {"version": "==1.0", "fingerprint": "fingerprint"}}
    meta = {"transitive_pins": {"default": evidence}}
    assert pack_transitive_pins({"_meta": dict(meta), "default": pins}) == {
        "_meta": {},
        "default": pins,
    }
    assert unpack_transitive_pins({"_meta": dict(meta), "default": pins}) == {
        "_meta": {},
        "default": pins,
    }
