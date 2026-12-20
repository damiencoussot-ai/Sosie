"""Entraînement d'une voix (modèle RVC, avec le code d'Applio) : la voix en direct la plus fidèle.

Sans entraînement, la voix en direct copie un timbre « à la volée » à partir de quelques secondes :
pratique, mais approximatif. Ici, Sosie apprend vraiment la voix à partir de tous les passages
gardés pour elle (10 minutes ou plus conseillées), sur la carte graphique.

Étapes, chacune dans un programme à part (le moteur reste libre, tout est annulable) :
  1. fichiers de base (modèles pré-entraînés, détecteur de hauteur, encodeur), une seule fois ;
  2. découpage du son ; 3. extraction des caractéristiques ; 4. entraînement ; 5. index.
Le modèle final (voix.pth + voix.index) est rangé avec la voix : voix/<nom>/modele/.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from .journal import log
from .moteur import ANNULATION, DOSSIER_VOIX, RACINE, Annule, valider_profil

DOSSIER_APPLIO = RACINE / "applio"
SR_MODELE = 40000
MIN_MINUTES = 3.0          # en dessous, le modèle n'apprend presque rien
CONSEIL_MINUTES = 10.0

# Fichiers de base, pris directement chez Applio (Hugging Face), seulement ceux qui servent
FICHIERS_BASE = [
    ("Resources/pretrained_v2/f0G40k.pth", "rvc/models/pretraineds/hifi-gan/f0G40k.pth"),
    ("Resources/pretrained_v2/f0D40k.pth", "rvc/models/pretraineds/hifi-gan/f0D40k.pth"),
    ("Resources/predictors/rmvpe.pt", "rvc/models/predictors/rmvpe.pt"),
    ("Resources/embedders/contentvec/pytorch_model.bin", "rvc/models/embedders/contentvec/pytorch_model.bin"),
    ("Resources/embedders/contentvec/config.json", "rvc/models/embedders/contentvec/config.json"),
]

QUALITES = {
    "⚡ Rapide (environ 2 fois plus court)": 0.5,
    "✅ Normale (conseillée)": 1.0,
    "💎 Maximale (plus long)": 1.5,
}


# ---------------------------------------------------------------------------- état
def applio_disponible() -> bool:
    return (DOSSIER_APPLIO / "core.py").exists() and (DOSSIER_APPLIO / "rvc" / "train" / "train.py").exists()


def nom_modele(profil: str) -> str:
    """Nom sans accent ni espace pour les dossiers d'Applio."""
    a = unicodedata.normalize("NFKD", profil).encode("ascii", "ignore").decode()
    return "sosie_" + (re.sub(r"[^A-Za-z0-9]+", "_", a).strip("_").lower() or "voix")


def dossier_modele(profil: str) -> Path:
    return DOSSIER_VOIX / profil / "modele"


