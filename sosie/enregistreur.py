"""Enregistre le son du PC (Discord, jeu, vidéo en cours…) ou un micro,
directement depuis Sosie."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000


class Enregistreur:
    def __init__(self):
        self._fil = None
        self.erreur = None
        self._stop = threading.Event()
        self._blocs: list[np.ndarray] = []
        self.debut = 0.0

    @staticmethod
    def sources() -> list[str]:
        """« Son du PC : … » (boucle de la sortie) puis les micros."""
        import soundcard as sc
        liste = [f"Son du PC : {h.name}" for h in sc.all_speakers()]
        liste += [f"Micro : {m.name}" for m in sc.all_microphones()]
        return liste

    def demarrer(self, source: str) -> str:
        import soundcard as sc
        if self._fil:
            return "Un enregistrement est déjà en cours."
        if not source or source.startswith("Indisponible"):
            return "Aucune source d'enregistrement disponible."
        nom = source.split(" : ", 1)[-1]
        if source.startswith("Son du PC"):
            appareil = sc.get_microphone(nom, include_loopback=True)
        else:
            appareil = sc.get_microphone(nom)
        self._stop.clear()
        self._blocs = []
        self.erreur = None

        def boucle():
            if sys.platform == "win32":
                # Windows exige d'initialiser COM dans chaque fil qui enregistre
                import ctypes
                ctypes.windll.ole32.CoInitializeEx(None, 0)
            try:
                with appareil.recorder(samplerate=SR, channels=1) as r:
                    while not self._stop.is_set():
                        self._blocs.append(np.asarray(r.record(numframes=SR // 10))[:, 0].astype(np.float32))
            except Exception as e:
                self.erreur = str(e)

        self._fil = threading.Thread(target=boucle, daemon=True)
        self._fil.start()
        self.debut = time.time()
        return f"⏺ Enregistrement en cours ({source})… clique sur Arrêter quand c'est bon."

    def arreter(self) -> tuple[str | None, str]:
        if not self._fil:
            return None, "Aucun enregistrement en cours."
        self._stop.set()
        self._fil.join(timeout=3)
        self._fil = None
        if not self._blocs:
            return None, f"Rien n'a été enregistré.{' Erreur : ' + self.erreur if self.erreur else ''}"
        audio = np.concatenate(self._blocs)
        cible = Path(tempfile.mkdtemp(prefix="sosie_rec_")) / f"enregistrement_{time.strftime('%H%M%S')}.wav"
        sf.write(cible, audio, SR)
        return str(cible), f"Enregistré : {len(audio)/SR:.0f} s."
