from email_segmenter.cli import read_email, segment


class FakeSegmenter:
    """Étiquette les lignes d'après des règles simples : le test ne charge aucun modèle."""

    def predict(self, lines: list[str]) -> list[str]:
        labels, section = [], "CORPS"
        for line in lines:
            if line.endswith("a écrit :"):
                section = "ENTETE"
            elif line.startswith("Bonjour"):
                section = "SALUTATION"
            elif line.startswith("Cordialement"):
                section = "SIGNATURE"
            labels.append(section)
            if section in ("ENTETE", "SALUTATION"):
                section = "CORPS"
        return labels


HTML = (
    "<div>Bonjour Paul,</div><div>La facture est partie ce matin.</div><div>Cordialement,</div><div>Claire</div>"
    '<div class="gmail_quote"><div>Le lun. 3 mars 2025 à 10:12, Paul a écrit :</div>'
    "<blockquote>Bonjour,<br>Avez-vous envoyé la facture ?<br>Cordialement,<br>Paul</blockquote></div>"
)


def test_segment_rend_les_messages_du_plus_recent_au_plus_ancien():
    messages = segment(HTML, "html", FakeSegmenter())

    assert len(messages) == 2
    assert messages[0] == {
        "entete": None,
        "salutation": "Bonjour Paul,",
        "corps": "La facture est partie ce matin.",
        "signature": "Cordialement,\nClaire",
    }
    assert messages[1]["entete"] == "Le lun. 3 mars 2025 à 10:12, Paul a écrit :"
    assert messages[1]["corps"] == "Avez-vous envoyé la facture ?"


def test_segment_d_un_email_vide():
    assert segment("", "text", FakeSegmenter()) == []


def test_read_email_lit_la_partie_html_d_un_eml():
    raw = (
        b"From: a@exemple.example\r\nTo: b@exemple.example\r\nSubject: Test\r\nMIME-Version: 1.0\r\n"
        b'Content-Type: multipart/alternative; boundary="x"\r\n\r\n'
        b'--x\r\nContent-Type: text/plain; charset="utf-8"\r\n\r\nBonjour en texte\r\n'
        b'--x\r\nContent-Type: text/html; charset="utf-8"\r\n\r\n<div>Bonjour en HTML</div>\r\n--x--\r\n'
    )

    kind, content = read_email(raw, "message.eml")

    assert kind == "html"
    assert "Bonjour en HTML" in content


def test_read_email_devine_le_format_sans_extension():
    assert read_email(b"<div>Bonjour</div>")[0] == "html"
    assert read_email("Bonjour,\nÀ demain.".encode())[0] == "text"
