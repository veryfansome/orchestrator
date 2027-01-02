"""Files from this Mac, for an email that waits. They're read once, when the user has them put into it, so what goes out
later is what was read then."""
import contextlib
import os
import stat
import unicodedata
import urllib.parse

import formatted
from message import in_line
from store import Trouble
from words import size

LONGEST = 900  # characters of a name as a header line has it, where "é" takes six. Such a line can have 998


def read(names, most):
    """([where a file is, as the user is shown it], [a file as a part of an email]), each once and in this order.
    Raises Trouble for what can't go along, and before they're read when they have more than `most` bytes."""
    paths = [*dict.fromkeys(os.path.realpath(meant(os.path.expanduser(name))) for name in names)]
    found = [(path, in_home(path)) for path in paths]
    total = sum(check(path, said) for path, said in found)
    if total > most:
        raise Trouble(f"{' and '.join(said for _, said in found)} would be {size(total)}, and your mail server takes "
                      f"emails of {size(most)}, in which files take a third more. A link can go out instead")
    return [said for _, said in found], [part(path, said) for path, said in found]


def meant(path):
    """A path, also when its name was typed as it's shown: that of a screenshot has a space of another kind in front of
    "PM", which looks like any other."""
    if os.path.lexists(path):
        return path
    folder, name = os.path.split(path)
    with contextlib.suppress(OSError):
        alike = [one for one in os.listdir(folder or ".") if plain(one) == plain(name)]
        if len(alike) == 1:
            return os.path.join(folder, *alike)
    return path


def plain(words):
    """A name or a path on one line, with one character for a letter and its accent, which the Mac can keep as two."""
    return in_line(unicodedata.normalize("NFC", words))


def in_home(path):
    """A path as the user is shown it. It's where the file is, whatever link led there."""
    home = os.path.realpath(os.path.expanduser("~"))
    return plain("~" + path[len(home):] if path.startswith(home + os.sep) else path)


def check(path, said):
    """The size of a file that can go along."""
    try:
        found = os.stat(path)
    except OSError as e:
        raise Trouble(f"{said} can't be read: {e.strerror}") from None
    if stat.S_ISDIR(found.st_mode):
        raise Trouble(f"{said} is a folder. Compress it in the Finder, and attach the .zip")
    if not stat.S_ISREG(found.st_mode):
        raise Trouble(f"{said} isn't a file")
    if not found.st_size:
        raise Trouble(f"{said} is empty")
    if len(urllib.parse.quote(plain(os.path.basename(path)))) > LONGEST:
        raise Trouble(f"The name of {said} is too long for an email. Give it a shorter one")
    return found.st_size


def part(path, said):
    try:
        with open(path, "rb") as f:
            return formatted.file_part(plain(os.path.basename(path)), f.read())
    except OSError as e:
        raise Trouble(f"{said} can't be read: {e.strerror}") from None
