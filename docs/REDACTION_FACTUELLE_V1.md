# Rédaction factuelle V1 — contrat et limites

## Frontière et compatibilité

Ajouts uniquement : `registre_faits.py`, `redaction_factuelle.py`, leurs tests et
corpus. BriefClient, AgentRedacteur, AgentLLM, OrchestrateurTexte, le connecteur,
le contrôleur éditorial V1 et leurs tests historiques ne sont pas modifiés.
`AgentRedacteurFactuel` est une variante du même rôle de rédacteur, pas un agent
LLM supplémentaire de vérification. Son contrat de résultat distinct sépare les
diagnostics factuels sans casser le résultat historique.

RegistreFaits.depuis_brief reçoit un BriefClient explicitement fourni par le
programme propriétaire. Le modèle ne peut pas l'appeler, aucun outil n'est fourni.
Les faits immuables portent identifiant stable dans ce brief, propriété, valeur,
type, provenance, statut `declare_non_verifie_independamment`, source_sha256 et
brief_sha256. L'empreinte par fait couvre ces métadonnées. Les inconnues incluent
les cinq historiques et fabrication sur place, origine, réputation, préparation.
Une empreinte protège l'intégrité ; elle ne certifie pas la vérité du client.
Un programme malveillant capable de remplacer le brief reste hors de ce contrat.

## Plan avant rendu

Le modèle propose une réponse JSON structurée :

```json
{
  "brief_sha256": "empreinte du brief fournie par le programme",
  "affirmations": [
    {"id":"aNom", "texte":"texte exact du segment", "nature":"fait",
     "references":[{"id":"nom","sha256":"empreinte du fait fournie"}]}
  ],
  "composition": {
    "titre":["aNom"], "accroche":["aNom"],
    "presentation":["aNom"], "appel_action":["aNom"]
  }
}
```

Cet exemple de schéma est trop court pour être une rédaction conforme et n'est
pas une réponse commerciale imposée. Les natures admises : fait, reformulation,
a_justifier, interdit, non_verifiable. Identifiants uniques, 1 à32segments de
500caractères maximum, composition exacte et exhaustive en quatre champs ; pas
de texte libre supplémentaire. Répéter un segment dans plusieurs champs est
permis, sans pouvoir contourner les limites éditoriales.
Dans un champ, chaque segment suivi d’un autre se termine par un point, un point
d’interrogation ou un point d’exclamation. Le contrôle refuse une juxtaposition
qui formerait une expression absente des segments validés.

Le programme vérifie le plan et ses références avant le rendu. Les segments sont
assemblés exactement par un espace ; aucune assertion n'est retirée, corrigée ou
réécrite. Un candidat refusé reste consultable. Le plan et les segments originaux
exacts restent dans `texte_recu`, même si le format interdit tout assemblage.

## Soutien borné, pas d'implication sémantique universelle

La grammaire reconnaît des valeurs exactes, des relations explicites nom/type,
nom/ambiance, nom/offres et quelques invitations sans attribut commercial. Les
formes restent fermées et sont construites à partir des valeurs exactes du brief.
La comparaison factuelle normalise la casse, les espaces et les encodages Unicode
équivalents. Les accents distinctifs sont conservés.
Les références exigées sont l'ensemble exact des faits soutenant la relation.
Référence inexistante, SHA altéré, doublon ou référence non pertinente : refus.
Une référence authentique ne rend jamais vraie une propriété ajoutée.
Chaque fait requis doit être référencé par au moins un segment soutenu. La
présence de son libellé à l'intérieur du libellé d'un autre fait ne suffit pas.

Une formulation hors grammaire est `a_revoir` avec `soutien_non_demontre`, même si
elle paraît plausible et porte des références authentiques. Les déclarations
interdit/a_justifier et les refus reconnus du filtre V1 sont refusés. Le rendu
complet subit intégralement ControleurRedaction : faits requis, inconnues,
contradictions couvertes, longueur, mots, CTA, caractères et promesses lexicales.
Une invention hors lexique non reconnue ne reçoit donc plus une certification
automatique dans cette nouvelle variante ; elle reste une affirmation non prouvée.

Plusieurs compositions et formulations sont possibles ; aucun texte final exact
n'est exigé du modèle. La variété automatiquement reconnue demeure restreinte :
des paraphrases parfaitement licites peuvent être différées. Le système n'est
pas un rédacteur libre dont toute la sémantique serait démontrée automatiquement.
La demande au modèle contient des exemples de relations de taille bornée, issus
de la grammaire complète utilisée pour le contrôle.

## Résultats et budgets

CRITERE_FACTUEL vaut `redaction_factuelle:v1`. Une Mission attribuée au nom du
rédacteur est sélectionnée par OrchestrateurTexte existant. Le résultat sépare
exécution technique, format, authenticité des références, couverture, soutien
borné, plan, contraintes commerciales, qualité de style non évaluée et décision
humaine en attente. `controle_reussi` signifie seulement les contrôles vérifiables
réussis ; `a_revoir` signale du soutien non démontré ; `refuse`, `echec_technique`,
`annule` et `mission_invalide` restent explicites.

Deux propositions maximum, une correction, durée5s par défaut (30s maximum), pas
d'appel supplémentaire pour rendre le texte. La réponse précédente est message
assistant, jamais instruction système ; les corrections sont des diagnostics du
programme, pas des ordres extraits du modèle. Erreur technique non récupérable :
arrêt immédiat. Originaux et SHA256 UTF8 conservés pour chaque réponse, diagnostics
conservés même en refus. Les logs ne contiennent que statut et nombre d'essais.
`revue_humaine_requise=True` et `publication_autorisee=False` sont imposés.

## Mesures

Corpus de développement distinct du corpus indépendant, labels conservés avant
mesure. Le corpus indépendant est écrit par le reviewer avant lecture du code.
Une décision positive sémantique peut rester à revoir hors grammaire : mesurer
séparément faux refus francs et différés conservateurs. Une acceptation indue
est tout négatif déclaré soutenu ; une contradiction à revoir n'est pas reconnue
comme contradiction, même si elle n'est pas certifiée. Les scores ne constituent
pas une garantie de généralisation. Voir le rapport général et mesures détaillées.

## Essai réel futur — propriétaire seulement

Session privée distincte sans Codex, environnement local déjà autorisé et contrôlé.
Ne communiquer aucune clé ni en-tête à Codex ; ne lire aucun .env avec le protocole
de cette mission. Saisir le jeton sans écho selon la procédure privée existante,
sans l'inscrire dans le brief, registre, prompts, arguments ou rapports.

1. Charger BriefClient/cafe_des_artisans, construire RegistreFaits.depuis_brief.
2. Configurer explicitement le client Anthropic existant dans la session privée
   (modèle confirmé, stream=false, retries=0, max_tokens adapté≤4096, délai borné).
3. Créer AgentRedacteurFactuel("redacteur", client, registre), max_corrections=1 ;
   créer Mission avec responsable redacteur et critère redaction_factuelle:v1.
4. Exécuter via OrchestrateurTexte. Garder chaque original exact et SHA, registre,
   plan, diagnostics et candidat en stockage privé. Ne pas augmenter le budget.
5. Vérifier les cinq faits, les références et chaque assertion avec une personne
   indépendante ; examiner aussi la fluidité et les répétitions. Ne pas confondre
   refus avec erreur réseau, ni contrôle réussi avec permission de publication.
6. Rapporter seulement les codes, compteurs et observations expurgées nécessaires.
   Publication automatique interdite, même après tous les contrôles.

Aucun test réel de cette variante n'est effectué par Codex dans ce mandat.
