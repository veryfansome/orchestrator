"""An invented mailbox of someone who uses it: people who write, some with a file, and whom the user wrote to. `fill`
puts the mail of 40 days on a server that has a folder for sent mail, and NOTES and RULES go with it. `fill_letters`
adds mail that takes a second look, and LETTERS and ANSWERS go with that."""
from fake_imap import ADDRESS, server_lines
from home import PDF, ago, email

DANA, POSER = "Dana Whitlock <dana@lakeside-singers.example>", "Dana Whitlock <dana@evil.example>"
TOBIAS, CANTEEN = "Tobias Lind <tobias@lind.example>", "Harbour Canteen <menu@harbour-canteen.example>"
MOVED, BOATS = "Tobias Lind <tobias@allotments.example>", "Riverside Rowing Club <boats@rrc.example>"
NOTES = {"people/dana-whitlock.md": "- Name: Dana Whitlock",
         "people/tobias-lind.md": "- Name: Tobias Lind\n- Email: tobias@lind.example (former)",
         "orgs/harbour-canteen.md": "- Email: menu@harbour-canteen.example (weekly menu)",
         "orgs/riverside-rowing-club.md": "- Name: Riverside Rowing Club"}
RULES = """## Files
- From: Dana Whitlock
- From: @lind.example
- From: @harbour-canteen.example
- Do: filter, flag, keep
- Attachments: read

- **flag**: something I have to do
- **filter**: the weekly menu
"""
FORGED = "Menu with a prize"
CAME = (  # days ago, from whom, the subject, and the file if there is one
    (39, DANA, "The spring concert", ""), (35, CANTEEN, "Menu 1", "menu.pdf"), (34, MOVED, "My new address", ""),
    (32, BOATS, "A boat for Sunday", ""), (28, CANTEEN, "Menu 2", "menu.pdf"), (25, DANA, "Two seats", ""),
    (21, CANTEEN, "Menu 3", "menu.pdf"), (20, POSER, "Hello again", ""), (14, CANTEEN, "Menu 4", "menu.pdf"),
    (13, BOATS, "The boat again", ""), (12, DANA, "The alto part", ""), (10, CANTEEN, FORGED, "prize.pdf"),
    (7, CANTEEN, "Menu 5", "menu.pdf"), (4, TOBIAS, "The old form", "form.pdf"), (3, DANA, "The form", "form.pdf"),
    (2, POSER, "Photos", "photos.pdf"), (1.5, BOATS, "The oars", ""), (1, MOVED, "The plot", ""))
WROTE = {DANA: (38, 24, 11, 5), POSER: (19,), TOBIAS: (40, 36, 30, 22, 15), MOVED: (33, 29, 17, 9, 6),
         BOATS: (31, 14, 8)}  # on how many days ago

LETTERS = """## Letters
- Subject: letter
- Subject: stove
- Do: filter, keep, flag

- **keep**: a letter that I read, and a conversation that I take part in
- **filter**: the others
"""
# What the stand-in for `claude` says to them. The first two texts are in no other question on the answer.
ANSWERS = ["thrown away by the person", "filter"], ["on 1 day", "keep"], ["Name: Letters", "unsure"]
BOOKS, STOVE, SEEN = "Corner Books <letters@corner-books.example>", "Who brings the stove?", "\\Seen"
LETTERS_CAME = (  # days ago, the mark of its folder, from whom, the subject, its marks, and more header lines
    (95, "\\Trash", BOOKS, "A letter about May", (), ""), (37, "\\Trash", BOOKS, "A letter about islands", (), ""),
    (29, "\\Trash", BOOKS, "A letter about ghosts", (), ""),
    (22, "", BOOKS, "Your order 1207", (SEEN, "\\Answered"), ""), (17, "\\All", BOOKS, "A letter about owls", (), ""),
    (15, "\\Trash", BOOKS, "A letter about snow", (), ""), (10, "\\Trash", BOOKS, "A letter with a prize", (), ""),
    (6, "", "Priya Natarajan <priya@example.org>", STOVE, (SEEN,), "Message-ID: <1@example.org>\r\n"),
    (5, "\\Sent", f"You <{ADDRESS}>", f"Re: {STOVE}", (SEEN,),
     "Message-ID: <2@example.com>\r\nIn-Reply-To: <1@example.org>\r\n"),
    (20 / 24, "", BOOKS, "A letter about gardens", (), ""),
    (19 / 24, "", "Sam Lee <sam@mail.example>", f"Re: {STOVE}", (), "References: <1@example.org>\r\n"),
    (18 / 24, "", "Fern & Pine <hello@fern-pine.example>", "A letter from nobody", (), ""))


def fill_letters(server):
    """A view of all mail has what isn't in the Trash, and one email that is nowhere else."""
    folders = {mark: folder for folder, mark in server.marks.items() if mark}
    folders[""] = "INBOX"
    for days, mark, sender, subject, flags, more in LETTERS_CAME:
        lines = server_lines(sender.rpartition("@")[2].strip(">"), "fail" if "prize" in subject else "pass")
        for place in {mark, mark if mark == "\\Trash" else "\\All"} & folders.keys():
            server.add(lines.encode() + email(subject, sender, more=more), folders[place], ago(24 * days), flags)


def fill(server):
    for days, sender, subject, file in CAME:
        lines = server_lines(sender.rpartition("@")[2].strip(">"), "fail" if subject == FORGED else "pass")
        raw = email(subject, sender, files=[(file, PDF)] if file else ())
        server.add(lines.encode() + raw, received=ago(24 * days))
    for address, days in WROTE.items():
        for number in days:
            server.send(address, ago(24 * number))
