"""Fait étiqueter les emails réels publics par un grand modèle, puis les répartit en train, val, test.

    OPENROUTER_API_KEY=… PYTHONPATH=src uv run --no-sync python public/annotate.py data/public

Le modèle reçoit les lignes numérotées de l'email (celles de `lines.py`, coupées à 240 caractères).
Il rend, pour chaque message, la première et la dernière ligne de chaque section, ou null, et un
drapeau `inclassable` (réponse écrite sous ou entre les lignes citées). Une réponse hors règles
(ordre, bornes, chevauchement, ligne oubliée) est redemandée une fois, avec la règle enfreinte, puis
rejetée.

Le script reprend où il s'est arrêté : `annotations.jsonl` garde chaque réponse. Il s'arrête avant
de dépasser le budget (en dollars, d'après le coût rendu par OpenRouter). Il n'affiche que des comptes.
Ensuite, les emails étiquetés et classables sont répartis par fil : 80 % `train.jsonl`, 10 %
`val.jsonl`, 10 % `test.jsonl`.
"""

import argparse
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bs4 import BeautifulSoup
from bs4.element import PreformattedString

from email_segmenter.lines import LABELS, html_to_lines, text_to_lines
from email_segmenter.metrics import message_starts

API_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "deepseek/deepseek-v4.1-flash-1017"
TOKEN_ENV = "OPENROUTER_API_KEY"
MAX_CHARS = 240
MAX_TOKENS = 8000
SECTIONS = ("entete", "salutation", "corps", "signature")
# Réflexion du modèle avant sa réponse : « aucune », « defaut » (celle du fournisseur), « low »,
# « medium » ou « high ». La réflexion coûte dix fois plus et part parfois sans fin ; à sa place,
# le modèle écrit d'abord un brouillon (numéro, lettre et premier mot de chaque ligne), puis
# les bornes. Le premier mot ancre le numéro : un brouillon décalé d'une ligne est refusé.
REASONING = "aucune"

