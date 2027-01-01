Fix detection of Python installations via the ``py`` launcher on Windows systems whose system code page is not UTF-8.
The launcher's output was decoded as UTF-8, so a non-ASCII path raised ``UnicodeDecodeError`` and the launcher was silently ignored.
The output is now decoded with the OS locale encoding, replacing undecodable bytes.
