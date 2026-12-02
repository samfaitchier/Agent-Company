"""Restricted static final-package checks, not browser/WCAG/rights certification."""
from copy import deepcopy
from functools import wraps
from html.parser import HTMLParser
import re
from urllib.parse import unquote, urlsplit

from .contrats import ContratInvalide, enveloppe, empreinte, identifiant
from .medias import inspecter_png
from .publication import verifier_charge
from .orchestration import _ouvrir
from .web_complet import construire_site_complet, preparer_paquet_web


def _boundary(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ContratInvalide:
            raise
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, OverflowError, RecursionError):
            raise ContratInvalide('qualite_entree_invalide') from None
    return call


_VOID = {'meta', 'link', 'img', 'input', 'br', 'hr'}
_TAGS = _VOID | {'html', 'head', 'title', 'body', 'header', 'footer', 'nav', 'main', 'section',
    'article', 'aside', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'a', 'div', 'span',
    'ul', 'ol', 'li', 'strong', 'em', 'b', 'i', 'pre', 'code', 'form', 'label', 'input',
    'textarea', 'button', 'fieldset', 'legend', 'figure', 'figcaption'}
_GLOBAL = {'id', 'class', 'title', 'role', 'tabindex'}
_ATTRS = {'html': {'lang'}, 'meta': {'charset', 'name', 'content'},
          'link': {'rel', 'href'}, 'a': {'href'}, 'img': {'src', 'alt', 'width', 'height', 'loading'},
          'form': {'method', 'action', 'novalidate', 'enctype'}, 'label': {'for'},
          'input': {'name', 'type', 'required', 'maxlength'},
          'textarea': {'name', 'required', 'maxlength'}, 'button': {'type'}}


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ok = True; self.stack = []; self.nodes = []; self.ids = set()
        self.text = {}; self.forms = []; self.form = None; self.labels = []

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 64 or len(self.nodes) >= 10000 or len(attrs) > 64:
            raise ValueError('profil_html_borne')
        if tag not in _TAGS or len(attrs) != len({key for key, _ in attrs}):
            self.ok = False
        data = dict(attrs)
        for key, value in attrs:
            if key not in _GLOBAL | _ATTRS.get(tag, set()) and not key.startswith('aria-'):
                self.ok = False
            if value is None and key not in {'required', 'novalidate'}:
                self.ok = False
        if 'id' in data:
            value = data['id']
            if type(value) is not str or not value or any(ord(c) < 33 for c in value) or value in self.ids:
                self.ok = False
            self.ids.add(value)
        if tag == 'html' and self.stack or tag in {'head', 'body'} and self.stack != ['html']:
            self.ok = False
        if tag in {'meta', 'link', 'title'} and (not self.stack or self.stack[-1] != 'head'):
            self.ok = False
        if tag not in {'html', 'head', 'body', 'meta', 'link', 'title'} and 'body' not in self.stack:
            self.ok = False
        if 'p' in self.stack and tag in {'p', 'div', 'section', 'form', 'h1', 'h2', 'ul', 'ol'}:
            self.ok = False
        index = len(self.nodes); self.nodes.append((tag, data)); self.text[index] = ''
        if tag == 'form':
            if self.form is not None: self.ok = False
            self.form = {'attrs': data, 'fields': [], 'buttons': [], 'labels': []}
            self.forms.append(self.form)
        if tag in {'input', 'textarea', 'button', 'label'}:
            if self.form is None:
                self.ok = False
            elif tag in {'input', 'textarea'}:
                self.form['fields'].append((tag, data))
            elif tag == 'button': self.form['buttons'].append(data)
            else: self.form['labels'].append((index, data))
        if tag not in _VOID:
            self.stack.append(tag)
            self.labels.append(index)

    def handle_endtag(self, tag):
        if tag in _VOID or not self.stack or self.stack[-1] != tag:
            self.ok = False
            return
        self.stack.pop(); self.labels.pop()
        if tag == 'form': self.form = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID: self.ok = False

    def handle_data(self, data):
        for index in self.labels: self.text[index] += data
        if not self.stack and data.strip(): self.ok = False

    def handle_decl(self, decl):
        if decl.lower() != 'doctype html': self.ok = False

    def handle_pi(self, data): self.ok = False
    def unknown_decl(self, data): self.ok = False


