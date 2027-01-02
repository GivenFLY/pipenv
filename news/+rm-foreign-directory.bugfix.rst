Don't delete a directory that is not a virtual environment when ``pipenv --rm`` follows
a ``.venv`` file, or a directory that contains the project. Don't create a virtual
environment in such a directory if it has other files in it.
