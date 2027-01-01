Fix the encoding passed to ``icacls.exe`` when granting write access on Windows.
``locale.getpreferredencoding()`` returns UTF-8 under UTF-8 mode (PEP 686), which misdecodes the OEM/ANSI code page output of ``icacls``.
The OS locale encoding (``locale.getencoding()``) is now used instead.
