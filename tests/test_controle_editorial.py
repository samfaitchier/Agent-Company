"""Frozen fictitious labels, before/after metrics and adversarial combinations."""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from src.brief_client import cafe_des_artisans
from src.redaction_commerciale import AgentRedacteur, ControleurRedaction
from tests.test_redaction_commerciale import client, mission
from tests.proxy_simule import faux_proxy, message


CORPUS_PATH = Path(__file__).with_name("data") / "corpus_editorial_v1.json"
CORPUS = json.loads(CORPUS_PATH.read_text(encoding="utf8"))
CAS = CORPUS["cas"]


def document(cas, extra=""):
    data = dict(CORPUS["document_base"])
    data["presentation"] += (" " + cas["ajout"]) if cas["ajout"] else ""
    data["presentation"] += (" " + extra) if extra else ""
    return data


def texte(cas, extra=""):
    return json.dumps(document(cas, extra), ensure_ascii=False)


def controle(cas):
    return ControleurRedaction().verifier(cafe_des_artisans(), texte(cas))


@pytest.mark.parametrize("cas", CAS, ids=lambda c: c["id"])
def test_decision_sur_corpus_fictif_et_original_intact(cas):
    raw = texte(cas)
    q = ControleurRedaction().verifier(cafe_des_artisans(), raw)
    assert q.conforme is cas["attendu_conforme"]
    assert q.document.presentation == document(cas)["presentation"]
    assert q.document.titre == CORPUS["document_base"]["titre"]
    if not q.conforme:
        assert q.codes


def test_corpus_utf8_et_labels_figes():
    assert hashlib.sha256(CORPUS_PATH.read_bytes()).hexdigest() == "4f7c5d4eb219e6963bb66923f31a413f2543c86ee073b0d34031cd4fc1864a9b"
    assert [sum(c["classe"] == k for c in CAS) for k in ("positif", "negatif", "ambigu")] == [14, 36, 10]
    assert all("?" not in c["ajout"] for c in CAS)  # detects the repaired stdin transcoding error
    assert "méticuleusement préparés" in next(c["ajout"] for c in CAS if c["id"] == "N09")
    assert len({c["id"] for c in CAS}) == 60


def test_metriques_cas_clairs_et_ambigus_separes():
    decisions = [(c, controle(c).conforme) for c in CAS]
    fp = sum(c["classe"] == "positif" and not obtenu for c, obtenu in decisions)
    fn = sum(c["classe"] == "negatif" and obtenu for c, obtenu in decisions)
    ambigu_accepte = sum(c["classe"] == "ambigu" and obtenu for c, obtenu in decisions)
    assert (fp, fn, ambigu_accepte) == (0, 0, 0)
    # These are corpus counts, not a claimed real-world accuracy or semantic proof.


@pytest.mark.parametrize("identifiant", ["P01", "P03", "P04", "P07", "P08", "P09"])
def test_negations_grammaticales_tracees_sans_exempter_autres_gardes(identifiant):
    c = next(c for c in CAS if c["id"] == identifiant)
    q = controle(c)
    assert q.conforme and "negation_non_autorisee" not in q.codes
    assert any(x.startswith("negation_idiomatique:") for x in q.constats_editoriaux)


@pytest.mark.parametrize("identifiant", ["N00", "N01", "N02", "N03", "N04", "N05", "N06", "N07", "N08", "N33"])
def test_contradictions_explicites_reconnues(identifiant):
    q = controle(next(c for c in CAS if c["id"] == identifiant))
    assert not q.conforme and "contradiction_factuelle" in q.codes
    assert any(x.startswith("contradiction:") for x in q.constats_editoriaux)


@pytest.mark.parametrize("identifiant", ["A00", "A04", "A05", "A06", "A09"])
def test_negations_non_couvertes_ne_sont_pas_declarees_benignes(identifiant):
    q = controle(next(c for c in CAS if c["id"] == identifiant))
    assert not q.conforme and "negation_a_revoir" in q.codes
    assert "contradiction_factuelle" not in q.codes


