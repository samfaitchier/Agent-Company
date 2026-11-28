"""Pure, escaped, local multi-page HTML rendering."""
from html import escape
import re

from .contrats import ContratInvalide, enveloppe, identifiant, texte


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
    indexed = {}
    for page in pages:
        enveloppe(page, ('id', 'titre', 'blocs'))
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
        indexed[pid] = page
    nav = ''.join('<a href="' + pid + '.html">' + escape(indexed[pid]['titre']) + '</a>'
                  for pid in brief['pages'])
    result = {}
    for pid in brief['pages']:
        page = indexed[pid]
        blocks = ''.join('<section><h2>' + escape(b['titre']) + '</h2><p>'
                         + escape(b['texte']) + '</p></section>' for b in page['blocs'])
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
    try:
        for content in result.values():
            content.encode('utf8')
    except UnicodeError:
        raise ContratInvalide('utf8_invalide') from None
    return result
