"""Made-up drafts as mail apps lay them out, each from its first line on how it's written. MAIL and MAIL_OBJECT are like
what Apple's Mail on the Mac saved, IPHONE_PICTURE like what it did on a phone, and GMAIL_PLAIN and GMAIL_BOLD like what
Gmail's website did. The others are from memory. And RECEIVED: made-up emails of the kinds that an inbox has, and some
that are harder."""
import base64


def mail(text):
    """A text with the line ends of mail."""
    return text.replace("\n", "\r\n").encode("utf-8")


def encoded(data):
    return base64.encodebytes(data).decode().strip()


PICTURE, FORM = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 3, b"%PDF-1.4 " + bytes(range(256)) * 4

MAIL = mail('''MIME-Version: 1.0
Content-Type: multipart/alternative;
\tboundary="Apple-Mail=_0A1B"


--Apple-Mail=_0A1B
Content-Transfer-Encoding: quoted-printable
Content-Type: text/plain;
\tcharset=utf-8

Hello Dana,

Thursday at 3 works for me. =C3=9Cber the bridge, *not* the tunnel.


> On 8 Jan 2027, at 09:12, Dana Whitlock <dana@example.org> wrote:
>=20
> Are you free on Thursday?

--Apple-Mail=_0A1B
Content-Transfer-Encoding: quoted-printable
Content-Type: text/html;
\tcharset=utf-8

<html><head><meta http-equiv=3D"content-type" content=3D"text/html; charset=
=3Dutf-8"></head><body style=3D"overflow-wrap: break-word; -webkit-nbsp-mode=
: space; line-break: after-white-space;"><div class=3D"ApplePlainTextBody">He=
llo Dana,</div><div class=3D"ApplePlainTextBody"><br></div><div class=3D"App=
lePlainTextBody">Thursday&nbsp;at 3 works for me. &Uuml;ber the bridge, <b>no=
t</b> the tunnel.</div><div><br><blockquote type=3D"cite"><div>On 8 Jan 2027,=
 at 09:12, Dana Whitlock &lt;dana@example.org&gt; wrote:</div><br class=3D"=
Apple-interchange-newline"><div>Are you free on Thursday?</div></blockquote>=
</div><br></body></html>=

--Apple-Mail=_0A1B--
''')

# The picture is shown where it stands, and the file by an icon.
MAIL_OBJECT = mail(f'''Content-Type: multipart/alternative;
\tboundary="Apple-Mail=_C"
Mime-Version: 1.0 (Mac OS X Mail 16.0 \\(3826.1\\))


--Apple-Mail=_C
Content-Transfer-Encoding: 7bit
Content-Type: text/plain;
\tcharset=us-ascii

Look at this:



And the form.


--Apple-Mail=_C
Content-Type: multipart/related;
\ttype="text/html";
\tboundary="Apple-Mail=_D"


--Apple-Mail=_D
Content-Transfer-Encoding: 7bit
Content-Type: text/html;
\tcharset=us-ascii

<html aria-label="message body"><head></head><body dir="auto" style="overflow-wrap: break-word;">Look at this:<div><br></div><div><img width="660" alt="bridge.png" src="cid:4DDD-1" data-unique-identifier="d8f3" data-width="660"></div><div><br></div><div>And the form.</div><div><br></div><div><object type="application/x-apple-msg-attachment" width="97" data="cid:B246-2"></object></div></body></html>
--Apple-Mail=_D
Content-Transfer-Encoding: base64
Content-Disposition: inline;
\tfilename=bridge.png
Content-Type: image/png;
\tx-unix-mode=0644;
\tname="bridge.png"
Content-Id: <4DDD-1>

{encoded(PICTURE)}

--Apple-Mail=_D
Content-Transfer-Encoding: base64
Content-Disposition: inline;
\tfilename="The form, 2027.pdf"
Content-Type: application/pdf;
\tx-unix-mode=0644;
\tname="The form, 2027.pdf"
Content-Id: <B246-2>

{encoded(FORM)}

--Apple-Mail=_D--

--Apple-Mail=_C--
''')

