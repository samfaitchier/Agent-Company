"""Fixed visual token contract and measurable text contrast, not a visual jury."""
import re
from .contrats import ContratInvalide, enveloppe

THEME_PAR_DEFAUT = {'couleur_fond': '#ffffff', 'couleur_texte': '#17202a', 'couleur_accent': '#134b72'}


def _luminance(value):
    channels = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return sum(v * k for v, k in zip(linear, (.2126, .7152, .0722)))


def controler_palette(theme):
    enveloppe(theme, THEME_PAR_DEFAUT)
    for value in theme.values():
        if type(value) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ContratInvalide('couleur_invalide')
    fond = _luminance(theme['couleur_fond'])
    ratios = {}
    for name in ('couleur_texte', 'couleur_accent'):
        other = _luminance(theme[name])
        ratios[name] = (max(fond, other) + .05) / (min(fond, other) + .05)
    return {'conforme': all(v >= 4.5 for v in ratios.values()), 'ratios': ratios,
            'seuil': 4.5, 'verification_visuelle_effectuee': False}
