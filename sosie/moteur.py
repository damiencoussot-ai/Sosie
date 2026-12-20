"""Moteur de Sosie.

Voix :   fichiers (audio OU vidéo) -> conversion -> isolation (jeu, musique,
         bruits) -> découpage -> vérification Whisper -> regroupement par
         personne -> tu choisis ton ami -> profil.
Phrase : texte -> découpage en phrases -> Chatterbox (plusieurs prises,
         références qui tournent) -> RVC (optionnel) -> nettoyage -> notation
         -> meilleure prise -> assemblage.
"""
from __future__ import annotations

import difflib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import astuple, dataclass, asdict
from datetime import datetime
from pathlib import Path

import librosa
import numpy as np
import pyloudnorm
import soundfile as sf
import torch

from .journal import VERSION as VERSION_REPERE, filigrane, log, noter_generation
from .texte_fr import decouper_phrases, mots, normaliser, pause_apres

RACINE = Path(__file__).resolve().parent.parent
DOSSIER_VOIX = RACINE / "voix"
DOSSIER_PADS = RACINE / "pads"
FICHIER_CONFIG = RACINE / "config.json"
PYTHON_ISOLATION = RACINE / "env_isolation" / "Scripts" / "python.exe"
# présent si la carte graphique s'est figée pendant une isolation : le processeur est alors utilisé
ISOLATION_CPU_FORCEE = RACINE / "isolation_processeur.txt"
# présent si l'isolation se fige même sur le processeur : l'analyse se fait sans elle, tout de suite
ISOLATION_EN_PANNE = RACINE / "isolation_en_panne.txt"


# bouton « ⏹ Annuler » : les longues opérations le vérifient souvent et s'arrêtent proprement
ANNULATION = threading.Event()


class Annule(ValueError):
    """L'utilisateur a annulé. ValueError : Sosie l'affiche comme un message, pas comme une panne."""

    def __init__(self):
        super().__init__("⏹ Annulé.")


def verifier_annulation():
    if ANNULATION.is_set():
        raise Annule()


class IsolationImpossible(Exception):
    """L'isolation ne répond pas sur ce PC : l'analyse continue sans elle."""


def _repere_valable(repere: Path) -> bool:
    """Un repère « carte figée » ou « isolation en panne » ne vaut que pour la version qui l'a écrit :
    après une mise à jour de Sosie (qui peut corriger la cause), on réessaie."""
    try:
        return repere.exists() and repere.read_text(encoding="utf-8").startswith(f"[{VERSION_REPERE}]")
    except OSError:
        return False


def _poser_repere(repere: Path, texte: str):
    try:
        repere.write_text(f"[{VERSION_REPERE}] {texte}\n", encoding="utf-8")
    except OSError as e:
        log.warning(f"repère {repere.name} non écrit : {e}")

SR_SOURCE = 44100          # qualité de stockage des extraits (aussi pour RVC)
SR_SORTIE = 44100          # qualité des sons de la soundboard
LUFS_CIBLE = -16.0
DUREE_REFERENCE = 10.0
NB_REFERENCES = 3
SEUIL_INTELLIGIBILITE = 0.85
SEG_MIN, SEG_MAX = 0.8, 12.0
EXTENSIONS_VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".m4v", ".ts", ".wmv"}


# ==========================================================================
# Outils
# ==========================================================================
def choisir_appareil() -> str:
    # Les builds ROCm de PyTorch (cartes AMD) passent par l'API "cuda".
    return "cuda" if torch.cuda.is_available() else "cpu"


def diagnostic() -> dict:
    info = {
        "torch": torch.__version__,
        "rocm": getattr(torch.version, "hip", None),
        "cuda_nvidia": getattr(torch.version, "cuda", None),
        "gpu_disponible": torch.cuda.is_available(),
        "appareil": choisir_appareil(),
        "isolation_installee": isolation_disponible(),
    }
    if torch.cuda.is_available():
        info["gpu"] = torch.cuda.get_device_name(0)
        info["vram_go"] = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
    return info


def config() -> dict:
    try:
        return json.loads(FICHIER_CONFIG.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def isolation_disponible() -> bool:
    return PYTHON_ISOLATION.exists()


def _slug(texte: str, n: int = 40) -> str:
    return "-".join(mots(texte))[:n].strip("-") or "son"


def _executer(cmd: list[str], delai: float = 900, env_sup: dict | None = None, **kw) -> subprocess.CompletedProcess:
    """Lance un programme sans planter sur un accent, et sans jamais bloquer
    Sosie : au-delà du délai, le programme est arrêté et l'étape échoue proprement."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **(env_sup or {})}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=delai, **kw)
    except subprocess.TimeoutExpired:
        log.error(f"délai dépassé ({delai:.0f} s) : {Path(cmd[0]).name} {' '.join(map(str, cmd[1:3]))}")
        return subprocess.CompletedProcess(cmd, 124, "", f"Délai dépassé ({delai:.0f} s)")


def nettoyer_temporaires(heures: float = 24) -> int:
    """Efface les dossiers de travail de Sosie de plus de 24 h (analyses,
    prises, conversions, enregistrements) pour ne pas remplir le disque."""
    limite = time.time() - heures * 3600
    n = 0
    racine_temp = Path(tempfile.gettempdir()).resolve()
    dossiers = list(racine_temp.glob("sosie_*"))
    gradio = Path(os.environ.get("GRADIO_TEMP_DIR") or racine_temp / "gradio").resolve()
    # Le cache Gradio n'est nettoyé que s'il est dans le dossier temporaire de Sosie
    if gradio.is_dir() and (gradio.parent == racine_temp or racine_temp in gradio.parents):
        dossiers += [d for d in gradio.iterdir() if d.is_dir()]      # fichiers déposés dans l'interface
    for d in dossiers:
        try:
            d_reel = d.resolve()
            # Jamais en dehors du dossier temporaire (raccourcis, liens), jamais de fichier récent
            if not (d_reel.parent == racine_temp or racine_temp in d_reel.parents):
                continue
            if d.is_dir() and not d.is_symlink() and d.stat().st_mtime < limite:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


def convertir(fichier: str, dossier: Path) -> Path:
    """N'importe quel audio ou vidéo (mp4, mkv, mp3, ogg Discord…) -> WAV mono 44,1 kHz."""
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / f"{len(list(dossier.glob('*.wav'))):03d}_{_slug(Path(fichier).stem, 30)}.wav"
    r = _executer([_ffmpeg(), "-y", "-loglevel", "error", "-i", str(fichier), "-vn", "-ac", "1",
                   "-ar", str(SR_SOURCE), str(cible)], delai=600)
    if r.returncode != 0 or not cible.exists():
        raise ValueError(f"Impossible de lire « {Path(fichier).name} » : {r.stderr.strip()[-200:]}")
    return cible


def _executer_suivi(cmd: list[str], delai: float, durees: list[float], progression,
                    bloque_apres: float | None = None, env_sup: dict | None = None,
                    **kw) -> subprocess.CompletedProcess:
    """Comme _executer, mais lit les lignes « PROGRES fait total » d'isoler.py pour faire avancer la barre
    en continu : entre deux lignes, l'avancement est estimé au temps passé, d'après la vitesse mesurée.
    bloque_apres : si l'avancement ne bouge plus pendant ce temps (pilote de carte graphique figé),
    le programme est arrêté et le code 125 renvoyé, pour un nouvel essai sur le processeur."""
    import queue as _queue
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **(env_sup or {})}
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env, **kw)
    lignes: _queue.Queue = _queue.Queue()
    sortie, erreurs = [], []

    def lire(flux, garde):
        for l in flux:
            garde.append(l)
            lignes.put(l)
    fils = [threading.Thread(target=lire, args=(p.stdout, sortie), daemon=True),
            threading.Thread(target=lire, args=(p.stderr, erreurs), daemon=True)]
    for f in fils:
        f.start()
    debut = time.time()
    n_fichiers = max(1, len(durees))
    poids = [d / max(1e-6, sum(durees)) for d in durees] or [1.0]   # un fichier long compte plus
    fait, total, debut_travail = 0, 0, time.time()
    derniere_avancee = time.time()
    sur_carte = None
    while True:
        try:
            l = lignes.get(timeout=1.0)
            if l.startswith("PROGRES"):
                morceaux = l.split()
                fait, total = int(morceaux[1]), int(morceaux[2])
                debut_travail = derniere_avancee = time.time()
            elif "calcul sur :" in l:
                sur_carte = "carte graphique" in l
        except _queue.Empty:
            pass
        if p.poll() is not None and lignes.empty():
            break
        if ANNULATION.is_set():
            p.kill()
            log.info("isolation annulée")
            return subprocess.CompletedProcess(cmd, 130, "".join(sortie), "annulé")
        if bloque_apres and time.time() - derniere_avancee > bloque_apres:
            p.kill()
            # les dernières lignes contiennent l'endroit exact où Python est bloqué (faulthandler)
            log.error(f"isolation figée depuis {bloque_apres:.0f} s :\n" + "".join(erreurs)[-2500:])
            return subprocess.CompletedProcess(cmd, 125, "".join(sortie), "".join(erreurs))
        if time.time() - debut > delai:
            p.kill()
            log.error(f"délai dépassé ({delai:.0f} s) : isolation : " + "".join(erreurs)[-600:].replace("\n", " | "))
            return subprocess.CompletedProcess(cmd, 124, "".join(sortie), f"Délai dépassé ({delai:.0f} s)")
        if total:
            # part déjà faite (pondérée par la durée des fichiers) + estimation du travail en cours
            etapes = total // n_fichiers
            fait_pond = sum(poids[i % n_fichiers] for i in range(fait)) / max(1, etapes)
            ecoule = time.time() - debut
            vitesse = ecoule / fait_pond if fait_pond > 0 else None      # secondes pour tout le travail
            courant = poids[fait % n_fichiers] / max(1, etapes) if fait < total else 0
            if vitesse:
                en_cours = min(0.95 * courant, (time.time() - debut_travail) / vitesse)
                reste = max(0, vitesse * (1 - fait_pond - en_cours))
                temps = (f"environ {reste / 60:.0f} min restantes" if reste >= 90
                         else f"environ {max(5, round(reste / 5) * 5):.0f} s restantes")
            else:
                en_cours = min(0.9 * courant, (time.time() - debut_travail) / (60 + sum(durees) * 0.3) * courant)
                temps = "calcul du temps restant…"
            ou = " · sur ta carte graphique" if sur_carte else (" · sur le processeur" if sur_carte is False else "")
            progression(min(0.99, fait_pond + en_cours),
                        f"Isolation de la voix (son du jeu, musique){ou} · {temps}")
    for f in fils:
        f.join(timeout=5)
    return subprocess.CompletedProcess(cmd, p.returncode, "".join(sortie), "".join(erreurs))


