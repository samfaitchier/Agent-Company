"""Interactive local portal backed by the unchanged persistent JSON API.

The API enforces identity, roles, CSRF and monotonic expiry. Client memory is
cleared on logout/401/pagehide, including pending-response generation guards.
No listener, TLS, browser certification or external publication is provided.
"""
import threading
from .contrats import ContratInvalide
from .portail_http import ApplicationPortail, _authority

HTML_PORTAIL = '''<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agence — espace client local</title><link rel="stylesheet" href="/portail.css">
<script src="/portail.js" defer></script></head><body>
<a href="#principal">Aller au contenu</a><main id="principal"><h1>Espace client</h1>
<p id="status" role="status" aria-live="polite" tabindex="-1">Connectez-vous pour préparer une commande.</p>
<form id="login"><h2>Connexion</h2>
<label for="id">Identifiant</label><input id="id" autocomplete="username" maxlength="48" required>
<label for="secret">Secret</label><input id="secret" type="password" autocomplete="current-password" minlength="16" maxlength="128" required>
<button>Se connecter</button></form>
<section id="workspace" hidden><button id="logout" type="button">Se déconnecter</button>
<form id="brief"><h2>Nouvelle commande</h2>
<label for="new-id">Identifiant de commande</label><input id="new-id" maxlength="48" required>
<label for="nom">Nom du commerce</label><input id="nom" maxlength="200" required>
<label for="secteur">Secteur</label><input id="secteur" maxlength="200" required>
<label for="objectif">Objectif</label><textarea id="objectif" maxlength="2000" required></textarea>
<label for="pages">Pages : identifiants séparés par des virgules, 1 à 8</label><input id="pages" maxlength="400" required>
<label for="brief-mode">Saisie des faits</label><select id="brief-mode">
<option value="simple">Déclaration simple</option><option value="avance">Faits et sources en JSON</option>
<option value="enrichi">Déclaration enrichie guidée</option></select>
<div id="brief-simple" class="champs-brief"><label for="offre">Offre principale</label>
<textarea id="offre" maxlength="2000" aria-describedby="offre-aide" required></textarea>
<p id="offre-aide">Décrivez une offre que le commerce propose. Votre déclaration sera soumise à validation.</p>
<label for="ambiance">Ambiance (facultatif)</label><input id="ambiance" maxlength="150" aria-describedby="ambiance-aide">
<p id="ambiance-aide">Décrivez l’ambiance du commerce. Cette déclaration est requise pour soumettre des plans factuels.</p>
<label for="adresse">Adresse publique du commerce (facultatif)</label>
<input id="adresse" maxlength="250" aria-describedby="adresse-aide">
<p id="adresse-aide">Indiquez uniquement une adresse destinée à figurer sur la vitrine. Elle sera soumise à validation.</p></div>
<div id="brief-enrichi" class="champs-brief" hidden>
<p>Déclarez les informations destinées à la vitrine. Elles seront soumises à validation.</p>
<p id="enrichi-detail-aide">Pour chaque détail, saisissez une phrase de 15 à 150 caractères terminée par un signe de ponctuation.</p>
<div id="enrichi-offres" class="champs-brief"></div>
<details><summary>Offres supplémentaires</summary><div id="enrichi-offres-supplementaires" class="champs-brief"></div></details>
<template id="enrichi-modele-offre"><fieldset>
<legend></legend><label>Intitulé <input maxlength="150"></label>
<label>Détail 1 (facultatif) <input maxlength="150" aria-describedby="enrichi-detail-aide"></label>
<label>Détail 2 (facultatif) <input maxlength="150" aria-describedby="enrichi-detail-aide"></label>
<label>Détail 3 (facultatif) <input maxlength="150" aria-describedby="enrichi-detail-aide"></label>
</fieldset></template>
<fieldset><legend>Présentation pour l’accueil</legend>
<label for="enrichi-accueil-1">Fait d’accueil 1 (facultatif)</label>
<input id="enrichi-accueil-1" maxlength="150" aria-describedby="enrichi-detail-aide">
<label for="enrichi-accueil-2">Fait d’accueil 2 (facultatif)</label>
<input id="enrichi-accueil-2" maxlength="150" aria-describedby="enrichi-detail-aide">
<label for="enrichi-accueil-3">Fait d’accueil 3 (facultatif)</label>
<input id="enrichi-accueil-3" maxlength="150" aria-describedby="enrichi-detail-aide">
</fieldset>
<label for="enrichi-ambiance">Ambiance</label><input id="enrichi-ambiance" maxlength="150" required>
<label for="enrichi-courriel">Courriel public (facultatif)</label>
<input id="enrichi-courriel" type="email" maxlength="254" aria-describedby="enrichi-courriel-aide">
<p id="enrichi-courriel-aide">Indiquez uniquement une adresse que vous autorisez à afficher sur la vitrine.</p>
<label for="enrichi-profil">Mise en page</label><select id="enrichi-profil">
<option value="">Par défaut</option><option value="grille">Grille</option><option value="editoriale">Éditoriale</option></select>
</div>
<div id="brief-avance" class="champs-brief" hidden>
<label for="faits">Faits déclarés : tableau JSON, 32 maximum</label><textarea id="faits" maxlength="32768" required disabled></textarea>
<label for="sources">Sources déclarées : tableau JSON, 32 maximum</label><textarea id="sources" maxlength="32768" required disabled></textarea>
<label for="exigences">Exigences : tableau JSON, 32 maximum</label><textarea id="exigences" maxlength="32768" required disabled></textarea>
</div>
<button>Ouvrir la commande</button></form>
<section id="mes-commandes" aria-labelledby="mes-commandes-titre" hidden>
<h2 id="mes-commandes-titre">Mes commandes</h2>
<p id="commandes-etat" role="status"></p><ul id="commandes-liste"></ul></section>
<form id="load"><h2>Commande existante</h2>
<label for="load-id">Identifiant</label><input id="load-id" maxlength="48" required>
<label for="load-version">Version connue (facultatif)</label><input id="load-version" inputmode="numeric" maxlength="16" aria-describedby="load-version-aide">
<p id="load-version-aide">Laissez ce champ vide pour charger la version courante.</p>
<button>Charger</button></form>
<section aria-labelledby="dossier-title"><h2 id="dossier-title" tabindex="-1">Dossier courant</h2>
<p id="summary"></p><div aria-live="polite"><p id="progression"></p><p id="etape-flux" hidden></p></div>
<button id="download" type="button" hidden>Télécharger le site (ZIP)</button>
<button id="prepare-site" type="button" hidden>Préparer la vitrine</button>
<form id="saisie-pages" aria-labelledby="saisie-pages-titre" hidden>
<h3 id="saisie-pages-titre">Saisir les contenus des pages</h3>
<p id="saisie-pages-aide" hidden>L’accord sur les faits reste valable. Modifiez au moins un contenu avant de soumettre les pages à une nouvelle revue.</p>
<div id="champs-pages"></div>
<button>Soumettre les pages pour validation</button></form>
<section id="import-plans" aria-labelledby="import-plans-titre" hidden>
<h3 id="import-plans-titre">Soumettre des plans factuels</h3>
<p id="import-plans-aide"></p>
<form id="plans-form" aria-labelledby="import-plans-titre" hidden>
<button id="exporter-contexte" type="button">Télécharger le contexte de rédaction (JSON)</button>
<div id="champs-plans"></div><button>Soumettre les plans pour validation</button></form></section>
<section id="controle-final" aria-labelledby="controle-final-titre" hidden>
<h3 id="controle-final-titre">Contrôle final de la vitrine</h3><div id="controle-final-detail"></div>
<div id="decision-finale" hidden>
<div><input type="checkbox" id="avis-visuel"> <label for="avis-visuel">J’ai examiné visuellement cette version de la vitrine</label></div>
<button id="apercu-zip" type="button">Télécharger la vitrine à contrôler</button>
<button type="button" id="accepter-vitrine" disabled>Accepter la vitrine</button>
<button type="button" id="refuser-vitrine">Refuser la vitrine</button></div>
<button id="livrer-zip" type="button" hidden>Livrer le site (ZIP)</button></section>
<section id="suivi-incidents" aria-labelledby="suivi-incidents-titre" hidden>
<h3 id="suivi-incidents-titre">Suivi des incidents</h3><p>Livraison historique du dossier.</p>
<div id="incidents-detail"></div></section>
<section id="suivi-zip" aria-labelledby="suivi-zip-titre" hidden>
<h3 id="suivi-zip-titre">Incidents de la livraison ZIP</h3>
<button type="button" id="charger-suivi-zip">Actualiser le suivi ZIP</button><div id="incidents-zip-detail"></div>
<form id="signaler-zip" hidden>
<label for="incident-zip-id">Identifiant de l’incident</label><input id="incident-zip-id" required maxlength="48">
<label for="incident-zip-categorie">Catégorie</label><select id="incident-zip-categorie">
<option value="affichage">Affichage</option><option value="contenu">Contenu</option>
<option value="accessibilite">Accessibilité</option><option value="securite">Sécurité</option>
<option value="disponibilite">Disponibilité</option></select>
<label for="incident-zip-resume">Résumé</label><textarea id="incident-zip-resume" required maxlength="2000"></textarea>
<button>Signaler l’incident</button></form>
<form id="resoudre-zip" hidden>
<label for="resolution-zip-id">Incident ouvert</label><select id="resolution-zip-id" required></select>
<label for="resolution-zip-preuve">Empreinte SHA-256 de la preuve</label>
<input id="resolution-zip-preuve" required pattern="[a-f0-9]{64}" maxlength="64">
<button>Déclarer la résolution</button></form></section>
<section id="review" aria-labelledby="review-title" hidden>
<h3 id="review-title"></h3><div id="review-content"></div>
<form id="review-form">
<div id="review-motif" class="champ-motif" hidden>
<label for="motif-contenus">Motif du refus (facultatif, 1000 caractères max)</label>
<textarea id="motif-contenus" maxlength="1000" aria-describedby="motif-aide"></textarea>
<p id="motif-aide">Ce motif sera joint à l'accord de refus des contenus. Il ne figure pas dans le ZIP ni les modèles.</p>
</div>
<button id="review-yes" type="submit" value="oui">Valider</button>
<button id="review-no" type="submit" value="non">Refuser</button>
</form></section>
<details id="revision" hidden><summary id="revision-titre">Modifier l’objectif du brief</summary>
<form id="revision-form">
<label for="revision-objectif">Nouvel objectif</label>
<textarea id="revision-objectif" maxlength="2000" aria-describedby="revision-aide" required></textarea>
<div id="revision-ambiance-zone" class="champs-brief" hidden>
<label for="revision-ambiance">Ambiance</label><input id="revision-ambiance" maxlength="150" disabled>
<label for="revision-offre">Offre principale</label><textarea id="revision-offre" maxlength="2000" required disabled></textarea>
<label for="revision-adresse">Adresse publique du commerce (facultatif)</label>
<input id="revision-adresse" maxlength="250" aria-describedby="revision-adresse-aide" disabled>
<p id="revision-adresse-aide">Indiquez uniquement une adresse publique. Effacer ce champ la retire du brief courant. Les versions précédentes restent dans l’historique.</p>
</div>
<p id="revision-aide">Les faits devront être validés à nouveau et le ZIP précédent sera retiré du dossier courant.</p>
<button>Enregistrer la révision</button>
</form></details>
<pre id="dossier"></pre></section>
<form id="action"><h2>Décision ou action explicite</h2>
<p>Aucune validation humaine n'est automatique. Examinez le dossier et ses empreintes avant une décision.
Les droits sont contrôlés par le serveur ; certaines actions peuvent être refusées.</p>
<label for="action-name">Action</label><select id="action-name">
<option value="charger">Relire</option><option value="valider_faits">Décider des faits</option>
<option value="soumettre_contenus">Soumettre les contenus</option><option value="valider_contenus">Décider des contenus</option>
<option value="produire_site">Produire le site</option><option value="autoriser_livraison_locale">Autoriser la livraison locale historique</option>
<option value="modifier_brief">Modifier le brief</option><option value="livrer_local">Livrer localement le site historique</option>
<option value="signaler_incident">Signaler un incident</option><option value="resoudre_incident">Déclarer sa résolution</option>
</select><label for="action-data">Données de l'action : objet JSON du contrat</label>
<textarea id="action-data" maxlength="32768" required></textarea><button>Exécuter explicitement</button></form>
</section></main><footer><p>Usage local : comptes et commandes persistants, sessions volatiles.
Pas de service public, de TLS ni de certification finale. Aucune publication externe.
Le téléchargement est disponible après validation et livraison locale du site.</p></footer></body></html>'''

