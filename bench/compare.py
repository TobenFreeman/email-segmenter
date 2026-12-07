"""Compare le modèle aux outils libres d'extraction de réponse et de signature. N'affiche que des mesures.

    uv run --no-sync --with "talon @ git+https://github.com/mailgun/talon@v1.7.1" \\
        --with email-reply-parser==0.5.12 --with quotequail==0.5.4 --with mail-parser-reply==1.36 \\
        python bench/compare.py data/v4/test.jsonl --model models/v4/model

Trois tâches, sur le message du haut de chaque email :

- T1 « dernier message » : toutes ses lignes, jusqu'au début du message cité ;
- T2 « corps seul » : ses lignes CORPS, sans salutation ni signature ;
- T3 « sans signature » : ses lignes SALUTATION et CORPS. Aucun outil ne retire la salutation :
  T3 sépare le retrait de la signature de celui de la salutation.

Un outil rend du texte. Ce texte se recale sur les lignes du jeu (`recaler`) : une ligne est retenue
quand au moins la moitié de ses mots se retrouvent, dans l'ordre, dans la sortie de l'outil.
Les lignes vides ne comptent pas.
"""

import argparse
import json
import logging
import sys
import time
import unicodedata
import warnings
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Callable

TACHES = ("T1", "T2", "T3")
NOMS_TACHES = {"T1": "dernier message", "T2": "corps seul", "T3": "sans signature (salutation + corps)"}
GROUPES = ("tous", "un message", "plusieurs messages")
SEUIL = 0.5  # part des mots d'une ligne à retrouver pour la retenir

# Caractères invisibles qu'un outil peut garder ou retirer : ils ne comptent pas.
_INVISIBLES = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)


# --- Recalage ---------------------------------------------------------------------------------


def mots(texte: str) -> list[str]:
    """Mots d'un texte, normalisés : NFKC, sans caractère invisible, sans marque de citation `>`."""
    texte = unicodedata.normalize("NFKC", texte).translate(_INVISIBLES)
    return [m for m in (brut.lstrip(">") for brut in texte.split()) if m]


def recaler(lignes: list[str], sortie: str | None, seuil: float = SEUIL) -> set[int]:
    """Index des lignes que la sortie d'un outil reprend.

    Les mots des lignes et ceux de la sortie s'alignent dans l'ordre (plus longs blocs communs
    d'abord). Le recalage ne dépend ni des espaces, ni des coupures de ligne de l'outil, ni d'une
    ligne coupée en partie (« Bien cordialement, » dont l'outil garde « Bien »).
    """
    if not sortie:
        return set()
    source: list[str] = []
    proprietaire: list[int] = []
    for i, ligne in enumerate(lignes):
        for mot in mots(ligne):
            source.append(mot)
            proprietaire.append(i)
    cible = mots(sortie)
    if not source or not cible:
        return set()
    total = Counter(proprietaire)
    retrouves: Counter = Counter()
    for a, _, taille in SequenceMatcher(None, source, cible, autojunk=False).get_matching_blocks():
        for k in range(a, a + taille):
            retrouves[proprietaire[k]] += 1
    return {i for i, n in retrouves.items() if n / total[i] >= seuil}


# --- Références ---------------------------------------------------------------------------------


def pleines(lignes: list[str], index: set[int]) -> set[int]:
    """Garde les lignes non vides : une ligne vide ne compte pas dans les mesures."""
    return {i for i in index if lignes[i].strip()}


def references(exemple: dict) -> dict[str, set[int]]:
    """Lignes attendues de chaque tâche, d'après `labels` et `message_starts` (base 1)."""
    lignes, etiquettes, debuts = exemple["lines"], exemple["labels"], exemple["message_starts"]
    fin = debuts[1] - 1 if len(debuts) > 1 else len(lignes)
    haut = range(fin)
    return {
        "T1": pleines(lignes, set(haut)),
        "T2": pleines(lignes, {i for i in haut if etiquettes[i] == "CORPS"}),
        "T3": pleines(lignes, {i for i in haut if etiquettes[i] in ("SALUTATION", "CORPS")}),
    }


