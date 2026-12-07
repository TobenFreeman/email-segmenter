"""Ligne de commande : rend le dernier message d'un email, sans citations ni signature.

    email-segmenter message.eml            # le corps du dernier message
    email-segmenter message.html --json    # tous les messages, section par section
    email-segmenter message.eml --onnx     # moteur ONNX Runtime, sans torch
    cat message.txt | email-segmenter -
"""

import argparse
import email
import email.policy
import json
import sys
from pathlib import Path

from email_segmenter.lines import html_to_lines, text_to_lines
from email_segmenter.messages import SECTIONS, to_messages

MODEL_ID = "TobFreeman/email-segmenter-fr"
_HTML_HINTS = ("<html", "<body", "<div", "<br", "<p>", "<p ", "<table", "<blockquote")


def read_email(raw: bytes, name: str = "") -> tuple[str, str]:
    """Contenu d'un fichier -> ("html" ou "text", contenu). Un `.eml` donne sa partie HTML, sinon son texte."""
    suffix = Path(name).suffix.lower()
    if suffix == ".eml":
        message = email.message_from_bytes(raw, policy=email.policy.default)
        body = message.get_body(preferencelist=("html", "plain"))
        if body is None:
            return "text", ""
        return ("html" if body.get_content_type() == "text/html" else "text"), body.get_content()
    content = raw.decode("utf-8", errors="replace")
    if suffix in (".html", ".htm"):
        return "html", content
    if suffix == ".txt":
        return "text", content
    head = content[:4000].lower()
    return ("html" if any(hint in head for hint in _HTML_HINTS) else "text"), content


def segment(content: str, kind: str, segmenter) -> list[dict]:
    """Messages de l'email, du plus récent au plus ancien. Chaque section porte son texte, ou None."""
    lines = html_to_lines(content) if kind == "html" else text_to_lines(content)
    if not lines:
        return []
    labels = segmenter.predict(lines)
    out = []
    for message in to_messages(lines, labels):
        out.append(
            {
                name: None if message[name] is None else "\n".join(lines[message[name]["start"] - 1 : message[name]["end"]]).strip()
                for name in SECTIONS
            }
        )
    return out


def load_segmenter(model: str = MODEL_ID, onnx: bool = False, onnx_file: str | None = None):
    """Le moteur demandé. Sans torch ni transformers installés, le moteur ONNX est pris d'office."""
    if not onnx:
        try:
            from email_segmenter.model import Segmenter  # import tardif : torch est long à charger
        except ImportError:
            onnx = True
        else:
            return Segmenter(model)
    from email_segmenter.onnx_model import DEFAULT, OnnxSegmenter

    return OnnxSegmenter(model, onnx_file or DEFAULT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="email-segmenter", description=__doc__.split("\n")[0])
    parser.add_argument("file", help="fichier .eml, .html ou .txt ; « - » pour l'entrée standard")
    parser.add_argument("--json", action="store_true", help="tous les messages, section par section, en JSON")
    parser.add_argument("--model", default=MODEL_ID, help="identifiant Hugging Face ou dossier du modèle")
    parser.add_argument("--onnx", action="store_true", help="moteur ONNX Runtime, sans torch")
    parser.add_argument("--onnx-file", metavar="NOM", help="fichier ONNX à charger, par exemple model.quantized.onnx (plus petit, un peu moins juste)")
    args = parser.parse_args(argv)

    raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
    kind, content = read_email(raw, "" if args.file == "-" else args.file)

    messages = segment(content, kind, load_segmenter(args.model, args.onnx or bool(args.onnx_file), args.onnx_file))
    sys.stdout.reconfigure(encoding="utf-8")
    if args.json:
        print(json.dumps(messages, ensure_ascii=False, indent=2))
    elif messages:
        print(messages[0]["corps"] or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
