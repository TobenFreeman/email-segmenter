"""Met en forme les fils de `generate.py` comme de vrais emails, et rend une étiquette par ligne.

    uv run python synth/render.py <threads.jsonl> [<threads.jsonl> …] <dossier de sortie>

Chaque fil devient un ou deux emails : le dernier message en haut, puis les messages cités, chacun
dans la mise en forme d'une messagerie (Gmail, Outlook, Outlook web, Apple Mail, Thunderbird, Yahoo,
texte brut), d'une messagerie de téléphone (Gmail, Outlook, Samsung, Mail d'iOS) ou d'un outil de
suivi des demandes. Les signatures, les dates et les en-têtes de citation sont composés ici. Les
en-têtes de citation peuvent être dans la langue de la messagerie d'un correspondant (anglais,
allemand, espagnol, italien, portugais, néerlandais) ; le contenu reste celui du fil.

Certains cas ne sont jamais produits, car leur étiquette serait discutable : une réponse insérée
entre les lignes d'un message cité, et le bandeau « répondez au-dessus de cette ligne » des outils
de suivi.

Les étiquettes sont connues par construction. Chaque morceau de texte part avec un caractère privé
qui porte son message et sa section. L'email marqué passe dans le prétraitement du modèle, on lit
les marques de chaque ligne, puis on vérifie que l'email sans marque donne les mêmes lignes.

Sortie : `dataset.jsonl`, puis `train.jsonl`, `val.jsonl`, `test.jsonl`. Une ligne par email :

    {"id": "t000012:2", "format": "html", "source": "<div>…", "lines": [...], "labels": [...],
     "message_starts": [1, 12], "complete": true}
"""

import argparse
import hashlib
import html
import json
import random
import re
import sys
import textwrap
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from email_segmenter.lines import LABELS, html_to_lines, text_to_lines

sys.path.insert(0, str(Path(__file__).parent))
import langues  # noqa: E402
from generate import NOMS, PRENOMS  # noqa: E402

ENTETE, SALUTATION, CORPS, SIGNATURE = range(4)
_BASE = 0xE000
_MAX_MESSAGES = 64
_MARKS = re.compile(f"[{chr(_BASE)}-{chr(_BASE + 4 * _MAX_MESSAGES - 1)}]")
_SPACES = re.compile(r"[^\S\n]+")

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
    "novembre", "décembre",
)
MOIS_ABR = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
    "November", "December",
)

CLIENTS = (("gmail", 26), ("outlook", 30), ("owa", 16), ("apple", 12), ("thunderbird", 8), ("yahoo", 4), ("texte", 10))
# Fournisseurs fictifs pour les particuliers : le domaine `.example` n'existe pas.
FOURNISSEURS = ("courriel.example", "boitemail.example", "monmail.example", "webmel.example", "postale.example")
RUES = (
    "rue de la République", "avenue Jean Jaurès", "rue des Lilas", "boulevard Gambetta", "rue Victor Hugo",
    "place de la Mairie", "chemin des Vignes", "rue du Moulin", "allée des Tilleuls", "impasse des Acacias",
    "avenue du Général de Gaulle", "rue Pasteur", "quai de la Gare", "route de Lyon", "rue des Écoles",
    "zone artisanale des Prés", "parc d'activités du Chêne", "ZI Nord, rue de l'Industrie",
)
# Tranches de numéros réservées à la fiction par l'ARCEP.
FIXES = ("01 99 00", "02 61 91", "03 53 01", "04 65 71", "05 36 49")
MOBILE = "06 39 98"
MENTIONS = (
    "Ce message et ses pièces jointes sont confidentiels et établis à l'intention exclusive de leurs "
    "destinataires. Toute utilisation ou diffusion non autorisée est interdite. Si vous n'êtes pas le "
    "destinataire de ce message, merci de le détruire et d'en avertir l'expéditeur.",
    "Ce courriel et les documents qui lui sont joints peuvent contenir des informations confidentielles. "
    "Si vous l'avez reçu par erreur, merci de nous en informer et de le supprimer.",
    "Les informations contenues dans ce message sont strictement confidentielles. L'intégrité de ce message "
    "n'étant pas assurée sur Internet, {societe} ne peut être tenue responsable de son contenu.",
    "This e-mail and any attachments are confidential and intended solely for the addressee. If you have "
    "received this message in error, please notify the sender immediately and delete it.",
    "Conformément au RGPD, vous disposez d'un droit d'accès, de rectification et de suppression des données "
    "vous concernant. Pour l'exercer, écrivez à dpo@{domaine}.",
    "Droit à la déconnexion : si vous recevez ce message en dehors de vos horaires de travail, vous n'êtes "
    "pas tenu d'y répondre immédiatement.",
)
ECO = (
    "Pensez à l'environnement avant d'imprimer ce message.",
    "N'imprimez ce courriel que si nécessaire.",
    "Please consider the environment before printing this email.",
    "Afin de contribuer au respect de l'environnement, merci de n'imprimer ce mail qu'en cas de nécessité.",
)
RESEAUX = (
    "Suivez-nous sur LinkedIn | Facebook | Instagram",
    "Retrouvez toute notre actualité sur notre site et sur LinkedIn",
    "Rejoignez-nous sur les réseaux sociaux",
)
HORAIRES = (
    "Du lundi au vendredi, de 9h à 12h30 et de 14h à 18h",
    "Accueil téléphonique : 8h30 - 12h / 13h30 - 17h",
    "Ouvert du mardi au samedi de 9h à 19h",
    "Absent le mercredi",
)
MOBILES = (
    "Envoyé de mon iPhone", "Envoyé depuis mon iPhone", "Envoyé de mon iPad", "Envoyé depuis mon appareil Galaxy",
    "Envoyé depuis mon smartphone Samsung Galaxy.", "Obtenir Outlook pour Android", "Obtenir Outlook pour iOS",
    "Envoyé à partir de Outlook pour Android", "Envoyé depuis l'application Mail Orange", "Sent from my iPhone",
    "Envoyé depuis mon mobile Huawei", "Envoyé depuis Yahoo Mail pour Android", "Télécharger Outlook pour iOS",
)
ANTIVIRUS = (
    "Cet e-mail a été vérifié par le logiciel antivirus Avast. www.avast.com",
    "Garanti sans virus. www.avg.com",
    "L'absence de virus dans ce courrier électronique a été vérifiée par le logiciel antivirus.",
)


SERVICES = (
    "SERVICE CLIENTS", "SUPPORT TECHNIQUE", "DIRECTION COMMERCIALE", "SERVICE COMPTABILITÉ", "RESSOURCES HUMAINES",
    "SERVICE APRÈS-VENTE", "ADMINISTRATION DES VENTES", "PÔLE RELATION CLIENT", "ASSISTANCE", "SERVICE TECHNIQUE",
    "DIRECTION", "SECRÉTARIAT", "SERVICE PAIE", "BUREAU D'ÉTUDES", "LOGISTIQUE", "HOTLINE",
)
PROMOS = (
    "Découvrez nos nouveautés sur {site}",
    "Nouveau : prenez rendez-vous en ligne sur {site}/rdv",
    "Retrouvez-nous au salon professionnel de {ville}, du 12 au 14 mars, stand B{n}",
    "Inscrivez-vous à notre lettre d'information pour suivre notre actualité",
    "Notre catalogue {annee} est disponible, demandez-le à votre conseiller",
    "{societe} fête ses {n} ans : merci de votre confiance",
    "Élu service client de l'année dans sa catégorie",
    "Fermeture annuelle du 5 au 23 août",
    "Nos bureaux seront fermés du 24 décembre au 2 janvier inclus.",
)
JURIDIQUE = (
    "{societe} - SAS au capital de {capital} € - RCS {ville} {siren}",
    "SARL au capital de {capital} euros – SIRET {siren} 000{n}",
    "Siège social : {rue}, {cp} {ville}",
    "N° TVA intracommunautaire : FR{n}{siren}",
    "Organisme de formation enregistré sous le n° {siren}",
    "Certifié ISO 9001 - Qualiopi",
    "Association loi 1901 - SIRET {siren} 000{n}",
)
# Phrases d'un service de support : en fin de corps (avant la formule de fin), ou en pied de signature.
SUPPORT_AVANT = (
    "Pour toute nouvelle demande, merci de créer un ticket depuis votre espace client.",
    "Vous pouvez suivre l'avancement de votre demande à tout moment depuis notre portail d'assistance.",
    "Merci de ne pas modifier l'objet de ce message afin de conserver l'historique de votre demande.",
    "Sans réponse de votre part sous 5 jours ouvrés, ce ticket sera clôturé automatiquement.",
    "Afin de traiter votre demande au plus vite, merci de rappeler votre numéro de dossier dans chaque échange.",
    "Notre support est joignable du lundi au vendredi, de 9h à 12h et de 14h à 18h, au {fixe}.",
    "Nous restons à votre disposition pour tout complément d'information.",
    "N'hésitez pas à revenir vers nous si le problème persiste.",
    "Retrouvez nos tutoriels et notre base de connaissances en ligne :",
    "https://support.{domaine}/",
    "https://assistance.{domaine}/tickets/{n}{n}",
    "Besoin d'aide ? Consultez notre centre d'assistance : https://aide.{domaine}",
    "Référence de votre demande : #{n}{n}{n}",
    "Si cette réponse résout votre problème, vous pouvez clôturer la demande depuis votre espace.",
)
SUPPORT_APRES = SUPPORT_AVANT + (
    "Votre avis nous intéresse : prenez une minute pour évaluer notre réponse.",
    "https://support.{domaine}/satisfaction",
    "Ce message a été envoyé depuis une adresse qui ne reçoit pas de réponse.",
    "Ce message est généré par notre outil de suivi des demandes.",
    "Support {societe} - {fixe}",
    "Horaires du support : du lundi au vendredi, 8h30 - 18h",
)
EQUIPES = (
    "L'équipe Support", "Le service client", "L'équipe", "Service Relation Clients", "Votre conseiller",
    "Le support technique", "L'équipe {societe}", "Support {societe}",
)
DONNEES = (
    "Quantité", "Prix", "Total", "Référence", "Désignation", "Date", "Montant", "Statut", "Livré", "En attente",
    "Annulé", "Oui", "Non", "OK", "KO", "Validé", "Refusé", "Lot", "Site", "Code",
)