MAIL_FILES = mail(f'''Content-Type: multipart/alternative;
\tboundary="Apple-Mail=_A"
Mime-Version: 1.0 (Mac OS X Mail 16.0 \\(3826.1\\))


--Apple-Mail=_A
Content-Transfer-Encoding: 7bit
Content-Type: text/plain;
\tcharset=us-ascii

Look at this:



And the form.


--Apple-Mail=_A
Content-Type: multipart/mixed;
\tboundary="Apple-Mail=_B"


--Apple-Mail=_B
Content-Transfer-Encoding: 7bit
Content-Type: text/html;
\tcharset=us-ascii

<html><body style="x"><div>Look at <b>this</b>:</div><div><br></div><div><img id="p" src="cid:1F@example.com"></div></body></html>
--Apple-Mail=_B
Content-Transfer-Encoding: base64
Content-Disposition: inline;
\tfilename=bridge.png
Content-Type: image/png;
\tname="bridge.png"
Content-Id: <1F@example.com>

{encoded(PICTURE)}

--Apple-Mail=_B
Content-Disposition: attachment;
\tfilename=form.pdf
Content-Type: application/pdf;
\tx-unix-mode=0644;
\tname="form.pdf"
Content-Transfer-Encoding: base64

{encoded(FORM)}

--Apple-Mail=_B
Content-Transfer-Encoding: 7bit
Content-Type: text/html;
\tcharset=us-ascii

<html><body><div>And the form.</div></body></html>
--Apple-Mail=_B--

--Apple-Mail=_A--
''')

IPHONE_PICTURE = mail(f'''Content-Type: multipart/alternative;
\tboundary=Apple-Mail-1CBC
Content-Transfer-Encoding: 7bit
Mime-Version: 1.0 (1.0)


--Apple-Mail-1CBC
Content-Type: text/plain;
\tcharset=us-ascii
Content-Transfer-Encoding: 7bit

Look at the bridge.

Thursday at 3 works.

Sent from my iPhone
--Apple-Mail-1CBC
Content-Type: multipart/related;
\ttype="text/html";
\tboundary=Apple-Mail-AE24
Content-Transfer-Encoding: 7bit


--Apple-Mail-AE24
Content-Type: text/html;
\tcharset=us-ascii
Content-Transfer-Encoding: 7bit

<html class="apple-mail-supports-explicit-dark-mode"><head><meta http-equiv="content-type" content="text/html; charset=us-ascii"></head><body dir="auto">Look at the bridge.<div><br></div><div><img alt="image0.png" src="cid:mf_2CD0/L0/001"><br><div><br></div><div>Thursday at 3 works.</div><div><br id="lineBreakAtBeginningOfSignature"><div id="AppleMailSignature" dir="ltr"><!-- signature open -->Sent from my iPhone<!-- signature close --></div></div></div></body></html>
--Apple-Mail-AE24
Content-Type: image/png;
\tname=image0.png;
\tx-apple-part-url="mf_2CD0/L0/001"
Content-Disposition: inline;
\tfilename=image0.png
Content-Transfer-Encoding: base64
Content-Id: <mf_2CD0/L0/001>

{encoded(PICTURE)}

--Apple-Mail-AE24--

--Apple-Mail-1CBC--
''')

IPHONE = mail(f'''Content-Type: multipart/mixed; boundary=Apple-Mail-77
Content-Transfer-Encoding: 7bit
Mime-Version: 1.0 (1.0)


--Apple-Mail-77
Content-Type: text/plain;
\tcharset=us-ascii
Content-Transfer-Encoding: quoted-printable

Look at the bridge. Thursday at 3 works for=20
me.


--Apple-Mail-77
Content-Type: image/png;
\tname=IMG_0412.png
Content-Disposition: inline;
\tfilename=IMG_0412.png
Content-Transfer-Encoding: base64

{encoded(PICTURE)}

--Apple-Mail-77
Content-Type: text/plain;
\tcharset=us-ascii
Content-Transfer-Encoding: 7bit



Sent from my iPhone
--Apple-Mail-77--
''')

