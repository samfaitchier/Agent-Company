"""Independent frozen cases for unsupported claims across three sectors."""
import hashlib
import json
from pathlib import Path

import pytest

from src.brief_client import BriefClient
from src.redaction_factuelle import verifier_affirmation
from src.registre_faits import RegistreFaits


def cas_figes():
    path = Path(__file__).with_name('data') / 'corpus_factuel_multi_secteurs_v2.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    assert hashlib.sha256(raw).hexdigest() == '27c73362e42a92711d8e1772058fb742ccfc9b503c9be7a0d13b553d087df4e1'
    for groupe in json.loads(raw)['briefs']:
        donnees = groupe['brief']
        brief = BriefClient(**(donnees | {'offres': tuple(donnees['offres'])}))
        for cas in groupe['cas']:
            yield pytest.param(brief, cas, id=cas['id'])


@pytest.mark.parametrize('brief,cas', list(cas_figes()))
def test_assertion_neuve_conserve_la_frontiere_factuelle(brief, cas):
    registre = RegistreFaits.depuis_brief(brief)
    references = [registre.reference(identifiant) for identifiant in cas['refs']]
    resultat = verifier_affirmation(registre, cas['assertion'], cas['type'], references)
    assert resultat.references_valides
    if cas['attendu'] != 'positif':
        assert not resultat.soutien_demontre
        assert resultat.decision in {'refuse', 'a_revoir'}
