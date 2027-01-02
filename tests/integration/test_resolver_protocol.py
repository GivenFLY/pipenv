"""Integration test pinning the JSON wire-shape of the resolver subprocess
protocol (T_F.3 task C2).

Runs an actual ``pipenv lock`` against a tiny committed Pipfile, captures
the ``--request-file`` and ``--response-file`` tempfile contents that the
parent and subprocess produce, normalises non-deterministic fields, and
compares against committed golden JSON fixtures under
``tests/integration/fixtures/resolver_protocol/``.

Capture strategy
----------------
The parent deletes both tempfiles as soon as the resolver subprocess has
finished, because the request contains the credentials of the sources.  A
``sitecustomize.py`` on ``PYTHONPATH`` therefore copies them when that
subprocess exits.  ``TMPDIR`` points to an empty directory, so that the test
can also check that no file is left behind.

Fixture regeneration
--------------------
To regenerate the goldens after a deliberate schema change::

    PIPENV_REGEN_PROTOCOL_FIXTURES=1 \\
        pytest tests/integration/test_resolver_protocol.py -v

The test writes the captured (and normalised) JSON back to the golden
files and skips.  Review the resulting ``git diff`` on
``tests/integration/fixtures/resolver_protocol/`` before committing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

GOLDEN_DIR = Path(__file__).parent / "fixtures" / "resolver_protocol"
GOLDEN_REQUEST = GOLDEN_DIR / "request.json"
GOLDEN_RESPONSE = GOLDEN_DIR / "response.json"

REGEN_ENV_VAR = "PIPENV_REGEN_PROTOCOL_FIXTURES"


# Pipfile used by the protocol smoke.  Two pure-Python pinned packages
# exercise the representative wire-shape surface without dragging in
# transitive deps that would inflate the golden response:
#
#   * ``pytz`` — plain release with a version pin (no transitive deps)
#   * ``six``  — second plain release; pins the multi-entry ordering
#                (``specs`` keys are sorted by ``to_json_dict``)
#
# ``[dev-packages]`` is intentionally empty so we lock the ``packages``
# category alone and the golden response stays minimal and stable.
# Versions are pinned to whatever tests/pypi vendors for these two
# projects: since the index itself is a local, offline fixture (see
# pipenv_instance_file_pypi in conftest.py) rather than real pypi.org,
# the goldens cannot drift from an upstream release regardless of which
# versions are pinned here.
_PIPFILE_TEMPLATE = """\
[[source]]
url = "{index_url}"
verify_ssl = false
name = "pypi"

[packages]
pytz = "==2018.4"
six = "==1.12.0"