def groupe(exemple: dict) -> str:
    return "un message" if len(exemple["message_starts"]) == 1 else "plusieurs messages"


# --- Mesures ------------------------------------------------------------------------------------


class Mesure:
    """Cumule, sur un jeu, les emails exacts et les lignes retrouvées d'une tâche."""

    def __init__(self) -> None:
        self.comptes: Counter = Counter()

    def ajouter(self, attendu: set[int], obtenu: set[int]) -> None:
        c = self.comptes
        c["emails"] += 1
        c["exacts"] += attendu == obtenu
        c["a_une_ligne"] += len(attendu ^ obtenu) <= 1
        c["vrais"] += len(attendu & obtenu)
        c["obtenues"] += len(obtenu)
        c["attendues"] += len(attendu)

    def resultat(self) -> dict:
        c = self.comptes

        def part(a: str, b: str) -> float | None:
            return round(c[a] / c[b], 4) if c[b] else None

        p, r = part("vrais", "obtenues"), part("vrais", "attendues")
        if p is None or r is None:
            f1 = None
        else:
            f1 = round(2 * p * r / (p + r), 4) if p + r else 0.0
        return {
            "emails": c["emails"],
            "exacts": part("exacts", "emails"),
            "a_une_ligne": part("a_une_ligne", "emails"),
            "precision": p,
            "rappel": r,
            "f1": f1,
        }


# --- Outils -------------------------------------------------------------------------------------


@dataclass
class Sortie:
    """Ce qu'un outil rend pour un email : texte pour chaque tâche, None si la tâche n'est pas gérée."""

    T1: str | None = None
    T2: str | None = None
    T3: str | None = None
    lignes: dict[str, set[int]] | None = None  # le modèle rend directement des lignes


@dataclass
class Outil:
    nom: str
    paquet: str | None
    taches: tuple[str, ...]
    lit_html: bool
    preparer: Callable[[], Callable[[str, str | None], Sortie]]


def _html_en_texte(html: str) -> str:
    from email_segmenter.lines import html_to_lines

    return "\n".join(html_to_lines(html))


def _talon():
    import talon
    from talon import quotations
    from talon.signature.bruteforce import extract_signature

    # Enregistre les fonctions XPath du HTML ; sans l'extra [ml], aucun classifieur ne se charge.
    talon.init()

    def lancer(texte: str, html: str | None) -> Sortie:
        if html is not None:
            reponse = _html_en_texte(quotations.extract_from_html(html))
        else:
            reponse = quotations.extract_from_plain(texte)
        corps, _ = extract_signature(reponse)
        return Sortie(T1=reponse, T2=corps, T3=corps)

    return lancer


def _email_reply_parser():
    from email_reply_parser import EmailReplyParser

    def lancer(texte: str, html: str | None) -> Sortie:
        message = EmailReplyParser.read(texte)
        haut = []
        for fragment in message.fragments:
            if fragment.quoted or fragment.headers:
                break
            haut.append(fragment.content)
        reponse = message.reply  # sans citation, sans signature
        return Sortie(T1="\n".join(haut), T2=reponse, T3=reponse)

    return lancer


def _quotequail():
    import quotequail

    # `unwrap` sépare la réponse de l'en-tête cité ; `quote` garderait la ligne « Le … a écrit : ».
    def lancer(texte: str, html: str | None) -> Sortie:
        if html is not None:
            resultat = quotequail.unwrap_html(html)
            haut = _html_en_texte(html if resultat is None else resultat.get("html_top") or "")
        else:
            resultat = quotequail.unwrap(texte)
            haut = texte if resultat is None else resultat.get("text_top") or ""
        return Sortie(T1=haut)

    return lancer


def _mail_parser_reply():
    from mailparser_reply import EmailReplyParser

    lecteur = EmailReplyParser(languages=["fr", "en"])

    def lancer(texte: str, html: str | None) -> Sortie:
        reponses = lecteur.read(texte).replies
        if not reponses:
            return Sortie(T1="", T2="", T3="")
        return Sortie(T1=reponses[0].full_body, T2=reponses[0].body, T3=reponses[0].body)

    return lancer


