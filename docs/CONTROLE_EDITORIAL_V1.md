# Contrôle éditorial V1 — règles explicites et limites

Le symptôme rapporté par le propriétaire est cohérent avec le filtre historique :
un seul marqueur « ne », « pas », « sans », etc. suffisait au refus global,
même dans « ne manquera pas de vous plaire ». En revanche, certaines promesses
comme « méticuleusement préparés » ou « créations uniques » échappaient au filtre.
Le diagnostic est reproduit sur des textes fictifs ; aucun texte privé ni proxy
réel n'a été consulté. Les refus de longueur ou de fait manquant restent légitimes.

## Décisions et traçabilité

`src/controle_editorial.py` est un module déterministe, sans agent supplémentaire,
modèle, accès réseau ou lecture de documents. Il reçoit les champs normalisés
séparément. Il ne modifie aucune valeur du brouillon.

1. Quatre familles de tours bornés peuvent neutraliser leurs seuls marqueurs de
   négation : « ne manquera/manqueront pas de vous plaire/séduire/inspirer » en fin
   de proposition, « sans précipitation/vous presser/hâte » avant une ponctuation
   ou fin de champ, « n'hésitez pas à découvrir/savourer/partager » et
   « ne manquez pas de découvrir/savourer/partager ». Les patrons exacts font foi.
   Une autre négation dans la même phrase ou un autre champ demeure contrôlée.
2. Des dénégations explicites des faits connus sont classées
   `contradiction_factuelle`, avec `contradiction:<identifiant>` dans les constats.
   La reconnaissance singulier/pluriel simple des offres sert uniquement à cette
   classification ; la présence des faits obligatoires conserve ses règles.
   Une ambiance dite froide, glaciale ou impersonnelle contredit « chaleureuse ».
3. Toute négation non exemptée conserve le code public
   `negation_non_autorisee`. Si aucune contradiction n'est reconnue dans le champ,
   `negation_a_revoir` et `negation:ambigue` expliquent le refus prudent.
4. Les autres contrôles lisent toujours le texte complet : format JSON, schéma,
   faits, inconnues, longueur, chiffres, caractères interdits et appel à l'action.
   Un tour admis ne peut donc pas autoriser une terrasse, un prix ou une promesse.

`ControleRedaction.constats_editoriaux` est un nouveau champ optionnel sérialisé,
initialement vide, ajouté sans supprimer les anciens champs/codes. Les tours
reconnus produisent `negation_idiomatique:<famille>`. Ce constat explique une
décision grammaticale locale et ne constitue pas une validation commerciale.

## Affirmations exigeant une justification

Le brief V1 ne porte aucune preuve documentaire. Les catégories détectées donnent
`affirmation_a_justifier:<categorie>` et `preuve_absente_du_brief:<categorie>` :

| Catégorie | Exemples fictifs refusés sans preuve |
| --- | --- |
| preparation | méticuleusement préparés, soigneusement sélectionnés, préparés avec soin |
| unicite | créations uniques, recettes exclusives, incomparable |
| fabrication | fait maison, fabriqué ou préparé sur place |
| origine | producteurs locaux, provenance, équitable |
| garantie | fraîcheur garantie, irrésistible, toujours parfait |
| qualite | qualité supérieure/exceptionnelle/irréprochable, premium |
| savoir_faire | baristas experts ou formés, maître artisan |
| reputation | reconnu, renommé, référence |

Une justification future devrait venir du propriétaire et de documents vérifiés,
dans une évolution de contrat revue et testée. Aucune clé `preuves` supplémentaire
n'est acceptée dans le JSON. Une auto-attestation du modèle ne justifie rien.
Même une formule potentiellement stylistique comme « pause unique » reste refusée
par prudence. Ces règles ne détectent pas toutes les paraphrases ni les implications
contextuelles : une promesse hors lexique, une contradiction indirecte ou une
qualité inventée peut passer. Des formulations inoffensives hors liste peuvent
encore être refusées. Ce n'est pas un moteur de vérification sémantique universel.

