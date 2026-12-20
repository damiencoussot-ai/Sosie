"""Capture rapide : enregistrer quand tu veux, même en plein Discord ou en jeu.

- Sosie garde en mémoire les dernières secondes (30 par défaut) de ce que tu entends (son du PC :
  tes potes sur Discord, le jeu…) et de ton micro. Rien n'est écrit sur le disque tant que tu ne
  demandes rien.
- Un raccourci (ctrl+alt+r par défaut) garde ces dernières secondes dans un fichier.
- Un autre (ctrl+alt+e) démarre puis arrête un enregistrement aussi long que tu veux (30 min au plus),
  écrit au fur et à mesure sur le disque : pas de mémoire qui gonfle.
- Un petit bip dans ton casque confirme : un bip = gardé, deux bips = enregistrement démarré.

Les deux sources ont chacune leur fil (WASAPI partagé : elles ne gênent ni Discord ni la soundboard)
et sont mélangées seulement à l'enregistrement du fichier.
"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .journal import log
RACINE = Path(__file__).resolve().parent.parent   # sans importer le moteur (torch) : module léger

SR = 48000
BLOC = SR // 20                    # 50 ms
DOSSIER_CAPTURES = RACINE / "captures"
DUREE_MAX_LIBRE = 30 * 60          # enregistrement libre : 30 minutes au plus
DOSSIER_EN_COURS = DOSSIER_CAPTURES / "en_cours"   # enregistrement libre en cours, récupéré après un arrêt brutal
MAX_CAPTURES = 200                 # au-delà, les plus anciennes sont effacées


class _Anneau:
    """Les N dernières secondes d'une source, en mémoire (tableau circulaire)."""

    def __init__(self, secondes: float):
        self.verrou = threading.Lock()
        self.redimensionner(secondes)

    def redimensionner(self, secondes: float):
        with getattr(self, "verrou", threading.Lock()):
            self.taille = int(max(5, secondes) * SR)
            self.donnees = np.zeros(self.taille, dtype=np.float32)
            self.pos = 0
            self.rempli = 0

    def ajouter(self, x: np.ndarray):
        with self.verrou:
            n = len(x)
            if n >= self.taille:
                self.donnees[:] = x[-self.taille:]
                self.pos, self.rempli = 0, self.taille
                return
            fin = self.pos + n
            if fin <= self.taille:
                self.donnees[self.pos:fin] = x
            else:
                k = self.taille - self.pos
                self.donnees[self.pos:] = x[:k]
                self.donnees[:n - k] = x[k:]
            self.pos = fin % self.taille
            self.rempli = min(self.taille, self.rempli + n)

    def dernieres(self, secondes: float) -> np.ndarray:
        with self.verrou:
            n = min(self.rempli, int(secondes * SR))
            if n == 0:
                return np.zeros(0, dtype=np.float32)
            debut = (self.pos - n) % self.taille
            if debut + n <= self.taille:
                return self.donnees[debut:debut + n].copy()
            return np.concatenate([self.donnees[debut:], self.donnees[:(debut + n) % self.taille]])


def melanger(*pistes: np.ndarray) -> np.ndarray:
    """Mélange des pistes calées sur la fin (le moment où tu as appuyé), sans saturer."""
    pistes = [p for p in pistes if p is not None and len(p)]
    if not pistes:
        return np.zeros(0, dtype=np.float32)
    n = max(len(p) for p in pistes)
    sortie = np.zeros(n, dtype=np.float32)
    for p in pistes:
        sortie[n - len(p):] += p
    crete = float(np.max(np.abs(sortie))) if n else 0.0
    if crete > 0.99:
        sortie *= 0.99 / crete
    return sortie


