"""Décrit un jeu et, avec un modèle, ses erreurs. N'affiche que des comptes, jamais de contenu.

    uv run --group model python training/diagnose.py <fichier .jsonl> [--model <dossier du modèle>]

Les lignes sont rangées dans des familles par des motifs fixes (champ d'en-tête, téléphone, lien…).
Aucun mot du jeu ne sort : seulement le nombre de lignes par famille, par section et par erreur.
"""

import argparse
import json
import re
import statistics
from collections import Counter
from pathlib import Path

FAMILIES = (
    ("cite_chevron", re.compile(r"^>")),
    ("champ_entete", re.compile(r"^\**(De|From|Envoy[ée]|Sent|Date|[ÀA]|To|Cc|Cci|Bcc|Objet|Subject|Pour|Sujet|Répondre à|Reply-To|Von|Gesendet|An|Betreff|Da|Inviato|Oggetto|Para|Enviado|Asunto|Assunto)\**\s*:", re.I)),
    ("a_ecrit", re.compile(r"(a\s+écrit|wrote|schrieb|escribió|ha scritto|escreveu)\s*:?\s*$", re.I)),
    ("separateur", re.compile(r"^[-_=*#~\s]{4,}$|Message d'origine|Original Message|transf[ée]r[ée]|Forwarded|Mail original|réexpédié", re.I)),
    ("mobile", re.compile(r"Envoy[ée] (de|depuis|à partir)|Sent from|Obtenir Outlook|Télécharge[rz] Outlook|Get Outlook", re.I)),
    ("image", re.compile(r"\[cid:|\[image|<image|\.(png|jpe?g|gif)\b", re.I)),
    ("telephone", re.compile(r"(\+\d{2}|\b0\d)[ .\-]?(\(0\))?\d?[ .\-]?\d{2}[ .\-]?\d{2}[ .\-]?\d{2}[ .\-]?\d{2}")),
    ("adresse_mail", re.compile(r"[\w.\-]+@[\w\-]+\.\w+")),
    ("lien", re.compile(r"https?://|www\.", re.I)),
    ("code_postal", re.compile(r"\b\d{5}\b\s+\S")),
    ("politesse", re.compile(r"^(bien |très |tres )?(cordialement|cdlt|cdt|salutations|sincèrement|bonne (journée|soirée|réception|fin)|bien à (vous|toi)|merci|regards|best|kind|respectueusement|amicalement|à bientôt|a bientot)", re.I)),
    ("appel", re.compile(r"^(bonjour|bonsoir|salut|hello|hi|dear|madame|monsieur|cher|chère|coucou|re\b)", re.I)),
    ("puce", re.compile(r"^(\-|\*|•|·|\d+[.)])\s")),
    ("majuscules", re.compile(r"^[^a-zà-ÿ]{6,}$")),
)


def family(line: str) -> str:
    for name, pattern in FAMILIES:
        if pattern.search(line):
            return name
    words = len(line.split())
    if len(line) > 300:
        return "tres_longue"
    if words <= 3:
        return "courte_1_3_mots"
    if words <= 8:
        return "moyenne_4_8_mots"
    return "phrase"


def quantiles(values: list[int]) -> dict:
    if not values:
        return {}
    ordered = sorted(values)

    def at(q: float) -> int:
        return ordered[min(len(ordered) - 1, int(q * len(ordered)))]

    return {"n": len(ordered), "moy": round(statistics.fmean(ordered), 1), "p50": at(0.5), "p90": at(0.9), "p99": at(0.99)}


