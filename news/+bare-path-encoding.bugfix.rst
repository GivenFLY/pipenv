On Windows, ``pipenv --venv``, ``--where`` and ``--py`` no longer raise UnicodeEncodeError
when stdout is piped or redirected and the path has characters outside the ANSI code page,
such as a user name like ``Łukasz``.
Such a path is written as UTF-8.
