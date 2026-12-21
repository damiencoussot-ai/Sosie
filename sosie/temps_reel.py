"""Voix en direct.

Moteur principal : Seed-VC (temps_reel_seedvc.py). Sans aucun entraînement,
30 secondes de la voix de ton ami suffisent ; le son reste naturel (pas
d'effet robot) et les réglages sont choisis automatiquement selon ta carte.
Moteur de secours : Applio, si un modèle RVC entraîné existe et que Seed-VC
n'est pas installé."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .journal import log, noter_generation
from .moteur import RACINE, config, fiche_profil, hauteur_mediane, valider_profil, verifier_usage


def modele_rvc(profil: str) -> dict | None:
    """Le modèle RVC configuré pour cette voix, s'il existe vraiment."""
    cfg = config()
    applio = Path(cfg.get("applio_dossier", ""))
    m = cfg.get("rvc", {}).get(profil, {})
    python = applio / "env" / "python.exe"
    if applio.exists() and python.exists() and m.get("pth") and Path(m["pth"]).exists():
        return {"applio": str(applio), "python": str(python), **m}
    return None


DOSSIER_SEEDVC = RACINE / "seedvc"


def seedvc_disponible() -> bool:
    return (DOSSIER_SEEDVC / "real-time-gui.py").exists()


def moteur_direct(profil: str) -> str | None:
    """« rvc » (voix entraînée par Sosie : la plus fidèle), « seedvc » (copie à la volée),
    « applio » (modèle d'un Applio installé à part) ou None si aucun moteur n'est utilisable."""
    from .entrainement import applio_disponible, modele_entraine
    if modele_entraine(profil) and applio_disponible():
        return "rvc"
    if seedvc_disponible():
        return "seedvc"
    if modele_rvc(profil):
        return "applio"
    return None


def demi_tons_auto(profil: str, ma_hauteur: float | None) -> int:
    """Écart de hauteur entre ta voix et celle du profil (homme -> femme ≈ +12)."""
    cible = fiche_profil(profil).get("hauteur_hz")
    if not cible or not ma_hauteur:
        return 0
    return int(np.clip(round(12 * np.log2(cible / ma_hauteur)), -14, 14))


def enregistrer_micro(nom_micro: str, secondes: float) -> tuple[np.ndarray, int]:
    """Quelques secondes du micro choisi : (son mono, fréquence)."""
    import sounddevice as sd
    from .soundboard import Soundboard
    index = Soundboard.index_par_nom(nom_micro, entree=True)
    if index is None:
        raise ValueError("Micro introuvable : clique sur Actualiser.")
    sr = int(sd.query_devices(index)["default_samplerate"])
    try:
        extra = sd.WasapiSettings(auto_convert=True)
    except Exception:
        extra = None
    audio = sd.rec(int(secondes * sr), samplerate=sr, channels=1, dtype="float32", device=index,
                   extra_settings=extra)
    sd.wait()
    return audio[:, 0], sr


def mesurer_ma_voix(nom_micro: str, secondes: float = 5.0) -> tuple[float | None, float]:
    """Enregistre quelques secondes au micro : (hauteur moyenne en Hz, niveau en dB)."""
    audio, sr = enregistrer_micro(nom_micro, secondes)
    niveau = float(20 * np.log10(np.sqrt(np.mean(audio ** 2)) + 1e-9))
    return hauteur_mediane(audio, sr), niveau


