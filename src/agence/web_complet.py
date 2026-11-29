"""Complete site construction, contact validation, and web packaging module.

Pure Python using unchanged assembler_medias and publication contracts.
No filesystem, network, or external dependencies.
"""
from copy import deepcopy
import hashlib
import re
from html import escape

from .contrats import ContratInvalide, enveloppe, identifiant, texte, empreinte
from .assets_site import assembler_medias
from .medias import inspecter_png, enregistrer_media
from .publication import verifier_charge
from .livraison import _component
from .briefs import analyser_commande


# --- SEO validation ---

def _valider_seo(seo, page_ids):
    """Validate SEO dict: exact keys matching page_ids, each with nonempty description <=300."""
    if type(seo) is not dict:
        raise ContratInvalide('seo_invalide')
    if any(type(key) is not str for key in seo) or set(seo.keys()) != set(page_ids):
        raise ContratInvalide('seo_invalide')
    for pid, value in seo.items():
        enveloppe(value, ('description',))
        desc = value['description']
        if type(desc) is not str or not desc.strip() or len(desc) > 300:
            raise ContratInvalide('seo_invalide')
        try:
            desc.encode('utf8')
        except UnicodeError:
            raise ContratInvalide('seo_invalide') from None
        # Check for control characters except newline/tab
        if any(ord(c) < 32 and c not in '\n\t' for c in desc):
            raise ContratInvalide('seo_invalide')
    return True


# --- Contact form validation ---

def _valider_contact(contact, page_ids):
    """Validate contact config: None or exact {page_id, action} with page_id in page_ids and action == '/contact'."""
    if contact is None:
        return None
    enveloppe(contact, ('page_id', 'action'))
    page_id = contact['page_id']
    action = contact['action']
    identifiant(page_id)
    if page_id not in page_ids:
        raise ContratInvalide('contact_invalide')
    if type(action) is not str or action != '/contact':
        raise ContratInvalide('contact_invalide')
    return contact


_CHAMPS_CONTACT = (
    ('nom', 'Nom', 'text', 100),
    ('email', 'Email', 'email', 254),
    ('message', 'Message', 'textarea', 5000),
)


def _construire_formulaire_contact(valeurs=None, erreurs=None):
    parties = ['<section class="contact-form"><h2>Contact</h2>',
               '<form action="/contact" method="post" novalidate>']
    for champ, libelle, type_champ, maximum in _CHAMPS_CONTACT:
        attributs = f'id="{champ}" name="{champ}" required maxlength="{maximum}"'
        erreur = erreurs.get(champ) if erreurs else None
        if erreur:
            attributs += f' aria-invalid="true" aria-describedby="erreur-{champ}"'
        valeur = escape(valeurs.get(champ, '') if valeurs else '')
        parties.append(f'<div><label for="{champ}">{libelle}</label>')
        if type_champ == 'textarea':
            # HTML drops the first newline immediately following the opening tag.
            if valeur.startswith('\n'):
                valeur = '\n' + valeur
            parties.append(f'<textarea {attributs}>{valeur}</textarea>')
        else:
            retenue = f' value="{valeur}"' if valeur else ''
            parties.append(f'<input type="{type_champ}" {attributs}{retenue}>')
        if erreur:
            parties.append(f'<p id="erreur-{champ}">{escape(erreur)}</p>')
        parties.append('</div>')
    parties.append('<button type="submit">Envoyer</button></form></section>')
    return ''.join(parties)


# --- Main site construction ---

