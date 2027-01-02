``pipenv new`` and ``pipenv pylock --validate`` no longer fail with ``UnicodeEncodeError`` when their output is piped or redirected on Windows.
The name mapping is now printed as ``my-library -> my_library``, and the validation result has no check mark.
