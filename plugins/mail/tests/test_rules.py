import datetime
import unittest

from home import UTC, email
from message import Message
from rules import parse

EXAMPLE = """# My rules

- What is above the first rule is a note to the reader: this, for example

## Parcels
- From: @parcels.example
- Subject: out for delivery
- subject: arriving today

- Do: filter
- After: 1 day

## Lakeshore Gym
- Text: Lakeshore
- Do: filter
- Note: I took one trial class there.

Anything the gym sends, whoever signs it, trainers included.

A personal message that only mentions the gym doesn't count.

## Choir
- From: Dana Whitlock
- Do: filter, flag, keep

- **filter**: ticket sales, reviews, photos
- **flag**: a rehearsal that moves, music to learn by a date

## Marketing
- Text: unsubscribe
- Do: filter, keep

- **filter**: advertising from shops and services, whoever they are
- **keep**: a bill, an order, a booking, a newsletter I read, news from a school or a club

## Everything else
- Do: flag

A person writing to me who expects an answer, or anything I'd be sorry to see a week late.
"""


def message(subject="Hello", text="", **parts):
    raw = email(subject, body=text, **parts)
    made = Message("you", "INBOX", "1", datetime.datetime.now(UTC), raw.partition(b"\r\n\r\n")[0])
    made.read(raw)
    return made


def fits(lines, made):
    """Whether a rule with these match lines fits."""
    found, errors = parse(f"## A rule\n{lines}\n- Do: filter\n")
    assert not errors, errors
    return found[0].fits(made)


