Pipenv no longer leaves ``pipenv-request-*.json`` and ``pipenv-response-*.json`` files in the temporary directory after each dependency resolution.
The request files contained the credentials of the package sources, including values expanded from environment variables.
You can delete files that earlier versions left behind.