SYSTEM_PROMPT = """Tu découpes des emails en français, venus de listes de diffusion publiques.
L'email est donné ligne par ligne ; chaque ligne commence par son numéro, suivi de « | ». Une ligne vide n'a que son numéro. Les lignes d'un bloc cité commencent par « > » (« > > » pour une citation dans une citation), que l'email soit en texte ou en HTML.

Un email contient un ou plusieurs messages. Le premier est celui de l'expéditeur. Les suivants sont les messages qu'il cite, du plus récent au plus ancien. Un message cité commence toujours par son en-tête.

Chaque message a jusqu'à quatre sections, dans cet ordre, chacune d'un seul tenant :
- entete : l'en-tête qui ouvre un message cité : « Le 3 mars 2025 à 10:02, Paul Martin a écrit : », « Paul Martin <paul@exemple.org> wrote: », un bloc « De : / Envoyé : / À : / Objet : », « -------- Message transféré -------- », « ----- Mail original ----- ». Le premier message n'a pas d'en-tête, sauf si l'email commence par un message transféré.
- salutation : la formule d'appel seule sur sa ligne : « Bonjour, », « Salut Pierre », « Bonsoir à tous, ».
- corps : le contenu du message : texte, listes, commandes, journaux, liens.
- signature : tout ce qui suit le corps : formule de fin (« Cordialement, », « A+ », « Bonne journée », « Merci d'avance, »), prénom ou nom, séparateur « -- », coordonnées, fonction, citation fétiche, mentions légales, « Envoyé de mon iPhone », pied automatique de la liste de diffusion.

Conventions :
1. Une ligne vide, ou faite seulement de « > », appartient à la section qui la précède. Tes bornes peuvent l'inclure ou non.
2. Une ligne qui mêle salutation et contenu (« Bonjour, je voulais savoir si… ») est du corps.
3. Une phrase de fin seule avant la formule (« N'hésitez pas si besoin. », « Merci pour vos réponses. » puis « Cordialement ») est du corps. Une formule de fin suivie seulement du nom (« Merci d'avance, » puis « Paul ») est de la signature. Un mot de fin seul sur sa ligne, en fin de message (« Merci. », « Merci d'avance », « Slts », « A+ », « Bon courage »), est aussi de la signature, avec ou sans nom après lui.
4. Les lignes citées, qui commencent par « > », appartiennent au message cité : son en-tête (« … a écrit : ») ouvre le message, puis ses lignes « > » forment sa salutation, son corps et sa signature. Une ligne « >> » appartient au message cité au niveau suivant, s'il a son propre en-tête.
5. Le pied automatique d'une liste de diffusion (ligne de « _____ », nom de la liste, adresse de la liste, lien d'abonnement) est de la signature du message où il se trouve.
6. Toute ligne non vide appartient à une section d'un message. Les sections ne se chevauchent pas et se suivent dans l'ordre de l'email.

Inclassable : si l'expéditeur écrit sa réponse sous les lignes citées ou entre elles (réponse en bas, réponse entrelacée), ou si un bloc cité n'a pas d'en-tête, mets "inclassable": true et "messages": []. Une signature ou un pied de liste placés sous la citation ne rendent pas l'email inclassable à eux seuls : ils restent alors dans le message cité.

Réponds en JSON, dans cet ordre :
- "brouillon" : ton travail ligne par ligne. Pour chaque ligne non vide, une chaîne : son numéro, une lettre (E en-tête, S salutation, C corps, G signature), puis le premier mot de la ligne, recopié sans les « > ». Exemple : ["1 S Bonjour", "3 C Je", "4 C Merci", "9 E Le"].
- "inclassable" : true ou false.
- "messages" : les bornes tirées du brouillon. Chaque section vaut [première ligne, dernière ligne] (numéros inclus) ou null si elle est absente.
Exemple : {"brouillon": ["1 S Bonjour", "3 C Je", "4 C le", "5 C Merci", "7 G Cordialement", "8 G Paul", "9 E Le", "10 S Bonjour", "12 C Voici", "14 G Jeanne"], "inclassable": false, "messages": [{"entete": null, "salutation": [1, 1], "corps": [3, 5], "signature": [7, 8]}, {"entete": [9, 9], "salutation": [10, 10], "corps": [12, 12], "signature": [14, 14]}]}"""

_RANGE = {"anyOf": [{"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2}, {"type": "null"}]}
RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "brouillon": {"type": "array", "items": {"type": "string"}},
        "inclassable": {"type": "boolean"},
        "messages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {name: _RANGE for name in SECTIONS},
                "required": list(SECTIONS),
                "additionalProperties": False,
            },
        },
    },
    "required": ["brouillon", "inclassable", "messages"],
    "additionalProperties": False,
}


def to_lines(example: dict) -> list[str]:
    return html_to_lines(example["source"]) if example["format"] == "html" else text_to_lines(example["source"])


_MARK = 0xE000  # caractères privés : profondeur de citation, posés puis retirés
_MARKS = re.compile("[-]")
_SPACES = re.compile(r"[^\S\n]+")


def quote_depths(example: dict, lines: list[str]) -> list[int]:
    """Profondeur de citation de chaque ligne d'un email HTML (<blockquote> imbriqués) ; 0 en texte.

    En texte, les lignes citées portent déjà leurs « > ». En HTML, la citation n'est visible que par
    la structure : chaque texte reçoit une marque invisible de sa profondeur, lue sur les lignes.
    """
    if example["format"] != "html":
        return [0] * len(lines)
    soup = BeautifulSoup(example["source"], "html.parser")
    for node in list(soup.find_all(string=True)):
        if isinstance(node, PreformattedString) or not node.strip():
            continue
        depth = len(node.find_parents("blockquote"))
        if depth:
            mark = chr(_MARK + min(depth, 255))
            parts = []
            for part in str(node).split("\n"):
                lead = len(part) - len(part.lstrip())
                parts.append(part[:lead] + mark + part[lead:] if part.strip() else part)
            node.replace_with("\n".join(parts))
    marked = html_to_lines(str(soup))
    if len(marked) != len(lines):
        return [0] * len(lines)
    depths = []
    for with_marks, line in zip(marked, lines):
        if _SPACES.sub(" ", _MARKS.sub("", with_marks)).strip() != line:
            return [0] * len(lines)
        depths.append(max((ord(c) - _MARK for c in _MARKS.findall(with_marks)), default=0))
    return depths