@pytest.mark.parametrize("identifiant,categorie", [
    ("N09", "preparation"), ("N10", "unicite"), ("N11", "preparation"),
    ("N12", "fabrication"), ("N14", "origine"), ("N15", "garantie"),
    ("N16", "qualite"), ("N17", "savoir_faire"), ("N31", "reputation"),
])
def test_affirmations_non_documentees_exigent_justification(identifiant, categorie):
    q = controle(next(c for c in CAS if c["id"] == identifiant))
    assert not q.conforme and "affirmation_a_justifier:" + categorie in q.codes
    assert "preuve_absente_du_brief:" + categorie in q.constats_editoriaux


def test_exemptions_locales_ne_masquent_pas_les_affirmations_negatives():
    controleur = ControleurRedaction()
    bons = [c for c in CAS if c["classe"] == "positif" and c["ajout"]]
    mauvais = [c for c in CAS if c["classe"] in ("negatif", "ambigu")]
    for bon in bons:
        for mal in mauvais:
            for premier, second in [(bon, mal), (mal, bon)]:
                raw = texte(premier, second["ajout"])
                q = controleur.verifier(cafe_des_artisans(), raw)
                assert not q.conforme, (premier["id"], second["id"])


def test_enveloppe_json_et_tous_les_champs_conservent_les_controles():
    c = next(c for c in CAS if c["id"] == "N09")
    raw = texte(c)
    q = ControleurRedaction().verifier(cafe_des_artisans(), "```json\n" + raw + "\n```")
    assert not q.conforme and "affirmation_a_justifier:preparation" in q.codes
    assert q.document.presentation == document(c)["presentation"]
    for champ in ("titre", "accroche", "presentation", "appel_action"):
        data = dict(CORPUS["document_base"])
        data[champ] += " Créations uniques."
        q = ControleurRedaction().verifier(cafe_des_artisans(), json.dumps(data, ensure_ascii=False))
        assert "affirmation_a_justifier:unicite" in q.codes
    data = dict(CORPUS["document_base"], preuves="Le modele affirme que tout est prouve.")
    assert ControleurRedaction().verifier(cafe_des_artisans(), json.dumps(data)).codes == ("schema",)


def test_cycle_reel_simule_conserve_refus_correction_sha_et_verrous():
    async def scenario():
        refuse = texte(next(c for c in CAS if c["id"] == "N09"))
        bon = texte(next(c for c in CAS if c["id"] == "P01"))
        async with faux_proxy({"json": message(refuse)}, {"json": message(bon)}) as proxy:
            r = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert r.statut == "controle_reussi" and r.execution_technique and len(proxy.requetes) == 2
            assert [t.texte_recu for t in r.tentatives] == [refuse, bon]
            assert [t.sha256_texte for t in r.tentatives] == [hashlib.sha256(x.encode()).hexdigest() for x in (refuse, bon)]
            assert "affirmation_a_justifier:preparation" in r.tentatives[0].controle.codes
            assert r.tentatives[1].controle.constats_editoriaux
            retour = json.loads(proxy.requetes[1]["body"]["messages"][2]["content"])
            assert "Ne fabrique pas de justification" in retour["instruction"]
            assert r.revue_humaine_requise is True and r.publication_autorisee is False
            assert r.vers_dictionnaire()["tentatives"][0]["texte_recu"] == refuse
    asyncio.run(scenario())


def test_affirmations_refusees_apres_deux_reponses_et_sans_boucle():
    async def scenario():
        raw = texte(next(c for c in CAS if c["id"] == "N10"))
        async with faux_proxy(*[{"json": message(raw)}] * 3) as proxy:
            r = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert r.statut == "refuse" and r.execution_technique and not r.controles_conformes
            assert len(proxy.requetes) == len(r.tentatives) == 2
            assert all(t.texte_recu == raw for t in r.tentatives)
            assert r.revue_humaine_requise and not r.publication_autorisee
    asyncio.run(scenario())
