When adding a package by path or URL, take its name from the project's files only when they state it for certain.
Pipenv could read a wrong name from a ``setup.py`` with several assignments or ``setup()`` calls,
from a ``setup.cfg`` that ``setup.py`` overrides, or from an outdated ``.egg-info`` (#7248).
