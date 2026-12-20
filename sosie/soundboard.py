"""Soundboard de Sosie.

- Les sons partent dans un micro virtuel (VB-Cable : « CABLE Input »).
  Dans Discord / OBS / le jeu, on choisit « CABLE Output » comme micro.
- Ton vrai micro est mélangé dedans : tes amis t'entendent toi ET les sons.
- Une copie part dans ton casque pour que tu entendes ce que tu joues.
- Raccourcis clavier globaux (même en jeu), arrêt d'urgence.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from pathlib import Path

import librosa
import numpy as np

from .journal import log
from .moteur import DOSSIER_PADS, usage_autorise

FICHIER_PADS = DOSSIER_PADS / "pads.json"
FICHIER_REGLAGES = DOSSIER_PADS / "reglages.json"
SR = 48000          # fréquence de Discord et d'OBS
BLOC = 480          # 10 ms
TAMPON_MICRO = int(0.12 * SR)   # au-delà, on jette pour éviter le décalage
MAX_SONS_SIMULTANES = 8         # au-delà, le plus ancien s'arrête
MAX_FILE_DIRECT = 6             # phrases « Dire en jeu » en attente au maximum


# ==========================================================================
# Pads
# ==========================================================================
def charger_pads() -> list[dict]:
    try:
        return json.loads(FICHIER_PADS.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def sauver_pads(pads: list[dict]):
    DOSSIER_PADS.mkdir(exist_ok=True)
    FICHIER_PADS.write_text(json.dumps(pads, ensure_ascii=False, indent=2), encoding="utf-8")


def ajouter_pad(fichier: str, nom: str, voix: str = "", raccourci: str = "", volume: float = 1.0) -> dict:
    pads = charger_pads()
    pad = {"id": uuid.uuid4().hex[:8], "nom": nom.strip()[:60] or Path(fichier).stem,
           "fichier": str(fichier), "voix": voix, "raccourci": raccourci, "volume": volume}
    pads.append(pad)
    sauver_pads(pads)
    return pad


def modifier_pad(pad_id: str, **champs) -> dict | None:
    pads = charger_pads()
    for p in pads:
        if p["id"] == pad_id:
            p.update({k: v for k, v in champs.items() if v is not None})
            sauver_pads(pads)
            return p
    return None


def supprimer_pad(pad_id: str):
    sauver_pads([p for p in charger_pads() if p["id"] != pad_id])


def reglages() -> dict:
    try:
        return json.loads(FICHIER_REGLAGES.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"arret": "ctrl+alt+0", "volume_micro": 1.0, "volume_ecoute": 0.6, "usage_sons": "Discord"}


def sauver_reglages(r: dict):
    DOSSIER_PADS.mkdir(exist_ok=True)
    FICHIER_REGLAGES.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")


def vers_pynput(raccourci: str) -> str | None:
    """« ctrl+alt+1 » -> « <ctrl>+<alt>+1 » (format de pynput)."""
    if not raccourci or not raccourci.strip():
        return None
    speciales = {"ctrl", "alt", "shift", "cmd", "alt_gr", "space", "enter", "tab", "esc",
                 "up", "down", "left", "right", "home", "end", "insert", "delete",
                 "page_up", "page_down", "backspace"}
    alias = {"maj": "shift", "control": "ctrl", "win": "cmd", "altgr": "alt_gr", "espace": "space",
             "entree": "enter", "entrée": "enter", "echap": "esc", "suppr": "delete", "inser": "insert"}
    parts = []
    for t in raccourci.lower().replace(" ", "").split("+"):
        t = alias.get(t, t)
        if t in speciales or (t.startswith("f") and t[1:].isdigit() and 1 <= int(t[1:]) <= 24):
            parts.append(f"<{t}>")
        elif len(t) == 1:
            parts.append(t)
        else:
            return None
    return "+".join(parts)


# ==========================================================================
# Moteur audio
# ==========================================================================
class _Voie:
    """Une sortie audio : mélange les sons en cours (+ le micro en option)."""

    def __init__(self):
        self.sons: list[list] = []      # [audio stéréo, position, gain, id]
        self.verrou = threading.Lock()

    def ajouter(self, audio: np.ndarray, gain: float, pad_id: str):
        with self.verrou:
            self.sons.append([audio, 0, gain, pad_id])
            if len(self.sons) > MAX_SONS_SIMULTANES:       # règle claire : le plus ancien s'arrête
                self.sons.pop(0)

    def joue(self, pad_id: str) -> bool:
        with self.verrou:
            return any(s[3] == pad_id for s in self.sons)

    def couper(self, pad_id: str | None = None):
        with self.verrou:
            self.sons = [] if pad_id is None else [s for s in self.sons if s[3] != pad_id]

    def melanger(self, n: int) -> np.ndarray:
        sortie = np.zeros((n, 2), dtype=np.float32)
        with self.verrou:
            vivants = []
            for s in self.sons:
                audio, pos, gain, _ = s
                morceau = audio[pos:pos + n]
                sortie[: len(morceau)] += morceau * gain
                s[1] = pos + n
                if s[1] < len(audio):
                    vivants.append(s)
            self.sons = vivants
        return sortie


class Soundboard:
    def __init__(self):
        self.cache: dict[str, np.ndarray] = {}
        self.voie_micro = _Voie()
        self.voie_ecoute = _Voie()
        self.flux = []
        self.i_micro = None
        self.tampon_micro = np.zeros((0,), dtype=np.float32)
        self.verrou_micro = threading.Lock()
        self.ecouteur_clavier = None
        self.actif = False
        self.voix_direct = None      # renseigné par l'interface (voix transformée en direct)
        self.r = reglages()
        self.file_direct: queue.Queue = queue.Queue(maxsize=MAX_FILE_DIRECT)
        self.epoque = 0               # change à chaque « Couper » : annule les phrases en préparation
        self.dernier_bloc_micro = 0.0  # heure du dernier bloc reçu du vrai micro
        self.niveau_micro = -120.0
        self.peripheriques_choisis = (None, None, None)
        threading.Thread(target=self._lecteur_direct, daemon=True).start()

    @property
    def micro_en_direct(self) -> bool:
        """Ta vraie voix part-elle dans le micro virtuel en ce moment ?
        Seulement si tu l'as autorisé, et jamais pendant la voix transformée
        (calculé à chaque bloc audio : l'ordre des clics n'a plus d'importance)."""
        if not self.actif or not self.r.get("micro_mixe", False) or self.i_micro is None:
            return False
        vd = self.voix_direct
        return not (vd is not None and vd.actif)

    # ------------------------------------------------------------ périphériques
    @staticmethod
    def peripheriques() -> tuple[list[str], list[str]]:
        """(sorties, entrées) au format « index · nom ». Seulement WASAPI pour
        éviter les doublons de Windows, sinon tout."""
        import sounddevice as sd
        apis = sd.query_hostapis()
        wasapi = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
        sorties, entrees = [], []
        for i, d in enumerate(sd.query_devices()):
            if wasapi is not None and d["hostapi"] != wasapi:
                continue
            if d["max_output_channels"] > 0:
                sorties.append(f"{i} · {d['name']}")
            if d["max_input_channels"] > 0:
                entrees.append(f"{i} · {d['name']}")
        return sorties, entrees

    @staticmethod
    def index_par_nom(choix: str | None, entree: bool) -> int | None:
        """Retrouve le numéro actuel d'un périphérique à partir de son nom."""
        if not choix:
            return None
        sorties, entrees = Soundboard.peripheriques()
        trouve = Soundboard.retrouver(choix, entrees if entree else sorties)
        return Soundboard._index(trouve)

    @staticmethod
    def nom(choix: str | None) -> str:
        return choix.split("·", 1)[-1].strip() if choix else ""

    @staticmethod
    def par_defaut() -> dict:
        """Ce que Windows utilise déjà : ton micro, ton casque, et VB-Cable s'il
        est installé. Évite de chercher dans une longue liste."""
        import sounddevice as sd
        sorties, entrees = Soundboard.peripheriques()

        def equivalent(index, liste):
            if index is None or index < 0:
                return None
            exact = next((c for c in liste if Soundboard._index(c) == index), None)
            if exact:
                return exact
            try:
                nom = sd.query_devices(index)["name"]      # nom (parfois tronqué) côté MME
            except Exception:
                return None
            return next((c for c in liste if Soundboard.nom(c).startswith(nom[:28])), None)

        d_in = d_out = -1
        try:
            # Le périphérique par défaut de WASAPI est exact (pas de nom tronqué)
            wasapi = next(a for a in sd.query_hostapis() if "WASAPI" in a["name"])
            d_in, d_out = wasapi.get("default_input_device", -1), wasapi.get("default_output_device", -1)
        except Exception:
            try:
                d_in, d_out = sd.default.device
            except Exception:
                pass
        micro = equivalent(d_in, entrees) if d_in is not None and d_in >= 0 else None
        if micro and "CABLE" in micro.upper():          # le micro par défaut est déjà VB-Cable
            micro = None
        pas_micro = ("CABLE", "STEREO MIX", "MIXAGE", "WEBCAM", "CAMERA", "CAMÉRA", "VIRTUAL")
        micro = micro or next((e for e in entrees if not any(m in e.upper() for m in pas_micro)), None)
        casque = equivalent(d_out, sorties) if d_out is not None and d_out >= 0 else None
        if casque and "CABLE" in casque.upper():
            casque = None
        pas_casque = ("CABLE", "HDMI", "DISPLAYPORT", "HIGH DEFINITION AUDIO", "NVIDIA", "DIGITAL", "SPDIF")
        casque = casque or next((o for o in sorties if not any(m in o.upper() for m in pas_casque)), None) \
            or next((o for o in sorties if "CABLE" not in o.upper()), None)
        cable = next((o for o in sorties if "CABLE INPUT" in o.upper()), None)
        return {"micro": micro, "casque": casque, "cable": cable}

    @staticmethod
    def retrouver(choix: str | None, liste: list[str]) -> str | None:
        """Retrouve un périphérique enregistré même si son numéro a changé."""
        if not choix:
            return None
        if choix in liste:
            return choix
        nom = choix.split("·", 1)[-1].strip()
        return next((c for c in liste if c.split("·", 1)[-1].strip() == nom), None)

    @staticmethod
    def _index(choix: str | None) -> int | None:
        if not choix:
            return None
        try:
            return int(choix.split("·")[0].strip())
        except ValueError:
            return None

    # ---------------------------------------------------------- démarrage
    def demarrer(self, sortie_micro: str, sortie_ecoute: str | None, entree_micro: str | None) -> str:
        import sounddevice as sd
        self.arreter()
        self.r = reglages()
        i_cable, i_casque, i_micro = map(self._index, (sortie_micro, sortie_ecoute, entree_micro))
        if i_cable is None:
            return "Choisis la sortie « micro virtuel » (CABLE Input de VB-Cable)."

        def rappel_cable(outdata, frames, temps, statut):
            m = self.voie_micro.melanger(frames)
            if self.micro_en_direct:
                with self.verrou_micro:
                    voix = self.tampon_micro[:frames]
                    self.tampon_micro = self.tampon_micro[frames:]
                if len(voix):
                    m[: len(voix)] += (voix * self.r.get("volume_micro", 1.0))[:, None]
            np.clip(m, -1, 1, out=m)
            outdata[:] = m

        def rappel_casque(outdata, frames, temps, statut):
            outdata[:] = np.clip(self.voie_ecoute.melanger(frames) * self.r.get("volume_ecoute", 0.6), -1, 1)

        def rappel_micro(indata, frames, temps, statut):
            bloc = indata[:, 0].astype(np.float32)
            self.dernier_bloc_micro = time.time()
            self.niveau_micro = float(20 * np.log10(np.sqrt(np.mean(bloc ** 2)) + 1e-9))
            with self.verrou_micro:
                self.tampon_micro = np.concatenate([self.tampon_micro, bloc])[-TAMPON_MICRO:]

        # WASAPI refuse une fréquence différente de celle du périphérique
        # sans conversion automatique.
        try:
            extra = sd.WasapiSettings(auto_convert=True)
        except Exception:
            extra = None

        def ouvrir(classe, index, canaux, rappel):
            """Faible latence d'abord ; si le pilote refuse, latence normale (un peu plus de délai, mais ça marche)."""
            derniere = None
            for latence in ("low", "high"):
                try:
                    flux = classe(device=index, extra_settings=extra, samplerate=SR, channels=canaux, blocksize=BLOC,
                                  dtype="float32", latency=latence, callback=rappel)
                    flux.start()
                    return flux
                except Exception as e:
                    derniere = e
            raise derniere

        avertissements = []
        try:
            # VB-Cable est indispensable : sans lui, rien ne part dans Discord
            self.flux.append(ouvrir(sd.OutputStream, i_cable, 2, rappel_cable))
        except Exception as e:
            self.arreter()
            return f"Impossible d'ouvrir le micro virtuel (CABLE Input) : {e}"
        # le casque et le micro sont un plus : s'ils refusent (débranchés, occupés), le reste marche quand même
        if i_casque is not None and i_casque != i_cable:
            try:
                self.flux.append(ouvrir(sd.OutputStream, i_casque, 2, rappel_casque))
            except Exception as e:
                log.warning(f"casque non ouvert : {e}")
                avertissements.append("🎧 ton casque n'a pas pu s'ouvrir : tu n'entendras pas les sons, tes potes oui")
        if i_micro is not None:
            try:
                self.flux.append(ouvrir(sd.InputStream, i_micro, 1, rappel_micro))
            except Exception as e:
                log.warning(f"micro non ouvert : {e}")
                avertissements.append("🎤 ton micro n'a pas pu s'ouvrir : seuls les sons partent")
                i_micro = None

        self.i_micro = i_micro
        self.peripheriques_choisis = (sortie_micro, sortie_ecoute, entree_micro)
        self.actif = True
        # Préchargement des sons : le premier appui sur un raccourci est instantané
        threading.Thread(target=self._precharger, daemon=True).start()
        n, refuses = self.activer_raccourcis()
        sauver_reglages({**self.r, "sortie_micro": sortie_micro, "sortie_ecoute": sortie_ecoute,
                         "entree_micro": entree_micro})
        message = (f"Soundboard active · {n} raccourci(s) · arrêt d'urgence : {self.r.get('arret', 'ctrl+alt+0')}"
                   + (" · 🔴 ta voix passe aussi" if self.micro_en_direct else " · ta voix ne passe pas (sons seulement)"))
        if refuses:
            message += f"\n⚠️ Raccourcis non reconnus : {', '.join(refuses)}"
        for a in avertissements:
            message += f"\n⚠️ {a}"
        return message

    def arreter(self) -> str:
        for f in self.flux:
            try:
                f.stop()
                f.close()
            except Exception:
                pass
        self.flux = []
        if self.ecouteur_clavier:
            self.ecouteur_clavier.stop()
            self.ecouteur_clavier = None
        self.actif = False
        self.i_micro = None
        return "Son en jeu désactivé."

    # ---------------------------------------------------------- lecture
    def _precharger(self):
        for p in charger_pads():
            try:
                self._charger(p)
            except Exception:
                pass

    def _charger(self, pad: dict) -> np.ndarray:
        cle = f"{pad['fichier']}"
        if cle not in self.cache:
            a, _ = librosa.load(pad["fichier"], sr=SR, mono=True)
            self.cache[cle] = np.repeat(a.astype(np.float32)[:, None], 2, axis=1)
        return self.cache[cle]

    def jouer(self, pad_id: str) -> str:
        pad = next((p for p in charger_pads() if p["id"] == pad_id), None)
        if not pad:
            return "Son introuvable."
        if not self.actif:
            return "Démarre d'abord la soundboard."
        usage = self.r.get("usage_sons", "Discord")
        if usage == "Usage privé entre nous":      # diffuser n'est jamais un usage privé
            usage = "Discord"
        if pad.get("voix") and not usage_autorise(pad["voix"], usage):
            return f"⛔ « {pad['voix']} » n'a pas donné son accord pour l'usage « {usage} »."
        try:
            audio = self._charger(pad)
        except Exception:
            return f"Fichier introuvable ou illisible : {pad['nom']}"
        # Un 2e appui sur un son qui joue déjà le relance depuis le début
        self.voie_micro.couper(pad_id)
        self.voie_ecoute.couper(pad_id)
        self.voie_micro.ajouter(audio, float(pad.get("volume", 1.0)), pad_id)
        self.voie_ecoute.ajouter(audio, float(pad.get("volume", 1.0)), pad_id)
        return f"▶ {pad['nom']}"

    def jouer_fichier(self, fichier: str, voix: str = ""):
        """Mode direct : joue une phrase dès qu'elle est prête, à la suite de la
        précédente (jamais par-dessus)."""
        if not self.actif:
            raise ValueError("Démarre d'abord la soundboard (onglet 4) pour parler en direct.")
        usage = self.r.get("usage_sons", "Discord")
        if usage == "Usage privé entre nous":      # diffuser n'est jamais un usage privé
            usage = "Discord"
        if voix and not usage_autorise(voix, usage):
            raise ValueError(f"« {voix} » n'a pas donné son accord pour l'usage « {usage} ».")
        a, _ = librosa.load(fichier, sr=SR, mono=True)
        # Mise en file : la génération de la phrase suivante continue pendant
        # que celle-ci se joue ; un lecteur à part les enchaîne dans l'ordre.
        try:
            self.file_direct.put_nowait(np.repeat(a.astype(np.float32)[:, None], 2, axis=1))
        except queue.Full:
            raise ValueError(f"Trop de phrases en attente ({MAX_FILE_DIRECT}) : attends qu'elles soient dites.")

    def _lecteur_direct(self):
        while True:
            audio = self.file_direct.get()
            while self.voie_micro.joue("direct"):
                time.sleep(0.02)
            if self.actif:
                self.voie_micro.ajouter(audio, 1.0, "direct")
                self.voie_ecoute.ajouter(audio, 1.0, "direct")

    def tout_couper(self) -> str:
        self.epoque += 1                             # les phrases encore en préparation ne partiront pas
        while not self.file_direct.empty():          # vide aussi les phrases en attente
            try:
                self.file_direct.get_nowait()
            except queue.Empty:
                break
        self.voie_micro.couper()
        self.voie_ecoute.couper()
        return "⏹ Tous les sons coupés."

    # ---------------------------------------------------------- santé du son
    def etat_micro(self) -> str:
        """« inactif » (gris), « transmis » (rouge : ta voix part vraiment),
        « bloque » (orange : autorisé mais rien ne passe)."""
        if not self.r.get("micro_mixe", False):
            return "inactif"
        vd = self.voix_direct
        if vd is not None and vd.actif:
            return "inactif"                         # c'est la voix transformée qui passe
        if self.micro_en_direct and time.time() - self.dernier_bloc_micro < 1.5:
            return "transmis"
        return "bloque"

    def flux_en_panne(self) -> bool:
        """Un périphérique débranché ou une erreur du pilote arrête un flux."""
        if not self.actif:
            return False
        return any(not getattr(f, "active", True) for f in self.flux)

    def relancer(self) -> str:
        """Relance le moteur audio sans redémarrer Sosie ni le PC."""
        m, e, i = self.peripheriques_choisis
        if not m:
            return "Rien à relancer : active d'abord le son en jeu."
        self.arreter()
        self.cache.clear()
        return "🔄 Son relancé. " + self.demarrer(m, e, i)

    # ---------------------------------------------------------- raccourcis
    def activer_raccourcis(self) -> tuple[int, list[str]]:
        """Renvoie (nombre de raccourcis actifs, raccourcis refusés)."""
        try:
            from pynput import keyboard
        except Exception:
            return 0, []
        if self.ecouteur_clavier:
            self.ecouteur_clavier.stop()
            self.ecouteur_clavier = None

        def valide(r):
            try:
                keyboard.HotKey.parse(r)
                return True
            except Exception:
                return False

        liens, refuses = {}, []
        for p in charger_pads():
            brut = p.get("raccourci", "")
            r = vers_pynput(brut)
            if brut and (not r or not valide(r)):
                refuses.append(brut)
            elif r and r not in liens:
                liens[r] = (lambda pid=p["id"]: self._sans_erreur(self.jouer, pid))
        arret = vers_pynput(self.r.get("arret", "ctrl+alt+0"))
        if arret and valide(arret):
            liens[arret] = lambda: self._sans_erreur(self.tout_couper)
        else:
            arret = None
        if liens:
            self.ecouteur_clavier = keyboard.GlobalHotKeys(liens)
            self.ecouteur_clavier.start()
        return len(liens) - (1 if arret else 0), refuses

    @staticmethod
    def _sans_erreur(fonction, *args):
        # Une erreur dans un raccourci ne doit jamais couper l'écoute du clavier
        try:
            fonction(*args)
        except Exception as e:
            log.error(f"raccourci : {e}")
