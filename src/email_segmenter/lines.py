"""Email (HTML ou texte) -> lignes vues par le modèle.

Le parseur est `html.parser`, écrit en Python pur : le résultat est le même sur tous les systèmes.
Une ligne est un bloc HTML ou un morceau entre deux `<br>` ; le texte en ligne (`<b>`, `<span>`,
`<a>`) reste sur sa ligne. Aucun marqueur n'est ajouté au texte.
"""

import re

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import PreformattedString

LABELS = ("ENTETE", "SALUTATION", "CORPS", "SIGNATURE")

SKIPPED = {"script", "style", "head", "title", "img", "noscript", "template"}
BLOCKS = {
    "address", "article", "aside", "blockquote", "center", "dd", "div", "dl", "dt", "fieldset",
    "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main",
    "nav", "ol", "p", "pre", "section", "table", "tbody", "tfoot", "thead", "tr", "ul",
}
CELLS = {"td", "th"}
QUOTE_CLASSES = {"gmail_quote", "yahoo_quoted", "OutlookMessageHeader", "moz-cite-prefix"}
QUOTE_IDS = {"divRplyFwdMsg", "appendonsend"}

# Caractère privé : il marque le début d'un bloc cité pendant le parcours, puis disparaît.
_QUOTE = "\x00"
_SPACES = re.compile(r"[^\S\n]+")


def _is_quote(tag: Tag) -> bool:
    if tag.name == "blockquote" or tag.get("id") in QUOTE_IDS:
        return True
    return bool(QUOTE_CLASSES.intersection(tag.get("class") or []))


class _Builder:
    """Assemble les lignes : un bloc ferme la ligne en cours, un `<br>` en ouvre toujours une."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.current: list[str] = []

    def text(self, value: str) -> None:
        self.current.append(value)

    def hard_break(self) -> None:
        self.lines.append("".join(self.current))
        self.current = []

    def soft_break(self) -> None:
        # Les espaces de mise en page du HTML, seuls entre deux blocs, ne font pas une ligne.
        if "".join(self.current).strip(" \t\r\n\f"):
            self.hard_break()
        self.current = []


def _walk(node, out: _Builder, pre: bool) -> None:
    for child in node.children:
        if isinstance(child, PreformattedString):
            continue  # commentaire, doctype, CDATA
        if isinstance(child, NavigableString):
            parts = str(child).split("\n")
            if not pre:
                parts = [" ".join(parts)]
            for k, part in enumerate(parts):
                if k:
                    out.hard_break()
                out.text(part)
            continue
        if not isinstance(child, Tag) or child.name in SKIPPED:
            continue
        if child.name == "br":
            out.hard_break()
            continue
        block = child.name in BLOCKS
        quote = _is_quote(child)
        if block or quote:
            out.soft_break()
        if quote:
            out.lines.append(_QUOTE)
        _walk(child, out, pre or child.name == "pre")
        if block:
            out.soft_break()
        elif child.name in CELLS:
            out.text(" ")


def _clean(raw: list[str]) -> tuple[list[str], list[int]]:
    """Retire les lignes vides répétées et celles des bords ; rend les lignes et les débuts cités."""
    lines: list[str] = []
    quotes: list[int] = []
    for line in raw:
        line = _SPACES.sub(" ", line.replace("​", "")).strip()
        if line == _QUOTE:
            quotes.append(len(lines))
        elif line or (lines and lines[-1]):
            lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return lines, sorted({q for q in quotes if q < len(lines)})


def html_to_lines_with_quotes(html: str) -> tuple[list[str], list[int]]:
    """Lignes de l'email, et index (base 0) des lignes où un bloc cité commence.

    Les débuts cités servent à préparer les étiquettes ; le modèle ne les voit pas.
    """
    out = _Builder()
    _walk(BeautifulSoup((html or "").replace(_QUOTE, ""), "html.parser"), out, pre=False)
    out.soft_break()
    return _clean(out.lines)


def html_to_lines(html: str) -> list[str]:
    return html_to_lines_with_quotes(html)[0]


def text_to_lines(text: str) -> list[str]:
    return _clean((text or "").replace(_QUOTE, "").replace("\r\n", "\n").split("\n"))[0]
