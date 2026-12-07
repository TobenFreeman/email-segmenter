"""Fait écrire des fils d'emails fictifs par un grand modèle : un fil par ligne, en JSONL.

    OPENROUTER_API_KEY=… uv run python synth/generate.py <nombre de fils> <threads.jsonl>
    OPENROUTER_API_KEY=… uv run python synth/generate.py 3000 <threads.jsonl> --start 3000 \
        --models <modèle a>,<modèle b>,<modèle c> --budget 5

Avec plusieurs modèles, chacun écrit un fil sur trois (selon le numéro du fil) : le style des textes
varie d'un fil à l'autre. `--start` numérote les nouveaux fils à la suite d'un fichier existant, sans
collision d'identifiant. `--budget` arrête les demandes quand le coût annoncé par OpenRouter l'atteint.

Le script tire au sort le cadre de chaque fil (secteur, relation, nombre de messages, ton, longueur),
et les noms des participants. Le grand modèle écrit seulement le contenu : objet, salutations,
paragraphes, formules de fin. Les signatures, les dates et la mise en forme viennent de `render.py`.

Le script reprend où il s'est arrêté : un fil déjà écrit n'est pas redemandé. Il n'affiche que des
comptes, jamais de contenu.
"""

import argparse
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "deepseek/deepseek-v4.1-flash-1017"
TOKEN_ENV = "OPENROUTER_API_KEY"

