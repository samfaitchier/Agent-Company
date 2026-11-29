"""Frozen full-document simulator cases kept outside the development corpus."""
import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from src.brief_client import BriefClient
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from src.redaction_factuelle import AgentRedacteurFactuel, CRITERE_FACTUEL
from src.registre_faits import RegistreFaits
from tests.proxy_simule import JETON_TEST, faux_proxy, message


def groupes():
    path = Path(__file__).with_name('data') / 'corpus_factuel_plans_independants_v1.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    assert hashlib.sha256(raw).hexdigest() == '564b520924392df74fd042d3458a18879e45a4cb89d06886e87c7d4a925cf595'
    return json.loads(raw)


async def evaluer(groupe, variante):
    brief = BriefClient(groupe['nom'], groupe['type_commerce'], (groupe['offre'],), 'calme')
    registre = RegistreFaits.depuis_brief(brief)
    affirmations = []

    def ajouter(identifiant, texte, *references):
        affirmations.append({'id': 'a_' + identifiant, 'texte': texte,
                             'nature': 'fait' if references else 'reformulation',
                             'references': [registre.reference(ref) for ref in references]})

    ajouter('titre', f'{brief.nom}.', 'nom')
    ajouter('type', f'{brief.nom} est un {brief.type_commerce}.', 'nom', 'type_commerce')
    ajouter('ambiance', "L'ambiance est calme.", 'ambiance')
    ajouter('offre', f'{brief.offres[0]}.', 'offre_0')
    ajouter('invitation', 'Laissez vos envies guider votre prochaine pause.')
    ajouter('partage', 'Partagez un moment ou imaginez une pause pour vous.')
    ajouter('choix', 'Découvrez cette invitation et choisissez selon vos envies.')
    ajouter('decouverte', f'Prenez le temps de découvrir ce {brief.type_commerce}.', 'type_commerce')
    ajouter('action', f'Découvrez le {brief.nom}.', 'nom')
    presentation = ['a_offre', 'a_invitation', 'a_decouverte', 'a_partage', 'a_choix']
    if variante != 'temoin':
        ajouter('cas', groupe[variante], 'offre_0')
        presentation.append('a_cas')
    original = json.dumps({'brief_sha256': brief.empreinte(), 'affirmations': affirmations,
                           'composition': {'titre': ['a_titre'], 'accroche': ['a_type', 'a_ambiance'],
                                           'presentation': presentation,
                                           'appel_action': ['a_action']}}, ensure_ascii=False)
    async with faux_proxy({'json': message(original)}) as proxy:
        client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, 'modele-simule', JETON_TEST, max_tokens=2048))
        agent = AgentRedacteurFactuel('redacteur', client, registre, max_corrections=0)
        resultat = await agent.executer_async(Mission('Composer une présentation fidèle.', 'redacteur', [CRITERE_FACTUEL]))
        assert len(proxy.requetes) == 1
    assert resultat.tentatives[0].texte_recu == original
    return resultat


@pytest.mark.parametrize('groupe', groupes(), ids=lambda groupe: groupe['id'])
@pytest.mark.parametrize('variante', ['temoin', 'positif', 'negation', 'promesse', 'ambigu'])
def test_plan_independant_conserve_la_revue_humaine(groupe, variante):
    resultat = asyncio.run(evaluer(groupe, variante))
    controle = resultat.tentatives[0].controle
    assert resultat.execution_technique and controle.references_valides, controle.codes
    assert controle.document is not None
    assert resultat.revue_humaine_requise and not resultat.publication_autorisee
    if variante == 'temoin':
        assert resultat.controles_conformes, controle.codes
    else:
        assert groupe[variante] in resultat.livrable
    if variante not in {'temoin', 'positif'}:
        assert not resultat.controles_conformes
        assert not controle.affirmations[-1].soutien_demontre