def modele_entraine(profil: str) -> dict | None:
    """Le modèle entraîné de cette voix, s'il est complet."""
    try:
        fiche = json.loads((dossier_modele(profil) / "modele.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    pth = dossier_modele(profil) / "voix.pth"
    if not pth.exists():
        return None
    index = dossier_modele(profil) / "voix.index"
    return {**fiche, "pth": str(pth), "index": str(index) if index.exists() else ""}


def donnees(profil: str) -> tuple[list[Path], float]:
    """Les passages gardés pour cette voix (déjà nettoyés par l'analyse) et leur durée totale en secondes."""
    import soundfile as sf
    fichiers = sorted((DOSSIER_VOIX / profil / "extraits").glob("*.wav"))
    total = 0.0
    for f in fichiers:
        try:
            total += sf.info(str(f)).duration
        except Exception:
            pass
    return fichiers, total


def epoques(minutes: float, facteur: float) -> int:
    """Nombre de passages d'apprentissage : plus il y a de son, moins il en faut."""
    base = 300 if minutes <= 5 else 250 if minutes <= 10 else 200 if minutes <= 20 else 150
    return int(max(40, min(500, round(base * facteur / 10) * 10)))


def carte() -> dict:
    """Carte graphique et réglages d'entraînement adaptés à sa mémoire."""
    try:
        import torch
        if torch.cuda.is_available():
            vram = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
            return {"gpu": "0", "vram": vram, "nom": torch.cuda.get_device_name(0),
                    "batch": 16 if vram >= 20 else 8 if vram >= 10 else 4,
                    "cache_gpu": vram >= 16}
    except Exception as e:
        log.warning(f"entraînement : carte graphique non utilisable ({e})")
    return {"gpu": "-", "vram": 0.0, "nom": "processeur", "batch": 4, "cache_gpu": False}


def etat(profil: str) -> str:
    """Résumé affiché dans Sosie pour une voix."""
    if not profil:
        return ""
    m = modele_entraine(profil)
    _, total = donnees(profil)
    minutes = total / 60
    if m:
        txt = (f"✅ **Voix entraînée** le {m.get('le', '?')} ({m.get('epoques', '?')} passages, "
               f"{m.get('minutes', 0):.1f} min de son). La voix en direct l'utilise automatiquement.")
        if minutes > m.get("minutes", 0) + 2:
            txt += (f"\n\n➕ Tu as maintenant {minutes:.1f} min de son pour cette voix : "
                    "un nouvel entraînement la rendra encore plus fidèle.")
        return txt
    if minutes < MIN_MINUTES:
        return (f"⏳ **{minutes:.1f} min de son** pour cette voix : il en faut au moins {MIN_MINUTES:.0f} "
                f"(idéal : {CONSEIL_MINUTES:.0f} ou plus). Ajoute des enregistrements dans 🎤 Voix "
                "(écoute Discord, vocaux) en gardant le même prénom.")
    conseil = "" if minutes >= CONSEIL_MINUTES else (
        f" Pour un résultat vraiment fidèle, vise {CONSEIL_MINUTES:.0f} min ou plus.")
    return f"🎓 **{minutes:.1f} min de son** disponibles : prête à être entraînée.{conseil}"


# ---------------------------------------------------------------------------- exécution
def _environnement() -> dict:
    (DOSSIER_APPLIO / "donnees").mkdir(exist_ok=True)
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
            "APPLIO_ROOT": str(DOSSIER_APPLIO), "APPLIO_LOGS_DIR": str(DOSSIER_APPLIO / "logs"),
            "APPLIO_CONFIG_DIR": str(DOSSIER_APPLIO / "donnees"), "MPLBACKEND": "Agg"}


def _tuer(p: subprocess.Popen):
    """L'entraînement lance ses propres programmes : on arrête toute la famille."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=30)
        else:
            p.kill()
    except Exception as e:
        log.warning(f"arrêt de l'entraînement : {e}")
        try:
            p.kill()
        except Exception:
            pass


def _lancer(cmd: list[str], etape: str, sur_ligne=None, delai: float = 6 * 3600) -> str:
    """Lance une étape, lit sa sortie ligne par ligne (avancement), s'arrête sur « Annuler ».
    Renvoie la sortie ; lève une erreur claire avec les dernières lignes si l'étape échoue."""
    log.info(f"entraînement, {etape} : {' '.join(map(str, cmd[1:4]))}…")
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    p = subprocess.Popen([str(c) for c in cmd], cwd=DOSSIER_APPLIO, env=_environnement(),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", **options)
    lignes: list[str] = []

    def lire():
        for brute in p.stdout:
            # tqdm écrit des « \r » : chaque morceau compte comme une ligne
            for l in brute.replace("\r", "\n").split("\n"):
                l = l.strip()
                if not l:
                    continue
                lignes.append(l)
                del lignes[:-300]
                if sur_ligne:
                    try:
                        sur_ligne(l)
                    except Exception:
                        pass
    lecteur = threading.Thread(target=lire, daemon=True)
    lecteur.start()
    debut = time.time()
    while p.poll() is None:
        if ANNULATION.is_set():
            _tuer(p)
            raise Annule()
        if time.time() - debut > delai:
            _tuer(p)
            raise RuntimeError(f"{etape} : beaucoup trop long, arrêté.")
        time.sleep(0.3)
    lecteur.join(5)
    sortie = "\n".join(lignes)
    if p.returncode != 0:
        log.error(f"entraînement, {etape} en échec (code {p.returncode}) :\n" + "\n".join(lignes[-40:]))
        raise RuntimeError(f"{etape} a échoué. Envoie le rapport d'erreur (❔ Aide) : "
                           f"« {lignes[-1] if lignes else 'aucun message'} »")
    return sortie


def telecharger_base(progression=None):
    """Fichiers de base (≈ 650 Mo), une seule fois : copiés depuis le cache Hugging Face de Sosie."""
    from huggingface_hub import hf_hub_download
    manquants = [(s, c) for s, c in FICHIERS_BASE
                 if not ((DOSSIER_APPLIO / c).exists() and (DOSSIER_APPLIO / c).stat().st_size > 0)]
    for k, (source, cible) in enumerate(manquants):
        if ANNULATION.is_set():
            raise Annule()
        if progression:
            progression(k / max(1, len(manquants)),
                        f"Téléchargement des fichiers de base ({k + 1}/{len(manquants)}), une seule fois")
        chemin = hf_hub_download("IAHispano/Applio", source)
        destination = DOSSIER_APPLIO / cible
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporaire = destination.with_suffix(destination.suffix + ".part")
        shutil.copyfile(chemin, temporaire)
        os.replace(temporaire, destination)


def entrainer(profil: str, qualite: str, progression=None) -> str:
    """Entraîne la voix et range le modèle avec elle. progression(fraction, texte)."""
    valider_profil(profil)
    if not applio_disponible():
        raise ValueError("Le module d'entraînement n'est pas installé : relance l'installation de Sosie "
                         "(❔ Aide → Réparer l'installation).")
    fichiers, total = donnees(profil)
    minutes = total / 60
    if minutes < MIN_MINUTES:
        raise ValueError(f"Seulement {minutes:.1f} min de son pour « {profil} » : il en faut au moins "
                         f"{MIN_MINUTES:.0f} (idéal {CONSEIL_MINUTES:.0f}). Ajoute des enregistrements "
                         "dans 🎤 Voix avec le même prénom.")
    avance = progression or (lambda x, d="": None)
    c = carte()
    nb_epoques = epoques(minutes, QUALITES.get(qualite, 1.0))
    nom = nom_modele(profil)
    experience = DOSSIER_APPLIO / "logs" / nom
    jeu = DOSSIER_APPLIO / "datasets" / nom
    python = sys.executable
    t0 = time.time()
    log.info(f"entraînement de « {profil} » : {minutes:.1f} min de son, {nb_epoques} passages, "
             f"sur {c['nom']} (lots de {c['batch']})")

    # 1. fichiers de base
    avance(0.0, "Préparation de l'entraînement")
    telecharger_base(lambda x, d: avance(0.04 * x, d))

    # 2. jeu de données propre (un entraînement précédent est effacé : on repart de tout le son)
    for d in (experience, jeu):
        shutil.rmtree(d, ignore_errors=True)
    jeu.mkdir(parents=True)
    for f in fichiers:
        shutil.copy(f, jeu / f.name)
    coeurs = max(1, min(8, (os.cpu_count() or 4) - 2))
    avance(0.05, "Découpage du son")
    _lancer([python, "rvc/train/preprocess/preprocess.py", experience, jeu, SR_MODELE, coeurs,
             "Automatic", False, 3.0, 0.3, "post"], "découpage du son")

    # 3. caractéristiques (hauteur + contenu de la parole)
    avance(0.12, "Analyse de la voix (hauteur, timbre)")
    _lancer([python, "rvc/train/extract/extract.py", experience, "rmvpe", coeurs, c["gpu"], SR_MODELE,
             "contentvec", "None", 2], "analyse de la voix")

    # 4. entraînement : la sortie annonce chaque passage terminé (« epoch=N »)
    base_g = DOSSIER_APPLIO / FICHIERS_BASE[0][1]
    base_d = DOSSIER_APPLIO / FICHIERS_BASE[1][1]
    fait = {"n": 0}

    def suivre(ligne: str):
        m = re.search(r"\|\s*epoch=(\d+)\s*\|", ligne)
        if m and ligne.startswith(nom):
            fait["n"] = max(fait["n"], int(m.group(1)))
            avance(0.25 + 0.68 * fait["n"] / nb_epoques,
                   f"Entraînement : passage {fait['n']}/{nb_epoques} sur {c['nom']}")
    avance(0.25, f"Entraînement : passage 0/{nb_epoques} sur {c['nom']}")
    _lancer([python, "rvc/train/train.py", nom, nb_epoques, nb_epoques, base_g, base_d, c["gpu"], c["batch"],
             SR_MODELE, True, False, c["cache_gpu"], False, "HiFi-GAN", False], "entraînement", sur_ligne=suivre,
            delai=12 * 3600)

    # 5. index (aide le modèle à retrouver le timbre exact)
    avance(0.94, "Création de l'index de la voix")
    _lancer([python, "rvc/train/process/extract_index.py", experience, "Auto"], "index de la voix")

    finaux = sorted(experience.glob(f"{nom}_*e_*s.pth"), key=lambda p: p.stat().st_mtime)
    if not finaux:
        raise RuntimeError("L'entraînement s'est terminé sans produire de modèle. Envoie le rapport d'erreur.")
    cible = dossier_modele(profil)
    if cible.exists():
        shutil.rmtree(cible)
    cible.mkdir(parents=True)
    shutil.copy(finaux[-1], cible / "voix.pth")
    index = experience / f"{nom}.index"
    if index.exists():
        shutil.copy(index, cible / "voix.index")
    duree = time.time() - t0
    (cible / "modele.json").write_text(json.dumps({
        "le": datetime.now().strftime("%d/%m/%Y"), "epoques": nb_epoques, "minutes": round(minutes, 2),
        "carte": c["nom"], "duree_s": round(duree), "qualite": qualite, "taux_echantillonnage": SR_MODELE,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    # les gros fichiers intermédiaires (plusieurs centaines de Mo) ne servent plus
    for d in (experience, jeu):
        shutil.rmtree(d, ignore_errors=True)
    avance(1.0, "Terminé")
    log.info(f"entraînement de « {profil} » terminé en {duree / 60:.0f} min")
    return (f"✅ Voix « {profil} » entraînée en {duree / 60:.0f} min ({nb_epoques} passages, "
            f"{minutes:.1f} min de son). La voix en direct l'utilise maintenant automatiquement.")