# Messageries de téléphone : celle d'un correspondant qui écrit parfois depuis son téléphone.
APPAREILS = {
    "gmail": ("gmail_mobile", "gmail_mobile", "samsung"),
    "outlook": ("outlook_mobile",),
    "owa": ("outlook_mobile",),
    "apple": ("ios",),
    "yahoo": ("samsung", "gmail_mobile"),
    "thunderbird": ("samsung", "gmail_mobile"),
}
# Pied ajouté par la messagerie du téléphone ; None : aucun pied.
PIEDS_APPAREIL = {
    "gmail_mobile": (None,),
    "outlook_mobile": ("Obtenir Outlook pour iOS", "Obtenir Outlook pour Android", "Télécharger Outlook pour Android"),
    "samsung": ("Envoyé depuis mon appareil Galaxy", "Envoyé depuis mon smartphone Samsung Galaxy."),
    "ios": ("Envoyé de mon iPhone", "Envoyé de mon iPhone", "Envoyé de mon iPad"),
}
# Relations où l'un des deux répond depuis un outil de suivi des demandes.
CADRES_SUPPORT = ("service client", "support", "éditeur", "prestataire", "banque", "administration", "agence", "secrétariat", "transporteur")
# Pied de message d'un outil de suivi des demandes, sous la signature de l'agent (marques fictives).
OUTIL_PIEDS = (
    "Référence de votre demande : #{n}{n}{n}",
    "Demande n° {n}{n}{n}{n}",
    "Statut de la demande : En cours de traitement",
    "Statut : En attente de votre réponse",
    "Pour ajouter un commentaire, répondez simplement à ce message.",
    "Ce message a été envoyé par le centre d'assistance de {societe}.",
    "Consultez et suivez votre demande en ligne : https://support.{domaine}/demandes/{n}{n}{n}",
    "Voir la demande · Ne plus recevoir de notifications pour cette demande",
    "Vous recevez ce message car vous êtes le demandeur de cette demande.",
    "Comment évaluez-vous notre réponse ? Bonne, je suis satisfait · Mauvaise, je ne suis pas satisfait",
    "Ce ticket sera automatiquement fermé dans 7 jours sans réponse de votre part.",
    "[{code}-{n}{n}{n}]",
)
# Titre posé par un outil de suivi au-dessus de l'historique des échanges.
TITRES_HISTORIQUE = (
    "Historique de la demande", "Vos échanges précédents", "Messages précédents", "Historique de la conversation",
    "Historique de votre demande :", "--- Historique ---",
)
RESEAUX_NOMS = ("LinkedIn", "Facebook", "Instagram", "YouTube", "X")
# Texte qui reste d'une image de signature quand la messagerie l'a retirée.
IMAGES_TEXTE = (
    "[cid:image00{n}.png@01DB{n}C3D.4E5F{n}70]", "[cid:image00{n}.jpg@01DA{n}B21.7C0E{n}A0]", "[logo]", "[Logo]",
    "[signature_{n}{n}{n}]", "[Une image contenant texte, Police, logo, Graphique Description générée automatiquement]",
)


def fill(text: str, p: dict, rng: random.Random) -> str:
    """Remplit un gabarit de ligne avec les données fictives d'une personne."""
    out = text
    while "{n}" in out:
        out = out.replace("{n}", str(rng.randrange(10, 99)), 1)
    return out.format(
        societe=p["societe"] or p["complet"], domaine=p["domaine"], site=f"www.{p['domaine']}", ville=p["ville"],
        rue=p["rue"], cp=p["cp"], fixe=p["fixe"], annee=rng.choice((2024, 2025, 2026)),
        capital=rng.choice(("7 500", "10 000", "38 000", "50 000", "150 000", "1 200 000")),
        siren=f"{rng.randrange(100, 999)} {rng.randrange(100, 999)} {rng.randrange(100, 999)}",
    )


