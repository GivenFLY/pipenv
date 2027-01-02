Locking now pins packages that a marker excludes on the current platform, such as ``waitress = {version = "3.*", sys_platform = "== 'win32'"}`` when locking on Linux.
``Pipfile.lock`` has their exact version and hashes, and ``pylock.toml`` no longer leaves them out.
Before, the lock kept the version range of the ``Pipfile``.
Their own dependencies are still not locked.
If ``[packages]`` has a package only for another platform, another category that needs it on the current one now keeps it in the lock.
Pipenv checks the marker's platform and Python version against wheel tags before choosing a release.
A package required by an active dependency keeps that dependency's markers.
``pipenv upgrade <package>`` leaves the pins of other packages alone.
A partial lock keeps the version of such a package, and no longer reports the lock as out of date because of it.
