from email_segmenter.messages import to_messages


def test_two_messages_with_four_sections():
    lines = ["Bonjour,", "Le devis est joint.", "Cordialement,", "De : Paul", "Date : lundi", "Bonjour,", "Merci."]
    labels = ["SALUTATION", "CORPS", "SIGNATURE", "ENTETE", "ENTETE", "SALUTATION", "CORPS"]
    assert to_messages(lines, labels) == [
        {"entete": None, "salutation": {"start": 1, "end": 1}, "corps": {"start": 2, "end": 2},
         "signature": {"start": 3, "end": 3}},
        {"entete": {"start": 4, "end": 5}, "salutation": {"start": 6, "end": 6},
         "corps": {"start": 7, "end": 7}, "signature": None},
    ]  # fmt: skip


def test_a_stray_label_inside_the_body_does_not_cut_it():
    lines = ["Bonjour,", "Un", "Deux", "Trois", "Quatre", "Paul"]
    labels = ["SALUTATION", "CORPS", "SIGNATURE", "CORPS", "CORPS", "SIGNATURE"]
    (message,) = to_messages(lines, labels)
    assert message["corps"] == {"start": 2, "end": 5}
    assert message["signature"] == {"start": 6, "end": 6}


def test_blank_lines_are_covered_and_empty_email_gives_nothing():
    lines = ["Bonjour,", "", "Texte", "", "Paul"]
    labels = ["SALUTATION", "CORPS", "CORPS", "SIGNATURE", "SIGNATURE"]
    (message,) = to_messages(lines, labels)
    covered = sorted(n for s in message.values() if s for n in range(s["start"], s["end"] + 1))
    assert covered == [1, 2, 3, 4, 5]
    assert to_messages([], []) == []
