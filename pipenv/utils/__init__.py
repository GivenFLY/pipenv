import logging

from pipenv.patched.pip._vendor.rich.console import Console
from pipenv.patched.pip._vendor.rich.prompt import Confirm  # noqa

logging.basicConfig(level=logging.INFO)


class PipenvConsole(Console):
    """A console that escapes what its stream cannot encode.

    Python does this for stderr only; on stdout, a check mark or a path outside
    the locale encoding would raise UnicodeEncodeError and abort the command.
    """

    def _write_buffer(self):
        # Both the ANSI and the legacy Windows renderer read this buffer.
        if self._buffer_index == 0:
            self._buffer[:] = [
                segment._replace(text=self._escape(segment.text))
                for segment in self._buffer
            ]
        super()._write_buffer()

    def _escape(self, text):
        encoding = self.encoding
        try:
            text.encode(encoding, getattr(self.file, "errors", None) or "strict")
        except UnicodeEncodeError:
            return text.encode(encoding, "backslashreplace").decode(encoding)
        return text


console = PipenvConsole(highlight=False)
err = PipenvConsole(stderr=True)
