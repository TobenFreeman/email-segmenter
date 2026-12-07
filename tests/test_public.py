import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "public"))

from annotate import Refused, check_draft, quote_depths, to_labels, to_prompt, top_posted  # noqa: E402
from fetch_lists import citation_kind, is_french, mhonarc_text, month_of, parse_mhonarc, parse_pipermail, pick, reason_to_drop  # noqa: E402

PIPERMAIL = """From jeanne.martin at exemple.test  Mon Mar  2 10:00:00 2020
From: jeanne.martin at exemple.test (Jeanne Martin)
Date: Mon, 2 Mar 2020 10:00:00 +0100
Subject: [Liste] =?utf-8?q?Question_sur_les_b=C3=A2timents?=
Message-ID: <abc@exemple.test>

Bonjour,

Est-ce que quelqu'un sait comment on trace les bâtiments ?

Merci
-------------- section suivante --------------
Une pièce jointe HTML a été nettoyée...
URL: <http://exemple.test/attachment.html>

From paul.durand at exemple.test  Tue Mar  3 11:00:00 2020
From: paul.durand at exemple.test (Paul Durand)
Date: Tue, 3 Mar 2020 11:00:00 +0100
Subject: Re: [Liste] Question
In-Reply-To: <abc@exemple.test>
References: <abc@exemple.test>
Message-ID: <def@exemple.test>

Il faut utiliser le cadastre.

Le 02/03/2020 à 10:00, Jeanne Martin a écrit :
> Bonjour,
> Est-ce que quelqu'un sait ?
""".encode()


def test_pipermail_messages_headers_and_scrubbed_attachment():
    messages = parse_pipermail(PIPERMAIL)
    assert len(messages) == 2
    first, second = messages
    assert first["message_id"] == "abc@exemple.test"
    assert first["subject"] == "[Liste] Question sur les bâtiments"
    assert first["source"].rstrip().endswith("Merci")  # la note de l'archive est retirée
    assert second["references"] == ["abc@exemple.test", "abc@exemple.test"]
    assert month_of(second["date"]) == "2020-03"


def test_citation_kind_text():
    assert citation_kind("text", "Bonjour,\nUne question.\n") == "aucune"
    top = "Il faut le cadastre.\n\nLe 02/03/2020, Jeanne a écrit :\n> Bonjour,\n> Une question ?\n"
    assert citation_kind("text", top) == "en_haut"
    inline = "Le 02/03/2020, Jeanne a écrit :\n> Une question ?\nUne réponse.\nEt une autre.\nEncore une.\n> Suite ?\nOui.\n"
    assert citation_kind("text", inline) == "entremelee"
    with_footer = top + "_______________________________________________\nListe\nliste@exemple.test\nUn lien\n"
    assert citation_kind("text", with_footer) == "en_haut"


def test_citation_kind_html():
    html = "<div>Oui, ça marche.</div><div>Le 2 mars, Jeanne a écrit :</div><blockquote><div>Ça marche ?</div></blockquote>"
    assert citation_kind("html", html) == "en_haut"


def test_language_and_drops():
    assert is_french("Bonjour, je ne sais pas si vous avez reçu le fichier pour la réunion.")
    assert not is_french("Hi all, I would like to know if this is the right way to do it with the tool.")
    assert not is_french("Hallo, ik weet niet of dat het juiste is voor de kaart van het dorp.")
    empty = {"format": "text", "source": "> seulement une citation\n", "subject": ""}
    assert reason_to_drop(empty) == "vide"
    long = {"format": "text", "source": "ligne de texte ici\n" * 601, "subject": ""}
    assert reason_to_drop(long) == "trop_long"


def test_mhonarc_text_restores_quotes_and_flowed_lines():
    body = (
        '<pre style="margin: 0em;">\nBonjour,\n\nLe 18/01/2022, Seb a &#xE9;crit&#xA0;:\n</pre>'
        '<blockquote><pre style="margin: 0em;">\nUne question\nsur deux lignes.\n</pre></blockquote>'
        "<tt>Une r&#xE9;ponse coup&#xE9;e \n</tt><tt>en deux.\n</tt>"
        '<pre style="margin: 0em;">\n-- \nSeb\n</pre>'
    )
    assert mhonarc_text(body).split("\n") == [
        "Bonjour,", "", "Le 18/01/2022, Seb a écrit\xa0:", "> Une question", "> sur deux lignes.",
        "Une réponse coupée en deux.", "--", "Seb", "",
    ]


def test_parse_mhonarc_keeps_html_and_drops_attachment_note():
    page = (
        "<!--X-Subject: Re: essai -->\n<!--X-Date: Wed,  1 Oct 2025 19:43:25 +0000 (UTC) -->\n"
        "<!--X-Message-Id: m2&#45;b@exemple.test -->\n<!--X-Reference: m1@exemple.test -->\n<!--X-Head-End-->\n"
        "<html><body><!--X-Body-of-Message-->\n<p>Bonjour</p><div>Texte</div>"
        '<p><strong>Attachment:\n<a href="pgp1.pgp"><tt>signature.asc</tt></a></strong><br>\n<em>Description:</em> PGP</p>'
        "\n<!--X-Body-of-Message-End--></body></html>"
    )
    message = parse_mhonarc(page)
    assert message["format"] == "html"
    assert message["message_id"] == "m2-b@exemple.test"
    assert message["references"] == ["m1@exemple.test"]
    assert "signature.asc" not in message["source"]
    assert month_of(message["date"]) == "2025-10"


