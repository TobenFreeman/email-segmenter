"""Compare PyTorch, ONNX et ONNX quantifié sur un jeu JSONL : taille, temps par email, justesse.

    uv run python training/benchmark_onnx.py <dossier du modèle> <dossier ONNX> <fichier .jsonl>

N'affiche que des mesures. Le temps compte la prédiction seule, sur CPU, un email à la fois.
"""

import argparse
import json
import statistics
import time
from pathlib import Path

import torch

from email_segmenter.metrics import Scores
from email_segmenter.model import Segmenter
from email_segmenter.onnx_model import FULL, QUANTIZED, OnnxSegmenter


def run(segmenter, examples: list[dict]) -> tuple[list[list[str]], list[float]]:
    predictions, seconds = [], []
    segmenter.predict(examples[0]["lines"])  # échauffement
    for example in examples:
        started = time.perf_counter()
        predictions.append(segmenter.predict(example["lines"]))
        seconds.append(time.perf_counter() - started)
    return predictions, seconds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", type=Path)
    parser.add_argument("onnx", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    torch.set_num_threads(args.threads)
    with open(args.data, encoding="utf-8") as f:
        examples = [json.loads(line) for line in f][: args.limit]

    engines = {
        "pytorch": (Segmenter(str(args.model)), args.model / "model.safetensors"),
        "onnx": (OnnxSegmenter(str(args.onnx), FULL, args.threads), args.onnx / FULL),
        "onnx_quantifie": (OnnxSegmenter(str(args.onnx), QUANTIZED, args.threads), args.onnx / QUANTIZED),
    }
    reference = None
    report = {"emails": len(examples), "threads": args.threads}
    for name, (segmenter, weights) in engines.items():
        predictions, seconds = run(segmenter, examples)
        scores = Scores()
        for example, predicted in zip(examples, predictions):
            scores.add(example["lines"], example["labels"], predicted)
        result = scores.result()
        if reference is None:
            reference = predictions
        same = sum(p == r for ps, rs in zip(predictions, reference) for p, r in zip(ps, rs))
        total = sum(len(ps) for ps in reference)
        report[name] = {
            "mo": round(weights.stat().st_size / 2**20, 1),
            "ms_par_email_moyen": round(1000 * statistics.fmean(seconds), 1),
            "ms_par_email_median": round(1000 * statistics.median(seconds), 1),
            "lignes_justes": result["lignes_justes"],
            "emails_exacts": result["emails_exacts"],
            "accord_avec_pytorch": round(same / total, 5),
            "emails_differents_de_pytorch": sum(p != r for p, r in zip(predictions, reference)),
        }
        print(json.dumps({name: report[name]}, ensure_ascii=False), flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
