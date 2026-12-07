---
title: email-segmenter
emoji: ✉️
colorFrom: green
colorTo: blue
sdk: gradio
sdk_version: 6.33.0
python_version: "3.12"
app_file: app.py
pinned: false
license: mit
short_description: Découpe un email français en messages et en sections.
models:
  - TobFreeman/email-segmenter-fr
---

# email-segmenter : démo

On colle un email (HTML ou texte) ou on charge un `.eml`. La page montre chaque ligne en couleur
selon sa section : en-tête de citation, salutation, corps, signature. Les messages vont du plus
récent au plus ancien. Le corps du dernier message est rendu à part.

- Code : <https://github.com/TobenFreeman/email-segmenter>
- Modèle : [`TobFreeman/email-segmenter-fr`](https://huggingface.co/TobFreeman/email-segmenter-fr),
  version ONNX quantifiée, sur CPU.

## Vos données

Rien n'est gardé. L'application n'écrit aucun journal et n'a pas de bouton de signalement. Un
fichier chargé passe par le cache de Gradio ; il est effacé après cinq minutes au plus.

## Lancer en local

```
pip install -r requirements.txt
python app.py
```

Variables : `MODEL_ID` (dépôt Hugging Face ou dossier local, par défaut
`TobFreeman/email-segmenter-fr`) et `ONNX_FILE` (par défaut `model.onnx` ; `model.quantized.onnx` est plus petit, un peu moins juste).