class ParseTest(unittest.TestCase):
    maxDiff = None

    def test_reads_the_example(self):
        rules, errors = parse(EXAMPLE)
        self.assertEqual(errors, [])
        self.assertEqual([(rule.name, rule.matches, rule.do, rule.after) for rule in rules], [
            ("Parcels", {"from": ["@parcels.example"], "subject": ["out for delivery", "arriving today"]},
             ("filter",), "1 day"),
            ("Lakeshore Gym", {"text": ["lakeshore"]}, ("filter",), None),
            ("Choir", {"from": ["dana whitlock"]}, ("filter", "flag", "keep"), None),
            ("Marketing", {"text": ["unsubscribe"]}, ("filter", "keep"), None),
            ("Everything else", {}, ("flag",), None)])
        self.assertEqual(rules[0].policy, "")
        self.assertEqual(rules[1].policy, "Anything the gym sends, whoever signs it, trainers included.\n\n"
                         "A personal message that only mentions the gym doesn't count.")
        self.assertEqual(rules[2].policy, "- **filter**: ticket sales, reviews, photos\n"
                         "- **flag**: a rehearsal that moves, music to learn by a date")

    def test_an_error_names_its_line_and_leaves_no_rules(self):
        fine = "## Fine\n- From: ann@example.com\n- Do: keep\n\n"
        last = "\n\n## Last\n- Do: flag\n\nAnything urgent.\n"
        for broken, line, error in [
                ("## A\n- Sender: ann@example.com\n- From: ann@example.com\n- Do: filter", 6, 'unknown field "sender"'),
                ("## A\n- From: ann@example.com", 5, 'has no "Do"'),
                ("## A\n- From: ann@example.com\n- Do: filter, keep", 5, "no policy to choose"),
                ("## A\n- Do: flag\n\nAnything urgent.", 5, "no rule below it"),
                ("## A\n- From: shop.example\n- Do: filter", 6, '"@shop.example"'),
                ("## A\n- To: shop.example\n- Do: filter", 6, '"@shop.example"'),
                ("## A\n- From: ann@example.com\n- Do: filter\n\nSales talk.\n- Subject: sale", 10, "below the policy"),
                ("## Fine\n- From: ann@example.com\n- Do: filter", 5, "already a rule called"),
                ("## A\n- From: ann@example.com\n- Do: filter\n- Do: keep", 8, 'second "Do"'),
                ("## A\n- From: ann@example.com\n- Do: filter\n- After: 1 day\n- After: 2 days", 9, 'second "After"'),
                ("## A\n- From: ann@example.com\n- Subject:\n- Do: filter", 7, "has no value"),
                ("## A\n- From: ann@example.com\n- Subject: \u200b\n- Do: filter", 7, "has no value"),
                ("## A\n- From: ann@example.com\n- Do: delete", 7, 'unknown action "delete"'),
                ("## A\n- From: ann@example.com\n- Do: filter\n- After: tomorrow", 8, "isn't a time"),
                ("## A\n- From: ann@example.com\n- Do: flag\n- After: 1 day", 5, "for rules that filter"),
                ("## A\n- From: ann@example.com\n- Do: filter, flag\n- Folder: Tickets\n\nSales talk.", 5, "for rules that keep"),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: Tickets\n- Folder: Bills", 9, 'second "Folder"'),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: inbox", 8, "isn't a folder for mail that is kept"),
                ('## A\n- From: ann@example.com\n- Do: keep\n- Folder: "filtered"', 8, "isn't a folder for mail that is kept"),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: Suspicious", 8,
                 '"Suspicious" isn\'t a folder for mail that is kept; leave the line out, or name another one'),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: suspicious", 8, "isn't a folder for mail that is kept"),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: A/B", 8, "can't be a folder"),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder: Entwürfe", 8, "can't be a folder"),
                ("## A\n- From: ann@example.com\n- Do: keep\n- Folder:", 8, "has no value"),
                ("## A\n- From: ann@example.com\n- Do: flag\n- Attachments: open\n\nMenus.", 8,
                 '"Attachments" can\'t be "open"; write "Attachments: read", or leave the line out'),
                ("## A\n- From: ann@example.com\n- Do: flag\n- Attachments: read", 5,
                 '"A" has "Attachments", which is for rules with a policy'),
                ("## A\n- From: ann@example.com\n- Do: flag\n\nMenus.\n- Attachments: read", 10, "below the policy"),
                ("## A\n- From: Ann <ann@example.com>\n- Do: filter", 6, "neither an address"),
                ("## A\n- From: *@example.com\n- Do: filter", 6, "neither an address"),
                ("## A\n- List: *.club.example\n- Do: filter", 6, 'has a "*"'),
                *((f"## A\n- {field}: {note}\n- Do: filter", 6,
                   f'a rule can\'t name a note here; write the addresses that are saved in "{note}", a line for each')
                  for field in ("From", "To") for note in ("orgs/lakeside-singers.md", "People/Dana-Whitlock.MD")),
                ("## \n- From: ann@example.com\n- Do: filter", 5, "needs a name")]:
            with self.subTest(broken):
                rules, errors = parse(fine + broken + last)
                self.assertEqual(rules, [])
                self.assertEqual([number for number, _ in errors], [line], errors)
                self.assertIn(error, errors[0][1])

    def test_a_name_that_looks_like_a_note_is_a_name(self):
        for name in ("Orgs/Culture", "orgs/culture.media", "Friends of orgs/culture.md"):
            (rule,), errors = parse(f"## A\n- From: {name}\n- Do: filter\n")
            self.assertEqual((errors, rule.fits(message(sender=f'"{name}" <a@example.org>'))), ([], True))

    def test_a_mistyped_first_heading_is_an_error(self):
        for heading in ("##Dana", "# Dana", "### Dana", " ## Dana", "Dana"):
            with self.subTest(heading):
                rules, errors = parse(f"{heading}\n- From: Dana Whitlock\n- Do: keep\n\n## Sale\n- Subject: sale\n- Do: filter\n")
                self.assertEqual((rules, [number for number, _ in errors]), ([], [2, 3]))
                self.assertIn('a rule begins with "## "', errors[0][1])

    def test_a_last_rule_for_everything_has_a_policy_and_does_not_filter(self):
        for broken, error in [("## Rest\n- Do: flag\n", "has no policy"),
                              ("## Rest\n- Do: filter, keep\n\nSales talk.\n", "can't filter"),
                              ("## Rest\n- Do: flag, keep\n- Folder: Tickets\n\nTickets.\n", "can't have a \"Folder\"")]:
            with self.subTest(broken):
                rules, errors = parse(broken)
                self.assertEqual((rules, [number for number, _ in errors]), ([], [1]))
                self.assertIn(error, errors[0][1])

    def test_where_mail_goes_and_how_long_it_waits(self):
        (choir, sale), errors = parse('## Choir\n- Subject: tickets\n- Do: filter, flag, keep\n- Folder: "My Tickets_1-2 "\n\n'
                                      "Sales talk goes.\n\n## Sale\n- Subject: sale\n- Do: keep\n- After: 12 Hours\n- Folder: S\n")
        self.assertEqual(errors, [])
        self.assertEqual([choir.target(outcome) for outcome in ("filter", "keep", "flag", "unsure", "not judged")],
                         ["Filtered", "My Tickets_1-2", None, None, None])
        self.assertEqual((choir.targets(), sale.targets()), ({"Filtered", "My Tickets_1-2"}, {"S"}))
        self.assertEqual((choir.wait(), sale.wait()), (datetime.timedelta(0), datetime.timedelta(hours=12)))

    def test_what_is_suspicious_goes_to_its_folder_whatever_the_rule_does(self):
        """And that folder is none of those that the rule's `Do` needs."""
        for do, targets in (("flag", set()), ("filter", {"Filtered"}), ("keep\n- Folder: Tickets", {"Tickets"})):
            (rule,), errors = parse(f"## Choir\n- Subject: tickets\n- Do: {do}\n\nSales talk goes.\n")
            self.assertEqual((rule.target("suspicious"), rule.targets(), errors), ("Suspicious", targets, []))

    def test_a_rule_says_whether_attachments_are_read(self):
        text = "## Menus\n- Subject: menu\n- Do: filter, flag\n- Attachments: Read\n\nThe menu goes.\n"
        for lines, read in ((text, True), (text.replace("- Attachments: Read\n", ""), False)):
            (rule,), errors = parse(lines)
            self.assertEqual((rule.attachments, rule.policy, errors), (read, "The menu goes.", []))

    def test_a_policy_that_looks_like_a_field_is_told_how_to_begin(self):
        _, errors = parse("## A\n- From: ann@example.com\n- Do: filter, keep\n\n- filter: sales talk\n")
        self.assertIn("begin the policy with a sentence", dict(errors)[5])