def to_prompt(lines: list[str], depths: list[int] | None = None) -> str:
    out = []
    for n, line in enumerate(lines, 1):
        text = line if len(line) <= MAX_CHARS else line[:MAX_CHARS] + "…"
        quote = "> " * (depths[n - 1] if depths else 0)
        out.append(f"{n}| {quote}{text}".rstrip() if text or quote else f"{n}|")
    return "\n".join(out)


class Refused(ValueError):
    """Réponse hors règles ; le message dit quelle règle est enfreinte."""


_DRAFT = re.compile(r"^\s*(\d+)\s*([ESCG])(?![A-Za-z])\s*(.*)$")


def _first_word(text: str) -> str:
    words = text.replace(">", " ").split()
    return words[0].lower() if words else ""


def check_draft(lines: list[str], draft: object, labels: list[str]) -> None:
    """Le brouillon doit s'accorder avec les lignes (premier mot) et avec les bornes (lettre).

    Un modèle sans réflexion se décale parfois d'une ligne : le premier mot recopié le montre.
    """
    if not isinstance(draft, list):
        raise Refused("brouillon absent")
    letters = {"E": "ENTETE", "S": "SALUTATION", "C": "CORPS", "G": "SIGNATURE"}
    for entry in draft:
        match = _DRAFT.match(entry) if isinstance(entry, str) else None
        if not match:
            continue
        n, letter, word = int(match.group(1)), match.group(2), _first_word(match.group(3))
        if not 1 <= n <= len(lines) or not lines[n - 1].strip(" >"):
            continue
        actual = _first_word(lines[n - 1])
        if word and not (actual.startswith(word) or word.startswith(actual)):
            raise Refused(f"brouillon : le premier mot de la ligne {n} n'est pas celui recopié, les numéros sont décalés")
        if labels[n - 1] != letters[letter]:
            raise Refused(f"brouillon et bornes en désaccord à la ligne {n}")


def to_labels(lines: list[str], answer: object) -> tuple[list[str], list[int]]:
    """Étiquettes par ligne et débuts des messages (base 1) d'une réponse ; `Refused` si hors règles."""
    if not isinstance(answer, dict) or not isinstance(answer.get("messages"), list):
        raise Refused("la réponse doit contenir une liste messages")
    messages = answer["messages"]
    if not messages:
        raise Refused("aucun message")
    n = len(lines)
    labels: list[str | None] = [None] * n
    starts: list[int] = []
    last = 0
    for m, message in enumerate(messages):
        if not isinstance(message, dict):
            raise Refused(f"message {m + 1} illisible")
        first_line = None
        for s, name in enumerate(SECTIONS):
            span = message.get(name)
            if span is None:
                continue
            if (
                not isinstance(span, list) or len(span) != 2
                or not all(isinstance(x, int) and not isinstance(x, bool) for x in span)
            ):
                raise Refused(f"message {m + 1}, {name} : bornes illisibles")
            a, b = span
            if not 1 <= a <= b <= n:
                raise Refused(f"message {m + 1}, {name} : bornes [{a}, {b}] hors de l'email (1 à {n})")
            if a <= last:
                raise Refused(f"message {m + 1}, {name} : commence ligne {a}, avant la fin de la section précédente (ligne {last})")
            for i in range(a - 1, b):
                labels[i] = LABELS[s]
            last = b
            first_line = a if first_line is None else first_line
        if first_line is None:
            raise Refused(f"message {m + 1} sans aucune section")
        if m and message.get("entete") is None:
            raise Refused(f"message {m + 1} sans en-tête : un message cité commence par son en-tête")
        starts.append(first_line)
    for i, line in enumerate(lines):
        if labels[i] is not None:
            continue
        if line.strip(" >"):
            raise Refused(f"ligne {i + 1} non vide dans aucune section")
        labels[i] = labels[i - 1] if i else None
    if labels[0] is None:
        raise Refused("ligne 1 dans aucune section")
    # Une ligne vide hors section suit la section d'avant : les débuts se recalent sur le contenu.
    starts[0] = 1
    derived = [s + 1 for s in message_starts(lines, labels)]
    if derived != starts:
        raise Refused("deux messages se suivent sans en-tête qui les sépare")
    return labels, starts


