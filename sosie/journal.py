"""Journal d'erreurs, journal des générations, filigrane, rapport de diagnostic."""
from __future__ import annotations

import json
import logging
import platform
import sys
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
DOSSIER_JOURNAUX = RACINE / "journaux"
FICHIER_ERREURS = DOSSIER_JOURNAUX / "sosie.log"
FICHIER_GENERATIONS = DOSSIER_JOURNAUX / "generations.jsonl"
def _version() -> str:
    """La version de Sosie, écrite par Sosie.exe après une installation réussie."""
    try:
        return (RACINE / "version_installee.txt").read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return "? (lancé sans Sosie.exe)"


VERSION = _version()

DOSSIER_JOURNAUX.mkdir(exist_ok=True)
log = logging.getLogger("sosie")
if not log.handlers:
    log.setLevel(logging.INFO)
    gestion = RotatingFileHandler(FICHIER_ERREURS, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    gestion.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(gestion)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("[Sosie] %(message)s"))
    log.addHandler(console)

_verrou = threading.Lock()


def noter_generation(type_: str, voix: str, texte: str = "", usage: str = "", fichier: str = "", **extra):
    """Trace locale : quelle voix, quel texte, quand, pour quel usage. Si un son
    circule hors contexte, on peut prouver d'où il vient."""
    ligne = {"le": datetime.now().isoformat(timespec="seconds"), "type": type_, "voix": voix,
             "texte": texte, "usage": usage, "fichier": fichier, **extra}
    with _verrou, open(FICHIER_GENERATIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def purger_journal(voix: str | None = None, jours: int | None = 90) -> int:
    """Retire les lignes d'une voix supprimée, et celles de plus de 90 jours.
    voix=None et jours=None : efface tout le journal."""
    if not FICHIER_GENERATIONS.exists():
        return 0
    from datetime import timedelta
    limite = (datetime.now() - timedelta(days=jours)).isoformat() if jours else None
    with _verrou:
        lignes = FICHIER_GENERATIONS.read_text(encoding="utf-8").splitlines()
        gardees = []
        for l in lignes:
            try:
                d = json.loads(l)
            except json.JSONDecodeError:
                continue
            if voix is None and jours is None:
                continue
            if voix and d.get("voix") == voix:
                continue
            if limite and d.get("le", "") < limite:
                continue
            gardees.append(l)
        FICHIER_GENERATIONS.write_text("\n".join(gardees) + ("\n" if gardees else ""), encoding="utf-8")
    return len(lignes) - len(gardees)


# --------------------------------------------------------------------------- filigrane
_marqueur = None


def filigrane(wav: np.ndarray, sr: int) -> np.ndarray:
    """Filigrane audio invisible de Resemble (Perth). Chatterbox l'applique déjà ;
    on le remet après RVC, le mixage ou le nettoyage, qui peuvent l'effacer.
    La compression (MP3, AAC des vidéos) peut l'affaiblir : c'est un indice
    d'origine, pas une preuve absolue."""
    global _marqueur
    try:
        with _verrou:
            if _marqueur is None:
                import perth
                _marqueur = perth.PerthImplicitWatermarker()
            sortie = _marqueur.apply_watermark(np.asarray(wav, dtype=np.float32), sample_rate=sr)
        sortie = np.asarray(sortie, dtype=np.float32)[: len(wav)]
        if len(sortie) < len(wav):
            sortie = np.pad(sortie, (0, len(wav) - len(sortie)))
        return sortie
    except Exception as e:
        log.warning(f"filigrane non appliqué : {e}")
        return np.asarray(wav, dtype=np.float32)


# --------------------------------------------------------------------------- rapport
def rapport_diagnostic(info_materiel: dict) -> str:
    """Texte à copier-coller dans Discord quand quelqu'un dit « ça marche pas »."""
    def version(module):
        try:
            return __import__(module).__version__
        except Exception:
            return "absent"

    lignes = [
        f"=== Rapport Sosie {VERSION} · {datetime.now():%d/%m/%Y %H:%M} ===",
        f"Windows : {platform.platform()} · Python {platform.python_version()}",
        f"Processeur : {platform.processor() or '?'}",
        "Matériel : " + json.dumps(info_materiel, ensure_ascii=False),
        "Versions : " + ", ".join(f"{m} {version(m)}" for m in
                                  ("torch", "gradio", "transformers", "librosa", "numpy", "sounddevice")),
    ]
    try:
        erreurs = FICHIER_ERREURS.read_text(encoding="utf-8", errors="replace").splitlines()
        dernieres = [l for l in erreurs if " ERROR " in l or " WARNING " in l][-5:]
        bloc = erreurs[-12:] if any(" ERROR " in l for l in erreurs[-12:]) else []
        lignes.append("Derniers avertissements :" + ("\n  " + "\n  ".join(dernieres) if dernieres else " aucun"))
        if bloc:
            lignes.append("Dernière erreur détaillée :\n" + "\n".join(bloc))
    except FileNotFoundError:
        lignes.append("Aucune erreur enregistrée.")
    texte = "\n".join(lignes)
    # Un message Discord est limité à 2000 caractères
    return texte if len(texte) <= 1900 else texte[:1880] + "\n[…coupé]"
