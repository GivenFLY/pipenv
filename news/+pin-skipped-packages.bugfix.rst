Locking now pins packages that a marker excludes on the current platform, such as ``waitress = {version = "3.*", sys_platform = "== 'win32'"}`` when locking on Linux.
``Pipfile.lock`` has their exact version and hashes, and ``pylock.toml`` no longer leaves them out.
Before, the lock kept the version range of the ``Pipfile``.
Their own dependencies are still not locked.
If ``[packages]`` has a package only for another platform, another category that needs it on the current one now keeps it in the lock.
Pipenv checks the marker's platform and Python version against wheel tags before choosing a release.
When an active dependency and an inactive direct requirement can share a pin,
the lock records where either requirement applies.
An inactive default pin is reused in another category only if it has a compatible artifact.
A wheel can qualify when it requires a patch release allowed by the marker.
``pipenv upgrade <package>`` leaves the pins of other packages alone.
A partial lock preserves a transitive pin when the resolver recorded it for the same category of the ``Pipfile``.
The lock keeps this record in its metadata, which other versions of Pipenv ignore.
Adding an inactive marker or removing its parent leaves an untouched category stale until it is locked again.
If a transitive pin conflicts with an inactive direct requirement in the same category,
locking reports the conflict instead of silently dropping the direct version.
Desktop-only requirements exclude mobile, WebAssembly, and unrecognized wheel platforms.
