Commands no longer stop with ``UnicodeEncodeError`` when stdout cannot encode a status message, for example in a Latin-1 locale or when output is piped on Windows.
Such characters are escaped (``\u6570``), as Python already does on stderr.
The check marks and the default spinner are replaced by plain text when the terminal cannot show them.
