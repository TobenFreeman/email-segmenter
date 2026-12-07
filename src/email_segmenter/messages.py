"""Étiquettes par ligne -> messages : quatre sections d'un seul tenant, dans l'ordre.

Le modèle étiquette chaque ligne seule ; il peut rendre un corps coupé par une ligne de signature.
Ici, chaque message reçoit le découpage en ordre (en-tête, salutation, corps, signature) qui
s'accorde avec le plus de lignes.
"""

from email_segmenter.lines import LABELS
from email_segmenter.metrics import message_starts

SECTIONS = ("entete", "salutation", "corps", "signature")


def _ordered(lines: list[str], labels: list[str]) -> list[int]:
    """Indice de section de chaque ligne, croissant, au plus près des étiquettes. Une ligne vide est libre."""
    n, k = len(lines), len(LABELS)
    score = [[0] * k for _ in range(n)]
    back = [[0] * k for _ in range(n)]
    for i in range(n):
        for s in range(k):
            best = max(range(s + 1), key=lambda p: score[i - 1][p]) if i else s
            gain = 1 if lines[i] and labels[i] == LABELS[s] else 0
            score[i][s] = (score[i - 1][best] if i else 0) + gain
            back[i][s] = best
    out = [0] * n
    s = max(range(k), key=lambda p: score[n - 1][p])
    for i in range(n - 1, -1, -1):
        out[i] = s
        s = back[i][s]
    return out


def to_messages(lines: list[str], labels: list[str]) -> list[dict]:
    """Messages de l'email. Les lignes se comptent à partir de 1, bornes incluses."""
    starts = message_starts(lines, labels)
    messages = []
    for m, start in enumerate(starts):
        stop = starts[m + 1] if m + 1 < len(starts) else len(lines)
        sections = _ordered(lines[start:stop], labels[start:stop])
        message: dict = {name: None for name in SECTIONS}
        for offset, s in enumerate(sections):
            line = start + offset + 1
            name = SECTIONS[s]
            if message[name] is None:
                message[name] = {"start": line, "end": line}
            else:
                message[name]["end"] = line
        messages.append(message)
    return messages