PRENOMS = (
    "Camille Léa Manon Chloé Emma Inès Sarah Julie Marie Pauline Élodie Aurélie Céline Nathalie Sophie Isabelle "
    "Valérie Sandrine Stéphanie Laurence Catherine Martine Monique Françoise Amandine Mélanie Laura Clara Jade "
    "Louise Zoé Anaïs Margaux Océane Fatima Khadija Yasmine Leïla Aïcha Nadia Samira Mei Linh Aminata Fatou "
    "Mariam Ana Lucia Elena Giulia Ingrid Agnieszka Thomas Nicolas Julien Kevin Maxime Antoine Alexandre Lucas "
    "Hugo Théo Louis Paul Pierre Jean Michel Philippe Alain Patrick Christophe Stéphane Laurent Olivier Frédéric "
    "Sébastien David Guillaume Romain Benjamin Mathieu Quentin Florian Adrien Baptiste Clément Vincent Éric "
    "Thierry Bruno Gilles Yves Bernard Gérard Mohamed Karim Mehdi Youssef Rachid Samir Ahmed Ali Omar Ibrahim "
    "Mamadou Moussa Ousmane Abdoulaye Minh Tuan Wei João Carlos Miguel Pablo Marco Luca Piotr Andrei Dimitri"
).split()
NOMS = (
    "Martin Bernard Thomas Petit Robert Richard Durand Dubois Moreau Laurent Simon Michel Lefebvre Leroy Roux "
    "David Bertrand Morel Fournier Girard Bonnet Dupont Lambert Fontaine Rousseau Vincent Muller Lefèvre Faure "
    "Andre Mercier Blanc Guerin Boyer Garnier Chevalier François Legrand Gauthier Garcia Perrin Robin Clément "
    "Morin Nicolas Henry Roussel Mathieu Gautier Masson Marchand Duval Denis Dumont Marie Lemaire Noël Meyer "
    "Dufour Meunier Brun Blanchard Giraud Joly Rivière Lucas Brunet Gaillard Barbier Arnaud Martinez Gérard "
    "Roche Renard Schmitt Roy Leroux Colin Vidal Caron Picard Roger Fabre Aubert Lemoine Renaud Dumas Lacroix "
    "Olivier Philippe Bourgeois Pierre Benoît Rey Leclerc Payet Rolland Leclercq Guillaume Lecomte Lopez Jean "
    "Dupuy Guillot Hubert Berger Carpentier Sanchez Dupuis Moulin Louis Deschamps Huet Vasseur Perez Boucher "
    "Fleury Royer Klein Jacquet Adam Paris Poirier Marty Aubry Guyot Carré Charles Renault Charpentier Ménard "
    "Maillard Baron Bertin Bailly Hervé Schneider Fernandez Benali Haddad Diallo Traoré Nguyen Tran Cissé Kone "
    "Bouzid Pereira Ferreira Rossi Kowalski Popescu Ivanov Saint-Martin Petit-Jean"
).split() + [
    "Le Gall", "Le Goff", "Le Roux", "Ben Amar", "El Amrani", "Da Silva", "Dos Santos", "De La Fontaine",
    "Du Plessis", "de Villiers", "Van den Berg",
]
CADRES = (
    ("un client particulier et le service client d'une entreprise", ("particulier", "pro")),
    ("un client particulier et un artisan ou un commerçant", ("particulier", "pro")),
    ("deux collègues de la même entreprise", ("pro", "pro")),
    ("un salarié et son responsable", ("pro", "pro")),
    ("un fournisseur et son client professionnel", ("pro", "pro")),
    ("un commercial et un prospect", ("pro", "pro")),
    ("un candidat et un recruteur", ("particulier", "pro")),
    ("un usager et une administration ou une mairie", ("particulier", "pro")),
    ("un locataire et une agence immobilière ou un syndic", ("particulier", "pro")),
    ("un client et son prestataire informatique (support technique)", ("pro", "pro")),
    ("un parent d'élève et un établissement scolaire", ("particulier", "pro")),
    ("un client et son expert-comptable ou son avocat", ("pro", "pro")),
    ("un adhérent et une association ou un club", ("particulier", "pro")),
    ("un patient et un secrétariat médical", ("particulier", "pro")),
    ("un assuré et sa banque, son assurance ou sa mutuelle", ("particulier", "pro")),
    ("deux particuliers (famille, amis, voisins, vente d'occasion)", ("particulier", "particulier")),
    ("un service des ressources humaines ou de la paie et un salarié", ("pro", "pro")),
    ("un transporteur ou un logisticien et son donneur d'ordre", ("pro", "pro")),
    ("un éditeur de logiciel et un utilisateur qui signale un problème", ("pro", "pro")),
    ("un organisateur d'événement et un participant ou un exposant", ("particulier", "pro")),
)
SECTEURS = (
    "bâtiment et travaux", "plomberie et chauffage", "garage automobile", "transport routier", "logistique",
    "restauration", "hôtellerie", "tourisme et voyages", "commerce en ligne", "grande distribution", "mode",
    "banque", "assurance", "mutuelle santé", "immobilier", "notariat", "cabinet comptable", "paie et RH",
    "logiciel de gestion", "télécoms et internet", "énergie", "eau et assainissement", "agriculture",
    "industrie mécanique", "agroalimentaire", "pharmacie", "cabinet médical", "hôpital", "enseignement",
    "formation professionnelle", "collectivité locale", "association sportive", "culture et spectacles",
    "édition et imprimerie", "communication et publicité", "sécurité", "nettoyage", "jardinage et paysage",
    "informatique et infogérance", "matériel médical", "ameublement", "électroménager", "location de véhicules",
    "déménagement", "crèche et petite enfance", "aide à domicile", "recrutement et intérim", "architecture",
)
ELEMENTS = (
    "une référence de dossier ou de commande", "un montant en euros", "une liste à puces", "une question précise",
    "une relance", "une pièce jointe mentionnée", "des horaires", "une adresse postale dans le texte",
    "une date de rendez-vous", "un lien web", "un numéro de téléphone dans le texte", "des étapes numérotées",
    "une excuse", "un remerciement", "un message d'erreur recopié", "un tableau recopié en texte",
    "un nom de produit ou de modèle", "un délai", "un désaccord", "une demande de confirmation",
)
TONS = (
    ("formel", 3), ("courant", 4), ("familier", 2), ("sec et pressé", 2), ("agacé", 1), ("chaleureux", 2),
    ("administratif", 1), ("très poli, vieille école", 1),
)
LONGUEURS = (
    ("une seule phrase", 2), ("deux ou trois phrases", 4), ("un paragraphe", 3), ("deux ou trois paragraphes", 3),
    ("long et détaillé, quatre paragraphes ou plus", 1),
)
SALUTATIONS = (("oui", 68), ("non", 20), ("fusionnee", 12))

