Locking now pins packages that a marker excludes on the current platform, such as ``waitress = {version = "3.*", sys_platform = "== 'win32'"}`` when locking on Linux.
``Pipfile.lock`` has their exact version and hashes, and ``pylock.toml`` no longer leaves them out.
Before, the lock kept the version range of the ``Pipfile``.
Their own dependencies are still not locked.
If ``[packages]`` has a package only for another platform, another category that needs it on the current one now keeps it in the lock.
Such a pin is a version with a file for the platform of the marker, and ``pipenv upgrade <package>`` leaves the pins of other packages alone.
