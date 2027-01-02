"""Pin the packages that their marker excludes on the locking platform.

No backend resolves such a package, because its dependencies may not be
available here. But the lock is also used on the platforms that need the
package, so its entry still needs an exact version and hashes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from pipenv.patched.pip._vendor.packaging import tags
from pipenv.patched.pip._vendor.packaging.markers import (
    InvalidMarker,
    Marker,
    Variable,
    default_environment,
)
from pipenv.patched.pip._vendor.packaging.specifiers import (
    InvalidSpecifier,
    SpecifierSet,
)
from pipenv.patched.pip._vendor.packaging.utils import canonicalize_name
from pipenv.patched.pip._vendor.packaging.version import InvalidVersion, Version
from pipenv.utils import err

if TYPE_CHECKING:
    from pipenv.resolver.schema import LockedRequirement, ResolverRequest

_PYTHON_VARIABLES = {"python_version", "python_full_version"}
# Python versions to look for when a marker excludes the target Python.
_PYTHON_VERSIONS = ("2.7", *(f"3.{minor}" for minor in range(40)))


def _target_environment(python_full_version: str | None) -> dict[str, Any]:
    environment: dict[str, Any] = dict(default_environment())
    if python_full_version:
        environment["python_full_version"] = python_full_version
        environment["python_version"] = ".".join(python_full_version.split(".")[:2])
    return environment


def _is_excluded(markers: str | None, environment: Mapping[str, Any]) -> bool:
    if not markers:
        return False
    try:
        return not Marker(markers).evaluate(dict(environment))
    except InvalidMarker:
        return False


def _clauses_hold(
    nodes: Any, variables: set[str], environment: Mapping[str, Any]
) -> bool:
    """Evaluate only the clauses with these variables; others count as true."""
    groups: list[list[bool]] = [[]]
    for node in nodes:
        if node == "or":
            groups.append([])
        elif isinstance(node, list):
            groups[-1].append(_clauses_hold(node, variables, environment))
        elif isinstance(node, tuple):
            names = {part.value for part in node if isinstance(part, Variable)}
            groups[-1].append(
                not names & variables
                or Marker(" ".join(part.serialize() for part in node)).evaluate(
                    dict(environment)
                )
            )
    return any(all(group) for group in groups)


def _python_clauses_hold(nodes: Any, environment: Mapping[str, Any]) -> bool:
    return _clauses_hold(nodes, _PYTHON_VARIABLES, environment)


def _wheel_platforms(tag: str) -> list[dict[str, str]]:
    """The marker values a wheel platform tag establishes."""
    if tag == "any":
        return [{}]
    if tag == "win32" or tag.startswith("win_"):
        system = {"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt"}
        machines = {"win32": ["x86"], "win_amd64": ["AMD64"], "win_arm64": ["ARM64"]}
        found = machines.get(tag)
    elif match := re.fullmatch(r"macosx_\d+_\d+_(\w+)", tag):
        system = {
            "sys_platform": "darwin",
            "platform_system": "Darwin",
            "os_name": "posix",
        }
        fat = {"universal2": ["arm64", "x86_64"], "intel": ["x86_64", "i386"]}
        found = fat.get(match[1], [match[1]])
    elif match := re.fullmatch(
        r"(?:linux|manylinux(?:1|2010|2014|_\d+_\d+)|musllinux_\d+_\d+)_(\w+)", tag
    ):
        system = {
            "sys_platform": "linux",
            "platform_system": "Linux",
            "os_name": "posix",
        }
        found = [match[1]]
    elif match := re.fullmatch(r"freebsd_(\d+)_\d+_\w+_(\w+)", tag):
        system = {
            "sys_platform": f"freebsd{match[1]}",
            "platform_system": "FreeBSD",
            "os_name": "posix",
        }
        found = [match[2]]
    elif tag.startswith("ios_"):
        return [{"sys_platform": "ios", "platform_system": "iOS", "os_name": "posix"}]
    elif tag.startswith("android_"):
        return [
            {"sys_platform": "android", "platform_system": "Android", "os_name": "posix"}
        ]
    elif tag.startswith(("pyemscripten_", "emscripten_")):
        return [
            {
                "sys_platform": "emscripten",
                "platform_system": "Emscripten",
                "os_name": "posix",
            }
        ]
    elif tag.startswith("wasi_"):
        return [{"sys_platform": "wasi", "platform_system": "WASI", "os_name": "posix"}]
    else:
        return []
    return [{**system, "platform_machine": machine} for machine in found or ()]


@lru_cache(maxsize=64)
def _cpython_wheel_tags(python: tuple[int, ...]) -> frozenset[tags.Tag]:
    """Build interpreter and ABI tags independently of the locking machine."""
    interpreter = f"cp{''.join(map(str, python))}"
    abis = [interpreter]
    if python < (3, 8):
        abis.append(f"{interpreter}m")
    if python < (3, 3):
        abis.append(f"{interpreter}mu")
    supported = set(tags.cpython_tags(python, abis, ["any"]))
    if python >= (3, 13):
        supported.update(tags.cpython_tags(python, [f"{interpreter}t"], ["any"]))
    return frozenset(supported)


def _supports_wheel(link: Any, markers: str, python: str) -> bool:
    if not link.is_wheel:
        return True
    from pipenv.patched.pip._internal.models.wheel import Wheel

    nodes = Marker(markers)._markers
    environment = _target_environment(python)
    version = Version(python).release[:2]
    generic = set(tags.compatible_tags(version, platforms=["any"]))
    cpython = _cpython_wheel_tags(version)
    for tag in Wheel(link.filename).file_tags:
        portable_tag = tags.Tag(tag.interpreter, tag.abi, "any")
        if tag.interpreter.startswith("cp"):
            if portable_tag not in cpython:
                continue
            implementation = {
                "implementation_name": "cpython",
                "platform_python_implementation": "CPython",
            }
        elif tag.interpreter.startswith("py"):
            if portable_tag not in generic:
                continue
            implementation = {}
        else:
            # Implementation-specific wheels (such as pp311) still name a
            # Python major/minor even when their ABI differs from CPython's.
            minor_version = "".join(map(str, version))
            if not tag.interpreter.endswith(minor_version):
                continue
            implementation = (
                {"implementation_name": "pypy", "platform_python_implementation": "PyPy"}
                if tag.interpreter.startswith("pp")
                else {}
            )
        for platform in _wheel_platforms(tag.platform):
            target = {**environment, **platform, **implementation}
            variables = _PYTHON_VARIABLES | platform.keys() | implementation.keys()
            if _clauses_hold(nodes, variables, target):
                return True
    return False


def _patch_boundaries(condition: str):
    for major, minor, patch in re.findall(r"\b(\d+)\.(\d+)(?:\.(\d+))?\b", condition):
        for offset in (0, 1, -1):
            if (adjacent := int(patch or "0") + offset) >= 0:
                yield f"{major}.{minor}.{adjacent}"


def _python_for_marker(markers: str, environment: Mapping[str, Any]) -> str | None:
    """The Python that a package with this marker has to support.

    That is the target Python, or the closest one that the marker allows:
    3.11 for ``python_version < '3.12'`` when locking with Python 3.13.
    """
    nodes = Marker(markers)._markers
    target = Version(environment["python_full_version"].removesuffix("+"))
    if _python_clauses_hold(nodes, environment):
        return target.base_version

    def distance(python_version: str) -> tuple[int, int]:
        version = Version(python_version)
        return abs(version.major - target.major), abs(version.minor - target.minor)

    # Sample either side of a patch boundary as well as the boundary itself.
    # A strict interval can exclude both the named version and the .0 release.
    versions = dict.fromkeys(f"{version}.0" for version in _PYTHON_VERSIONS)
    versions.update(dict.fromkeys(_patch_boundaries(markers)))
    for full_version in sorted(versions, key=distance):
        if _python_clauses_hold(nodes, _target_environment(full_version)):
            return full_version
    return None


def _supports_python(requires_python: str | None, python: str) -> bool:
    try:
        return SpecifierSet(requires_python or "").contains(python, prereleases=True)
    except InvalidSpecifier:
        return True  # Like pip, ignore invalid metadata.


def _supports_target(link: Any, markers: str, python: str) -> bool:
    if _supports_python(link.requires_python, python) and _supports_wheel(
        link, markers, python
    ):
        return True
    if not link.requires_python:
        return False

    # The closest Python selected from the marker is a sample of its minor
    # version. The artifact may require a later patch of that same minor.
    minor = ".".join(python.split(".")[:2])
    nodes = Marker(markers)._markers
    versions = dict.fromkeys(_patch_boundaries(f"{markers} {link.requires_python}"))
    return any(
        _supports_python(link.requires_python, alternate)
        and _python_clauses_hold(nodes, _target_environment(alternate))
        and _supports_wheel(link, markers, alternate)
        for alternate in versions
        if alternate.startswith(f"{minor}.") and alternate != python
    )


def _exact_version(version: str | None) -> str | None:
    """The version of an ``==`` pin, or None for a range, ``*`` or ``==3.*``."""
    if not version or not version.startswith("=="):
        return None
    try:
        return str(Version(version.removeprefix("==")))
    except InvalidVersion:
        return None


def _normalize_version(entry: LockedRequirement) -> LockedRequirement:
    """Add the ``==`` that a Pipfile may leave out, as in ``3.*``."""
    version = (entry.version or "").strip()
    if version in ("*", "==*"):
        return replace(entry, version="*")
    if version and version[0] not in "=<>!~":
        return replace(entry, version=f"=={version}")
    return entry


def _needs_pin(entry: LockedRequirement, environment: Mapping[str, Any]) -> bool:
    return bool(
        entry.version
        and not entry.hashes
        and not (entry.vcs or entry.file or entry.path or entry.editable)
        and _is_excluded(entry.markers, environment)
    )


def _pin(
    resolver: Any,
    entry: LockedRequirement,
    default_version: str | None,
    environment: Mapping[str, Any],
) -> LockedRequirement | None:
    from pipenv.patched.pip._internal.req.constructors import install_req_from_line

    specifier = SpecifierSet("" if entry.version == "*" else entry.version or "")
    version = _exact_version(entry.version)
    if version is None:
        markers = entry.markers or ""
        python = _python_for_marker(markers, environment)
        if python is None:
            return None
        # This finder does not check the compatibility with this platform. So
        # check Requires-Python, and that the version has a file for a platform
        # of the marker: the newest one may have dropped it.
        finder = resolver.hash_finder
        candidates = [
            candidate
            for candidate in finder.find_all_candidates(entry.name)
            if not candidate.link.is_yanked
            and _supports_target(candidate.link, markers, python)
        ]
        # Prefer the default pin when the categories can use the same artifact.
        preferred = Version(default_version) if default_version is not None else None
        if (
            preferred is not None
            and specifier.contains(preferred, prereleases=True)
            and any(candidate.version == preferred for candidate in candidates)
        ):
            version = str(preferred)
        else:
            # Apply release policy after checking compatibility, so an
            # incompatible final release cannot suppress a compatible prerelease.
            evaluator = finder.make_candidate_evaluator(entry.name, specifier)
            applicable = evaluator.get_applicable_candidates(candidates)
            if not applicable:
                return None
            version = str(max(candidate.version for candidate in applicable))
    pinned = f"=={version}"
    hashes = resolver.collect_hashes(install_req_from_line(f"{entry.name}{pinned}"))
    return replace(entry, version=pinned, hashes=tuple(sorted(hashes or ())))


def pin_skipped_packages(
    request: ResolverRequest, locked: Sequence[LockedRequirement]
) -> tuple[LockedRequirement, ...]:
    """Give each package that its marker excludes here a version and hashes.

    An entry that cannot be pinned keeps its specifier, with a warning. It is
    not needed on this platform, so it must not make the lock fail.
    """
    environment = _target_environment(request.python_marker_override)
    if not any(_needs_pin(entry, environment) for entry in locked):
        return tuple(locked)

    from pipenv.project import Project
    from pipenv.utils.dependencies import get_pipfile_category_using_lockfile_section
    from pipenv.utils.fileutils import create_tracked_tempdir
    from pipenv.utils.resolver import Resolver

    project = Project(chdir=False)
    category = get_pipfile_category_using_lockfile_section(request.category)
    pipfile_entries = {
        canonicalize_name(name): entry
        for name, entry in project.pipfile.get_section(category).items()
        if isinstance(entry, Mapping)
    }
    index_lookup = {
        name: entry["index"]
        for name, entry in pipfile_entries.items()
        if entry.get("index")
    }
    index_lookup.update(
        {canonicalize_name(entry.name): entry.index for entry in locked if entry.index}
    )
    resolver = Resolver(
        set(),
        create_tracked_tempdir(suffix="-requirements", prefix="pipenv-"),
        project,
        [
            {"name": s.name, "url": s.url, "verify_ssl": s.verify_ssl}
            for s in request.sources
        ],
        index_lookup=index_lookup,
        pre=request.options.pre,
        extra_pip_args=list(request.extra_pip_args),
    )
    resolver.cool_down_cutoff = request.options.cool_down_cutoff
    default_deps = request.resolved_default_deps
    default_versions = {
        canonicalize_name(entry.name): _exact_version(_normalize_version(entry).version)
        for entry in (default_deps.entries if default_deps else ())
        if _is_excluded(entry.markers, environment)
    }

    result = []
    for entry in locked:
        name = canonicalize_name(entry.name)
        if not _needs_pin(entry, environment) or pipfile_entries.get(name, {}).get(
            "skip_resolver"
        ):
            result.append(entry)
            continue
        reason = "no matching version was found"
        try:
            pinned = _pin(
                resolver,
                _normalize_version(entry),
                default_versions.get(name),
                environment,
            )
        except Exception as exc:  # noqa: BLE001 - not needed on this platform
            pinned = None
            reason = str(exc)
        if pinned is None:
            err.print(
                f"Could not pin {entry.name!r} for other platforms "
                f"({entry.markers}): {reason}",
                style="yellow",
                markup=False,
                emoji=False,
            )
        result.append(pinned or entry)
    return tuple(result)


def relax_skipped_constraints(
    request: ResolverRequest, *, other_platforms: bool = False
) -> ResolverRequest:
    """Constrain by the Pipfile specifier of a default package excluded here.

    A pin for another Python version may be too old for this one. A pin for
    another platform is only relaxed on demand, if it makes the lock fail:
    usually, one version can be used on all platforms.
    """
    from pipenv.resolver.backends._pipfile import pipfile_context
    from pipenv.resolver.schema import ResolvedDeps
    from pipenv.utils.dependencies import get_constraints_from_deps, translate_markers

    default_deps: ResolvedDeps | None = request.resolved_default_deps
    environment = _target_environment(request.python_marker_override)
    if default_deps is None or not any(
        _exact_version(entry.version) and _is_excluded(entry.markers, environment)
        for entry in default_deps.entries
    ):
        return request

    packages = {
        canonicalize_name(name): entry
        for name, entry in pipfile_context("packages")[0].items()
        if isinstance(entry, Mapping)
    }
    entries: list[LockedRequirement] = []
    for entry in default_deps.entries:
        name = canonicalize_name(entry.name)
        pipfile_entry = packages.get(name)
        version = _exact_version(entry.version)
        markers = (
            translate_markers(pipfile_entry).get("markers") if pipfile_entry else None
        )
        if (
            version is None
            or not _is_excluded(entry.markers, environment)
            or not _is_excluded(markers, environment)
            or not (
                other_platforms
                or not _python_clauses_hold(Marker(markers)._markers, environment)
            )
        ):
            entries.append(entry)
            continue
        specifier = "".join(
            constraint.removeprefix(name)
            for constraint in get_constraints_from_deps({name: pipfile_entry})
        )
        if not SpecifierSet(specifier).contains(version, prereleases=True):
            # Another package chose this version, so it is needed here too.
            entries.append(entry)
        elif specifier:
            entries.append(replace(entry, version=specifier))
    return replace(request, resolved_default_deps=ResolvedDeps(entries=tuple(entries)))
