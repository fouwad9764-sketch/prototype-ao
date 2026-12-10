"""Recherche « par le sens » : Mistral transforme chaque fiche en empreinte (embedding),
et on classe les fiches selon la proximité de leur empreinte avec celle de la question.

Les empreintes se calculent au besoin (au moment d'une recherche ou d'une suggestion), par paquets :
une fiche nouvelle ou modifiée est donc prise en compte dès la recherche suivante."""

import hashlib
import json
import math

from noyau import ia

from .models import normaliser

# Au-dessus de ce score (cosinus entre 0 et 1), une fiche peut être « proche par le sens ».
# Les empreintes Mistral de deux textes sans rapport tournent autour de 0,6 à 0,7 : à ajuster
# après les premières vraies recherches. ECART : on écarte aussi ce qui est loin derrière la meilleure.
SEUIL = 0.74
ECART = 0.10


def _cle(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def vecteur(fiche) -> list[float] | None:
    try:
        return json.loads(fiche.empreinte) if fiche.empreinte else None
    except ValueError:
        return None


def mettre_a_jour(fiches) -> int:
    """Calcule les empreintes manquantes ou périmées (texte changé). Renvoie le nombre calculé.

    Lève ia.IAErreur si Mistral ne répond pas."""
    a_faire = [f for f in fiches if f.empreinte_cle != _cle(f.texte_sens()) or not f.empreinte]
    if not a_faire:
        return 0
    vecteurs = ia.empreintes([f.texte_sens() for f in a_faire])
    for f, v in zip(a_faire, vecteurs):
        f.empreinte, f.empreinte_cle = json.dumps(v), _cle(f.texte_sens())
        # update() : ne touche pas à « mis à jour le » ni au journal, ce n'est pas une modification de la fiche.
        type(f).objects.filter(pk=f.pk).update(empreinte=f.empreinte, empreinte_cle=f.empreinte_cle)
    return len(a_faire)


def empreinte_question(texte: str) -> list[float]:
    """Empreinte d'une question ou d'un avis, gardée une heure en mémoire (même avis = pas de nouvel appel)."""
    from django.core.cache import cache

    cle = "sens:" + _cle(texte)
    v = cache.get(cle)
    if v is None:
        v = ia.empreintes([texte])[0]
        cache.set(cle, v, 3600)
    return v


def cosinus(a, b) -> float:
    pa = math.sqrt(sum(x * x for x in a))
    pb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (pa * pb) if pa and pb else 0.0


def mots_exacts(texte: str, q: str) -> int:
    mots = [m for m in normaliser(q).split() if len(m) > 1]
    t = normaliser(texte)
    return sum(1 for m in mots if m in t)


def classer(fiches, q: str, *, limite: int = 30):
    """Classe les fiches pour la question q, par mots exacts ET par le sens.

    Renvoie (resultats, erreur) ; resultats = liste de dicts {fiche, score, mots, sens}.
    Si Mistral ne répond pas, on garde la recherche par mots (erreur dit pourquoi)."""
    fiches = list(fiches)
    erreur = ""
    q_vec = None
    try:
        mettre_a_jour(fiches)
        q_vec = empreinte_question(q)
    except ia.IAErreur as exc:
        erreur = str(exc)
    notes = []
    for f in fiches:
        v = vecteur(f) if q_vec else None
        notes.append((f, mots_exacts(f.texte_sens(), q), cosinus(q_vec, v) if v else 0.0))
    meilleur = max((sc for _, _, sc in notes), default=0.0)
    resultats = []
    for f, mots, score in notes:
        proche = score >= SEUIL and score >= meilleur - ECART
        if mots or proche:
            resultats.append({"fiche": f, "score": score, "mots": mots, "sens": proche and not mots})
    if q_vec:  # le sens d'abord, avec un petit bonus pour chaque mot exact retrouvé
        resultats.sort(key=lambda r: -(r["score"] + 0.05 * r["mots"]))
    else:
        resultats.sort(key=lambda r: -r["mots"])
    return resultats[:limite], erreur


def proches(texte: str, fiches, *, n: int = 5):
    """Les n fiches les plus proches d'un texte (pour les suggestions de l'étape 4)."""
    fiches = list(fiches)
    mettre_a_jour(fiches)
    q_vec = empreinte_question(texte[:6000])
    notes = [(cosinus(q_vec, v), f) for f in fiches if (v := vecteur(f))]
    notes.sort(key=lambda x: -x[0])
    return [(f, s) for s, f in notes[:n] if s >= SEUIL]
