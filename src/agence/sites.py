"""Pure, escaped, local multi-page HTML rendering."""
from html import escape
import re
import unicodedata

from .contrats import ContratInvalide, enveloppe, identifiant, texte


_PROFILS_VISUELS = {
    'mise-en-page:grille': (
        'main{max-width:66rem}h1{max-width:24ch}'
        '.rubriques{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}'
        '.rubriques section{min-width:0;padding:clamp(1rem,3vw,2rem);'
        'border:1px solid currentColor;border-radius:.75rem}'
        '.rubriques section:only-child{grid-column:1/-1}'
        '@media(max-width:44rem){.rubriques{grid-template-columns:minmax(0,1fr)}}'
    ),
    'mise-en-page:editoriale': (
        'header,main{max-width:50rem}h1,h2{font-family:Georgia,serif}'
        'h1{max-width:22ch;letter-spacing:-.025em}'
        '.rubriques section{padding-block:1.2rem;border-top:1px solid currentColor}'
        '.rubriques section:last-child{border-bottom:1px solid currentColor}'
    ),
}


def _luminance(couleur):
    canaux = [int(couleur[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lineaires = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in canaux]
    return sum(c * poids for c, poids in zip(lineaires, (.2126, .7152, .0722)))


def _theme_accessible(theme):
    fond = _luminance(theme['couleur_fond'])

    def contraste(couleur):
        mini, maxi = sorted((fond, _luminance(couleur)))
        return (maxi + .05) / (mini + .05)

    couleur_texte = theme['couleur_texte']
    if contraste(couleur_texte) < 4.5:
        couleur_texte = max(('#000000', '#ffffff'), key=contraste)
    accent = theme['couleur_accent']
    if contraste(accent) < 4.5:
        accent = couleur_texte
    return {**theme, 'couleur_texte': couleur_texte, 'couleur_accent': accent}


def courriel_contact_valide(courriel):
    return (type(courriel) is str and len(courriel) <= 254
            and re.fullmatch(r'[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',
                             courriel) is not None)


def generer_site(brief, pages, theme):
    """Render supplied text only; this does not certify its factual meaning."""
    from .briefs import analyser_commande

    if not analyser_commande(brief)['valide']:
        raise ContratInvalide('brief_incomplet')
    enveloppe(theme, ('couleur_fond', 'couleur_texte', 'couleur_accent'))
    for value in theme.values():
        if type(value) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ContratInvalide('couleur_invalide')
    if type(pages) is not list or len(pages) != len(brief['pages']):
        raise ContratInvalide('pages_invalides')
    profils = _PROFILS_VISUELS.keys() & set(brief['exigences'])
    if len(profils) > 1:
        raise ContratInvalide('profil_visuel_ambigu')
    profil = next(iter(profils), None)
    if profil:
        theme = _theme_accessible(theme)
    contacts = [fait['valeur'] for fait in brief['faits'] if fait['cle'] == 'courriel_contact']
    contenu_enrichi = any(fait['cle'].startswith('detail_offre:') for fait in brief['faits'])
    indexed = {}
    for page in pages:
        enveloppe(page, ('id', 'titre', 'blocs'), ('appel_action',))
        pid = identifiant(page['id'])
        texte(page['titre'], 200)
        if pid in indexed or pid not in brief['pages']:
            raise ContratInvalide('pages_invalides')
        if type(page['blocs']) is not list or not 1 <= len(page['blocs']) <= 16:
            raise ContratInvalide('blocs_invalides')
        for bloc in page['blocs']:
            enveloppe(bloc, ('titre', 'texte'))
            texte(bloc['titre'], 200)
            texte(bloc['texte'], 10000)
        if 'appel_action' in page:
            action = enveloppe(page['appel_action'], ('texte',), ('cible', 'courriel', 'afficher_destination'))
            texte(action['texte'], 140)
            if 'courriel' in action:
                courriel = action['courriel']
                if (set(action) != {'texte', 'courriel'} or not courriel_contact_valide(courriel)
                        or contacts != [courriel]):
                    raise ContratInvalide('courriel_contact_invalide')
            else:
                if 'afficher_destination' in action and type(action['afficher_destination']) is not bool:
                    raise ContratInvalide('affichage_destination_invalide')
                cible = identifiant(action.get('cible'))
                if cible == pid or cible not in brief['pages']:
                    raise ContratInvalide('cible_appel_action_invalide')
        indexed[pid] = page
    titres = {unicodedata.normalize('NFC', ' '.join(page['titre'].split()).casefold())
              for page in indexed.values()}
    afficher_destinations = any(page.get('appel_action', {}).get('afficher_destination')
                                 for page in indexed.values())
    libelles = {pid: page['titre'] for pid, page in indexed.items()}
    if contenu_enrichi or afficher_destinations and len(titres) != len(indexed):
        libelles = {pid: pid.capitalize() for pid in indexed}
    if profil:
        noms = {'selection': 'Sélection', 'a-propos': 'À propos', 'a_propos': 'À propos'}
        libelles = {pid: noms.get(pid, re.sub(r'[-_]+', ' ', pid).capitalize()) for pid in indexed}
    nav = ''.join('<a href="' + pid + '.html">' + escape(libelles[pid]) + '</a>'
                  for pid in brief['pages'])
    result = {}
    for pid in brief['pages']:
        page = indexed[pid]
        blocks = ''.join('<section><h2>' + escape(b['titre']) + '</h2><p>'
                         + escape(b['texte']) + '</p></section>' for b in page['blocs'])
        if profil:
            blocks = '<div class="rubriques">' + blocks + '</div>'
        if 'appel_action' in page:
            action = page['appel_action']
            href = ('mailto:' + action['courriel'] if 'courriel' in action
                    else action['cible'] + '.html')
            destination = ''
            if action.get('afficher_destination'):
                titre = escape(libelles[action['cible']])
                destination = f'<span class="destination-action"> — {titre}</span>'
            blocks += (f'<p><a class="appel-action" href="{escape(href, quote=True)}">'
                       f'{escape(action["texte"])}{destination}</a></p>')
        result[pid + '.html'] = (
            '<!doctype html>\n<html lang="fr"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>' + escape(page['titre']) + '</title>'
            '<link rel="stylesheet" href="assets/style.css"></head><body>'
            '<header><p>' + escape(brief['commerce']['nom']) + '</p>'
            '<nav aria-label="Navigation principale">' + nav + '</nav></header>'
            '<main><h1>' + escape(page['titre']) + '</h1>' + blocks + '</main></body></html>')
    result['assets/style.css'] = (
        ':root{color-scheme:light}*{box-sizing:border-box}body{margin:0;'
        'font-family:system-ui,sans-serif;line-height:1.6;background:' + theme['couleur_fond']
        + ';color:' + theme['couleur_texte'] + '}header,main{max-width:70rem;margin:auto;'
        'padding:clamp(1rem,4vw,3rem)}nav{display:flex;flex-wrap:wrap;gap:1rem}'
        'a{color:' + theme['couleur_accent'] + ';text-decoration:underline}'
        ':focus-visible{outline:3px solid currentColor;outline-offset:4px}'
        'h1,h2,p,a{overflow-wrap:anywhere}p{white-space:pre-wrap}'
        '@media(max-width:40rem){nav{flex-direction:column}h1{font-size:1.8rem}}')
    if profil:
        result['assets/style.css'] += (
            'header{padding-bottom:1rem;border-bottom:1px solid currentColor}'
            'header p{font-weight:700;margin:0 0 .75rem}'
            'nav{flex-direction:row;gap:.35rem 1rem}'
            'nav a{display:inline-flex;align-items:center;min-height:44px}'
            'h1{font-size:clamp(1.7rem,5vw,3rem);line-height:1.12;margin:.2em 0 .8em}'
            'h2{font-size:clamp(1.15rem,3vw,1.55rem);line-height:1.3;margin:0 0 .4em}'
            '.rubriques p{max-width:65ch;margin:0}'
            '.appel-action{display:inline-flex;align-items:center;min-height:44px;'
            'padding:.35rem .85rem;border:1px solid currentColor;border-radius:.25rem;font-weight:700}'
            ':focus-visible{outline-offset:3px}'
            + _PROFILS_VISUELS[profil]
        )
    try:
        for content in result.values():
            content.encode('utf8')
    except UnicodeError:
        raise ContratInvalide('utf8_invalide') from None
    return result
