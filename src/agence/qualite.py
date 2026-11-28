"""Local static controls. No browser rendering or universal security proof."""
from html.parser import HTMLParser
from pathlib import PurePosixPath
import re
from urllib.parse import unquote, urlsplit
from .contrats import ContratInvalide, empreinte


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h1 = 0; self.lang = False; self.viewport = False; self.charset = False
        self.title = False; self.title_depth = False; self.refs = []; self.ids = set(); self.danger = False

    def handle_starttag(self, tag, attrs):
        if len(attrs) != len({key for key, _ in attrs}): self.danger = True
        attrs = dict(attrs)
        self.h1 += tag == 'h1'
        if tag == 'html': self.lang = attrs.get('lang') == 'fr'
        if tag == 'meta':
            self.viewport |= attrs.get('name') == 'viewport' and 'width=device-width' in (attrs.get('content') or '')
            self.charset |= (attrs.get('charset') or '').lower() == 'utf-8'
        if tag == 'title': self.title_depth = True
        if tag in {'script', 'iframe', 'object', 'embed', 'form', 'base'} or any(k.lower().startswith('on') for k in attrs):
            self.danger = True
        if (tag == 'meta' and 'http-equiv' in attrs) or set(attrs) & {'ping', 'poster', 'background', 'action', 'formaction', 'srcdoc', 'imagesrcset'}:
            self.danger = True
        if 'id' in attrs: self.ids.add(attrs['id'])
        for key in ('href', 'src'):
            if key in attrs: self.refs.append(attrs[key])
        if 'srcset' in attrs or 'style' in attrs: self.danger = True

    def handle_endtag(self, tag):
        if tag == 'title': self.title_depth = False

    def handle_data(self, data):
        if self.title_depth and data.strip(): self.title = True


def controler_site(fichiers):
    if type(fichiers) is not dict or not fichiers or len(fichiers) > 9:
        raise ContratInvalide('fichiers_invalides')
    for name, content in fichiers.items():
        if (type(name) is not str or not re.fullmatch(r'[a-z][a-z0-9_-]{0,47}\.html|assets/style\.css', name)
                or type(content) is not str or len(content) > 500000):
            raise ContratInvalide('fichier_invalide')
    empreinte(fichiers)
    pages = {}
    for name, content in fichiers.items():
        if name.endswith('.html'):
            parser = _Page()
            try: parser.feed(content); parser.close()
            except (ValueError, RecursionError): raise ContratInvalide('html_invalide') from None
            pages[name] = parser
    controls = []
    def add(code, result): controls.append({'code': code, 'reussi': bool(result)})
    add('pages_presentes', bool(pages)); add('css_presente', 'assets/style.css' in fichiers)
    for name, page in pages.items():
        add(name+':structure', page.h1 == 1 and page.lang and page.viewport and page.charset and page.title)
        add(name+':sans_contenu_actif', not page.danger)
        refs_ok = True
        for ref in page.refs:
            if type(ref) is not str or not ref: refs_ok = False; continue
            try: parsed = urlsplit(ref)
            except ValueError: refs_ok = False; continue
            decoded = unquote(parsed.path)
            if parsed.scheme or parsed.netloc or parsed.query or '\\' in decoded or '..' in PurePosixPath(decoded).parts:
                refs_ok = False; continue
            target = decoded or name
            if target not in fichiers: refs_ok = False
            if parsed.fragment and (target not in pages or parsed.fragment not in pages[target].ids): refs_ok = False
        add(name+':references_locales_valides', refs_ok)
    css = fichiers.get('assets/style.css', '')
    add('css_sans_import_ou_url', not re.search(r'@import|url\s*\(|expression\s*\(', css, re.I))
    add('responsive_declare', '@media' in css)
    add('focus_declare', ':focus-visible' in css)
    return {'conforme': all(c['reussi'] for c in controls), 'controles': controls,
            'site_sha256': empreinte(fichiers), 'rendu_navigateur_verifie': False,
            'limites': ['Structure et références seulement', 'Pas de certification accessibilité ou sécurité universelle']}