class ReviewTest(unittest.TestCase):
    ON_THAT_DAY = datetime.date(2027, 8, 20), "ask which studio it is"
    ANYWHERE = [  # what counts wherever it is in a rule, and what is read
        ("- Review: 2027-08-20, ask which studio it is", ON_THAT_DAY),
        ("- review: 2027-08-20 ask which studio it is", ON_THAT_DAY),
        ("Review: 2027-08-20, ask which studio it is", ON_THAT_DAY),
        ("* Review: 2027-08-20, ask which studio it is", ON_THAT_DAY),
        ("- **Review**: 2027-08-20, ask which studio it is", ON_THAT_DAY),
        ("**Review:** 2027-08-20, ask which studio it is", ON_THAT_DAY),
        ("- Review 2027-08-20: ask which studio it is", ON_THAT_DAY),
        ("  - Review date: 2027-08-20 , ask which studio it is ", ON_THAT_DAY),
        ("- Review: 2027-8-20, ask", (None, "2027-8-20, ask")),
        ("- Review: 2027/08/20, ask", (None, "2027/08/20, ask")),
        ("- Review: 2027.08.20, ask", (None, "2027.08.20, ask")),
        ("- Review: 2027-02-30, ask", (None, "2027-02-30, ask")),
        ("- Review: 2027-08-200, ask", (None, "2027-08-200, ask")),
        ("- Review: 2027-08-20", (None, "2027-08-20")),
        ("- Review: 2027-08-20, ...", (None, "2027-08-20, ..."))]
    ABOVE_A_POLICY = [  # what counts there alone, since a policy can have such a line
        ("- Review: next summer", (None, "next summer")),
        ("- Review: 20.8.2027, ask", (None, "20.8.2027, ask")),
        ("- review: products, shops", (None, "products, shops")),
        ("- Review:", (None, ""))]
    NOWHERE = ["Review: next summer", "Review of 2027-08-20", "Reviews: 2027-08-20, ask"]

    def read(self, *lines):
        """(the reviews, the policy) of a rule with these lines below its first one."""
        found, errors = parse("\n".join(["## Choir", "- Text: Studio 4", *lines, "", "## Sale", "- Text: sale", "- Do: keep"]))
        self.assertEqual(errors, [])
        self.assertEqual((found[0].matches, found[0].do), ({"text": ["studio 4"]}, ("flag",)))
        return found[0].reviews, found[0].policy

    def test_among_the_fields(self):
        for line, review in self.ANYWHERE + self.ABOVE_A_POLICY:
            with self.subTest(line):
                self.assertEqual(self.read(line, "- Do: flag", "- Note: x"), ([review], ""))
                self.assertEqual(self.read("- Do: flag", "", line, "", "Rehearsals."), ([review], "Rehearsals."))

    def test_below_the_policy(self):
        policy = ["- Do: flag", "", "Rehearsals.", "- **flag**: a new time"]
        for line, review in self.ANYWHERE:
            with self.subTest(line):
                self.assertEqual(self.read(*policy, line), ([review], "\n".join(policy[2:])))
                self.assertEqual(self.read(*policy[:3], line, policy[3]), ([review], "\n".join(policy[2:])))
        for line in [line for line, _ in self.ABOVE_A_POLICY] + self.NOWHERE:
            with self.subTest(line):
                self.assertEqual(self.read(*policy, line, "Bye."), ([], "\n".join([*policy[2:], line, "Bye."])))

    def test_several_in_one_rule(self):
        found, _ = self.read("- Review: 2027-08-20, ask which studio it is", "- Do: flag", "- Review: soon", "",
                             "Rehearsals.", "- Review: 2028-01-02, ask who leads it")
        self.assertEqual(found, [self.ON_THAT_DAY, (None, "soon"), (datetime.date(2028, 1, 2), "ask who leads it")])

    def test_above_the_first_rule_it_is_words(self):
        rules, errors = parse("- Review: 2027-08-20, ask\n\n## Sale\n- Subject: sale\n- Do: filter\n")
        self.assertEqual((errors, [rule.reviews for rule in rules]), ([], [[]]))


