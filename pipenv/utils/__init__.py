import logging

from pipenv.patched.pip._vendor.rich.console import Console
from pipenv.patched.pip._vendor.rich.prompt import Confirm  # noqa

logging.basicConfig(level=logging.INFO)


class PipenvConsole(Console):
    """A console that escapes what its stream cannot encode.

    Python does this for stderr only; on stdout, a check mark or a path outside
    the locale encoding would raise UnicodeEncodeError and abort the command.
    """

    def _render_buffer(self, buffer):
        text = super()._render_buffer(buffer)
        encoding = self.encoding
        try:
            text.encode(encoding, getattr(self.file, "errors", None) or "strict")
        except UnicodeEncodeError:
            return text.encode(encoding, "backslashreplace").decode(encoding)
        return text


console = PipenvConsole(highlight=False)
err = PipenvConsole(stderr=True)