def construire_site_complet(brief, pages, theme, placements, seo, contact=None, *, version_rendu=3):
    """Build complete site with media, SEO meta, robots noindex, and optional contact form.

    Returns same three keys as assembler_medias: fichiers_textes, fichiers_binaires, medias.
    """
    if type(version_rendu) is not int or version_rendu not in (1, 2, 3):
        raise ContratInvalide('version_rendu_invalide')
    # Validate inputs
    if not analyser_commande(brief)['valide']:
        raise ContratInvalide('brief_incomplet')
    page_ids = list(brief['pages'])
    _valider_seo(seo, page_ids)
    _valider_contact(contact, page_ids)

    # Generate base site with media via assembler_medias
    site = assembler_medias(brief, pages, theme, placements)
    fichiers_textes = site['fichiers_textes']
    fichiers_binaires = site['fichiers_binaires']
    medias = site['medias']

    if version_rendu >= 2:
        fichiers_textes['assets/style.css'] += (
            '.lien-contenu{position:absolute;top:1rem;left:-10000px;padding:.5rem;background:inherit}'
            '.lien-contenu:focus{left:1rem;z-index:1}nav a[aria-current="page"]{font-weight:700}'
        )
    if version_rendu >= 3 and contact is not None:
        fichiers_textes['assets/style.css'] += (
            '.contact-form form,.contact-form form>div{display:grid;gap:.5rem}'
            '.contact-form form{max-width:36rem;gap:1rem}'
            '.contact-form label{font-weight:600}'
            '.contact-form input,.contact-form textarea,.contact-form button{'
            'box-sizing:border-box;min-width:0;min-height:44px;padding:.5rem;'
            'font:inherit;color:inherit;background:inherit;border:1px solid currentColor;border-radius:.25rem}'
            '.contact-form textarea{min-height:8rem;resize:vertical}'
            '.contact-form button{justify-self:start;font-weight:600;cursor:pointer}'
        )

    # Inject SEO meta description and robots noindex,nofollow into each HTML page
    for pid in page_ids:
        html_key = pid + '.html'
        if html_key not in fichiers_textes:
            raise ContratInvalide('structure_invalide')
        html = fichiers_textes[html_key]
        if version_rendu >= 2:
            html = html.replace('<body><header>', '<body><a class="lien-contenu" href="#principal">'
                                'Aller au contenu</a><header>', 1)
            html = html.replace('<main>', '<main id="principal" tabindex="-1">', 1)
            html = html.replace(f'<a href="{html_key}">', f'<a href="{html_key}" aria-current="page">', 1)
        # Escape description
        desc_escaped = escape(seo[pid]['description'])
        # Build meta tags: description + robots noindex,nofollow for unapproved local output
        meta_tags = (
            f'<meta name="description" content="{desc_escaped}">'
            '<meta name="robots" content="noindex,nofollow">'
        )
        # Insert after <head><meta charset="utf-8"> (first meta charset)
        insert_pos = html.find('<meta charset="utf-8">')
        if insert_pos == -1:
            raise ContratInvalide('structure_invalide')
        insert_pos = insert_pos + len('<meta charset="utf-8">')
        fichiers_textes[html_key] = html[:insert_pos] + meta_tags + html[insert_pos:]

    # Inject contact form on specified page if contact config provided
    if contact is not None:
        page_id = contact['page_id']
        html_key = page_id + '.html'
        if html_key not in fichiers_textes:
            raise ContratInvalide('structure_invalide')
        html = fichiers_textes[html_key]
        form_html = _construire_formulaire_contact()
        # Insert before </main>
        if '</main>' not in html:
            raise ContratInvalide('structure_invalide')
        fichiers_textes[html_key] = html.replace('</main>', form_html + '</main>', 1)

    return {
        'fichiers_textes': fichiers_textes,
        'fichiers_binaires': fichiers_binaires,
        'medias': medias
    }


# --- Contact message validation ---

def _erreurs_message_contact(payload):
    enveloppe(payload, ('nom', 'email', 'message'))
    erreurs = {}
    for champ, libelle, type_champ, maximum in _CHAMPS_CONTACT:
        valeur = payload[champ]
        try:
            if type(valeur) is not str:
                erreurs[champ] = f'Saisissez une valeur pour le champ {libelle}.'
                continue
            valeur.encode('utf8')
        except UnicodeError:
            erreurs[champ] = f'Resaisissez le champ {libelle}. Certains caractères ne sont pas acceptés.'
            continue
        controles_autorises = '' if type_champ == 'email' else '\n\t'
        if not valeur.strip():
            erreurs[champ] = f'Remplissez le champ {libelle}.'
        elif len(valeur) > maximum:
            erreurs[champ] = f'Raccourcissez le champ {libelle} à {maximum} caractères maximum.'
        elif any(ord(c) < 32 and c not in controles_autorises for c in valeur):
            erreurs[champ] = f'Resaisissez le champ {libelle}. Certains caractères ne sont pas acceptés.'
        elif type_champ == 'email' and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', valeur):
            erreurs[champ] = 'Saisissez une adresse email au format nom@exemple.fr.'
    return erreurs


def valider_message_contact(payload):
    """Return copied fields after validating the existing contact contract."""
    if _erreurs_message_contact(payload):
        raise ContratInvalide('message_invalide')
    return dict(payload)


# --- Windows-safe path validation ---

_RESERVED_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(10)),
    *(f'LPT{i}' for i in range(10)),
}

def _valider_chemin_windows(chemin):
    if type(chemin) is not str or not chemin or '\\' in chemin:
        raise ContratInvalide('chemin_invalide')
    parts = chemin.split('/')
    for part in parts:
        _component(part)
    return parts



def _verifier_collisions_chemins(chemins):
    """Check for case-insensitive and prefix collisions (file-directory conflicts)."""
    seen = {}
    prefixes = {}
    for chemin in chemins:
        # Case-insensitive duplicate
        key = chemin.casefold()
        if key in seen:
            raise ContratInvalide('collision_chemin')
        seen[key] = chemin
        # Prefix collisions: a path cannot be a prefix of another (file vs directory)
        parts = chemin.split('/')
        for i in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:i])
            pkey = prefix.casefold()
            if pkey in prefixes and prefixes[pkey] != prefix:
                raise ContratInvalide('collision_chemin')
            prefixes[pkey] = prefix
    # Additional check: no path is a directory prefix of another path in the set
    for chemin in chemins:
        parts = chemin.split('/')
        for i in range(1, len(parts)):
            prefix = '/'.join(parts[:i])
            if prefix.casefold() in seen:
                raise ContratInvalide('collision_chemin')
    return True


