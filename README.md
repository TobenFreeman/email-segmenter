# email-segmenter

[English version](README.en.md)

Découpe un email français en messages, et chaque message en quatre sections : en-tête de citation,
salutation, corps, signature. Un petit encodeur (140 M de paramètres) classe chaque ligne. Il tourne
sans GPU.

```
$ email-segmenter examples/exemple.eml
Merci pour votre retour. Je peux passer prendre les mesures jeudi à 14h, ou vendredi matin si vous préférez.
Le devis suivra sous 48 heures.
```

L'email d'origine contient une salutation, une signature de cinq lignes et le message cité de la
veille. La commande rend le corps du dernier message, seul.

Sur 1 217 emails réels en français, le modèle rend le corps exact du dernier message dans 73 % des
cas. Le meilleur outil à règles en rend 7 %. Le détail est plus bas, dans « Comparaison ».

## Installer

```
git clone https://github.com/TobenFreeman/email-segmenter
cd email-segmenter
uv sync
```

Le modèle se télécharge depuis Hugging Face au premier appel :
[`TobFreeman/email-segmenter-fr`](https://huggingface.co/TobFreeman/email-segmenter-fr).

## Utiliser

```
uv run email-segmenter message.eml            # le corps du dernier message
uv run email-segmenter message.html --json    # tous les messages, section par section
cat message.txt | uv run email-segmenter -
```

Avec `--json`, les messages sortent du plus récent au plus ancien :

```json
[
  {
    "entete": null,
    "salutation": "Bonjour Monsieur Girard,",
    "corps": "Merci pour votre retour. Je peux passer prendre les mesures jeudi à 14h, ou vendredi matin si vous préférez.\nLe devis suivra sous 48 heures.",
    "signature": "Bien cordialement,\nClaire Morel\nAtelier Brune - Menuiserie\nTél : 04 65 71 00 12\nwww.atelier-brune.example"
  },
  {
    "entete": "Le lun. 3 mars 2025 à 18:02, Paul Girard <paul.girard@courriel.example> a écrit :",
    "salutation": "Bonjour,",
    "corps": "Je souhaite refaire les placards de ma cuisine. Pouvez-vous passer pour un devis ?",
    "signature": "Merci d'avance,\nPaul Girard\nEnvoyé de mon iPhone"
  }
]
```

En Python :

```python
from email_segmenter.cli import load_segmenter, segment

messages = segment(html, "html", load_segmenter("TobFreeman/email-segmenter-fr"))
```

## Comment ça marche

```
email (HTML ou texte)
   │  lines.py      une ligne par bloc HTML ou par <br>
   ▼
lignes ──► encodeur (mmBERT-small) ──► une étiquette par ligne
   │  messages.py   ENTETE, SALUTATION, CORPS, SIGNATURE
   ▼
messages : quatre sections d'un seul tenant, dans l'ordre
```

Chaque ligne commence par un token marqueur ; l'encodeur classe la ligne à la position de ce
marqueur. Un nouveau message commence à chaque en-tête de citation (« Le … a écrit : », bloc
« De : / Envoyé : / À : / Objet : », « Message transféré »).

## Les mesures

| Jeu | Emails | Lignes justes | Emails entièrement justes |
|---|---|---|---|
| Emails réels en français (jeu privé) | 1 217 | 93 % | 58 % |
| Listes de diffusion publiques | 163 | 98,9 % | 82 % |
| Test synthétique | 872 | 99,9 % | 97 % |

- Le jeu privé n'est pas publié, et aucun de ses emails n'a servi à l'entraînement. C'est le chiffre
  à retenir.
- Les listes de diffusion du test sont les mêmes que celles de l'entraînement, avec d'autres fils :
  ce score est flatteur. Les étiquettes viennent d'un grand modèle, avec environ 2 % d'erreurs.
- Le test synthétique vient du même générateur que l'entraînement : ce score est flatteur aussi.

## Comparaison avec les outils existants

Part des emails où le résultat est exact, sur les 1 217 emails réels du jeu privé :

| Outil | Dernier message | Corps seul | Sans la signature |
|---|---|---|---|
| `email_reply_parser` 0.5.12 | 74,9 % | 3,7 % | 7,6 % |
| `quotequail` 0.5.4 | 95,2 % | non géré | non géré |
| `mail-parser-reply` 1.36 | 98,0 % | 6,7 % | 54,6 % |
| **email-segmenter** | **99,1 %** | **72,9 %** | **73,3 %** |

- **Dernier message** : tout ce qui précède le premier message cité. Les bons outils à règles font
  presque aussi bien que le modèle.
- **Corps seul** : sans la salutation ni la signature. C'est ici que le modèle sert : à une ligne
  près, il est juste dans 85 % des emails.
- Le modèle est lent : quelques centaines de millisecondes par email sur un processeur, contre
  moins d'une milliseconde pour les outils à règles.

`talon` (Mailgun) fait partie du banc, mais il n'a pas été mesuré sur ces emails réels. La méthode,
la commande et les autres tableaux sont dans [`bench/README.md`](bench/README.md).

## Les données

Le modèle est entraîné sur deux sources.

**Des emails synthétiques**, publiés sur Hugging Face :
[`TobFreeman/emails-fr-synthetiques`](https://huggingface.co/datasets/TobFreeman/emails-fr-synthetiques)
(9 305 emails, 20 264 messages, 308 734 lignes).

```
synth/generate.py   quatre grands modèles écrivent des fils d'emails fictifs (cadre tiré au sort)
synth/render.py     mise en forme comme une messagerie, étiquettes par construction
```

- `generate.py` tire au sort le cadre de chaque fil : 20 relations, 48 secteurs, ton, longueur,
  fautes de frappe. Un grand modèle écrit seulement le contenu. Quatre modèles se partagent les
  fils : DeepSeek V4.1 Flash, Mistral Large, Qwen 3 et Gemini 3.1 Flash Lite.
- `render.py` compose les signatures, les dates et les en-têtes de citation, comme Gmail, Outlook,
  Apple Mail, Thunderbird, Yahoo, leurs versions sur téléphone, un outil de suivi de demandes ou du
  texte brut. Les étiquettes sont connues par construction : chaque morceau de texte porte une
  marque invisible, lue après le prétraitement réel du modèle.
- Les personnes et les sociétés sont fictives. Les téléphones sont dans les tranches réservées à la
  fiction, et les adresses des particuliers dans le domaine `.example`.
- Le générateur a été ajusté à l'aide de statistiques agrégées d'emails réels.

**Des emails réels de listes de diffusion publiques** (debian-user-french, talk-fr d'OpenStreetMap,
ubuntu-fr) : 1 312 emails d'entraînement, étiquetés par un grand modèle. Ils contiennent les noms de
vraies personnes : ils ne sont pas republiés. Les scripts qui les téléchargent et les étiquettent
sont dans [`public/`](public/README.md).

## Moteur ONNX

Le modèle s'exporte en ONNX. Ce moteur tourne avec ONNX Runtime, sans torch ni transformers.

```
uv run email-segmenter message.eml --onnx
uv run email-segmenter message.eml --onnx-file model.quantized.onnx    # plus petit, un peu moins juste
uv run python training/export_onnx.py models/v6/model models/v6/onnx   # refaire l'export
```

Avec un identifiant Hugging Face, la commande lit le fichier dans le sous-dossier `onnx/` du dépôt.
Torch et transformers viennent avec l'extra `torch` (`pip install "email-segmenter[torch]"`). S'ils
manquent, la commande prend le moteur ONNX d'office.

Mesures sur 342 emails réels de listes de diffusion, CPU, 4 fils, un email à la fois :

| Moteur | Taille | Temps par email (médiane) | Lignes justes | Emails entièrement justes |
|---|---|---|---|---|
| PyTorch | 537 Mo | 287 ms | 98,6 % | 82,5 % |
| ONNX | 539 Mo | 203 ms | 98,6 % | 82,5 % |
| ONNX quantifié (int8) | 134 Mo | 180 ms | 98,0 % | 78,7 % |

Le moteur ONNX rend exactement les étiquettes de PyTorch. Le modèle quantifié est quatre fois plus
petit et plus rapide, mais il change l'étiquette d'une ligne sur cent environ : il n'est pas le
choix par défaut. `training/benchmark_onnx.py` refait ces mesures.

## Démo

`space/` contient une page Gradio pour Hugging Face Spaces. On colle un email ou on charge un
`.eml` ; la page montre chaque ligne en couleur selon sa section, message par message. Rien n'est
gardé.

```
uv run --with gradio==6.33.0 python space/app.py
```

## Limites

- Presque toutes les erreurs sont à la frontière entre le corps et la signature, à une ou deux
  lignes près autour de la formule de fin.
- Le modèle connaît le français, et un peu l'anglais. Il reconnaît les en-têtes de citation en
  allemand, espagnol, italien, portugais et néerlandais, mais pas un email écrit dans ces langues.
- Une réponse insérée entre les lignes d'un message cité n'est pas gérée.
- Le prétraitement fait partie du modèle : `lines.py` doit produire les lignes, à l'identique.
- Le modèle est lent face aux outils à règles. Pour couper seulement la citation, un outil à règles
  suffit souvent.

## Refaire l'entraînement

```
# 1. Emails synthétiques
OPENROUTER_API_KEY=… uv run python synth/generate.py 3000 data/threads-a.jsonl
OPENROUTER_API_KEY=… uv run python synth/generate.py 3000 data/threads-b.jsonl --start 3000 \
    --models mistralai/mistral-large-2512,qwen/qwen3-235b-a22b-2507,google/gemini-3.1-flash-lite
uv run python synth/render.py data/threads-a.jsonl data/threads-b.jsonl data/v5

# 2. Emails publics (voir public/README.md)
uv run python public/fetch_lists.py data/public
OPENROUTER_API_KEY=… uv run python public/annotate.py data/public

# 3. Entraînement sur les deux
mkdir data/v6
cat data/v5/train.jsonl data/public/train.jsonl > data/v6/train.jsonl
cat data/v5/val.jsonl data/public/val.jsonl > data/v6/val.jsonl
uv run python training/train.py data/v6 models/v6/model --epochs 3
uv run python training/evaluate.py models/v6/model data/public/test.jsonl
```

La génération et l'étiquetage coûtent environ 6 $ en tout. L'entraînement prend 15 minutes sur un
GPU L4. `training/diagnose.py` décrit un jeu et les erreurs d'un modèle, en comptes seulement.

## Licence

Code et modèle : MIT. Jeu de données synthétique : CC BY 4.0. Le modèle de base,
[`jhu-clsp/mmBERT-small`](https://huggingface.co/jhu-clsp/mmBERT-small), est sous licence MIT.
