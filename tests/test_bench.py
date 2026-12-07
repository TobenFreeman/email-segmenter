"""Tests du banc de comparaison : recalage des sorties d'outils et mesures. Ni réseau ni modèle."""

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("compare", Path(__file__).parents[1] / "bench" / "compare.py")
compare = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(compare)

LIGNES = [
    "Bonjour Paul,",
    "",
    "La facture est partie ce matin.",
    "Merci pour votre patience.",
    "Bien cordialement,",
    "Claire Morel",
    "Le lun. 3 mars 2025 à 10:12, Paul <paul@exemple.example> a écrit :",
    "Bonjour,",
    "Avez-vous envoyé la facture ?",
    "Cordialement,",
    "Claire Morel",
]
EXEMPLE = {
    "lines": LIGNES,
    "labels": ["SALUTATION", "SALUTATION", "CORPS", "CORPS", "SIGNATURE", "SIGNATURE",
               "ENTETE", "SALUTATION", "CORPS", "SIGNATURE", "SIGNATURE"],
    "message_starts": [1, 7],
}  # fmt: skip


def test_recaler_ignore_les_espaces_et_les_coupures_de_ligne():
    sortie = "Bonjour   Paul,\n\nLa facture est partie\nce matin.  Merci pour votre patience."
    assert compare.recaler(LIGNES, sortie) == {0, 2, 3}


def test_recaler_garde_une_ligne_dont_la_moitie_des_mots_reste():
    # L'outil coupe « Bien cordialement, » après « Bien » : un mot sur deux reste.
    assert 4 in compare.recaler(LIGNES, "Merci pour votre patience.\nBien")
    assert 4 not in compare.recaler(LIGNES, "Merci pour votre patience.\nBien", seuil=0.6)


def test_recaler_suit_l_ordre_quand_une_signature_se_repete():
    sortie = "\n".join(LIGNES[:6])
    assert compare.recaler(LIGNES, sortie) == {0, 2, 3, 4, 5}


def test_recaler_ignore_les_marques_de_citation_et_les_invisibles():
    lignes = ["> Avez-vous envoyé", "> la facture ?"]
    assert compare.recaler(lignes, "Avez-vous​ envoyé la facture ?") == {0, 1}


def test_recaler_une_sortie_vide():
    assert compare.recaler(LIGNES, "") == set()
    assert compare.recaler(LIGNES, None) == set()


def test_references_des_trois_taches():
    ref = compare.references(EXEMPLE)
    assert ref["T1"] == {0, 2, 3, 4, 5}  # la ligne vide ne compte pas
    assert ref["T2"] == {2, 3}
    assert ref["T3"] == {0, 2, 3}
    assert compare.groupe(EXEMPLE) == "plusieurs messages"


def test_reference_d_un_email_a_un_seul_message():
    exemple = {"lines": ["Bonjour,", "Merci.", "Paul"], "labels": ["SALUTATION", "CORPS", "SIGNATURE"],
               "message_starts": [1]}  # fmt: skip
    assert compare.references(exemple)["T1"] == {0, 1, 2}
    assert compare.groupe(exemple) == "un message"


def test_mesure_exacts_a_une_ligne_et_f1():
    mesure = compare.Mesure()
    mesure.ajouter({1, 2, 3}, {1, 2, 3})  # exact
    mesure.ajouter({1, 2, 3}, {1, 2, 3, 4})  # une ligne de trop
    mesure.ajouter({1, 2, 3}, {1})  # deux lignes manquent
    r = mesure.resultat()
    assert r["emails"] == 3
    assert r["exacts"] == round(1 / 3, 4)
    assert r["a_une_ligne"] == round(2 / 3, 4)
    assert r["precision"] == round(7 / 8, 4)
    assert r["rappel"] == round(7 / 9, 4)
    assert r["f1"] == round(2 * r["precision"] * r["rappel"] / (r["precision"] + r["rappel"]), 4)


def test_mesure_vide():
    assert compare.Mesure().resultat()["f1"] is None


def test_entree_sans_source_se_replie_sur_les_lignes():
    outil = compare.OUTILS["talon"]
    texte, html, repli = compare.entree(EXEMPLE, outil, "source")
    assert texte == "\n".join(LIGNES) and html is None and repli


def test_entree_source_html_seulement_pour_un_outil_qui_lit_le_html():
    exemple = {**EXEMPLE, "format": "html", "source": "<div>Bonjour</div>"}
    assert compare.entree(exemple, compare.OUTILS["talon"], "source")[1] == "<div>Bonjour</div>"
    assert compare.entree(exemple, compare.OUTILS["email_reply_parser"], "source")[1] is None
    assert compare.entree(exemple, compare.OUTILS["talon"], "lines")[1] is None