OUTILS = {
    o.nom: o
    for o in (
        Outil("talon", "talon", TACHES, True, _talon),
        Outil("email_reply_parser", "email-reply-parser", TACHES, False, _email_reply_parser),
        Outil("quotequail", "quotequail", ("T1",), True, _quotequail),
        Outil("mail_parser_reply", "mail-parser-reply", TACHES, False, _mail_parser_reply),
    )
}


def outil_modele(chemin: str, fils: int) -> Outil:
    """Notre modèle : il lit toujours `lines`, qui sont son propre prétraitement."""

    def preparer():
        import torch

        from email_segmenter.messages import to_messages
        from email_segmenter.metrics import message_starts
        from email_segmenter.model import Segmenter

        torch.set_num_threads(fils)
        segmenteur = Segmenter(chemin)

        def lancer(lignes: list[str]) -> Sortie:
            etiquettes = segmenteur.predict(lignes)
            debuts = message_starts(lignes, etiquettes)
            fin = debuts[1] if len(debuts) > 1 else len(lignes)
            sections = to_messages(lignes, etiquettes)[0] if lignes else {}

            def plage(*noms: str) -> set[int]:
                index: set[int] = set()
                for nom in noms:
                    if sections.get(nom):
                        index |= set(range(sections[nom]["start"] - 1, sections[nom]["end"]))
                return index

            return Sortie(lignes={"T1": set(range(fin)), "T2": plage("corps"), "T3": plage("salutation", "corps")})

        return lancer

    return Outil("modele", None, TACHES, False, preparer)


def version_de(outil: Outil, modele: str | None) -> str:
    if outil.paquet is None:
        return modele or ""
    try:
        return version(outil.paquet)
    except PackageNotFoundError:
        return "absent"


# --- Banc ---------------------------------------------------------------------------------------


def lire(chemin: Path, limite: int | None) -> list[dict]:
    exemples = []
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            if ligne.strip():
                exemples.append(json.loads(ligne))
            if limite and len(exemples) >= limite:
                break
    return exemples


def entree(exemple: dict, outil: Outil, mode: str) -> tuple[str, str | None, bool]:
    """(texte, html ou None, repli) : ce que l'outil lit pour cet email.

    En mode `lines`, tous les outils lisent `"\\n".join(lines)`. En mode `source`, un outil qui lit
    le HTML reçoit la source HTML ; un email en texte donne sa source texte ; sans `source`, l'outil
    se replie sur `lines`.
    """
    texte = "\n".join(exemple["lines"])
    if mode != "source":
        return texte, None, False
    source = exemple.get("source")
    if source is None:
        return texte, None, True
    if exemple.get("format") == "html":
        return (texte, source, False) if outil.lit_html else (texte, None, False)
    return source, None, False


def evaluer(outil: Outil, exemples: list[dict], mode: str) -> dict:
    lancer = outil.preparer()
    mesures = {t: {g: Mesure() for g in GROUPES} for t in outil.taches}
    erreurs: Counter = Counter()
    replis = 0
    duree = 0.0
    for exemple in exemples:
        lignes = exemple["lines"]
        attendus = references(exemple)
        debut = time.perf_counter()
        try:
            if outil.nom == "modele":
                sortie = lancer(lignes)
            else:
                texte, html, repli = entree(exemple, outil, mode)
                replis += repli
                sortie = lancer(texte, html)
        except Exception as erreur:  # le type seul : un message peut contenir du contenu
            erreurs[type(erreur).__name__] += 1
            sortie = Sortie(T1="", T2="", T3="")
        duree += time.perf_counter() - debut
        for tache in outil.taches:
            if sortie.lignes is not None:
                obtenu = pleines(lignes, sortie.lignes[tache])
            else:
                obtenu = pleines(lignes, recaler(lignes, getattr(sortie, tache)))
            for g in ("tous", groupe(exemple)):
                mesures[tache][g].ajouter(attendus[tache], obtenu)
    return {
        "taches": {t: {g: m.resultat() for g, m in par_groupe.items()} for t, par_groupe in mesures.items()},
        "erreurs": dict(erreurs),
        "replis_sur_lines": replis,
        "ms_par_email": round(1000 * duree / len(exemples), 2) if exemples else None,
    }


