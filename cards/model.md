---
language:
  - fr
license: mit
base_model: jhu-clsp/mmBERT-small
library_name: transformers
pipeline_tag: token-classification
datasets:
  - TobFreeman/emails-fr-synthetiques
tags:
  - email
  - email-zoning
  - french
  - synthetic-data
  - onnx
---

# email-segmenter-fr

Découpe un email français en messages, et chaque message en quatre sections : en-tête de citation,
salutation, corps, signature. Le modèle classe chaque **ligne** de l'email.

*Line classifier that splits a French email thread into messages and zones (quote header,
greeting, body, signature). Trained on synthetic emails and public mailing-list emails.*

- Modèle de base : [`jhu-clsp/mmBERT-small`](https://huggingface.co/jhu-clsp/mmBERT-small),
  révision `abc32620dd4f6ab06f5fbe905dc25f310618e09f` (140 M de paramètres, licence MIT).
- Étiquettes : `ENTETE`, `SALUTATION`, `CORPS`, `SIGNATURE`.
- Code, commande et entraînement : <https://github.com/TobenFreeman/email-segmenter>.
- Fichiers : les poids PyTorch à la racine, et `onnx/model.onnx` et `onnx/model.quantized.onnx`
  pour ONNX Runtime.

## Utiliser

Le modèle ne s'utilise pas avec le `pipeline` standard : il attend un token marqueur au début de
chaque ligne, et le prétraitement HTML fait partie du modèle. Passez par le paquet :

```
git clone https://github.com/TobenFreeman/email-segmenter && cd email-segmenter && uv sync
uv run email-segmenter message.eml            # le corps du dernier message
uv run email-segmenter message.eml --json     # tous les messages, section par section
uv run email-segmenter message.eml --onnx     # moteur ONNX Runtime, sans torch
```

```python
from email_segmenter.cli import load_segmenter, segment

messages = segment(html, "html", load_segmenter("TobFreeman/email-segmenter-fr"))
```

## Données d'entraînement

Le modèle est entraîné sur deux sources :

- **7 505 emails synthétiques** :
  [`TobFreeman/emails-fr-synthetiques`](https://huggingface.co/datasets/TobFreeman/emails-fr-synthetiques).
  Quatre grands modèles écrivent des fils d'emails fictifs ; un script les met en forme comme une
  messagerie. Les étiquettes sont connues par construction. Le générateur a été ajusté à l'aide de
  statistiques agrégées d'emails réels.
- **1 312 emails réels de listes de diffusion publiques** (debian-user-french, talk-fr
  d'OpenStreetMap, ubuntu-fr), étiquetés par un grand modèle. Ces emails ne sont pas republiés.

Le modèle classe des lignes : il ne produit pas de texte.

Entraînement : 3 époques, taux d'apprentissage 5e-5, fenêtres de 2 048 tokens, 13 minutes sur un
GPU NVIDIA L4.

## Mesures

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

Pour couper seulement la citation, un bon outil à règles fait presque aussi bien, et bien plus
vite. Le modèle sert à rendre le corps seul, sans salutation ni signature. La méthode est dans le
dossier `bench/` du dépôt.

## Limites

- Presque toutes les erreurs sont à la frontière entre le corps et la signature, à une ou deux
  lignes près autour de la formule de fin.
- Français, et un peu d'anglais. Le modèle reconnaît les en-têtes de citation en allemand,
  espagnol, italien, portugais et néerlandais, mais pas un email écrit dans ces langues.
- Une réponse insérée entre les lignes d'un message cité n'est pas gérée.
- Le modèle est lent face aux outils à règles : quelques centaines de millisecondes par email sur
  un processeur.
- Le modèle quantifié (`onnx/model.quantized.onnx`) est quatre fois plus petit, mais il perd
  environ 4 points d'emails entièrement justes sur des emails réels.
