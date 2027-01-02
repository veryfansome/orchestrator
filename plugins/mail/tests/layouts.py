"""Made-up drafts as mail apps lay them out, each from its first line on how it's written. MAIL and MAIL_OBJECT are like
what Apple's Mail on the Mac saved, IPHONE_PICTURE like what it did on a phone, and GMAIL_PLAIN and GMAIL_BOLD like what
Gmail's website did. The others are from memory."""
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