def data_block(rng: random.Random) -> list[str]:
    """Des lignes très courtes collées dans un message : références, noms, cellules d'un tableau."""
    kind = rng.choice(("codes", "nombres", "cellules", "cellules", "noms", "noms", "montants"))
    count = rng.choice((2, 3, 3, 4, 5, 6, 8, 10, 15, 25))
    if kind == "codes":
        prefix = rng.choice(("REF-", "CMD", "FA-", "BL", "DOS-", "A", "", "N°", "SN:", "TK-"))
        return [f"{prefix}{rng.randrange(10**3, 10**7)}" for _ in range(count)]
    if kind == "nombres":
        return [str(rng.randrange(1, 10 ** rng.choice((2, 4, 6, 9)))) for _ in range(count)]
    if kind == "montants":
        return [f"{rng.randrange(1, 5000)},{rng.randrange(100):02d} €" for _ in range(count)]
    if kind == "noms":
        return [
            rng.choice((f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}", rng.choice(NOMS).upper(), rng.choice(PRENOMS)))
            for _ in range(count)
        ]
    cells = (
        lambda: rng.choice(DONNEES),
        lambda: str(rng.randrange(1, 900)),
        lambda: f"{rng.randrange(1, 900)},{rng.randrange(100):02d}",
        lambda: f"{rng.randrange(1, 29):02d}/{rng.randrange(1, 13):02d}/{rng.choice((2024, 2025))}",
    )
    return [rng.choice(cells)() for _ in range(count)]


def mark(message: int, section: int) -> str:
    return chr(_BASE + message * 4 + section)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")


# --- Personnes -----------------------------------------------------------------------------------


def phone(rng: random.Random, prefix: str) -> str:
    digits = (prefix + f" {rng.randrange(100):02d} {rng.randrange(100):02d}").split()
    style = rng.choice(("espace", "espace", "point", "colle", "inter", "inter0"))
    if style == "point":
        return ".".join(digits)
    if style == "colle":
        return "".join(digits)
    if style == "inter":
        return "+33 " + digits[0][1] + " " + " ".join(digits[1:])
    if style == "inter0":
        return "+33 (0)" + digits[0][1] + " " + " ".join(digits[1:])
    return " ".join(digits)


def make_people(spec: dict, thread: dict, rng: random.Random) -> list[dict]:
    people = []
    domains: dict[str, str] = {}
    for given, written in zip(spec["participants"], thread["participants"]):
        first, last = given["prenom"], given["nom"]
        company = (written.get("societe") or "").strip() or None
        if given["type"] == "particulier":
            company = None
        local = rng.choice(
            (f"{slug(first)}.{slug(last)}", f"{slug(first)[0]}.{slug(last)}", f"{slug(first)}{slug(last)}",
             f"{slug(last)}.{slug(first)}", f"{slug(first)}.{slug(last)}{rng.randrange(60, 99)}")
        ).replace("-", "" if rng.random() < 0.5 else "-")
        if company:
            # Deux personnes de la même société partagent son domaine.
            key = slug(company)[:28].strip("-") or "societe"
            domain = domains.setdefault(key, f"{key}.{rng.choice(('fr', 'fr', 'com', 'eu', 'net'))}")
        else:
            domain = rng.choice(FOURNISSEURS)
        city = (written.get("ville") or "").strip() or "Lyon"
        person = {
            "prenom": first,
            "nom": last,
            "complet": f"{first} {last}",
            "affiche": rng.choice((f"{first} {last}",) * 5 + (f"{last.upper()} {first}", f"{first} {last.upper()}")),
            "email": f"{local}@{domain}",
            "fonction": (written.get("fonction") or "").strip() or None,
            "societe": company,
            "domaine": domain,
            "ville": city,
            "rue": f"{rng.randrange(1, 180)} {rng.choice(RUES)}",
            "cp": f"{rng.randrange(1, 96):02d}{rng.randrange(0, 1000):03d}",
            "fixe": phone(rng, rng.choice(FIXES)),
            "mobile": phone(rng, MOBILE),
            "client": rng.choices([c for c, _ in CLIENTS], [w for _, w in CLIENTS])[0],
            "langue_client": "en" if rng.random() < 0.12 else "fr",
            "aere": rng.random() < 0.82,
            # Mise en lignes du corps : un paragraphe par ligne, une phrase par ligne, ou largeur fixe.
            "corps": rng.choices(("bloc", "phrases", "largeur"), (45, 35, 20))[0],
            "largeur": rng.randrange(55, 92),
        }
        person["signature"] = make_signature(person, rng)
        people.append(person)
    return people


def make_signature(p: dict, rng: random.Random) -> dict:
    """La signature complète d'une personne, et sa forme courte pour ses réponses suivantes."""
    tel = rng.choice(("Tél : ", "Tél. : ", "Tel : ", "T : ", "T. ", "Tél. ", "Ligne directe : ", "Standard : ", "☎ "))
    mob = rng.choice(("Mobile : ", "Mob. : ", "Port. : ", "Portable : ", "M : ", "M. ", "GSM : ", "📱 "))
    site = f"www.{p['domaine']}"
    name = rng.choice((p["complet"], p["complet"], p["affiche"]))
    pro = bool(p["societe"])
    if pro:
        layout = rng.choices(
            ("nom", "prenom", "poste", "complet", "compact", "adresse", "equipe", "aucune"), (5, 5, 18, 30, 10, 20, 6, 6)
        )[0]
    else:
        layout = rng.choices(("nom", "prenom", "particulier", "aucune"), (34, 34, 12, 20))[0]
    lines: list = []
    contact = [tel + p["fixe"]]
    if rng.random() < 0.6:
        contact.append(mob + p["mobile"])
    if rng.random() < 0.65:
        contact.append(rng.choice(("", "Email : ", "Mail : ", "Courriel : ", "@ : ", "E-mail : ")) + p["email"])
    if rng.random() < 0.6:
        link = rng.choice((site, site, f"https://{site}", f"https://{site}/contact"))
        contact.append(rng.choice(("", "", "Site : ", "Web : ")) + link)
    if rng.random() < 0.12:
        bullet = rng.choice(("• ", "- ", "> ", "* "))
        contact = [bullet + x for x in contact]
    if layout == "nom":
        lines = [name]
    elif layout == "prenom":
        lines = [rng.choice((p["prenom"], p["prenom"], p["prenom"][0] + ".", p["prenom"][0] + p["nom"][0]))]
    elif layout == "particulier":
        lines = [name, rng.choice((p["mobile"], f"{p['rue']}, {p['cp']} {p['ville']}", p["email"]))]
    elif layout == "equipe":
        lines = [fill(rng.choice(EQUIPES), p, rng)] + ([p["societe"]] if rng.random() < 0.5 else [])
        lines += contact[: rng.choice((0, 1, 2))]
    elif layout == "poste":
        lines = [name] + [x for x in (p["fonction"], p["societe"]) if x] + contact[: rng.choice((0, 0, 1, 2))]
    elif layout == "complet":
        lines = [name] + [x for x in (p["fonction"], p["societe"]) if x] + contact
    elif layout == "compact":
        lines = [name + (rng.choice((" | ", " - ", " – ", ", ")) + p["fonction"] if p["fonction"] else "")]
        lines.append(f"{p['societe']}{rng.choice((' - ', ' | ', ' • '))}{p['rue']}{rng.choice((' - ', ', '))}{p['cp']} {p['ville']}")
        lines.append(f"{tel}{p['fixe']} | {mob}{p['mobile']} | {site}")
    elif layout == "adresse":
        lines = [name] + ([p["fonction"]] if p["fonction"] else [])
        city = p["ville"].upper() if rng.random() < 0.5 else p["ville"]
        lines += [None, p["societe"], p["rue"], f"{p['cp']} {city}"] + contact
    rich = pro and layout not in ("prenom", "aucune", "nom")
    if rich:
        # Lignes en capitales : le service, ou le nom de la société.
        if rng.random() < 0.3:
            lines.insert(min(len(lines), rng.choice((1, 2))), rng.choice(SERVICES))
        if rng.random() < 0.35:
            lines = [x.upper() if x == p["societe"] else x for x in lines]
            if p["societe"].upper() not in lines:
                lines.append(p["societe"].upper())
    extras: list[list[str]] = []
    if rich:
        for pool, chance in ((HORAIRES, 0.12), (RESEAUX, 0.12), (PROMOS, 0.18), (JURIDIQUE, 0.22), (ECO, 0.18)):
            if rng.random() < chance:
                text = fill(rng.choice(pool), p, rng)
                extras.append([text.upper() if rng.random() < 0.2 else text])
        if rng.random() < 0.35:
            mention = fill(rng.choice(MENTIONS), p, rng)
            # Une mention longue tient souvent sur plusieurs lignes.
            extras.append(re.split(r"(?<=[.])\s+", mention) if rng.random() < 0.5 else [mention])
        rng.shuffle(extras)
    # Avant la formule de fin : une phrase seule fait partie du corps ; un bloc tout fait de plusieurs
    # lignes avec un lien (le pied de message d'un outil de support) fait partie de la signature.
    support: dict = {"avant": [], "apres": [], "bloc": False}
    if pro and rng.random() < 0.3:
        sentences = [x for x in SUPPORT_AVANT if "https" not in x]
        links = [x for x in SUPPORT_AVANT if "https" in x]
        support["bloc"] = rng.random() < 0.5
        if support["bloc"]:
            block = rng.sample(sentences, rng.choice((1, 2, 2, 3)))
            block.insert(rng.randrange(1, len(block) + 1), rng.choice(links))
            support["avant"] = [fill(x, p, rng) for x in block]
        else:
            support["avant"] = [fill(x, p, rng) for x in rng.sample(sentences, rng.choice((0, 1, 1)))]
        support["apres"] = [fill(x, p, rng) for x in rng.sample(SUPPORT_APRES, rng.choice((0, 1, 2, 3, 4)))]
    short = rng.choice(([], [p["prenom"]], [p["prenom"]], [name], lines[:1]))
    return {
        "lignes": lines,
        "extras": extras,
        "support": support,
        "courte": short,
        "tiret": rng.random() < 0.08,
        "tableau": layout in ("complet", "adresse", "poste") and rng.random() < 0.2,
        "logo": rng.random() < 0.3,
    }


def add_variants(people: list[dict], spec: dict, alt: random.Random) -> None:
    """Variantes tirées à part (`alt`) : téléphone, langue de la messagerie, outil de suivi, signature.

    Le tirage principal des personnes et des signatures reste celui des jeux précédents.
    """
    support = any(word in spec["cadre"] for word in CADRES_SUPPORT)
    for i, p in enumerate(people):
        base = p["client"]
        p["appareil"] = p["outil"] = None
        p["word"] = False
        p["outil_pied"] = []
        if base != "texte" and alt.random() < 0.15:
            p["client"] = p["appareil"] = alt.choice(APPAREILS[base])
        if p["langue_client"] == "fr" and alt.random() < 0.07:
            p["langue_client"] = alt.choice(langues.LANGUES)
        if p["client"] == "outlook" and alt.random() < 0.4:
            # Texte collé depuis un traitement de texte : `<span>` imbriqués, `<font>`, listes Word.
            p["word"] = True
        if i > 0 and p["societe"] and base != "texte" and alt.random() < (0.3 if support else 0.02):
            p["client"] = p["outil"] = alt.choice(("outil_citation", "outil_historique"))
            p["appareil"] = None
            code = "".join(alt.choice("ABCDEFGHJKLMNPRSTUVW") for _ in range(alt.choice((2, 3, 4))))
            pieds = alt.sample(OUTIL_PIEDS, alt.choice((1, 2, 2, 3)))
            p["outil_pied"] = [fill(x.replace("{code}", code), p, alt) for x in pieds]
        sig = p["signature"]
        rich = p["societe"] and len([x for x in sig["lignes"] if x]) >= 3
        sig["colonnes"] = rich and not sig["tableau"] and alt.random() < 0.15
        sig["reseaux"] = None
        if p["societe"] and alt.random() < 0.1:
            names = alt.sample(RESEAUX_NOMS, alt.choice((2, 3, 3, 4)))
            sig["reseaux"] = {
                "noms": names,
                "sep": alt.choice((" | ", " · ", "  ", " - ")),
                # Icônes seules : la ligne ne garde que son texte d'appel.
                "icones": alt.random() < 0.4,
                "appel": alt.choice(("Suivez-nous :", "Suivez-nous sur", "Retrouvez-nous sur :", "Rejoignez-nous :")),
            }
        sig["banniere"] = None
        if rich and alt.random() < 0.1:
            kind = alt.choice(("image", "image", "texte", "promo"))
            text = fill(alt.choice(IMAGES_TEXTE if kind == "texte" else PROMOS), p, alt) if kind != "image" else None
            sig["banniere"] = {"texte": text, "lien": f"https://www.{p['domaine']}/{alt.choice(('actualites', 'salon', 'offre', 'evenement'))}"}


# Tranches de numéros pour la fiction : un téléphone écrit par le grand modèle dans le texte y est ramené.
_TELEPHONE = re.compile(r"(?<![\d+\-/])(?:\+33\s?(?:\(0\)\s?)?[1-9]|0[1-9])(?:[ .\-]?\d{2}){4}(?!\d)")


def fiction_phones(text: str) -> str:
    """Ramène chaque numéro français du texte dans une tranche réservée à la fiction, sans hasard."""

    def swap(match: re.Match) -> str:
        found = match.group(0)
        digits = re.sub(r"\D", "", found)
        first = digits[-9]
        prefix = MOBILE if first in "67" else FIXES[(int(first) - 1) % len(FIXES)]
        new = (prefix.replace(" ", "") + digits[-4:])[1:]
        positions = [i for i, c in enumerate(found) if c.isdigit()][-9:]
        out = list(found)
        for pos, digit in zip(positions, new):
            out[pos] = digit
        return "".join(out)

    return _TELEPHONE.sub(swap, text)


# --- Contenu d'un message ------------------------------------------------------------------------
# Un message est une suite d'éléments : None (ligne vide), ou une liste de morceaux (texte, section)
# sur une même ligne, ou ("ul", [éléments]) pour une liste à puces, ou ("table", [lignes]).


def message_items(msg: dict, spec_msg: dict, person: dict, first_by_author: bool, rng: random.Random) -> list:
    items: list = []
    blank = person["aere"]
    paragraphs = [p.strip() for p in msg["paragraphes"] if p.strip()]
    salutation = (msg.get("salutation") or "").strip()
    closing = (msg.get("formule") or "").strip()
    if salutation and spec_msg["salutation"] == "fusionnee" and paragraphs:
        items.append([(salutation, SALUTATION), (paragraphs.pop(0), CORPS)])
    elif salutation:
        items.append([(salutation, SALUTATION)])
        if rng.random() < (0.85 if blank else 0.3):
            items.append(None)
    corps_start = len(items)
    bullets: list = []
    as_list = rng.random() < 0.45
    # Parfois, des données collées dans le message : des lignes d'un ou deux mots.
    data = rng.randrange(len(paragraphs)) if paragraphs and rng.random() < 0.06 else None

    def flush() -> None:
        if bullets:
            items.append(("ul", list(bullets)) if as_list else None)
            if not as_list:
                items.pop()
                items.extend(bullets)
            bullets.clear()

    for k, paragraph in enumerate(paragraphs):
        if paragraph.startswith("- "):
            text = paragraph[2:].strip() if as_list else paragraph
            bullets.append([(text, CORPS)])
            continue
        flush()
        if items and items[-1] is not None and blank and k > 0:
            items.append(None)
        if person["corps"] == "phrases":
            pieces = re.split(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Þ0-9«(])", paragraph)
        elif person["corps"] == "largeur":
            pieces = textwrap.wrap(paragraph, person["largeur"]) or [paragraph]
        else:
            pieces = [paragraph]
        items.extend([(piece, CORPS)] for piece in pieces)
        if data is not None and k == data:
            items.extend([None] if blank else [])
            items.extend([(x, CORPS)] for x in data_block(rng))
    flush()

    inserts: list[str] = []
    if rng.random() < 0.14:
        inserts.append(fill(rng.choice(SUPPORT_APRES), person, rng))
    if rng.random() < 0.14:
        path = rng.choice(("", "aide", "contact", "espace-client", f"commande/{rng.randrange(10**4, 10**6)}", f"docs/guide-{rng.randrange(1, 40)}.pdf", f"suivi?id={rng.randrange(10**5, 10**7)}", "faq#livraison"))
        link = f"https://{rng.choice(('www.', 'www.', '', 'app.', 'portail.'))}{person['domaine'] if person['societe'] else 'exemple-service.example'}/{path}"
        inserts.append(rng.choice((link, link, f"<{link}>", f"Lien : {link}", f"Voir ici : {link}", f"{link} (lien valable 7 jours)")))
    for text in inserts:
        items.insert(rng.randrange(corps_start, len(items) + 1), [(text, CORPS)])

    signature = person["signature"]
    sig_lines = signature["lignes"] if first_by_author or rng.random() < 0.7 else signature["courte"]
    extras = signature["extras"] if sig_lines is signature["lignes"] else []
    # Depuis un téléphone, la signature se réduit souvent au prénom et au pied de l'appareil.
    draw = rng.random()
    mobile = draw < 0.07 or (person.get("appareil") is not None and draw < 0.4)
    if mobile:
        sig_lines, extras = (sig_lines[:1] if rng.random() < 0.5 else []), []
    tail: list = []
    full = sig_lines is signature["lignes"] and not mobile
    if full and signature["support"]["avant"] and signature["support"]["bloc"]:
        tail.extend([(x, SIGNATURE)] for x in signature["support"]["avant"])
        if rng.random() < 0.7:
            tail.append(None)
    elif full and signature["support"]["avant"]:
        if items and items[-1] is not None and blank:
            items.append(None)
        items.extend([(x, CORPS)] for x in signature["support"]["avant"])
    if closing:
        tail.append([(closing, SIGNATURE)])
        if sig_lines and rng.random() < 0.35:
            tail.append(None)
    if sig_lines and signature["tiret"]:
        tail.append([("--", SIGNATURE)])
    if sig_lines and signature["tableau"] and sig_lines is signature["lignes"]:
        tail.append(("table", [[(x, SIGNATURE)] for x in sig_lines if x]))
    elif sig_lines and signature.get("colonnes") and sig_lines is signature["lignes"]:
        # Signature en colonnes : l'identité à gauche, les coordonnées à droite.
        rows = [[(x, SIGNATURE)] for x in sig_lines if x]
        identity = 1 + sum(1 for x in (person["fonction"], person["societe"]) if x and x in sig_lines)
        tail.append(("cols", rows, min(identity, len(rows) - 1)))
    else:
        tail.extend(None if x is None else [(x, SIGNATURE)] for x in sig_lines)
    if full and signature.get("reseaux"):
        tail.append(("liens", signature["reseaux"], person["domaine"]))
    for group in extras:
        tail.extend([None] if rng.random() < 0.8 else [])
        tail.extend([(x, SIGNATURE)] for x in group)
    if full and signature.get("banniere"):
        banner = signature["banniere"]
        tail.append(("banner", [[(banner["texte"], SIGNATURE)]] if banner["texte"] else [], banner["lien"]))
    if full and signature["support"]["apres"]:
        tail.append(None)
        tail.extend([(x, SIGNATURE)] for x in signature["support"]["apres"])
    if person.get("outil_pied"):
        # Le pied de l'outil de suivi, sous chaque message de l'agent.
        tail.append(None)
        tail.extend([(x, SIGNATURE)] for x in person["outil_pied"])
    if mobile:
        footers = PIEDS_APPAREIL.get(person.get("appareil") or "", MOBILES)
        if person["langue_client"] in langues.LANGUES and person.get("appareil") in (None, "ios", "samsung"):
            footers = langues.MOBILES[person["langue_client"]]
        footer = rng.choice(footers)
        if footer:
            tail.extend([None, [(footer, SIGNATURE)]])
    if rng.random() < 0.03:
        tail.extend([None, [(rng.choice(ANTIVIRUS), SIGNATURE)]])
    if tail:
        if items and items[-1] is not None and (blank or rng.random() < 0.5):
            items.append(None)
        items.extend(tail)
    return items


def chunk(parts: list, message: int) -> str:
    return " ".join(mark(message, section) + html.escape(text, quote=False) for text, section in parts)


def word_line(rng: random.Random) -> tuple[str, str]:
    """Une ligne de texte collé depuis un traitement de texte : `<span>` imbriqués, parfois `<font>`."""
    font = rng.choice(("&quot;Calibri&quot;,sans-serif", "&quot;Arial&quot;,sans-serif", "&quot;Verdana&quot;,sans-serif", "&quot;Times New Roman&quot;,serif"))
    color = rng.choice(("#1F497D", "black", "#002060", "windowtext"))
    size = rng.choice(("10.0pt", "11.0pt", "11.0pt", "12.0pt"))
    open_, close = f'<span style="font-size:{size};font-family:{font};color:{color}">', "</span>"
    if rng.random() < 0.4:
        open_, close = f'<span lang="FR">{open_}', close + "</span>"
    if rng.random() < 0.25:
        open_, close = f'<font face="Arial" size="2">{open_}', close + "</font>"
    if rng.random() < 0.2:
        open_, close = open_ + '<span style="mso-fareast-language:FR">', "</span>" + close
    return f'<p class="MsoNormal">{open_}{{}}<o:p></o:p>{close}</p>', f'<p class="MsoNormal">{open_}<o:p>&nbsp;</o:p>{close}</p>'


def word_list(rows: list, message: int, rng: random.Random) -> str:
    """Une liste Word : chaque puce est un paragraphe, la puce elle-même est du texte caché aux autres."""
    numbered = rng.random() < 0.25
    symbol = rng.choice(("·", "·", "o", "§", "-"))
    out = []
    for n, parts in enumerate(rows):
        bullet = f"{n + 1}." if numbered else symbol
        out.append(
            f'<p class="MsoListParagraph" style="margin-left:36.0pt;text-indent:-18.0pt;mso-list:l0 level1 lfo1">'
            f'<![if !supportLists]><span style="font-family:Symbol"><span style="mso-list:Ignore">{bullet}'
            f'<span style="font:7.0pt &quot;Times New Roman&quot;">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; </span></span></span>'
            f"<![endif]>{chunk(parts, message)}<o:p></o:p></p>"
        )
    return "".join(out)


def links_html(item: tuple, message: int) -> tuple[str, str]:
    """La ligne des réseaux sociaux : liens texte, ou icônes précédées d'un texte d'appel."""
    social, domain = item[1], item[2]
    m = mark(message, SIGNATURE)
    if social["icones"]:
        icons = "".join(f'<a href="https://www.{domain}/suivre/{slug(n)}"><img src="cid:{slug(n)}.png" width="20" height="20" alt="{n}"></a>&nbsp;' for n in social["noms"])
        return f"{m}{html.escape(social['appel'], quote=False)} {icons}", social["appel"]
    links = social["sep"].join(f'<a href="https://www.{domain}/suivre/{slug(n)}">{n}</a>' for n in social["noms"])
    text = social["sep"].join(social["noms"])
    if social["appel"].endswith(":"):
        return f"{m}{html.escape(social['appel'], quote=False)} {links}", f"{social['appel']} {text}"
    return m + links, text


def items_to_html(items: list, message: int, client: str, person: dict, rng: random.Random) -> str:
    word = client == "outlook" and person.get("word")
    if word:
        line, empty = word_line(rng)
    elif client == "outlook":
        line, empty = '<p class="MsoNormal">{}<o:p></o:p></p>', '<p class="MsoNormal"><o:p>&nbsp;</o:p></p>'
    elif client in ("gmail_mobile", "samsung"):
        line, empty = '<div dir="auto">{}</div>', '<div dir="auto"><br></div>'
    elif client in ("outlook_mobile", "ios"):
        line, empty = '<div dir="ltr">{}</div>', '<div dir="ltr"><br></div>'
    elif client in ("outil_citation", "outil_historique"):
        line, empty = '<p dir="ltr" style="margin:0 0 8px">{}</p>', '<p dir="ltr" style="margin:0 0 8px"><br></p>'
    elif client == "owa":
        style = 'class="elementToProof" style="font-family: Aptos, Calibri, Helvetica, sans-serif; font-size: 11pt; color: rgb(0, 0, 0);"'
        line, empty = f"<div {style}>{{}}</div>", f"<div {style}><br></div>"
    elif client in ("thunderbird", "texte"):
        line, empty = "{}<br>", "<br>"
    else:
        line, empty = "<div>{}</div>", "<div><br></div>"
    out = []
    for item in items:
        if item is None:
            out.append(empty)
        elif isinstance(item, tuple) and item[0] == "ul" and word:
            out.append(word_list(item[1], message, rng))
        elif isinstance(item, tuple) and item[0] == "ul":
            tag = "ol" if rng.random() < 0.15 else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{chunk(parts, message)}</li>" for parts in item[1]) + f"</{tag}>")
        elif isinstance(item, tuple) and item[0] == "cols":
            rows, cut = item[1], item[2]
            if rng.random() < 0.5:
                cols = ["<br>".join(chunk(parts, message) for parts in group) for group in (rows[:cut], rows[cut:])]
            else:
                cols = ["".join(f'<p style="margin:0">{chunk(parts, message)}</p>' for parts in group) for group in (rows[:cut], rows[cut:])]
            logo = f'<td style="padding-right:12px;vertical-align:top"><img src="cid:logo{rng.randrange(1, 9)}.png" width="80"></td>' if person["signature"]["logo"] else ""
            out.append(
                f'<table cellpadding="0" cellspacing="0" border="0" style="font-family:Arial;font-size:9pt"><tbody><tr>{logo}'
                f'<td style="padding-right:12px;border-right:2px solid #{rng.choice(("c00", "0a5", "246", "999"))};vertical-align:top">{cols[0]}</td>'
                f'<td style="padding-left:12px;vertical-align:top">{cols[1]}</td></tr></tbody></table>'
            )
        elif isinstance(item, tuple) and item[0] == "liens":
            out.append(line.format(links_html(item, message)[0]))
        elif isinstance(item, tuple) and item[0] == "banner":
            out.append(f'<div><a href="{item[2]}"><img src="cid:banniere{rng.randrange(1, 9)}.jpg" width="600" height="{rng.choice((90, 120, 150))}" alt=""></a></div>')
            out.extend(line.format(chunk(parts, message)) for parts in item[1])
        elif isinstance(item, tuple) and item[0] == "table":
            logo = f'<td style="padding-right:12px"><img src="cid:image00{rng.randrange(1, 9)}.png" width="96"></td>' if person["signature"]["logo"] else ""
            cell = "<br>".join(chunk(parts, message) for parts in item[1])
            out.append(f'<table cellpadding="0" cellspacing="0" border="0"><tbody><tr>{logo}<td style="font-size:10pt;color:#444">{cell}</td></tr></tbody></table>')
        else:
            out.append(line.format(chunk(item, message)))
    return "".join(out)


# --- En-têtes de citation ------------------------------------------------------------------------


def address(p: dict, rng: random.Random) -> str:
    return rng.choice((f"{p['affiche']} <{p['email']}>",) * 4 + (p["affiche"], p["email"]))


def wrote_line(client: str, lang: str, author: dict, when: datetime, rng: random.Random) -> str:
    day, month = when.weekday(), when.month - 1
    hm = f"{when.hour:02d}:{when.minute:02d}"
    hm12 = f"{(when.hour - 1) % 12 + 1}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"
    full = f"{author['affiche']} <{author['email']}>"
    if lang in langues.LANGUES:
        kind = {"gmail": "gmail", "gmail_mobile": "gmail", "apple": "apple", "ios": "apple"}.get(client, "simple")
        name = rng.choice((author["affiche"], author["affiche"], author["email"]))
        return langues.wrote(kind, lang, full, name, when)
    if client == "gmail_mobile":
        # Gmail sur téléphone : une virgule à la place de « à ».
        if lang == "en":
            return f"On {DAYS[day][:3]}, {MONTHS[month][:3]} {when.day}, {when.year}, {hm12} {full} wrote:"
        return f"Le {JOURS[day][:3]}. {when.day} {MOIS_ABR[month]} {when.year}, {hm}, {full} a écrit :"
    if client == "ios":
        if lang == "en":
            return f"On {MONTHS[month][:3]} {when.day}, {when.year}, at {hm12}, {full} wrote:"
        return f"Le {when.day} {MOIS_ABR[month]} {when.year} à {hm}, {full} a écrit\xa0:"
    if client == "outil_citation":
        # Outil de suivi : jour sans année, et une espace avant la virgule.
        if lang == "en":
            return f"On {DAYS[day][:3]}, {when.day} {MONTHS[month][:3]} at {hm12} , {full} wrote:"
        return f"Le {JOURS[day][:3]}. {when.day} {MOIS_ABR[month]} à {hm} , {full} a écrit :"
    if client == "gmail":
        if lang == "en":
            return f"On {DAYS[day][:3]}, {MONTHS[month][:3]} {when.day}, {when.year} at {hm12} {full} wrote:"
        return f"Le {JOURS[day][:3]}. {when.day} {MOIS_ABR[month]} {when.year} à {hm}, {full} a écrit :"
    if client == "apple":
        if lang == "en":
            return f"On {when.day} {MONTHS[month][:3]} {when.year}, at {hm}, {full} wrote:"
        return f"Le {when.day} {MOIS_ABR[month]} {when.year} à {hm}, {full} a écrit :"
    if client == "yahoo":
        if lang == "en":
            return f"On {DAYS[day]}, {MONTHS[month]} {when.day}, {when.year} at {hm12} GMT+1, {full} wrote:"
        return f"Le {JOURS[day]} {when.day} {MOIS[month]} {when.year} à {hm}:{when.second:02d} UTC+{rng.choice((1, 2))}, {full} a écrit :"
    name = rng.choice((author["affiche"], author["affiche"], author["email"]))
    if lang == "en":
        return f"On {when.day:02d}/{when.month:02d}/{when.year} {hm}, {name} wrote:"
    return f"Le {when.day:02d}/{when.month:02d}/{when.year} à {hm}, {name} a écrit :"


def wrote_lines(client: str, lang: str, author: dict, when: datetime, rng: random.Random, wrap: bool) -> list[str]:
    """La ligne « a écrit », parfois coupée en deux comme le fait une messagerie en texte."""
    line = wrote_line(client, lang, author, when, rng)
    cut = line.rfind(" ", 0, rng.randrange(48, 74)) if wrap and len(line) > 60 else -1
    return [line[:cut], line[cut + 1 :]] if cut > 20 else [line]


def header_fields(client: str, lang: str, quoted: dict, forward: bool, rng: random.Random) -> list[tuple[str, str]]:
    """Le bloc « De / Envoyé / À / Objet » d'un message cité ou transféré : (champ, valeur)."""
    author, to, when, subject = quoted["auteur"], quoted["a"], quoted["date"], quoted["objet"]
    day, month = when.weekday(), when.month - 1
    hm = f"{when.hour:02d}:{when.minute:02d}"
    sender = rng.choice((f"{author['affiche']} <{author['email']}>",) * 3 + (author["affiche"], f"{author['affiche']} [mailto:{author['email']}]"))
    receiver = "; ".join(rng.choice((p["affiche"], f"{p['affiche']} <{p['email']}>", p["email"])) for p in to)
    if rng.random() < 0.1:
        # Plusieurs destinataires : la ligne « À » s'allonge, et se coupe parfois en texte brut.
        domain = to[0]["domaine"]
        extra = []
        for _ in range(rng.choice((1, 2, 3, 5))):
            first, last = rng.choice(PRENOMS), rng.choice(NOMS)
            extra.append(f"{first} {last} <{slug(first)}.{slug(last)}@{domain}>" if rng.random() < 0.6 else f"{first} {last}")
        receiver = "; ".join([receiver] + extra)
    h12 = f"{(when.hour - 1) % 12 + 1}:{when.minute:02d}"
    ampm = "AM" if when.hour < 12 else "PM"
    if lang in langues.LANGUES:
        names = langues.CHAMPS_SIMPLES[lang] if client == "thunderbird" else langues.CHAMPS[lang]
        date = langues.long_date(lang, when) if client != "thunderbird" else f"{when.day:02d}.{when.month:02d}.{when.year} {hm}"
        fields = [(names[0], sender), (names[1], date), (names[2], receiver), (names[4], subject)]
        cc = names[3]
    elif lang == "en":
        date = f"{DAYS[day]}, {MONTHS[month]} {when.day}, {when.year} {h12} {ampm}"
        fields = [("From:", sender), ("Sent:", date), ("To:", receiver), ("Subject:", subject)]
        cc = "Cc:"
    elif client == "outlook_mobile":
        # Outlook sur téléphone écrit souvent la date à l'anglaise, même réglé en français.
        date = rng.choice((
            f"{DAYS[day]}, {MONTHS[month]} {when.day}, {when.year} {h12}:{when.second:02d} {ampm}",
            f"{JOURS[day]}, {MOIS[month]} {when.day}, {when.year} {hm}",
            f"{JOURS[day]} {when.day} {MOIS[month]} {when.year} {hm}",
        ))
        fields = [("De :", sender), ("Envoyé :", date), ("À :", receiver), ("Objet :", subject)]
        cc = "Cc :"
    else:
        date = f"{JOURS[day]} {when.day} {MOIS[month]} {when.year} {hm}"
        colon = rng.choice((" :", " :", ":"))
        sent = rng.choice(("Envoyé", "Envoyé", "Date")) if client != "apple" else "Date"
        fields = [(f"De{colon}", sender), (f"{sent}{colon}", date), (f"À{colon}", receiver), (f"Objet{colon}", subject)]
        cc = f"Cc{colon}"
    if client in ("apple", "gmail") and forward:
        # Ces messageries donnent l'objet avant la date, ou la date avant le destinataire.
        fields = [fields[0], fields[1], fields[3], fields[2]] if client == "gmail" else [fields[0], fields[3], fields[1], fields[2]]
    if quoted["cc"] and rng.random() < 0.8:
        fields.insert(3, (cc, quoted["cc"]["affiche"] + f" <{quoted['cc']['email']}>"))
    if rng.random() < 0.03:
        fields.append(("Importance:" if lang == "en" else "Importance :", rng.choice(("Haute", "High", "Élevée"))))
    if rng.random() < 0.03:
        names = ("facture.pdf", "image001.png", "devis_signe.pdf", "IMG_2041.jpg", "releve.xlsx", "capture.png", "contrat.docx")
        files = "; ".join(rng.sample(names, rng.choice((1, 2, 3))))
        fields.append(("Attachments:" if lang == "en" else "Pièces jointes :", files))
    return fields


def quote_html(client: str, lang: str, quoted: dict, inner: str, q: int, forward: bool, rng: random.Random) -> str:
    e = mark(q, ENTETE)

    def esc(text: str) -> str:
        return html.escape(text, quote=False)

    def bold_fields(sep: str = "<br>") -> str:
        fields = header_fields(client, lang, quoted, forward, rng)
        rule = f"{e}________________________________{sep}" if rng.random() < 0.1 else ""
        if rng.random() < 0.2:
            return rule + sep.join(f"{e}{esc(name)} {esc(value)}" for name, value in fields)
        return rule + sep.join(f"<b>{e}{esc(name)}</b> {esc(value)}" for name, value in fields)

    def wrote(kind: str = client) -> str:
        parts = wrote_lines(kind, lang, quoted["auteur"], quoted["date"], rng, rng.random() < 0.06)
        return "<br>".join(e + esc(part) for part in parts)

    if client.startswith("outil") and forward:
        client = "owa"
    if client == "gmail_mobile":
        if forward:
            client = "gmail"
        else:
            parts = wrote_lines(client, lang, quoted["auteur"], quoted["date"], rng, rng.random() < 0.1)
            header = "<br>".join(e + esc(part) for part in parts)
            return f'<br><br><div class="gmail_quote gmail_quote_container"><div dir="ltr" class="gmail_attr">{header}<br></div><blockquote class="gmail_quote" style="margin:0 0 0 .8ex;border-left:1px #ccc solid;padding-left:1ex">{inner}</blockquote></div>'
    if client == "outlook_mobile":
        rows = "<br>".join(f"<b>{e}{esc(name)}</b> {esc(value)}" for name, value in header_fields(client, lang, quoted, forward, rng))
        return f'<div id="ms-outlook-mobile-body-separator-line" dir="auto"><br></div><hr style="display:inline-block;width:98%" tabindex="-1"><div id="divRplyFwdMsg" dir="ltr"><font face="Calibri, sans-serif" style="font-size:11pt" color="#000000">{rows}</font><div>&nbsp;</div></div>{inner}'
    if client == "samsung":
        # Samsung : un bloc « Message d'origine » en lignes simples, puis le message cité sans retrait.
        when, author = quoted["date"], quoted["auteur"]
        offset = rng.choice(("GMT+01:00", "GMT+02:00", "UTC+01:00"))
        date = rng.choice((f"{when.day:02d}/{when.month:02d}/{when.year} {when.hour:02d}:{when.minute:02d}", f"{when.year}-{when.month:02d}-{when.day:02d} {when.hour:02d}:{when.minute:02d}")) + f" ({offset})"
        to = "; ".join(p["email"] if rng.random() < 0.5 else p["affiche"] for p in quoted["a"])
        if lang in langues.LANGUES:
            names = langues.CHAMPS_SIMPLES[lang]
            title = langues.ORIGINE_MOBILE[lang]
            fields = [(names[0], f"{author['affiche']} <{author['email']}>"), (names[1], date), (names[2], to), (names[4], quoted["objet"])]
        elif lang == "en":
            title = "-------- Original message --------"
            fields = [("From:", f"{author['affiche']} <{author['email']}>"), ("Date:", date), ("To:", to), ("Subject:", quoted["objet"])]
        else:
            title = "-------- Message d'origine --------" if not forward else "-------- Message transféré --------"
            fields = [("De :", f"{author['affiche']} <{author['email']}>"), ("Date :", date), ("À :", to), ("Objet :", quoted["objet"])]
        rows = "".join(f"<div>{e}{esc(name)} {esc(value)} </div>" for name, value in fields)
        return f'<div dir="auto"><br></div><div align="left" dir="auto" style="font-size:100%;color:#000000"><!-- originalMessage --><div>{e}{esc(title)}</div>{rows}<div><br></div></div>{inner}'
    if client == "ios":
        if forward:
            client = "apple"
        else:
            header = wrote()
            return f'<div dir="ltr"><br><blockquote type="cite">{header}<br><br></blockquote></div><blockquote type="cite"><div dir="ltr">{inner}</div></blockquote>'
    if client == "outil_citation":
        header = wrote()
        return f'<div class="helpdesk_quote"><blockquote class="helpdesk_quote" style="margin:0 0 0 .8ex;border-left:1px solid #ccc;padding-left:1ex">{header}<br><div>{inner}</div></blockquote></div>'
    if client == "outlook":
        origin = ""
        if rng.random() < 0.15:
            text = "-----Original Message-----" if lang == "en" else rng.choice(("-----Message d'origine-----", "-----Message d'origine-----", "----- Mail original -----"))
            text = langues.ORIGINE.get(lang, text)
            origin = f'<p class="MsoNormal">{e}{text}<o:p></o:p></p>'
        border = '<div style="border:none;border-top:solid #E1E1E1 1.0pt;padding:3.0pt 0cm 0cm 0cm">' if not origin else "<div>"
        return f'<p class="MsoNormal"><o:p>&nbsp;</o:p></p><div>{border}{origin}<p class="MsoNormal">{bold_fields()}<o:p></o:p></p></div></div><p class="MsoNormal"><o:p>&nbsp;</o:p></p>{inner}'
    if client == "owa":
        return f'<div id="appendonsend"></div><hr style="display:inline-block;width:98%" tabindex="-1"><div id="divRplyFwdMsg" dir="ltr"><font face="Calibri, sans-serif" style="font-size:11pt" color="#000000">{bold_fields()}</font><div>&nbsp;</div></div>{inner}'
    if client == "gmail":
        if forward:
            title = langues.TRANSFERT_GMAIL.get(lang, "---------- Forwarded message ---------")
            fields = header_fields(client, lang, quoted, True, rng)
            rows = "<br>".join(f"{e}{esc(name)} {esc(value)}" for name, value in fields)
            return f'<br><div class="gmail_quote gmail_quote_container"><div dir="ltr" class="gmail_attr">{e}{title}<br>{rows}<br></div><br><br>{inner}</div>'
        header = wrote()
        return f'<br><div class="gmail_quote gmail_quote_container"><div dir="ltr" class="gmail_attr">{header}<br></div><blockquote class="gmail_quote" style="margin:0px 0px 0px 0.8ex;border-left:1px solid rgb(204,204,204);padding-left:1ex">{inner}</blockquote></div>'
    if client == "apple":
        if forward:
            title = "Begin forwarded message:" if lang == "en" else langues.TRANSFERT_APPLE.get(lang, "Début du message réexpédié :")
            fields = header_fields(client, lang, quoted, True, rng)
            rows = "".join(f"<div><b>{e}{esc(name)} </b>{esc(value)}</div>" for name, value in fields)
            return f'<div><br><div>{e}{title}</div><br class="Apple-interchange-newline"><blockquote type="cite">{rows}<br><div>{inner}</div></blockquote></div>'
        header = wrote()
        return f'<br><div><br><blockquote type="cite"><div>{header}</div><br class="Apple-interchange-newline"><div>{inner}</div></blockquote></div>'
    if client == "yahoo":
        header = wrote()
        ident = rng.randrange(10**9, 10**10)
        return f'<div><br></div><div id="yahoo_quoted_{ident}" class="yahoo_quoted"><div style="font-family:\'Helvetica Neue\', Helvetica, Arial, sans-serif;font-size:13px;color:#26282a;"><div>{header}</div><div><br></div><div><br></div><div>{inner}</div></div></div>'
    # Thunderbird, et la messagerie simple en `<br>`.
    if forward:
        title = "-------- Forwarded Message --------" if lang == "en" else langues.TRANSFERT_SIMPLE.get(lang, "-------- Message transféré --------")
        fields = header_fields("thunderbird", lang, quoted, True, rng)
        rows = "".join(f'<tr><th valign="BASELINE" align="RIGHT" nowrap="nowrap">{e}{esc(name)}</th><td>{esc(value)}</td></tr>' for name, value in fields)
        return f'<div class="moz-forward-container"><br><br>{e}{title}<table class="moz-email-headers-table" cellspacing="0" cellpadding="0" border="0"><tbody>{rows}</tbody></table><br><br>{inner}</div>'
    header = wrote("thunderbird")
    return f'<br><div class="moz-cite-prefix">{header}<br></div><blockquote type="cite">{inner}</blockquote>'


def wrap_own(client: str, body: str) -> str:
    if client == "gmail":
        return f'<div dir="ltr">{body}</div>'
    if client == "outlook":
        return f'<div class="WordSection1">{body}'
    if client == "gmail_mobile":
        return f'<div dir="auto">{body}</div>'
    if client.startswith("outil"):
        return f'<div class="ticket-reply" style="font-family:Arial,sans-serif;font-size:14px">{body}</div>'
    return body


def history_html(messages: list[dict], k: int, rng: random.Random) -> str:
    """L'historique d'un outil de suivi : les messages précédents l'un sous l'autre, sans retrait.

    Chacun porte son en-tête (auteur et date, sur une ou deux lignes) ; l'outil ne garde que le
    texte nouveau de chaque message, sans ses propres citations.
    """
    style = rng.choice(("deux_lignes", "deux_lignes", "une_ligne"))
    out = []
    title = rng.choice(TITRES_HISTORIQUE) if rng.random() < 0.5 else None
    for j in range(k - 1, -1, -1):
        quoted = messages[j]
        e = mark(j, ENTETE)
        author, when = quoted["auteur"], quoted["date"]
        date = rng.choice((
            f"{when.day} {MOIS[when.month - 1]} {when.year} à {when.hour:02d}:{when.minute:02d}",
            f"{when.day:02d}/{when.month:02d}/{when.year} {when.hour:02d}:{when.minute:02d}",
            f"{JOURS[when.weekday()][:3]}. {when.day} {MOIS_ABR[when.month - 1]} {when.year}, {when.hour:02d}:{when.minute:02d} UTC+01:00",
        ))
        name = author["complet"] + (f" ({author['societe']})" if author["societe"] and rng.random() < 0.5 else "")
        head = f'<hr style="border:none;border-top:1px solid #ddd;margin:16px 0">'
        if title and j == k - 1:
            head += f'<p style="color:#888;font-size:12px">{e}{html.escape(title, quote=False)}</p>'
        if style == "deux_lignes":
            head += f'<p style="margin:0"><b>{e}{html.escape(name, quote=False)}</b></p><p style="color:#999;font-size:12px;margin:0 0 8px">{e}{html.escape(date, quote=False)}</p>'
        else:
            verb = rng.choice(("a répondu le", "a écrit le", "— le"))
            head += f'<p style="margin:0 0 8px">{e}{html.escape(f"{name} {verb} {date} :", quote=False)}</p>'
        out.append(head + f"<div>{items_to_html(quoted['elements'], j, 'outil_historique', author, rng)}</div>")
    return "".join(out)


def render_html(messages: list[dict], k: int, rng: random.Random) -> str:
    """L'email qui porte le message k en haut et les messages k-1 … 0 cités dessous."""
    msg = messages[k]
    client = msg["auteur"]["client"]
    own = items_to_html(msg["elements"], k, "gmail" if client == "texte" else client, msg["auteur"], rng)
    if k == 0:
        return wrap_own(client, own) + ("</div>" if client == "outlook" else "")
    if client == "outil_historique" and not msg["transfert"]:
        return wrap_own(client, own) + history_html(messages, k, rng)
    inner = render_html(messages, k - 1, rng)
    quote = quote_html("thunderbird" if client == "texte" else client, msg["auteur"]["langue_client"], messages[k - 1], inner, k - 1, msg["transfert"], rng)
    return wrap_own(client, own) + quote + ("</div>" if client == "outlook" else "")


def render_text(messages: list[dict], k: int, rng: random.Random, style: str) -> list[str]:
    """Le même email en texte brut : citations en « > », ou bloc « Message d'origine »."""
    msg = messages[k]
    out: list[str] = []
    last = mark(k, CORPS)
    for item in msg["elements"]:
        if item is None:
            out.append("")
            continue
        if isinstance(item, tuple) and item[0] == "liens":
            rows = [[(links_html(item, k)[1], SIGNATURE)]]
        else:
            # Liste, tableau, colonnes ou bannière : leurs lignes, l'une sous l'autre.
            rows = item[1] if isinstance(item, tuple) else [item]
        for parts in rows:
            prefix = "- " if isinstance(item, tuple) and item[0] == "ul" else ""
            last = mark(k, parts[-1][1])
            # Un paragraphe écrit sur plusieurs lignes (tableau recopié) : chaque ligne porte sa marque.
            line = mark(k, parts[0][1]) + prefix + " ".join(mark(k, s) + t for t, s in parts)
            out += [line.split("\n")[0]] + [last + sub if sub.strip() else "" for sub in line.split("\n")[1:]]
    if k == 0:
        return out
    quoted = messages[k - 1]
    e = mark(k - 1, ENTETE)
    lang = msg["auteur"]["langue_client"]
    inner = render_text(messages, k - 1, rng, style)
    out.append("")
    if style == "origine" or msg["transfert"]:
        title = "-----Original Message-----" if lang == "en" else rng.choice(("-----Message d'origine-----", "----- Message transféré -----" if msg["transfert"] else "-----Message d'origine-----"))
        out.append(e + langues.ORIGINE.get(lang, title))
        for name, value in header_fields("outlook", lang, quoted, msg["transfert"], rng):
            field = f"{name} {value}"
            if len(field) > 76 and rng.random() < 0.6:
                # Un champ long se coupe sur plusieurs lignes, la suite en retrait.
                pieces = textwrap.wrap(field, 76)
                out += [e + pieces[0]] + [e + rng.choice(("", "    ", "\t")) + piece for piece in pieces[1:]]
            else:
                out.append(e + field)
        out.append("")
        return out + inner
    header = wrote_line(rng.choice(("gmail", "apple", "thunderbird")), lang, quoted["auteur"], quoted["date"], rng)
    split = header.find(" <")
    if split > 20 and rng.random() < 0.15:
        # L'adresse passe à la ligne suivante, avec la fin de la phrase.
        out += [e + header[:split], e + header[split + 1 :]]
    elif len(header) > 76 and rng.random() < 0.6:
        cut = header.rfind(" ", 0, 76)
        out += [e + header[:cut], e + header[cut + 1 :]]
    else:
        out.append(e + header)
    if rng.random() < 0.5:
        out.append("")
    # Une ligne citée vide (« > ») garde la section de la ligne d'avant. Certaines messageries collent
    # les chevrons (« >> »), d'autres les espacent (« > > »).
    quote = rng.choice(("> ", "> ", "> ", ">"))
    previous = e
    for line in inner:
        marks = _MARKS.findall(line)
        previous = marks[-1] if marks else previous
        out.append((quote + line) if line else (">" + previous))
    return out


# --- Étiquettes ----------------------------------------------------------------------------------


def to_example(source: str, kind: str) -> dict | None:
    """Email marqué -> lignes, étiquettes et débuts de message, ou None si les marques ne suffisent pas."""
    to_lines = html_to_lines if kind == "html" else text_to_lines
    marked = to_lines(source)
    clean_source = _MARKS.sub("", source)
    lines = to_lines(clean_source)
    if len(marked) != len(lines) or not lines:
        return None
    labels: list[str | None] = []
    owners: list[int | None] = []
    for with_marks, line in zip(marked, lines):
        if _SPACES.sub(" ", _MARKS.sub("", with_marks)).strip() != line:
            return None
        codes = [ord(c) - _BASE for c in _MARKS.findall(with_marks)]
        if not codes:
            if line or not labels:
                return None
            labels.append(labels[-1])
            owners.append(owners[-1])
            continue
        messages = {c // 4 for c in codes}
        sections = {c % 4 for c in codes}
        if len(messages) > 1 or (len(sections) > 1 and (ENTETE in sections or CORPS not in sections)):
            return None
        labels.append(LABELS[CORPS if len(sections) > 1 else sections.pop()])
        owners.append(messages.pop())
    starts = [i + 1 for i, owner in enumerate(owners) if i == 0 or owner != owners[i - 1]]
    order = [owners[i - 1] for i in starts]
    if order != sorted(set(order), reverse=True):
        return None
    return {
        "format": kind,
        "source": clean_source,
        "lines": lines,
        "labels": labels,
        "message_starts": starts,
        "complete": True,
    }


def fictional(msg: dict) -> dict:
    """Le message écrit par le grand modèle, ses téléphones ramenés dans les tranches de fiction."""
    return {
        **msg,
        "paragraphes": [fiction_phones(p) for p in msg["paragraphes"]],
        **{k: fiction_phones(msg[k]) if msg.get(k) else msg.get(k) for k in ("salutation", "formule")},
    }


def build(row: dict) -> list[dict]:
    """Les emails d'un fil : le fil entier, et parfois un état plus ancien du même fil."""
    spec, thread = row["spec"], row["thread"]
    rng = random.Random(row["id"] + ":rendu")
    people = make_people(spec, thread, rng)
    add_variants(people, spec, random.Random(row["id"] + ":variantes"))
    when = datetime(rng.choice((2022, 2023, 2024, 2025, 2026)), rng.randrange(1, 13), rng.randrange(1, 29), rng.randrange(7, 20), rng.randrange(60), rng.randrange(60))
    subject = thread["objet"].strip()
    messages: list[dict] = []
    seen: set[int] = set()
    for m, (spec_msg, msg) in enumerate(zip(spec["messages"], thread["messages"])):
        author = people[spec_msg["auteur"]]
        previous = messages[-1]["auteur"] if messages else None
        to = [previous] if previous and not spec_msg["transfert"] else [rng.choice([p for p in people if p is not author])]
        others = [p for p in people if p is not author and p not in to]
        if m > 0:
            prefix = ("TR: ", "Fwd: ", "TR : ", "Fw: ") if spec_msg["transfert"] else ("RE: ", "Re: ", "RE : ", "Re : ")
            if not re.match(r"(?i)^(re|tr|fwd?)\s*:", subject) or rng.random() < 0.2:
                subject = rng.choice(prefix) + subject
        messages.append(
            {
                "auteur": author,
                "a": to,
                "cc": rng.choice(others) if others and rng.random() < 0.5 else None,
                "date": when,
                "objet": subject,
                "transfert": spec_msg["transfert"],
                "elements": message_items(fictional(msg), spec_msg, author, spec_msg["auteur"] not in seen, rng),
            }
        )
        seen.add(spec_msg["auteur"])
        when += timedelta(minutes=rng.choice((3, 12, 47, 95, 180, 600, 1440, 2880, 4300)) + rng.randrange(60), seconds=rng.randrange(60))
    last = len(messages) - 1
    states = [last]
    if last >= 1 and rng.random() < 0.55:
        states.append(0)
    if last >= 2 and rng.random() < 0.25:
        states.append(rng.randrange(1, last))
    out = []
    for k in states:
        as_text = messages[k]["auteur"]["client"] == "texte" and rng.random() < 0.85
        if as_text:
            source = "\n".join(render_text(messages, k, rng, rng.choice(("chevron", "chevron", "origine"))))
        else:
            source = render_html(messages, k, rng)
        example = to_example(source, "text" if as_text else "html")
        out.append({"id": f"{row['id']}:{k}", **example} if example else None)
    return out


def split_of(example_id: str) -> str:
    """Tous les emails d'un fil vont dans le même jeu."""
    bucket = int(hashlib.md5(example_id.split(":", 1)[0].encode()).hexdigest(), 16) % 10
    return "test" if bucket == 0 else ("val" if bucket == 1 else "train")


def read_threads(paths: list[Path]):
    """Les fils de plusieurs fichiers, à la suite."""
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                yield json.loads(raw)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("threads", type=Path, nargs="+", help="un ou plusieurs fichiers de fils")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    stats: Counter = Counter()
    splits: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    seen: set[str] = set()
    with open(args.output / "dataset.jsonl", "w", encoding="utf-8", newline="\n") as out:
        for row in read_threads(args.threads):
            if row["id"] in seen:
                raise SystemExit(f"Identifiant de fil en double : {row['id']}")
            seen.add(row["id"])
            stats["fils"] += 1
            for example in build(row):
                if example is None:
                    stats["rejetes"] += 1
                    continue
                stats["emails"] += 1
                stats[f"format_{example['format']}"] += 1
                stats["messages"] += len(example["message_starts"])
                stats["lignes"] += len(example["lines"])
                for line, label in zip(example["lines"], example["labels"]):
                    if line:
                        stats[label] += 1
                row = json.dumps(example, ensure_ascii=False) + "\n"
                out.write(row)
                splits[split_of(example["id"])].append(row)
    for name, rows in splits.items():
        with open(args.output / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.writelines(rows)
    print(json.dumps({**dict(sorted(stats.items())), **{name: len(rows) for name, rows in splits.items()}}, indent=2))


if __name__ == "__main__":
    main()
