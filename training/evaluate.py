"""Mesure un modèle entraîné sur un jeu JSONL. N'affiche que des mesures.

    uv run --group model python training/evaluate.py <dossier du modèle> <fichier .jsonl>
"""

import argparse
import json
from pathlib import Path

import torch

from email_segmenter.metrics import Scores
from email_segmenter.model import Segmenter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    torch.set_num_threads(args.threads)
    segmenter = Segmenter(str(args.model))
    scores = Scores()
    with open(args.data, encoding="utf-8") as f:
        for line in f:
            example = json.loads(line)
            scores.add(example["lines"], example["labels"], segmenter.predict(example["lines"]))
    print(json.dumps(scores.result(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