def isoler(wavs: list[Path], dossier: Path, progression=None) -> list[tuple[Path, Path | None]]:
    """Pour chaque fichier : (voix seule, fond sans voix). Sans le module
    d'isolation, on renvoie le fichier tel quel et pas de fond.
    progression(part de 0 à 1, texte) : avancement en direct (pourcentage, temps restant)."""
    if not isolation_disponible():
        return [(w, None) for w in wavs]
    # 2 passes ; sur le processeur c'est long : on laisse 6 fois la durée du son
    # (une vidéo d'1 h -> 6 h maximum), et 30 min au moins.
    durees = [sf.info(str(w)).duration for w in wavs]
    duree = sum(durees)
    cmd = [str(PYTHON_ISOLATION), str(RACINE / "isoler.py"), str(dossier), *map(str, wavs)]
    # Carte graphique (DirectML) d'abord, sauf si elle s'est déjà figée sur ce PC. Un pilote qui se fige
    # ne lève aucune erreur : on surveille l'avancement, et sans nouvelle on repart sur le processeur.
    cpu = {"SOSIE_ISOLATION_CPU": "1"}
    if _repere_valable(ISOLATION_EN_PANNE):
        raise IsolationImpossible("déjà en panne sur ce PC")
    carte_ok = not _repere_valable(ISOLATION_CPU_FORCEE)
    if progression:
        # sans avancement pendant ce temps, l'isolation est considérée comme figée
        r = _executer_suivi(cmd, max(1800, 6 * duree), durees, progression, cwd=RACINE,
                            bloque_apres=(150 + 2 * max(durees)) if carte_ok else (300 + 4 * max(durees)),
                            env_sup=None if carte_ok else cpu)
        if r.returncode == 125 and carte_ok:
            _poser_repere(ISOLATION_CPU_FORCEE, "La carte graphique s'est figée pendant l'isolation : processeur.")
            log.warning("isolation : la carte graphique ne répond pas, nouvel essai sur le processeur "
                        "(retenu jusqu'à la prochaine version)")
            progression(0.0, "La carte graphique ne répond pas : je recommence sur le processeur")
            r = _executer_suivi(cmd, max(1800, 6 * duree), durees, progression, cwd=RACINE, env_sup=cpu,
                                bloque_apres=300 + 4 * max(durees))
        if r.returncode == 125:
            _poser_repere(ISOLATION_EN_PANNE, "L'isolation se fige aussi sur le processeur : analyse sans elle.")
            log.error("isolation figée aussi sur le processeur : analyses sans isolation jusqu'à la prochaine version")
            raise IsolationImpossible("figée sur la carte graphique et sur le processeur")
    else:
        r = _executer(cmd, delai=max(1800, 6 * duree), cwd=RACINE, env_sup=None if carte_ok else cpu)
    if r.returncode == 130:
        raise Annule()
    if r.returncode == 124:
        raise ValueError(f"L'isolation de la voix a pris trop de temps ({duree/60:.0f} min de son). "
                         "Découpe la vidéo en morceaux de 10 à 20 minutes, ou décoche « Retirer le son du jeu ».")
    try:
        corr = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        log.error("isolation impossible : " + r.stderr[-800:])
        return [(w, None) for w in wavs]
    sortie = []
    for w in wavs:
        c = corr.get(str(w)) or {}
        sortie.append((Path(c.get("voix") or w), Path(c["fond"]) if c.get("fond") else None))
    return sortie


def hauteur_mediane(wav: np.ndarray, sr: int) -> float | None:
    """Hauteur moyenne de la voix (Hz) : ~85-155 homme, ~165-255 femme."""
    try:
        wav = librosa.resample(wav[: sr * 30], orig_sr=sr, target_sr=16000)
        f0, voise, _ = librosa.pyin(wav, fmin=60, fmax=500, sr=16000, frame_length=1024)
        f0 = f0[voise & ~np.isnan(f0)]
        return float(np.median(f0)) if len(f0) > 20 else None
    except Exception:
        return None


def zones_de_parole(audio: np.ndarray, sr: int, top_db: float = 35, ecart_max: float = 0.3) -> list[list[int]]:
    """Passages de parole. Les micro-pauses entre syllabes ou entre mots
    (< 0,3 s) ne coupent pas une phrase en miettes."""
    zones: list[list[int]] = []
    for d, f in librosa.effects.split(audio, top_db=top_db):
        if zones and d - zones[-1][1] < ecart_max * sr:
            zones[-1][1] = f
        else:
            zones.append([int(d), int(f)])
    return zones


def signal_bruit(seg: np.ndarray) -> float:
    """Rapport signal/bruit estimé (dB) : volume des passages forts comparé au
    bruit de fond du même extrait."""
    rms = librosa.feature.rms(y=seg, frame_length=1024, hop_length=256)[0]
    if len(rms) < 4:
        return 0.0
    fort, fond = np.percentile(rms, 90), np.percentile(rms, 10)
    return float(20 * np.log10((fort + 1e-9) / (fond + 1e-9)))


SNR_MIN_DB = 8.0   # prudent : ne jeter que les passages vraiment noyés dans le bruit


