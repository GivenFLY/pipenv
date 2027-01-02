``pipenv install`` fails if a ``.venv`` file points to a directory that has other files
in it and is not a virtual environment. ``pipenv --rm`` no longer deletes an environment
without ``pyvenv.cfg``, such as a conda environment, that a ``.venv`` file points to.