def test_pick_follows_citation_shares():
    candidates = [{"id": f"{kind}{i}", "citation": kind} for kind in ("aucune", "en_haut", "entremelee") for i in range(50)]
    import random

    chosen = pick(candidates, 20, random.Random(0))
    kinds = [c["citation"] for c in chosen]
    assert len(chosen) == 20 and kinds.count("entremelee") == 2


LINES = ["Merci, c'est réglé.", "", "Paul", "Le 2 mars, Jeanne a écrit :", "> Bonjour,", "> Une question ?", "> Jeanne"]


def answer(*messages: dict) -> dict:
    empty = {"entete": None, "salutation": None, "corps": None, "signature": None}
    return {"inclassable": False, "messages": [empty | m for m in messages]}


def test_to_labels_valid_answer_and_blank_lines():
    labels, starts = to_labels(LINES, answer({"corps": [1, 1], "signature": [3, 3]}, {"entete": [4, 4], "salutation": [5, 5], "corps": [6, 6], "signature": [7, 7]}))
    assert labels == ["CORPS", "CORPS", "SIGNATURE", "ENTETE", "SALUTATION", "CORPS", "SIGNATURE"]
    assert starts == [1, 4]


@pytest.mark.parametrize(
    "bad",
    [
        answer({"corps": [1, 3]}, {"entete": [3, 4], "corps": [5, 7]}),  # chevauchement
        answer({"corps": [1, 3]}, {"entete": [4, 4], "corps": [5, 8]}),  # hors de l'email
        answer({"corps": [1, 3]}, {"corps": [4, 7]}),  # message cité sans en-tête
        answer({"corps": [1, 1]}, {"entete": [4, 4], "corps": [5, 7]}),  # ligne 3 oubliée
        answer({"signature": [1, 1], "corps": [3, 3]}, {"entete": [4, 4], "corps": [5, 7]}),  # désordre
        answer({"entete": [1, 3]}, {"entete": [4, 4], "corps": [5, 7]}),  # deux en-têtes collés
        {"inclassable": False, "messages": []},
        {"messages": "x"},
    ],
)
def test_to_labels_refuses_answers_out_of_rules(bad):
    with pytest.raises(Refused):
        to_labels(LINES, bad)


def test_quote_depths_and_prompt():
    example = {
        "format": "html",
        "source": "<div>Oui.</div><div>Jeanne a écrit :</div><blockquote>Ligne un<br>ligne deux<blockquote><p>Plus ancien</p></blockquote></blockquote>",
    }
    from email_segmenter.lines import html_to_lines

    lines = html_to_lines(example["source"])
    depths = quote_depths(example, lines)
    assert depths == [0, 0, 1, 1, 2]
    prompt = to_prompt(lines + ["x" * 300, ""], depths + [0, 0]).split("\n")
    assert prompt[2] == "3| > Ligne un" and prompt[4] == "5| > > Plus ancien"
    assert prompt[5] == "6| " + "x" * 240 + "…" and prompt[6] == "7|"


def test_quoted_blank_lines_are_free_and_bottom_posting_is_caught():
    lines = ["Merci.", "", "Le 2 mars, Jeanne a écrit :", "> Bonjour,", ">", "> Une question ?", "Oui, voici la réponse."]
    labels, starts = to_labels(lines, answer({"corps": [1, 1]}, {"entete": [3, 3], "salutation": [4, 4], "corps": [6, 7]}))
    assert labels[4] == "SALUTATION"  # « > » seul suit la section d'avant
    assert not top_posted(lines, [0] * len(lines), labels, starts)
    good = lines[:6]
    labels, starts = to_labels(good, answer({"corps": [1, 1]}, {"entete": [3, 3], "salutation": [4, 4], "corps": [6, 6]}))
    assert top_posted(good, [0] * len(good), labels, starts)
    quoted_in_first = ["> Une question ?", "Oui."]
    assert not top_posted(quoted_in_first, [0, 0], ["CORPS", "CORPS"], [1])


def test_draft_must_match_first_words_and_bounds():
    labels = ["CORPS", "CORPS", "SIGNATURE", "ENTETE", "SALUTATION", "CORPS", "SIGNATURE"]
    check_draft(LINES, ["1 C Merci,", "3 G Paul", "4 E Le", "5 S Bonjour", "6 C Une", "7 G Jeanne"], labels)
    with pytest.raises(Refused):
        check_draft(LINES, ["1 C Merci,", "3 G Le", "4 E Bonjour"], labels)  # décalé d'une ligne
    with pytest.raises(Refused):
        check_draft(LINES, ["3 C Paul"], labels)  # lettre contraire aux bornes
    with pytest.raises(Refused):
        check_draft(LINES, "1C 3G", labels)