def _target(ref, page, files, pages):
    if (type(ref) is not str or not ref or any(ord(c) < 33 or ord(c) == 127 for c in ref)
            or '\\' in ref or '?' in ref or re.search(r'%(?![0-9a-fA-F]{2})', ref)):
        return None
    try:
        parsed = urlsplit(ref)
        decoded = unquote(parsed.path, errors='strict')
        fragment = unquote(parsed.fragment, errors='strict')
    except (ValueError, UnicodeError):
        return None
    if (parsed.scheme or parsed.netloc or parsed.query or decoded.startswith('/')
            or '\\' in decoded or '..' in decoded.split('/') or any(ord(c) < 33 for c in decoded)):
        return None
    target = decoded or page
    if target not in files or fragment and (target not in pages or fragment not in pages[target].ids):
        return None
    return target


def _structure(page):
    tags = [(i, t, a) for i, (t, a) in enumerate(page.nodes)]
    for name in ['html', 'head', 'body', 'title', 'h1']:
        found = [(i, a) for i, t, a in tags if t == name]
        if len(found) != 1: return False
        if name == 'html' and found[0][1].get('lang') != 'fr': return False
        if name in {'title', 'h1'} and not page.text[found[0][0]].strip(): return False
    metas = [a for _, t, a in tags if t == 'meta']
    if sum((a.get('charset') or '').lower() == 'utf-8' for a in metas) != 1: return False
    viewport = [a for a in metas if a.get('name') == 'viewport']
    descriptions = [a for a in metas if a.get('name') == 'description']
    robots = [a for a in metas if a.get('name') == 'robots']
    return (len(viewport) == 1 and 'width=device-width' in (viewport[0].get('content') or '')
        and len(descriptions) == 1 and type(descriptions[0].get('content')) is str
        and 0 < len(descriptions[0]['content'].strip()) and len(descriptions[0]['content']) <= 300
        and len(robots) == 1 and {s.strip().lower() for s in (robots[0].get('content') or '').split(',')} == {'noindex', 'nofollow'})


def _form(page, expected):
    if not expected: return not page.forms
    if len(page.forms) != 1: return False
    form = page.forms[0]; data = form['attrs']
    if (data.get('action') != '/contact' or (data.get('method') or '').lower() != 'post'
            or data.get('enctype', 'application/x-www-form-urlencoded') != 'application/x-www-form-urlencoded'):
        return False
    fields = form['fields']
    if len(fields) != 3 or len(form['buttons']) != 1 or form['buttons'][0].get('type', 'submit') != 'submit': return False
    labels = form['labels']
    if len(labels) != 3: return False
    expected_fields = {'nom': ('input', 'text', '100'), 'email': ('input', 'email', '254'), 'message': ('textarea', None, '5000')}
    if {attrs.get('name') for _, attrs in fields} != set(expected_fields): return False
    for tag, attrs in fields:
        name = attrs.get('name'); wanted_tag, wanted_type, maximum = expected_fields[name]
        associated = [(index, data) for index, data in labels if data.get('for') == attrs.get('id')]
        if (tag != wanted_tag or tag == 'input' and attrs.get('type', 'text') != wanted_type
                or attrs.get('maxlength') != maximum or 'required' not in attrs
                or not attrs.get('id') or len(associated) != 1 or not page.text[associated[0][0]].strip()):
            return False
    return True