def _bip(nombre: int = 1):
    """Petit bip de confirmation dans le casque, sans bloquer (Windows seulement)."""
    if sys.platform != "win32":
        return
    try:
        import winsound
        t = np.arange(int(0.07 * SR)) / SR
        ton = (0.25 * np.sin(2 * np.pi * 1320 * t) * np.hanning(len(t))).astype(np.float32)
        silence = np.zeros(int(0.06 * SR), dtype=np.float32)
        son = np.concatenate([np.concatenate([ton, silence]) for _ in range(nombre)])
        fichier = Path(tempfile.gettempdir()) / f"sosie_bip_{nombre}.wav"
        if not fichier.exists():
            sf.write(fichier, son, SR, subtype="PCM_16")
        winsound.PlaySound(str(fichier), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception as e:
        log.warning(f"bip : {e}")


class _Source:
    """Un fil qui enregistre en continu une source (son du PC ou micro) et se relance tout seul
    si l'appareil disparaît (casque débranché, changement de sortie par défaut)."""

    def __init__(self, nom: str, ouvrir, anneau: _Anneau):
        self.nom = nom
        self.ouvrir = ouvrir        # fonction qui renvoie un appareil soundcard (ou lève une erreur)
        self.anneau = anneau
        self.arret = threading.Event()
        self.fichier_libre: sf.SoundFile | None = None
        self.verrou_libre = threading.Lock()
        self.erreur = ""
        self.appareil = ""
        self.fil = threading.Thread(target=self._boucle, daemon=True, name=f"capture-{nom}")
        self.fil.start()

    def _boucle(self):
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)   # COM obligatoire dans chaque fil qui enregistre
        while not self.arret.is_set():
            try:
                appareil = self.ouvrir()
                self.appareil = getattr(appareil, "name", "")
                with appareil.recorder(samplerate=SR, channels=1, blocksize=BLOC) as r:
                    self.erreur = ""
                    n = 0
                    while not self.arret.is_set():
                        x = np.asarray(r.record(numframes=BLOC), dtype=np.float32)
                        x = x[:, 0] if x.ndim == 2 else x
                        x = np.nan_to_num(x)
                        self.anneau.ajouter(x)
                        with self.verrou_libre:
                            if self.fichier_libre is not None:
                                self.fichier_libre.write(x)
                                n += 1
                                if n % 40 == 0:   # toutes les 2 s : en-tête à jour, rien de perdu si Sosie est coupé
                                    self.fichier_libre.flush()
            except Exception as e:
                if not self.arret.is_set():
                    self.erreur = str(e)
                    log.warning(f"capture {self.nom} : {e} (nouvel essai dans 2 s)")
                    self.arret.wait(2)

    def commencer_fichier(self, chemin: Path):
        with self.verrou_libre:
            self.fichier_libre = sf.SoundFile(chemin, "w", samplerate=SR, channels=1, subtype="PCM_16")

    def finir_fichier(self):
        with self.verrou_libre:
            if self.fichier_libre is not None:
                self.fichier_libre.close()
                self.fichier_libre = None

    def arreter(self):
        self.arret.set()
        self.finir_fichier()


def _ouvrir_son_du_pc():
    import soundcard as sc
    sortie = sc.default_speaker()
    return sc.get_microphone(sortie.id, include_loopback=True)


def _ouvrir_micro(nom_prefere: str | None):
    """Ton vrai micro : celui choisi dans Sosie, sinon le micro par défaut, mais jamais CABLE Output
    (souvent réglé par défaut pour les jeux : ce serait la soundboard, pas ta voix)."""
    import soundcard as sc
    micros = [m for m in sc.all_microphones() if "cable" not in m.name.lower()]
    if nom_prefere:
        n = nom_prefere.lower()
        for m in micros:
            if m.name.lower() in n or n in m.name.lower():
                return m
    defaut = sc.default_microphone()
    if "cable" not in defaut.name.lower():
        return defaut
    if micros:
        return micros[0]
    raise RuntimeError("aucun micro trouvé (hors CABLE)")