CSS_PORTAIL = '''*{box-sizing:border-box}body{margin:1rem auto;max-width:56rem;padding:0 1rem;
font:1rem/1.6 system-ui,sans-serif;color:#18202a;background:#fafbfc}form,section{margin:1.5rem 0}
form{display:grid;grid-template-columns:minmax(0,1fr);gap:.5rem;border:1px solid #bbc5ce;padding:1rem;border-radius:.5rem}
.champs-brief{display:grid;grid-template-columns:minmax(0,1fr);gap:.5rem}.champs-brief p{margin:0}
#brief-enrichi fieldset,#brief-enrichi fieldset label{display:grid;gap:.5rem;min-inline-size:0}
input,textarea,select,button{font:inherit;max-width:100%;padding:.65rem}textarea{min-height:6rem}
button{background:#173e67;color:white;border:0;border-radius:.25rem;cursor:pointer}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf1f5;padding:1rem}
#review-content{overflow-wrap:anywhere}#review-content p{white-space:pre-wrap}
#commandes-liste button{overflow-wrap:anywhere}#commandes-liste li+li{margin-top:.5rem}
#controle-final-detail{overflow-wrap:anywhere}
#incidents-detail,#incidents-zip-detail{overflow-wrap:anywhere}
#incidents-detail p,#incidents-zip-detail p{white-space:pre-wrap}
#champs-pages fieldset{display:grid;gap:.5rem;min-inline-size:0;margin:0 0 1rem}
#champs-pages label{display:grid;gap:.25rem;min-width:0}
#champs-pages .adresse-page{display:block;overflow-wrap:anywhere}
#champs-pages .blocs-page,#champs-pages .bloc-page{display:grid;gap:.5rem;min-width:0}
#champs-pages .bloc-page{border:1px solid #bbc5ce;padding:.5rem}
#champs-pages legend{overflow-wrap:anywhere}
#champs-plans label{display:grid;gap:.25rem;overflow-wrap:anywhere}
:focus-visible{outline:3px solid #a34d00;outline-offset:3px}[hidden]{display:none!important}
@media(min-width:48rem){form{padding:1.5rem}body{padding:0 2rem}}'''

