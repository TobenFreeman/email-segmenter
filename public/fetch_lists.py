"""Télécharge des archives publiques de listes de diffusion francophones et en tire des emails réels.

    PYTHONPATH=src uv run --no-sync python public/fetch_lists.py data/public

Deux formes d'archive :
- Pipermail (Mailman 2) : un fichier `AAAA-Mois.txt.gz` par mois, en texte brut ;
- MHonArc (lists.debian.org) : une page HTML par message, qui garde le HTML d'origine.

Le débit est poli : une requête à la fois, une pause entre deux (au moins le `Crawl-delay` du site),
et le `robots.txt` de chaque site est respecté. Les fichiers bruts restent dans `<sortie>/raw/` :
une reprise ne retélécharge rien.

Les messages vides, trop longs (plus de 600 lignes), en double ou pas en français sont écartés.
Sortie : `<sortie>/emails.jsonl`, un email par ligne : `{"id", "format", "source", "list", "thread",
"date", "citation"}`. N'affiche que des comptes.
"""

import argparse
import gzip
import hashlib
import html
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import Counter
from email.header import decode_header, make_header
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString
from bs4.element import PreformattedString

from email_segmenter.lines import html_to_lines, text_to_lines

USER_AGENT = "email-segmenter-corpus/0.1 (archives publiques, une requete a la fois)"
PAUSE = 2.0
MAX_LINES = 600
MAX_EMAILS = 3000
SEED = 20261207

MONTHS = (
    "January February March April May June July August September October November December"
).split()

# Chaque liste : sa forme d'archive, ses années, la part d'un mois sur `step`, son quota d'emails.
LISTS = (
    {"name": "debian-user-french", "kind": "mhonarc", "base": "https://lists.debian.org/debian-user-french/",
     "years": (2022, 2026), "per_month": 25, "quota": 1100},
    {"name": "talk-fr", "kind": "pipermail", "base": "https://lists.openstreetmap.org/pipermail/talk-fr/",
     "years": (2017, 2022), "step": 2, "quota": 1600},
    {"name": "talk-ca", "kind": "pipermail", "base": "https://lists.openstreetmap.org/pipermail/talk-ca/",
     "years": (2017, 2023), "step": 3, "quota": 100},
    {"name": "talk-be", "kind": "pipermail", "base": "https://lists.openstreetmap.org/pipermail/talk-be/",
     "years": (2017, 2023), "step": 3, "quota": 50},
    {"name": "ubuntu-fr", "kind": "pipermail", "base": "https://lists.ubuntu.com/archives/ubuntu-fr/",
     "years": (2012, 2026), "step": 1, "quota": 150},
)

# Part visée de chaque forme de citation dans le quota d'une liste ; le reste comble les manques.
CITATION_SHARE = {"aucune": 0.45, "en_haut": 0.45, "entremelee": 0.10}

FR_WORDS = set(
    "le la les des du un une et est pour que qui dans pas sur avec ce cette il elle je vous nous on au aux "
    "mais ou ne se sont être avoir fait peut merci bonjour bonsoir salut aussi très plus comme si ça".split()
)
EN_WORDS = set("the and is to of in that for it with this you are be not have thanks hi what can will from".split())
NL_WORDS = set("het een en van ik niet dat op te met voor zijn ook maar wat bij nog naar wordt dank".split())
_WORD = re.compile(r"[a-zàâäçéèêëîïôöûùüÿœ']+")

_PIPERMAIL_FROM = re.compile(rb"^From \S+ at \S+\s+\w{3} \w{3}\s+\d+ \d\d:\d\d:\d\d \d{4}\s*$", re.M)
# Note ajoutée par l'archive à la place des pièces jointes : elle n'était pas dans l'email reçu.
_SCRUBBED = re.compile(
    r"^-{6,} (next part|section suivante|partie suivante|prochaine partie) -{6,}$", re.I | re.M
)
_ATTRIBUTION = re.compile(r"(a\s+écrit|wrote|écrivait|a écrit)\s*:?\s*$", re.I)
MAX_PER_SUBJECT = 6
_SUBJECT_PREFIX = re.compile(r"^((re|tr|fwd?|aw|sv)\s*:\s*|\[[^\]]*\]\s*)+", re.I)
_SUBJECT_NOISE = re.compile(r"[\d\W_]+")
_DIGEST = re.compile(r"Today's Topics|Sujets du jour|Messages du jour|Digest, Vol \d", re.I)


