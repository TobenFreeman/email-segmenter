# email-segmenter

[Version française](README.fr.md)

Splits a French email into messages, and each message into four zones: quote header, greeting,
body, signature. A small encoder (140 M parameters) classifies each line. It runs without a GPU.

```
$ email-segmenter examples/exemple.eml
Merci pour votre retour. Je peux passer prendre les mesures jeudi à 14h, ou vendredi matin si vous préférez.
Le devis suivra sous 48 heures.
```

The original email has a greeting, a five-line signature and the quoted message from the day
before. The command returns the body of the latest message, alone.

On 1,217 real French emails, the model returns the exact body of the latest message in 73% of
cases. The best rule-based tool returns 7%. Details are below, in "Comparison".

## Install

```
git clone https://github.com/TobenFreeman/email-segmenter
cd email-segmenter
uv sync
```

The model is downloaded from Hugging Face on first use:
[`TobFreeman/email-segmenter-fr`](https://huggingface.co/TobFreeman/email-segmenter-fr).

## Use

```
uv run email-segmenter message.eml            # body of the latest message
uv run email-segmenter message.html --json    # all messages, zone by zone
cat message.txt | uv run email-segmenter -
```

With `--json`, messages come out from the most recent to the oldest. The keys are in French:
`entete` (quote header), `salutation` (greeting), `corps` (body), `signature`.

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

In Python:

```python
from email_segmenter.cli import load_segmenter, segment

messages = segment(html, "html", load_segmenter("TobFreeman/email-segmenter-fr"))
```

## How it works

```
email (HTML or text)
   │  lines.py      one line per HTML block or per <br>
   ▼
lines ──► encoder (mmBERT-small) ──► one label per line
   │  messages.py   ENTETE, SALUTATION, CORPS, SIGNATURE
   ▼
messages: four contiguous zones, in order
```

Each line starts with a marker token; the encoder classifies the line at the position of that
marker. A new message starts at each quote header ("Le … a écrit :", a "De : / Envoyé : / À : /
Objet :" block, "Message transféré").

## Measurements

| Set | Emails | Correct lines | Fully correct emails |
|---|---|---|---|
| Real French emails (private set) | 1,217 | 93% | 58% |
| Public mailing lists | 163 | 98.9% | 82% |
| Synthetic test | 872 | 99.9% | 97% |

- The private set is not published, and none of its emails was used for training. This is the
  figure to remember.
- The mailing lists of the test set are the same as those used for training, with other threads:
  this score is flattering. The labels come from a large model, with about 2% of errors.
- The synthetic test comes from the same generator as the training data: this score is flattering
  too.

## Comparison with existing tools

Share of emails where the result is exact, on the 1,217 real emails of the private set:

| Tool | Latest message | Body only | Without the signature |
|---|---|---|---|
| `email_reply_parser` 0.5.12 | 74.9% | 3.7% | 7.6% |
| `quotequail` 0.5.4 | 95.2% | not supported | not supported |
| `mail-parser-reply` 1.36 | 98.0% | 6.7% | 54.6% |
| **email-segmenter** | **99.1%** | **72.9%** | **73.3%** |

- **Latest message**: everything before the first quoted message. Good rule-based tools do almost
  as well as the model.
- **Body only**: without the greeting and the signature. This is where the model is useful: within
  one line, it is right in 85% of emails.
- The model is slow: a few hundred milliseconds per email on a CPU, against less than a
  millisecond for rule-based tools.

`talon` (Mailgun) is part of the benchmark, but it was not measured on these real emails. The
method, the command and the other tables are in [`bench/README.md`](bench/README.md) (in French).

## The data

The model is trained on two sources.

**Synthetic emails**, published on Hugging Face:
[`TobFreeman/emails-fr-synthetiques`](https://huggingface.co/datasets/TobFreeman/emails-fr-synthetiques)
(9,305 emails, 20,264 messages, 308,734 lines).

```
synth/generate.py   four large models write fictional email threads (randomly drawn setting)
synth/render.py     formatting like a mail client, labels known by construction
```

- `generate.py` draws the setting of each thread: 20 relationships, 48 sectors, tone, length,
  typos. A large model writes the content only. Four models share the threads: DeepSeek V4.1
  Flash, Mistral Large, Qwen 3 and Gemini 3.1 Flash Lite.
- `render.py` builds the signatures, the dates and the quote headers, like Gmail, Outlook, Apple
  Mail, Thunderbird, Yahoo, their mobile versions, a ticketing tool or plain text. The labels are
  known by construction: each piece of text carries an invisible mark, read after the model's real
  preprocessing.
- People and companies are fictional. Phone numbers are in the ranges reserved for fiction, and
  personal email addresses are in the `.example` domain.
- The generator was tuned with aggregate statistics from real emails.

**Real emails from public mailing lists** (debian-user-french, OpenStreetMap talk-fr, ubuntu-fr):
1,312 training emails, labelled by a large model. They contain the names of real people: they are
not republished. The scripts that download and label them are in [`public/`](public/README.md).

## ONNX engine

The model can be exported to ONNX. This engine runs with ONNX Runtime, without torch or
transformers.

```
uv run email-segmenter message.eml --onnx
uv run email-segmenter message.eml --onnx-file model.quantized.onnx    # smaller, slightly less accurate
uv run python training/export_onnx.py models/v6/model models/v6/onnx   # redo the export
```

With a Hugging Face identifier, the command reads the file from the `onnx/` subfolder of the
repository. Torch and transformers come with the `torch` extra
(`pip install "email-segmenter[torch]"`). If they are missing, the command uses the ONNX engine.

Measured on 342 real mailing-list emails, CPU, 4 threads, one email at a time:

| Engine | Size | Time per email (median) | Correct lines | Fully correct emails |
|---|---|---|---|---|
| PyTorch | 537 MB | 287 ms | 98.6% | 82.5% |
| ONNX | 539 MB | 203 ms | 98.6% | 82.5% |
| Quantized ONNX (int8) | 134 MB | 180 ms | 98.0% | 78.7% |

The ONNX engine returns exactly the labels of PyTorch. The quantized model is four times smaller
and faster, but it changes the label of about one line in a hundred: it is not the default.
`training/benchmark_onnx.py` reruns these measurements.

## Demo

`space/` contains a Gradio page for Hugging Face Spaces. Paste an email or upload an `.eml`; the
page shows each line coloured by zone, message by message. Nothing is stored.

```
uv run --with gradio==6.33.0 python space/app.py
```

## Limitations

- Almost all errors are at the boundary between the body and the signature, within one or two
  lines around the closing formula.
- The model knows French, and some English. It recognises quote headers in German, Spanish,
  Italian, Portuguese and Dutch, but not an email written in these languages.
- A reply inserted between the lines of a quoted message is not handled.
- The preprocessing is part of the model: `lines.py` must produce the lines, identically.
- The model is slow compared with rule-based tools. To cut the quotation only, a rule-based tool is
  often enough.

## Retrain

```
# 1. Synthetic emails
OPENROUTER_API_KEY=… uv run python synth/generate.py 3000 data/threads-a.jsonl
OPENROUTER_API_KEY=… uv run python synth/generate.py 3000 data/threads-b.jsonl --start 3000 \
    --models mistralai/mistral-large-2512,qwen/qwen3-235b-a22b-2507,google/gemini-3.1-flash-lite
uv run python synth/render.py data/threads-a.jsonl data/threads-b.jsonl data/v5

# 2. Public emails (see public/README.md)
uv run python public/fetch_lists.py data/public
OPENROUTER_API_KEY=… uv run python public/annotate.py data/public

# 3. Training on both
mkdir data/v6
cat data/v5/train.jsonl data/public/train.jsonl > data/v6/train.jsonl
cat data/v5/val.jsonl data/public/val.jsonl > data/v6/val.jsonl
uv run python training/train.py data/v6 models/v6/model --epochs 3
uv run python training/evaluate.py models/v6/model data/public/test.jsonl
```

Generation and labelling cost about $6 in total. Training takes 15 minutes on an L4 GPU.
`training/diagnose.py` describes a dataset and the errors of a model, as counts only.

## License

Code and model: MIT. Synthetic dataset: CC BY 4.0. The base model,
[`jhu-clsp/mmBERT-small`](https://huggingface.co/jhu-clsp/mmBERT-small), is under the MIT license.
