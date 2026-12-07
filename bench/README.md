# Banc de comparaison

Ce banc compare notre modèle aux outils libres qui retirent les citations et la signature d'un
email. Il n'affiche que des mesures, jamais le contenu d'un email : il peut tourner sur un jeu privé.

## Les outils comparés

| Outil | Version | Licence | Source | Ce qu'il fait |
|---|---|---|---|---|
| `talon` (Mailgun) | 1.7.1 | Apache 2.0 | [mailgun/talon](https://github.com/mailgun/talon) | citation (texte et HTML), signature par règles |
| `email_reply_parser` (Zapier) | 0.5.12 | MIT | [zapier/email-reply-parser](https://github.com/zapier/email-reply-parser) | citation et signature, en texte, règles anglaises |
| `quotequail` (Close) | 0.5.4 | MIT | [closeio/quotequail](https://github.com/closeio/quotequail) | citation (texte et HTML), pas de signature |
| `mail-parser-reply` | 1.36 | MIT | [alfonsrv/mail-parser-reply](https://github.com/alfonsrv/mail-parser-reply) | citation et signature, en texte, règles françaises |

Chaque paquet a été vérifié à la source le 7 décembre 2026 :

- `talon` : la version de PyPI (1.4.4) date de 2017. Le dépôt de Mailgun est actif : la version
  1.7.1 (octobre 2026) accepte Python 3.12 et 3.14, mais elle n'est publiée que sur GitHub. Le banc
  l'installe depuis l'étiquette `v1.7.1`. Sans l'extra `[ml]`, ni scikit-learn ni classifieur.
- `email_reply_parser` : PyPI, dernière version en 2020, dépôt peu actif (2024).
- `quotequail` : PyPI, version de septembre 2026, dépôt actif.
- `mail-parser-reply` : PyPI, version de décembre 2025. Il connaît le français.

Outils écartés :

- le classifieur de signature de `talon` (`talon.signature.extract`) : il demande l'adresse de
  l'expéditeur, absente du jeu, et il est entraîné sur de l'anglais ;
- `email_reply_parser` de GitHub (Ruby), `email_reply_trimmer` de Discourse (Ruby),
  `email-reply-parser` de Crisp (JavaScript), `planer` (Java, port de talon) : pas en Python ;
- Quagga et Jangada : prototypes de recherche, sans paquet maintenu.

## Les tâches

Toutes portent sur le message du haut, le plus récent.

- **T1 — dernier message** : toutes ses lignes, jusqu'au premier message cité.
- **T2 — corps seul** : ses lignes CORPS, sans salutation ni signature.
- **T3 — sans signature** : ses lignes SALUTATION et CORPS. Aucun outil ne retire la salutation.
  T3 mesure donc le retrait de la signature seul ; T2 le pénalise de la salutation en plus.

Ce que lit chaque outil :

| Outil | T1 | T2 et T3 |
|---|---|---|
| `talon` | `quotations.extract_from_plain` (ou `extract_from_html`) | puis `signature.bruteforce.extract_signature` |
| `email_reply_parser` | fragments du haut, jusqu'au premier fragment cité ou d'en-tête | `EmailReplyParser.parse_reply` |
| `quotequail` | `unwrap` (ou `unwrap_html`) : `text_top` | non géré |
| `mail-parser-reply` | `replies[0].full_body`, langues `fr` et `en` | `replies[0].body` |
| modèle | lignes avant le 2e début de message prédit | sections `corps` (et `salutation`) de `to_messages` |

`quotequail.quote` garde la ligne « Le … a écrit : » dans la réponse. `unwrap` la sépare : c'est
l'appel retenu.

## La méthode

Le jeu est un JSONL : `lines`, `labels`, `message_starts`, et `format` et `source` en option.

- **Entrée.** Par défaut (`--input lines`), chaque outil lit `"\n".join(lines)`. Avec
  `--input source`, `talon` et `quotequail` lisent le HTML d'origine. Les autres outils lisent
  toujours du texte. Un email sans `source` se replie sur `lines`. Le modèle lit toujours `lines` :
  c'est son propre prétraitement.
- **Recalage.** Un outil rend du texte. Ce texte se recale sur les lignes du jeu (`recaler`) :
  1. le texte et chaque ligne se coupent en mots, après normalisation NFKC, sans caractère
     invisible (espace de largeur nulle, trait d'union conditionnel), sans `>` de citation en tête ;
  2. les mots des lignes et ceux de la sortie s'alignent dans l'ordre (`difflib.SequenceMatcher`,
     sans heuristique « junk ») ;
  3. une ligne est retenue quand au moins la moitié de ses mots est alignée.

  Le recalage ne dépend donc ni des espaces, ni des coupures de ligne de l'outil. Une ligne coupée
  en partie (« Bien cordialement, » dont l'outil garde « Bien ») compte si la moitié reste. Une sortie
  HTML (`talon`, `quotequail`) passe d'abord par `html_to_lines`.
- **Mesures**, par tâche. Les lignes vides ne comptent pas.
  - emails exacts : les lignes retenues sont exactement les lignes attendues ;
  - à une ligne près : au plus une ligne de trop ou de moins ;
  - précision, rappel et F1 par ligne, cumulés sur le jeu.

  Chaque mesure est donnée pour tous les emails, pour les emails à un seul message, et pour les
  emails à plusieurs messages.
- **Confidentialité.** Le script n'affiche que des comptes et des parts. Une erreur d'outil se
  compte par son type, sans son message. Les journaux et avertissements des outils sont coupés.

## Refaire la mesure

Depuis la racine du dépôt, sans toucher à l'environnement du projet :

```
PYTHONUTF8=1 uv run --no-sync \
  --with "talon @ git+https://github.com/mailgun/talon@v1.7.1" \
  --with email-reply-parser==0.5.12 --with quotequail==0.5.4 --with mail-parser-reply==1.36 \
  python bench/compare.py data/v4/test.jsonl --model models/v4/model
```

Options :

- `--model` : dossier ou identifiant Hugging Face du modèle (`TobFreeman/email-segmenter-fr`).
  Sans lui, les outils seuls.
- `--tools talon,quotequail` : une partie des outils.
- `--input source` : le HTML d'origine pour `talon` et `quotequail`, quand le jeu a `source`.
- `--json mesures.json` : les mesures aussi en JSON.
- `--limit 50` : les 50 premiers emails.

Le modèle met environ 0,8 s par email sur un processeur (4 fils) ; les outils, quelques millisecondes.

## Résultats sur des emails réels

Le modèle mesuré ici est le modèle publié (`TobFreeman/email-segmenter-fr`). Entrée `lines`. En %.
`talon` n'a pas été mesuré sur ces deux jeux.

### Jeu privé : 1 217 emails réels en français (907 à un seul message)

Ce jeu n'est pas publié. Aucun de ses emails n'a servi à l'entraînement.

| Outil | T1 exacts | T1 à une ligne près | T1 F1 | T2 exacts | T2 à une ligne près | T2 F1 | T3 exacts | T3 F1 |
|---|---|---|---|---|---|---|---|---|
| `email_reply_parser` | 74,9 | 75,2 | 59,9 | 3,7 | 9,0 | 26,4 | 7,6 | 32,3 |
| `quotequail` | 95,2 | 97,7 | 98,8 | non géré | | | non géré | |
| `mail-parser-reply` | 98,0 | 98,4 | 97,9 | 6,7 | 56,5 | 69,5 | 54,6 | 80,8 |
| modèle | 99,1 | 99,3 | 99,3 | 72,9 | 84,6 | 89,7 | 73,3 | 91,7 |

### Listes de diffusion publiques : 163 emails (108 à un seul message)

Emails de debian-user-french, talk-fr et ubuntu-fr, étiquetés par un grand modèle (voir
`public/README.md`). Le modèle a été entraîné sur d'autres fils des mêmes listes : son score est
flatteur. Un modèle entraîné sans aucun email de ces listes obtient 99,4 en T1 et 81,0 en T2.

| Outil | T1 exacts | T1 à une ligne près | T1 F1 | T2 exacts | T2 à une ligne près | T2 F1 | T3 exacts | T3 F1 |
|---|---|---|---|---|---|---|---|---|
| `email_reply_parser` | 68,7 | 90,2 | 92,4 | 6,8 | 29,4 | 83,9 | 12,9 | 87,2 |
| `quotequail` | 93,9 | 98,2 | 98,9 | non géré | | | non géré | |
| `mail-parser-reply` | 89,0 | 90,8 | 93,7 | 16,6 | 40,5 | 78,3 | 30,1 | 82,0 |
| modèle | 100,0 | 100,0 | 100,0 | 90,8 | 99,4 | 99,5 | 91,4 | 99,6 |

Ce qu'on lit :

- Pour couper la citation (T1), `mail-parser-reply` et `quotequail` font presque aussi bien que le
  modèle, en moins d'une milliseconde. Le modèle met quelques centaines de millisecondes.
- Pour rendre le corps seul (T2) ou retirer la signature (T3), les règles ne suffisent pas en
  français : le nom, la fonction et les coordonnées restent dans le corps.

## Résultats sur le test synthétique `data/v4/test.jsonl`

433 emails synthétiques : 180 à un seul message, 253 à plusieurs. Entrée `lines`. En %. Ces tableaux
mesurent un modèle plus ancien (v4), entraîné sur ce générateur seul.

### T1 — dernier message

| Outil | Exacts | À une ligne près | Précision | Rappel | F1 | Exacts, 1 message | Exacts, plusieurs |
|---|---|---|---|---|---|---|---|
| `talon` | 91,9 | 97,5 | 96,0 | 99,3 | 97,6 | 98,9 | 87,0 |
| `email_reply_parser` | 45,7 | 48,0 | 47,9 | 99,2 | 64,6 | 99,4 | 7,5 |
| `quotequail` | 90,8 | 97,7 | 99,5 | 99,1 | 99,3 | 99,4 | 84,6 |
| `mail-parser-reply` | 76,4 | 79,7 | 82,0 | 100,0 | 90,1 | 100,0 | 59,7 |
| modèle v4 | 100,0 | 100,0 | 100,0 | 100,0 | 100,0 | 100,0 | 100,0 |

### T2 — corps seul

| Outil | Exacts | À une ligne près | Précision | Rappel | F1 | Exacts, 1 message | Exacts, plusieurs |
|---|---|---|---|---|---|---|---|
| `talon` | 2,1 | 10,8 | 42,1 | 99,3 | 59,1 | 1,1 | 2,8 |
| `email_reply_parser` | 1,1 | 7,8 | 24,9 | 100,0 | 39,9 | 1,1 | 1,2 |
| `quotequail` | non géré | | | | | | |
| `mail-parser-reply` | 7,8 | 26,3 | 43,1 | 97,2 | 59,7 | 5,6 | 9,5 |
| modèle v4 | 99,5 | 100,0 | 100,0 | 99,9 | 100,0 | 100,0 | 99,2 |

### T3 — sans signature (salutation + corps)

| Outil | Exacts | À une ligne près | Précision | Rappel | F1 | Exacts, 1 message | Exacts, plusieurs |
|---|---|---|---|---|---|---|---|
| `talon` | 5,5 | 21,7 | 48,3 | 99,4 | 65,0 | 6,1 | 5,1 |
| `email_reply_parser` | 3,7 | 15,7 | 28,5 | 100,0 | 44,4 | 5,6 | 2,4 |
| `quotequail` | non géré | | | | | | |
| `mail-parser-reply` | 22,6 | 35,1 | 49,5 | 97,5 | 65,7 | 22,2 | 22,9 |
| modèle v4 | 99,5 | 100,0 | 100,0 | 99,9 | 100,0 | 100,0 | 99,2 |

Le script donne aussi l'à-une-ligne-près, la précision, le rappel et le F1 de chaque groupe.

Avec `--input source`, `quotequail` passe à 92,4 % d'emails exacts en T1, `talon` à 90,5 %. Les
autres chiffres bougent de moins d'un point.

Ce qu'on lit :

- Pour T1, `talon` et `quotequail` repèrent bien les en-têtes français (« Le … a écrit : »,
  « De : … Envoyé : … »). `talon` garde souvent une ligne de séparation (« -----Message
  d'origine----- ») et le contenu des messages transférés. `email_reply_parser` ne connaît que les
  en-têtes anglais : il échoue sur presque tous les fils français.
- Pour T2 et T3, les outils gardent la signature : leurs règles de signature visent l'anglais
  (« -- », « Thanks », « Regards ») ou quelques formules (« Cordialement »). Le nom, la fonction, le
  téléphone restent dans le corps.

## Limites

- **Ce test flatte notre modèle.** Il vient du même générateur que l'entraînement : mêmes
  signatures, mêmes en-têtes, mêmes clients de messagerie. Le modèle y est presque parfait. La vraie
  comparaison se fait sur des emails réels, avec la même commande sur un jeu privé.
- Les outils lisent ici un texte reconstruit à partir des lignes du modèle, pas l'email d'origine.
  Un outil conçu pour le texte brut d'un client de messagerie (citations en `>`) peut y perdre ses
  repères. `--input source` atténue ce biais pour les outils HTML.
- Les outils ne séparent pas la salutation : T2 les pénalise par construction. T3 isole la signature.
- Le recalage par mots peut se tromper sur une ligne très courte et répétée (un prénom seul) quand
  l'outil reformule beaucoup. Les tests de `tests/test_bench.py` couvrent les cas usuels.
- Le seuil de recalage (la moitié des mots d'une ligne) est un choix. Sur ce jeu, un seuil de
  30 %, 70 % ou 100 % donne les mêmes chiffres : les outils coupent entre deux lignes.
