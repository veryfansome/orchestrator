"""An invented mailbox of someone who uses it: people who write, some with a file, and whom the user wrote to. `fill`
puts the mail of 40 days on a server that has a folder for sent mail, and NOTES and RULES go with it."""
from fake_imap import server_lines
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


def fill(server):
    for days, sender, subject, file in CAME:
        lines = server_lines(sender.rpartition("@")[2].strip(">"), "fail" if subject == FORGED else "pass")
        raw = email(subject, sender, files=[(file, PDF)] if file else ())
        server.add(lines.encode() + raw, received=ago(24 * days))
    for address, days in WROTE.items():
        for number in days:
            server.send(address, ago(24 * number))
