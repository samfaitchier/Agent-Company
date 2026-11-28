"""Assemble authorized PNG media onto accepted site pages.



Pure function using unchanged generer_site and enregistrer_media.

No filesystem, provider, network, image recompression or rights invention.

"""

from copy import deepcopy

from html import escape



from .contrats import ContratInvalide, enveloppe, identifiant, texte

from .medias import enregistrer_media

from .sites import generer_site





def assembler_medias(brief, pages, theme, placements):

    """Render and package authorized PNG media on top of accepted sites.



    Args:

        brief: Validated brief dict from analyser_commande.

        pages: List of page dicts matching brief['pages'].

        theme: Theme dict with couleur_fond, couleur_texte, couleur_accent.

        placements: List of up to 32 dicts with keys:

            page_id, media_id, contenu (bytes), texte_alternatif, droits.



    Returns:

        Dict with keys:

            fichiers_textes: {path: str} HTML and CSS files.

            fichiers_binaires: {path: bytes} PNG files.

            medias: List of media metadata dicts from enregistrer_media.

    """

    # Validate placements structure

    if type(placements) is not list or len(placements) > 32:

        raise ContratInvalide('placements_invalides')



    # Generate base site (validates brief, pages, theme)

    fichiers_textes = generer_site(brief, pages, theme)



    # Track used media IDs (case-insensitive) and output paths

    used_media_ids = set()

    used_paths = set(fichiers_textes.keys())



    medias = []

    media_by_page = {}



    for placement in placements:

        # Validate placement schema

        enveloppe(placement, ('page_id', 'media_id', 'contenu', 'texte_alternatif', 'droits'))



        page_id = placement['page_id']

        identifiant(page_id)

        media_id = placement['media_id']

        contenu = placement['contenu']

        texte_alternatif = placement['texte_alternatif']

        droits = placement['droits']



        # Validate page_id exists in brief

        if page_id not in brief['pages']:

            raise ContratInvalide('page_id_invalide')



        # Validate media_id format and uniqueness (case-insensitive)

        identifiant(media_id)

        media_id_lower = media_id.lower()

        if media_id_lower in used_media_ids:

            raise ContratInvalide('media_id_duplique')

        used_media_ids.add(media_id_lower)



        # Validate output path doesn't collide

        media_path = 'assets/' + media_id + '.png'

        if media_path in used_paths:

            raise ContratInvalide('chemin_collision')

        used_paths.add(media_path)



        # Register and validate media via enregistrer_media (recomputes metadata)

        media_record = enregistrer_media(media_id, contenu, texte_alternatif, droits)



        # Only authorized media

        if media_record['utilisation_autorisee'] is not True:

            raise ContratInvalide('media_non_autorise')



        # Get dimensions from validated PNG

        largeur = media_record['image']['largeur']

        hauteur = media_record['image']['hauteur']



        # Build escaped figure/img/figcaption HTML

        alt_escaped = escape(texte_alternatif)

        figcaption_escaped = escape(texte_alternatif)

        img_html = (

            f'<figure><img src="{escape(media_path)}" alt="{alt_escaped}" '

            f'width="{largeur}" height="{hauteur}" loading="lazy" '

            f'class="media-png">'

            f'<figcaption>{figcaption_escaped}</figcaption></figure>'

        )



        # Group by page for injection

        if page_id not in media_by_page:

            media_by_page[page_id] = []

        media_by_page[page_id].append(img_html)



        # Collect binary and metadata

        fichiers_binaires = {media_path: contenu}

        medias.append(media_record)



    # Inject media into corresponding pages

    for page_id, figures in media_by_page.items():

        html_key = page_id + '.html'

        if html_key not in fichiers_textes:

            raise ContratInvalide('page_id_invalide')

        html = fichiers_textes[html_key]

        # Insert figures before </main>

        insertion = ''.join(figures)

        if '</main>' not in html:

            raise ContratInvalide('structure_invalide')

        fichiers_textes[html_key] = html.replace('</main>', insertion + '</main>', 1)



    # Same responsive rule, served through the stylesheet instead of inline HTML.
    if medias:
        fichiers_textes["assets/style.css"] += "\nimg.media-png{max-width:100%;height:auto;}\n"

    # Prepare binary files dict

    fichiers_binaires = {}

    for media in medias:

        media_path = 'assets/' + media['id'] + '.png'

        # Find the original contenu from placements (match by media_id)

        for placement in placements:

            if placement['media_id'] == media['id']:

                fichiers_binaires[media_path] = placement['contenu']

                break



    return {

        'fichiers_textes': fichiers_textes,

        'fichiers_binaires': fichiers_binaires,

        'medias': medias

    }