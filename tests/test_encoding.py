from email_segmenter.encoding import merge, windows
from email_segmenter.metrics import Scores, message_starts

CLS, MARK = 1, 2


def test_one_window_puts_a_marker_before_each_line_and_cuts_long_lines():
    (window,) = windows([[10, 11], [], [12, 13, 14, 15]], CLS, MARK, max_tokens=32, max_line_tokens=3)
    assert window.input_ids == [CLS, MARK, 10, 11, MARK, MARK, 12, 13, 14]
    assert window.positions == [1, 4, 5]


def test_long_email_gives_overlapping_windows_and_merge_covers_every_line():
    lines = [[10 + i] for i in range(20)]
    wins = windows(lines, CLS, MARK, max_tokens=13, max_line_tokens=4, overlap=4)
    assert [w.start for w in wins] == [0, 2, 4, 6, 8, 10, 12, 14]
    predictions = [[(k, w.start + i) for i in range(len(w.positions))] for k, w in enumerate(wins)]
    merged = merge(wins, predictions, overlap=4)
    assert [line for _, line in merged] == list(range(20))
    # Dans un recouvrement, les deux premières lignes d'une fenêtre viennent de la fenêtre d'avant.
    assert merged[2][0] == 0 and merged[4][0] == 1


def test_message_starts_and_scores():
    lines = ["Bonjour", "Texte", "", "De : A", "Date : B", "Suite"]
    gold = ["SALUTATION", "CORPS", "CORPS", "ENTETE", "ENTETE", "CORPS"]
    assert message_starts(lines, gold) == [0, 3]

    scores = Scores()
    scores.add(lines, gold, gold)
    scores.add(lines, gold, ["SALUTATION", "CORPS", "CORPS", "CORPS", "CORPS", "CORPS"])
    result = scores.result()
    assert result["emails_exacts"] == 0.5
    assert result["lignes_justes"] == 0.8
    assert result["coupures"] == {"reference": 2, "precision": 1.0, "rappel": 0.5, "f1": 0.6667}
    assert result["CORPS"]["rappel"] == 1.0