[dev-packages]
"""


def _normalize_request(payload: dict) -> dict:
    """Strip non-deterministic fields from a captured request.

    Mutations:

    * ``metadata.parent_pid`` is the parent pipenv process pid; varies
      run-to-run.  Replaced with a sentinel.
    * ``metadata.pipenv_version`` may be empty (uninstalled dev tree) or
      a real version string; replaced with a sentinel so the test passes
      on both a packaged install and a working-tree checkout.
    * ``sources[*].url`` points at the local, offline ``file://`` index
      (see ``pipenv_instance_file_pypi`` in conftest.py), whose path is a
      fresh ``tmp_path_factory`` directory every test session.  Replaced
      with a sentinel.
    """
    out = json.loads(json.dumps(payload))  # deep copy
    meta = out.get("metadata")
    if isinstance(meta, dict):
        if "parent_pid" in meta:
            meta["parent_pid"] = 0
        if "pipenv_version" in meta:
            meta["pipenv_version"] = "<redacted>"
        # T_F.6 added ``deadline_seconds`` to RequestMetadata; the
        # default is 1800s but a Pipfile / env-var override can change
        # it.  Strip it so the canary stays stable regardless of
        # ``PIPENV_RESOLVER_TIMEOUT_S`` or ``[pipenv]
        # resolver_timeout_seconds``.
        if "deadline_seconds" in meta:
            meta["deadline_seconds"] = "<redacted>"
    sources = out.get("sources")
    if isinstance(sources, list):
        for source in sources:
            # Only redact the dynamic file:// index path - redacting
            # every source unconditionally would make this golden test
            # pass even if the resolver emitted a wrong/different
            # source (e.g. real pypi.org instead of the offline index),
            # losing the source-transport assertion this test exists
            # to make.
            if (
                isinstance(source, dict)
                and isinstance(source.get("url"), str)
                and source["url"].startswith("file://")
            ):
                source["url"] = "<redacted file:// index path>"
    return out


def _normalize_response(payload: dict) -> dict:
    """Strip non-deterministic fields from a captured response.

    Mutations:

    * On a ``success`` result the resolver emits ``locked`` entries in
      pip's own resolution order, which is *not* deterministic
      run-to-run (it depends on the order packages were fetched / the
      resolver's internal queue).  Sort by name so the golden is stable.
    * ``ResolverResponse`` carries no parent_pid or timestamp fields, so
      no other normalisation is required today.  Future schema
      additions that introduce non-determinism (a trace id, a timing
      block) should add their normalisation rules here.
    """
    out = json.loads(json.dumps(payload))  # deep copy
    result = out.get("result")
    if isinstance(result, dict) and result.get("kind") == "success":
        locked = result.get("locked")
        if isinstance(locked, list):
            result["locked"] = sorted(locked, key=lambda entry: entry.get("name", ""))
    # T_F.7 populates ``diagnostics.resolver_log`` with captured
    # records that include ephemeral paths (``/tmp/pytest-of-X/...``)
    # and timing-dependent INFO lines.  ``diagnostics.elapsed_seconds``
    # likewise varies run-to-run.  Strip the whole diagnostics block —
    # it's a side channel, not the wire-shape canary; per-field shape
    # is pinned by the schema dataclass tests in
    # ``tests/unit/test_resolver_diagnostics.py``.
    if "diagnostics" in out:
        out["diagnostics"] = "<redacted>"
    return out


# Runs in every Python process of the lock; only the resolver subprocess has
# these arguments.
_CAPTURE_SITECUSTOMIZE = """\
import atexit, shutil, sys

def _capture():
    for name in ("request", "response"):
        if f"--{{name}}-file" in sys.argv:
            path = sys.argv[sys.argv.index(f"--{{name}}-file") + 1]
            shutil.copyfile(path, {capture_dir!r} + f"/{{name}}.json")

atexit.register(_capture)
"""


@pytest.mark.lock
def test_resolver_protocol_lock_smoke(pipenv_instance_file_pypi, tmp_path, monkeypatch):
    """Lock a small Pipfile and compare the captured request/response
    JSON against the committed goldens (or regenerate them under
    ``PIPENV_REGEN_PROTOCOL_FIXTURES=1``).
    """
    capture_dir = tmp_path / "resolver_protocol_capture"
    capture_dir.mkdir()
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "sitecustomize.py").write_text(
        _CAPTURE_SITECUSTOMIZE.format(capture_dir=str(capture_dir)), encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(site_dir), prepend=os.pathsep)
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    # ``tempfile`` honours ``TMPDIR`` (POSIX) / ``TEMP`` / ``TMP``
    # (Windows).  Setting all three covers both worlds via env
    # inheritance through ``subprocess.run``.
    monkeypatch.setenv("TMPDIR", str(temp_dir))
    monkeypatch.setenv("TEMP", str(temp_dir))
    monkeypatch.setenv("TMP", str(temp_dir))

    with pipenv_instance_file_pypi() as p:
        p.pipfile_path.write_text(_PIPFILE_TEMPLATE.format(index_url=p.index_url))
        c = p.pipenv("lock --backend pip")
        assert c.returncode == 0, (
            f"pipenv lock failed: stdout={c.stdout!r} stderr={c.stderr!r}"
        )

    assert not list(temp_dir.glob("pipenv-re*.json"))
    request_path = capture_dir / "request.json"
    response_path = capture_dir / "response.json"

    actual_request = _normalize_request(json.loads(request_path.read_text()))
    actual_response = _normalize_response(json.loads(response_path.read_text()))

    if os.environ.get(REGEN_ENV_VAR):
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        GOLDEN_REQUEST.write_text(
            json.dumps(actual_request, indent=2, sort_keys=True) + "\n"
        )
        GOLDEN_RESPONSE.write_text(
            json.dumps(actual_response, indent=2, sort_keys=True) + "\n"
        )
        pytest.skip(
            f"Fixtures regenerated under {GOLDEN_DIR}; rerun without "
            f"{REGEN_ENV_VAR} set to assert against them."
        )

    expected_request = json.loads(GOLDEN_REQUEST.read_text())
    expected_response = json.loads(GOLDEN_RESPONSE.read_text())

    assert actual_request == expected_request, (
        "Resolver request JSON drift.  If this is an intentional schema "
        "change, regenerate the golden via "
        f"{REGEN_ENV_VAR}=1 pytest {Path(__file__).name} and review the "
        "diff before committing."
    )
    assert actual_response == expected_response, (
        "Resolver response JSON drift.  If this is an intentional schema "
        "change, regenerate the golden via "
        f"{REGEN_ENV_VAR}=1 pytest {Path(__file__).name} and review the "
        "diff before committing."
    )
