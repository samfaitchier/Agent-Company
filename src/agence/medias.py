"""Strict PNG intake and declared rights, with bounded decompression.

Only static 8-bit RGB/RGBA PNG with IHDR/IDAT/IEND is accepted. This is a
restricted application profile, not a full PNG decoder, image/rights judgment
or support for JPEG/WebP/SVG. Originals are not modified or stored implicitly.
Reference: W3C PNG Third Edition, chapters5,9,10,11.
"""
import hashlib
import struct
import zlib
from .contrats import ContratInvalide, enveloppe, identifiant, texte, empreinte

SIGNATURE=b'\x89PNG\r\n\x1a\n'
MAX_FILE=5*1024*1024
MAX_PIXELS=4*1024*1024


def inspecter_png(contenu):
    if type(contenu) is not bytes or not 8 <= len(contenu) <= MAX_FILE or not contenu.startswith(SIGNATURE):
        raise ContratInvalide('png_invalide')
    pos=8; header=None; compressed=[]; ended=False; chunks=0
    while pos < len(contenu):
        chunks += 1
        if chunks > 1024 or pos+12 > len(contenu): raise ContratInvalide('png_invalide')
        length=struct.unpack('>I', contenu[pos:pos+4])[0]
        kind=contenu[pos+4:pos+8]; end=pos+12+length
        if length > MAX_FILE or end > len(contenu): raise ContratInvalide('png_invalide')
        data=contenu[pos+8:pos+8+length]
        crc=struct.unpack('>I', contenu[pos+8+length:end])[0]
        if zlib.crc32(kind+data)&0xffffffff != crc: raise ContratInvalide('png_crc_invalide')
        if kind==b'IHDR':
            if header is not None or pos!=8 or length!=13: raise ContratInvalide('png_invalide')
            width,height,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',data)
            if (not 1 <= width <= 4096 or not 1 <= height <= 4096 or width*height > MAX_PIXELS
                    or depth!=8 or color not in (2,6) or (compression,filtering,interlace)!=(0,0,0)):
                raise ContratInvalide('profil_png_non_pris_en_charge')
            header=(width,height,3 if color==2 else 4)
        elif kind==b'IDAT':
            if header is None: raise ContratInvalide('png_invalide')
            compressed.append(data)
        elif kind==b'IEND':
            if length or header is None or not compressed or end!=len(contenu): raise ContratInvalide('png_invalide')
            ended=True;pos=end;break
        else:
            # Reject ancillary metadata rather than silently stripping EXIF/text.
            raise ContratInvalide('profil_png_non_pris_en_charge')
        pos=end
    if not ended: raise ContratInvalide('png_invalide')
    width,height,channels=header; row=1+width*channels; expected=row*height
    try:
        decoder=zlib.decompressobj()
        raw=decoder.decompress(b''.join(compressed),expected+1)
    except zlib.error: raise ContratInvalide('png_compression_invalide') from None
    if len(raw)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ContratInvalide('png_compression_invalide')
    if any(raw[i] > 4 for i in range(0,len(raw),row)): raise ContratInvalide('png_filtre_invalide')
    return {'largeur':width,'hauteur':height,'canaux':channels,'mime':'image/png',
            'taille':len(contenu),'sha256':hashlib.sha256(contenu).hexdigest(),
            'rendu_visuel_verifie':False,'profil':'png_rgb_rgba_8_sans_metadata'}


def enregistrer_media(media_id,contenu,texte_alternatif,droits):
    identifiant(media_id);texte(texte_alternatif,500)
    enveloppe(droits,{'titulaire','licence','source','autorisation'})
    for key in ('titulaire','licence','source'):texte(droits[key],2000)
    if type(droits['autorisation']) is not bool: raise ContratInvalide('droits_invalides')
    info=inspecter_png(contenu)
    from copy import deepcopy
    result={'id':media_id,'chemin':'assets/'+media_id+'.png','alt':texte_alternatif,
        'image':info,'droits':deepcopy(droits),'utilisation_autorisee':droits['autorisation'],
        'droits_verifies_exterieurement':False}
    result['media_sha256']=empreinte(result)
    return result
