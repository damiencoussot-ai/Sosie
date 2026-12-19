"""Effets de personnage originaux, appliqués par-dessus n'importe quelle voix :
robot, hélium, monstre, fantôme, radio… Ce sont des transformations du son,
pas des copies de voix de personnes réelles ou de personnages existants."""
from __future__ import annotations

import tempfile
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import butter, fftconvolve, sosfilt

EFFETS = ["Aucun", "🤖 Robot", "🎈 Hélium", "🐭 Mini", "👹 Monstre", "🦹 Méchant", "👻 Fantôme", "📻 Radio"]


def _reverb(w: np.ndarray, sr: int, duree: float = 1.2, melange: float = 0.35) -> np.ndarray:
    n = int(duree * sr)
    rng = np.random.default_rng(7)
    reponse = rng.standard_normal(n) * np.exp(-np.linspace(0, 6, n))
    humide = fftconvolve(w, reponse)[: len(w)]      # par FFT : quelques ms même sur des minutes de son
    humide /= np.max(np.abs(humide)) + 1e-9
    return (1 - melange) * w + melange * humide * np.max(np.abs(w))


def _filtre(w: np.ndarray, sr: int, bas: float | None, haut: float | None) -> np.ndarray:
    if bas and haut:
        sos = butter(4, [bas, haut], btype="band", fs=sr, output="sos")
    elif haut:
        sos = butter(4, haut, btype="low", fs=sr, output="sos")
    else:
        sos = butter(4, bas, btype="high", fs=sr, output="sos")
    return sosfilt(sos, w)


def _hauteur(w: np.ndarray, sr: int, demi_tons: float) -> np.ndarray:
    return librosa.effects.pitch_shift(w, sr=sr, n_steps=demi_tons)


def transformer(w: np.ndarray, sr: int, effet: str) -> np.ndarray:
    w = np.asarray(w, dtype=np.float32)
    if not effet or effet == "Aucun" or len(w) < sr // 20:
        return w
    niveau_avant = float(np.sqrt(np.mean(w ** 2)))
    t = np.arange(len(w)) / sr
    if effet == "🤖 Robot":
        w = w * np.sin(2 * np.pi * 55 * t)                     # modulation métallique
        w = np.round(w * 24) / 24                               # léger grain numérique
        w = _reverb(w, sr, 0.25, 0.15)
    elif effet == "🎈 Hélium":
        w = _hauteur(w, sr, 7)
    elif effet == "🐭 Mini":
        w = _filtre(_hauteur(w, sr, 12), sr, 250, None)
    elif effet == "👹 Monstre":
        w = _hauteur(w, sr, -8)
        w = np.tanh(w * 3) / np.tanh(3)                         # grondement saturé
        w = _filtre(w, sr, None, 3500)
    elif effet == "🦹 Méchant":
        w = _reverb(_hauteur(w, sr, -4), sr, 1.0, 0.3)
    elif effet == "👻 Fantôme":
        w = _hauteur(w, sr, 2)
        w = w * (0.75 + 0.25 * np.sin(2 * np.pi * 5 * t))      # tremblement
        w = _reverb(w, sr, 2.2, 0.55)
    elif effet == "📻 Radio":
        w = _filtre(w, sr, 350, 3200)
        w = np.tanh(w * 2.5) / np.tanh(2.5)
        w = w + np.random.default_rng(3).standard_normal(len(w)) * 0.004
    # Même volume qu'avant l'effet (Sosie garde ses sons à -16 LUFS) : on ne
    # remonte jamais un son faible au maximum, on évite juste la saturation.
    niveau_apres = float(np.sqrt(np.mean(w ** 2))) + 1e-9
    w = w * (niveau_avant / niveau_apres)
    pic = float(np.max(np.abs(w))) + 1e-9
    if pic > 0.97:
        w = w * (0.97 / pic)
    return w.astype(np.float32)


def appliquer_fichier(fichier: str, effet: str) -> str:
    """Renvoie un nouveau fichier avec l'effet (ou le même si « Aucun »)."""
    if not effet or effet == "Aucun":
        return fichier
    w, sr = librosa.load(fichier, sr=None, mono=True)
    cible = Path(tempfile.mkdtemp(prefix="sosie_effet_")) / (Path(fichier).stem + "_effet.wav")
    sf.write(cible, transformer(w, sr, effet), sr)
    return str(cible)