IPHONE_BOLD = mail('''Content-Type: multipart/alternative; boundary=Apple-Mail-9
Content-Transfer-Encoding: 7bit
Mime-Version: 1.0 (1.0)


--Apple-Mail-9
Content-Type: text/plain;
\tcharset=utf-8
Content-Transfer-Encoding: quoted-printable

Thursday at 3 works.

--Apple-Mail-9
Content-Type: text/html;
\tcharset=utf-8
Content-Transfer-Encoding: quoted-printable

<html><head><meta http-equiv=3D"content-type" content=3D"text/html; charset=3D=
utf-8"></head><body dir=3D"auto">Thursday <b>at 3</b> works.</body></html>=

--Apple-Mail-9--
''')

GMAIL_PLAIN = mail('''MIME-Version: 1.0
Content-Type: text/plain; charset="UTF-8"
Content-Transfer-Encoding: quoted-printable

Hello Dana,

Thursday at 3 works for me, and if the weather is as good as last week we
could take the old road over the bridge. =E2=80=94 Priya

''')

GMAIL_BOLD = mail('''MIME-Version: 1.0
Content-Type: multipart/alternative; boundary="00000000000003d6"

--00000000000003d6
Content-Type: text/plain; charset="UTF-8"

Hello *Dana*

-- 
Priya Nair
nair.example <http://nair.example>

--00000000000003d6
Content-Type: text/html; charset="UTF-8"
Content-Transfer-Encoding: quoted-printable

<div dir=3D"ltr"><div>Hello <b>Dana</b></div><div><br></div><span class=3D"gm=
ail_signature_prefix">-- </span><br><div dir=3D"ltr" class=3D"gmail_signature=
" data-smartmail=3D"gmail_signature"><div dir=3D"ltr">Priya Nair=C2=A0<div><d=
iv><a href=3D"http://nair.example" target=3D"_blank">nair.example</a></div><d=
iv><br></div></div></div></div></div>

--00000000000003d6--
''')

GMAIL = mail(f'''MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="000000000000c1"

--000000000000c1
Content-Type: multipart/related; boundary="000000000000c2"

--000000000000c2
Content-Type: multipart/alternative; boundary="000000000000c3"

--000000000000c3
Content-Type: text/plain; charset="UTF-8"

Hello Dana, *Thursday* at 3 works, and if the weather is as good as last
week we go.
[image: bridge.png]

--000000000000c3
Content-Type: text/html; charset="UTF-8"
Content-Transfer-Encoding: quoted-printable

<div dir=3D"ltr">Hello Dana, <b>Thursday</b> at 3 works, and if the weather is=
 as good as last week we go.<div><img src=3D"cid:ii_1" alt=3D"bridge.png" wid=
th=3D"472"><br></div><div>See <a href=3D"https://bridges.example/a?b=3D1&amp;c=
=3D2">the map</a></div><div style=3D"display:none">hidden words</div></div>

--000000000000c3--
--000000000000c2
Content-Type: image/png; name="bridge.png"
Content-Disposition: inline; filename="bridge.png"
Content-Transfer-Encoding: base64
Content-ID: <ii_1>
X-Attachment-Id: ii_1

{encoded(PICTURE)}
--000000000000c2--
--000000000000c1
Content-Type: application/pdf; name="form.pdf"
Content-Disposition: attachment; filename="form.pdf"
Content-Transfer-Encoding: base64

{encoded(FORM)}
--000000000000c1--
''')

EACH = {"MAIL": MAIL, "MAIL_OBJECT": MAIL_OBJECT, "MAIL_FILES": MAIL_FILES, "IPHONE_PICTURE": IPHONE_PICTURE,
        "IPHONE": IPHONE, "IPHONE_BOLD": IPHONE_BOLD, "GMAIL_PLAIN": GMAIL_PLAIN, "GMAIL_BOLD": GMAIL_BOLD, "GMAIL": GMAIL}


def draft(body=MAIL, subject="Re: Lunch", id="0F7C2A1B-5D3E@example.com", sender="Priya Nair <you@example.com>",
          to="To: Dana Whitlock <dana@example.org>\nBcc: kit@example.net\n",
          more="In-Reply-To: <lunch@example.org>\nReferences: <first@example.org> <lunch@example.org>\n"):
    """A draft from its first line on, with two of the lines by which Apple's Mail knows one."""
    return mail(f"From: {sender}\n{to}Subject: {subject}\nX-Apple-Base-Url: x-msg://7/\n"
                f"X-Uniform-Type-Identifier: com.apple.mail-draft\nMessage-Id: <{id}>\n"
                f"Date: Sat, 09 Jan 2027 14:20:00 +0100\n{more}") + body