def _css(content):
    # A restricted lexical profile, deliberately conservative for arbitrary CSS.
    output = []; structural = []; quote = None; index = 0; outside_escape = False
    while index < len(content):
        char = content[index]
        if char == '\\':
            if index + 1 >= len(content): return False, False, False
            output.append(content[index:index + 2])
            if not quote: outside_escape = True
            structural.append('  '); index += 2; continue
        if quote:
            if char in '\r\n\f': return False, False, False
            output.append(char)
            structural.append(' ')
            if char == quote: quote = None
            index += 1; continue
        if content.startswith('/*', index):
            end = content.find('*/', index + 2)
            if end < 0: return False, False, False
            index = end + 2; continue
        if content.startswith('*/', index): return False, False, False
        if char in '\"\'':
            quote = char; structural.append(' ')
        else: structural.append(char)
        output.append(char); index += 1
    if quote: return False, False, False
    canonical = ''.join(output)
    skeleton = ''.join(structural).lower()
    def escape(match):
        if match[1]:
            code = int(match[1], 16)
            return chr(code) if 0 < code <= 0x10ffff else '\ufffd'
        return match[2]
    canonical = re.sub(r'\\([0-9a-fA-F]{1,6})(?:\r\n|[ \t\r\n\f])?|\\([^\r\n\f])', escape, canonical).lower()
    functions = re.findall(r'(?<![@\w-])([a-z_-][a-z0-9_-]*)\s*\(', canonical)
    safe_functions = {'clamp', 'min', 'max', 'calc', 'rgb', 'rgba', 'hsl', 'hsla', 'var', 'env', 'repeat', 'minmax', 'not', 'is', 'where', 'fit-content'}
    safe = (not outside_escape and not re.search(r'@import|url\s*\(|expression\s*\(|https?:|data:|//|\\', canonical)
            and all(fn in safe_functions for fn in functions)
            and all(rule == 'media' for rule in re.findall(r'@([a-z_-]+)', canonical)))
    # Recognize declarations only in rule headers, never strings/property values.
    stack = ['rules']; header = ''; responsive = False; focus = False
    for char in skeleton:
        if char == '{':
            if stack[-1] != 'rules': return False, False, False
            selector = header.strip(); header = ''
            if selector.startswith('@'):
                valid_media = re.fullmatch(r'@media\s*(?:only\s+)?(?:screen\s+and\s+)?\(\s*(?:min-|max-)?(?:width|height)\s*:\s*[0-9]+(?:\.[0-9]+)?(?:px|rem|em)\s*\)', selector)
                if valid_media is None: return False, False, False
                responsive = True; stack.append('rules')
            else:
                if not selector: return False, False, False
                focus |= bool(re.search(r'(?:^|,)\s*(?:[a-z][a-z0-9_-]*|[.#][a-z_][a-z0-9_-]*)*:focus-visible\s*(?:,|$)', selector))
                stack.append('declarations')
        elif char == '}':
            if len(stack) == 1: return False, False, False
            stack.pop(); header = ''
        elif char == ';':
            if stack[-1] == 'rules' and header.strip(): return False, False, False
            header = ''
        elif stack[-1] == 'rules': header += char
    if len(stack) != 1 or header.strip(): return False, False, False
    return safe, responsive, focus