JS_PORTAIL = r'''(() => {
"use strict";
const $ = id => document.getElementById(id);
const allowed = new Set(["charger","valider_faits","soumettre_contenus","valider_contenus",
  "produire_site","autoriser_livraison_locale","modifier_brief","livrer_local","signaler_incident","resoudre_incident"]);
const etapesDossier = new Map([
  ["faits_a_valider", "Les faits de la commande sont à valider."],
  ["faits_valides", "Les faits sont validés. Les contenus restent à soumettre."],
  ["faits_refuses", "Les faits ont été refusés."],
  ["contenus_a_valider", "Les contenus de la vitrine sont à valider."],
  ["contenus_valides", "Les contenus sont validés."],
  ["contenus_refuses", "Les contenus ont été refusés."],
  ["site_controle", "Le site a passé le contrôle de conformité."],
  ["site_refuse", "Le site n’a pas passé le contrôle de conformité."],
  ["livrable_local", "La livraison locale du site est autorisée."],
  ["livre_local", "Le dossier enregistre une livraison locale."]
]);
const etapesFlux = new Map([
  ["a_controler", "La vitrine est prête pour le contrôle final."],
  ["pret_a_livrer", "Le contrôle final est validé. Le site est prêt à être livré."],
  ["refuse", "La vitrine a été refusée au contrôle final."],
  ["livre_local", "Le site a été livré localement."]
]);
let session = null, csrf = null, current = null, generation = 0, busy = false;
let compteEquipe = false;
const status = message => { $("status").textContent = message; };
function afficherEtapeFlux(message = "") {
  const etape = $("etape-flux");
  etape.textContent = message;
  etape.hidden = !message;
}
function clear() {
  generation += 1; session = null; csrf = null; current = null; busy = false;
  compteEquipe = false;
  document.querySelectorAll("input, textarea").forEach(el => { el.value = ""; });
  $("summary").textContent = ""; $("progression").textContent = ""; $("dossier").textContent = "";
  afficherEtapeFlux();
  $("download").hidden = true;
  $("prepare-site").hidden = true;
  afficherSaisiePages();
  afficherImportPlans();
  afficherControleFinal();
  afficherIncidents();
  reinitialiserSuiviZip();
  $("review").hidden = true; $("review-content").replaceChildren();
  $("revision").hidden = true; $("revision").open = false;
  $("revision-objectif").setCustomValidity("");
  afficherRevisionAmbiance();
  $("mes-commandes").hidden = true;
  $("commandes-etat").textContent = "";
  $("commandes-liste").replaceChildren();
  $("workspace").hidden = true; $("login").hidden = false;
  $("enrichi-profil").value = "";
  $("brief-mode").value = "simple"; modeBrief();
  status("Session locale fermée.");
}
function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }
function identifier(value) { if (!/^[a-z][a-z0-9_-]{0,47}$/.test(value)) throw Error(); return value; }
function version(value) {
  if (!/^[1-9][0-9]{0,15}$/.test(value)) throw Error();
  const number = Number(value); if (!Number.isSafeInteger(number)) throw Error(); return number;
}
function editor(id, array) {
  const text = $(id).value; if (text.length > 32768) throw Error();
  const value = JSON.parse(text);
  if (array ? !Array.isArray(value) || value.length > 32 : !object(value)) throw Error();
  return value;
}
function modeBrief() {
  const choix = $("brief-mode");
  const cryptoDisponible = Boolean(globalThis.crypto?.subtle);
  for (const option of choix.options) option.disabled = !cryptoDisponible && option.value !== "avance";
  if (!cryptoDisponible) choix.value = "avance";
  for (const mode of ["simple", "enrichi", "avance"]) {
    const zone = $("brief-" + mode);
    zone.hidden = choix.value !== mode;
    for (const element of zone.querySelectorAll("input, textarea, select")) {
      element.disabled = zone.hidden;
      if (zone.hidden) element.setCustomValidity("");
    }
  }
}
const numerosOffres = [1, 2, 3, 4, 5];
const numerosDetails = [1, 2, 3];
function preparerOffresEnrichies() {
  for (const numero of numerosOffres) {
    const bloc = $("enrichi-modele-offre").content.cloneNode(true);
    bloc.querySelector("legend").textContent = numero === 1 ? "Offre principale" : `Offre ${numero} (facultative)`;
    const [intitule, ...details] = bloc.querySelectorAll("input");
    intitule.id = `enrichi-offre-${numero}`;
    intitule.required = numero === 1;
    for (const indice of numerosDetails) details[indice - 1].id = `enrichi-detail-${numero}-${indice}`;
    $(numero <= 2 ? "enrichi-offres" : "enrichi-offres-supplementaires").append(bloc);
  }
}
function faitsEnrichis() {
  const faits = [];
  function ajouter(id, cle, valeur) {
    if (valeur) faits.push({id, cle, valeur, source_id:"declaration-" + id});
  }
  const normaliser = valeur => valeur.toLowerCase().replace(/[.!?]+$/, "").trim().replace(/\s+/g, " ");
  const titres = new Set();
  const details = [];
  function refuser(champ, message) {
    const panneau = champ.closest("details");
    if (panneau) panneau.open = true;
    champ.setCustomValidity(message);
    champ.reportValidity();
    return null;
  }
  for (const champ of $("brief-enrichi").querySelectorAll("input")) champ.setCustomValidity("");
  for (const numero of numerosOffres) {
    const champ = $(`enrichi-offre-${numero}`);
    const intitule = champ.value.trim();
    const id = `offre-${numero}`;
    const champsDetails = numerosDetails.map(indice => $(`enrichi-detail-${numero}-${indice}`));
    if (!intitule) {
      if (numero === 1 || champsDetails.some(detail => detail.value.trim())) {
        return refuser(champ, "Indiquez l’intitulé de cette offre.");
      }
      continue;
    }
    if (titres.has(normaliser(intitule))) return refuser(champ, "Donnez un intitulé différent à chaque offre.");
    titres.add(normaliser(intitule));
    ajouter(id, "offre", intitule);
    champsDetails.forEach((detail, indice) => details.push([detail, `${id}-detail-${indice + 1}`, `detail_offre:${id}`]));
  }
  for (const indice of numerosDetails) details.push([$(`enrichi-accueil-${indice}`), `accueil-detail-${indice}`, "detail_accueil"]);
  const dejaVus = new Set(titres);
  for (const [champ, id, cle] of details) {
    const valeur = champ.value.trim();
    if (!valeur) continue;
    if (valeur.length < 15 || valeur.length > 150 || !/[.!?]$/.test(valeur)) {
      return refuser(champ, "Saisissez une phrase de 15 à 150 caractères terminée par un point, un point d’exclamation ou un point d’interrogation.");
    }
    if (dejaVus.has(normaliser(valeur))) return refuser(champ, "Saisissez un détail distinct des autres faits et intitulés.");
    dejaVus.add(normaliser(valeur));
    ajouter(id, cle, valeur);
  }
  const ambiance = $("enrichi-ambiance");
  if (!ambiance.value.trim()) return refuser(ambiance, "Décrivez l’ambiance du commerce.");
  ajouter("ambiance", "ambiance", ambiance.value.trim());
  const champCourriel = $("enrichi-courriel");
  const courriel = champCourriel.value.trim();
  if (courriel && !/^[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/.test(courriel)) {
    return refuser(champCourriel, "Saisissez une adresse publique valide, avec le domaine complet.");
  }
  ajouter("courriel-contact", "courriel_contact", courriel);
  return faits;
}
async function declaration(faitsGuides) {
  if ($("brief-mode").value === "avance") {
    return {faits:editor("faits",true), sources:editor("sources",true), exigences:editor("exigences",true)};
  }
  if ($("brief-mode").value === "enrichi") {
    const profil = $("enrichi-profil").value;
    if (profil && !["grille", "editoriale"].includes(profil)) throw Error();
    const sources = await Promise.all(faitsGuides.map(fait => sourceDeclaration(fait.source_id, fait.valeur)));
    return {faits:faitsGuides, sources, exigences:profil ? ["mise-en-page:" + profil] : []};
  }
  const offre = $("offre").value.trim();
  const ambiance = $("ambiance").value.trim();
  const adresse = $("adresse").value.trim();
  if (!offre || offre.length > 2000 || ambiance.length > 150 || adresse.length > 250
      || !globalThis.crypto?.subtle) throw Error();
  const faits = [{id:"offre-principale", cle:"offre", valeur:offre, source_id:"declaration-client"}];
  if (ambiance) faits.push({id:"ambiance", cle:"ambiance", valeur:ambiance, source_id:"declaration-ambiance"});
  if (adresse) faits.push({id:"adresse", cle:"adresse", valeur:adresse, source_id:"declaration-adresse"});
  const sources = await Promise.all(faits.map(fait => sourceDeclaration(fait.source_id, fait.valeur)));
  return {faits, sources, exigences:[]};
}
async function sourceDeclaration(id, texte) {
  const empreinte = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texte));
  const sha256 = Array.from(new Uint8Array(empreinte), octet => octet.toString(16).padStart(2, "0")).join("");
  return {id, reference:"Déclaration du client dans le portail", sha256};
}
async function afficherRevisionAmbiance(brief, epoch) {
  const champ = $("revision-ambiance");
  const champOffre = $("revision-offre");
  const champAdresse = $("revision-adresse");
  $("revision-ambiance-zone").hidden = true;
  $("revision-titre").textContent = "Modifier l’objectif du brief";
  champ.disabled = true; champ.required = false; champ.value = "";
  champ.setCustomValidity("");
  champOffre.disabled = true;
  champOffre.value = "";
  champOffre.setCustomValidity("");
  champAdresse.disabled = true;
  champAdresse.value = "";
  champAdresse.setCustomValidity("");
  const offre = brief?.faits?.find(fait => fait.id === "offre-principale" && fait.cle === "offre"
    && fait.source_id === "declaration-client");
  const ambiance = brief?.faits?.find(fait => fait.id === "ambiance" && fait.cle === "ambiance"
    && fait.source_id === "declaration-ambiance");
  const adresse = brief?.faits?.find(fait => fait.id === "adresse" && fait.cle === "adresse"
    && fait.source_id === "declaration-adresse");
  const nombre = 1 + Number(Boolean(ambiance)) + Number(Boolean(adresse));
  if (!globalThis.crypto?.subtle || !offre || offre.valeur.length > 2000
      || offre.valeur.includes("\r") || brief.faits.length !== nombre
      || brief.sources.length !== nombre || brief.exigences.length) return;
  if (ambiance && (ambiance.valeur.length > 150 || /[\r\n]/.test(ambiance.valeur))) return;
  if (adresse && (adresse.valeur.length > 250 || /[\r\n]/.test(adresse.valeur))) return;
  try {
    for (const fait of brief.faits) {
      if (fait.valeur.trim() !== fait.valeur) return;
      const source = brief.sources.find(element => element.id === fait.source_id);
      const attendue = await sourceDeclaration(fait.source_id, fait.valeur);
      if (!source || source.reference !== attendue.reference || source.sha256 !== attendue.sha256) return;
    }
  } catch { return; }
  if (epoch !== generation) return;
  $("revision-ambiance-zone").hidden = false;
  $("revision-titre").textContent = "Modifier le brief";
  champ.disabled = false;
  champ.required = Boolean(ambiance);
  champ.value = ambiance?.valeur ?? "";
  champOffre.value = offre.valeur;
  champOffre.disabled = false;
  champAdresse.value = adresse?.valeur ?? "";
  champAdresse.disabled = false;
  current.ambiance = champ.value;
  current.adresse = champAdresse.value;
}
async function postResponse(path, payload, epoch, auth = true) {
  if (epoch !== generation) throw Error();
  const headers = {"Content-Type":"application/json"};
  if (auth) {
    if (!session || !csrf) throw Error();
    headers.Authorization = "Bearer " + session; headers["X-CSRF-Token"] = csrf;
  }
  const body = JSON.stringify(payload);
  if (new TextEncoder().encode(body).length > 65536) throw Error();
  const response = await fetch(path, {method: "POST", credentials: "omit", headers, body});
  if (epoch !== generation) throw Error();
  if (response.status === 401) { clear(); throw Error(); }
  if (!response.ok) throw Error();
  return response;
}
async function post(path, payload, epoch, auth = true) {
  const response = await postResponse(path, payload, epoch, auth);
  const text = await response.text();
  if (epoch !== generation || text.length > 4194304) throw Error();
  return JSON.parse(text);
}
async function livrerAvecReprise(payload, epoch) {
  for (const delai of [1000, 3000]) {
    try {
      return await post("/api/flux", payload, epoch);
    } catch (error) {
      if (!(error instanceof TypeError) || epoch !== generation) throw error;
      await new Promise(resolve => setTimeout(resolve, delai));
    }
  }
  return post("/api/flux", payload, epoch);
}
function ajouterTexte(conteneur, balise, texte) {
  const element = document.createElement(balise);
  element.textContent = texte;
  conteneur.append(element);
  return element;
}
function afficherControleFinal(flux) {
  const panneau = $("controle-final"), detail = $("controle-final-detail");
  panneau.hidden = true;
  $("livrer-zip").hidden = true;
  $("decision-finale").hidden = true;
  $("avis-visuel").checked = false;
  $("accepter-vitrine").disabled = true;
  if (current) {
    delete current.livraison;
    delete current.decisionFinale;
  }
  detail.replaceChildren();
  if (!flux || !Object.hasOwn(flux, "controle_final")) return;
  const accord = flux.controle_final;
  const decision = accord === null ? "Décision en attente."
    : accord.acceptee ? "Vitrine acceptée pour la livraison locale." : "Vitrine refusée.";
  ajouterTexte(detail, "p", decision);
  if (accord !== null) {
    ajouterTexte(detail, "p", `Décision enregistrée par ${accord.auteur}.`);
    ajouterTexte(detail, "p", accord.avis_visuel ? "Avis visuel confirmé." : "Avis visuel non confirmé.");
  }
  ajouterTexte(detail, "p", `Version du dossier ${flux.version_dossier}. Fichiers du site : ${flux.nb_fichiers}.`);
  ajouterTexte(detail, "p", `Empreinte SHA-256 du manifeste du site : ${flux.paquet_sha256}`);
  if (flux.etat === "a_controler" && accord === null
      && Number.isSafeInteger(flux.version_flux) && flux.version_flux > 0
      && /^[a-f0-9]{64}$/.test(flux.paquet_sha256)) {
    ajouterTexte(detail, "h4", "Droits déclarés des médias");
    if (!Array.isArray(flux.medias_a_controler)) {
      ajouterTexte(detail, "p", "Droits déclarés indisponibles. Rechargez le dossier.");
    } else if (flux.medias_a_controler.length === 0) {
      ajouterTexte(detail, "p", "Aucun média configuré dans le site.");
    } else {
      ajouterTexte(detail, "p", "Vérification externe des droits à effectuer séparément.");
      const liste = document.createElement("ul");
      for (const media of flux.medias_a_controler) {
        const item = ajouterTexte(liste, "li", `${media.media_id} — page ${media.page_id}`);
        ajouterTexte(item, "p", `Titulaire ${media.droits.titulaire} · Licence ${media.droits.licence} · Source ${media.droits.source}`);
      }
      detail.append(liste);
    }
    if (Array.isArray(flux.medias_a_controler)) {
      current.decisionFinale = flux;
      $("decision-finale").hidden = false;
    }
  }
  if (flux.etat === "pret_a_livrer" && accord?.acceptee === true
      && Number.isSafeInteger(flux.version_flux) && flux.version_flux > 0
      && /^[a-f0-9]{64}$/.test(flux.flux_sha256)) {
    current.livraison = flux;
    $("livrer-zip").hidden = false;
  }
  panneau.hidden = false;
}
function afficherIncidents(dossier) {
  const zone = $("suivi-incidents"), detail = $("incidents-detail");
  zone.hidden = true;
  detail.replaceChildren();
  if (dossier?.etat !== "livre_local") return;
  rendreIncidents(detail, dossier.pieces.incidents ?? []);
  zone.hidden = false;
}
function rendreIncidents(detail, incidents) {
  detail.replaceChildren();
  if (!incidents.length) ajouterTexte(detail, "p", "Aucun incident signalé dans ce dossier.");
  else {
    const categories = {contenu:"Contenu", affichage:"Affichage", accessibilite:"Accessibilité",
                        securite:"Sécurité", disponibilite:"Disponibilité"};
    const liste = ajouterTexte(detail, "ul", "");
    for (const incident of incidents) {
      const item = ajouterTexte(liste, "li", "");
      const resolu = incident.statut === "resolution_declaree";
      ajouterTexte(item, "h4", `${categories[incident.categorie]} · ${incident.id}`);
      ajouterTexte(item, "p", incident.resume);
      ajouterTexte(item, "p", resolu ? "Résolution déclarée." : "Incident ouvert.");
      if (resolu) ajouterTexte(item, "p", `Empreinte de la preuve : ${incident.preuve_resolution}`);
    }
  }
}
function reinitialiserSuiviZip() {
  $("suivi-zip").hidden = true;
  $("incidents-zip-detail").replaceChildren();
  $("signaler-zip").reset(); $("signaler-zip").hidden = true;
  $("resoudre-zip").reset(); $("resoudre-zip").hidden = true;
  $("resolution-zip-id").replaceChildren();
}
function afficherSuiviZip(suivi) {
  if (!Number.isSafeInteger(suivi.revision) || suivi.revision < 0 || !Array.isArray(suivi.incidents)) throw Error();
  current.revisionIncidents = suivi.revision;
  rendreIncidents($("incidents-zip-detail"), suivi.incidents);
  $("signaler-zip").hidden = !compteEquipe;
  const choix = $("resolution-zip-id");
  const selection = choix.value;
  choix.replaceChildren();
  for (const incident of suivi.incidents.filter(incident => incident.statut === "ouvert")) {
    ajouterTexte(choix, "option", incident.id).value = incident.id;
  }
  if (Array.from(choix.options).some(option => option.value === selection)) choix.value = selection;
  else $("resolution-zip-preuve").value = "";
  $("resoudre-zip").hidden = !compteEquipe || !choix.options.length;
}
async function afficherCommandes(epoch) {
  const zone = $("mes-commandes"), liste = $("commandes-liste"), etat = $("commandes-etat");
  try {
    const {commandes} = await post("/api/commandes", {}, epoch);
    if (epoch !== generation) return;
    compteEquipe = commandes === null;
    if (compteEquipe) return;
    if (!Array.isArray(commandes) || commandes.length > 128) throw Error();
    commandes.forEach(identifier);
    liste.replaceChildren();
    for (const id of commandes) {
      const bouton = ajouterTexte(ajouterTexte(liste, "li", ""), "button", `Charger ${id}`);
      bouton.type = "button";
      bouton.addEventListener("click", () => {
        if (busy) return;
        $("load-id").value = id;
        $("load-version").value = "";
        $("load").requestSubmit();
      });
    }
    zone.hidden = false;
    etat.textContent = commandes.length ? "" : "Aucune commande associée à votre compte.";
  } catch {
    if (epoch !== generation) return;
    zone.hidden = false;
    etat.textContent = "La liste des commandes est indisponible.";
  }
}
function afficherExamen(value) {
  const zone = $("review-content");
  $("review").hidden = true;
  zone.replaceChildren();
  const motifZone = $("review-motif");
  const motifChamp = $("motif-contenus");
  motifZone.hidden = true;
  motifChamp.value = "";
  const dossier = value.dossier;
  let sujet;
  if (value.etat === "faits_a_valider" && Array.isArray(dossier.registre?.faits)) {
    sujet = "faits";
    current.examen = {action:"valider_faits", cle:"registre_sha256", sha:dossier.registre.registre_sha256};
    const liste = ajouterTexte(zone, "ul", "");
    const sources = new Map(dossier.brief.sources.map(source => [source.id, source.reference]));
    for (const fait of dossier.registre.faits) {
      const provenance = sources.get(fait.source_id);
      ajouterTexte(liste, "li", `${fait.cle} : ${fait.valeur}${provenance ? ` — ${provenance}` : ""}`);
    }
  } else if (value.etat === "contenus_a_valider" && Array.isArray(dossier.pieces?.pages)) {
    sujet = "contenus";
    current.examen = {action:"valider_contenus", cle:"pages_sha256", sha:dossier.pieces.pages_sha256};
    const titres = new Map(dossier.pieces.pages.map(page => [page.id, page.titre]));
    for (const page of dossier.pieces.pages) {
      ajouterTexte(zone, "h4", page.titre);
      for (const bloc of page.blocs) {
        ajouterTexte(zone, "h5", bloc.titre);
        ajouterTexte(zone, "p", bloc.texte);
      }
      if (page.appel_action) {
        ajouterTexte(zone, "h5", "Appel à l’action");
        ajouterTexte(zone, "p", page.appel_action.texte);
        const {cible, courriel} = page.appel_action;
        const destination = courriel ?? `${titres.get(cible) ?? cible} (${cible})`;
        ajouterTexte(zone, "p", `Destination : ${destination}`);
      }
    }
    motifZone.hidden = false;
  } else return;
  if (!/^[0-9a-f]{64}$/.test(current.examen.sha)) { current.examen = null; return; }
  $("review-title").textContent = sujet === "faits" ? "Faits à examiner" : "Contenus à examiner";
  $("review-yes").textContent = `Valider les ${sujet}`;
  $("review-no").textContent = `Refuser les ${sujet}`;
  $("review").hidden = false;
}
function afficherSaisiePages(brief, pagesRefusees, accordRefus) {
  const form = $("saisie-pages"), champs = $("champs-pages");
  form.hidden = true;
  champs.replaceChildren();
  if (!Array.isArray(brief?.pages) || !brief.pages.length || brief.pages.length > 8) return;
  const corriger = Array.isArray(pagesRefusees);
  $("saisie-pages-titre").textContent = corriger ? "Corriger les contenus refusés" : "Saisir les contenus des pages";
  $("saisie-pages-aide").hidden = !corriger;
  if (corriger && accordRefus?.motif) {
    const motifDiv = ajouterTexte(champs, "div", "");
    motifDiv.className = "motif-refus";
    ajouterTexte(motifDiv, "h4", "Motif du refus précédent");
    ajouterTexte(motifDiv, "p", accordRefus.motif);
  }
  const anciennes = new Map((pagesRefusees ?? []).map(page => [page.id, page]));
  current.pages = brief.pages.map(id => {
    const groupe = ajouterTexte(champs, "fieldset", "");
    ajouterTexte(groupe, "legend", `Page ${id}`);
    const ancien = anciennes.get(id);
    const champTexte = (zone, nom, balise, maximum, valeur = "") => {
      const label = ajouterTexte(zone, "label", nom);
      const champ = ajouterTexte(label, balise, "");
      champ.required = true;
      champ.maxLength = maximum;
      champ.value = valeur;
      champ.addEventListener("input", () => champ.setCustomValidity(""));
      return champ;
    };
    const baliseTitre = corriger ? "textarea" : "input";
    const titre = champTexte(groupe, "Titre de la page", baliseTitre, 200, ancien?.titre);
    const liste = ajouterTexte(groupe, "div", "");
    liste.className = "blocs-page";
    const blocs = [];
    let inclureAdresse;
    const ajouter = ajouterTexte(groupe, "button", "Ajouter un bloc");
    ajouter.type = "button";
    ajouter.setAttribute("aria-label", `Ajouter un bloc à la page ${id}`);
    const mettreAJour = () => {
      ajouter.disabled = blocs.length + Number(Boolean(inclureAdresse?.checked)) >= 16;
      if (inclureAdresse) inclureAdresse.disabled = blocs.length >= 16;
      blocs.forEach((bloc, index) => {
        const numero = index + 1;
        const suffixe = corriger || numero > 1 ? ` ${numero}` : "";
        bloc.titre.parentElement.firstChild.textContent = "Titre du bloc" + suffixe;
        bloc.texte.parentElement.firstChild.textContent = "Texte du bloc" + suffixe;
        bloc.retirer.disabled = blocs.length === 1;
        bloc.retirer.textContent = `Retirer le bloc ${numero}`;
        bloc.retirer.setAttribute("aria-label", `${bloc.retirer.textContent} de la page ${id}`);
      });
    };
    const ajouterBloc = (valeurs = {}) => {
      const zone = ajouterTexte(liste, "div", "");
      zone.className = "bloc-page";
      const titre = champTexte(zone, "Titre du bloc", baliseTitre, 200, valeurs.titre);
      const texte = champTexte(zone, "Texte du bloc", "textarea", 10000, valeurs.texte);
      const retirer = ajouterTexte(zone, "button", "");
      retirer.type = "button";
      const bloc = {titre, texte, retirer};
      blocs.push(bloc);
      retirer.addEventListener("click", () => {
        if (busy || blocs.length <= 1) return;
        const index = blocs.indexOf(bloc);
        blocs.splice(index, 1);
        zone.remove();
        mettreAJour();
        blocs[Math.min(index, blocs.length - 1)].titre.focus();
      });
      return titre;
    };
    for (const bloc of ancien?.blocs ?? [{}]) ajouterBloc(bloc);
    let appelAction;
    if (ancien?.appel_action) {
      const {texte, cible} = ancien.appel_action;
      const champ = champTexte(groupe, "Appel à l’action", "input", 140, texte);
      ajouterTexte(groupe, "p", `Destination : page ${cible}`);
      appelAction = {...ancien.appel_action, champ};
    }
    if (!corriger && compteEquipe && current.adresse) {
      const label = ajouterTexte(groupe, "label", "");
      label.className = "adresse-page";
      inclureAdresse = ajouterTexte(label, "input", "");
      inclureAdresse.type = "checkbox";
      label.append(` Ajouter l’adresse publique validée sur cette page : ${current.adresse}`);
      inclureAdresse.addEventListener("change", mettreAJour);
    }
    ajouter.addEventListener("click", () => {
      if (busy || ajouter.disabled) return;
      const titre = ajouterBloc();
      mettreAJour();
      titre.focus();
    });
    mettreAJour();
    return {id, titre, blocs, inclureAdresse, appelAction};
  });
  form.hidden = false;
}
function afficherImportPlans(brief) {
  const zone = $("import-plans"), form = $("plans-form"), champs = $("champs-plans");
  zone.hidden = true; form.hidden = true; champs.replaceChildren();
  $("import-plans-aide").textContent = "";
  if (!compteEquipe || !current?.empreinte || !Array.isArray(brief?.pages) || !Array.isArray(brief?.faits)) return;
  const offres = brief.faits.filter(fait => fait.cle === "offre");
  const ambiances = brief.faits.filter(fait => fait.cle === "ambiance");
  zone.hidden = false;
  if (offres.length < 1 || offres.length > 5 || ambiances.length !== 1) {
    $("import-plans-aide").textContent = "Le brief doit déclarer une à cinq offres et une seule ambiance.";
    return;
  }
  $("import-plans-aide").textContent = "Collez un plan JSON du rédacteur pour chaque page. Le nom, le secteur, les offres distinctes et l’ambiance doivent tenir sur une ligne de 150 caractères au maximum chacun.";
  const aNumerique = /\p{Number}/u;
  const valeurs = [
    brief.commerce?.nom,
    brief.commerce?.secteur,
    ...offres.map(o => o.valeur),
    ambiances[0]?.valeur
  ].filter(v => typeof v === "string");
  if (valeurs.some(v => aNumerique.test(v))) {
    $("import-plans-aide").textContent += " Attention : la vérification actuelle refuse les chiffres, y compris lorsque le brief les déclare.";
  }
  current.plans = brief.pages.map(page_id => {
    const label = ajouterTexte(champs, "label", `Plan de la page ${page_id}`);
    const champ = ajouterTexte(label, "textarea", "");
    champ.maxLength = 20000; champ.required = true;
    return {page_id, champ};
  });
  form.hidden = false;
}
async function show(value, epoch) {
  if (epoch !== generation || !object(value) || !identifier(value.commande_id) || !Number.isSafeInteger(value.version)
      || value.version < 1 || typeof value.etat !== "string" || !object(value.dossier)) throw Error();
  current = {id:value.commande_id, version:value.version};
  reinitialiserSuiviZip();
  if (typeof value.dossier_sha256 === "string" && /^[a-f0-9]{64}$/.test(value.dossier_sha256)) {
    current.empreinte = value.dossier_sha256;
  }
  const brief = value.dossier.brief;
  if (object(brief) && brief.commande_id === current.id && typeof brief.objectif === "string") current.brief = brief;
  $("revision").open = false; $("revision").hidden = !current.brief;
  $("revision-objectif").value = current.brief?.objectif ?? "";
  $("revision-objectif").setCustomValidity("");
  await afficherRevisionAmbiance(current.brief, epoch);
  if (epoch !== generation) return;
  $("summary").textContent = "Commande " + current.id + " — version " + current.version;
  $("progression").textContent = etapesDossier.get(value.etat) ?? "L’étape du dossier est indisponible.";
  afficherEtapeFlux();
  $("dossier").textContent = JSON.stringify(value.dossier, null, 2);
  afficherExamen(value);
  const accordRefus = value.etat === "contenus_refuses" ? value.dossier.accords?.contenus : null;
  afficherSaisiePages(["faits_valides", "contenus_refuses"].includes(value.etat) ? current.brief : null,
    value.etat === "contenus_refuses" ? value.dossier.pieces.pages : undefined,
    accordRefus);
  afficherIncidents(value.dossier);
  afficherImportPlans(["faits_valides", "contenus_refuses"].includes(value.etat) ? current.brief : null);
  $("download").hidden = true;
  $("prepare-site").hidden = true;
  afficherControleFinal();
  $("load-id").value = current.id; $("load-version").value = String(current.version);
  if (!["contenus_valides", "site_controle", "livrable_local", "livre_local"].includes(value.etat)) return;
  try {
    const flux = await post("/api/flux", {action: "charger", commande_id: current.id,
      version_dossier: current.version, version_flux: null,
      donnees: {inclure_preparation:true, inclure_controle:true, inclure_suivi:true}}, epoch);
    if (epoch !== generation) return;
    afficherControleFinal(flux);
    let etape = etapesFlux.get(flux.etat) ?? "";
    if (["specifique", "standard"].includes(flux.mode_preparation)) {
      current.modePreparation = flux.mode_preparation;
      $("prepare-site").textContent = flux.mode_preparation === "standard"
        ? "Préparer une vitrine standard" : "Préparer avec la configuration du dossier";
      $("prepare-site").hidden = false;
      etape = "La vitrine est à préparer pour le parcours de livraison actuel.";
      if (flux.formulaire_contact === true) {
        etape += " Un formulaire de contact est prévu dans le ZIP. La réception des messages dépend de la configuration du serveur.";
      } else if (flux.formulaire_contact === false) {
        etape += " Le ZIP ne contiendra pas de formulaire de contact.";
      }
    }
    if (epoch === generation && flux.archive_disponible === true && Number.isSafeInteger(flux.version_flux)) {
      current.versionFlux = flux.version_flux;
      $("download").hidden = false;
      $("suivi-zip").hidden = flux.suivi_zip_disponible !== true;
      etape = "Le site est livré. Le ZIP est disponible.";
    }
    afficherEtapeFlux(etape);
  } catch {
    if (epoch === generation) afficherEtapeFlux("L’état du parcours de livraison final est indisponible.");
  }
}
async function run(task, success = "Opération locale réussie.",
                   failure = "Opération refusée ou indisponible. Vérifiez le contrat et la version du dossier.") {
  if (busy) return;
  const epoch = generation; busy = true;
  try { await task(epoch); if (epoch === generation) status(success); }
  catch { if (epoch === generation) status(failure); }
  finally { if (epoch === generation) busy = false; }
}
$("login").addEventListener("submit", event => {
  event.preventDefault(); const id = $("id").value, secret = $("secret").value; $("secret").value = "";
  return run(async epoch => {
    const data = await post("/api/connexion", {id, secret}, epoch, false);
    if (!object(data) || !/^[A-Za-z0-9_-]{43}$/.test(data.session) || !/^[A-Za-z0-9_-]{43}$/.test(data.csrf)) throw Error();
    session = data.session; csrf = data.csrf; // Server monotonic expire_a is NOT a wall clock timestamp.
    $("login").hidden = true; $("workspace").hidden = false;
    $("faits").value = "[]"; $("sources").value = "[]"; $("exigences").value = "[]"; $("action-data").value = "{}";
    $("new-id").focus();
    await afficherCommandes(epoch);
  });
});
$("logout").addEventListener("click", () => {
  const captured = {session, csrf}; clear(); $("id").focus();
  // Local state and personal DOM are cleared BEFORE awaiting this best-effort revocation.
  if (captured.session) fetch("/api/deconnexion", {method: "POST", credentials: "omit",
    headers: {"Content-Type":"application/json", Authorization:"Bearer " + captured.session,
      "X-CSRF-Token":captured.csrf}, body:"{}"}).catch(() => {});
});
$("brief-mode").addEventListener("change", modeBrief);
$("offre").addEventListener("input", () => $("offre").setCustomValidity(""));
preparerOffresEnrichies();
$("brief-enrichi").addEventListener("input", event => {
  if (event.target instanceof HTMLInputElement) {
    for (const champ of $("brief-enrichi").querySelectorAll("input")) champ.setCustomValidity("");
  }
});
modeBrief();
$("brief").addEventListener("submit", event => {
  event.preventDefault();
  if ($("brief-mode").value === "simple" && !$("offre").value.trim()) {
    $("offre").setCustomValidity("Décrivez l’offre principale du commerce.");
    $("offre").reportValidity();
    return;
  }
  const faitsGuides = $("brief-mode").value === "enrichi" ? faitsEnrichis() : undefined;
  if (faitsGuides === null) return;
  return run(async epoch => {
    const id = identifier($("new-id").value);
    const pages = $("pages").value.split(",").map(value => identifier(value.trim()));
    if (pages.length < 1 || pages.length > 8 || new Set(pages).size !== pages.length) throw Error();
    const commande = {commande_id:id,commerce:{nom:$("nom").value,secteur:$("secteur").value},
      objectif:$("objectif").value,pages, ...await declaration(faitsGuides)};
    await show(await post("/api/executer", {action:"ouvrir",commande_id:id,version_attendue:0,donnees:commande}, epoch), epoch);
    if (epoch === generation) await afficherCommandes(epoch);
  });
});
$("load").addEventListener("submit", event => {
  event.preventDefault(); return run(async epoch => {
    const versionConnue = $("load-version").value;
    await show(await post("/api/executer", {action:"charger",commande_id:identifier($("load-id").value),
      version_attendue:versionConnue === "" ? null : version(versionConnue),donnees:{}}, epoch), epoch);
    if (epoch === generation) $("dossier-title").focus();
  });
});
$("action").addEventListener("submit", event => {
  event.preventDefault(); return run(async epoch => {
    const action = $("action-name").value;
    if (!current || !allowed.has(action)) throw Error();
    await show(await post("/api/executer", {action,commande_id:current.id,version_attendue:current.version,
      donnees:editor("action-data",false)}, epoch), epoch);
  });
});
$("revision-objectif").addEventListener("input", event => event.target.setCustomValidity(""));
$("revision-offre").addEventListener("input", event => {
  event.target.setCustomValidity("");
  $("revision-objectif").setCustomValidity("");
});
$("revision-ambiance").addEventListener("input", event => {
  event.target.setCustomValidity("");
  $("revision-objectif").setCustomValidity("");
});
$("revision-adresse").addEventListener("input", event => {
  event.target.setCustomValidity("");
  $("revision-objectif").setCustomValidity("");
});
$("saisie-pages").addEventListener("submit", event => {
  event.preventDefault();
  if (!current?.pages || busy) return;
  for (const {titre, blocs, appelAction} of current.pages) {
    const champs = [titre, ...blocs.flatMap(bloc => [bloc.titre, bloc.texte])];
    if (appelAction) champs.push(appelAction.champ);
    for (const champ of champs) {
      if (champ.value.trim()) continue;
      champ.setCustomValidity("Renseignez ce champ.");
      champ.reportValidity();
      return;
    }
  }
  return run(async epoch => {
    const pages = current.pages.map(({id, titre, blocs, inclureAdresse, appelAction}) => {
      const contenus = blocs.map(bloc => ({titre:bloc.titre.value, texte:bloc.texte.value}));
      if (inclureAdresse?.checked) contenus.push({titre:"Adresse du commerce", texte:current.adresse});
      const page = {id, titre:titre.value, blocs:contenus};
      if (appelAction) {
        const {champ, ...action} = appelAction;
        page.appel_action = {...action, texte:champ.value};
      }
      return page;
    });
    await show(await post("/api/executer", {action:"soumettre_contenus", commande_id:current.id,
      version_attendue:current.version, donnees:{pages}}, epoch), epoch);
    if (epoch === generation) $("status").focus();
  }, "Pages soumises. Une validation des contenus est nécessaire.",
     "Les pages n’ont pas pu être soumises. Copiez votre saisie avant de recharger le dossier.");
});
$("plans-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!compteEquipe || !current?.plans || busy) return;
  return run(async epoch => {
    const plans = current.plans.map(({page_id, champ}) => ({page_id, plan:champ.value}));
    if (plans.some(({plan}) => !plan.trim())) throw Error();
    await show(await post("/api/executer", {action:"soumettre_plans_factuels", commande_id:current.id,
      version_attendue:current.version, donnees:{dossier_sha256:current.empreinte, plans}}, epoch), epoch);
    if (epoch === generation) $("status").focus();
  }, "Plans soumis. Une validation des contenus est nécessaire.",
     "Les plans ont été refusés. Vérifiez le brief, les plans et la version. Copiez votre saisie avant de recharger le dossier.");
});
$("exporter-contexte").addEventListener("click", () => run(async epoch => {
  if (!compteEquipe || !current?.plans) throw Error();
  const contexte = await post("/api/executer", {action:"exporter_contexte_redaction", commande_id:current.id,
    version_attendue:current.version, donnees:{dossier_sha256:current.empreinte}}, epoch);
  if (epoch !== generation) return;
  telechargerBlob(new Blob([JSON.stringify(contexte, null, 2)], {type:"application/json"}), "contexte-redaction.json");
}, "Téléchargement du contexte lancé.", "Le contexte ne peut pas être exporté. Vérifiez le brief et sa version."));
$("revision-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!current?.brief || busy) return;
  const champ = $("revision-objectif");
  const objectif = champ.value;
  const champOffre = $("revision-offre");
  const offre = champOffre.value.trim();
  const offreModifiee = !champOffre.disabled
    && offre !== current.brief.faits.find(fait => fait.id === "offre-principale").valeur;
  const champAmbiance = $("revision-ambiance");
  const ambiance = champAmbiance.value.trim();
  const ambianceModifiee = !champAmbiance.disabled && ambiance !== current.ambiance;
  const champAdresse = $("revision-adresse");
  const adresse = champAdresse.value.trim();
  const adresseModifiee = !champAdresse.disabled && adresse !== current.adresse;
  if (!objectif.trim() || (objectif === current.brief.objectif && !offreModifiee && !ambianceModifiee && !adresseModifiee)) {
    champ.setCustomValidity("Modifiez au moins un champ du brief.");
    champ.reportValidity();
    return;
  }
  if (offreModifiee && (!offre || offre.length > 2000)) {
    champOffre.setCustomValidity("Renseignez une offre de 2 000 caractères au maximum.");
    champOffre.reportValidity();
    return;
  }
  if (ambianceModifiee && (!ambiance || ambiance.length > 150)) {
    champAmbiance.setCustomValidity("Renseignez une ambiance de 150 caractères au maximum.");
    champAmbiance.reportValidity();
    return;
  }
  if (adresseModifiee && adresse.length > 250) {
    champAdresse.setCustomValidity("Renseignez une adresse de 250 caractères au maximum.");
    champAdresse.reportValidity();
    return;
  }
  return run(async epoch => {
    const commande = {...current.brief, objectif};
    if (offreModifiee) {
      const source = await sourceDeclaration("declaration-client", offre);
      commande.faits = commande.faits.map(fait => fait.id === "offre-principale" ? {...fait, valeur:offre} : fait);
      commande.sources = commande.sources.map(element => element.id === source.id ? source : element);
    }
    if (ambianceModifiee) {
      const fait = {id:"ambiance", cle:"ambiance", valeur:ambiance, source_id:"declaration-ambiance"};
      const source = await sourceDeclaration(fait.source_id, ambiance);
      commande.faits = [...commande.faits.filter(element => element.id !== fait.id), fait];
      commande.sources = [...commande.sources.filter(element => element.id !== source.id), source];
    }
    if (adresseModifiee) {
      commande.faits = commande.faits.filter(element => element.id !== "adresse");
      commande.sources = commande.sources.filter(element => element.id !== "declaration-adresse");
      if (adresse) {
        const source = await sourceDeclaration("declaration-adresse", adresse);
        commande.faits.push({id:"adresse", cle:"adresse", valeur:adresse, source_id:source.id});
        commande.sources.push(source);
      }
    }
    await show(await post("/api/executer", {action:"modifier_brief", commande_id:current.id,
      version_attendue:current.version, donnees:{commande}}, epoch), epoch);
    if (epoch === generation) $("status").focus();
  }, "La révision a été enregistrée.", "La révision a été refusée. Copiez votre saisie avant de recharger le dossier.");
});
$("review-form").addEventListener("submit", event => {
  event.preventDefault();
  const vote = event.submitter?.value;
  return run(async epoch => {
    if (!current?.examen || !["oui", "non"].includes(vote)) throw Error();
    const {action, cle, sha} = current.examen;
    const donnees = {[cle]:sha, acceptee:vote === "oui"};
    if (vote === "non" && action === "valider_contenus") {
      const motif = $("motif-contenus").value.trim();
      if (motif) donnees.motif = motif;
    }
    await show(await post("/api/executer", {action,commande_id:current.id,version_attendue:current.version,
      donnees}, epoch), epoch);
    if (epoch === generation) $("status").focus();
  }, "Votre décision a été enregistrée.");
});
$("download").addEventListener("click", () => run(async epoch => {
  if (!current || !current.versionFlux) throw Error();
  const payload = {action: "telecharger", commande_id: current.id, version_dossier: current.version,
    version_flux: current.versionFlux, donnees: {}};
  const response = await postResponse("/api/flux", payload, epoch);
  if (response.headers.get("Content-Type") !== "application/zip") throw Error();
  const archive = await response.blob();
  if (epoch !== generation) throw Error();
  telechargerBlob(archive, "site.zip");
}, "Téléchargement du ZIP lancé.", "Le ZIP est indisponible. Rechargez le dossier ou contactez l’agence."));
function telechargerBlob(blob, nom) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = nom;
  document.body.append(link);
  link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
async function agirSurSuiviZip(action, donnees, epoch) {
  if (!current?.versionFlux || $("suivi-zip").hidden) throw Error();
  const suivi = await post("/api/flux", {action, commande_id:current.id, version_dossier:current.version,
    version_flux:current.versionFlux, donnees}, epoch);
  if (epoch === generation) afficherSuiviZip(suivi);
}
$("charger-suivi-zip").addEventListener("click", () => run(
  epoch => agirSurSuiviZip("charger_incidents_zip", {}, epoch), "Suivi ZIP actualisé.", "Le suivi ZIP ne peut pas être lu."));
$("resolution-zip-id").addEventListener("change", () => { $("resolution-zip-preuve").value = ""; });
for (const [formulaire, action] of [["signaler-zip", "signaler_incident_zip"], ["resoudre-zip", "resoudre_incident_zip"]]) {
  $(formulaire).addEventListener("submit", event => {
    event.preventDefault();
    return run(async epoch => {
      if (!compteEquipe || $(formulaire).hidden || !Number.isSafeInteger(current?.revisionIncidents)) throw Error();
      const donnees = formulaire === "signaler-zip" ? {incident_id:identifier($("incident-zip-id").value),
        categorie:$("incident-zip-categorie").value, resume:$("incident-zip-resume").value}
        : {incident_id:identifier($("resolution-zip-id").value), preuve_sha256:$("resolution-zip-preuve").value};
      await agirSurSuiviZip(action, {...donnees, revision_attendue:current.revisionIncidents}, epoch);
      if (epoch === generation) { $(formulaire).reset(); $("status").focus(); }
    }, "Suivi ZIP enregistré.", "Le résultat n’a pas pu être confirmé. Actualisez le suivi ZIP avant de réessayer.");
  });
}
$("prepare-site").addEventListener("click", () => run(async epoch => {
  if (!current?.modePreparation) throw Error();
  const donnees = current.modePreparation === "standard" ? {configuration_par_defaut:true} : {};
  const flux = await post("/api/flux", {action:"preparer", commande_id:current.id, version_dossier:current.version,
    version_flux:0, donnees}, epoch);
  if (epoch !== generation) return;
  delete current.modePreparation;
  $("prepare-site").hidden = true;
  afficherEtapeFlux(etapesFlux.get(flux.etat));
  try {
    const controle = await post("/api/flux", {action:"charger", commande_id:current.id,
      version_dossier:current.version, version_flux:flux.version_flux, donnees:{inclure_controle:true}}, epoch);
    if (epoch !== generation) return;
    afficherControleFinal(controle);
  } catch {
    if (epoch !== generation) return;
    afficherControleFinal({...flux, controle_final:null});
  }
  $("status").focus();
}, "Vitrine préparée. Le contrôle final reste à faire.", "La préparation a été refusée. Rechargez le dossier."));
$("livrer-zip").addEventListener("click", () => run(async epoch => {
  const approbation = current?.livraison;
  if (!approbation) throw Error();
  delete current.livraison;
  $("livrer-zip").hidden = true;
  $("status").focus();
  const livraison_id = `livraison-${approbation.flux_sha256.slice(0,38)}`;
  const flux = await livrerAvecReprise({action:"livrer", commande_id:current.id,
    version_dossier:current.version, version_flux:approbation.version_flux,
    donnees:{livraison_id, archive:true}}, epoch);
  if (epoch !== generation) return;
  if (flux.etat !== "livre_local" || flux.archive_disponible !== true || !Number.isSafeInteger(flux.version_flux)) throw Error();
  afficherControleFinal({...flux, controle_final:approbation.controle_final});
  afficherEtapeFlux("Le site est livré. Le ZIP est disponible.");
  current.versionFlux = flux.version_flux;
  $("download").hidden = false;
  $("suivi-zip").hidden = flux.suivi_zip_disponible !== true;
}, "Livraison locale enregistrée. Le ZIP est disponible.",
   "La livraison a échoué ou reste à confirmer. Rechargez le dossier."));
$("avis-visuel").addEventListener("change", event => {
  $("accepter-vitrine").disabled = !event.target.checked;
});
$("apercu-zip").addEventListener("click", () => run(async epoch => {
  const examen = current?.decisionFinale;
  if (!examen) throw Error();
  const response = await postResponse("/api/flux", {action:"apercu_zip", commande_id:current.id,
    version_dossier:current.version, version_flux:examen.version_flux, donnees:{}}, epoch);
  if (response.headers.get("Content-Type") !== "application/zip") throw Error();
  const archive = await response.blob();
  if (epoch !== generation || current?.decisionFinale !== examen) return;
  telechargerBlob(archive, "vitrine-a-controler.zip");
}, "Téléchargement de la vitrine à contrôler lancé.", "Aperçu indisponible. Rechargez le dossier."));
function deciderVitrine(acceptee) {
  return run(async epoch => {
    const examen = current?.decisionFinale;
    const avis_visuel = $("avis-visuel").checked;
    if (!examen || (acceptee && !avis_visuel)) throw Error();
    const commande_id = current.id, version_dossier = current.version;
    afficherControleFinal();
    $("status").focus();
    const decision = await post("/api/flux", {action:"decider", commande_id, version_dossier,
      version_flux:examen.version_flux, donnees:{paquet_sha256:examen.paquet_sha256, avis_visuel, acceptee}}, epoch);
    if (epoch !== generation) return;
    afficherEtapeFlux(etapesFlux.get(decision.etat));
    try {
      const flux = await post("/api/flux", {action:"charger", commande_id, version_dossier,
        version_flux:null, donnees:{inclure_controle:true}}, epoch);
      if (epoch !== generation) return;
      afficherControleFinal(flux);
      afficherEtapeFlux(etapesFlux.get(flux.etat));
    } catch {
      // The decision was saved. Reload the dossier to retrieve its recorded author and status.
    }
  }, "Décision enregistrée. Rechargez le dossier si le résultat ne s’affiche pas.",
     "La décision a échoué ou reste à confirmer. Rechargez le dossier.");
}
$("accepter-vitrine").addEventListener("click", () => deciderVitrine(true));
$("refuser-vitrine").addEventListener("click", () => deciderVitrine(false));
window.addEventListener("pagehide", clear);
})();'''


