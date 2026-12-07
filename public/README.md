# Emails réels publics

Ce dossier mesure le modèle sur des emails **réels**, pris dans des archives publiques de listes de
diffusion francophones. Un grand modèle les étiquette ligne par ligne ; une relecture humaine
estime son taux d'erreur.

**Les emails ne sont pas dans le dépôt.** Ils contiennent des noms, des adresses et des signatures
de vraies personnes. Ils restent en local, dans `data/public/` (ignoré par git), et ne sont pas
republiés. Seuls les scripts sont dans le dépôt. Pour refaire le jeu, relancez les scripts.

## Sources

| Liste | Archive | Années | Forme |
|---|---|---|---|
| `debian-user-french` | lists.debian.org (MHonArc, une page par message) | 2022 à 2026 | texte et HTML |
| `talk-fr` (OpenStreetMap France) | lists.openstreetmap.org (Pipermail) | 2017 à 2022, un mois sur deux | texte |
| `talk-ca` (OpenStreetMap Canada) | lists.openstreetmap.org (Pipermail) | 2017 à 2023, un mois sur trois | texte |
| `talk-be` (OpenStreetMap Belgique) | lists.openstreetmap.org (Pipermail) | 2017 à 2023, un mois sur trois | texte |
| `ubuntu-fr` | lists.ubuntu.com (Pipermail) | 2012 à 2026 | texte |

Téléchargement : décembre 2026. Les listes de l'April ne sont pas utilisées : leur `robots.txt`
refuse les robots qui collectent des données pour l'IA.

## Méthode

```
fetch_lists.py   archives -> data/public/emails.jsonl   (3 000 emails au plus)
annotate.py      emails -> étiquettes du grand modèle -> train.jsonl, val.jsonl, test.jsonl
```

`fetch_lists.py` :

- une requête à la fois, deux secondes au moins entre deux, et le `Crawl-delay` du site s'il est
  plus long ; le `robots.txt` est respecté ;
- les fichiers bruts restent dans `data/public/raw/` : une reprise ne retélécharge rien ;
- écarte les messages vides (rien hors des citations), trop longs (plus de 600 lignes), en double,
  les recueils (« digest ») et ceux qui ne sont pas en français (mots outils comptés) ;
- un même sujet ne fournit que 6 messages au plus : les lettres d'information ne dominent pas ;
- vise, par liste : 45 % sans citation, 45 % avec la réponse au-dessus de la citation, 10 % avec
  une réponse sous la citation ou entre ses lignes ;
- retire la note que l'archive met à la place des pièces jointes : elle n'était pas dans l'email ;
- un message Debian en texte brut est remis en texte : MHonArc le met en HTML et change ses lignes
  « > » en `<blockquote>`.

`annotate.py` :

- envoie à `deepseek/deepseek-v4.1-flash-1017` (OpenRouter) les lignes numérotées de l'email,
  celles de `lines.py`, coupées à 240 caractères. En HTML, les lignes d'un `<blockquote>` reçoivent
  un « > » par niveau, dans la demande seulement ;
- sortie JSON structurée, température 0, sans réflexion : par message, `[première ligne, dernière
  ligne]` ou `null` pour l'en-tête, la salutation, le corps et la signature, et un drapeau
  `inclassable`. Avant les bornes, le modèle écrit un brouillon : pour chaque ligne, son numéro, sa
  lettre et son premier mot. Un brouillon dont le premier mot ne correspond pas à la ligne (numéros
  décalés) ou dont la lettre contredit les bornes est refusé ;
- à l'essai, la réflexion du modèle coûtait dix fois plus (jusqu'à 8 000 tokens pour un email
  court) ; sans réflexion ni brouillon, le modèle se trompait plus souvent sur « Bonjour, » et sur
  la formule de fin ;
- rejette une réponse hors règles : bornes hors de l'email, sections en désordre ou qui se
  chevauchent, ligne non vide oubliée, message cité sans en-tête, brouillon en désaccord. Une
  réponse rejetée est redemandée une fois, avec la règle enfreinte ;
- une ligne vide, ou faite seulement de « > », prend l'étiquette de la ligne d'avant ;
- un contrôle fixe complète le drapeau `inclassable` : une ligne citée dans le premier message, ou
  une salutation ou un corps hors citation sous la première ligne citée, rendent l'email
  inclassable ;
- reprend où il s'est arrêté (`annotations.jsonl`), s'arrête avant le budget (3 $ par défaut),
  et n'affiche que des comptes ;
