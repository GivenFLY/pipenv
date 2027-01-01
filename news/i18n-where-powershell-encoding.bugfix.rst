Fix PowerShell discovery via ``where powershell`` on Windows systems whose system code page is not UTF-8.
The output was decoded as UTF-8, so a non-ASCII path raised ``UnicodeDecodeError``.
The output is now decoded with the OS locale encoding, replacing undecodable bytes.