def pourcent(valeur: float | None) -> str:
    return "—" if valeur is None else f"{100 * valeur:.1f}".replace(".", ",")


def tableaux(resultats: dict, infos: dict) -> str:
    """Résultats en tableaux Markdown : un tableau d'outils, puis un par tâche."""
    out = ["| Outil | Version | Entrée | Erreurs | ms par email |", "|---|---|---|---|---|"]
    for nom, r in resultats.items():
        erreurs = sum(r["erreurs"].values())
        detail = f" ({', '.join(f'{k} : {v}' for k, v in r['erreurs'].items())})" if erreurs else ""
        lecture = infos[nom]["entree"] + (f", {r['replis_sur_lines']} replis" if r["replis_sur_lines"] else "")
        ms = str(r["ms_par_email"]).replace(".", ",")
        out.append(f"| {nom} | {infos[nom]['version']} | {lecture} | {erreurs}{detail} | {ms} |")
    for tache in TACHES:
        out += ["", f"### {tache} — {NOMS_TACHES[tache]}", ""]
        out += ["| Outil | Emails | Exacts | À une ligne près | Précision | Rappel | F1 |", "|---|---|---|---|---|---|---|"]
        for nom, r in resultats.items():
            if tache not in r["taches"]:
                out.append(f"| {nom} | | non géré | | | | |")
                continue
            for g in GROUPES:
                m = r["taches"][tache][g]
                etiquette = nom if g == "tous" else f"  ↳ {g}"
                out.append(
                    f"| {etiquette} | {m['emails']} | {pourcent(m['exacts'])} | {pourcent(m['a_une_ligne'])} "
                    f"| {pourcent(m['precision'])} | {pourcent(m['rappel'])} | {pourcent(m['f1'])} |"
                )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("data", type=Path, help="jeu JSONL : lines, labels, message_starts (source en option)")
    parser.add_argument("--model", help="dossier ou identifiant Hugging Face du modèle ; sans lui, outils seuls")
    parser.add_argument("--tools", default=",".join(OUTILS), help=f"outils, séparés par des virgules : {','.join(OUTILS)}")
    parser.add_argument("--input", choices=("lines", "source"), default="lines",
                        help="lines : texte reconstruit ; source : HTML d'origine pour les outils qui le lisent")
    parser.add_argument("--limit", type=int, help="ne lit que les N premiers emails")
    parser.add_argument("--threads", type=int, default=4, help="fils de calcul du modèle")
    parser.add_argument("--json", type=Path, help="écrit aussi les mesures dans ce fichier JSON")
    args = parser.parse_args(argv)

    # Un outil peut journaliser ou avertir avec un morceau d'email : rien ne doit sortir.
    logging.disable(logging.CRITICAL)
    warnings.filterwarnings("ignore")

    noms = [n.strip() for n in args.tools.split(",") if n.strip()]
    inconnus = [n for n in noms if n not in OUTILS]
    if inconnus:
        parser.error(f"outil inconnu : {', '.join(inconnus)}")
    outils = [OUTILS[n] for n in noms]
    if args.model:
        outils.append(outil_modele(args.model, args.threads))

    exemples = lire(args.data, args.limit)
    resultats, infos = {}, {}
    for outil in outils:
        try:
            resultats[outil.nom] = evaluer(outil, exemples, args.input)
        except ImportError:
            print(f"{outil.nom} : paquet absent, outil ignoré", file=sys.stderr)
            continue
        lecture = "lines" if outil.nom == "modele" or args.input == "lines" or not outil.lit_html else "source"
        infos[outil.nom] = {"version": version_de(outil, args.model), "entree": lecture}

    sys.stdout.reconfigure(encoding="utf-8")
    print(f"Jeu : {len(exemples)} emails ({sum(groupe(e) == 'un message' for e in exemples)} à un message)\n")
    print(tableaux(resultats, infos))
    if args.json:
        args.json.write_text(
            json.dumps({"emails": len(exemples), "outils": infos, "resultats": resultats}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