@_boundary
def controler_paquet_final(paquet, contact=None):
    enveloppe(paquet, {'fichiers', 'manifeste', 'publication_effectuee'})
    files = paquet['fichiers']; manifest = paquet['manifeste']
    if (paquet['publication_effectuee'] is not False or type(files) is not dict
            or not 1 <= len(files) <= 256 or any(type(raw) is not bytes for raw in files.values())
            or sum(map(len, files.values())) > 200 * 1024 * 1024):
        raise ContratInvalide('paquet_invalide')
    verifier_charge({'livraison_id': 'paquet-web', 'repertoire': 'local-non-publie',
                     'fichiers': manifest, 'publication_effectuee': False}, files)
    page_names = [name for name in sorted(files) if re.fullmatch(r'[a-z][a-z0-9_-]{0,47}\.html', name)]
    png_names = [name for name in sorted(files) if re.fullmatch(r'assets/[a-z][a-z0-9_-]{0,47}\.png', name)]
    if contact is not None:
        enveloppe(contact, {'page_id', 'action'}); identifiant(contact['page_id'])
        if contact['action'] != '/contact' or contact['page_id'] + '.html' not in page_names:
            raise ContratInvalide('contact_invalide')
    checks = []
    def add(code, success): checks.append({'code': code, 'reussi': bool(success)})
    add('profil_ressources', set(files) <= set(page_names + png_names + ['assets/style.css']))
    add('pages_presentes', bool(page_names)); add('css_presente', 'assets/style.css' in files)
    images = {}
    for name in png_names:
        try: images[name] = inspecter_png(files[name])
        except ContratInvalide: images[name] = None
        add(name + ':png', images[name] is not None)
    pages = {}
    for name in page_names:
        try:
            text = files[name].decode('utf8')
            if len(text) > 500000: raise ValueError()
            page = _Page(); page.feed(text); page.close(); pages[name] = page
            add(name + ':utf8_borne', True)
        except (ValueError, UnicodeError, RecursionError): add(name + ':utf8_borne', False)
    for name, page in sorted(pages.items()):
        add(name + ':profil_balisage', page.ok and not page.stack)
        add(name + ':structure_seo', _structure(page))
        refs_ok = True; images_ok = True
        for tag, attrs in page.nodes:
            for key in ['href', 'src']:
                if key in attrs:
                    if (tag == 'a' and key == 'href' and attrs.get('class') == 'appel-action'
                            and type(attrs[key]) is str and attrs[key].startswith('mailto:')):
                        from .sites import courriel_contact_valide
                        refs_ok &= courriel_contact_valide(attrs[key].removeprefix('mailto:'))
                        continue
                    target = _target(attrs[key], name, files, pages)
                    refs_ok &= target is not None
                    if tag == 'link': refs_ok &= attrs.get('rel') == 'stylesheet' and target == 'assets/style.css'
                    if tag == 'img':
                        info = images.get(target)
                        alt = attrs.get('alt')
                        images_ok &= info is not None and type(alt) is str and 0 < len(alt.strip()) and len(alt) <= 500
                        if type(alt) is str: images_ok &= not any(ord(c) < 32 and c not in '\n\t' for c in alt)
                        for dim, field in [('width', 'largeur'), ('height', 'hauteur')]:
                            if dim in attrs:
                                images_ok &= bool(info and type(attrs[dim]) is str and attrs[dim] == str(info[field]))
            if tag == 'img' and 'src' not in attrs: images_ok = False
        add(name + ':references_locales', refs_ok)
        add(name + ':images_alt', images_ok)
        add(name + ':formulaire', _form(page, contact is not None and name == contact['page_id'] + '.html'))
    try:
        css = files.get('assets/style.css', b'').decode('utf8')
        if len(css) > 500000: raise ValueError()
        add('css_utf8_borne', True); css_checks = _css(css)
    except (ValueError, UnicodeError): add('css_utf8_borne', False); css_checks = (False, False, False)
    for code, result in zip(['css_profil_sans_ressource', 'responsive_declare', 'focus_declare'], css_checks): add(code, result)
    return {'conforme_statiquement': all(item['reussi'] for item in checks), 'controles': checks,
            'paquet_sha256': empreinte(manifest), 'rendu_navigateur_verifie': False,
            'droits_verifies_exterieurement': False, 'limites': [
                'Profil HTML/CSS restreint et conservateur, sans moteur de rendu.',
                'Ne prouve ni backend monte, ni identite, faits commerciaux, droits externes ou accessibilite reelle.',
                'Aucune certification universelle de securite ou WCAG.']}


@_boundary
def verifier_reproductibilite(dossier, configuration):
    d = _ouvrir(dossier)
    if d['etat'] not in {'contenus_valides', 'site_controle', 'livrable_local', 'livre_local'}:
        raise ContratInvalide('source_non_validee')
    enveloppe(configuration, {'theme', 'placements', 'seo', 'contact'}, {'version_rendu'})
    packages = [preparer_paquet_web(construire_site_complet(deepcopy(d['brief']),
                deepcopy(d['pieces']['pages']), **deepcopy(configuration))) for _ in range(2)]
    return {'reproductible': packages[0]['fichiers'] == packages[1]['fichiers']
                and empreinte(packages[0]['manifeste']) == empreinte(packages[1]['manifeste']),
            'paquet_sha256': empreinte(packages[0]['manifeste']), 'executions': 2,
            'portee': 'reconstruction_locale_meme_processus', 'rendu_navigateur_verifie': False}