def top_posted(lines: list[str], depths: list[int], labels: list[str], starts: list[int]) -> bool:
    """Vrai si la réponse est au-dessus des citations : sinon l'email est inclassable.

    Contrôle fixe, en plus du drapeau du grand modèle : aucune ligne citée (« > » ou <blockquote>)
    dans le premier message, et aucune salutation ni corps hors citation après la première ligne citée.
    """
    quoted = [d > 0 or line.startswith(">") for line, d in zip(lines, depths)]
    first_quote = next((i for i, q in enumerate(quoted) if q), None)
    if first_quote is None:
        return True
    end_first = (starts[1] - 1) if len(starts) > 1 else len(lines)
    if any(quoted[:end_first]):
        return False
    return not any(
        not quoted[i] and lines[i].strip() and labels[i] in ("SALUTATION", "CORPS")
        for i in range(first_quote, len(lines))
    )


def ask(prompt: str, model: str, token: str, retry_note: str | None, timeout: float = 180) -> tuple[object, dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    if retry_note:
        messages.append({"role": "user", "content": f"Ta réponse précédente était hors règles : {retry_note}. Corrige-la."})
    payload = {
        "model": model,
        "temperature": 0,
        # Borne la réflexion : une réponse coupée est illisible, donc redemandée puis rejetée.
        "max_tokens": MAX_TOKENS,
        "messages": messages,
        "response_format": {"type": "json_schema", "json_schema": {"name": "decoupage", "strict": True, "schema": RESPONSE_SCHEMA}},
        "usage": {"include": True},
    }
    if REASONING == "aucune":
        payload["reasoning"] = {"enabled": False}
    elif REASONING != "defaut":
        payload["reasoning"] = {"effort": REASONING}
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.load(response)
    usage = body.get("usage") or {}
    content = body["choices"][0]["message"]["content"]
    try:
        return json.loads(content), usage
    except (TypeError, ValueError):
        return None, usage


def annotate_one(example: dict, model: str, token: str, retries: int = 4) -> tuple[dict | None, list[dict]]:
    """Annotation d'un email (ou None après une panne réseau), et l'usage de chaque appel."""
    lines = to_lines(example)
    depths = quote_depths(example, lines)
    prompt = to_prompt(lines, depths)
    usages: list[dict] = []
    note = None
    for attempt in range(2):
        answer = None
        for net_try in range(retries):  # pannes réseau et réponses tronquées
            try:
                answer, usage = ask(prompt, model, token, note)
                usages.append(usage)
                break
            except urllib.error.HTTPError as error:
                if error.code in (408, 429, 500, 502, 503, 504) and net_try + 1 < retries:
                    time.sleep(5 * 2**net_try)
                    continue
                return None, usages
            except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError):
                if net_try + 1 < retries:
                    time.sleep(5 * 2**net_try)
                    continue
                return None, usages
        if isinstance(answer, dict) and answer.get("inclassable") is True:
            return {"id": example["id"], "status": "inclassable", "attempts": attempt + 1}, usages
        try:
            labels, starts = to_labels(lines, answer)
            check_draft(lines, answer.get("brouillon"), labels)
        except Refused as refused:
            note = str(refused)
            continue
        if not top_posted(lines, depths, labels, starts):
            return {"id": example["id"], "status": "inclassable", "attempts": attempt + 1, "by_rule": True}, usages
        return {"id": example["id"], "status": "ok", "attempts": attempt + 1, "labels": labels, "message_starts": starts}, usages
    return {"id": example["id"], "status": "hors_regles", "attempts": 2, "reason": note}, usages


def split_of(thread: str) -> str:
    bucket = int(hashlib.sha1(thread.encode()).hexdigest(), 16) % 10
    return "test" if bucket == 0 else "val" if bucket == 1 else "train"


