"""Packages that their marker excludes here are pinned for other platforms."""

from types import SimpleNamespace
from unittest import mock

import pytest

from pipenv.patched.pip._vendor.packaging.version import Version
from pipenv.resolver.schema import LockedRequirement
from pipenv.utils import skipped

ENVIRONMENT = skipped._target_environment("3.13.1")
ELSEWHERE = "sys_platform == 'elsewhere'"


def _candidate(version, requires_python=None, yanked=False):
    link = SimpleNamespace(requires_python=requires_python, is_yanked=yanked)
    return SimpleNamespace(version=Version(version), link=link)


def _resolver(*candidates):
    resolver = mock.Mock()
    resolver.hash_finder.find_best_candidate.return_value = SimpleNamespace(
        applicable_candidates=list(candidates)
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


@pytest.mark.parametrize(
    ("version", "expected"), [("*", "==1.5"), ("<2", "==1.5"), (">=2", "==3.0")]
)
def test_pin_shares_the_default_version_if_it_matches(version, expected):
    entry = LockedRequirement(name="pkg", version=version, markers=ELSEWHERE)
    pinned = skipped._pin(_resolver(_candidate("3.0")), entry, "1.5", ENVIRONMENT)
    assert pinned.version == expected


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