class MatchTest(unittest.TestCase):
    def test_an_address_is_that_address(self):
        ann = message(sender="Ann <Ann@Example.com>")
        roseann = message(sender='"ann@example.com" <roseann@example.com>')
        self.assertTrue(fits("- From: ann@example.com", ann))
        self.assertFalse(fits("- From: ann@example.com", roseann))

    def test_a_domain_has_its_subdomains(self):
        for sender, expected in [("a@club.example", True), ("a@mail.club.example", True), ("a@rowingclub.example", False),
                                 ("a@club.example.evil.test", False)]:
            self.assertEqual(fits("- From: @club.example", message(sender=sender)), expected, sender)

    def test_to_covers_cc(self):
        made = message(more="Cc: Rowing Club <crew@club.example>\r\n")
        self.assertTrue(fits("- To: crew@club.example", made))
        self.assertTrue(fits("- To: rowing club", made))
        self.assertTrue(fits("- To: you@example.com", made))
        self.assertFalse(fits("- To: ann@example.com", made))

    def test_a_list_fits_by_the_end_of_its_id(self):
        made = message(more="List-Id: Club news <news.club.example>\r\n")
        self.assertTrue(fits("- List: news.club.example", made))
        self.assertTrue(fits("- List: club.example", made))
        self.assertFalse(fits("- List: lub.example", made))
        self.assertFalse(fits("- List: news", made))
        for value in ("<news.club.example>", "Club news <news.club.example>", '"Club news" <news.club.example>',
                      '"news.club.example"', "News.Club.Example"):
            self.assertTrue(fits(f"- List: {value}", made), value)

    def test_phrases_are_whole_words_however_they_are_typed(self):
        made = message("Big\r\n WINTER   Sale!", "Now 50%\r\noff for wholesale buyers.\r\nCafe\u0301 un\u00adsub\u00adscribe",
                       sender="Corner   BOOKS Ltd <a@shop.example>")
        for lines, expected in [
                ("- Subject: winter sale", True), ("- Subject: win", False), ("- Text: winter sale", True),
                ("- Text: 50% off", True), ("- Text: sale buyers", False), ("- Text: hole", False),
                ("- Text: café", True), ("- Text: Unsubscribe", True), ("- From: corner books", True),
                ("- From: corner book", False), ("- Subject: off", False)]:
            self.assertEqual(fits(lines, made), expected, lines)

    def test_quotes_around_a_value_do_not_count(self):
        made = message('The "best" sale', sender='"Dana Whitlock" <dana@example.com>')
        for lines, expected in [('- From: "Dana Whitlock"', True), ("- From: “dana whitlock”", True),
                                ('- From: "dana@example.com"', True), ('- Subject: "sale"', True),
                                ('- Subject: the "best"', True), ('- Subject: "the "best""', False)]:
            self.assertEqual(fits(lines, made), expected, lines)
        for line in ('From: ""', 'Subject: “”', 'List: ""', "List: <>", "List: Club news <>"):
            self.assertIn("has no value", dict(parse(f"## A\n- {line}\n- Do: keep\n")[1]).get(2, ""), line)

    def test_lines_of_one_kind_are_alternatives_and_kinds_add_up(self):
        made = message("Invoice", sender="ann@example.com")
        self.assertTrue(fits("- From: bob@example.com\n- From: ann@example.com", made))
        self.assertTrue(fits("- From: ann@example.com\n- Subject: invoice", made))
        self.assertFalse(fits("- From: ann@example.com\n- Subject: sale", made))
        self.assertFalse(fits("- From: ann@example.com\n- Text: sale", made))