SYSTEM_PROMPT = """Tu écris des fils d'emails fictifs et réalistes, tels que des gens ordinaires les écrivent \
vraiment : inégaux, parfois maladroits, jamais des modèles de lettre. On te donne le cadre du fil et une consigne \
par message. Les messages sont dans l'ordre du temps : chaque message répond au précédent ou le transfère.

Pour chaque message, tu rends :
- salutation : la formule d'appel seule (« Bonjour, », « Bonjour Madame Roche, », « Salut Karim », « Cher \
Monsieur, », « Hello »), ou null quand la consigne dit « salutation : non ».
- paragraphes : le contenu du message, un élément par paragraphe. Chaque puce d'une liste est un élément à part, \
qui commence par « - » : jamais deux puces dans le même élément. Les paragraphes ne contiennent ni la salutation, ni la formule de fin, ni le nom de l'auteur, ni sa \
signature.
- formule : la formule de fin seule (« Cordialement, », « Bien à vous », « Bonne journée », « Merci d'avance, », \
« Bien cordialement. », « A+ », « Dans l'attente de votre retour, je vous prie d'agréer… »), ou null quand la \
consigne dit « formule : non ». Sans nom. La formule est une politesse pure : une phrase qui porte une \
information (« À jeudi 14h », « Je vous rappelle demain ») va dans les paragraphes.

Pour chaque participant, tu rends fonction, societe et ville. Un particulier a fonction et societe à null. Les \
sociétés sont inventées : aucune marque ni entreprise réelle.

Règles :
- Respecte la langue, le ton et la longueur de chaque consigne. Varie les salutations et les formules d'un \
message à l'autre : pas toujours « Bonjour » et « Cordialement ».
- Les noms des participants sont donnés : utilise-les tels quels quand un message nomme quelqu'un.
- Quand la consigne dit « transfert », le message transfère le fil à quelqu'un, avec un mot court d'introduction.
- Quand la consigne dit « fautes », écris comme quelqu'un qui tape vite : accents oubliés, fautes de frappe, \
ponctuation relâchée.
- Glisse dans le fil les éléments demandés par le cadre, là où ils sont naturels.
- Tout est fictif : personnes, sociétés, références, montants. Aucune marque réelle : ni produit, ni logiciel, \
ni enseigne, ni modèle de véhicule ou d'appareil existant. Invente un nom au besoin.

Réponds seulement par un objet JSON de cette forme :
{"objet": "…", "participants": [{"fonction": "…", "societe": "…", "ville": "…"}], \
"messages": [{"salutation": "…", "paragraphes": ["…"], "formule": "…"}]}"""

_TEXT_OR_NULL = {"anyOf": [{"type": "string"}, {"type": "null"}]}
RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "objet": {"type": "string"},
        "participants": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"fonction": _TEXT_OR_NULL, "societe": _TEXT_OR_NULL, "ville": {"type": "string"}},
                "required": ["fonction", "societe", "ville"],
            },
        },
        "messages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "salutation": _TEXT_OR_NULL,
                    "paragraphes": {"type": "array", "items": {"type": "string"}},
                    "formule": _TEXT_OR_NULL,
                },
                "required": ["salutation", "paragraphes", "formule"],
            },
        },
    },
    "required": ["objet", "participants", "messages"],
}


def weighted(rng: random.Random, choices) -> str:
    return rng.choices([c for c, _ in choices], [w for _, w in choices])[0]


def make_spec(thread_id: str) -> dict:
    """Le cadre d'un fil, tiré au sort à partir de son identifiant : le même fil se retire à l'identique."""
    rng = random.Random(thread_id)
    cadre, kinds = rng.choice(CADRES)
    count = rng.choices([1, 2, 3, 4, 5, 6], [20, 30, 24, 15, 8, 3])[0]
    kinds = list(kinds)
    if count >= 3 and rng.random() < 0.25:
        kinds.append("pro")
    participants = [
        {"prenom": rng.choice(PRENOMS), "nom": rng.choice(NOMS), "type": kind} for kind in kinds
    ]
    english = rng.random() < 0.05
    sloppy = [rng.random() < 0.12 for _ in participants]
    messages = []
    author = 0
    for m in range(count):
        forward = m > 0 and rng.random() < 0.08
        if m > 0:
            others = [p for p in range(len(participants)) if p != author]
            # Le plus souvent, les deux premiers participants se répondent.
            author = rng.choice(others) if len(others) > 1 and (forward or rng.random() < 0.3) else others[0]
        messages.append(
            {
                "auteur": author,
                "langue": "anglais" if english or rng.random() < 0.03 else "français",
                "ton": weighted(rng, TONS),
                "longueur": weighted(rng, LONGUEURS if m == 0 else LONGUEURS[:4]),
                "salutation": weighted(rng, SALUTATIONS),
                "formule": rng.random() < 0.72,
                "transfert": forward,
                "fautes": sloppy[author],
            }
        )
    return {
        "cadre": cadre,
        "secteur": rng.choice(SECTEURS),
        "elements": rng.sample(ELEMENTS, rng.choice([1, 2, 2, 3])),
        "participants": participants,
        "messages": messages,
    }