- répartit les emails étiquetés et classables par fil (hachage de l'identifiant du premier
  message du fil) : 80 % `train`, 10 % `val`, 10 % `test`.

Conventions données au grand modèle : une ligne vide suit la section d'avant ; une ligne qui mêle
salutation et contenu est du corps ; une phrase de fin seule avant la formule (« N'hésitez pas… »)
est du corps ; les lignes citées en « > » appartiennent au message cité ; le pied automatique d'une
liste de diffusion est de la signature. Un email dont la réponse est sous la citation ou entre ses
lignes est `inclassable` : le modèle ne sait pas le découper, il n'entre dans aucun jeu.

## Commandes

```
PYTHONPATH=src uv run --no-sync python public/fetch_lists.py data/public
OPENROUTER_API_KEY=… PYTHONPATH=src uv run --no-sync python public/annotate.py data/public
uv run python training/evaluate.py models/v4/model data/public/test.jsonl
uv run python training/diagnose.py data/public/test.jsonl --model models/v4/model
```

`annotate.py --split-only` refait seulement la répartition, sans appel au modèle.

## Résultats

Mesures de décembre 2026.

| Liste | Emails retenus | Étiquetés | Inclassables | Rejetés |
|---|---|---|---|---|
| `talk-fr` | 1 600 | 1 014 | 240 | 346 |
| `debian-user-french` | 827 (244 en HTML) | 446 | 229 | 152 |
| `ubuntu-fr` | 150 | 107 | 23 | 20 |
| `talk-ca` | 90 | 69 | 5 | 16 |
| `talk-be` | 28 | 18 | 4 | 6 |
| Total | 2 695 | 1 654 | 501 | 540 |

Répartition : 1 312 `train`, 179 `val`, 163 `test`. Coût de l'annotation : 0,84 $ pour le
passage final, 1,9 $ en comptant les essais.

Relecture humaine de 36 emails du test (786 lignes non vides) : 4 emails ont au moins une erreur,
soit environ 13 lignes (1,7 %). Types d'erreur : « Hello » ou « Librement. » mis dans le corps ;
une réponse sous un en-tête sans citation au-dessus, non marquée inclassable ; un message cité
lui-même entrelacé, dont la réponse est rangée dans le message qu'il cite.

Modèle `models/v4` sur `test.jsonl` (163 emails, 3 901 lignes) :

| Mesure | Valeur |
|---|---|
| Lignes justes | 95,7 % |
| Emails exacts | 60,1 % |
| F1 en-tête | 0,853 (précision 0,747, rappel 0,993) |
| F1 salutation | 0,958 |
| F1 corps | 0,977 |
| F1 signature | 0,890 (précision 0,923, rappel 0,859) |
| F1 coupures entre messages | 0,793 (précision 0,664) |

Sur `val` et `test` réunis (342 emails) : 95,4 % de lignes justes, 56,7 % d'emails exacts.

Confusions principales sur le test : signature lue comme corps (62 lignes, surtout des liens et
la fin du message du haut), corps lu comme signature (47, surtout des lignes citées « > »),
signature lue comme en-tête (30, surtout le pied de liste « _____ » dans une citation : il coupe
un faux message). Un email d'un seul message est exact 7 fois sur 10 ; un email de deux messages
ou plus, 4 fois sur 10.

## Limites

- Les étiquettes viennent d'un grand modèle, pas d'une personne. La relecture d'un échantillon
  estime le taux d'erreur, elle ne le corrige pas.
- Les listes techniques (Debian, OpenStreetMap) ne ressemblent pas à des emails de service client :
  peu de salutations formelles, peu de signatures d'entreprise, beaucoup de commandes et de journaux.
- Presque tout est en texte brut ; le HTML vient seulement de Debian.
- Sur une liste, la réponse sous la citation est courante : ces emails sont écartés, alors qu'ils
  existent aussi dans la réalité.
- Le format « flowed » est recollé pour les messages Debian, pas pour ceux de Pipermail : les
  lignes y gardent la coupure à 72 caractères.
- 20 % des emails sont rejetés (réponse hors règles deux fois de suite) : surtout les longs fils à
  citations imbriquées. Le jeu étiqueté est donc plus simple que la réalité.
- Une citation elle-même entrelacée (réponse au milieu des lignes « > ») reste dans le corps du
  message cité : le contrôle fixe ne regarde que le message du haut.
- Avec une erreur d'annotation sur environ 2 % des lignes, un écart de moins de 2 points entre
  deux modèles n'est pas significatif sur ce jeu.
