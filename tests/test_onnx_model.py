import json

import numpy as np
import pytest

from email_segmenter.cli import load_segmenter
from email_segmenter.lines import LABELS
from email_segmenter.onnx_model import FULL, QUANTIZED, OnnxSegmenter, resolve

onnx = pytest.importorskip("onnx")
from onnx import TensorProto, helper  # noqa: E402
from tokenizers import Tokenizer, models, pre_tokenizers  # noqa: E402

# Le premier mot de chaque ligne décide de son étiquette.
WORDS = {"bonjour": "SALUTATION", "texte": "CORPS", "cordialement": "SIGNATURE", "le": "ENTETE"}
VOCAB = {"<pad>": 0, "<eos>": 1, "<bos>": 2, "<unk>": 3, **{w: 4 + i for i, w in enumerate(WORDS)}}


def write_tokenizer(folder) -> None:
    tokenizer = Tokenizer(models.WordLevel(VOCAB, unk_token="<unk>"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.save(str(folder / "tokenizer.json"))
    (folder / "tokenizer_config.json").write_text(json.dumps({"cls_token": "<bos>", "sep_token": "<eos>"}), encoding="utf-8")


def write_model(path) -> None:
    """Un graphe minuscule : le logit d'une position est la ligne de table du token qui la suit."""
    table = np.zeros((len(VOCAB), len(LABELS)), dtype=np.float32)
    for word, label in WORDS.items():
        table[VOCAB[word], LABELS.index(label)] = 1.0
    for token in ("<unk>", "<eos>", "<pad>"):
        table[VOCAB[token], LABELS.index("CORPS")] = 1.0
    nodes = [
        helper.make_node("Slice", ["input_ids", "one", "big", "axis"], ["next"]),
        helper.make_node("Concat", ["next", "pad"], ["shifted"], axis=1),
        helper.make_node("Gather", ["table", "shifted"], ["logits"], axis=0),
    ]
    graph = helper.make_graph(
        nodes,
        "tiny",
        [helper.make_tensor_value_info("input_ids", TensorProto.INT64, [1, "n"])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, [1, "n", len(LABELS)])],
        initializer=[
            helper.make_tensor("one", TensorProto.INT64, [1], [1]),
            helper.make_tensor("big", TensorProto.INT64, [1], [2**31]),
            helper.make_tensor("axis", TensorProto.INT64, [1], [1]),
            helper.make_tensor("pad", TensorProto.INT64, [1, 1], [0]),
            helper.make_tensor("table", TensorProto.FLOAT, list(table.shape), table.flatten().tolist()),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)])
    model.ir_version = 9
    onnx.save(model, str(path))


@pytest.fixture
def folder(tmp_path):
    write_tokenizer(tmp_path)
    write_model(tmp_path / FULL)
    return tmp_path


def test_onnx_segmenter_classe_chaque_ligne(folder):
    segmenter = OnnxSegmenter(str(folder))
    lines = ["bonjour Paul", "texte du message", "", "cordialement", "le lundi Paul a écrit"]

    assert segmenter.predict(lines) == ["SALUTATION", "CORPS", "CORPS", "SIGNATURE", "ENTETE"]
    assert segmenter.predict([]) == []


def test_un_long_email_se_lit_en_plusieurs_fenetres(folder):
    segmenter = OnnxSegmenter(str(folder))
    lines = ["texte " * 40] * 120 + ["cordialement"]

    assert len(segmenter.windows(lines)) > 1
    assert segmenter.predict(lines) == ["CORPS"] * 120 + ["SIGNATURE"]


def test_resolve_cherche_dans_le_sous_dossier_onnx(tmp_path):
    write_tokenizer(tmp_path)
    (tmp_path / "onnx").mkdir()
    write_model(tmp_path / "onnx" / FULL)

    files = resolve(str(tmp_path), FULL)

    assert files["model"] == tmp_path / "onnx" / FULL
    assert files["tokenizer.json"] == tmp_path / "tokenizer.json"


def test_resolve_signale_un_fichier_absent(tmp_path):
    write_tokenizer(tmp_path)
    with pytest.raises(FileNotFoundError):
        resolve(str(tmp_path), FULL)


def test_load_segmenter_prend_onnx_sur_demande(folder):
    assert isinstance(load_segmenter(str(folder), onnx=True), OnnxSegmenter)


def test_resolve_trouve_le_dossier_onnx_voisin(tmp_path):
    (tmp_path / "model").mkdir()
    (tmp_path / "onnx").mkdir()
    write_tokenizer(tmp_path / "model")
    write_model(tmp_path / "onnx" / QUANTIZED)

    files = resolve(str(tmp_path / "model"), QUANTIZED)

    assert files["model"] == tmp_path / "onnx" / QUANTIZED
    assert files["tokenizer.json"] == tmp_path / "model" / "tokenizer.json"
