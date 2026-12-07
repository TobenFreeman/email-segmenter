"""Lignes d'un email -> fenêtres de tokens pour l'encodeur, et retour des fenêtres aux lignes.

Chaque ligne commence par un token marqueur ; l'encodeur classe la ligne à la position de ce
marqueur. Une ligne longue est coupée : son début suffit à la reconnaître. Un email trop long pour
une fenêtre se lit en plusieurs fenêtres qui se recouvrent.
"""

from dataclasses import dataclass

MAX_LINE_TOKENS = 48
MAX_TOKENS = 2048
OVERLAP = 8


@dataclass
class Window:
    start: int  # index de la première ligne de la fenêtre
    input_ids: list[int]
    positions: list[int]  # position du marqueur de chaque ligne dans `input_ids`


def windows(
    line_ids: list[list[int]],
    cls_id: int,
    marker_id: int,
    max_tokens: int = MAX_TOKENS,
    max_line_tokens: int = MAX_LINE_TOKENS,
    overlap: int = OVERLAP,
) -> list[Window]:
    if max_line_tokens + 2 > max_tokens:
        raise ValueError("une ligne coupée doit tenir dans une fenêtre")
    out: list[Window] = []
    i = 0
    while i < len(line_ids):
        window = Window(i, [cls_id], [])
        j = i
        while j < len(line_ids):
            ids = line_ids[j][:max_line_tokens]
            if len(window.input_ids) + 1 + len(ids) > max_tokens:
                break
            window.positions.append(len(window.input_ids))
            window.input_ids += [marker_id, *ids]
            j += 1
        out.append(window)
        if j >= len(line_ids):
            break
        i = max(j - overlap, i + 1)
    return out


def merge(wins: list[Window], predictions: list[list], overlap: int = OVERLAP) -> list:
    """Une prédiction par ligne. Dans un recouvrement, chaque fenêtre garde les lignes loin de son bord."""
    total = max((w.start + len(w.positions) for w in wins), default=0)
    out: list = [None] * total
    covered = 0
    for window, preds in zip(wins, predictions):
        skip = min(overlap // 2, max(covered - window.start, 0)) if covered else 0
        for k, pred in enumerate(preds):
            if k >= skip:
                out[window.start + k] = pred
        covered = window.start + len(preds)
    return out
