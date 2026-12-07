"""L'encodeur exporté en ONNX : même prédiction que `model.Segmenter`, sans torch ni transformers.

Le modèle vient d'un dossier local (sortie de `training/export_onnx.py`) ou d'un dépôt Hugging Face.
Dans un dépôt, les fichiers ONNX sont dans le sous-dossier `onnx/` et le tokenizer à la racine.
"""

import json
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

from email_segmenter.encoding import MAX_LINE_TOKENS, Window, merge, windows
from email_segmenter.lines import LABELS

FULL = "model.onnx"
QUANTIZED = "model.quantized.onnx"
# Le modèle non quantifié rend les étiquettes de PyTorch. Le quantifié est plus petit, un peu moins juste.
DEFAULT = FULL
TOKENIZER_FILES = ("tokenizer.json", "tokenizer_config.json")


def _local(folder: Path, name: str) -> Path:
    """Le fichier dans le dossier, dans son sous-dossier `onnx/`, dans le dossier `onnx/` voisin
    (`models/v4/model` -> `models/v4/onnx`), ou dans le dossier parent."""
    for candidate in (folder / name, folder / "onnx" / name, folder.parent / "onnx" / name, folder.parent / name):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"{name} introuvable dans {folder}")


def resolve(path: str, filename: str = DEFAULT) -> dict[str, Path]:
    """Chemins du modèle ONNX et du tokenizer, en local ou téléchargés depuis Hugging Face."""
    folder = Path(path)
    if folder.is_dir():
        return {"model": _local(folder, filename), **{name: _local(folder, name) for name in TOKENIZER_FILES}}
    from huggingface_hub import hf_hub_download

    return {
        "model": Path(hf_hub_download(path, f"onnx/{filename}")),
        **{name: Path(hf_hub_download(path, name)) for name in TOKENIZER_FILES},
    }


class OnnxSegmenter:
    def __init__(self, path: str, filename: str = DEFAULT, threads: int = 0) -> None:
        files = resolve(path, filename)
        self.tokenizer = Tokenizer.from_file(str(files["tokenizer.json"]))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        config = json.loads(files["tokenizer_config.json"].read_text(encoding="utf-8"))
        # Comme `Segmenter` : la fenêtre commence par le token CLS, chaque ligne par le token SEP.
        self.cls_id = self.tokenizer.token_to_id(config["cls_token"])
        self.marker_id = self.tokenizer.token_to_id(config["sep_token"])
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self.session = onnxruntime.InferenceSession(str(files["model"]), options, providers=["CPUExecutionProvider"])

    def windows(self, lines: list[str]) -> list[Window]:
        encodings = self.tokenizer.encode_batch(lines, add_special_tokens=False)
        return windows([e.ids[:MAX_LINE_TOKENS] for e in encodings], self.cls_id, self.marker_id)

    def logits(self, input_ids: list[int]) -> np.ndarray:
        return self.session.run(["logits"], {"input_ids": np.array([input_ids], dtype=np.int64)})[0][0]

    def predict(self, lines: list[str]) -> list[str]:
        if not lines:
            return []
        wins = self.windows(lines)
        predictions = [[LABELS[i] for i in self.logits(w.input_ids)[w.positions].argmax(-1)] for w in wins]
        return merge(wins, predictions)
