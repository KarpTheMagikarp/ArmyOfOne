"""
sets up file logging so a crash or unexpected error leaves something
behind to actually look at, instead of just whatever scrolled past in
a terminal window that's already closed by the time someone reports a
problem. rotates at 1mb with 2 backups kept, so this never grows
unbounded across however many times someone runs the tool.
"""

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "ffxiii_trilogy_patcher"

# the README asks people to attach this file to a public issue, so the bits
# that are theirs come out on the way in: an nxm link's download key, expiry
# and Nexus user id, any signed url's token, and the Windows user folder
SECRET_PARAMS = re.compile(r"([?&](?:key|expires|user_id|md5|token|apikey)=)[^&\s\"']+", re.I)


class Scrubbed(logging.Formatter):
    def __init__(self, fmt, home: str | None = None):
        super().__init__(fmt)
        home = home if home is not None else os.path.expanduser("~")
        # every way a path ends up in a log line: str(), as_posix(), and inside a repr()'d list or dict
        spellings = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")} if len(home) > 3 else set()
        # only a whole folder name, so C:\Users\Cody doesn't eat the front of C:\Users\CodyLe
        either = "|".join(re.escape(h) for h in sorted(spellings, key=len, reverse=True))
        self._home = re.compile(f"(?:{either})(?=[\\\\/\"'\\s]|$)", re.I) if spellings else None

    def format(self, record):
        text = SECRET_PARAMS.sub(r"\1...", super().format(record))
        return self._home.sub("%USERPROFILE%", text) if self._home else text


def setup_logging(log_path: Path, level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)

    # guard against double setup adding duplicate handlers if this ever
    # gets called more than once in the same process
    if logger.handlers:
        return logger

    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # backslashreplace because windows filenames can contain unpaired
        # surrogates, which utf-8 cannot encode. without it the exception
        # fires inside emit(), and a logging call that can throw is a logging
        # call every caller has to wrap.
        handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8", errors="backslashreplace")
    except OSError:
        # a locked or redirected LOCALAPPDATA is not worth refusing to start
        # over. the app keeps working, it just has nothing to write down.
        logger.addHandler(logging.NullHandler())
        return logger

    handler.setFormatter(Scrubbed("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger


def get_logger() -> logging.Logger:
    """
    gets the logger without setting it up, for modules that want to
    log but shouldn't be the ones deciding where the log file lives.
    if setup_logging() was never called, this just has no handlers and
    silently does nothing, which is fine for tests and for any code
    path that runs before logging is configured.
    """
    return logging.getLogger(LOGGER_NAME)