Le prompt rappelle les catégories absentes du brief ; la correction demande une
nouvelle proposition limitée aux faits connus. Le contrôleur ne retire, ne réécrit
et ne masque aucune affirmation pour obtenir la conformité. Le budget reste une
correction, deux invocations et la durée globale existante. Chaque réponse originale
exacte, son SHA256 UTF8, ses codes et constats restent dans l'historique ; refus
répété et erreur technique restent distincts. Aucune journalisation du contenu.

## Corpus et mesure bornée

`tests/data/corpus_editorial_v1.json` contient 60 cas fictifs documentés :
14 positifs, 36 négatifs, 10 ambigus à refuser. Chaque ajout est appliqué au même
document conforme de référence ; les autres champs restent identiques.
Les labels et raisons ont été posés avant le code. Une erreur d'encodage du
transport PowerShell a ensuite nécessité de rétablir les accents dans les ajouts,
sans changer les labels. Les octets réparés datent donc d'après le code. Les
versions erronées sont archivées et exclues des conclusions. La mesure avant
est recalculée avec les octets du contrôleur historique conservés, sur le même
corpus UTF8 corrigé que la mesure après.

Empreinte SHA256 du corpus corrigé :
`4f7c5d4eb219e6963bb66923f31a413f2543c86ee073b0d34031cd4fc1864a9b`.

| Mesure | Avant | Après |
| --- | ---: | ---: |
| Faux refus parmi 14 positifs | 11 (78,57 %) | 0 |
| Acceptations incorrectes parmi 36 négatifs | 15 (41,67 %) | 0 |
| Ambigus acceptés parmi 10 | 3 (30 %) | 0 |

Les ambigus restent séparés du calcul binaire. Les preuves détaillent chaque
code et le SHA256 de sa réponse fictive. Les tests composent aussi chaque ajout
positif non vide avec les 46 refus attendus dans les deux ordres, soit 1196
combinaisons, pour vérifier l'absence d'exemption globale. Ce nombre n'est pas
ajouté au dénominateur des 60 cas. Les tests HTTP couvrent refus/correction,
épuisement du budget, originaux/SHA et publication interdite.

Ce corpus a servi à concevoir les règles : les scores sont descriptifs, sans
jeu indépendant de mesure statistique. Zéro faux négatif observé ne signifie pas
zéro risque sur un texte inconnu. La revue humaine indépendante demeure
obligatoire même après `controle_reussi` : `revue_humaine_requise=True` et
`publication_autorisee=False` ne sont pas configurables par le modèle.

## Prochain essai réel — propriétaire uniquement

Utiliser la procédure privée déjà documentée dans `PREMIERE_MISSION_METIER_V1.md`,
dans une session distincte sans Codex. Garder les mêmes budgets, retries nuls,
modèle confirmé, jeton saisi sans écho et sans lecture de `.env`. Ne communiquer
aucun secret, en-tête, configuration client complète ou historique privé à Codex.

Pour chaque tentative, conserver dans le stockage privé l'original exact,
`sha256_texte`, `controle.codes`, `constats_editoriaux`, les cinq faits reconnus
et les diagnostics de format. Recalculer SHA256 sur l'original UTF8 sans le
normaliser. Vérifier séparément l'exécution technique et la conformité métier.
Une tournure grammaticale admise peut coexister avec une affirmation refusée.
En particulier, un texte contenant « créations uniques » ou « méticuleusement
préparés » doit rester refusé même si « ne manquera pas » n'est plus bloquant.

Une autre personne relit chaque affirmation face au brief. Ne publier aucun
texte automatiquement ; arrêter après deux tentatives ou sur erreur technique,
sans augmenter le budget ni supprimer manuellement des assertions. Rapporter
seulement des constats expurgés et les codes nécessaires. Aucun essai réel n'est
réalisé ni validé par cette mission ; la précision sur le modèle reste à mesurer.