def alternative(*versions, kind="alternative"):
    """A container with parts, each as (what it is, its text)."""
    return mail(f"Content-Type: multipart/{kind}; boundary=zz\n\n" + "".join(
        f"--zz\nContent-Type: {kind}\n\n{text}\n" for kind, text in versions) + "--zz--\n")


def leaf(kind, data, name=None, cid=None):
    """A part from its first line on. With a name it's a file, and with a `cid` a picture that a text can show."""
    data = data if isinstance(data, bytes) else data.encode("utf-8")
    return mail("".join(f"{line}\n" for line in (
        f"Content-Type: {kind}", "Content-Transfer-Encoding: base64", cid and f"Content-ID: <{cid}>",
        name and f'Content-Disposition: {"inline" if cid else "attachment"}; filename="{name}"') if line)
        + f"\n{encoded(data)}\n")


def several(kind, *inner, more=""):
    """A container with parts, each from its first line on."""
    mark = f"b{sum(map(len, inner))}"  # another one than that of a container in it
    return (mail(f"Content-Type: multipart/{kind}; boundary={mark}{more}\n\n")
            + b"".join(mail(f"--{mark}\n") + part + b"\r\n" for part in inner) + mail(f"--{mark}--\n"))


def html(source, charset="utf-8"):
    return leaf(f"text/html; charset={charset}", source.encode(charset) if isinstance(source, str) else source)


def text(words):
    return leaf("text/plain; charset=utf-8", words)


