"""Mesures du découpage : étiquettes par ligne, corps, coupures entre messages."""

from collections import Counter

from email_segmenter.lines import LABELS


def message_starts(lines: list[str], labels: list) -> list[int]:
    """Index des lignes où un message commence : la première, puis chaque début d'en-tête."""
    starts = [0] if lines else []
    previous = None
    for i, (line, label) in enumerate(zip(lines, labels)):
        if not line:
            continue
        if label == "ENTETE" and previous not in (None, "ENTETE"):
            starts.append(i)
        previous = label
    return starts


class Scores:
    """Cumule les comptes sur un jeu. Une ligne vide ou sans étiquette de référence ne compte pas."""

    def __init__(self) -> None:
        self.counts: Counter = Counter()

    def add(self, lines: list[str], gold: list, predicted: list) -> None:
        exact = True
        for line, g, p in zip(lines, gold, predicted):
            if not line or g is None:
                continue
            self.counts["lignes"] += 1
            self.counts[f"ref_{g}"] += 1
            self.counts[f"pred_{p}"] += 1
            if g == p:
                self.counts["justes"] += 1
                self.counts[f"ok_{g}"] += 1
            else:
                exact = False
        self.counts["emails"] += 1
        self.counts["emails_exacts"] += exact
        if all(g is not None for line, g in zip(lines, gold) if line):
            ref = set(message_starts(lines, gold))
            pred = set(message_starts(lines, predicted))
            self.counts["coupures_ref"] += len(ref) - 1
            self.counts["coupures_pred"] += len(pred) - 1
            self.counts["coupures_ok"] += len(ref & pred) - 1

    def result(self) -> dict:
        c = self.counts

        def ratio(a: str, b: str) -> float | None:
            return round(c[a] / c[b], 4) if c[b] else None

        def f1(ok: str, pred: str, ref: str) -> dict:
            p, r = ratio(ok, pred), ratio(ok, ref)
            f = round(2 * p * r / (p + r), 4) if p and r else (0.0 if p is not None and r is not None else None)
            return {"precision": p, "rappel": r, "f1": f}

        return {
            "emails": c["emails"],
            "lignes": c["lignes"],
            "lignes_justes": ratio("justes", "lignes"),
            "emails_exacts": ratio("emails_exacts", "emails"),
            # Corps complet = rappel du corps ; corps propre = précision du corps.
            **{label: f1(f"ok_{label}", f"pred_{label}", f"ref_{label}") for label in LABELS},
            "coupures": {"reference": c["coupures_ref"], **f1("coupures_ok", "coupures_pred", "coupures_ref")},
        }