def to_prompt(spec: dict) -> str:
    out = [
        f"Cadre : un échange entre {spec['cadre']}. Secteur : {spec['secteur']}.",
        f"Éléments à glisser dans le fil : {' ; '.join(spec['elements'])}.",
        "Participants :",
    ]
    for i, p in enumerate(spec["participants"]):
        kind = "un particulier" if p["type"] == "particulier" else "un professionnel"
        out.append(f"{i}. {p['prenom']} {p['nom']}, {kind}")
    out.append(f"Messages ({len(spec['messages'])}), dans l'ordre du temps :")
    for i, m in enumerate(spec["messages"]):
        author = spec["participants"][m["auteur"]]
        salutation = {"oui": "oui", "non": "non", "fusionnee": "oui, courte"}[m["salutation"]]
        parts = [
            f"{i + 1}. de {author['prenom']} {author['nom']}",
            f"langue : {m['langue']}",
            f"ton : {m['ton']}",
            f"longueur : {m['longueur']}",
            f"salutation : {salutation}",
            f"formule : {'oui' if m['formule'] else 'non'}",
        ]
        if m["transfert"]:
            parts.append("transfert")
        if m["fautes"]:
            parts.append("fautes")
        out.append(" ; ".join(parts))
    return "\n".join(out)


# Une salutation seule en tête des paragraphes, ou une formule de fin seule à leur bout, serait
# étiquetée CORPS par le rendu : le fil est redemandé.
_APPEL_SEUL = re.compile(
    r"^(bonjour|bonsoir|salut|hello|hi|dear|madame|monsieur|mesdames|messieurs|cher|chère|chers|coucou)\b"
    r"[^.!?\n]{0,40}[,!]?$",
    re.I,
)
_FORMULE_SEULE = re.compile(
    r"^(bien |très |tres )?(cordialement|cdlt|cdt|salutations|sincèrement|bien à (vous|toi)|respectueusement|"
    r"amicalement|bises|bisous|a\+|à \+|best regards|kind regards|regards|best)[^.\n]{0,30}[.,!]?$",
    re.I,
)


def valid(spec: dict, thread: object) -> bool:
    if not isinstance(thread, dict) or not isinstance(thread.get("objet"), str) or not thread["objet"].strip():
        return False
    participants, messages = thread.get("participants"), thread.get("messages")
    if not isinstance(participants, list) or len(participants) != len(spec["participants"]):
        return False
    if not isinstance(messages, list) or len(messages) != len(spec["messages"]):
        return False
    for p in participants:
        if not isinstance(p, dict) or not isinstance(p.get("ville"), str):
            return False
        if any(not (p.get(k) is None or isinstance(p.get(k), str)) for k in ("fonction", "societe")):
            return False
    for m in messages:
        if not isinstance(m, dict) or not isinstance(m.get("paragraphes"), list) or not m["paragraphes"]:
            return False
        if any(not isinstance(x, str) or not x.strip() for x in m["paragraphes"]):
            return False
        if any(not (m.get(k) is None or isinstance(m.get(k), str)) for k in ("salutation", "formule")):
            return False
        if _APPEL_SEUL.match(m["paragraphes"][0].split("\n")[0].strip()):
            return False
        if _FORMULE_SEULE.match(m["paragraphes"][-1].strip()):
            return False
    return True


def model_of(thread_id: str, models: list[str]) -> str:
    """Le modèle qui écrit un fil : chacun à son tour, selon le numéro du fil."""
    return models[int(thread_id.lstrip("t")) % len(models)]


