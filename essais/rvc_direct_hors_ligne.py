"""Voix entraînée EN DIRECT, sans micro : le même convertisseur que pendant une partie (temps_reel_seedvc.py),
nourri bloc par bloc avec un fichier de parole. Dossier courant : le dossier applio.
    python rvc_direct_hors_ligne.py <reglages.json>   (pth, index, fichier, sortie)"""
import json
import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getcwd())
sys.path.insert(1, str(RACINE))

import librosa        # noqa: E402
import numpy as np    # noqa: E402
import soundfile as sf  # noqa: E402

import temps_reel_seedvc as T   # noqa: E402

cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
from rvc.realtime.core import AUDIO_SAMPLE_RATE, VoiceChanger   # noqa: E402

sr = AUDIO_SAMPLE_RATE
vc = VoiceChanger(block_frame=int(0.2 * sr), cross_fade_overlap_size=0.05, extra_convert_size=1.0,
                  model_path=cfg["pth"], index_path=cfg["index"], f0_method="rmvpe", embedder_model="contentvec",
                  embedder_model_custom=None, silent_threshold=-55, vad_enabled=False, sid=0)
reglages = {"demi_tons": 0, "index_rate": 0.5, "protect": 0.33}
# calibrage réel (sur le processeur de la machine d'essai, il finit sur les blocs longs ou échoue proprement)
temps = []


def mesurer(extra, bloc):
    conv = T.ConvertisseurRVC(vc, sr, bloc, extra, reglages)
    x = (0.1 * np.sin(2 * np.pi * 140 * np.arange(conv.block) / sr)).astype(np.float32)
    conv.traiter(x)
    t0 = time.perf_counter()
    conv.traiter(x)
    temps.append(time.perf_counter() - t0)
    return temps[-1]


try:
    extra, bloc = T.calibrer_rvc(mesurer)
    print(f"calibrage : contexte {extra} s, bloc {bloc} s")
except RuntimeError as e:
    print(f"calibrage : {e} (normal sur un processeur de machine d'essai) -> bloc 0,4 s pour la suite")
    extra, bloc = 0.5, 0.4
conv = T.ConvertisseurRVC(vc, sr, bloc, extra, reglages)
niveau = T.Niveau()
parole, _ = librosa.load(cfg["fichier"], sr=sr)
parole = np.concatenate([np.zeros(int(0.3 * sr), np.float32), parole, np.zeros(int(0.5 * sr), np.float32)])
sorties = []
for debut in range(0, len(parole) - conv.block, conv.block):
    bloc_audio = parole[debut: debut + conv.block]
    s = niveau.traiter(conv.traiter(bloc_audio), voix=True)
    assert len(s) == conv.block, (len(s), conv.block)
    sorties.append(s)
# pause puis reprise (bouton Arrêter puis Activer) : tampons remis à zéro, la conversion repart
conv.reinitialiser()
assert len(conv.traiter(parole[: conv.block])) == conv.block
# push-to-talk relâché : la vraie voix passe telle quelle
assert np.allclose(conv.traiter(parole[: conv.block], transformer=False), parole[: conv.block])
sortie = np.concatenate(sorties)
sf.write(cfg["sortie"], sortie, sr)
crete, rms = float(np.max(np.abs(sortie))), float(np.sqrt(np.mean(sortie ** 2)))
print(f"{len(sorties)} blocs de {bloc} s convertis : crête {crete:.2f}, niveau {rms:.3f}, "
      f"temps moyen d'un bloc {np.mean(temps) * 1000:.0f} ms (calibrage)")
assert crete > 0.02 and crete <= 0.9, "sortie muette ou saturée"
print("Voix entraînée en direct (hors ligne) : OK")
