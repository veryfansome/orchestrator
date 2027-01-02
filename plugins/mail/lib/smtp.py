"""Hand an email to a mail server, in steps, so that it's known at which moment something failed. This is the one module
that knows SMTP. What it raises as Trouble says that nobody got the email."""
import base64
import contextlib
import math
import re
import smtplib
import ssl

import imap
import store
from store import Trouble
from words import clean_reason

# By the host for IMAP. Another one can't be guessed, since it could be someone else's.
SERVERS = {"imap.mail.me.com": "smtp.mail.me.com:587", "imap.gmail.com": "smtp.gmail.com:587"}
# How large an email these take, in bytes, as they said when they were asked.
LARGEST = {"imap.mail.me.com": 28_319_744, "imap.gmail.com": 35_882_577}
PIECE = 64 * 1024  # bytes that are sent at a time, each with the whole time limit


class Final(Trouble):
    """The server refused this email, and would do so again."""


def server(account):
    """(host, port) of the server that takes mail from an account."""
    found = account.get("smtp") or SERVERS.get(account["host"].partition(":")[0].lower())
    if not found:
        raise Trouble(f"it isn't known which server sends mail for {account['name']}. Your provider's help names it. "
                      f'Add "smtp": "<server>:587" to that account in {store.path("config.json")}')
    host, _, port = found.partition(":")
    return host, port or "587"


def largest(account):
    """How many bytes an email from an account can have, as far as that's known. Any other server says so when it gets
    one that is too large."""
    return LARGEST.get(account["host"].partition(":")[0].lower(), math.inf)


@contextlib.contextmanager
def connect(account):
    """Sign in to the server that takes an account's mail. The password goes over TLS with a verified certificate."""
    (host, port), user, password = server(account), account["address"], store.password(account["address"])
    with in_words(host):
        # Without a name, Python would give the server that of this Mac.
        connection = smtplib.SMTP(host, int(port), local_hostname="[127.0.0.1]", timeout=store.seconds("SMTP", 10))
    try:
        with in_words(host):
            connection.starttls(context=imap.verified())
            try:
                connection.login(user, password)
            except smtplib.SMTPAuthenticationError as e:
                # Without the password, in case the server repeats the line it didn't like, which has it in base64.
                why = said(e.smtp_error)
                for secret in (password, in_base64(f"\0{user}\0{password}"), in_base64(password)):
                    why = why.replace(secret, "...")
                raise Trouble(f"{host} refused the password ({why})") from None
        yield connection
        with contextlib.suppress(OSError):
            connection.putcmd("QUIT")  # without waiting for an answer, which changes nothing any more
    finally:
        connection.close()


def in_base64(text):
    return base64.b64encode(text.encode()).decode()


@contextlib.contextmanager
def in_words(host):
    try:
        yield
    except ssl.SSLCertVerificationError as e:
        raise Trouble(f"the certificate of {host} can't be verified ({e.verify_message})") from None
    except smtplib.SMTPResponseException as e:
        raise Trouble(f"{host} answered with an error ({e.smtp_code} {said(e.smtp_error)})") from None
    except (smtplib.SMTPNotSupportedError, ValueError) as e:  # no STARTTLS, or a port that isn't a number
        raise Trouble(f"{host} can't be used ({clean_reason(e)})") from None
    except OSError as e:  # the others of smtplib among them
        raise Trouble(f"no connection to {host} ({clean_reason(e)})") from None


def said(answer):
    return clean_reason(answer.decode("utf-8", "replace") if isinstance(answer, bytes) else answer)


def begin(connection, host, sender, recipients, data):
    """Send all of an email but its end, without which a server drops it. At the first recipient that is refused it
    stops, so that nobody gets it."""
    def ask(what, command, *args, good=(250, 251)):
        code, answer = command(*args)
        if code not in good:
            raise (Final if code >= 500 else Trouble)(f"{host} refused {what} ({code} {said(answer)})")
    with in_words(host):
        more = [f"SIZE={len(data)}"] if connection.has_extn("size") else []
        if not data.isascii():  # a mail app can write it so. What is written here is ASCII
            if not connection.has_extn("8bitmime"):
                raise Final(f"{host} takes only emails in ASCII, and this one has other characters")
            more.append("BODY=8BITMIME")
        ask("the email", connection.docmd, "MAIL", " ".join([f"FROM:<{sender}>", *more]))
        for address in recipients:  # not by `rcpt`, which reads the address once more in its own way
            ask(address, connection.docmd, "RCPT", f"TO:<{address}>")
        ask("the email", connection.docmd, "DATA", good=(354,))
        data = re.sub(rb"(?m)^\.", b"..", data)  # a line with a dot alone would be the end
        for start in range(0, len(data), PIECE):
            connection.send(data[start:start + PIECE])


def end(connection, host):
    """Send the end of an email, and wait for the word of the server. When that doesn't come, nobody knows whether the
    email went, and this gives the reason. Otherwise it's ""."""
    try:
        connection.sock.settimeout(store.seconds("ANSWER", 300))
        connection.send(b".\r\n")
        code, answer = connection.getreply()
    except OSError as e:
        return f"{host} gave no answer at the end of the email ({clean_reason(e)})"
    if 400 <= code < 600:
        raise (Final if code >= 500 else Trouble)(f"{host} refused the email ({code} {said(answer)})")
    return "" if 200 <= code < 300 else f"{host} gave an answer that can't be read ({code} {said(answer)})"