class ApplicationPortailWeb:
    def __init__(self, api, hote_autorise):
        if type(api) is not ApplicationPortail:
            raise ContratInvalide('api_invalide')
        self._api, self._host = api, _authority(hote_autorise)
        self._owner = threading.get_ident()

    def __call__(self, environ, start_response):
        if threading.get_ident() != self._owner:
            raise ContratInvalide('thread_invalide')
        headers = [('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                   ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'),
                   ('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; object-src 'none'; form-action 'self'; frame-ancestors 'none'")]
        def response(status, raw, content_type='application/json; charset=utf-8', extra=()):
            start_response(status, headers + [('Content-Type', content_type), ('Content-Length', str(len(raw)))] + list(extra))
            return [] if environ.get('REQUEST_METHOD') == 'HEAD' else [raw]
        try:
            if _authority(environ.get('HTTP_HOST')) != self._host:
                return response('400 Bad Request', b'{"erreur":"hote_interdit"}')
        except ContratInvalide:
            return response('400 Bad Request', b'{"erreur":"hote_interdit"}')
        path = environ.get('PATH_INFO')
        if type(path) is not str:
            return response('400 Bad Request', b'{"erreur":"requete_invalide"}')
        if path.startswith('/api/'):
            return self._api(environ, start_response)
        assets = {name: (HTML_PORTAIL, 'text/html; charset=utf-8') for name in ('/', '/connexion', '/portail')}
        assets.update({'/portail.js': (JS_PORTAIL, 'application/javascript; charset=utf-8'), '/portail.css': (CSS_PORTAIL, 'text/css; charset=utf-8')})
        if path not in assets:
            return response('404 Not Found', b'{"erreur":"route_inconnue"}')
        if environ.get('REQUEST_METHOD') not in ('GET', 'HEAD'):
            return response('405 Method Not Allowed', b'{"erreur":"methode_interdite"}', extra=[('Allow', 'GET, HEAD')])
        text, content_type = assets[path]
        return response('200 OK', text.encode('utf8'), content_type)
