"""Entraîne l'encodeur sur le jeu préparé par `prepare.py`, et garde le meilleur modèle.

    uv run --group model python training/train.py <dossier du jeu> <dossier du modèle>

Le script prend le GPU s'il existe, sinon le CPU. Il n'affiche que des mesures, jamais de contenu.
"""

import argparse
import json
import random
import time
from pathlib import Path

import torch

from email_segmenter.lines import LABELS
from email_segmenter.metrics import Scores
from email_segmenter.model import BASE_MODEL, BASE_REVISION, Segmenter

IGNORED = -100


def load(path: Path, limit: int | None) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        examples = [json.loads(line) for line in f]
    return examples[:limit] if limit else examples


def to_features(segmenter: Segmenter, examples: list[dict]) -> list[tuple[list[int], list[int]]]:
    """Une paire (tokens, étiquettes) par fenêtre ; seule la position d'un marqueur porte une étiquette."""
    features = []
    for example in examples:
        for window in segmenter.windows(example["lines"]):
            labels = [IGNORED] * len(window.input_ids)
            for k, position in enumerate(window.positions):
                label = example["labels"][window.start + k]
                if label is not None:
                    labels[position] = LABELS.index(label)
            if any(label != IGNORED for label in labels):
                features.append((window.input_ids, labels))
    return features


def batches(features: list, max_tokens: int, rng: random.Random) -> list[list]:
    """Regroupe les fenêtres de longueur proche, sous un plafond de tokens avec le remplissage."""
    out, current, longest = [], [], 0
    for feature in sorted(features, key=lambda f: len(f[0])):
        longest_next = max(longest, len(feature[0]))
        if current and longest_next * (len(current) + 1) > max_tokens:
            out.append(current)
            current, longest_next = [], len(feature[0])
        current.append(feature)
        longest = longest_next
    if current:
        out.append(current)
    rng.shuffle(out)
    return out


def collate(batch: list, pad_id: int, device: torch.device) -> dict:
    width = max(len(ids) for ids, _ in batch)
    tensors = {
        "input_ids": torch.tensor([ids + [pad_id] * (width - len(ids)) for ids, _ in batch]),
        "attention_mask": torch.tensor([[1] * len(ids) + [0] * (width - len(ids)) for ids, _ in batch]),
        "labels": torch.tensor([labels + [IGNORED] * (width - len(labels)) for _, labels in batch]),
    }
    return {name: tensor.to(device) for name, tensor in tensors.items()}


def evaluate(segmenter: Segmenter, examples: list[dict]) -> dict:
    scores = Scores()
    for example in examples:
        scores.add(example["lines"], example["labels"], segmenter.predict(example["lines"]))
    return scores.result()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--base", default=BASE_MODEL)
    parser.add_argument("--revision", default=BASE_REVISION)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--batch-tokens", type=int, default=8192)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--limit", type=int, help="nombre d'emails par jeu, pour un essai court")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)

    segmenter = Segmenter(args.base, args.revision)
    train = load(args.data / "train.jsonl", args.limit)
    val = load(args.data / "val.jsonl", args.limit)
    features = to_features(segmenter, train)
    steps = args.epochs * len(batches(features, args.batch_tokens, random.Random(0)))
    optimizer = torch.optim.AdamW(segmenter.model.parameters(), lr=args.lr, weight_decay=0.01)
    warmup = max(1, steps // 10)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda s: (s + 1) / warmup if s < warmup else max(0.0, (steps - s) / (steps - warmup or 1))
    )
    print(json.dumps({"emails": len(train), "fenetres": len(features), "pas": steps, "materiel": segmenter.device.type}), flush=True)

    best, step, started = -1.0, 0, time.time()
    for epoch in range(1, args.epochs + 1):
        segmenter.model.train()
        total = 0.0
        epoch_batches = batches(features, args.batch_tokens, rng)
        for batch in epoch_batches:
            loss = segmenter.model(**collate(batch, segmenter.tokenizer.pad_token_id, segmenter.device)).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(segmenter.model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            total += loss.item()
            step += 1
            if step % 20 == 0:
                minutes = round((time.time() - started) / 60, 1)
                print(json.dumps({"pas": step, "sur": steps, "perte": round(loss.item(), 4), "minutes": minutes}), flush=True)
        result = evaluate(segmenter, val)
        result = {"epoque": epoch, "minutes": round((time.time() - started) / 60, 1), "perte_moyenne": round(total / len(epoch_batches), 4), **result}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if (result["lignes_justes"] or 0) > best:
            best = result["lignes_justes"]
            segmenter.save(str(args.output))
            with open(args.output / "val.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"base": args.base, "revision": args.revision, **result}, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