class Fetcher:
    """Une requête à la fois, une pause entre deux, le robots.txt de chaque site respecté."""

    def __init__(self, pause: float = PAUSE) -> None:
        self.pause = pause
        self.last = 0.0
        self.robots: dict[str, tuple[urllib.robotparser.RobotFileParser | None, float]] = {}
        self.stats: Counter = Counter()

    def _raw(self, url: str) -> tuple[int, bytes]:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, b""

    def _wait(self, delay: float) -> None:
        gap = time.monotonic() - self.last
        if gap < delay:
            time.sleep(delay - gap)
        self.last = time.monotonic()

    def _rules(self, url: str) -> tuple[urllib.robotparser.RobotFileParser | None, float]:
        parts = urllib.parse.urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self.robots:
            self._wait(self.pause)
            try:
                status, body = self._raw(host + "/robots.txt")
            except (urllib.error.URLError, TimeoutError, OSError):
                status, body = 503, b""
            parser = urllib.robotparser.RobotFileParser()
            if 200 <= status < 300:
                parser.parse(body.decode("utf-8", "replace").splitlines())
            elif 400 <= status < 500:
                parser = None  # RFC 9309 : un robots.txt absent ou refusé (4xx) n'interdit rien.
            else:
                parser.disallow_all = True  # serveur en panne : on s'abstient.
            delay = PAUSE
            if parser is not None:
                delay = max(delay, float(parser.crawl_delay(USER_AGENT) or 0))
            self.robots[host] = (parser, delay)
        return self.robots[host]

    def get(self, url: str, cache: Path | None = None) -> bytes | None:
        if cache is not None and cache.exists():
            self.stats["cache"] += 1
            return cache.read_bytes()
        parser, delay = self._rules(url)
        if parser is not None and not parser.can_fetch(USER_AGENT, url):
            self.stats["interdit_par_robots"] += 1
            return None
        for attempt in range(3):
            self._wait(delay * (1 + 2 * attempt))
            try:
                status, body = self._raw(url)
            except (urllib.error.URLError, TimeoutError, OSError):
                status, body = 0, b""
            if status == 200:
                self.stats["telecharges"] += 1
                if cache is not None:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_bytes(body)
                return body
            if status not in (0, 429, 500, 502, 503, 504):
                break
        self.stats[f"echec_http_{status}"] += 1
        return None