def parse_content(content: str) -> object:
    """Le JSON rendu par le modèle, même entouré d'un bloc de code Markdown."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return json.loads(text)


def ask(spec: dict, model: str, token: str, timeout: float = 300) -> tuple[str, dict]:
    """Le texte rendu par le modèle, et l'usage (jetons, coût) de la demande."""
    payload = {
        "model": model,
        "temperature": 1.0,
        "max_tokens": 8000,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": to_prompt(spec)},
        ],
        "response_format": {"type": "json_schema", "json_schema": {"name": "fil", "schema": RESPONSE_SCHEMA}},
        # Seuls les fournisseurs qui tiennent le schéma JSON sont appelés ; le coût revient dans `usage`.
        "provider": {"require_parameters": True},
        "usage": {"include": True},
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.load(response)
    return body["choices"][0]["message"]["content"], body.get("usage") or {}


def generate_one(thread_id: str, model: str, token: str, retries: int = 4) -> tuple[dict | None, str, dict]:
    spec = make_spec(thread_id)
    spent: dict = {}
    for attempt in range(retries):
        try:
            content, usage = ask(spec, model, token)
            # Une réponse illisible ou hors règles est payée aussi : son coût compte dans le budget.
            for key in ("prompt_tokens", "completion_tokens", "cost"):
                spent[key] = spent.get(key, 0) + (usage.get(key) or 0)
            thread = parse_content(content)
        except urllib.error.HTTPError as error:
            if error.code in (408, 429, 500, 502, 503, 504) and attempt + 1 < retries:
                time.sleep(5 * 2**attempt)
                continue
            return None, f"http_{error.code}", spent
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 < retries:
                time.sleep(5 * 2**attempt)
                continue
            return None, "reseau", spent
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            if attempt + 1 < retries:
                continue
            return None, "reponse_illisible", spent
        if not valid(spec, thread):
            if attempt + 1 < retries:
                continue
            return None, "hors_regles", spent
        return {"id": thread_id, "model": model, "spec": spec, "thread": thread}, "ok", spent
    return None, "reseau", spent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("count", type=int, help="nombre de fils voulus, à partir de --start")
    parser.add_argument("output", type=Path, help="fichier JSONL des fils")
    parser.add_argument("--models", "--model", default=MODEL, help="un modèle, ou plusieurs séparés par des virgules")
    parser.add_argument("--start", type=int, default=0, help="numéro du premier fil (t000000 par défaut)")
    parser.add_argument("--budget", type=float, default=None, help="coût maximal en dollars, d'après OpenRouter")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    token = os.environ.get(TOKEN_ENV)
    if not token:
        raise SystemExit(f"La variable {TOKEN_ENV} est vide.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if args.output.exists():
        with open(args.output, encoding="utf-8") as f:
            done = {json.loads(line)["id"] for line in f}
    todo = [i for i in (f"t{n:06d}" for n in range(args.start, args.start + args.count)) if i not in done]

    stats: Counter = Counter(deja_faits=len(done))
    cost: Counter = Counter()
    lock = threading.Lock()
    with open(args.output, "a", encoding="utf-8", newline="\n") as out, ThreadPoolExecutor(args.workers) as pool:

        def work(thread_id: str) -> None:
            if args.budget is not None and sum(cost.values()) >= args.budget:
                with lock:
                    stats["arret_budget"] += 1
                return
            model = model_of(thread_id, models)
            row, reason, usage = generate_one(thread_id, model, token)
            with lock:
                stats[reason] += 1
                stats[f"{reason} {model}"] += 1
                stats["tokens_entree"] += usage.get("prompt_tokens", 0)
                stats["tokens_sortie"] += usage.get("completion_tokens", 0)
                cost[model] += usage.get("cost", 0)
                if row:
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                if sum(stats[k] for k in stats if " " not in k and not k.startswith(("tokens", "deja", "arret"))) % 50 == 0:
                    print(json.dumps({**dict(stats), "cout": round(sum(cost.values()), 4)}), flush=True)

        list(pool.map(work, todo))
    report = {**dict(sorted(stats.items())), **{f"cout {m}": round(c, 4) for m, c in sorted(cost.items())}}
    print(json.dumps({**report, "cout": round(sum(cost.values()), 4)}, indent=2))


if __name__ == "__main__":
    main()
