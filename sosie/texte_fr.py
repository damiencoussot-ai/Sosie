"""Préparation du texte français avant la synthèse.

Les modèles lisent mal les chiffres, les heures, les symboles et l'argot.
On réécrit tout en toutes lettres, et on applique le dictionnaire de
prononciation de l'utilisateur (prononciations.json).
"""
import json
import re
import unicodedata
from pathlib import Path

from num2words import num2words

RACINE = Path(__file__).resolve().parent.parent
FICHIER_PRONONCIATIONS = RACINE / "prononciations.json"

ABREVIATIONS = {
    r"\bM\.\s": "Monsieur ",
    r"\bMme\b": "Madame",
    r"\bMlle\b": "Mademoiselle",
    r"\bDr\b\.?": "Docteur",
    r"\betc\.": "et cetera",
    r"\bcàd\b": "c'est-à-dire",
    r"\bvs\b": "contre",
}

SYMBOLES = {
    "%": " pour cent",
    "€": " euros",
    "$": " dollars",
    "&": " et ",
    "+": " plus ",
    "=": " égale ",
    "@": " arobase ",
}


def charger_prononciations() -> dict:
    try:
        return json.loads(FICHIER_PRONONCIATIONS.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _nombre(n: str) -> str:
    return num2words(int(n), lang="fr")


def normaliser(texte: str, prononciations: dict | None = None) -> str:
    t = unicodedata.normalize("NFC", texte or "").strip()

    # 1. Dictionnaire de l'utilisateur (mots entiers, insensible à la casse)
    for mot, dit in (prononciations if prononciations is not None else charger_prononciations()).items():
        t = re.sub(rf"(?<!\w){re.escape(mot)}(?!\w)", dit, t, flags=re.IGNORECASE)

    for motif, remplacement in ABREVIATIONS.items():
        t = re.sub(motif, remplacement, t)

    # 2. Heures : 20h30 -> vingt heures trente, 8h -> huit heures
    t = re.sub(
        r"\b(\d{1,2})\s?h\s?(\d{2})?\b",
        lambda m: f"{_nombre(m.group(1))} heure{'s' if int(m.group(1)) > 1 else ''}"
        + (f" {_nombre(m.group(2))}" if m.group(2) and m.group(2) != "00" else ""),
        t,
    )

    # 3. Ordinaux : 1er, 1re, 2e, 3ème
    t = re.sub(r"\b1(er|re)\b", lambda m: "premier" if m.group(1) == "er" else "première", t)
    t = re.sub(r"\b(\d+)(e|è|ème|eme)\b", lambda m: num2words(int(m.group(1)), lang="fr", to="ordinal"), t)

    # 4. Décimaux et grands nombres : 3,5 ; 1 000 ; 1.000
    t = re.sub(r"(\d)[ \u202f\u00a0.](?=\d{3}\b)", r"\1", t)
    t = re.sub(r"\b(\d+),(\d+)\b", lambda m: f"{_nombre(m.group(1))} virgule {_nombre(m.group(2))}", t)

    # 5. Symboles puis nombres restants
    for s, mot in SYMBOLES.items():
        t = t.replace(s, mot)
    t = re.sub(r"\d+", lambda m: _nombre(m.group(0)), t)

    return re.sub(r"\s+", " ", t).strip()


def mots(texte: str) -> list[str]:
    """Liste de mots comparables (sans accents, ponctuation ni casse)."""
    t = texte.lower().replace("œ", "oe").replace("æ", "ae")
    t = unicodedata.normalize("NFD", t)
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = t.replace("-", " ").replace("'", " ").replace("’", " ")
    return re.findall(r"[a-z]+", t)


def pause_apres(phrase: str) -> float:
    """Silence naturel après une phrase, selon sa fin (avant : toujours 0,28 s, effet « lecture »)."""
    fin = phrase.rstrip()[-1:] if phrase.strip() else ""
    return {"…": 0.55, "?": 0.42, "!": 0.36, ".": 0.38, ",": 0.18, ";": 0.3, ":": 0.3}.get(fin, 0.25)


def decouper_phrases(texte: str, min_car: int = 25) -> list[str]:
    """Coupe un texte long en phrases. Les modèles perdent en naturel au-delà
    d'une vingtaine de mots : on génère chaque phrase à part, puis on assemble.
    Les morceaux trop courts sont rattachés au suivant."""
    morceaux = [m.strip() for m in re.split(r"(?<=[.!?…])\s+", texte.strip()) if m.strip()]
    phrases: list[str] = []
    tampon = ""
    for m in morceaux:
        tampon = f"{tampon} {m}".strip()
        if len(tampon) >= min_car:
            phrases.append(tampon)
            tampon = ""
    if tampon:
        if phrases and len(tampon) < min_car:
            phrases[-1] = f"{phrases[-1]} {tampon}"
        else:
            phrases.append(tampon)
    return phrases or [texte.strip()]
