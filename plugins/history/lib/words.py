"""How the commands and the hook say things."""
import time


def day(moment):
    """Such as "Jan 9", with the year when it isn't this one."""
    then = time.localtime(moment)
    year = "" if then.tm_year == time.localtime().tm_year else f" {then.tm_year}"
    return f"{time.strftime('%b', then)} {then.tm_mday}{year}"


def clock(moment):
    return f"{day(moment)}, {time.strftime('%H:%M', time.localtime(moment))}"


def counted(number, thing):
    return f"{number:,} {thing}{'' if number == 1 else 's'}"


def listed(words):
    """Such as "a, b and c"."""
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def indented(title, lines):
    return "\n  ".join([title, *lines])
