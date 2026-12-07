"""L'encodeur qui classe chaque ligne : chargement et prédiction, pour l'entraînement et le service."""

import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer

from email_segmenter.encoding import MAX_LINE_TOKENS, Window, merge, windows
from email_segmenter.lines import LABELS

BASE_MODEL = "jhu-clsp/mmBERT-small"
# Révision figée du modèle de base : un entraînement se rejoue à l'identique.
BASE_REVISION = "abc32620dd4f6ab06f5fbe905dc25f310618e09f"


class Segmenter:
    def __init__(self, path: str = BASE_MODEL, revision: str | None = None) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(path, revision=revision)
        self.model = AutoModelForTokenClassification.from_pretrained(
            path,
            revision=revision,
            num_labels=len(LABELS),
            id2label=dict(enumerate(LABELS)),
            label2id={label: i for i, label in enumerate(LABELS)},
        )
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)

    def windows(self, lines: list[str]) -> list[Window]:
        ids = self.tokenizer(lines, add_special_tokens=False, truncation=True, max_length=MAX_LINE_TOKENS)
        return windows(ids["input_ids"], self.tokenizer.cls_token_id, self.tokenizer.sep_token_id)

    @torch.no_grad()
    def predict(self, lines: list[str]) -> list[str]:
        if not lines:
            return []
        self.model.eval()
        wins = self.windows(lines)
        predictions = []
        for window in wins:
            logits = self.model(input_ids=torch.tensor([window.input_ids], device=self.device)).logits[0]
            predictions.append([LABELS[i] for i in logits[window.positions].argmax(-1).tolist()])
        return merge(wins, predictions)

    def save(self, path: str) -> None:
        self.model.save_pretrained(path)
        self.tokenizer.save_pretrained(path)
