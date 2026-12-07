import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "synth"))

import langues  # noqa: E402
from generate import make_spec, model_of, parse_content, to_prompt, valid  # noqa: E402
from render import _MARKS, build, fiction_phones, read_threads, split_of, to_example  # noqa: E402

from email_segmenter.lines import LABELS  # noqa: E402


def fake_thread(spec: dict) -> dict:
    """Un fil écrit à la main, à la forme attendue du grand modèle."""
    return {
        "objet": "Devis pour la toiture",
        "participants": [
            {"fonction": None if p["type"] == "particulier" else "Gérant", "societe": None if p["type"] == "particulier" else "Toits du Sud", "ville": "Nîmes"}
            for p in spec["participants"]
        ],
        "messages": [
            {
                "salutation": None if m["salutation"] == "non" else "Bonjour,",
                "paragraphes": [
                    f"Voici le message numéro {i + 1}. Il tient en deux phrases.",
                    "- premier point",
                    "- second point",
                    "Date | Montant\n12/03 | 06 12 34 56 78",
                ],
                "formule": "Cordialement," if m["formule"] else None,
            }
            for i, m in enumerate(spec["messages"])
        ],
    }


def emails(count: int, start: int = 0) -> tuple[list[dict], int]:
    """Les emails rendus de `count` fils écrits à la main, et le nombre d'emails rejetés."""
    out, rejected = [], 0
    for n in range(start, start + count):
        thread_id = f"t{n:06d}"
        spec = make_spec(thread_id)
        for example in build({"id": thread_id, "spec": spec, "thread": fake_thread(spec)}):
            if example is None:
                rejected += 1
            else:
                out.append(example)
    return out, rejected


def test_un_fil_devient_des_emails_etiquetes_ligne_par_ligne():
    for n in range(40):
        thread_id = f"t{n:06d}"
        spec = make_spec(thread_id)
        thread = fake_thread(spec)
        assert valid(spec, thread)
        assert str(len(spec["messages"])) in to_prompt(spec)

    examples, _ = emails(40)
    for example in examples:
        assert len(example["lines"]) == len(example["labels"])
        assert set(example["labels"]) <= set(LABELS)
        assert example["message_starts"][0] == 1
        # Chaque message cité commence par son en-tête.
        for start in example["message_starts"][1:]:
            assert example["labels"][start - 1] == "ENTETE"
        assert not _MARKS.search(example["source"])


def test_le_rendu_rejette_moins_d_un_email_sur_cent():
    examples, rejected = emails(400)

    assert rejected < 0.01 * (len(examples) + rejected)


def test_les_nouvelles_mises_en_forme_apparaissent_et_restent_etiquetees():
    examples, _ = emails(600)
    sources = [e["source"] for e in examples]
    traits = {
        "Gmail sur téléphone": "border-left:1px #ccc solid",
        "Outlook sur téléphone": "ms-outlook-mobile",
        "Samsung": "originalMessage",
        "Mail d'iOS": '<div dir="ltr"><br><blockquote type="cite">',
        "outil de suivi, citation": "helpdesk_quote",
        "outil de suivi, historique": "border-top:1px solid #ddd",
        "liste Word": "MsoListParagraph",
        "signature en colonnes": "border-right:2px solid",
        "réseaux sociaux": "/suivre/",
        "bannière": "cid:banniere",
    }
    for name, needle in traits.items():
        assert any(needle in s for s in sources), name
    # Les en-têtes en langue étrangère sont étiquetés comme des en-têtes.
    foreign = ("schrieb", "escribió", "ha scritto", "escreveu", "schreef", "geschreven", "Betreff:", "Asunto:", "Oggetto:", "Assunto:", "Onderwerp:")
    found = 0
    for example in examples:
        for line, label in zip(example["lines"], example["labels"]):
            if any(word in line for word in foreign) and "@" in line:
                assert label == "ENTETE", line
                found += 1
    assert found > 0


def test_aucun_cas_a_l_etiquette_discutable():
    examples, _ = emails(300)
    for example in examples:
        assert "au-dessus de cette ligne" not in example["source"].lower()
        assert "above this line" not in example["source"].lower()


def test_l_historique_d_un_outil_de_suivi_donne_un_message_par_entree():
    examples, _ = emails(600)
    history = [e for e in examples if "border-top:1px solid #ddd" in e["source"]]
    assert history
    for example in history:
        starts = example["message_starts"]
        assert len(starts) >= 2
        for start in starts[1:]:
            assert example["labels"][start - 1] == "ENTETE"


def test_le_rendu_est_reproductible():
    for thread_id in ("t000007", "t003101", "t004502"):
        spec = make_spec(thread_id)
        row = {"id": thread_id, "spec": spec, "thread": fake_thread(spec)}

        assert build(row) == build(row)


def test_les_emails_d_un_fil_restent_dans_le_meme_jeu():
    assert split_of("t000012:0") == split_of("t000012:3")


def test_une_ligne_sans_marque_fait_rejeter_l_email():
    assert to_example("<div>Bonjour</div>", "html") is None


def test_les_telephones_du_texte_passent_dans_les_tranches_de_fiction():
    assert fiction_phones("Appelez le 06 12 34 56 78.") == "Appelez le 06 39 98 56 78."
    assert fiction_phones("Tél. 04.78.55.12.34") == "Tél. 04.65.71.12.34"
    assert fiction_phones("+33 1 44 87 20 10 ou +33 (0)7 61 22 33 44") == "+33 1 99 00 20 10 ou +33 (0)6 39 98 33 44"
    assert fiction_phones("dossier 2024-0612345678 et SIRET 123 456 789 00012") == "dossier 2024-0612345678 et SIRET 123 456 789 00012"


def test_les_en_tetes_etrangers_existent_dans_chaque_langue():
    from datetime import datetime

    when = datetime(2025, 3, 6, 14, 15)
    for lang in langues.LANGUES:
        for kind in ("gmail", "apple", "simple"):
            line = langues.wrote(kind, lang, "Paul Girard <paul@courriel.example>", "Paul Girard", when)
            assert line.endswith(":") and "Paul Girard" in line
        assert "2025" in langues.long_date(lang, when)


def test_plusieurs_fichiers_de_fils_se_lisent_a_la_suite(tmp_path):
    first, second = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    first.write_text(json.dumps({"id": "t000001"}) + "\n", encoding="utf-8")
    second.write_text(json.dumps({"id": "t003000"}) + "\n", encoding="utf-8")

    assert [row["id"] for row in read_threads([first, second])] == ["t000001", "t003000"]


def test_les_modeles_se_partagent_les_fils_a_tour_de_role():
    models = ["a", "b", "c"]

    assert [model_of(f"t{n:06d}", models) for n in range(3000, 3006)] == ["a", "b", "c", "a", "b", "c"]
    assert model_of("t000042", ["seul"]) == "seul"


def test_la_reponse_d_un_modele_se_lit_meme_dans_un_bloc_de_code():
    assert parse_content('```json\n{"objet": "x"}\n```') == {"objet": "x"}
    assert parse_content('{"objet": "x"}') == {"objet": "x"}


def test_une_salutation_ou_une_formule_seule_dans_les_paragraphes_fait_redemander_le_fil():
    spec = make_spec("t000003")
    thread = fake_thread(spec)
    assert valid(spec, thread)

    greeting = json.loads(json.dumps(thread))
    greeting["messages"][0]["paragraphes"].insert(0, "Bonjour Madame Roche,")
    closing = json.loads(json.dumps(thread))
    closing["messages"][-1]["paragraphes"].append("Cordialement,")

    assert not valid(spec, greeting)
    assert not valid(spec, closing)