def reference_direct(refs: list[Path], dossier: Path, duree_max: float = 15.0) -> tuple[Path, float]:
    """Extrait de référence pour la voix en direct : les meilleurs passages de la voix mis bout à bout
    (silences retirés, volume égalisé), jusqu'à 15 s. Avant : 5 s d'un seul passage, timbre peu fidèle."""
    import librosa
    import numpy as np
    import soundfile as sf
    sr = 22050
    morceaux, total = [], 0.0
    pause = np.zeros(int(0.12 * sr), dtype=np.float32)
    for r in refs:
        try:
            audio, _ = librosa.load(str(r), sr=sr, mono=True)
        except Exception as e:
            log.warning(f"référence illisible {r.name} : {e}")
            continue
        for debut, fin in librosa.effects.split(audio, top_db=35):
            bout = audio[debut:fin]
            if len(bout) < 0.3 * sr:
                continue
            crete = float(np.max(np.abs(bout))) or 1.0
            rms = float(np.sqrt(np.mean(bout ** 2))) or 1e-4
            bout = bout * min(0.1 / rms, 0.95 / crete)          # même volume pour chaque morceau
            morceaux += [bout.astype(np.float32), pause]
            total += len(bout) / sr + 0.12
            if total >= duree_max:
                break
        if total >= duree_max:
            break
    if not morceaux:
        return refs[0], 5.0
    audio = np.concatenate(morceaux)[: int(duree_max * sr)]
    sortie = dossier / "reference_direct.wav"
    sf.write(sortie, audio, sr)
    return sortie, len(audio) / sr