class CaptureRapide:
    def __init__(self):
        self.recuperes = recuperer_enregistrements()
        self.secondes = 30.0
        self.anneau_pc = _Anneau(self.secondes + 5)
        self.anneau_micro = _Anneau(self.secondes + 5)
        self.src_pc: _Source | None = None
        self.src_micro: _Source | None = None
        self.ecouteur = None
        self.libre_debut = 0.0
        self.libre_fichiers: list[Path] = []
        self.libre_minuteur: threading.Timer | None = None
        self.verrou = threading.RLock()
        self.dernier_message = ""

    # ------------------------------------------------------------ état
    @property
    def active(self) -> bool:
        return self.src_pc is not None or self.src_micro is not None

    @property
    def en_enregistrement(self) -> bool:
        return self.libre_debut > 0

    def etat(self) -> str:
        if not self.active:
            return "⚪ Capture rapide arrêtée"
        if self.en_enregistrement:
            d = int(time.time() - self.libre_debut)
            return f"🔴 Enregistrement en cours : {d // 60}:{d % 60:02d}"
        erreurs = [s.erreur for s in (self.src_pc, self.src_micro) if s and s.erreur]
        if erreurs:
            return "🟠 Capture rapide : " + erreurs[0][:120]
        return f"🟢 Capture rapide prête : les {int(self.secondes)} dernières secondes sont gardées en mémoire"

    # ------------------------------------------------------------ marche / arrêt
    def demarrer(self, son_pc: bool, micro: bool, secondes: float, nom_micro: str | None = None,
                 raccourci_garder: str = "ctrl+alt+r", raccourci_libre: str = "ctrl+alt+e") -> str:
        with self.verrou:
            self.arreter()
            self.secondes = float(max(10, min(120, secondes)))
            self.anneau_pc.redimensionner(self.secondes + 5)
            self.anneau_micro.redimensionner(self.secondes + 5)
            if son_pc:
                self.src_pc = _Source("son du PC", _ouvrir_son_du_pc, self.anneau_pc)
            if micro:
                self.src_micro = _Source("micro", lambda: _ouvrir_micro(nom_micro), self.anneau_micro)
            refuses = self._raccourcis(raccourci_garder, raccourci_libre)
        msg = self.etat() if self.active else "⚪ Capture rapide arrêtée : coche au moins une source."
        if refuses:
            msg += f" · raccourci refusé : {', '.join(refuses)}"
        return msg

    def arreter(self):
        with self.verrou:
            if self.en_enregistrement:
                self.arreter_libre()
            for s in (self.src_pc, self.src_micro):
                if s:
                    s.arreter()
            self.src_pc = self.src_micro = None
            if self.ecouteur:
                try:
                    self.ecouteur.stop()
                except Exception:
                    pass
                self.ecouteur = None

    def _raccourcis(self, garder: str, libre: str) -> list[str]:
        from .soundboard import vers_pynput
        try:
            from pynput import keyboard
        except Exception:
            return []
        liens, refuses = {}, []
        for brut, action in ((garder, self.garder), (libre, self.basculer_libre)):
            r = vers_pynput(brut)
            try:
                if not r:
                    raise ValueError
                keyboard.HotKey.parse(r)
            except Exception:
                if brut:
                    refuses.append(brut)
                continue
            liens[r] = (lambda a=action: self._sans_erreur(a))
        if liens:
            self.ecouteur = keyboard.GlobalHotKeys(liens)
            self.ecouteur.start()
        return refuses

    @staticmethod
    def _sans_erreur(action):
        try:
            action()
        except Exception as e:
            log.error(f"capture : {e}")

    # ------------------------------------------------------------ garder les dernières secondes
    def garder(self) -> tuple[str | None, str]:
        if not self.active:
            return None, "Active d'abord la capture rapide."
        audio = melanger(self.anneau_pc.dernieres(self.secondes) if self.src_pc else None,
                         self.anneau_micro.dernieres(self.secondes) if self.src_micro else None)
        if len(audio) < SR // 2 or float(np.max(np.abs(audio))) < 1e-4:
            self.dernier_message = "Rien à garder : aucun son ces dernières secondes."
            return None, self.dernier_message
        chemin = self._nouveau_fichier("replay")
        sf.write(chemin, audio, SR, subtype="PCM_16")
        _bip(1)
        self._menage()
        self.dernier_message = f"💾 Gardé : {chemin.name} ({len(audio) / SR:.0f} s)"
        log.info(self.dernier_message)
        return str(chemin), self.dernier_message

    # ------------------------------------------------------------ enregistrement libre
    def basculer_libre(self) -> tuple[str | None, str]:
        return self.arreter_libre() if self.en_enregistrement else (None, self.demarrer_libre())

    def demarrer_libre(self) -> str:
        with self.verrou:
            if not self.active:
                return "Active d'abord la capture rapide."
            if self.en_enregistrement:
                return self.etat()
            dossier = DOSSIER_EN_COURS / time.strftime("%Y-%m-%d_%H-%M-%S")
            dossier.mkdir(parents=True, exist_ok=True)
            self.libre_fichiers = []
            for s, nom in ((self.src_pc, "pc"), (self.src_micro, "micro")):
                if s:
                    f = dossier / f"{nom}.wav"
                    s.commencer_fichier(f)
                    self.libre_fichiers.append(f)
            self.libre_debut = time.time()
            self.libre_minuteur = threading.Timer(DUREE_MAX_LIBRE, lambda: self._sans_erreur(self.arreter_libre))
            self.libre_minuteur.daemon = True
            self.libre_minuteur.start()
        _bip(2)
        self.dernier_message = "🔴 Enregistrement démarré : réappuie sur le raccourci pour l'arrêter."
        return self.dernier_message

    def arreter_libre(self) -> tuple[str | None, str]:
        with self.verrou:
            if not self.en_enregistrement:
                return None, "Aucun enregistrement en cours."
            for s in (self.src_pc, self.src_micro):
                if s:
                    s.finir_fichier()
            if self.libre_minuteur:
                self.libre_minuteur.cancel()
                self.libre_minuteur = None
            duree = time.time() - self.libre_debut
            self.libre_debut = 0.0
            fichiers = [f for f in self.libre_fichiers if f.exists()]
            self.libre_fichiers = []
        chemin = self._nouveau_fichier("enregistrement")
        _melanger_fichiers(fichiers, chemin)
        for f in fichiers:
            try:
                f.unlink()
                f.parent.rmdir()
            except OSError:
                pass
        _bip(1)
        self._menage()
        d = int(round(duree))
        self.dernier_message = f"💾 Enregistrement gardé : {chemin.name} ({d // 60} min {d % 60:02d} s)" if d >= 60 \
            else f"💾 Enregistrement gardé : {chemin.name} ({d} s)"
        log.info(self.dernier_message)
        return str(chemin), self.dernier_message

    # ------------------------------------------------------------ fichiers
    @staticmethod
    def _nouveau_fichier(prefixe: str) -> Path:
        DOSSIER_CAPTURES.mkdir(parents=True, exist_ok=True)
        base = f"{prefixe}_{time.strftime('%Y-%m-%d_%H-%M-%S')}"
        chemin = DOSSIER_CAPTURES / f"{base}.wav"
        n = 2
        while chemin.exists():
            chemin = DOSSIER_CAPTURES / f"{base}_{n}.wav"
            n += 1
        return chemin

    @staticmethod
    def _menage():
        fichiers = sorted(DOSSIER_CAPTURES.glob("*.wav"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in fichiers[MAX_CAPTURES:]:
            for x in (f, f.with_suffix(".txt")):
                try:
                    x.unlink()
                except OSError:
                    pass


def recuperer_enregistrements() -> list[str]:
    """Enregistrements libres interrompus (Sosie fermé ou PC éteint pendant l'enregistrement) :
    leurs pistes ont été écrites au fur et à mesure, on les mélange en un fichier normal."""
    faits = []
    if not DOSSIER_EN_COURS.is_dir():
        return faits
    for dossier in sorted(p for p in DOSSIER_EN_COURS.iterdir() if p.is_dir()):
        pistes = []
        for f in sorted(dossier.glob("*.wav")):
            try:
                if sf.info(f).frames > 0:
                    pistes.append(f)
            except Exception as e:
                log.warning(f"piste illisible {f.name} : {e}")
        if pistes:
            DOSSIER_CAPTURES.mkdir(parents=True, exist_ok=True)
            cible = DOSSIER_CAPTURES / f"enregistrement_{dossier.name}_recupere.wav"
            try:
                _melanger_fichiers(pistes, cible)
                faits.append(str(cible))
                log.info(f"enregistrement interrompu récupéré : {cible.name}")
            except Exception as e:
                log.error(f"récupération de {dossier.name} impossible : {e}")
                continue
        import shutil
        shutil.rmtree(dossier, ignore_errors=True)
    return faits


def lister_captures() -> list[str]:
    """Les captures, la plus récente en premier."""
    if not DOSSIER_CAPTURES.is_dir():
        return []
    return [str(f) for f in sorted(DOSSIER_CAPTURES.glob("*.wav"), key=lambda f: f.stat().st_mtime, reverse=True)]


def _melanger_fichiers(fichiers: list[Path], cible: Path, bloc_s: float = 10.0):
    """Mélange les pistes de l'enregistrement libre morceau par morceau (peu de mémoire),
    calées sur le début. Une piste plus courte (source coupée un moment) est complétée par du silence."""
    if not fichiers:
        sf.write(cible, np.zeros(SR // 10, dtype=np.float32), SR, subtype="PCM_16")
        return
    lecteurs = [sf.SoundFile(f) for f in fichiers]
    try:
        total = max(l.frames for l in lecteurs)
        taille = int(bloc_s * SR)

        def morceaux():
            for l in lecteurs:
                l.seek(0)
            fait = 0
            while fait < total:
                n = min(taille, total - fait)
                somme = np.zeros(n, dtype=np.float32)
                for l in lecteurs:
                    x = l.read(n, dtype="float32")
                    x = x[:, 0] if x.ndim == 2 else x
                    somme[:len(x)] += x
                yield somme
                fait += n

        # 1er passage : crête globale, pour éviter la saturation sans changer le volume d'un morceau à l'autre
        crete = max((float(np.max(np.abs(m))) for m in morceaux()), default=0.0)
        gain = 0.99 / crete if crete > 0.99 else 1.0
        with sf.SoundFile(cible, "w", samplerate=SR, channels=1, subtype="PCM_16") as sortie:
            for m in morceaux():
                sortie.write(m * gain)
    finally:
        for l in lecteurs:
            l.close()


# ---------------------------------------------------------------- ce qui a été dit (texte cherchable)
def texte_de(fichier: str) -> str:
    try:
        return Path(fichier).with_suffix(".txt").read_text(encoding="utf-8")
    except OSError:
        return ""


class Transcripteur:
    """En arrière-plan, met par écrit ce qui est dit dans chaque capture (à côté, en .txt), pour pouvoir
    retrouver un extrait en tapant un mot. Travaille sur le processeur, une capture à la fois, les plus
    récentes d'abord ; une capture qui échoue n'est pas retentée sans fin."""

    def __init__(self, transcrire):
        self.transcrire = transcrire        # transcrire(chemin) -> texte
        self.echecs: set[str] = set()
        self.en_cours = ""
        self.actif = threading.Event()
        threading.Thread(target=self._boucle, daemon=True, name="transcription").start()

    def _boucle(self):
        while True:
            self.actif.wait()
            a_faire = [f for f in lister_captures()
                       if f not in self.echecs and not Path(f).with_suffix(".txt").exists()]
            if not a_faire:
                time.sleep(5)
                continue
            f = a_faire[0]
            self.en_cours = Path(f).name
            try:
                texte = self.transcrire(f).strip()
                Path(f).with_suffix(".txt").write_text(texte or "(rien de compréhensible)", encoding="utf-8")
            except Exception as e:
                log.warning(f"transcription de {Path(f).name} : {e}")
                self.echecs.add(f)
            finally:
                self.en_cours = ""