# --- Analyse des archives --------------------------------------------------------------------


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def _header(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


def parse_pipermail(data: bytes) -> list[dict]:
    """Messages d'un fichier mensuel Pipermail (`.txt` décompressé) : en-têtes utiles et corps."""
    starts = [m.start() for m in _PIPERMAIL_FROM.finditer(data)] + [len(data)]
    messages = []
    for a, b in zip(starts, starts[1:]):
        text = _decode(data[a:b]).replace("\r\n", "\n")
        head, _, body = text.partition("\n\n")
        headers: dict[str, str] = {}
        key = None
        for line in head.split("\n")[1:]:
            if line[:1] in (" ", "\t") and key:
                headers[key] += " " + line.strip()
            elif ":" in line:
                key, _, value = line.partition(":")
                key = key.strip().lower()
                headers[key] = value.strip()
        scrubbed = _SCRUBBED.search(body)
        if scrubbed:
            body = body[: scrubbed.start()]
        messages.append({
            "message_id": headers.get("message-id", "").strip("<> "),
            "references": re.findall(r"<([^>]+)>", headers.get("references", "") + " " + headers.get("in-reply-to", "")),
            "subject": _header(headers.get("subject", "")),
            "date": headers.get("date", ""),
            "format": "text",
            "source": body.rstrip("\n") + "\n",
        })
    return messages


_MH_COMMENT = re.compile(r"<!--X-([A-Za-z-]+): (.*?) -->")
_MH_BODY = re.compile(r"<!--X-Body-of-Message-->(.*)<!--X-Body-of-Message-End-->", re.S)
_MH_ATTACHMENT = re.compile(r"<p><strong>Attachment:.*?</p>", re.S | re.I)
_TAG_NAME = re.compile(r"<([a-zA-Z][a-zA-Z0-9]*)")
# Balises que MHonArc pose sur un message en texte brut : au-delà, le message était en HTML.
_TEXT_TAGS = {"pre", "tt", "blockquote", "a", "br", "b", "i", "u"}


def mhonarc_text(body: str) -> str:
    """Texte d'origine d'un message en texte brut, que MHonArc a mis en HTML.

    MHonArc range le texte dans des `<pre>`, ou des `<tt>` en format « flowed » ; il change alors
    les lignes « > » en `<blockquote>`. On remet un « > » par niveau, et on recolle les lignes que
    le format « flowed » coupe (fin de ligne par une espace), comme les affiche un logiciel de courrier.
    """
    chunks: list[tuple[int, str]] = []

    def walk(node, depth: int) -> None:
        for child in node.children:
            if isinstance(child, PreformattedString):
                continue
            if isinstance(child, NavigableString):
                chunks.append((depth, str(child)))
            elif child.name == "blockquote":
                # Une citation commence et finit sur une ligne à elle.
                if chunks and not chunks[-1][1].endswith("\n"):
                    chunks.append((depth, "\n"))
                walk(child, depth + 1)
                if chunks and not chunks[-1][1].endswith("\n"):
                    chunks.append((depth + 1, "\n"))
            elif child.name == "pre":
                text = child.get_text()
                chunks.append((depth, text[1:] if text.startswith("\n") else text))
            elif child.name == "tt":
                # Format « flowed » : un <tt> par ligne ; une fin par une espace colle la ligne suivante.
                text = child.get_text()
                if text.endswith(" \n") and text.strip() != "--":
                    text = text[:-1]
                chunks.append((depth, text))
            elif child.name == "br":
                chunks.append((depth, "\n"))
            else:
                walk(child, depth)

    walk(BeautifulSoup(body, "html.parser"), 0)
    groups: list[tuple[int, str]] = []
    for depth, text in chunks:
        if groups and groups[-1][0] == depth:
            groups[-1] = (depth, groups[-1][1] + text)
        else:
            groups.append((depth, text))
    out: list[str] = []
    for depth, text in groups:
        lines = text.split("\n")
        if lines and not lines[-1].strip():
            lines.pop()
        out += [("> " * depth + line).rstrip() if line.strip() else ">" * depth for line in lines]
    return "\n".join(out).strip("\n") + "\n"


def parse_mhonarc(page: str) -> dict | None:
    """Un message d'une page MHonArc : le HTML d'origine, ou le texte s'il n'y avait que du texte."""
    meta: dict[str, list[str]] = {}
    for key, value in _MH_COMMENT.findall(page.split("<!--X-Head-End-->")[0]):
        meta.setdefault(key.lower(), []).append(html.unescape(value))
    match = _MH_BODY.search(page)
    if not match:
        return None
    body = _MH_ATTACHMENT.sub("", match.group(1))
    tags = {t.lower() for t in _TAG_NAME.findall(body)}
    if tags <= _TEXT_TAGS:
        fmt, source = "text", mhonarc_text(body)
    else:
        fmt, source = "html", body.strip() + "\n"
    return {
        "message_id": (meta.get("message-id") or [""])[0].strip("<> "),
        "references": meta.get("reference", []),
        "subject": (meta.get("subject") or [""])[0],
        "date": (meta.get("date") or [""])[0],
        "format": fmt,
        "source": source,
    }


# --- Tri des messages ---------------------------------------------------------------------


def to_lines(fmt: str, source: str) -> list[str]:
    return html_to_lines(source) if fmt == "html" else text_to_lines(source)


def own_and_quote(fmt: str, source: str) -> list[tuple[str, bool]]:
    """Lignes de l'email, chacune marquée citée ou non (« > » en texte, <blockquote> en HTML)."""
    if fmt == "text":
        return [(line, line.startswith(">")) for line in text_to_lines(source)]
    soup = BeautifulSoup(source, "html.parser")
    marker = "\x01CITATION\x01"
    for quote in soup.find_all("blockquote"):
        if quote.find_parent("blockquote") is None:
            quote.replace_with(BeautifulSoup(f"<p>{marker}</p>", "html.parser"))
    return [(line, line == marker) for line in html_to_lines(str(soup))]


def citation_kind(fmt: str, source: str) -> str:
    """`aucune`, `en_haut` (réponse au-dessus du message cité) ou `entremelee` (réponse dessous ou entre)."""
    marked = own_and_quote(fmt, source)
    first = next((i for i, (_, quoted) in enumerate(marked) if quoted), None)
    if first is None:
        return "aucune"
    after = 0
    for line, quoted in marked[first:]:
        if line.rstrip() in ("--", "-- ", "__") or line.startswith("_____"):
            break  # signature ou pied de liste : la suite ne compte pas
        if line.strip() and not quoted and not _ATTRIBUTION.search(line):
            after += 1
    return "entremelee" if after > 2 else "en_haut"


def is_french(text: str) -> bool:
    words = _WORD.findall(text.lower())
    fr = sum(w in FR_WORDS for w in words)
    en = sum(w in EN_WORDS for w in words)
    nl = sum(w in NL_WORDS for w in words)
    return fr >= 3 and fr >= 0.08 * len(words) and fr > 2 * en and fr > 2 * nl


def reason_to_drop(message: dict) -> str | None:
    lines = to_lines(message["format"], message["source"])
    if len(lines) > MAX_LINES:
        return "trop_long"
    own = [line for line, quoted in own_and_quote(message["format"], message["source"]) if not quoted and line.strip()]
    if not own or not any(len(line.split()) >= 2 for line in own):
        return "vide"
    if _DIGEST.search(message["source"][:4000]) or "digest" in message["subject"].lower():
        return "recueil"
    if not is_french(" ".join(own)):
        return "pas_francais"
    return None


def fingerprint(message: dict) -> str:
    text = " ".join(" ".join(to_lines(message["format"], message["source"])).split()).lower()
    return hashlib.sha1(text.encode()).hexdigest()


def short_hash(value: str) -> str:
    return hashlib.sha1(value.encode()).hexdigest()[:12]


def month_of(date: str) -> str:
    """`AAAA-MM` d'une date d'en-tête (« Wed, 1 Oct 2025 21:42:55 +0200 »)."""
    match = re.search(r"(\d{1,2}) (\w{3})\w* (\d{4})", date)
    if not match:
        return ""
    abbr = [m[:3] for m in MONTHS]
    month = abbr.index(match.group(2)) + 1 if match.group(2) in abbr else 0
    return f"{match.group(3)}-{month:02d}" if month else match.group(3)


def pick(candidates: list[dict], quota: int, rng: random.Random) -> list[dict]:
    """Tire au plus `quota` emails, en visant la part de chaque forme de citation."""
    by_kind: dict[str, list[dict]] = {}
    for c in candidates:
        by_kind.setdefault(c["citation"], []).append(c)
    for group in by_kind.values():
        rng.shuffle(group)
    chosen: list[dict] = []
    for kind, share in CITATION_SHARE.items():
        chosen += by_kind.get(kind, [])[: int(quota * share)]
    taken = {c["id"] for c in chosen}
    # Les manques se comblent sans entremêlées : le grand modèle les écarterait (inclassables).
    rest = [c for c in candidates if c["id"] not in taken and c["citation"] != "entremelee"]
    rng.shuffle(rest)
    return chosen + rest[: quota - len(chosen)]


# --- Téléchargement par liste -------------------------------------------------------------


def pipermail_messages(spec: dict, fetcher: Fetcher, raw: Path) -> list[dict]:
    index = fetcher.get(spec["base"], raw / "index.html")
    if index is None:
        return []
    files = sorted(set(re.findall(rb'href="((\d{4})-(\w+)\.txt\.gz)"', index)))
    first, last = spec["years"]
    wanted = []
    for name, year, month in files:
        y, m = int(year), month.decode()
        if first <= y <= last and m in MONTHS and (MONTHS.index(m) % spec["step"]) == 0:
            wanted.append(name.decode())
    messages = []
    for name in sorted(wanted):
        data = fetcher.get(spec["base"] + name, raw / name)
        if data is None:
            continue
        try:
            text = gzip.decompress(data)
        except (OSError, EOFError):
            text = data  # certains serveurs rendent le fichier déjà décompressé
        messages += parse_pipermail(text)
    return messages


def mhonarc_messages(spec: dict, fetcher: Fetcher, raw: Path) -> list[dict]:
    first, last = spec["years"]
    messages = []
    for year in range(first, last + 1):
        for month in range(1, 13):
            folder = f"{year}/{month:02d}/"
            index = fetcher.get(spec["base"] + folder + "maillist.html", raw / f"{year}-{month:02d}" / "maillist.html")
            if index is None:
                continue
            names = sorted(set(re.findall(r'href="(msg\d+\.html)"', index.decode("utf-8", "replace"))))
            # Tirage propre à chaque mois : un quota plus petit prend le début du même tirage.
            random.Random(f"{SEED}:{spec['name']}:{year}-{month:02d}").shuffle(names)
            for name in sorted(names[: spec["per_month"]]):
                page = fetcher.get(spec["base"] + folder + name, raw / f"{year}-{month:02d}" / name)
                if page is None:
                    continue
                message = parse_mhonarc(_decode(page))
                if message:
                    messages.append(message)
    return messages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("output", type=Path, help="dossier de sortie, par exemple data/public")
    parser.add_argument("--max", type=int, default=MAX_EMAILS)
    parser.add_argument("--pause", type=float, default=PAUSE)
    parser.add_argument("--lists", nargs="*", help="noms des listes à traiter (toutes par défaut)")
    args = parser.parse_args()

    fetcher = Fetcher(args.pause)
    stats: Counter = Counter()
    seen: set[str] = set()
    emails: list[dict] = []
    for spec in LISTS:
        if args.lists and spec["name"] not in args.lists:
            continue
        rng = random.Random(f"{SEED}:{spec['name']}")
        raw = args.output / "raw" / spec["name"]
        if spec["kind"] == "pipermail":
            messages = pipermail_messages(spec, fetcher, raw)
        else:
            messages = mhonarc_messages(spec, fetcher, raw)
        candidates = []
        subjects: Counter = Counter()
        for message in messages:
            stats[f"{spec['name']} lus"] += 1
            reason = reason_to_drop(message)
            if reason is None:
                # Un même sujet (fil, lettre d'information) ne fournit que quelques emails.
                subject = _SUBJECT_NOISE.sub(" ", _SUBJECT_PREFIX.sub("", message["subject"].lower())).strip()
                subjects[subject] += 1
                if subjects[subject] > MAX_PER_SUBJECT:
                    reason = "sujet_trop_frequent"
            if reason is None:
                key = fingerprint(message)
                if key in seen or (message["message_id"] and message["message_id"] in seen):
                    reason = "doublon"
                seen.update({key, message["message_id"]} - {""})
            if reason:
                stats[f"{spec['name']} ecartes_{reason}"] += 1
                continue
            root = message["references"][0] if message["references"] else message["message_id"]
            candidates.append({
                "id": f"{spec['name']}:{short_hash(message['message_id'] or fingerprint(message))}",
                "format": message["format"],
                "source": message["source"],
                "list": spec["name"],
                "thread": f"{spec['name']}:{short_hash(root or message['source'])}",
                "date": month_of(message["date"]),
                "citation": citation_kind(message["format"], message["source"]),
            })
        chosen = pick(candidates, spec["quota"], rng)
        for c in chosen:
            stats[f"{spec['name']} retenus_{c['citation']}"] += 1
        emails += chosen
        print(json.dumps({k: v for k, v in stats.items() if k.startswith(spec["name"])}, ensure_ascii=False), flush=True)

    emails = sorted(emails, key=lambda e: e["id"])[: args.max]
    args.output.mkdir(parents=True, exist_ok=True)
    with open(args.output / "emails.jsonl", "w", encoding="utf-8", newline="\n") as out:
        for email in emails:
            out.write(json.dumps(email, ensure_ascii=False) + "\n")
    stats["emails"] = len(emails)
    stats.update({f"formats_{k}": v for k, v in Counter(e["format"] for e in emails).items()})
    stats.update({f"requetes_{k}": v for k, v in fetcher.stats.items()})
    print(json.dumps(dict(sorted(stats.items())), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