def finaliser(wav: np.ndarray, sr: int) -> np.ndarray:
    """Coupe les silences, passe en 44,1 kHz, volume homogène, sans saturation."""
    wav = np.asarray(wav, dtype=np.float32)
    if len(wav) and np.max(np.abs(wav)) > 1e-4:
        wav, _ = librosa.effects.trim(wav, top_db=40)
    if len(wav) < int(0.05 * sr):          # prise vide ou quasi vide
        return np.zeros(int(0.2 * SR_SORTIE), dtype=np.float32)
    if sr != SR_SORTIE:
        wav = librosa.resample(wav, orig_sr=sr, target_sr=SR_SORTIE)
    try:
        wav = pyloudnorm.normalize.loudness(wav, pyloudnorm.Meter(SR_SORTIE).integrated_loudness(wav), LUFS_CIBLE)
    except ValueError:
        pass
    pic = np.max(np.abs(wav)) + 1e-9
    if pic > 0.97:
        wav = wav * (0.97 / pic)
    fondu = min(int(0.01 * SR_SORTIE), len(wav) // 2)
    if fondu:
        wav[:fondu] *= np.linspace(0, 1, fondu)
        wav[-fondu:] *= np.linspace(1, 0, fondu)
    return wav.astype(np.float32)


# ==========================================================================
# Profils
# ==========================================================================
def lister_profils() -> list[str]:
    DOSSIER_VOIX.mkdir(exist_ok=True)
    return sorted(p.name for p in DOSSIER_VOIX.iterdir() if (p / "reference_1.wav").exists())


def fiche_profil(profil: str) -> dict:
    try:
        return json.loads((DOSSIER_VOIX / profil / "profil.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def references(profil: str) -> list[Path]:
    return sorted((DOSSIER_VOIX / profil).glob("reference_*.wav"))


# --------------------------------------------------------------------------
# Consentement et sécurité des noms
# --------------------------------------------------------------------------
USAGE_PRIVE = "Usage privé entre nous"

# Voix d'essai : toutes tirées de la voix de démonstration de Chatterbox (Resemble AI, licence MIT).
# Trois façons de parler (jeu), puis une transposition « à la bande » (hauteur ET timbre changent
# ensemble, comme une autre personne plus grande ou plus petite) : pas d'effet robot de vocodeur.
# (nom, jeu, demi-tons)
VOIX_ESSAI = [
    ("Essai - Naturelle", "normal", 0),
    ("Essai - Grave", "normal", -3),
    ("Essai - Très grave", "normal", -6),
    ("Essai - Aiguë", "normal", 3),
    ("Essai - Petite voix", "normal", 6),
    ("Essai - Énergique", "energique", 0),
    ("Essai - Commentateur", "energique", -3),
    ("Essai - Calme", "calme", 0),
    ("Essai - Conteur", "calme", -4),
]
# jeu : (expressivité, rythme) de Chatterbox
JEUX_ESSAI = {"normal": (0.5, 0.5), "energique": (0.85, 0.5), "calme": (0.3, 0.35)}
USAGES_ESSAI = ("Usage privé entre nous", "Discord", "Stream en direct", "Vidéos / clips publiés")
PHRASES_ESSAI = [
    "Salut tout le monde, c'est moi, la voix d'essai de Sosie. Je peux dire tout ce que tu écris.",
    "Aujourd'hui il fait plutôt beau, alors on pourrait sortir faire un tour en ville cet après-midi.",
    "Attends, attends, regarde derrière toi ! Il arrive, il est juste là, vite, cours !",
    "Franchement, cette partie était incroyable. On recommence tout de suite, je suis chaud.",
    "Je réfléchis à voix haute : il faudrait acheter du pain, du lait, et peut-être des fraises.",
    "Bonne nuit à tous, merci d'être passés sur le stream, et à demain pour la suite de l'aventure.",
    "Tu sais quoi ? J'ai trouvé un petit restaurant génial près de la gare, il faut absolument qu'on y aille.",
    "Allez, on se concentre. Toi tu passes par la gauche, moi je couvre la droite, et on se retrouve au milieu.",
]


def audio_whisper(chemin) -> np.ndarray:
    """Le son tel que Whisper l'attend (16 kHz, mono). On le décode nous-mêmes : faster-whisper 1.2 passe
    à PyAV une option que PyAV 15+ a retirée (« metadata_errors »), ce qui plantait toute écoute."""
    audio, _ = librosa.load(str(chemin), sr=16000, mono=True)
    return audio.astype(np.float32)


def transposer_bande(audio: np.ndarray, sr: int, demi_tons: float) -> np.ndarray:
    """Comme une bande lue plus vite ou plus lentement : hauteur et timbre bougent ensemble,
    sans les artefacts d'un changement de hauteur seul."""
    if not demi_tons:
        return audio
    facteur = 2 ** (demi_tons / 12)
    return librosa.resample(audio, orig_sr=sr, target_sr=max(1000, int(round(sr / facteur)))).astype(np.float32)


def valider_profil(profil: str) -> str:
    """Refuse tout nom qui n'est pas une voix existante (empêche « ../.. »)."""
    if not profil or profil not in lister_profils():
        raise ValueError("Choisis une voix existante.")
    return profil


def usage_autorise(profil: str, usage: str) -> bool:
    """L'usage privé est toujours couvert ; les autres doivent avoir été cochés
    quand la personne a donné son accord."""
    if usage == USAGE_PRIVE:
        return True
    return usage in fiche_profil(profil).get("consentement", {}).get("usages", [])


def verifier_usage(profil: str, usage: str):
    if not usage_autorise(profil, usage):
        raise ValueError(f"« {profil} » n'a pas donné son accord pour l'usage « {usage} ». "
                         "Demande-lui, puis complète la voix (onglet 1) avec cet usage coché.")


def supprimer_profil(profil: str) -> str:
    """Retrait du consentement : efface la voix, ses extraits et tous les sons
    générés avec elle."""
    valider_profil(profil)
    from .soundboard import charger_pads, sauver_pads
    pads = charger_pads()
    restants = [p for p in pads if p.get("voix") != profil]
    for p in pads:
        if p.get("voix") == profil:
            base = Path(p["fichier"])
            for chemin in (base, base.with_suffix(".mp3"), base.with_suffix(".json")):
                chemin.unlink(missing_ok=True)
    sauver_pads(restants)
    shutil.rmtree(DOSSIER_VOIX / profil, ignore_errors=True)
    shutil.rmtree(DOSSIER_PADS / profil, ignore_errors=True)
    from .journal import purger_journal
    purger_journal(voix=profil)
    return f"Voix « {profil} » supprimée : profil, extraits et {len(pads) - len(restants)} son(s) effacés."


def _meilleures_fenetres(segments: list[np.ndarray], sr: int, n: int) -> list[np.ndarray]:
    """Les n suites de segments consécutifs de ~10 s au volume le plus régulier,
    sans chevauchement. Elles servent de références pour Chatterbox."""
    candidats = []
    for i in range(len(segments)):
        bloc, duree = [], 0.0
        for j, seg in enumerate(segments[i:]):
            bloc.append(seg)
            duree += len(seg) / sr
            if duree >= DUREE_REFERENCE:
                break
        if duree < 5.0:
            continue
        audio = np.concatenate([np.concatenate([b, np.zeros(int(0.15 * sr))]) for b in bloc])[: int(12 * sr)]
        rms = librosa.feature.rms(y=audio)[0]
        regularite = 1.0 - min(1.0, float(np.std(rms) / (np.mean(rms) + 1e-9)))
        candidats.append((regularite * min(1.0, duree / DUREE_REFERENCE), i, i + len(bloc), audio))
    if not candidats:
        return [np.concatenate(segments)[: int(DUREE_REFERENCE * sr)]]
    candidats.sort(key=lambda c: -c[0])

    # Caractère de chaque fenêtre : énergie (calme/animé), variation, timbre
    # (grave/aigu). La 1re référence est la plus propre ; les suivantes sont les
    # plus différentes de celles déjà prises, parmi les fenêtres de bonne qualité.
    def caractere(audio):
        rms = librosa.feature.rms(y=audio)[0]
        centre = librosa.feature.spectral_centroid(y=audio, sr=sr)[0]
        return np.array([np.log(np.mean(rms) + 1e-6), np.std(rms) / (np.mean(rms) + 1e-9), np.log(np.mean(centre) + 1)])

    bons = [c for c in candidats if c[0] >= 0.6 * candidats[0][0]][:60]
    traits = np.array([caractere(c[3]) for c in bons])
    traits = (traits - traits.mean(axis=0)) / (traits.std(axis=0) + 1e-9)
    choisis_idx, pris = [0], set(range(bons[0][1], bons[0][2]))
    while len(choisis_idx) < n:
        meilleur, ecart_max = None, -1.0
        for k, (q, debut, fin, _) in enumerate(bons):
            if k in choisis_idx or not pris.isdisjoint(range(debut, fin)):
                continue
            ecart = min(float(np.linalg.norm(traits[k] - traits[j])) for j in choisis_idx) * (0.5 + q)
            if ecart > ecart_max:
                meilleur, ecart_max = k, ecart
        if meilleur is None:
            break
        choisis_idx.append(meilleur)
        pris.update(range(bons[meilleur][1], bons[meilleur][2]))
    choisis = [bons[k][3] for k in choisis_idx]
    if not choisis:
        choisis = [np.concatenate(segments)[: int(DUREE_REFERENCE * sr)]]
    return choisis


@dataclass
class Prise:
    numero: str
    fichier: str
    transcription: str
    intelligibilite: float
    ressemblance: float
    duree: float
    score: float
    rejet: str = ""


class Moteur:
    def __init__(self):
        self.appareil = choisir_appareil()
        self._tts = None
        self.prises_faites = 0
        self._conds = {}            # empreinte de chaque référence, calculée une fois (voir _conditions)
        self._whisper = None
        self._vc = None
        self.verrou = threading.RLock()
        self.choisir_puissance(config().get("puissance", "auto"))

    # ---------------------------------------------------------------- puissance du PC
    def choisir_puissance(self, choix: str = "auto") -> str:
        """« auto » : d'après la carte graphique, la mémoire et le processeur ; sinon un niveau imposé."""
        from .puissance import REGLAGES, detecter
        vram = None
        if self.appareil == "cuda":
            try:
                vram = torch.cuda.get_device_properties(0).total_memory / 1e9
            except Exception:
                vram = None
        self.niveau_detecte, self.explication_puissance = detecter(vram, self.appareil == "cuda")
        self.niveau = choix if choix in REGLAGES else self.niveau_detecte
        self.reglages_puissance = REGLAGES[self.niveau]
        if self.appareil == "cpu":
            # sans carte graphique, tout passe par le processeur : on lui laisse de quoi faire tourner le PC
            torch.set_num_threads(max(2, (os.cpu_count() or 4) // 2))
        return self.niveau

    def _liberer(self, *noms: str):
        """Décharge des modèles de la mémoire de la carte graphique (petits PC : un gros modèle à la fois)."""
        import gc
        if "_tts" in noms:
            self._conds = {}
        for n in noms:
            if getattr(self, n, None) is not None:
                setattr(self, n, None)
                log.info(f"modèle {n.strip('_')} déchargé pour libérer la mémoire")
        gc.collect()
        if self.appareil == "cuda":
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass

    def liberer_gpu(self):
        """Avant la voix en direct (autre programme sur la même carte) : sur un PC moyen ou léger,
        on rend la mémoire graphique ; les modèles se rechargent tout seuls à la prochaine génération."""
        if not self.reglages_puissance["garder_modeles"]:
            with self.verrou:
                self._liberer("_tts", "_vc")

    # ---------------------------------------------------------------- modèles
    @property
    def tts(self):
        with self.verrou:
            return self._charger_tts()

    def _charger_tts(self):
        if self._tts is None:
            if not self.reglages_puissance["garder_modeles"]:
                self._liberer("_vc")
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS
            try:
                self._tts = ChatterboxMultilingualTTS.from_pretrained(device=self.appareil)
            except Exception as e:
                if self.appareil == "cpu":
                    raise
                log.warning(f"Échec sur GPU ({e}) : passage en mode processeur.")
                self.appareil = "cpu"
                self._tts = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
        return self._tts

    @property
    def whisper(self):
        with self.verrou:
            return self._charger_whisper()

    def _charger_whisper(self):
        if self._whisper is None:
            from faster_whisper import WhisperModel
            # faster-whisper ne gère pas les GPU AMD ; le processeur suffit.
            # une partie des cœurs seulement (selon la puissance du PC) : le jeu et Discord gardent de quoi tourner
            from .puissance import coeurs_whisper
            coeurs = coeurs_whisper(self.niveau)
            self._whisper = WhisperModel(config().get("whisper", "small"), device="cpu", compute_type="int8",
                                         cpu_threads=coeurs, num_workers=1)
        return self._whisper

    def _embeds(self, wavs16k: list[np.ndarray]) -> np.ndarray:
        """Une empreinte vocale normalisée par extrait."""
        with self.verrou:
            e = np.asarray(self.tts.ve.embeds_from_wavs(wavs16k, sample_rate=16000, as_spk=False))
        return e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)

    # ----------------------------------------------- 1. analyse des sources
    def analyser(self, fichiers: list[str], isoler_voix: bool = True, verifier: bool = True,
                 progression=None) -> dict:
        """Prépare les enregistrements et regroupe les passages par personne."""
        def avance(x, msg):
            if progression:
                progression(x, desc=msg)

        if not fichiers:
            raise ValueError("Ajoute au moins un enregistrement (audio ou vidéo).")
        travail = Path(tempfile.mkdtemp(prefix="sosie_analyse_"))
        rapport = []

        avance(0.02, "Conversion des fichiers…")
        wavs = []
        for f in fichiers:
            try:
                wavs.append(convertir(f, travail / "convertis"))
            except ValueError as e:
                rapport.append(f"⚠️ {e}")
        if not wavs:
            raise ValueError("Aucun fichier lisible.\n" + "\n".join(rapport))

        if isoler_voix:
            if isolation_disponible():
                avance(0.1, "Isolation de la voix (son du jeu, musique, bruits)… peut prendre plusieurs minutes")
                try:
                    wavs = [v for v, _ in isoler(wavs, travail / "isoles",
                                                 lambda x, msg: avance(0.1 + 0.35 * x, msg))]
                    rapport.append("Voix isolée du jeu, de la musique et des bruits.")
                except IsolationImpossible:
                    rapport.append("⚠️ L'isolation de la voix ne répond pas sur ce PC : analyse faite sans elle "
                                   "(les passages avec beaucoup de son de jeu seront écartés). "
                                   "Envoie le rapport d'erreur (❔ Aide) pour qu'elle soit corrigée.")
            else:
                rapport.append("⚠️ Module d'isolation non installé (installer.bat) : fichiers utilisés tels quels.")

        avance(0.45, "Découpage des passages de voix…")
        dossier_seg = travail / "segments"
        dossier_seg.mkdir()
        segments: list[Path] = []
        bruites = 0
        for w in wavs:
            audio, _ = librosa.load(w, sr=SR_SOURCE, mono=True)
            for debut, fin in zones_de_parole(audio, SR_SOURCE):
                morceau = audio[debut:fin]
                for k in range(0, len(morceau), int(SEG_MAX * SR_SOURCE)):
                    seg = morceau[k:k + int(SEG_MAX * SR_SOURCE)]
                    if len(seg) < SEG_MIN * SR_SOURCE or np.mean(np.abs(seg) > 0.99) > 0.001:
                        continue
                    if np.sqrt(np.mean(seg ** 2)) < 0.005:   # quasi silence
                        continue
                    if signal_bruit(seg) < float(config().get("snr_min_db", SNR_MIN_DB)):
                        bruites += 1                       # voix noyée dans le bruit
                        continue
                    p = dossier_seg / f"{len(segments):05d}.wav"
                    sf.write(p, seg, SR_SOURCE)
                    segments.append(p)
        if bruites:
            rapport.append(f"{bruites} passage(s) écarté(s) : voix noyée dans le bruit.")
        if not segments:
            raise ValueError("Aucun passage de voix exploitable dans ces fichiers.")

        textes: dict[str, str] = {}
        if verifier:
            gardes = []
            debut_verif = time.time()
            for i, p in enumerate(segments):
                if i:
                    reste = (time.time() - debut_verif) / i * (len(segments) - i)
                    temps = f"environ {reste / 60:.0f} min restantes" if reste >= 90 else f"environ {max(5, round(reste / 5) * 5):.0f} s restantes"
                else:
                    temps = "calcul du temps restant…"
                avance(0.5 + 0.3 * i / len(segments), f"Vérification des passages {i + 1}/{len(segments)} · {temps}")
                with self.verrou:
                    segs, _ = self.whisper.transcribe(audio_whisper(p), language="fr", beam_size=1, vad_filter=False)
                    segs = list(segs)
                texte = " ".join(s.text.strip() for s in segs).strip()
                if not segs or not texte:
                    continue
                if np.mean([s.no_speech_prob for s in segs]) > 0.6 or np.mean([s.avg_logprob for s in segs]) < -1.0:
                    continue   # cris, rires, bruit pris pour de la voix
                textes[p.name] = texte
                gardes.append(p)
            ecartes = len(segments) - len(gardes)
            if ecartes:
                rapport.append(f"{ecartes} passage(s) écarté(s) : bruit, cris ou paroles incompréhensibles.")
            segments = gardes
            if not segments:
                raise ValueError("Aucun passage de parole claire trouvé.")

        avance(0.82, "Reconnaissance des différentes voix…")
        wavs16 = [librosa.load(p, sr=16000)[0] for p in segments]
        emb = self._embeds(wavs16)
        durees = np.array([len(w) / 16000 for w in wavs16])
        np.save(travail / "empreintes.npy", emb)
        np.save(travail / "durees.npy", durees)
        analyse = {"travail": str(travail), "segments": [str(p) for p in segments], "textes": textes,
                   "rapport_base": "\n".join(rapport)}
        return self.regrouper(analyse)

    def regrouper(self, analyse: dict, seuil: float | None = None) -> dict:
        """(Re)fait les groupes de voix à partir des empreintes déjà calculées :
        instantané, pour régler la séparation sans tout réanalyser."""
        travail = Path(analyse["travail"])
        emb = np.load(travail / "empreintes.npy")
        durees = np.load(travail / "durees.npy")
        segments = [Path(s) for s in analyse["segments"]]
        if seuil is None:
            seuil = float(config().get("seuil_voix", 0.42))
        etiquettes = self._regrouper(emb, durees, seuil=seuil)
        rapport = [analyse["rapport_base"]] if analyse.get("rapport_base") else []

        groupes = []
        for g in sorted(set(etiquettes), key=lambda g: -durees[etiquettes == g].sum()):
            idx = [i for i in range(len(segments)) if etiquettes[i] == g]
            apercu, total = [], 0.0
            for i in sorted(idx, key=lambda i: -durees[i])[:6]:
                a, _ = librosa.load(segments[i], sr=SR_SOURCE)
                apercu += [a, np.zeros(int(0.25 * SR_SOURCE))]
                total += len(a) / SR_SOURCE
                if total > 9:
                    break
            fichier_apercu = travail / f"apercu_{len(groupes) + 1}_{int(seuil * 100)}.wav"
            sf.write(fichier_apercu, finaliser(np.concatenate(apercu), SR_SOURCE), SR_SORTIE)
            groupes.append({
                "id": len(groupes) + 1,
                "duree_min": round(float(durees[idx].sum()) / 60, 1),
                "segments": [str(segments[i]) for i in idx],
                "apercu": str(fichier_apercu),
            })

        rapport.append(
            f"{len(groupes)} voix différente(s) trouvée(s). Écoute les aperçus et choisis celle de ton ami."
            if len(groupes) > 1 else "Une seule voix trouvée."
        )
        return {**analyse, "groupes": groupes, "seuil": seuil, "rapport": "\n".join(rapport)}

    @staticmethod
    def _regrouper(emb: np.ndarray, durees: np.ndarray, max_groupes: int = 4, seuil: float = 0.42) -> np.ndarray:
        if len(emb) < 3:
            return np.zeros(len(emb), dtype=int)
        from sklearn.cluster import AgglomerativeClustering
        et = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                     distance_threshold=seuil).fit_predict(emb)
        # Les petits groupes (<4 % du temps) et ceux au-delà du 4e sont fusionnés
        # avec le groupe le plus proche : ce sont rarement de vraies personnes.
        total = durees.sum()
        poids = {g: durees[et == g].sum() for g in set(et)}
        gardes = [g for g in sorted(poids, key=lambda g: -poids[g]) if poids[g] >= 0.04 * total][:max_groupes]
        if not gardes:
            return np.zeros(len(emb), dtype=int)
        centres = {g: emb[et == g].mean(axis=0) for g in gardes}
        for i, g in enumerate(et):
            if g not in gardes:
                et[i] = max(gardes, key=lambda c: float(np.dot(emb[i], centres[c])))
        return et

    # ------------------------------------------------- 2. création du profil
    def creer_profil(self, nom: str, analyse: dict, groupes_choisis: list[int], consentement: dict) -> str:
        nom = re.sub(r"[^\w\- ]", "", nom or "").strip()
        if not nom:
            raise ValueError("Donne un nom à la voix.")
        if not consentement.get("accord"):
            raise ValueError("La voix ne peut pas être ajoutée sans l'accord de la personne.")
        if not analyse or not groupes_choisis:
            raise ValueError("Analyse d'abord les enregistrements et choisis la voix de ton ami.")

        dossier = DOSSIER_VOIX / nom
        extraits = dossier / "extraits"
        extraits.mkdir(parents=True, exist_ok=True)
        existant = fiche_profil(nom)

        sources = [s for g in analyse["groupes"] if g["id"] in groupes_choisis for s in g["segments"]]
        if not sources and not list(extraits.glob("*.wav")):
            raise ValueError("Aucun passage dans la voix choisie : coche une des voix trouvées par l'analyse.")
        textes = existant.get("textes", {})
        depart = len(list(extraits.glob("*.wav")))
        for k, s in enumerate(sources):
            cible = extraits / f"{depart + k:05d}.wav"
            shutil.copy(s, cible)
            if Path(s).name in analyse.get("textes", {}):
                textes[cible.name] = analyse["textes"][Path(s).name]

        # Tous les extraits (anciens + nouveaux) servent à refaire références et empreinte
        tous = sorted(extraits.glob("*.wav"))
        seg24 = [librosa.load(p, sr=24000)[0] for p in tous]
        for ancien in references(nom):
            ancien.unlink()
        for i, ref in enumerate(_meilleures_fenetres(seg24, 24000, NB_REFERENCES), 1):
            sf.write(dossier / f"reference_{i}.wav", ref, 24000)

        emb = self._embeds([librosa.resample(s, orig_sr=24000, target_sr=16000) for s in seg24])
        centre = emb.mean(axis=0)
        centre /= np.linalg.norm(centre) + 1e-9
        np.save(dossier / "empreinte.npy", centre)
        base = float(np.median(emb @ centre))

        duree = sum(len(s) for s in seg24) / 24000
        f0 = hauteur_mediane(np.concatenate(seg24[:40]), 24000)
        historique = existant.get("consentements", [])
        historique.append({**consentement, "le": datetime.now().isoformat(timespec="seconds")})
        fiche = {
            "nom": nom,
            "cree_le": existant.get("cree_le", datetime.now().isoformat(timespec="seconds")),
            "consentement": consentement,
            "consentements": historique,
            "voix_utilisable_min": round(duree / 60, 1),
            "ressemblance_base": round(base, 3),
            "hauteur_hz": round(f0, 1) if f0 else None,
            "textes": textes,
        }
        (dossier / "profil.json").write_text(json.dumps(fiche, ensure_ascii=False, indent=2), encoding="utf-8")

        jauge = min(100, int(duree / 600 * 100))
        verbe = "complétée" if existant else "ajoutée"
        return (
            f"Voix « {nom} » {verbe} : {duree/60:.1f} min de voix propre ({len(tous)} passages), "
            f"{len(references(nom))} références choisies automatiquement.\n"
            f"Réalisme maximal (RVC) : {jauge} % des 10 min recommandées"
            + (" — tu peux entraîner le modèle." if jauge >= 100 else " — ajoute d'autres enregistrements pour aller plus loin.")
        )

    # ----------------------------------------------- voix d'essai
    def creer_voix_essai(self, progression=None) -> str:
        """Crée les voix d'essai, pour tout essayer sans enregistrer personne. Elles viennent toutes de la
        voix de démonstration officielle de Chatterbox (Resemble AI, licence MIT) : ce ne sont les voix
        de personne de ton entourage, aucun accord à demander."""
        from huggingface_hub import hf_hub_download
        from chatterbox.mtl_tts import Conditionals

        def avance(x, msg):
            if progression:
                progression(x, desc=msg)

        jeux = sorted({jeu for _, jeu, _ in VOIX_ESSAI}, key=list(JEUX_ESSAI).index)
        total = len(jeux) * len(PHRASES_ESSAI)
        avance(0.02, "Chargement du moteur de voix…")
        enregistre: dict[str, list[np.ndarray]] = {}
        with self.verrou:
            tts = self.tts
            demo = hf_hub_download("ResembleAI/chatterbox", "conds.pt")
            fait = 0
            for jeu in jeux:
                expressivite, rythme = JEUX_ESSAI[jeu]
                # la voix de démonstration, rechargée : chaque génération avec une autre voix la remplace
                tts.conds = Conditionals.load(demo, map_location="cpu").to(self.appareil)
                morceaux = []
                for i, phrase in enumerate(PHRASES_ESSAI):
                    avance(0.03 + 0.8 * fait / total, f"Voix d'essai : phrase {fait + 1}/{total}")
                    torch.manual_seed(4242 + i)
                    wav = tts.generate(phrase, language_id="fr", exaggeration=expressivite, cfg_weight=rythme)
                    morceaux.append(wav.squeeze(0).cpu().numpy().astype(np.float32))
                    fait += 1
                if tts.sr != 24000:
                    morceaux = [librosa.resample(m, orig_sr=tts.sr, target_sr=24000) for m in morceaux]
                enregistre[jeu] = morceaux
        consentement = {
            "accord": True,
            "usages": list(USAGES_ESSAI),
            "note": "Voix d'essai de Sosie : voix de démonstration de Chatterbox (Resemble AI, licence MIT).",
        }
        # anciennes voix d'essai (versions précédentes de Sosie) : remplacées
        noms = {nom for nom, _, _ in VOIX_ESSAI}
        for ancien in lister_profils():
            if ancien not in noms and fiche_profil(ancien).get("essai"):
                shutil.rmtree(DOSSIER_VOIX / ancien, ignore_errors=True)
        faites = []
        for k, (nom, jeu, demi_tons) in enumerate(VOIX_ESSAI):
            avance(0.85 + 0.15 * k / len(VOIX_ESSAI), f"Préparation de « {nom} »…")
            segs = [transposer_bande(m, 24000, demi_tons) for m in enregistre[jeu]]
            dossier = DOSSIER_VOIX / nom
            extraits = dossier / "extraits"
            if dossier.exists():
                shutil.rmtree(dossier)
            extraits.mkdir(parents=True)
            for i, s in enumerate(segs):
                sf.write(extraits / f"{i:05d}.wav", s, 24000)
            for i, ref in enumerate(_meilleures_fenetres(segs, 24000, NB_REFERENCES), 1):
                sf.write(dossier / f"reference_{i}.wav", ref, 24000)
            emb = self._embeds([librosa.resample(s, orig_sr=24000, target_sr=16000) for s in segs])
            centre = emb.mean(axis=0)
            centre /= np.linalg.norm(centre) + 1e-9
            np.save(dossier / "empreinte.npy", centre)
            f0 = hauteur_mediane(np.concatenate(segs), 24000)
            fiche = {
                "nom": nom, "essai": True,
                "cree_le": datetime.now().isoformat(timespec="seconds"),
                "consentement": consentement, "consentements": [consentement],
                "voix_utilisable_min": round(sum(len(s) for s in segs) / 24000 / 60, 1),
                "ressemblance_base": round(float(np.median(emb @ centre)), 3),
                "hauteur_hz": round(f0, 1) if f0 else None,
                "textes": {f"{i:05d}.wav": p for i, p in enumerate(PHRASES_ESSAI)},
            }
            (dossier / "profil.json").write_text(json.dumps(fiche, ensure_ascii=False, indent=2), encoding="utf-8")
            faites.append(nom)
        avance(1.0, "Terminé")
        log.info(f"voix d'essai créées : {', '.join(faites)}")
        return (f"🧪 {len(faites)} voix d'essai prêtes : {', '.join(faites)}.\n\nChoisis-en une dans « Faire parler », "
                "« Changer une voix » ou la voix en direct. Tu peux les supprimer quand tu veux.")

    def dossier_entrainement(self, profil: str) -> str:
        """Prépare un dossier prêt à glisser dans Applio pour entraîner RVC."""
        valider_profil(profil)
        cible = DOSSIER_VOIX / profil / "pour_applio"
        if cible.exists():
            shutil.rmtree(cible)
        cible.mkdir(parents=True)
        for p in sorted((DOSSIER_VOIX / profil / "extraits").glob("*.wav")):
            a, sr = librosa.load(p, sr=None)
            sf.write(cible / p.name, finaliser(a, sr), SR_SORTIE)
        return str(cible)

    # --------------------------------------------------------- 3. génération
    def voix_entrainee(self, entree: Path, sortie: Path, profil: str, demi_tons: int = 0,
                       fidelite: float = 0.5) -> bool:
        """Passe un son par le modèle ENTRAÎNÉ de la voix (si elle a été entraînée dans Sosie)."""
        from .entrainement import DOSSIER_APPLIO, _environnement, applio_disponible, modele_entraine
        m = modele_entraine(profil)
        if not (m and applio_disponible()):
            return False
        t0 = time.time()
        r = _executer([sys.executable, str(RACINE / "rvc_fichier.py"), str(entree), str(sortie), m["pth"],
                       m.get("index", ""), str(int(demi_tons)), f"{fidelite:.2f}" if m.get("index") else "0"],
                      delai=300, cwd=DOSSIER_APPLIO, env_sup=_environnement())
        if r.returncode != 0 or not Path(sortie).exists():
            log.error("voix entraînée : échec sur un fichier : " + (r.stdout + r.stderr)[-800:])
            return False
        log.info(f"voix entraînée appliquée en {time.time() - t0:.1f} s")
        return True

    def rvc(self, entree: Path, sortie: Path, profil: str, pitch: int | None = None) -> bool:
        cfg = config()
        applio = Path(cfg.get("applio_dossier", ""))
        modele = cfg.get("rvc", {}).get(profil, {})
        pth, index = modele.get("pth"), modele.get("index", "")
        python = applio / "env" / "python.exe"
        if not (applio.exists() and python.exists() and pth and Path(pth).exists()):
            return False
        cmd = [
            str(python), str(applio / "core.py"), "infer",
            "--input-path", str(entree), "--output-path", str(sortie),
            "--pth-path", str(pth), "--index-path", str(index),
            "--pitch", str(modele.get("pitch", 0) if pitch is None else pitch),
            "--index-rate", str(modele.get("index_rate", 0.5)),
            "--protect", str(modele.get("protect", 0.33)),
            "--f0-method", "rmvpe",
        ]
        r = _executer(cmd, delai=300, cwd=applio)
        if r.returncode != 0 or not sortie.exists():
            log.error("RVC a échoué : " + r.stderr[-800:])
            return False
        return True

    def noter(self, fichier: Path, texte_attendu: str, profil: str) -> tuple[str, float, float, float]:
        with self.verrou:
            segs, _ = self.whisper.transcribe(audio_whisper(fichier), language="fr", beam_size=1)
            transcription = " ".join(s.text.strip() for s in segs)
        attendu, entendu = mots(texte_attendu), mots(normaliser(transcription, prononciations={}))
        intell = difflib.SequenceMatcher(None, attendu, entendu).ratio() if attendu else 0.0
        wav16 = librosa.load(fichier, sr=16000)[0]
        try:
            centre = np.load(DOSSIER_VOIX / profil / "empreinte.npy")
            ress = float(self._embeds([wav16])[0] @ centre)
        except Exception:
            ress = float("nan")
        return transcription, intell, ress, len(wav16) / 16000

    def _conditions(self, ref: Path):
        """Empreinte de voix d'une référence pour Chatterbox, gardée en mémoire : avant, elle était
        recalculée à chaque prise (lecture, encodeur de voix, jetons), environ 1 s perdue à chaque fois."""
        cle = (str(ref), ref.stat().st_mtime)
        if cle not in self._conds:
            self.tts.prepare_conditionals(str(ref))
            self._conds[cle] = self.tts.conds
        return self._conds[cle]

    def _prises(self, profil: str, phrase: str, emotion: float, rythme: float, nb: int,
                avec_rvc: bool, travail: Path, prefixe: str, progression=None, base_prog=0.0, part=1.0):
        refs = references(profil)
        base = fiche_profil(profil).get("ressemblance_base", 0.85)
        from .entrainement import modele_entraine
        entrainee = modele_entraine(profil) is not None     # appliquée une fois, sur le résultat choisi
        duree_attendue = max(0.8, len(phrase) / 14)   # débit moyen en français
        prises, rvc_ok = [], False
        graine = random.randint(0, 2**31 - 1000)
        for i in range(nb):
            if progression:
                progression(base_prog + part * i / nb, desc=f"Prise {i+1}/{nb}")
            t_prise = time.time()
            with self.verrou:
                torch.manual_seed(graine + i)
                self.tts.conds = self._conditions(refs[i % len(refs)])
                wav = self.tts.generate(
                    phrase, language_id="fr",
                    exaggeration=float(emotion), cfg_weight=float(rythme),
                ).squeeze(0).cpu().numpy()
            t_voix = time.time() - t_prise
            self.prises_faites += 1
            brut = travail / f"{prefixe}brut_{i}.wav"
            sf.write(brut, wav, self.tts.sr)
            source = brut
            if avec_rvc and not entrainee:
                conv = travail / f"{prefixe}rvc_{i}.wav"
                if self.rvc(brut, conv, profil):
                    source, rvc_ok = conv, True
            audio, sr = librosa.load(source, sr=None, mono=True)
            final = travail / f"{prefixe}prise_{i+1}.wav"
            propre = finaliser(audio, sr)
            if source != brut:          # RVC a pu effacer le filigrane de Chatterbox
                propre = filigrane(propre, SR_SORTIE)
            sf.write(final, propre, SR_SORTIE)

            transcription, intell, ress, duree = self.noter(final, phrase, profil)
            note_duree = float(np.exp(-abs(np.log(max(duree, 0.05) / duree_attendue)) * 1.5))
            # Ressemblance comparée à celle des vrais enregistrements entre eux
            ress_norm = 0.0 if np.isnan(ress) else float(np.clip((ress - (base - 0.3)) / 0.3, 0, 1))
            score = 0.55 * intell + 0.35 * ress_norm + 0.10 * note_duree
            rejet = ("mots manquants ou déformés" if intell < SEUIL_INTELLIGIBILITE
                     else "durée anormale (coupure ou bégaiement)" if note_duree < 0.35 else "")
            prises.append(Prise(f"{prefixe}{i+1}", str(final), transcription, round(intell, 3),
                                round(ress, 3), round(duree, 2), round(score, 3), rejet))
            log.info(f"prise {prefixe}{i+1} : voix {t_voix:.1f} s, total {time.time() - t_prise:.1f} s, "
                     f"note {score:.2f}{' (' + rejet + ')' if rejet else ''}")
            # Prise déjà excellente (tous les mots, bonne ressemblance, bonne durée) : inutile d'en faire
            # d'autres. Le nombre de prises devient un maximum : souvent une seule suffit.
            if not rejet and intell >= 0.95 and ress_norm >= 0.5 and note_duree >= 0.6:
                if i + 1 < nb:
                    log.info(f"prise {prefixe}{i+1} excellente : {nb - i - 1} prise(s) évitée(s)")
                break
        prises.sort(key=lambda p: (p.rejet != "", -p.score))
        return prises, rvc_ok

    def generer(self, profil: str, texte: str, emotion: float = 0.5, rythme: float = 0.5,
                nb_prises: int = 4, avec_rvc: bool = True, progression=None,
                usage: str = USAGE_PRIVE) -> tuple[list[Prise], str, str]:
        valider_profil(profil)
        verifier_usage(profil, usage)
        texte_lu = normaliser(texte)
        if not texte_lu:
            raise ValueError("Écris ce qu'il doit dire.")
        travail = Path(tempfile.mkdtemp(prefix="sosie_"))
        t0 = time.time()
        self.prises_faites = 0
        phrases = decouper_phrases(texte_lu)

        if len(phrases) == 1:
            prises, rvc_ok = self._prises(profil, texte_lu, emotion, rythme, nb_prises, avec_rvc, travail, "", progression)
        else:
            # Texte long : meilleure prise de chaque phrase, puis assemblage
            morceaux, details, rvc_ok = [], [], False
            for k, ph in enumerate(phrases):
                p, ok = self._prises(profil, ph, emotion, rythme, nb_prises, avec_rvc, travail, f"{k+1}.",
                                     progression, k / len(phrases), 1 / len(phrases))
                rvc_ok |= ok
                details.append(p[0])
                a, _ = librosa.load(p[0].fichier, sr=SR_SORTIE)
                morceaux += [a, np.zeros(int(pause_apres(ph) * SR_SORTIE), dtype=np.float32)]
            final = travail / "assemblage.wav"
            sf.write(final, finaliser(np.concatenate(morceaux[:-1]), SR_SORTIE), SR_SORTIE)
            moy = lambda attr: round(float(np.mean([getattr(d, attr) for d in details])), 3)
            rejets = [f"phrase {i+1} : {d.rejet}" for i, d in enumerate(details) if d.rejet]
            assemblage = Prise("A", str(final), " | ".join(d.transcription for d in details),
                               moy("intelligibilite"), moy("ressemblance"),
                               round(len(librosa.load(final, sr=16000)[0]) / 16000, 2), moy("score"), "; ".join(rejets))
            prises = [assemblage] + details

        # Voix entraînée : une seule passe, sur le résultat retenu (pas sur chaque prise : bien plus rapide)
        if avec_rvc and prises and not prises[0].rejet:
            fini = travail / "voix_entrainee.wav"
            if progression:
                progression(0.95, desc="Passage par la voix entraînée")
            if self.voix_entrainee(Path(prises[0].fichier), fini, profil):
                audio, sr_e = librosa.load(fini, sr=None, mono=True)
                sf.write(fini, filigrane(finaliser(audio, sr_e), SR_SORTIE), SR_SORTIE)
                prises[0] = Prise(prises[0].numero, str(fini), *astuple(prises[0])[2:])
                rvc_ok = True
        noter_generation("phrase", profil, texte, usage, prises[0].fichier, score=prises[0].score)
        valides = sum(1 for p in prises if not p.rejet)
        bilan = (f"{len(phrases)} phrase(s) · {self.prises_faites} prise(s) "
                 f"(au plus {nb_prises} par phrase) · {time.time()-t0:.0f} s sur "
                 f"{self.appareil.upper()} · voix entraînée {'appliquée' if rvc_ok else 'non utilisée'} · {valides} valide(s)")
        if prises[0].rejet:
            bilan += "\nRésultat imparfait : relance, ou reformule la phrase plus simplement."
        return prises, texte_lu, bilan

    def generer_lot(self, profil: str, lignes: str, emotion: float, rythme: float, nb: int,
                    avec_rvc: bool, progression=None, usage: str = USAGE_PRIVE) -> str:
        """Une phrase par ligne -> chaque phrase réussie part directement dans la soundboard."""
        phrases = [l.strip() for l in (lignes or "").splitlines() if l.strip()]
        if not phrases:
            raise ValueError("Écris une phrase par ligne.")
        rapport = []
        for k, ph in enumerate(phrases):
            if progression:
                progression(k / len(phrases), desc=f"Phrase {k+1}/{len(phrases)}")
            prises, _, _ = self.generer(profil, ph, emotion, rythme, nb, avec_rvc, usage=usage)
            if prises[0].rejet:
                rapport.append(f"❌ « {ph} » : {prises[0].rejet} (non ajoutée)")
            else:
                from .soundboard import ajouter_pad
                ajouter_pad(self.garder(prises[0].fichier, profil, ph), nom=ph, voix=profil)
                rapport.append(f"✅ « {ph} »")
        return "\n".join(rapport)

    @staticmethod
    def garder(fichier: str, profil: str, texte: str) -> str:
        valider_profil(profil)
        dossier = DOSSIER_PADS / profil
        dossier.mkdir(parents=True, exist_ok=True)
        base = _slug(normaliser(texte))
        cible = dossier / f"{base}.wav"
        n = 2
        while cible.exists():
            cible = dossier / f"{base}-{n}.wav"
            n += 1
        shutil.copy(fichier, cible)
        noter_generation("ajout_soundboard", profil, texte, "", str(cible))
        try:  # copie MP3 pour les autres soundboards
            a, sr = sf.read(cible)
            sf.write(cible.with_suffix(".mp3"), a, sr, format="MP3")
        except Exception:
            pass
        cible.with_suffix(".json").write_text(json.dumps({
            "texte": texte,
            "voix": profil,
            "genere_par_ia": True,
            "logiciel": "Sosie",
            "cree_le": datetime.now().isoformat(timespec="seconds"),
            "usage_autorise": fiche_profil(profil).get("consentement", {}).get("usages", []),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(cible)


    # ------------------------------------------------ parler en direct
    def direct(self, profil: str, texte: str, usage: str, emotion: float, rythme: float, nb: int,
               jouer, progression=None, annule=lambda: False):
        """Chaque phrase part dans le micro virtuel dès qu'elle est prête :
        la 1re se joue pendant que la suivante se génère."""
        valider_profil(profil)
        verifier_usage(profil, usage)
        texte_lu = normaliser(texte)
        if not texte_lu:
            raise ValueError("Écris ce qu'il doit dire.")
        phrases = decouper_phrases(texte_lu, min_car=12)
        travail = Path(tempfile.mkdtemp(prefix="sosie_direct_"))
        for k, ph in enumerate(phrases):
            if annule():
                yield "⏹ Arrêté : les phrases restantes ne seront pas dites."
                return
            prises, _ = self._prises(profil, ph, emotion, rythme, nb, True, travail, f"{k+1}.")
            if annule():
                yield "⏹ Arrêté : les phrases restantes ne seront pas dites."
                return
            jouer(prises[0].fichier, profil)
            noter_generation("direct", profil, ph, usage, prises[0].fichier)
            yield f"▶ {k+1}/{len(phrases)} : « {ph} »" + (f" (⚠️ {prises[0].rejet})" if prises[0].rejet else "")

    # ------------------------------------------------ 4. changer une voix
    @property
    def vc(self):
        with self.verrou:
            if self._vc is None:
                if not self.reglages_puissance["garder_modeles"]:
                    self._liberer("_tts")
                from chatterbox.vc import ChatterboxVC
                try:
                    self._vc = ChatterboxVC.from_pretrained(device=self.appareil)
                except Exception as e:
                    log.warning(f"Changement de voix sur GPU impossible ({e}) : mode processeur.")
                    self._vc = ChatterboxVC.from_pretrained(device="cpu")
            return self._vc

    def changer_voix(self, fichier: str, profil: str, garder_fond: bool = True,
                     avec_rvc: bool = True, progression=None, usage: str = USAGE_PRIVE,
                     effet: str = "Aucun") -> dict:
        """Une vidéo ou un audio de n'importe qui -> la même chose, dite avec la
        voix du profil. Le timing est conservé (synchro avec l'image) et le fond
        (jeu, musique) est remis par-dessus."""
        def avance(x, msg):
            if progression:
                progression(x, desc=msg)

        valider_profil(profil)
        verifier_usage(profil, usage)
        if not fichier:
            raise ValueError("Ajoute ou enregistre un audio / une vidéo.")
        travail = Path(tempfile.mkdtemp(prefix="sosie_vc_"))
        t0 = time.time()

        avance(0.03, "Lecture du fichier…")
        wav = convertir(fichier, travail)
        fond = None
        if isolation_disponible():
            avance(0.08, "Séparation de la voix et du fond…")
            try:
                wav, fond = isoler([wav], travail / "isole", lambda x, msg: avance(0.08 + 0.32 * x, msg))[0]
            except IsolationImpossible:
                log.warning("changement de voix sans isolation (elle ne répond pas sur ce PC)")
        voix, _ = librosa.load(wav, sr=SR_SOURCE, mono=True)
        sortie = np.zeros_like(voix)

        # Morceaux de parole de 20 s max, coupés dans les silences
        zones, courant = [], None
        for d, f in zones_de_parole(voix, SR_SOURCE, top_db=40):
            if courant and f - courant[0] <= 20 * SR_SOURCE and d - courant[1] < 1.0 * SR_SOURCE:
                courant[1] = f
            else:
                if courant:
                    zones.append(courant)
                courant = [d, f]
        if courant:
            zones.append(courant)
        # Une parole continue de plus de 20 s est coupée en morceaux de 20 s
        bloc = 20 * SR_SOURCE
        zones = [[z, min(z + bloc, f)] for d, f in zones for z in range(d, f, bloc)]
        zones = [z for z in zones if z[1] - z[0] > 0.2 * SR_SOURCE]
        if not zones:
            raise ValueError("Aucune voix détectée dans ce fichier.")

        refs = references(profil)
        cible_hz = fiche_profil(profil).get("hauteur_hz")
        source_hz = hauteur_mediane(voix, SR_SOURCE)
        rvc_ok = False

        for k, (d, f) in enumerate(zones):
            avance(0.40 + 0.53 * k / len(zones), f"Changement de voix {k+1}/{len(zones)}…")
            morceau = travail / f"zone_{k}.wav"
            sf.write(morceau, voix[d:f], SR_SOURCE)
            with self.verrou:
                converti = self.vc.generate(str(morceau), target_voice_path=str(refs[0])).squeeze(0).cpu().numpy()
            fichier_conv = travail / f"zone_{k}_conv.wav"
            sf.write(fichier_conv, converti, self.vc.sr)
            if avec_rvc:
                fichier_rvc = travail / f"zone_{k}_rvc.wav"
                # La voix est déjà au bon timbre : RVC n'affine que la ressemblance
                if self.rvc(fichier_conv, fichier_rvc, profil, pitch=0):
                    fichier_conv, rvc_ok = fichier_rvc, True
            a, _ = librosa.load(fichier_conv, sr=SR_SOURCE, mono=True)
            # Même durée qu'à l'origine, pour rester synchro avec la vidéo
            longueur = f - d
            if len(a) == 0:
                continue
            if abs(len(a) - longueur) > 0.02 * longueur:
                a = librosa.effects.time_stretch(a, rate=len(a) / longueur)
            a = a[:longueur]
            niveau = (np.sqrt(np.mean(voix[d:f] ** 2)) + 1e-9) / (np.sqrt(np.mean(a ** 2)) + 1e-9)
            sortie[d:d + len(a)] = a * min(niveau, 4.0)

        if effet and effet != "Aucun":
            from .effets import transformer
            avance(0.94, f"Effet {effet}…")
            sortie = transformer(sortie, SR_SOURCE, effet)[: len(sortie)]
        avance(0.96, "Mixage final…")
        mix = sortie
        if garder_fond and fond and Path(fond).exists():
            f_audio, _ = librosa.load(fond, sr=SR_SOURCE, mono=True)
            n = min(len(f_audio), len(mix))
            mix = mix.copy()
            mix[:n] += f_audio[:n]
        pic = np.max(np.abs(mix)) + 1e-9
        if pic > 0.97:
            mix = mix * (0.97 / pic)
        avance(0.98, "Filigrane…")
        mix = filigrane(mix, SR_SOURCE)
        audio_final = travail / f"{_slug(Path(fichier).stem, 30)}_voix_{_slug(profil, 20)}.wav"
        sf.write(audio_final, mix.astype(np.float32), SR_SOURCE)

        resultat = {"audio": str(audio_final), "video": None}
        if Path(fichier).suffix.lower() in EXTENSIONS_VIDEO:
            video = audio_final.with_suffix(".mp4")
            base = [_ffmpeg(), "-y", "-loglevel", "error", "-i", str(fichier), "-i", str(audio_final),
                    "-map", "0:v:0", "-map", "1:a:0"]
            fin = ["-c:a", "aac", "-b:a", "192k", "-shortest", str(video)]
            for codec in (["-c:v", "copy"], ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]):
                # Réencoder une vidéo sur le processeur peut être plus lent que sa durée
                if _executer(base + codec + fin, delai=max(1800, 4 * len(mix) / SR_SOURCE)).returncode == 0 \
                        and video.exists():
                    resultat["video"] = str(video)
                    break

        noter_generation("changement_de_voix", profil, Path(fichier).name, usage, str(audio_final))
        hz = f"{source_hz:.0f} Hz → {cible_hz:.0f} Hz" if source_hz and cible_hz else "hauteur non mesurée"
        resultat["bilan"] = (f"{len(zones)} passage(s) converti(s) en {time.time()-t0:.0f} s · {hz}"
                             f" · fond {'remis' if garder_fond and fond else 'absent'}"
                             f" · RVC {'appliqué' if rvc_ok else 'non appliqué'}")
        if not isolation_disponible():
            resultat["bilan"] += "\n⚠️ Module d'isolation absent : le son du jeu a été transformé avec la voix."
        return resultat


def prise_en_dict(p: Prise) -> dict:
    return asdict(p)