class TempsReel:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lignes: list[str] = []
        self.profil = ""
        self.moteur = ""
        self.alerte = ""
        self.en_pause = False       # modèle chargé, son coupé : relancer la même voix est instantané
        self.cle = None             # réglages du moteur en cours (pour savoir si on peut le reprendre)
        self.nb_pret = 0
        self.minuteur: threading.Timer | None = None

    @property
    def vivant(self) -> bool:
        p = self.proc
        return p is not None and p.poll() is None

    @property
    def actif(self) -> bool:
        return self.vivant and not self.en_pause

    def regler_ecoute(self, volume: float) -> bool:
        """Volume du retour de ta voix transformée dans le casque, sans couper la voix (0 = muet).
        Vrai si appliqué tout de suite ; l'autre moteur (Applio) le prend au prochain démarrage."""
        if self.actif and self.moteur == "seedvc":
            self.envoyer(f"ecoute {max(0.0, min(1.5, float(volume))):.2f}")
            return True
        return False

    def regler_fin(self, demi_tons: int | None = None, fidelite: float | None = None) -> bool:
        """Voix entraînée : hauteur et fidélité du timbre changées en direct. Vrai si appliqué."""
        if not (self.actif and self.moteur == "rvc"):
            return False
        if demi_tons is not None:
            self.envoyer(f"hauteur {int(demi_tons)}")
        if fidelite is not None:
            self.envoyer(f"index {float(fidelite):.2f}")
        return True

    def envoyer(self, ordre: str):
        """Ordre au moteur en marche (« ptt 1 », « ptt 0 »…). Sans effet s'il est arrêté."""
        try:
            p = self.proc
            if p is not None and p.poll() is None:
                p.stdin.write(ordre + "\n")
                p.stdin.flush()
        except Exception as e:
            log.warning(f"ordre « {ordre} » non transmis : {e}")

    def demarrer(self, profil: str, usage: str, micro: str, sortie: str, ecoute: str | None,
                 demi_tons: int, latence_ms: int, ptt: bool = False, antibruit: str = "doux",
                 volume_ecoute: float = 0.6, fidelite: float | None = None, reactivite: str = "equilibree"):
        """Générateur : renvoie l'avancement, puis « en direct »."""
        valider_profil(profil)
        verifier_usage(profil, usage)
        if not micro or not sortie:
            raise ValueError("Choisis ton micro et le micro virtuel (CABLE Input).")
        moteur = moteur_direct(profil)
        if moteur is None:
            raise ValueError("Le moteur de voix en direct n'est pas installé : relance installer.bat "
                             "(il faut une carte graphique NVIDIA ou AMD).")
        cle = (moteur, profil, micro, sortie, ecoute or "", int(demi_tons), bool(ptt), antibruit, reactivite,
               _empreinte_voix(profil))
        if self.vivant and self.en_pause and self.cle == cle:
            # même voix, mêmes appareils : le modèle est déjà chargé et calibré, on rouvre juste le son
            yield "⏳ Reprise de la voix…"
            avant = self.nb_pret
            if moteur == "seedvc":
                self.envoyer(f"ecoute {float(volume_ecoute):.2f}")
            if moteur == "rvc" and fidelite is not None:
                self.envoyer(f"index {float(fidelite):.2f}")
            self.envoyer("reprendre")
            debut = time.time()
            while time.time() - debut < 15 and self.vivant:
                if self.nb_pret > avant:
                    self._annuler_minuteur()
                    self.en_pause = False
                    log.info(f"voix en direct « {profil} » reprise en {time.time() - debut:.1f} s")
                    yield f"🟢 EN DIRECT : tu parles avec la voix de « {profil} » (reprise instantanée)."
                    return
                if any(l.startswith("ERREUR_REPRISE") for l in self.lignes[-5:]):
                    break
                time.sleep(0.1)
            log.warning("reprise de la voix en direct impossible : redémarrage complet")
        self.arreter()
        self.moteur = moteur
        fichier = Path(tempfile.mkdtemp(prefix="sosie_direct_")) / "reglages.json"
        if moteur == "seedvc":
            from .moteur import references
            refs = references(profil)
            if not refs:
                raise ValueError("Cette voix n'a pas encore d'extrait de référence : refais l'analyse dans 🎤 Voix.")
            reference, duree_ref = reference_direct(refs, fichier.parent)
            reglages = {"reference": str(reference), "micro": micro, "sortie": sortie, "ecoute": ecoute or "",
                        "prompt_s": min(15.0, duree_ref), "ptt": bool(ptt), "antibruit": antibruit,
                        "reactivite": reactivite,
                        "volume_ecoute": float(volume_ecoute)}
            commande = [sys.executable, str(RACINE / "temps_reel_seedvc.py"), str(fichier)]
            dossier = str(DOSSIER_SEEDVC)
            env_sup = {}
        elif moteur == "rvc":
            from .entrainement import DOSSIER_APPLIO, _environnement, modele_entraine
            modele = modele_entraine(profil)
            reglages = {"moteur": "rvc", "pth": modele["pth"], "index": modele.get("index", ""),
                        # l'index rapproche le timbre de celui appris ; sans index, on s'en passe
                        "index_rate": (0.5 if fidelite is None else float(fidelite)) if modele.get("index") else 0.0,
                        "protect": 0.33,
                        "demi_tons": int(demi_tons), "micro": micro, "sortie": sortie, "ecoute": ecoute or "",
                        "ptt": bool(ptt), "antibruit": antibruit, "volume_ecoute": float(volume_ecoute),
                        "reactivite": reactivite}
            commande = [sys.executable, str(RACINE / "temps_reel_seedvc.py"), str(fichier)]
            dossier = str(DOSSIER_APPLIO)
            env_sup = _environnement()
        else:
            modele = modele_rvc(profil)
            reglages = {"applio": modele["applio"], "pth": modele["pth"], "index": modele.get("index", ""),
                        "index_rate": modele.get("index_rate", 0.5), "micro": micro, "sortie": sortie,
                        "ecoute": ecoute or "", "demi_tons": int(demi_tons), "latence_ms": int(latence_ms),
                        "ptt": bool(ptt), "volume_ecoute": float(volume_ecoute)}
            commande = [modele["python"], str(RACINE / "temps_reel_applio.py"), str(fichier)]
            dossier = modele["applio"]
            env_sup = {}
        reglages["cache_calibrage"] = str(RACINE / "calibrage_direct.json")
        fichier.write_text(json.dumps(reglages, ensure_ascii=False), encoding="utf-8")
        self.cle = cle
        self.en_pause = False

        options = {}
        if os.name == "nt":
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        self.lignes = []
        self.profil = profil
        self.proc = subprocess.Popen(
            commande, cwd=dossier, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            env={**os.environ, **env_sup, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}, **options)

        proc = self.proc

        def lire():
            for ligne in proc.stdout:
                ligne = ligne.rstrip()
                if ligne:
                    if ligne.startswith("PRET"):
                        self.nb_pret += 1
                    self.lignes.append(ligne)
                    del self.lignes[:-200]          # garde seulement les dernières lignes
                    if ligne.startswith("ERREUR") or ("Error" in ligne and not ligne.startswith("ALERTE")):
                        log.error("temps réel : " + ligne)
                    elif ligne.startswith("ALERTE micro_sature"):
                        self.alerte = ("⚠️ Ton micro sature (il arrive trop fort) : baisse son gain à la source "
                                       "(application de la GoXLR, ou Windows → Son → micro → Niveaux). "
                                       "Une voix qui entre saturée ressort saturée.")
                        log.warning("voix en direct : micro saturé à l'entrée")
                    elif ligne.startswith("ALERTE ecoute_indisponible"):
                        self.alerte = ("🎧 Le retour dans ton casque n'a pas pu s'ouvrir (casque débranché ou "
                                       "occupé) : ta voix transformée part quand même chez tes potes.")
                        log.warning("voix en direct : " + ligne)
                    elif ligne.startswith("PRET"):
                        log.info(f"voix en direct « {profil} » : {ligne}")
        threading.Thread(target=lire, daemon=True).start()

        debut = time.time()
        while time.time() - debut < 600:          # 1er lancement : téléchargement + calibrage
            pret = next((l for l in self.lignes if l.startswith("PRET")), None)
            if pret:
                noter_generation("voix_en_direct", profil, "", usage, "", moteur=moteur)
                details = pret[4:].strip()
                delai = next((d.split("≈")[1] for d in details.split() if d.startswith("delai")), "")
                yield (f"🟢 EN DIRECT : tu parles avec la voix de « {profil} »"
                       + (" (voix entraînée 🎓)." if moteur == "rvc" else
                          ". Astuce : entraîne cette voix (🎤 Voix → 🎓) pour un rendu bien plus réaliste."
                          if moteur == "seedvc" else ".")
                       + (f" Délai ≈ {delai}." if delai else ""))
                return
            p = self.proc
            if p is None:                          # arrêtée pendant le démarrage (bouton Arrêter, Mode jeu)
                raise RuntimeError("La voix en direct a été arrêtée pendant son démarrage.")
            if p.poll() is not None:
                erreur = next((l for l in reversed(self.lignes) if l.startswith("ERREUR")),
                              self.lignes[-1] if self.lignes else "arrêt inattendu")
                raise RuntimeError(f"La voix en direct n'a pas pu démarrer : {erreur}")
            etape = "Calibrage automatique de la qualité" if any(l.startswith("CALIBRAGE") for l in self.lignes) \
                else "Chargement du modèle"
            yield f"⏳ {etape}… {int(time.time() - debut)} s"
            time.sleep(1)
        self.arreter()
        raise RuntimeError("Le modèle a mis trop de temps à charger.")

    def _liberer_si_en_pause(self):
        if self.en_pause:
            log.info("voix en direct restée en pause : modèle libéré")
            self.arreter()

    def _annuler_minuteur(self):
        if self.minuteur:
            self.minuteur.cancel()
            self.minuteur = None

    def arreter(self, garder: bool = False, garder_minutes: float = 15.0) -> str:
        """garder=True : le son est coupé mais le modèle reste prêt (relance instantanée) ; il est libéré
        tout seul après garder_minutes sans reprise. Sinon : arrêt complet, mémoire de la carte rendue."""
        if garder and self.vivant and self.moteur in ("seedvc", "rvc"):
            if not self.en_pause:
                self.envoyer("pause")
                self.en_pause = True
                self._annuler_minuteur()
                self.minuteur = threading.Timer(garder_minutes * 60, self._liberer_si_en_pause)
                self.minuteur.daemon = True
                self.minuteur.start()
            return "🔴 Voix en direct arrêtée : ta vraie voix repasse. (Elle reste prête : la relancer est instantané.)"
        self._annuler_minuteur()
        self.en_pause = False
        p, self.proc = self.proc, None             # une seule fois, même si deux arrêts arrivent ensemble
        if not p:
            return "La voix en direct n'était pas lancée."
        try:
            if p.poll() is None:
                p.stdin.write("stop\n")
                p.stdin.flush()
                p.wait(timeout=8)
        except Exception:
            pass
        if p.poll() is None:
            p.kill()
        return "🔴 Voix en direct arrêtée."