def spans(example: dict) -> list[tuple[int, int]]:
    starts = [s - 1 for s in example.get("message_starts") or [1]]
    stops = starts[1:] + [len(example["lines"])]
    return list(zip(starts, stops))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("data", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    segmenter = None
    if args.model:
        import torch

        from email_segmenter.model import Segmenter

        torch.set_num_threads(args.threads)
        segmenter = Segmenter(str(args.model))

    flags: Counter = Counter()
    by_label: Counter = Counter()
    fam_by_label: Counter = Counter()
    messages_per_email: Counter = Counter()
    section_lines: dict[str, list[int]] = {}
    lines_per_email: list[int] = []
    chars: dict[str, list[int]] = {}
    shapes: Counter = Counter()
    entete_blocks: Counter = Counter()
    confusion: Counter = Counter()
    errors_family: Counter = Counter()
    errors_where: Counter = Counter()
    by_rank: Counter = Counter()
    exact_by_messages: Counter = Counter()

    with open(args.data, encoding="utf-8") as f:
        for raw in f:
            example = json.loads(raw)
            lines, labels = example["lines"], example["labels"]
            flags["emails"] += 1
            for key in ("complete", "unclassifiable", "truncated"):
                flags[key] += bool(example.get(key))
            flags["format_" + example.get("format", "html")] += 1
            lines_per_email.append(len(lines))
            message_spans = spans(example)
            messages_per_email[min(len(message_spans), 8)] += 1
            predicted = segmenter.predict(lines) if segmenter else None
            exact = True
            for rank, (start, stop) in enumerate(message_spans):
                counts: Counter = Counter()
                block = 0
                for i in range(start, stop):
                    line, label = lines[i], labels[i]
                    if not line:
                        continue
                    if label is None:
                        flags["lignes_sans_etiquette"] += 1
                        continue
                    counts[label] += 1
                    by_label[label] += 1
                    fam = family(line)
                    fam_by_label[f"{label} {fam}"] += 1
                    chars.setdefault(label, []).append(len(line))
                    block += label == "ENTETE"
                    if predicted is not None:
                        slot = "message_du_haut" if rank == 0 else "messages_cites"
                        by_rank[f"{slot} lignes"] += 1
                        if predicted[i] == label:
                            by_rank[f"{slot} justes"] += 1
                        else:
                            exact = False
                            confusion[f"{label} -> {predicted[i]}"] += 1
                            errors_family[f"{label} -> {predicted[i]} | {fam}"] += 1
                            third = min(2, 3 * (i - start) // max(1, stop - start))
                            errors_where[f"{slot} {('debut', 'milieu', 'fin')[third]} | {label} -> {predicted[i]}"] += 1
                for label, count in counts.items():
                    section_lines.setdefault(label, []).append(count)
                shape = "".join(letter for letter, name in zip("ESCG", ("ENTETE", "SALUTATION", "CORPS", "SIGNATURE")) if counts[name])
                shapes[("haut " if rank == 0 else "cite ") + (shape or "vide")] += 1
                if block:
                    entete_blocks[min(block, 8)] += 1
            if predicted is not None:
                bucket = min(len(message_spans), 4)
                exact_by_messages[f"{bucket} messages emails"] += 1
                exact_by_messages[f"{bucket} messages exacts"] += exact

    total = sum(by_label.values())
    report = {
        "jeu": dict(flags),
        "lignes_par_email": quantiles(lines_per_email),
        "messages_par_email (8 = 8 et plus)": dict(sorted(messages_per_email.items())),
        "part_des_lignes": {k: round(v / total, 4) for k, v in sorted(by_label.items())},
        "lignes_par_section_et_message": {k: quantiles(v) for k, v in sorted(section_lines.items())},
        "caracteres_par_ligne": {k: quantiles(v) for k, v in sorted(chars.items())},
        "formes_de_message (E S C G)": dict(shapes.most_common(24)),
        "lignes_par_bloc_entete (8 = 8 et plus)": dict(sorted(entete_blocks.items())),
        "familles_par_section": {
            label: {k.split(" ", 1)[1]: round(v / by_label[label], 3) for k, v in fam_by_label.most_common() if k.startswith(label + " ")}
            for label in sorted(by_label)
        },
    }
    if segmenter:
        report |= {
            "justesse_par_rang": {k: by_rank[k] for k in sorted(by_rank)},
            "emails_exacts_par_nombre_de_messages (4 = 4 et plus)": dict(sorted(exact_by_messages.items())),
            "confusions": dict(confusion.most_common()),
            "erreurs_par_famille": dict(errors_family.most_common(40)),
            "erreurs_par_position": dict(errors_where.most_common(30)),
        }
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
