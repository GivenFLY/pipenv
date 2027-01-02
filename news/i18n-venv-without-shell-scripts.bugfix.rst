Pipenv now finds the virtualenv of a project with a non-ASCII path when the filesystem encoding is not UTF-8.
virtualenv creates no shell activation scripts there, which Pipenv took for a missing virtualenv (``RuntimeError: location not created nor specified``).
``pipenv activate`` and ``pipenv shell`` explain that such a virtualenv has no activation scripts; ``pipenv run`` and ``pipenv shell --fancy`` work.
