"""Démo : découpe un email collé ou chargé, et montre chaque ligne en couleur selon sa section.

    python app.py                  # http://127.0.0.1:7860

Le modèle tourne avec ONNX Runtime, sur CPU. Rien n'est gardé : pas de journal, pas de signalement,
et les fichiers chargés sont effacés du cache de Gradio après quelques minutes.
"""

import html
import os

from email_segmenter.cli import read_email
from email_segmenter.lines import html_to_lines, text_to_lines
from email_segmenter.messages import SECTIONS, to_messages

MODEL = os.environ.get("MODEL_ID", "TobFreeman/email-segmenter-fr")
ONNX_FILE = os.environ.get("ONNX_FILE", "model.onnx")

NAMES = {"entete": "En-tête", "salutation": "Salutation", "corps": "Corps", "signature": "Signature"}
COLORS = {"entete": "#e8e1f5", "salutation": "#dcecfb", "corps": "#e1f3e3", "signature": "#fbe9d7"}

EXAMPLE = """Bonjour Madame Roussel,

Je vous confirme la livraison des chaises lundi 10 mars, entre 8h et 12h.
Le livreur vous appellera une heure avant son passage.

Belle journée,
Hugo Bernard
Service clients - Mobilier Lenoir
Tél : 05 36 49 00 27

De : Inès Roussel <ines.roussel@courriel.example>
Envoyé : jeudi 6 mars 2025 17:48
À : Service clients <clients@mobilier-lenoir.example>
Objet : Livraison de ma commande

Bonjour,

Pouvez-vous me dire quand ma commande sera livrée ?

Merci,
Inès Roussel
"""

STYLE = """
<style>
.seg-legend span, .seg-line td.seg-name { padding: 1px 8px; border-radius: 4px; font-size: 0.85em; }
.seg-message { margin: 0 0 1.2em 0; }
.seg-message h4 { margin: 0.4em 0; }
.seg-message table { border-collapse: collapse; width: 100%; font-family: ui-monospace, monospace; font-size: 0.9em; }
.seg-message td { padding: 2px 8px; vertical-align: top; color: #1f2328; }
.seg-message td.seg-num { color: #6e7781; text-align: right; width: 3em; }
.seg-message td.seg-name { width: 7em; }
</style>
"""

_segmenter = None


def segmenter():
    """Le modèle, chargé au premier appel."""
    global _segmenter
    if _segmenter is None:
        from email_segmenter.onnx_model import OnnxSegmenter

        _segmenter = OnnxSegmenter(MODEL, ONNX_FILE)
    return _segmenter


def to_lines(text: str, raw: bytes | None, name: str = "") -> list[str]:
    """Lignes de l'email : le fichier chargé s'il y en a un, sinon le texte collé (HTML ou texte)."""
    if raw:
        kind, content = read_email(raw, name)
    else:
        kind, content = read_email((text or "").encode("utf-8"))
    return html_to_lines(content) if kind == "html" else text_to_lines(content)


def render(lines: list[str], labels: list[str]) -> tuple[str, str]:
    """HTML du découpage, message par message, et corps du dernier message en texte."""
    if not lines:
        return "<p>Aucune ligne à découper.</p>", ""
    messages = to_messages(lines, labels)
    legend = " ".join(f'<span style="background:{COLORS[s]}">{NAMES[s]}</span>' for s in SECTIONS)
    parts = [STYLE, f'<p class="seg-legend">{legend}</p>']
    for rank, message in enumerate(messages):
        title = "Dernier message" if rank == 0 else f"Message cité n° {rank}"
        rows = []
        for section in SECTIONS:
            span = message[section]
            if span is None:
                continue
            for number in range(span["start"], span["end"] + 1):
                rows.append(
                    f'<tr style="background:{COLORS[section]}"><td class="seg-num">{number}</td>'
                    f'<td class="seg-name">{NAMES[section]}</td><td>{html.escape(lines[number - 1]) or "&nbsp;"}</td></tr>'
                )
        parts.append(f'<div class="seg-message"><h4>{title}</h4><table>{"".join(rows)}</table></div>')
    body = messages[0]["corps"]
    last = "" if body is None else "\n".join(lines[body["start"] - 1 : body["end"]]).strip()
    return "".join(parts), last


def analyse(text: str, path: str | None = None, model=None) -> tuple[str, str]:
    """Point d'entrée de la page : un texte collé ou le chemin d'un fichier chargé."""
    raw, name = None, ""
    if path:
        with open(path, "rb") as f:
            raw = f.read()
        name = os.path.basename(path)
    lines = to_lines(text, raw, name)
    labels = (model or segmenter()).predict(lines) if lines else []
    return render(lines, labels)


def build():
    import gradio as gr

    with gr.Blocks(title="email-segmenter", analytics_enabled=False, delete_cache=(300, 300)) as demo:
        gr.Markdown(
            "# email-segmenter\n"
            "Découpe un email français en messages, et chaque message en quatre sections : en-tête de "
            "citation, salutation, corps, signature. Collez un email (HTML ou texte) ou chargez un `.eml`. "
            "Rien n'est gardé."
        )
        with gr.Row():
            with gr.Column():
                text = gr.Textbox(label="Email (HTML ou texte)", value=EXAMPLE, lines=18, max_lines=40)
                upload = gr.File(label="Ou un fichier .eml, .html, .txt", file_types=[".eml", ".html", ".htm", ".txt"], type="filepath")
                button = gr.Button("Découper", variant="primary")
            with gr.Column():
                body = gr.Textbox(label="Corps du dernier message", lines=6, interactive=False)
                view = gr.HTML()
        button.click(analyse, [text, upload], [view, body], show_progress="minimal")
        demo.load(analyse, [text, upload], [view, body])
    return demo


if __name__ == "__main__":
    build().launch()
