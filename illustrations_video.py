"""Illustrations locales et paramètres de mouvement, sans requête réseau."""
import hashlib
import io
import math


def separer_scene(scene):
    if ' | ' in scene:
        texte, source = scene.rsplit(' | ', 1)
        if source.startswith(('ia:', 'fichier:', 'https://', 'http://')):
            return texte.strip(), source.strip()
    return scene, ''


def facteur_zoom(t, duree, index=0):
    progression = max(0.0, min(float(t) / max(float(duree), 0.1), 1.0))
    return 1.0 + 0.08 * (progression if index % 2 == 0 else 1 - progression)


def illustrer_scene(texte, largeur=720, hauteur=1280, image_octets=None):
    from PIL import Image, ImageDraw, ImageOps
    if image_octets is not None:
        with Image.open(io.BytesIO(image_octets)) as originale:
            if originale.width * originale.height > 25_000_000:
                raise ValueError('Image trop grande (25 mégapixels maximum).')
            return ImageOps.fit(originale.convert('RGB'), (largeur, hauteur))
    # Illustration graphique abstraite locale, pas une image photoréaliste générée par IA.
    graine = hashlib.sha256(texte.encode()).digest()
    image = Image.new('RGB', (largeur, hauteur))
    d = ImageDraw.Draw(image)
    teinte = (35 + graine[0] % 70, 35 + graine[1] % 70, 70 + graine[2] % 90)
    for y in range(hauteur):
        facteur = 0.5 + 0.5 * y / hauteur
        d.line((0, y, largeur, y), fill=tuple(int(c * facteur) for c in teinte))
    soleil = (largeur * .7, hauteur * .25)
    rayon = largeur * .18
    d.ellipse((soleil[0]-rayon, soleil[1]-rayon, soleil[0]+rayon, soleil[1]+rayon), fill=(250, 195, 110))
    for couche in range(3):
        points = [(0, hauteur)]
        for x in range(0, largeur + 1, 12):
            y = hauteur * (.48 + couche * .13) + math.sin(x / largeur * 7 + couche + graine[3] / 50) * hauteur * .07
            points.append((x, y))
        points.append((largeur, hauteur))
        d.polygon(points, fill=(35 + couche * 15, 85 + couche * 20, 100 + couche * 15))
    return image
