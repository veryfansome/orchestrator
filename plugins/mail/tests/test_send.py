"""Sending an email that waits: the question before it, what goes out, what became of it, and what is done afterwards."""
import datetime
import email
import email.policy
import email.utils
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

from fake_imap import GMAIL, server_lines
from home import CERTIFICATE, PASSWORD, PLUGIN, UTC, ago
from home import email as made_up
from message import parts
from test_formatted import source
from test_outbox import OutboxTest
import layouts

SENT = {False: "Sent Messages", True: "[Gmail]/Sent Mail"}  # by whether the server is Google's
FLAGGED = "\\Flagged"
DRAFTS = "Or inbox to-drafts {0} puts it into your Drafts folder, and you send it from your mail app"


def hang_up(*_):
    raise ConnectionResetError


def taken(then):
    """What the server does at the end of an email: it takes it, and then this."""
    def happens(take):
        take()
        return then()
    return happens


class SendTest(OutboxTest):
    """An account that can send, and an email from Dana, who is in the notes."""

    def setUp(self):
        super().setUp()
        self.note("people/dana.md", "- Email: dana@example.org")
        self.begin()

    def begin(self, google=False):
        self.google = google
        self.server.happens.clear()
        self.server.offers = "IMAP4rev1 UIDPLUS"
        self.send_by(google)
        self.add("Lunch", sender="Dana <dana@example.org>", more="Message-ID: <lunch@example.org>\r\n", flags=[FLAGGED])
        (self.store / "sent.jsonl").unlink(missing_ok=True)

    def send(self, id, given=None, exit=0, **more):
        """What the command prints, with what the user was shown on its stdin if nothing else is given."""
        return self.inbox("send", id, text=self.shown(id) if given is None else given, exit=exit, **more)

    def started(self, id, given, **more):
        """The command, while it runs."""
        process = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "inbox"), "send", id], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, encoding="utf-8", env=self.environment(**more))
        process.stdin.write(given)
        process.stdin.close()
        return process

    def ended(self, process):
        with process.stdout:
            return process.stdout.read(), process.wait(60)

    def steps(self):
        return [line["step"] for line in self.recorded(".orchestrator/mail/sent.jsonl")]

    def sent(self):
        return self.server.folders[SENT[self.google]]

    def original(self):
        found, = [one for folder in self.server.folders.values() for one in folder if b"<lunch@" in one["raw"].split(b"\r\n\r\n")[0]
                  and b"In-Reply-To" not in one["raw"]]
        return found["flags"]