# --- Web package preparation ---

def preparer_paquet_web(site):
    """Validate generated site structure and prepare web package manifest.

    Args:
        site: Dict with keys fichiers_textes (str), fichiers_binaires (bytes), medias (list).

    Returns:
        Dict with fichiers (str->bytes), manifeste (list of {chemin, sha256, taille}), publication_effectuee=False.
    """
    # Validate three-key structure
    enveloppe(site, ('fichiers_textes', 'fichiers_binaires', 'medias'))
    fichiers_textes = site['fichiers_textes']
    fichiers_binaires = site['fichiers_binaires']
    medias = site['medias']

    if type(fichiers_textes) is not dict or type(fichiers_binaires) is not dict or type(medias) is not list:
        raise ContratInvalide('site_invalide')

    paths = list(fichiers_textes) + list(fichiers_binaires)
    if not 1 <= len(paths) <= 256 or len(medias) > 32:
        raise ContratInvalide('site_invalide')
    for path in paths:
        _valider_chemin_windows(path)
    _verifier_collisions_chemins(paths)

    # Validate all text files are strings, all binary files are bytes
    for path, content in fichiers_textes.items():
        if type(content) is not str:
            raise ContratInvalide('site_invalide')
        try:
            content.encode('utf8')
        except UnicodeError:
            raise ContratInvalide('utf8_invalide') from None

    for path, content in fichiers_binaires.items():
        if type(content) is not bytes:
            raise ContratInvalide('site_invalide')

    # Validate media metadata: recompute hashes, check rights authorization True
    all_paths = set(fichiers_textes.keys()) | set(fichiers_binaires.keys())
    media_by_id = {}
    for media in medias:
        enveloppe(media, ('id', 'chemin', 'alt', 'image', 'droits', 'utilisation_autorisee', 'droits_verifies_exterieurement', 'media_sha256'))
        media_id = media['id']
        identifiant(media_id)
        if media_id in media_by_id:
            raise ContratInvalide('media_id_duplique')
        media_by_id[media_id] = media

        # Check droits authorization
        if media['utilisation_autorisee'] is not True:
            raise ContratInvalide('media_non_autorise')

        # Verify media chemin matches expected pattern and exists in binary files
        expected_chemin = 'assets/' + media_id + '.png'
        if media['chemin'] != expected_chemin:
            raise ContratInvalide('chemin_invalide')
        if expected_chemin not in fichiers_binaires:
            raise ContratInvalide('charge_incomplete')

        contenu = fichiers_binaires[expected_chemin]
        expected = enregistrer_media(media_id, contenu, media['alt'], media['droits'])
        if expected['utilisation_autorisee'] is not True or empreinte(media) != empreinte(expected):
            raise ContratInvalide('charge_alteree')

    if set(fichiers_binaires) != {'assets/' + key + '.png' for key in media_by_id}:
        raise ContratInvalide('charge_incomplete')

    # Validate all paths are Windows-safe and no collisions
    _verifier_collisions_chemins(all_paths)
    for chemin in all_paths:
        _valider_chemin_windows(chemin)

    # Build unified fichiers dict (str->bytes)
    fichiers = {}
    for path, content in fichiers_textes.items():
        fichiers[path] = content.encode('utf8')
    for path, content in fichiers_binaires.items():
        fichiers[path] = content

    # Build manifest
    manifeste = []
    for chemin in sorted(fichiers.keys(), key=str.casefold):
        raw = fichiers[chemin]
        manifeste.append({
            'chemin': chemin,
            'sha256': hashlib.sha256(raw).hexdigest(),
            'taille': len(raw)
        })

    verifier_charge({'livraison_id': 'paquet-web', 'repertoire': 'local-non-publie',
                     'fichiers': manifeste, 'publication_effectuee': False}, fichiers)
    return {
        'fichiers': fichiers,
        'manifeste': manifeste,
        'publication_effectuee': False
    }


# --- Module documentation ---

__doc__ += """

Local-only static frontend: no backend delivery, no CSRF protection, no network calls.
Contact form uses POST to local /action endpoint; handler not provided.
Rights declaration (droits.autorisation) is a local boolean flag only; no external verification.
All paths validated for Windows safety (no traversal, absolute, UNC, reserved names, case/prefix collisions).
SEO meta descriptions escaped; robots noindex,nofollow injected for unapproved local output.
Media PNG hashes recomputed and verified against metadata; rights authorization must be True.
"""
