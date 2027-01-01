Add CI coverage for pipenv under non-UTF-8 locales (``.github/workflows/locale.yaml``).
A Linux job runs under ``LC_ALL=en_US.ISO-8859-1`` with UTF-8 mode and PEP 538 coercion disabled, and a Windows job runs under the runner's legacy system code page (typically cp1252) with ``PYTHONUTF8=0``.
Both jobs assert the active encoding is not UTF-8 before exercising pipenv, run the revert-sensitive encoding-audit tests, and exercise install/lock/sync/run/uninstall/remove from a project path containing spaces (and CJK characters on Windows).
