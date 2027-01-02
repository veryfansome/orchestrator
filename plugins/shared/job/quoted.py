"""How the commands show what others wrote."""


def clean(text):
    """Words of others on one line, without control and direction characters, cut to 120."""
    text = "".join(c for c in " ".join(text.split()) if c.isprintable()).replace('"', "'")
    return text if len(text) <= 120 else text[:119] + "…"


def shown(text):
    return f'"{clean(text)}"'


def clean_reason(error):
    """An error can repeat what a server or Claude said, and holds a command that has to stay whole."""
    return "".join(c for c in " ".join(str(error).split()) if c.isprintable())