# More people than the one that a forward goes to, and lines that it can't have.
TOP = mail("""Received: from mx.corner-books.example by mx.example.com; Sat, 9 Jan 2027 13:20:00 +0000
From: Corner Books <letters@corner-books.example>
Reply-To: orders@corner-books.example
To: Priya Nair <you@example.com>, kit@example.net
Cc: Sam Lee <sam@mail.example>
Bcc: tobias@example.net
Subject: Books for cold evenings
Message-ID: <books@corner-books.example>
Date: Sat, 9 Jan 2027 14:20:00 +0100
""")
PAGE = html("""<!DOCTYPE html><html><head><style>p{color:#800}</style></head><body bgcolor="#f4f4f4"><p>Three
<b>books</b> for you &amp; yours.</p><p style="display:none">Hidden line</p><img src="cid:cover" alt="Cover"><img
width="1" src="https://corner-books.example/x.png"></body></html>""")
WORDS = text("Three books for you & yours.\n")
COVER = leaf("image/png", PICTURE, "cover.png", "cover")
INVOICE = leaf("application/pdf", FORM, "invoice.pdf")
ENTRY = leaf("text/calendar; method=REQUEST", "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
ENTRY_FILE = leaf("application/ics", "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", "invite.ics")
OLD_EMAIL = mail("""Content-Type: message/rfc822
Content-Disposition: attachment; filename="old.eml"

From:Tobias <tobias@example.net>
Subject: Old

Old text
""")
INVITATION = several("mixed", several("alternative", WORDS, several("related", PAGE, COVER), ENTRY), INVOICE)
RECEIVED = {name: TOP + mail("MIME-Version: 1.0\n") + body for name, body in {
    "html": PAGE,
    "two versions": several("alternative", WORDS, PAGE),
    "picture": several("related", PAGE, COVER),
    "pdf": several("mixed", several("alternative", WORDS, PAGE), INVOICE),
    "picture, calendar and pdf": INVITATION,
    "mixed of one": several("mixed", PAGE),
    "related of one": several("related", several("alternative", WORDS, PAGE)),
    "invitation": several("mixed", several("alternative", WORDS, PAGE, ENTRY), ENTRY_FILE),
    "invitation without a word": several("alternative", text("\n"), ENTRY),
    "invitation with empty html": several("alternative", text("\n"), html("<div>&nbsp;</div>"), ENTRY),
    "invitation as a file, without a word": several("mixed", several("alternative", text(""), ENTRY), ENTRY_FILE),
    "signed": several("signed", several("alternative", WORDS, PAGE), leaf(
        "application/pkcs7-signature", b"signature", "smime.p7s"), more="; micalg=sha-256"),
    "amp": several("alternative", WORDS, leaf("text/x-amp-html", "<p>amp</p>"), PAGE),
    "two html versions": several("alternative", WORDS, html("<p>Other words</p>"), PAGE),
    "two html versions, one with a picture": several("alternative", WORDS, several(
        "related", html('<p>Other words</p><img src="cid:cover">'), COVER), PAGE),
    "pdf in a version": several("alternative", several("mixed", WORDS, INVOICE), PAGE),
    "two html parts": several("mixed", PAGE, html("<p>Second</p>")),
    "pdf as a version": several("alternative", text(""), INVOICE),
    "pdf and calendar as versions": several("alternative", INVOICE, ENTRY),
    "html is a picture": several("alternative", text("Our winter sale.\n"), html(
        '<html><body><img src="https://corner-books.example/a.png"></body></html>')),
    "html is empty": several("alternative", text("Our winter sale.\n"), html("<html><body></body></html>")),
    "attached email": several("mixed", PAGE, OLD_EMAIL),
    "text around a video": several("mixed", text("Look:\n"), leaf("video/mp4", b"video", "v.mp4"), text(
        "Sent from my phone\n")),
    "pdf alone": INVOICE,
    "pdf in mixed": several("mixed", INVOICE),
    "picture alone": leaf("image/png", PICTURE),
    "nothing": b"\r\n",
    "no parts": mail("Content-Type: multipart/mixed; boundary=gone\n\nNo parts here\n"),
    "plain": mail("Content-Type: text/plain; charset=utf-8; format=flowed; delsp=yes\nContent-Transfer-Encoding: 8bit"
                  "\n\nHello \nthere, café.\n"),
    "plain latin-1": leaf("text/plain; charset=iso-8859-1", b"Un caf\xe9.\r\n"),
    "plain indented": text("        WEEKLY DIGEST\n\nhello"),
    "plain after a tab": text("\thello\n"),
    "plain after a space line": text(" \nhello"),
    "plain after a hard space": text("\u00a0hello"),
    "latin-1": html("<html><body><p>Un café.</p></body></html>", "iso-8859-1"),
    "shift-jis": html("<html><head><meta charset=shift_jis></head><body>本の知らせ</body></html>", "shift_jis"),
    "another set in meta": html("<html><head><meta charset=utf-8></head><body>本の知らせ</body></html>", "iso-2022-jp"),
    "utf-16": html("<html><body>Hé</body></html>", "utf-16"),
    "unknown set": html(b"<html><body>H\xc3\xa9</body></html>", "x-none"),
    "wrong bytes": html(b"<html><body>Caf\xe9 and more</body></html>"),
    "open tags": html("<html><body><table><tr><td>Never <b>closed"),
    "body in a comment": html('<html><head></head><!--[if mso]><body class="mso"><![endif]--><!--[if !mso]><!-->'
                              '<body style="background:#efe"><!--<![endif]--><p>Words</p></body></html>'),
    "two bodies": html('<body class="a"><p>One</p></body><body class="b"><p>Two</p></body>'),
    "no body": html("<title>Letter</title><!-- <body> --><div>Words</div>"),
    "words before the body": html('Look inside<title>Books</title><!DOCTYPE html><html><head></head><body '
                                  'class="a"><p>Words</p></body></html>'),
    "pre": html("<html>\n<head>\n</head>\n<body>\n<pre>a\n  b</pre></body></html>"),
    "no width": html("<body>&#8203;<div>Hello</div>"),
    "no width in a block": html("<div>&#8203;</div><div>Hello</div>"),
    "byte order mark": html("<body>\ufeff<p>Hello</p>"),
    "soft hyphen": html("<body>&shy;<p>Hello</p>"),
    "hard space for a picture": html('<body><img src="https://corner-books.example/a.png" alt="&nbsp;"><p>Hello</p>'),
}.items()}
RECEIVED["no mime"] = TOP + b"\r\nbackup: done\r\n"
