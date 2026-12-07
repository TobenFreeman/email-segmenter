---
language:
  - fr
license: cc-by-4.0
task_categories:
  - token-classification
tags:
  - email
  - email-zoning
  - synthetic
size_categories:
  - 1K<n<10K
configs:
  - config_name: default
    data_files:
      - split: train
        path: train.jsonl
      - split: validation
        path: val.jsonl
      - split: test
        path: test.jsonl
---

# emails-fr-synthetiques

9 305 emails **fictifs** en français, étiquetés ligne par ligne : en-tête de citation, salutation,
corps, signature. Le jeu sert à entraîner
[`TobFreeman/email-segmenter-fr`](https://huggingface.co/TobFreeman/email-segmenter-fr).

*9,305 synthetic French emails (threads with quoted replies and forwards), labelled line by line:
quote header, greeting, body, signature.*

| Jeu | Emails |
|---|---|
| `train` | 7 505 |
| `validation` | 928 |
| `test` | 872 |

Au total : 20 264 messages et 308 734 lignes. 41 % des emails n'ont qu'un message ; les autres en
citent de un à cinq. 8 % sont en texte brut, le reste en HTML. Quelques fils sont en anglais.

## Un exemple

```json
{
  "id": "t000012:2",
  "format": "html",
  "source": "<div dir=\"ltr\"><div>Bonjour Monsieur Payet,</div>…",
  "lines": ["Bonjour Monsieur Payet,", "", "Je reviens vers vous…", "Tuan", "", "De: Marco Payet <…>", "…"],
  "labels": ["SALUTATION", "SALUTATION", "CORPS", "SIGNATURE", "SIGNATURE", "ENTETE", "…"],
  "message_starts": [1, 6],
  "complete": true
}
```

- `source` : l'email d'origine, en HTML ou en texte.
- `lines` : les lignes vues par le modèle, après le prétraitement de `email_segmenter.lines`.
- `labels` : une étiquette par ligne. Une ligne vide prend l'étiquette de la ligne d'avant.
- `message_starts` : la première ligne de chaque message, à partir de 1. Le message le plus récent
  est en haut.
- `id` : le fil, puis le rang du message du haut. Tous les emails d'un fil sont dans le même jeu.

## Fabrication

1. Un script tire au sort le cadre de chaque fil : 20 relations (client et service client,
   collègues, candidat et recruteur…), 48 secteurs, nombre de messages, ton, longueur, fautes de
   frappe, noms des participants.
2. Un grand modèle écrit le contenu : objet, salutations, paragraphes, formules de fin. Quatre
   modèles se partagent les 5 951 fils :

   | Modèle | Fils |
   |---|---|
   | DeepSeek V4.1 Flash | 3 000 |
   | Gemini 3.1 Flash Lite | 1 000 |
   | Qwen 3 235B | 999 |
   | Mistral Large | 952 |

3. Un second script met chaque fil en forme comme Gmail, Outlook, Outlook web, Apple Mail,
   Thunderbird, Yahoo, leurs versions sur téléphone, un outil de suivi de demandes ou du texte
   brut. Il compose les signatures, les dates, les en-têtes de citation et les transferts. Une
   partie des en-têtes de citation est en allemand, espagnol, italien, portugais ou néerlandais.
4. Les étiquettes sont connues par construction : chaque morceau de texte porte une marque
   invisible, lue après le prétraitement réel du modèle.

Conventions d'étiquetage : une ligne qui mêle salutation et contenu est du corps ; une phrase de
fin seule avant la formule (« N'hésitez pas… ») est du corps ; la formule de fin, le nom, les
coordonnées, les mentions et les pieds automatiques sont de la signature.

Le code est public : <https://github.com/TobenFreeman/email-segmenter> (`synth/`).

## Données personnelles

Tout est fictif. Les noms viennent d'une liste de prénoms et de noms courants, tirés au sort. Les
sociétés sont inventées par le grand modèle. Les téléphones sont ramenés dans les tranches
réservées à la fiction par l'ARCEP. Les adresses électroniques des particuliers sont dans le
domaine `.example`. Une ressemblance avec une personne ou une société réelle est un hasard.

## Limites

- Les textes viennent de quatre grands modèles : leur style est plus régulier que celui de vrais
  emails.
- Les mises en forme sont imitées à la main. Les vrais emails en montrent davantage.
- Le générateur a été ajusté à l'aide de statistiques agrégées d'emails réels (longueur des
  signatures, part des emails à un seul message). Aucun email réel n'a été copié.
- Des noms de produits ou de marques réels peuvent apparaître dans quelques textes : les grands
  modèles en citent parfois, malgré la consigne.
- Un modèle entraîné sur ce jeu seul obtient 92 % de lignes justes sur des emails réels en
  français, contre 99,9 % sur le test de ce jeu.