def _empreinte_voix(profil: str) -> float:
    """Change quand la voix change (nouveaux passages, entraînement) : on ne reprend pas un modèle périmé."""
    from .moteur import DOSSIER_VOIX
    dossier = DOSSIER_VOIX / profil
    try:
        return max([f.stat().st_mtime for f in dossier.glob("reference_*.wav")]
                   + [f.stat().st_mtime for f in (dossier / "modele").glob("*")] + [0.0])
    except OSError:
        return 0.0


class PoussePourParler:
    """Push-to-talk : ta voix n'est transformée que pendant que tu maintiens la touche (clavier, ou bouton
    latéral de la souris : « souris4 », « souris5 »). Le reste du temps, tes potes entendent ta vraie voix."""

    def __init__(self, envoyer):
        self.envoyer = envoyer
        self.ecouteurs = []
        self.appuye = False
        self.touche = ""

    @staticmethod
    def _lire(touche: str):
        from pynput import keyboard, mouse
        t = (touche or "").strip().lower().replace(" ", "")
        souris = {"souris4": mouse.Button.x1, "souris5": mouse.Button.x2, "mouse4": mouse.Button.x1,
                  "mouse5": mouse.Button.x2, "clicmilieu": mouse.Button.middle}
        if t in souris:
            return "souris", souris[t]
        if len(t) == 1:
            return "clavier", keyboard.KeyCode.from_char(t)
        noms = {"alt": "alt_l", "ctrl": "ctrl_l", "shift": "shift_l", "maj": "shift_l", "verrmaj": "caps_lock",
                "espace": "space", "tab": "tab"}
        nom = noms.get(t, t)
        if hasattr(keyboard.Key, nom):
            return "clavier", getattr(keyboard.Key, nom)
        raise ValueError(f"Touche « {touche} » non reconnue. Exemples : v, f8, alt, verrmaj, souris4, souris5.")

    def activer(self, touche: str) -> str:
        from pynput import keyboard, mouse
        self.desactiver()
        genre, cible = self._lire(touche)
        self.touche = touche

        def changer(etat: bool):
            if etat != self.appuye:          # la répétition de touche n'envoie rien de plus
                self.appuye = etat
                self.envoyer("ptt 1" if etat else "ptt 0")

        if genre == "souris":
            ecouteur = mouse.Listener(on_click=lambda x, y, b, presse: b == cible and changer(presse))
        else:
            def egal(k):
                if isinstance(cible, keyboard.KeyCode):
                    return isinstance(k, keyboard.KeyCode) and (k.char or "").lower() == cible.char
                return k == cible
            ecouteur = keyboard.Listener(on_press=lambda k: egal(k) and changer(True),
                                         on_release=lambda k: egal(k) and changer(False))
        ecouteur.start()
        self.ecouteurs = [ecouteur]
        return touche

    def desactiver(self):
        for e in self.ecouteurs:
            try:
                e.stop()
            except Exception:
                pass
        self.ecouteurs = []
        if self.appuye:
            self.appuye = False
            self.envoyer("ptt 0")