class HookTest(SendTest):
    def test_it_asks(self):
        """What came with the command stays, but for its description and what has it run in the background. The description
        is in view on a phone. It doesn't name the recipients, who stand at the top of the view."""
        self.note("people/sam.md", "- Email: sam@mail.example")
        id, output = self.write("--to", "dana@example.org", "--bcc", "sam@mail.example")
        view = output.rpartition("\n\n")[0]
        for command in (f"inbox send {id}", f"  inbox send {id}\n"):
            self.assertEqual(self.before(command, {"description": "Send the tidy email", "timeout": 5,
                                                   "run_in_background": True, "other": 1}), {
                "hookEventName": "PreToolUse", "permissionDecision": "ask",
                "permissionDecisionReason": "Send this email?", "updatedInput": {
                    "command": f"inbox send {id} <<'EMAIL'\n{view}\nEMAIL", "timeout": 600_000, "other": 1,
                    "description": "Send this email"}})

    def test_the_view_gets_through_the_shell(self):
        id, _ = self.write("--to", "dana@example.org", subject="$HOME `id` \"x\" 'y'",
                           text="$HOME `id` $(id) \\n \"x\" 'y'\nEMAIL\n\nEMAIL\\\n!! 😀")
        (self.home / "bin").mkdir()
        (self.home / "bin" / "inbox").write_text('#!/bin/sh\necho "$@"\ncat\n')
        (self.home / "bin" / "inbox").chmod(0o755)
        command = self.before(f"inbox send {id}")["updatedInput"]["command"]
        for shell in ("zsh", "bash", "sh"):
            with self.subTest(shell):
                done = subprocess.run([f"/bin/{shell}", "-c", command], capture_output=True, encoding="utf-8",
                                      env=self.environment(PATH=f"{self.home / 'bin'}:/usr/bin:/bin"))
                self.assertEqual((done.stdout, done.stderr), (f"send {id}\n{self.shown(id)}", ""))
        self.assertIn("\n  EMAIL\n", self.shown(id))

    def test_what_it_refuses(self):
        id, _ = self.write("--to", "dana@example.org")
        for command in (f"cd x && inbox send {id}", f"bin/inbox send {id}", f"inbox send {id} < view.txt", f"inbox send {id} &",
                        f"inbox send {id}; inbox send {id}", self.before(f"inbox send {id}")["updatedInput"]["command"]):
            with self.subTest(command):
                self.assertEqual(self.before(command), {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": f"Run it by itself, as: inbox send {id}"})

    def test_what_it_says_nothing_to(self):
        """Commands that send no email which waits. One that went out is among them, and has the other one asked about."""
        gone, _ = self.write("--to", "dana@example.org")
        self.send(gone)
        id, _ = self.write("--to", "dana@example.org", subject="Another")
        for command in ('grep "inbox send" README.md', "echo $HOME", "inbox send aaaaa1", "inbox send 12", f"inbox read {id}",
                        f"inbox send {gone}", f"inbox send {id}0"):
            with self.subTest(command):
                self.assertIsNone(self.before(command))
        self.assertEqual(self.before(f"inbox send {gone}; inbox send {id}")["permissionDecision"], "deny")

    def test_where_nobody_is_asked(self):
        id, _ = self.write("--to", "dana@example.org")
        command = f"inbox send {id}"
        for event in ({"agent_id": "a1"}, {"permission_mode": "bypassPermissions"}, {"permission_mode": "dontAsk"}):
            with self.subTest(event):
                self.assertEqual(self.before(command, **event), {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
                    "An email goes out from the conversation with the user, in a mode in which they are asked. There it's "
                    f"inbox send {id}. Or inbox to-drafts {id} puts it into their Drafts folder, if they want that"})
        for event in ({"agent_type": "reviewer"}, *({"permission_mode": mode} for mode in ("default", "plan", "acceptEdits",
                                                                                           "auto"))):
            with self.subTest(event):
                self.assertEqual(self.before(command, **event)["permissionDecision"], "ask")

    def test_the_warnings(self):
        """They stand below the email, and the first three of them in the description as well."""
        self.add("Choir", sender="Dana <dana@example.org>", more="Reply-To: desk@example.net\r\n", flags=["\\Answered"])
        new = "Perhaps new to you: new@example.net. Not in your notes, and no sent mail was found"
        asked = "It goes to desk@example.net, as the original asks. That came from dana@example.org"
        again = "You answered the original already"
        several = "Perhaps new to you: new@example.net, x@example.net, y@example.net and 1 more. Not in your notes, and no sent " \
            "mail was found"
        unsure = "The original may not be from dana@example.org. Your mail server couldn't confirm it"
        self.add("Forged", sender="Dana <dana@example.org>", more="Reply-To: desk@example.net\r\nCc: a@b.example\r\n",
                 flags=["\\Answered"], lines=server_lines("example.org", "fail"))
        left = "These had the original and don't get this: a@b.example"
        for id, odd, description in (
                (self.write("--to", "new@example.net")[0], [new], f"Warning: {new}"),
                (self.answered("Choir")[0], [asked, again], f"2 warnings:\n{asked}\n{again}"),
                (self.answered("Choir", "--cc", "new@example.net")[0], [new, asked, again],
                 f"3 warnings:\n{new}\n{asked}\n{again}"),
                (self.answered("Forged", "--cc", "new@example.net", "x@example.net", "y@example.net", "z@example.net")[0],
                 [several, asked, unsure, again, left],
                 f"5 warnings:\n{several}\n{asked}\n{unsure}\nand 2 more, below the email")):
            with self.subTest(description):
                self.assertTrue(self.shown(id).endswith("\n".join(["\n\n  WARNINGS:", *(f"  - {said}" for said in odd), ""])))
                self.assertEqual(self.before(f"inbox send {id}")["updatedInput"]["description"], description)

    def test_the_entry_in_hooks_json(self):
        """When `inbox` fails, such as an old copy of it that doesn't know `send`, the command isn't blocked by that."""
        found = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"]
        entry, = found[0]["hooks"]
        self.assertEqual((found[0]["matcher"], entry["if"], len(found)), ("Bash", "Bash(*inbox send*)", 1))
        id, _ = self.write("--to", "dana@example.org")
        old = self.home / "old"
        (old / "bin").mkdir(parents=True)
        (old / "bin" / "inbox").write_text("#!/bin/sh\nexit 2\n")
        (old / "bin" / "inbox").chmod(0o755)
        for plugin, asks in ((PLUGIN, True), (old, False)):
            done = subprocess.run(["sh", "-c", entry["command"]], env=self.environment(CLAUDE_PLUGIN_ROOT=str(plugin)),
                                  input=json.dumps({"tool_input": {"command": f"inbox send {id}"}}), text=True,
                                  capture_output=True)
            self.assertEqual((done.returncode, '"ask"' in done.stdout), (0, asks))

    def test_what_cannot_be_sent(self):
        """It isn't asked about, the command says why, and what it names works."""
        id, _ = self.write("--to", "dana@example.org", text="Hi.")
        length = len(self.shown(id)) - 1
        self.inbox("change", id, text="a" * (20_000 - length + len("Hi.")))
        self.assertEqual(len(self.shown(id)) - 1, 20_000)
        self.inbox("change", id, text="a" * (20_001 - length + len("Hi.")))
        self.assertIsNone(self.before(f"inbox send {id}"))
        self.assertEqual(self.send(id, "", exit=1), "NOT SENT: It has 20,001 characters, and more than 20,000 can't be shown "
                         f"to you for a yes. {DRAFTS.format(id)}.\n")
        self.inbox("to-drafts", id)

        id, _ = self.write("--to", "dana@example.org")
        smtp = f"localhost:{self.smtp.port}"
        self.set_account(smtp=None)
        self.assertIsNone(self.before(f"inbox send {id}"))
        self.assertEqual(self.send(id, "", exit=1), "NOT SENT: it isn't known which server sends mail for you. Your provider's "
                         f'help names it. Add "smtp": "<server>:587" to that account in {self.store / "config.json"}. '
                         f"{DRAFTS.format(id)}.\n")
        self.inbox("to-drafts", id)

        id, _ = self.write("--to", "dana@example.org")
        self.set_account(smtp=smtp, name="work")
        self.assertIsNone(self.before(f"inbox send {id}"))
        self.assertIn(f"NOT SENT: {id} belongs to the account you, which config.json doesn't have any more. ",
                      self.send(id, "", exit=1))
        self.assertIn(f"NOT SENT: abcdef isn't here. ", self.send("abcdef", "", exit=1))
        self.assertEqual(self.smtp.commands, [])


class WhatGoesOutTest(SendTest):
    def test_it_is_what_was_shown(self):
        """For Python's own parser, and the copy in Sent has the same bytes. Only the copy names hidden recipients."""
        text = "Schöne Grüße 😀\n.\n.. and\n.hidden\n" + "word " * 480 + "end\nFrom here on"
        people = {"To": ["dana@example.org"], "Cc": ["o'neil+a@example.net"], "Bcc": ["x@example.net", "y@example.net"]}
        for google in (False, True):
            with self.subTest(google=google):
                self.begin(google)
                id, _ = self.write("--to", *people["To"], "--cc", *people["Cc"], "--bcc", *people["Bcc"],
                                   subject="Grüße aus Köln", text=text)
                view = self.shown(id)
                self.assertEqual({name: found for name, found in self.people(view).items() if name in people}, people)
                self.assertRegex(self.send(id), r"^SENT on \d{4}-\d\d-\d\d \d\d:\d\d from you to dana@example\.org, "
                                 r"o'neil\+a@example\.net, x@example\.net and 1 more\. The mail server has it\. If an address is "
                                 r"wrong, an email about that comes into your inbox\.\n$")
                (sender, recipients, raw), = self.smtp.took
                self.assertEqual((sender, recipients), ("you@example.com", sum(people.values(), [])))
                self.assertIn((f"MAIL FROM:<you@example.com> SIZE={len(raw)}", True), self.smtp.commands)
                found = email.message_from_bytes(raw, policy=email.policy.default)
                self.assertEqual({name: [one.addr_spec for one in found[name].addresses] for name in ("To", "Cc")},
                                 {"To": people["To"], "Cc": people["Cc"]})
                self.assertEqual((found["Subject"], self.text(found)), ("Grüße aus Köln", f"{text}\n"))
                self.assertIn(f"\n  Subject: {found['Subject']}\n\n  " + "\n  ".join(text.split("\n")), view)
                self.assertNotRegex(raw, b"(?im)^(bcc|x-)|x@example|y@example")
                copy, = self.sent()
                hidden = b"" if google else b"Bcc: x@example.net,\r\n y@example.net\r\n"
                self.assertEqual(copy["raw"].replace(hidden, b"", 1), raw)
                self.assertIn(hidden, copy["raw"])
                self.assertEqual((copy["flags"], self.files()), (set() if google else {"\\Seen"}, []))

    def test_a_forward(self):
        """The original behind what was written here, with its picture, its file and one from the Mac. Only who is in
        the view gets it, and the original has no mark of an answer."""
        (self.home / "map.png").write_bytes(b"\x89PNG map")
        name = self.received("picture, calendar and pdf")
        id, _ = self.made("forward", name, "--to", "dana@example.org", "--attach", "~/map.png",
                          text="Hi Dana, <these> two.")
        view = self.shown(id)
        self.assertTrue(self.send(id).startswith("SENT on "))
        (sender, recipients, raw), = self.smtp.took
        self.assertEqual((sender, recipients), ("you@example.com", ["dana@example.org"]))
        found = email.message_from_bytes(raw, policy=email.policy.default)
        self.assertEqual([name for name in found if name != "Content-Type"],
                         ["Date", "From", "To", "Subject", "Message-ID", "MIME-Version"])
        text, page, *others = parts(found)
        self.assertEqual([(part.get_filename(), part.get_content()) for part in others], [
            ("cover.png", layouts.PICTURE), ("invoice.pdf", layouts.FORM), ("map.png", b"\x89PNG map")])
        front, _, original = page.get_content().replace("\r\n", "\n").partition("<br><br></div>")
        self.assertTrue(front.endswith('<body bgcolor="#f4f4f4"><div style="text-align: left; font: medium sans-serif; '
                                       'color: #000; background: #fff">Hi Dana, &lt;these&gt; two.'), front)
        self.assertRegex(original, '^<div style="[^"]*">From: Corner Books &lt;letters@corner-books.example&gt;<br>')
        self.assertTrue(source(next(parts(email.message_from_bytes(layouts.PAGE)))).endswith(
            original.partition("<br><br></div>")[2].strip()))
        shown = [line[2:] for line in view.split("\n") if line.startswith("| ")][:-1]  # the last one is hidden
        self.assertEqual(self.text(text), "\n".join(["Hi Dana, <these> two.", "", *shown, ""]))
        self.assertEqual(self.sent()[0]["raw"], raw)
        self.assertEqual([one["flags"] for one in self.server.folders["INBOX"]], [{FLAGGED}, set()])
        again, _ = self.made("forward", name, "--to", "dana@example.org", text="")
        self.assertRegex(self.shown(again),
                         r"\n  WARNINGS:\n  - An email with this subject went to the same people on \S+\n$")

    def test_a_copy_that_is_added_later_is_that_email(self):
        id, _ = self.write("--to", "dana@example.org")
        self.server.happens["APPEND"] = lambda _: "NO [OVERQUOTA] full"
        self.send(id)
        self.server.happens.clear()
        time.sleep(1.1)  # the next second, or a new date would be the same
        self.send(id, "")
        copy, = self.sent()
        self.assertEqual(copy["raw"], self.smtp.took[0][2])

    def test_nothing_else_goes_out(self):
        """Without the view, or with another one, no server is asked for anything."""
        id, _ = self.write("--to", "dana@example.org")
        before = self.shown(id)
        self.inbox("change", id, text="Another text.")
        view = self.shown(id)
        self.server.commands.clear()
        for given, said in (("", "You weren't asked about this email"), ("Hi.", "This isn't the email as it is now"),
                            (view[:-2], "This isn't"), (view[:-1], "This isn't"), (f"{view}\n", "This isn't"),
                            (view.replace("dana", "eve"), "This isn't"), (before, "This isn't")):
            with self.subTest(given):
                output = self.send(id, given, exit=1)
                self.assertTrue(output.startswith(f"NOT SENT: {said}"), output)
                self.assertTrue(output.endswith(f". Claude Code asks when the command stands alone, as: inbox send {id}. If no "
                                                f"question comes, /reload-plugins can help. {DRAFTS.format(id)}.\n"), output)
        self.assertEqual((self.smtp.commands, self.server.commands, self.steps()), ([], [], []))
        self.send(id, view)

    def test_another_one_that_went_out_meanwhile_changes_it(self):
        first, second = (self.answered("Lunch")[0] for _ in range(2))
        view = self.shown(second)
        self.send(first)
        self.assertTrue(self.send(second, view, exit=1).startswith("NOT SENT: This isn't the email as it is now."))
        self.assertIn("  - You answered the original already, on ", self.shown(second))
        self.assertEqual(len(self.smtp.took), 1)

    def test_the_password_stays_inside_tls(self):
        id, _ = self.write("--to", "dana@example.org")
        view, offers, port = self.shown(id), self.smtp.offers, self.smtp.port
        self.smtp.offers = ["SIZE 30000000", "AUTH PLAIN"]
        self.assertIn("NOT SENT: localhost can't be used (", self.send(id, view, exit=1))
        self.smtp.offers = offers
        self.set_account(smtp=f"127.0.0.1:{port}")  # the certificate is for localhost
        self.assertIn("NOT SENT: the certificate of 127.0.0.1 can't be verified (", self.send(id, view, exit=1))
        self.assertEqual([command for command, _ in self.smtp.commands if command.startswith("AUTH")], [])
        self.set_account(smtp=f"localhost:{port}")
        self.smtp.passwords = {}
        output = self.send(id, view, exit=1)
        self.assertIn("NOT SENT: localhost refused the password (5.7.8 no, neither ... nor ...).", output)
        self.smtp.passwords = {"you@example.com": PASSWORD}
        self.send(id, view)
        self.assertEqual([secure for command, secure in self.smtp.commands if command.startswith("AUTH")], [True] * 2)

    def test_nothing_private_goes_along(self):
        id, _ = self.write("--to", "dana@example.org")
        self.send(id)
        commands = [command for command, _ in self.smtp.commands]
        self.assertEqual(commands[0], "ehlo [127.0.0.1]")
        self.assertNotIn(socket.gethostname(), " ".join(commands))

    def test_one_that_0_13_1_wrote(self):
        """With the words that its remarks have there. It can be changed by words, too."""
        (self.store / "outbox").mkdir(mode=0o700, exist_ok=True)
        (self.store / "outbox" / "4c1f9a.json").write_text(json.dumps({
            "raw": 'From: "Priya Nair" <you@example.com>\r\nTo: dana@example.org\r\nSubject: Thursday\r\nMessage-ID: '
            '<4c1f9a00000000000000000000000000@example.com>\r\nContent-Type: text/plain; charset="utf-8"\r\n'
            "Content-Transfer-Encoding: 7bit\r\nMIME-Version: 1.0\r\n\r\nHi.\r\n", "bcc": [], "own": 3, "account": "you",
            "original": None, "handing": False, "remarks": ["No sent mail was found, so it isn't known"]}))
        view = self.shown("4c1f9a")
        self.assertTrue(view.endswith("\n\n  Hi.\n\n  WARNINGS:\n  - No sent mail was found, so it isn't known\n"))
        self.inbox("change", "4c1f9a", text="<<<<<<<\nHi\n=======\nHello\n>>>>>>>")
        self.assertEqual(self.shown("4c1f9a"), view.replace("  Hi.", "  Hello."))
        self.send("4c1f9a")
        self.assertEqual(self.text(email.message_from_bytes(self.smtp.took[0][2], policy=email.policy.default)), "Hello.\n")


    def test_one_that_0_15_0_wrote(self):
        """A draft with formatting and a file. It can be changed, and gets a file from the Mac."""
        raw = ('From: "Priya Nair" <you@example.com>\r\nTo: "Dana" <dana@example.org>\r\nSubject: Thursday\r\n'
               "Message-ID: <4c1f9a00000000000000000000000000@example.com>\r\nMIME-Version: 1.0\r\n"
               'Content-Type: multipart/mixed; boundary="b1"\r\n\r\n--b1\r\n'
               'Content-Type: text/html; charset="utf-8"\r\n\r\n<p>See <b>this</b>.</p>\r\n--b1\r\n'
               'Content-Type: application/pdf; name="form.pdf"\r\nContent-Transfer-Encoding: base64\r\n'
               'Content-Disposition: attachment; filename="form.pdf"\r\n\r\nJVBERg==\r\n--b1--\r\n')
        self.write("outbox/4c1f9a.json", json.dumps({
            "raw": raw, "bcc": [], "own": None, "account": "you", "original": None, "handing": False, "remarks": [],
            "draft": {"key": "0" * 64, "received": "2027-01-09T13:20:00+00:00", "there": False, "left": []}}))
        view = self.shown("4c1f9a")
        self.assertTrue(view.endswith("\n  Format: formatted\n  Files: form.pdf (1 KB)\n\n| See this.\n"), view)
        (self.home / "map.png").write_bytes(b"png")
        self.inbox("change", "4c1f9a", "--attach", "~/map.png", text="<<<<<<<\nthis\n=======\nthese\n>>>>>>>")
        self.assertEqual(self.shown("4c1f9a"), view.replace("this", "these").replace(
            "\n\n|", "\n  File from the Mac: map.png (1 KB, ~/map.png)\n\n|"))
        self.send("4c1f9a")
        page, *others = parts(email.message_from_bytes(self.smtp.took[0][2]))
        self.assertEqual(source(page), "<p>See <b>these</b>.</p>")
        self.assertEqual([part.get_payload(decode=True) for part in others], [b"%PDF", b"png"])


class OutcomeTest(SendTest):
    def test_it_is_true_and_nothing_goes_twice(self):
        """An answer to three people, which fails at each point in turn. Then the same command again, as the hook has it."""
        no, unknown, yes = "NOT SENT", "NOT KNOWN", "SENT"

        def kill(*_):
            ready.wait()
            process.kill()
            hang_up()

        def kill_after_append(_):
            if any(command.startswith("APPEND") for command in self.server.commands):
                kill()
        smtp, imap = "smtp", "server"
        # (at which command of which server, what happens then, the outcome, and the one of the same command again), with
        # two outcomes where Google's server differs, since it has put the email into Sent.
        cases = {
            "the connection": (smtp, "EHLO", hang_up, no, yes),
            "no TLS": (smtp, "STARTTLS", lambda _: "454 not now", no, yes),
            "the password": (smtp, "AUTH", lambda _: "535 no", no, yes),
            "the sender": (smtp, "MAIL", lambda _: "550 not you", no, yes),
            "the size": (smtp, "MAIL", lambda _: "552 too large", no, yes),
            "the second of three": (smtp, "RCPT", lambda command: "550 nobody" if "sam" in command else None, no, yes),
            "one of them, later": (smtp, "RCPT", lambda command: "451 later" if "x@" in command else None, no, yes),
            "the text": (smtp, "DATA", lambda _: "554 no", no, yes),
            "in a short text": (smtp, "TEXT", hang_up, unknown, unknown),
            "the end": (smtp, ".", hang_up, unknown, unknown),
            "the end, and it was taken": (smtp, ".", taken(hang_up), (unknown, yes), (unknown, yes)),
            "no answer in time": (smtp, ".", taken(lambda: time.sleep(1.5)), (unknown, yes), (unknown, yes)),
            "an answer that is no number": (smtp, ".", taken(lambda: "hm"), (unknown, yes), (unknown, yes)),
            "no for good": (smtp, ".", lambda _: "554 spam", no, yes),
            "not now": (smtp, ".", lambda _: "451 later", no, yes),
            "no mailbox": (imap, "LOGIN", lambda _: "NO not now", no, yes),
            "killed at the end": (smtp, ".", kill, None, unknown),
            "killed after it was taken": (smtp, ".", taken(kill), None, (unknown, yes)),
            "killed at the mark": (imap, "STORE", kill, None, yes),
            "killed at the copy": (imap, "APPEND", kill, None, yes),
            "killed after the copy": (imap, "EXAMINE", kill_after_append, None, yes)}
        for google in (False, True):
            self.begin(google)
            id, _ = self.answered("Lunch", "--cc", "sam@mail.example", "--bcc", "x@example.net")
            view, path = self.shown(id), self.store / "outbox" / f"{id}.json"
            kept = path.read_bytes()
            for case, (server, command, happens, *expected) in cases.items():
                if google and command in ("APPEND", "EXAMINE"):
                    continue
                with self.subTest(case, google=google):
                    first, again = (one[google] if isinstance(one, tuple) else one for one in expected)
                    path.write_bytes(kept)
                    (self.store / "sent.jsonl").unlink(missing_ok=True)
                    self.sent().clear()
                    self.original().intersection_update([FLAGGED])
                    self.smtp.took.clear()
                    self.server.commands.clear()
                    ready = threading.Event()
                    getattr(self, server).happens = {command: happens}
                    process = self.started(id, view)
                    ready.set()
                    output, code = self.ended(process)
                    self.server.happens, self.smtp.happens = {}, {}
                    if first:
                        self.assertEqual((output.partition(":")[0].partition(" on ")[0], code), (first, int(first != yes)), output)
                        self.agrees(first, path)
                    else:  # it says that it went out as soon as that's known
                        self.assertEqual((output.startswith("SENT on "), code), (command in ("STORE", "APPEND", "EXAMINE"), -9))
                    asked = self.before(f"inbox send {id}")
                    self.assertEqual(bool(asked), first == no)
                    output = self.inbox("send", id, text=view if asked else "", exit=int(again != yes))
                    self.assertEqual(output.partition(":")[0].partition(" on ")[0], again, output)
                    self.assertLessEqual(len(self.smtp.took), 1)
                    self.agrees(again, path)
                    self.assertEqual(self.inbox("send", id, exit=int(again != yes)).split(" ")[:2], output.split(" ")[:2])
                    self.assertLessEqual(len(self.smtp.took), 1)

    def agrees(self, outcome, path):
        """Whether an outcome is what the servers have, and what is left of the email."""
        if outcome != "NOT KNOWN":
            self.assertEqual(len(self.smtp.took), int(outcome == "SENT"))
        self.assertEqual(len(self.sent()), int(outcome == "SENT"))
        self.assertEqual(self.original(), {FLAGGED} | ({"\\Answered", "\\Seen"} if outcome == "SENT" else set()))
        self.assertEqual(path.exists(), outcome != "SENT")

    def test_the_words_when_it_was_refused(self):
        id, _ = self.write("--to", "dana@example.org", "sam@mail.example")
        later = f"It's still here, and inbox send {id} asks you again. {DRAFTS.format(id)}.\n"
        again = (f"The same would happen again. inbox change {id} puts other people, words or files into it. "
                 f"{DRAFTS.format(id)}.\n")
        for command, answer, said in (
                ("RCPT", "550 5.1.1 nobody here", f"localhost refused dana@example.org (550 5.1.1 nobody here). {again}"),
                ("RCPT", "451 later", f"localhost refused dana@example.org (451 later). {later}"),
                ("MAIL", "552 too large", f"localhost refused the email (552 too large). {again}"),
                (".", "554 spam", f"localhost refused the email (554 spam). {again}"),
                (".", "451 later", f"localhost refused the email (451 later). {later}"),
                ("AUTH", "454 not now", f"localhost refused the password (not now). {later}")):
            with self.subTest(command, answer=answer):
                self.smtp.happens = {command: lambda _: answer}
                self.assertEqual(self.send(id, exit=1), f"NOT SENT: {said}")
        self.assertEqual(self.steps(), ["going", "refused"] * 2)
        silent = socket.create_server(("localhost", 0))
        self.addCleanup(silent.close)
        self.set_account(smtp=f"localhost:{silent.getsockname()[1]}")
        began = time.monotonic()
        self.assertRegex(self.send(id, exit=1), r"^NOT SENT: no connection to localhost \(.*\)\. " + re.escape(later))
        self.assertLess(time.monotonic() - began, 10)

    def test_a_connection_that_ends_in_a_long_text(self):
        """The Mac notices that before the end is sent, so nobody got it."""
        self.add("Long", sender="Dana <dana@example.org>", body=f"{'y' * 70}\r\n" * 60_000)
        id, _ = self.answered("Long", "--anyway")
        self.smtp.happens["TEXT"] = hang_up
        self.assertRegex(self.send(id, exit=1), rf"^NOT SENT: no connection to localhost \(.*\)\. It's still here, and inbox "
                         rf"send {id} asks you again\.")
        self.assertEqual(self.steps(), [])
        self.smtp.happens.clear()
        self.send(id)
        self.assertGreater(len(self.smtp.took[0][2]), 4_000_000)

    def test_one_that_is_over_a_week_old(self):
        """When nothing has deleted it yet, the user is asked about it, and then it goes."""
        id, _ = self.write("--to", "dana@example.org")
        at = time.time() - (7 * 24 * 60 + 1) * 60
        os.utime(self.store / "outbox" / f"{id}.json", (at, at))
        self.assertTrue(self.send(id).startswith("SENT on "))
        self.assertEqual(len(self.smtp.took), 1)

    def test_a_server_that_does_not_say_goodbye(self):
        id, _ = self.write("--to", "dana@example.org")
        self.smtp.happens["QUIT"] = lambda _: time.sleep(20)
        began = time.monotonic()
        self.send(id, INBOX_ANSWER_SECONDS="20")
        self.assertLess(time.monotonic() - began, 10)

    def test_two_at_once(self):
        id, _ = self.write("--to", "dana@example.org")
        view = self.shown(id)
        self.smtp.happens["."] = taken(lambda: time.sleep(0.5))
        both = [self.ended(process) for process in [self.started(id, view) for _ in range(2)]]
        self.assertEqual(sorted(re.split(r" on |\. ", output)[0] for output, _ in both), ["SENT"] * 2)
        self.assertEqual((len(self.smtp.took), [code for _, code in both]), (1, [0, 0]))

    def test_while_another_one_is_at_work(self):
        """It could be sending this very email, so it isn't said that it wasn't sent."""
        id, _ = self.write("--to", "dana@example.org")
        view, there, go_on = self.shown(id), threading.Event(), threading.Event()
        self.addCleanup(go_on.set)
        self.smtp.happens["."] = taken(lambda: (there.set(), go_on.wait(30)) and None)
        first = self.started(id, view, INBOX_ANSWER_SECONDS="30")
        self.assertTrue(there.wait(20))
        self.assertEqual(self.send(id, view, exit=1, INBOX_LOCK_SECONDS="0.1"),
                         "NOT KNOWN: Another command is at work on the emails that wait, and it may be sending this one. Give "
                         f"the same command again in a moment: inbox send {id}.\n")
        go_on.set()
        self.assertTrue(self.ended(first)[0].startswith("SENT on "))
        self.assertTrue(self.send(id, view).startswith("SENT on "))
        self.assertEqual(len(self.smtp.took), 1)

    def test_one_that_may_be_among_the_drafts(self):
        id, _ = self.write("--to", "dana@example.org")
        view = self.shown(id)
        self.killed_at("EXAMINE", "to-drafts", id, after="APPEND")
        self.assertIsNone(self.before(f"inbox send {id}"))
        self.assertEqual(self.send(id, view, exit=1), f"NOT SENT: {id} may be in your Drafts folder already. inbox to-drafts "
                         f"{id} settles that.\n")
        self.assertEqual(self.smtp.took, [])

    def test_one_that_went_out_goes_nowhere_else(self):
        """Or may have, or isn't finished."""
        ids = {}
        for state, server, command, happens in (("may have gone out", "smtp", ".", hang_up),
                                                ("went out", "server", "APPEND", lambda _: "NO full")):
            id, _ = self.write("--to", "dana@example.org", subject=state)
            getattr(self, server).happens = {command: happens}
            self.send(id, exit=int(server == "smtp"))
            self.smtp.happens, self.server.happens = {}, {}
            ids[id] = state
        gone, _ = self.write("--to", "dana@example.org", subject="Gone")
        self.send(gone)
        before = [self.file(id) for id in ids]
        for id, state in {**ids, gone: "went out"}.items():
            for command in (["to-drafts", id], ["change", id, "--cc", "sam@mail.example"]):
                with self.subTest(state, command=command):
                    self.assertRegex(self.inbox(*command, exit=1), rf"^inbox: {id} {state} on \d{{4}}-\d\d-\d\d \d\d:\d\d\b")
        self.assertEqual(([self.file(id) for id in ids], self.drafts()), (before, []))


class AfterwardsTest(SendTest):
    def test_why_it_is_not_known(self):
        """The look into Sent has a connection of its own, and when it can't be made, the same command looks later."""
        gone = {False: "Your mail server may put nothing there by itself, so that doesn't say whether it went out. Ask whom "
                "it was for.", True: "Gmail puts there what goes out, so it probably didn't."}
        lost = r"NOT KNOWN: localhost gave no answer at the end of the email \([^)]*\)\. "
        again_by = (r"\), so it isn't known whether the email went out\. Give the same command again: inbox send {}\. It only "
                    r"looks\.\n$")
        for google in (False, True):
            self.begin(google)
            with self.subTest("nothing there", google=google):
                id, _ = self.write("--to", "dana@example.org")
                self.smtp.happens["."] = hang_up
                self.assertRegex(self.send(id, exit=1), f"^{lost}" + re.escape(
                    f"The email isn't in your Sent folder. {gone[google]} It isn't sent a second time. To send it all the same, "
                    "have it written anew.\n") + "$")
                self.assertTrue(self.send(id, "", exit=1).startswith("NOT KNOWN: The email isn't in your Sent folder. "))
            with self.subTest("no connection", google=google):
                id, _ = self.write("--to", "dana@example.org", subject="Another")
                self.smtp.happens["."] = taken(lambda: self.server.happens.update(LOGIN=lambda _: "NO not now") or hang_up())
                again = again_by.format(id)
                self.assertRegex(self.send(id, exit=1), rf"^{lost}Your Sent folder couldn't be read \(.*{again}")
                self.assertRegex(self.send(id, "", exit=1), rf"^NOT KNOWN: Your Sent folder couldn't be read \(.*{again}")
                self.server.happens.clear()
                if not google:  # some servers file it, if late
                    self.server.add(self.smtp.took[-1][2], SENT[google])
                self.assertTrue(self.send(id, "").startswith("SENT on "))
                self.assertEqual(len([one for one in self.sent() if b"Another" in one["raw"]]), 1)
            with self.subTest("no folder", google=google):
                id, _ = self.write("--to", "dana@example.org", subject="A third")
                self.smtp.happens["."] = hang_up
                self.server.marks = {folder: "" for folder in self.server.folders}
                self.assertRegex(self.send(id, exit=1), rf"^{lost}Your Sent folder couldn't be read \(no folder is marked as "
                                 r"Sent" + (r"\. In Gmail's settings, have Sent Mail shown in IMAP" if google else "")
                                 + again_by.format(id))
            self.smtp.happens.clear()

    def again_(self, id):
        """The same command once more, which has nothing left to do."""
        self.assertRegex(self.send(id, ""), r"^SENT on .*\. That was before, and nothing was sent now\.\n$")
        self.assertEqual((len(self.smtp.took), self.files()), (1, []))

    def test_the_original_is_found_where_it_is_now(self):
        for google, folder in ((False, "Archive"), (True, "[Gmail]/All Mail"), (False, "Deleted Messages")):
            with self.subTest(folder):
                self.begin(google)
                self.server.folders.setdefault(folder, [])
                id, _ = self.answered("Lunch")
                self.server.folders[folder].append(self.server.folders["INBOX"].pop())
                self.assertEqual(self.send(id).count("\n"), 1)
                self.assertEqual(self.original(), {FLAGGED, "\\Answered", "\\Seen"})
                self.again_(id)

    def test_an_original_that_cannot_be_marked(self):
        """The copy is made all the same."""
        for case in ("gone", "refused"):
            with self.subTest(case):
                self.begin()
                id, _ = self.answered("Lunch")
                if case == "gone":
                    self.server.folders["INBOX"].clear()
                self.server.happens["STORE"] = lambda _: "NO not now"
                said = self.send(id).split("\n", 1)[1]
                self.assertRegex(said, r"^The original isn't there any more, so it has no mark that you answered it\.\n$"
                                 if case == "gone" else r"^The original couldn't be marked as answered \(.*not now.*\)\.\n$")
                self.assertEqual(len(self.sent()), 1)
                self.again_(id)

    def test_no_folder_for_the_copy(self):
        id, _ = self.answered("Lunch")
        self.server.marks = {}
        self.assertTrue(self.send(id).endswith("\nNo folder is marked as Sent, so there is no copy of it.\n"))
        self.assertIn("\\Answered", self.original())
        self.again_(id)

    def test_a_copy_that_is_left_to_do(self):
        """The server says no, or OK and adds nothing, or there is no connection any more."""
        add = self.server.add
        for case, why in (("no", "the server didn't add it to"), ("nothing", "the server said that it took it, and it isn't "
                                                                  "there yet"), ("no connection", "")):
            with self.subTest(case):
                self.begin()
                id, _ = self.write("--to", "dana@example.org")
                if case == "no":
                    self.server.happens["APPEND"] = lambda _: "NO [OVERQUOTA] full"
                elif case == "nothing":
                    self.server.add = lambda *args: None
                else:
                    self.smtp.happens["."] = lambda take: self.server.happens.update(LOGIN=lambda _: "NO not now")
                sent, left = self.send(id).split("\n", 1)
                self.assertTrue(sent.startswith("SENT on "))
                self.assertTrue(left.startswith(f"One thing is left, the copy in your Sent folder: {why}"), left)
                self.assertTrue(left.endswith(f". inbox send {id} tries that again, and sends nothing.\n"), left)
                self.assertEqual((self.sent(), self.files()), ([], [id]))
                self.server.add, self.server.happens, self.smtp.happens = add, {}, {}
                self.again_(id)
                self.assertEqual(len(self.sent()), 1)

    def test_gmail_makes_the_copy(self):
        """Nothing is added there and nothing waits for it, also when it comes late."""
        self.begin(google=True)
        self.smtp.puts_into = []
        id, _ = self.write("--to", "dana@example.org")
        self.server.commands.clear()
        self.assertEqual(self.send(id, INBOX_COPY_SECONDS="30").count("\n"), 1)
        self.assertEqual((len(self.commands("LOGIN")), self.commands("EXAMINE", "APPEND"), self.files()), (1, [], []))
        id, _ = self.answered("Lunch")
        self.smtp.happens["."] = lambda take: self.server.happens.update(LOGIN=lambda _: "NO not now")
        self.assertIn(f"\nOne thing is left, the mark on the original: ", self.send(id))
        self.server.happens.clear()
        self.send(id, "", INBOX_COPY_SECONDS="30")
        self.assertIn("\\Answered", self.original())
        self.assertEqual((self.commands("APPEND"), self.files()), ([], []))

    def test_what_is_written_down(self):
        """It's for the user alone, and has no text. What was cut off or can't be read hides nothing else."""
        path = self.store / "sent.jsonl"
        self.send(self.write("--to", "dana@example.org", subject="Another")[0])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        id, _ = self.write("--to", "dana@example.org", "--bcc", "x@example.net", text="A surprise.")
        path.write_text('no json\n{"id": "aaaaaa", "step": "sent"}\n{"id": "bbbbbb", "at": "soon", "step": "going"}\n[]\n{"id"')
        self.send(id)
        *_, torn, going, sent = path.read_text().splitlines()
        self.assertNotIn("surprise", path.read_text())
        self.assertEqual(torn, '{"id"')
        going, sent = json.loads(going), json.loads(sent)
        now = datetime.datetime.now(UTC)
        for line in (going, sent):
            self.assertLess(abs(now - datetime.datetime.fromisoformat(line.pop("at"))), datetime.timedelta(minutes=1))
        raw = email.message_from_bytes(self.smtp.took[1][2])
        self.assertEqual(going, {
            "id": id, "step": "going", "account": "you", "google": False, "date": raw["Date"], "from": "you@example.com",
            "to": ["dana@example.org"], "cc": [], "bcc": ["x@example.net"], "subject": "Thursday",
            "message_id": raw["Message-ID"], "original": None})
        self.assertEqual(sent, {"id": id, "step": "sent"})
        self.assertRegex(self.send(id, ""), "That was before")


class AgainTest(SendTest):
    """What is said of an email that could be the second of its kind."""

    def went(self, id, hours, step="sent", **values):
        """Have sent.jsonl say that one went out."""
        at = ago(hours)
        line = {"account": "you", "google": False, "date": "", "from": "you@example.com", "to": ["dana@example.org"],
                "cc": [], "bcc": [], "subject": "Thursday", "message_id": f"<{id}@example.com>", "original": None, **values}
        with open(self.store / "sent.jsonl", "a") as f:
            f.write(json.dumps({"id": id, "at": at.isoformat(timespec="seconds"), "step": "going", **line}) + "\n")
            if step != "going":
                f.write(json.dumps({"id": id, "at": at.isoformat(timespec="seconds"), "step": step}) + "\n")
        return f"{at:%Y-%m-%d}"

    def said(self, id):
        return self.remarks(self.shown(id))

    def test_a_second_answer(self):
        """It takes the place of the remark that goes by the mark on the original, which has no date."""
        self.server.folders["INBOX"][0]["flags"].add("\\Answered")
        id, output = self.answered("Lunch", "--all")
        self.assertEqual(self.remarks(output), ["You answered the original already"])
        key = self.file(id)["original"]["key"]
        day = self.went("aaaaaa", 24 * 30, original=key, to=["sam@mail.example"])
        self.assertEqual(self.said(id), [f"You answered the original already, on {day}"])
        later = self.went("bbbbbb", 24 * 3, step="going", original=key)
        self.assertEqual(self.said(id), [f"An answer to the original may have gone out on {later}"])
        self.went("cccccc", 2, step="refused", original=key)
        self.went("dddddd", 1, original="another")
        self.assertEqual(self.said(id), [f"An answer to the original may have gone out on {later}"])

    def test_a_second_new_email(self):
        id, _ = self.write("--to", "dana@example.org", "--bcc", "you@example.com")
        people = {"to": ["you@example.com"], "cc": ["Dana@Example.org"]}
        cases = (
            ("a day is over", 25, "sent", people, None), ("other people", 1, "sent", {}, None),
            ("another subject", 1, "sent", {**people, "subject": "Friday"}, None),
            ("it was refused", 1, "refused", people, None), ("an answer", 1, "sent", {**people, "original": "x"}, None),
            ("itself", 1, "going", {"to": ["dana@example.org"], "bcc": ["you@example.com"]}, None),
            ("within a day", 23, "sent", people, "An email with this subject went to the same people on "),
            ("may have gone", 24 * 40, "going", people, "An email with this subject may have gone to the same people on "))
        for case, hours, step, values, said in cases:
            with self.subTest(case):
                (self.store / "sent.jsonl").unlink(missing_ok=True)
                day = self.went(id if case == "itself" else "aaaaaa", hours, step, **values)
                output = self.inbox("read", id)
                self.assertEqual(self.remarks(output), [f"{said}{day}"] if said else [])

    def test_of_several_the_newest_counts(self):
        """One that may have gone is no news any more, once another went out after it."""
        id, _ = self.write("--to", "dana@example.org")
        self.went("aaaaaa", 24 * 40, step="going")
        self.went("bbbbbb", 24 * 3)
        self.assertEqual(self.said(id), [])
        day = self.went("cccccc", 2)
        self.assertEqual(self.said(id), [f"An email with this subject went to the same people on {day}"])

    def test_when_one_went_out_it_says_so_at_once(self):
        """From the command that wrote the line, and not from one that a test made up."""
        first, second = (self.write("--to", "dana@example.org")[0] for _ in range(2))
        self.assertEqual(self.said(second), [])
        self.send(first)
        self.assertEqual(self.said(second), [
            f"An email with this subject went to the same people on {datetime.datetime.now(UTC):%Y-%m-%d}"])