def write_splits(folder: Path, emails: dict[str, dict], annotations: dict[str, dict]) -> Counter:
    stats: Counter = Counter()
    outs = {name: open(folder / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") for name in ("train", "val", "test")}
    try:
        for email_id in sorted(annotations):
            note = annotations[email_id]
            if note["status"] != "ok" or email_id not in emails:
                continue
            email = emails[email_id]
            lines = to_lines(email)
            row = {
                "id": email_id,
                "format": email["format"],
                "source": email["source"],
                "lines": lines,
                "labels": note["labels"],
                "message_starts": note["message_starts"],
                "complete": True,
                "list": email["list"],
                "thread": email["thread"],
                "date": email["date"],
            }
            name = split_of(email["thread"])
            outs[name].write(json.dumps(row, ensure_ascii=False) + "\n")
            stats[name] += 1
    finally:
        for out in outs.values():
            out.close()
    return stats


def main() -> None:
    global REASONING
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="dossier qui contient emails.jsonl, par exemple data/public")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--budget", type=float, default=3.0, help="dépense maximale, en dollars, pour tout le fichier")
    parser.add_argument("--limit", type=int, help="nombre d'emails à annoter au plus pendant cette exécution")
    parser.add_argument("--reasoning", default=REASONING, choices=("defaut", "aucune", "low", "medium", "high"), help="réflexion du modèle avant sa réponse")
    parser.add_argument("--split-only", action="store_true", help="répartir seulement, sans appel au modèle")
    args = parser.parse_args()
    REASONING = args.reasoning

    with open(args.folder / "emails.jsonl", encoding="utf-8") as f:
        emails = {e["id"]: e for e in map(json.loads, f)}
    path = args.folder / "annotations.jsonl"
    annotations: dict[str, dict] = {}
    if path.exists():
        with open(path, encoding="utf-8") as f:
            annotations = {a["id"]: a for a in map(json.loads, f)}
    stats: Counter = Counter()
    spent = sum(a.get("cost", 0.0) for a in annotations.values())
    stats["cout_deja_depense"] = round(spent, 4)

    if not args.split_only:
        token = os.environ.get(TOKEN_ENV)
        if not token:
            raise SystemExit(f"La variable {TOKEN_ENV} est vide.")
        todo = [e for i, e in emails.items() if i not in annotations][: args.limit]
        lock = threading.Lock()
        state = {"spent": spent, "stop": False}
        # Marge : un email peut coûter deux appels, et plusieurs tournent en même temps.
        margin = 0.02

        with open(path, "a", encoding="utf-8", newline="\n") as out, ThreadPoolExecutor(args.workers) as pool:

            def work(example: dict) -> None:
                with lock:
                    if state["stop"] or state["spent"] + margin > args.budget:
                        state["stop"] = True
                        stats["arret_budget"] += 1
                        return
                row, usages = annotate_one(example, args.model, token)
                cost = sum(float(u.get("cost") or 0.0) for u in usages)
                with lock:
                    state["spent"] += cost
                    stats["appels"] += len(usages)
                    stats["tokens_entree"] += sum(u.get("prompt_tokens", 0) for u in usages)
                    stats["tokens_sortie"] += sum(u.get("completion_tokens", 0) for u in usages)
                    if row is None:
                        stats["reseau"] += 1
                        return
                    row["cost"] = cost
                    stats[row["status"]] += 1
                    stats[f"essais_{row['attempts']}"] += 1
                    annotations[row["id"]] = row
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                    done = sum(stats[k] for k in ("ok", "inclassable", "hors_regles"))
                    if done % 100 == 0:
                        print(json.dumps({**stats, "cout": round(state["spent"], 4)}), flush=True)

            list(pool.map(work, todo))
        stats["cout_total"] = round(state["spent"], 4)

    stats.update({f"fichier_{k}": v for k, v in Counter(a["status"] for a in annotations.values()).items()})
    stats.update(write_splits(args.folder, emails, annotations))
    print(json.dumps(dict(sorted(stats.items())), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
