"""Exporte un modèle entraîné en ONNX, puis en ONNX quantifié (poids int8, quantification dynamique).

    uv run python training/export_onnx.py <dossier du modèle> <dossier de sortie>

Le dossier de sortie reçoit `model.onnx`, `model.quantized.onnx`, et le tokenizer du modèle.
`email-segmenter --onnx --model <dossier de sortie>` les lit directement. Le script vérifie que les
deux fichiers rendent les mêmes étiquettes que PyTorch sur quelques lignes fictives.
"""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import torch
from onnxruntime.quantization import QuantType, quant_pre_process, quantize_dynamic

from email_segmenter.model import Segmenter
from email_segmenter.onnx_model import FULL, QUANTIZED, TOKENIZER_FILES, OnnxSegmenter

OPSET = 18
SAMPLE = [
    "Bonjour Madame Leroy,",
    "Merci pour votre retour, je vous envoie le devis demain.",
    "Bien cordialement,",
    "Jean Dupont",
    "Le mar. 4 mars 2025 à 09:15, Anne Leroy <anne.leroy@courriel.example> a écrit :",
    "Bonjour,",
    "Pouvez-vous me faire un devis ?",
    "Anne",
]


class _Logits(torch.nn.Module):
    """Le modèle réduit à une entrée et une sortie : `input_ids` [1, n] -> `logits` [1, n, 4]."""

    def __init__(self, model: torch.nn.Module) -> None:
        super().__init__()
        self.model = model

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        return self.model(input_ids=input_ids).logits


def export(segmenter: Segmenter, path: Path) -> None:
    module = _Logits(segmenter.model.cpu()).eval()
    # Un exemple plus long que la fenêtre d'attention locale (128 tokens) : le graphe la garde.
    example = torch.tensor([segmenter.windows(SAMPLE * 8)[0].input_ids])
    program = torch.onnx.export(
        module,
        (example,),
        input_names=["input_ids"],
        output_names=["logits"],
        dynamic_shapes={"input_ids": {1: torch.export.Dim("tokens", min=2, max=8192)}},
        opset_version=OPSET,
        dynamo=True,
        external_data=False,
    )
    program.save(str(path), external_data=False)


def quantize(source: Path, target: Path) -> None:
    prepared = target.with_suffix(".prep.onnx")
    try:
        quant_pre_process(str(source), str(prepared), skip_symbolic_shape=True)
        quantize_dynamic(str(prepared), str(target), weight_type=QuantType.QInt8)
    finally:
        prepared.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    segmenter = Segmenter(str(args.model))
    segmenter.model.config._attn_implementation = "eager"
    export(segmenter, args.output / FULL)
    quantize(args.output / FULL, args.output / QUANTIZED)
    for name in (*TOKENIZER_FILES, "config.json"):
        if (args.model / name).exists():
            shutil.copy(args.model / name, args.output / name)

    reference = segmenter.predict(SAMPLE)
    report = {}
    for name in (FULL, QUANTIZED):
        onnx = OnnxSegmenter(str(args.output), name)
        window = onnx.windows(SAMPLE)[0]
        with torch.no_grad():
            expected = segmenter.model(input_ids=torch.tensor([window.input_ids])).logits[0].numpy()
        got = onnx.logits(window.input_ids)
        report[name] = {
            "mo": round((args.output / name).stat().st_size / 2**20, 1),
            "ecart_max_logits": round(float(np.abs(expected - got).max()), 4),
            "memes_etiquettes": onnx.predict(SAMPLE) == reference,
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
