# Sosie — voix en direct avec Seed-VC, sans entraînement.
# Copyright (C) 2026. Ce fichier est sous licence GNU GPL v3 ou ultérieure, car il
# utilise et adapte le code temps réel de Seed-VC (Plachtaa, GPL-3.0), lui-même
# dérivé de RVC. Il tourne dans un processus séparé du reste de Sosie.
"""Voix en direct : ton micro -> la voix de ton ami -> le micro virtuel.

Lancé par Sosie :  python temps_reel_seedvc.py <reglages.json>
(dossier courant : le dossier seedvc). Affiche « PRET ... » quand la
conversion tourne, s'arrête quand Sosie écrit « stop » ou se ferme.

Réglages automatiques : avant de démarrer, on mesure la vitesse de la carte
et on choisit la meilleure qualité qui tient en temps réel (le plus de pas de
diffusion possible, puis le délai le plus court). Trop peu de pas ou des blocs
trop courts donnent le son « robot » : c'est ce qu'on évite en priorité.
"""
import importlib.util
import json
import os
import pickle
import queue
import sys
import threading
import time
import types

import numpy as np

# Qualité d'abord : (durée de bloc en s, pas de diffusion). Le délai total est
# d'environ 2 × bloc + 0,1 s ; au-delà de 0,5 s de bloc, la conversation devient pénible.
CANDIDATS = [(0.25, 15), (0.25, 12), (0.30, 12), (0.25, 10), (0.30, 10), (0.35, 10),
             (0.40, 10), (0.35, 8), (0.45, 8), (0.50, 8), (0.50, 6), (0.60, 6)]
MARGE = 0.70          # l'inférence doit prendre moins de 70 % du bloc (sinon coupures)
SEUIL_SILENCE_DB = -48
MAINTIEN_S = 0.6      # garde la voix 0,6 s après la dernière syllabe (pas de mots coupés)


# --------------------------------------------------------------------------- outils
def _sans_dac():
    """Seed-VC importe le quantificateur de DAC, inutilisé par le modèle temps
    réel (vector_quantize: false) ; on évite d'installer DAC et ses dépendances."""
    if "dac" in sys.modules:
        return
    class VectorQuantize:          # noqa: N801 - même nom que l'original
        def __init__(self, *a, **k):
            raise RuntimeError("Quantificateur DAC non disponible dans Sosie.")
    dac, nn_, quant = (types.ModuleType(n) for n in ("dac", "dac.nn", "dac.nn.quantize"))
    quant.VectorQuantize = VectorQuantize
    dac.nn, nn_.quantize = nn_, quant
    sys.modules.update({"dac": dac, "dac.nn": nn_, "dac.nn.quantize": quant})


def _torch_load_compatible(torch):
    """Seed-VC a été écrit pour torch 2.4 ; depuis 2.6, torch.load refuse par
    défaut les fichiers qui contiennent autre chose que des poids. On essaie
    d'abord le mode sûr, puis le mode complet pour ces fichiers officiels."""
    origine = torch.load

    def charger(*a, **k):
        if "weights_only" in k:
            return origine(*a, **k)
        try:
            return origine(*a, **k)
        except pickle.UnpicklingError:
            return origine(*a, weights_only=False, **k)
    torch.load = charger


def candidats(sd, nom: str, entree: bool) -> list[tuple[int, bool]]:
    """Tous les périphériques qui portent ce nom, le meilleur d'abord : (index, est_wasapi)."""
    apis = sd.query_hostapis()
    trouves = []
    for i, d in enumerate(sd.query_devices()):
        if (d["max_input_channels"] if entree else d["max_output_channels"]) <= 0:
            continue
        wasapi = "WASAPI" in apis[d["hostapi"]]["name"]
        if d["name"] == nom:
            trouves.append((0 if wasapi else 1, i, wasapi))
        elif nom and (nom in d["name"] or d["name"] in nom):
            trouves.append((2 if wasapi else 3, i, wasapi))
    return [(i, w) for _, i, w in sorted(trouves)]


def ouvrir(sd, nom: str, entree: bool, **reglages):
    """Ouvre le flux sur le premier périphérique de ce nom qui accepte : si la version WASAPI refuse
    (périphérique occupé, format refusé, « Invalid device »), on essaie les autres (MME, DirectSound).
    Les réglages WASAPI ne sont donnés qu'à un périphérique WASAPI."""
    essais = candidats(sd, nom, entree)
    if not essais:
        raise ValueError(f"Périphérique introuvable : {nom}")
    derniere = None
    for index, wasapi in essais:
        extra = None
        if wasapi:
            try:
                extra = sd.WasapiSettings(auto_convert=True)
            except Exception:
                extra = None
        classe = sd.InputStream if entree else sd.OutputStream
        # faible latence du pilote d'abord (le délai ressenti baisse de 30 à 80 ms), normale si refusée
        for latence in ("low", None):
            try:
                options = dict(reglages, latency=latence) if latence else reglages
                return classe(device=index, extra_settings=extra, **options)
            except Exception as e:
                derniere = e
    raise RuntimeError(f"{nom} refuse de s'ouvrir ({derniere})")


def trouver(sd, nom: str, entree: bool):
    apis = sd.query_hostapis()
    candidats = []
    for i, d in enumerate(sd.query_devices()):
        if (d["max_input_channels"] if entree else d["max_output_channels"]) <= 0:
            continue
        wasapi = "WASAPI" in apis[d["hostapi"]]["name"]
        if d["name"] == nom:
            candidats.append((0 if wasapi else 1, i))
        elif nom and (nom in d["name"] or d["name"] in nom):
            candidats.append((2 if wasapi else 3, i))
    if not candidats:
        raise ValueError(f"Périphérique introuvable : {nom}")
    return sorted(candidats)[0][1]


# --------------------------------------------------------------------------- traitement
class Antibruit:
    """Réduit le bruit de fond du micro (ventilo, souffle, clavier lointain) avant la conversion.
    Analyse en continu (fenêtres de 23 ms qui se chevauchent, reconstruction exacte) : aucun raccord
    entre les blocs. Le bruit est appris pendant que tu ne parles pas. La réduction est plafonnée et
    lissée dans le temps : c'est ce qui évite le son « métallique » des antibruits trop forts."""

    def __init__(self, sr: int, force: str = "doux"):
        self.n = 1024 if sr > 32000 else 512
        self.saut = self.n // 2
        self.fenetre = np.sqrt(np.hanning(self.n + 1)[:-1]).astype(np.float32)   # analyse et synthèse
        self.plancher = {"doux": 0.32, "fort": 0.14}.get(force, 0.32)             # -10 dB / -17 dB au plus
        self.entree = np.zeros(self.n, dtype=np.float32)
        self.sortie = np.zeros(self.n, dtype=np.float32)
        self.attente = np.zeros(0, dtype=np.float32)
        # une avance d'un pas de silence au départ : il y a toujours assez de son prêt, donc le retard
        # reste fixe (une fenêtre) et rien n'est jamais rajouté au milieu
        self.pret = np.zeros(self.saut, dtype=np.float32)
        self.bruit = None
        self.gain = np.ones(self.n // 2 + 1, dtype=np.float32)
        self.trames = 0

    def _trame(self, x: np.ndarray) -> np.ndarray:
        spectre = np.fft.rfft(x * self.fenetre)
        puissance = (spectre.real ** 2 + spectre.imag ** 2).astype(np.float32) + 1e-12
        if self.bruit is None:
            self.bruit = puissance.copy()
        # apprentissage du bruit : les trames proches du niveau de bruit connu (= pas de voix)
        if self.trames < 20 or puissance.sum() < 3.0 * self.bruit.sum():
            vitesse = 0.25 if self.trames < 20 else 0.04
            self.bruit = (1 - vitesse) * self.bruit + vitesse * np.minimum(puissance, 4 * self.bruit)
        self.trames += 1
        g = np.clip(1.0 - 1.5 * self.bruit / puissance, self.plancher, 1.0)
        self.gain = 0.6 * self.gain + 0.4 * g          # lissé : pas de « gargouillis »
        return np.fft.irfft(spectre * self.gain, self.n).astype(np.float32) * self.fenetre

    def traiter(self, bloc: np.ndarray) -> np.ndarray:
        """Même longueur en sortie qu'en entrée (avec un retard fixe d'une fenêtre)."""
        self.attente = np.concatenate([self.attente, np.asarray(bloc, dtype=np.float32)])
        sorties = [self.pret]
        while len(self.attente) >= self.saut:
            self.entree = np.concatenate([self.entree[self.saut:], self.attente[:self.saut]])
            self.attente = self.attente[self.saut:]
            y = self._trame(self.entree)
            self.sortie[:-self.saut] = self.sortie[self.saut:]
            self.sortie[-self.saut:] = 0.0
            self.sortie += y
            sorties.append(self.sortie[:self.saut].copy())
        tout = np.concatenate(sorties)
        n = len(bloc)
        if len(tout) < n:                          # impossible grâce à l'avance de départ ; sécurité
            tout = np.concatenate([tout, np.zeros(n - len(tout), dtype=np.float32)])
        self.pret = tout[n:]
        return tout[:n]


class Niveau:
    """Volume de la voix transformée : le modèle sort parfois trop fort (crêtes au-delà de 1, donc
    écrêtées par Windows : son saturé). Ramène la voix à un niveau régulier (≈ -18 dB) et garantit
    qu'aucune crête ne dépasse 0,89, avec des transitions douces (pas de pompage ni de clic)."""

    def __init__(self, cible_rms: float = 0.12, plafond: float = 0.89):
        self.cible, self.plafond = cible_rms, plafond
        self.gain = 1.0
        self.ecretes = 0                     # blocs du micro saturés (pour prévenir l'utilisateur)

    def traiter(self, x: np.ndarray, voix: bool = True) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        if not len(x):
            return x
        rms = float(np.sqrt(np.mean(x ** 2)))
        voulu = self.gain
        if voix and rms > 0.003:                     # on ne remonte jamais le silence ou le souffle
            voulu = float(np.clip(self.cible / rms, 0.1, 2.0))
            # descend vite (protège), remonte lentement (pas de pompage)
            voulu = self.gain + (0.6 if voulu < self.gain else 0.08) * (voulu - self.gain)
        crete = float(np.max(np.abs(x)))
        if crete * voulu > self.plafond:
            voulu = self.plafond / crete
        depart = min(self.gain, self.plafond / crete) if crete > 0 else self.gain   # la rampe aussi reste sous le plafond
        rampe = np.linspace(depart, voulu, len(x), dtype=np.float32)
        self.gain = voulu
        y = x * rampe
        # sécurité ultime : courbe douce au lieu d'un écrêtage dur
        return np.where(np.abs(y) > 0.8, np.sign(y) * (0.8 + 0.2 * np.tanh((np.abs(y) - 0.8) / 0.2)), y)

    def micro_sature(self, bloc: np.ndarray) -> bool:
        """Vrai si le micro lui-même arrive écrêté (gain d'entrée trop fort : à baisser à la source)."""
        if np.mean(np.abs(bloc) > 0.98) > 0.002:
            self.ecretes += 1
        else:
            self.ecretes = max(0, self.ecretes - 1)
        return self.ecretes >= 8


class Convertisseur:
    """Découpage en blocs, contexte, raccord SOLA : portage en numpy de la
    boucle temps réel de Seed-VC (start_vc / audio_callback)."""

    def __init__(self, infer, sr: int, block_time: float, crossfade=0.04, extra_ce=2.5,
                 extra_dit=0.5, extra_right=0.02):
        self.infer, self.sr = infer, sr
        zc = self.zc = sr // 50
        arrondi = lambda t: int(np.round(t * sr / zc)) * zc
        self.block = arrondi(block_time)
        self.block_16k = 320 * self.block // zc
        crossfade_frame = arrondi(crossfade)
        self.sola_buf = min(crossfade_frame, 4 * zc)
        self.sola_search = zc
        self.extra = arrondi(extra_ce)
        self.extra_right = arrondi(extra_right)
        self.difference_ce_dit = extra_ce - extra_dit
        n = self.extra + crossfade_frame + self.sola_search + self.block + self.extra_right
        self.entree = np.zeros(n, dtype=np.float32)
        self.entree_16k = np.zeros(320 * n // zc, dtype=np.float32)
        self.sola = np.zeros(self.sola_buf, dtype=np.float32)
        self.skip_head = self.extra // zc
        self.skip_tail = self.extra_right // zc
        self.return_length = (self.block + self.sola_buf + self.sola_search) // zc
        t = np.linspace(0.0, 1.0, self.sola_buf, dtype=np.float32)
        self.fondu_entrant = np.sin(0.5 * np.pi * t) ** 2
        self.fondu_sortant = 1 - self.fondu_entrant
        self.derniere_voix = 0.0

    def reinitialiser(self):
        """Après une pause : pas de reste de l'ancienne phrase au début de la suivante."""
        self.entree[:] = 0
        self.entree_16k[:] = 0
        self.sola[:] = 0
        self.derniere_voix = 0.0

    def traiter(self, bloc: np.ndarray, maintenant: float | None = None, transformer: bool = True) -> np.ndarray:
        """transformer=False (push-to-talk relâché) : la vraie voix passe telle quelle, sans calcul sur la
        carte graphique (le jeu garde toute sa puissance) ; le contexte reste à jour pour repartir net."""
        import librosa
        maintenant = time.time() if maintenant is None else maintenant
        bloc = np.asarray(bloc, dtype=np.float32)[: self.block]
        if len(bloc) < self.block:
            bloc = np.pad(bloc, (0, self.block - len(bloc)))
        # 1. Fenêtre glissante (avec 2,5 s de contexte passé)
        self.entree[:-self.block] = self.entree[self.block:]
        self.entree[-self.block:] = bloc
        self.entree_16k[:-self.block_16k] = self.entree_16k[self.block_16k:]
        segment = self.entree[-self.block - 2 * self.zc:]
        self.entree_16k[-320 * (self.block // self.zc + 1):] = librosa.resample(
            segment, orig_sr=self.sr, target_sr=16000)[320:][: 320 * (self.block // self.zc + 1)]

        if not transformer:
            self.sola[:] = 0.0          # à la reprise, la voix transformée arrive en fondu
            return bloc.copy()

        # 2. Silence : on ne fait pas inventer de voix au modèle sur du bruit
        db = 20 * np.log10(np.sqrt(np.mean(bloc ** 2)) + 1e-9)
        if db > SEUIL_SILENCE_DB:
            self.derniere_voix = maintenant
        if maintenant - self.derniere_voix > MAINTIEN_S:
            sortie = np.zeros(self.block + self.sola_buf + self.sola_search, dtype=np.float32)
        else:
            sortie = np.asarray(self.infer(self.entree_16k, self.block_16k, self.skip_head, self.skip_tail,
                                           self.return_length, self.difference_ce_dit), dtype=np.float32)

        # 3. Raccord SOLA : on cherche le meilleur point de jonction avec le bloc
        #    précédent puis on fond les deux, pour un son continu sans clics
        zone = sortie[: self.sola_buf + self.sola_search]
        num = np.correlate(zone, self.sola, mode="valid")
        den = np.sqrt(np.convolve(zone ** 2, np.ones(self.sola_buf, dtype=np.float32), mode="valid") + 1e-8)
        decalage = int(np.argmax(num / den)) if len(num) > 1 else 0
        sortie = sortie[decalage:].copy()
        sortie[: self.sola_buf] = sortie[: self.sola_buf] * self.fondu_entrant + self.sola * self.fondu_sortant
        self.sola = sortie[self.block: self.block + self.sola_buf].copy()
        return sortie[: self.block]


# Ressemblance d'abord : un extrait de référence plus long donne un timbre bien plus fidèle
# (Seed-VC accepte 1 à 30 s). On l'essaie avec des blocs courts (délai raisonnable en jeu),
# puis on raccourcit l'extrait seulement si la carte ne suit pas.
EXTRAITS_LONGS = [(15.0, 0.25, 15), (15.0, 0.25, 12), (15.0, 0.30, 10), (10.0, 0.25, 12), (10.0, 0.30, 10)]

# Réactivité choisie dans Sosie : (extrait, bloc, pas, cfg) essayés dans l'ordre, le premier qui tient gagne.
# Le délai ressenti ≈ 2 × bloc + 0,1 s : bloc 0,12 s ≈ 0,35 s ; 0,25 s ≈ 0,6 s.
PROFILS_REACTIVITE = {
    # ⚡ réactive : petits blocs d'abord, quitte à faire moins de passes (timbre un peu moins fin)
    "reactive": [(5.0, 0.12, 8, 0.7), (5.0, 0.12, 6, 0.7), (5.0, 0.15, 8, 0.7), (5.0, 0.12, 8, 0.0),
                 (5.0, 0.15, 6, 0.7), (5.0, 0.15, 8, 0.0), (5.0, 0.18, 6, 0.7), (5.0, 0.18, 6, 0.0),
                 (5.0, 0.20, 6, 0.0), (5.0, 0.25, 6, 0.0), (5.0, 0.30, 4, 0.0)],
    # ⚖️ équilibrée : le bon compromis par défaut
    "equilibree": [(10.0, 0.18, 10, 0.7), (10.0, 0.18, 8, 0.7), (5.0, 0.15, 10, 0.7), (5.0, 0.18, 10, 0.7),
                   (5.0, 0.18, 8, 0.7), (5.0, 0.20, 8, 0.7), (5.0, 0.18, 8, 0.0), (5.0, 0.25, 8, 0.0),
                   (5.0, 0.30, 6, 0.0), (5.0, 0.40, 6, 0.0)],
}


def calibrer(fabrique, sr, mesurer, journal=print, prompt_max: float = 5.0, regler_prompt=None,
             reactivite: str = "fidele"):
    """Choisit la meilleure qualité qui tient en temps réel sur CETTE carte, selon la réactivité voulue.
    Renvoie (bloc, pas, cfg) ; la longueur d'extrait retenue est appliquée par regler_prompt."""
    profil = PROFILS_REACTIVITE.get(reactivite)
    if profil and regler_prompt:
        for prompt, bloc, pas, cfg in profil:
            regler_prompt(min(prompt, prompt_max))
            temps = mesurer(bloc, pas, cfg)
            journal(f"CALIBRAGE {reactivite} extrait={min(prompt, prompt_max):.0f}s bloc={bloc:.2f}s pas={pas} "
                    f"cfg={cfg} -> {temps * 1000:.0f} ms")
            if temps < MARGE * bloc:
                return bloc, pas, cfg
        regler_prompt(min(5.0, prompt_max))
    for cfg in (0.7, 0.0):                   # 0.0 : 1,5 fois plus rapide, à peine moins fidèle
        if regler_prompt and cfg == 0.7:
            for prompt, bloc, pas in EXTRAITS_LONGS:
                if prompt > prompt_max + 0.01:
                    continue
                regler_prompt(prompt)
                temps = mesurer(bloc, pas, cfg)
                journal(f"CALIBRAGE extrait={prompt:.0f}s bloc={bloc:.2f}s pas={pas} cfg={cfg} -> {temps * 1000:.0f} ms")
                if temps < MARGE * bloc:
                    return bloc, pas, cfg
            regler_prompt(min(5.0, prompt_max))
        for bloc, pas in CANDIDATS:
            temps = mesurer(bloc, pas, cfg)
            journal(f"CALIBRAGE bloc={bloc:.2f}s pas={pas} cfg={cfg} -> {temps * 1000:.0f} ms")
            if temps < MARGE * bloc:
                return bloc, pas, cfg
    raise RuntimeError("Ta carte graphique est trop lente pour la voix en direct sans coupures. "
                       "Utilise « Dire en jeu maintenant » à la place.")


# --------------------------------------------------------------------------- mémoire du calibrage
def _cache(cfg: dict) -> dict:
    try:
        with open(cfg["cache_calibrage"], encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _retenir(cfg: dict, cle: str, valeur):
    """Le réglage trouvé pour CETTE carte est gardé : les démarrages suivants sautent le calibrage complet."""
    if not cfg.get("cache_calibrage"):
        return
    try:
        cache = _cache(cfg)
        cache[cle] = valeur
        tmp = cfg["cache_calibrage"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        os.replace(tmp, cfg["cache_calibrage"])
    except Exception as e:
        print(f"calibrage non gardé : {e}", flush=True)


def _nom_carte(torch) -> str:
    try:
        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else "processeur"
    except Exception:
        return "?"


# --------------------------------------------------------------------------- voix entraînée (RVC)
class ConvertisseurRVC:
    """Voix ENTRAÎNÉE (modèle RVC appris par Sosie, moteur temps réel d'Applio) : bien plus fidèle que la
    copie à la volée, et plus réactive. Même interface que Convertisseur : un bloc entre, un bloc sort."""

    def __init__(self, vc, sr: int, block_time: float, extra: float, reglages: dict):
        self.vc, self.sr, self.r = vc, sr, reglages
        pas = sr // 100
        self.block = int(round(block_time * sr / pas)) * pas
        vc.block_frame = self.block
        vc.extra_frame = int(extra * sr)
        vc.vc_model.realloc(self.block, vc.extra_frame, vc.crossfade_frame, vc.sola_search_frame)
        vc.generate_strength()

    def reinitialiser(self):
        """Après une pause : pas de reste de l'ancienne phrase au début de la suivante."""
        for b in (self.vc.vc_model.audio_buffer, self.vc.vc_model.convert_buffer, self.vc.vc_model.pitch_buffer,
                  self.vc.vc_model.pitchf_buffer, self.vc.sola_buffer):
            try:
                b.zero_()
            except Exception:
                pass

    def traiter(self, bloc: np.ndarray, maintenant: float | None = None, transformer: bool = True) -> np.ndarray:
        bloc = np.asarray(bloc, dtype=np.float32)[: self.block]
        if len(bloc) < self.block:
            bloc = np.pad(bloc, (0, self.block - len(bloc)))
        if not transformer:
            return bloc.copy()
        sortie, _, _ = self.vc.on_request(bloc, f0_up_key=self.r["demi_tons"], index_rate=self.r["index_rate"],
                                          protect=self.r["protect"], volume_envelope=1.0)
        sortie = np.asarray(sortie, dtype=np.float32)[: self.block]
        if len(sortie) < self.block:
            sortie = np.pad(sortie, (0, self.block - len(sortie)))
        return sortie


# Contexte d'abord (plus de contexte = mots mieux compris, voix plus naturelle), puis délai le plus court
CANDIDATS_RVC = [(2.0, 0.12), (2.0, 0.16), (2.0, 0.20), (1.0, 0.12), (1.0, 0.16), (1.0, 0.20), (1.0, 0.25),
                 (0.5, 0.20), (0.5, 0.25), (0.5, 0.30), (0.5, 0.40)]
MARGE_RVC = 0.60
# ⚡ réactive : blocs de 0,08 à 0,12 s (≈ 0,25-0,35 s de délai), moins de contexte
CANDIDATS_RVC_REACTIFS = [(1.0, 0.08), (1.0, 0.10), (0.5, 0.08), (0.5, 0.10), (1.0, 0.12), (0.5, 0.12)]


def calibrer_rvc(mesurer, journal=print, reactivite: str = "equilibree"):
    liste = CANDIDATS_RVC_REACTIFS + CANDIDATS_RVC if reactivite == "reactive" else CANDIDATS_RVC
    for extra, bloc in liste:
        temps = mesurer(extra, bloc)
        journal(f"CALIBRAGE contexte={extra:.1f}s bloc={bloc:.2f}s -> {temps * 1000:.0f} ms")
        if temps < MARGE_RVC * bloc:
            return extra, bloc
    raise RuntimeError("Ta carte graphique est trop lente pour la voix entraînée en direct sans coupures.")


def charger_rvc(cfg: dict):
    """Charge le modèle entraîné (dossier courant : le dossier applio) et règle la qualité pour CETTE carte."""
    import torch
    sys.path.insert(0, os.getcwd())
    from rvc.realtime.core import AUDIO_SAMPLE_RATE, VoiceChanger
    sr = AUDIO_SAMPLE_RATE
    print("CHARGEMENT modèle entraîné", flush=True)
    vc = VoiceChanger(block_frame=int(0.2 * sr), cross_fade_overlap_size=0.05, extra_convert_size=1.0,
                      model_path=cfg["pth"], index_path=cfg.get("index") or "", f0_method="rmvpe",
                      embedder_model="contentvec", embedder_model_custom=None, silent_threshold=-55,
                      vad_enabled=False, sid=0)
    reglages = {"demi_tons": int(cfg.get("demi_tons", 0)), "index_rate": float(cfg.get("index_rate", 0.5)),
                "protect": float(cfg.get("protect", 0.33))}
    sur_carte = str(vc.device).startswith("cuda")

    def mesurer(extra, bloc):
        conv = ConvertisseurRVC(vc, sr, bloc, extra, reglages)
        t = np.arange(conv.block) / sr
        voix = (0.2 * np.sin(2 * np.pi * 140 * t) * (1 + 0.3 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
        conv.traiter(voix)                      # 1er passage : préparation
        if sur_carte:
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        for _ in range(3):
            conv.traiter(voix)
        if sur_carte:
            torch.cuda.synchronize()
        return (time.perf_counter() - t0) / 3

    reactivite = cfg.get("reactivite", "equilibree")
    cle = f"rvc|{reactivite}|{_nom_carte(torch)}"
    connu = _cache(cfg).get(cle)
    if connu and mesurer(*connu) < MARGE_RVC * connu[1]:
        extra, bloc_s = connu                   # réglage déjà trouvé, juste vérifié : démarrage bien plus rapide
    else:
        print("CALIBRAGE en cours (quelques secondes)", flush=True)
        extra, bloc_s = calibrer_rvc(mesurer, reactivite=reactivite)
        _retenir(cfg, cle, [extra, bloc_s])
    conv = ConvertisseurRVC(vc, sr, bloc_s, extra, reglages)
    for buffer in (vc.vc_model.audio_buffer, vc.vc_model.convert_buffer, vc.vc_model.pitch_buffer,
                   vc.vc_model.pitchf_buffer, vc.sola_buffer):
        buffer.zero_()                          # pas de reste du calibrage dans la première phrase
    delai = int((2 * bloc_s + 0.05) * 1000 + 80)
    info = (f"bloc={bloc_s:.2f}s contexte={extra:.1f}s moteur=entrainee demi_tons={reglages['demi_tons']} "
            f"delai≈{delai}ms")
    return conv, sr, bloc_s, info


def charger_seedvc(cfg: dict):
    """Copie de voix à la volée (dossier courant : le dossier seedvc)."""
    sys.path.insert(0, os.getcwd())
    _sans_dac()
    import librosa
    import torch
    _torch_load_compatible(torch)

    spec = importlib.util.spec_from_file_location("seedvc_temps_reel", os.path.join(os.getcwd(), "real-time-gui.py"))
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)                 # ne lance pas l'interface (protégée par __main__)
    rt.device = torch.device("cuda")
    rt.print = lambda *a, **k: None             # Seed-VC affiche 3 lignes par bloc : on les coupe
    print("CHARGEMENT modèle", flush=True)
    modele = rt.load_models(types.SimpleNamespace(checkpoint_path=None, config_path=None, fp16=True, gpu=0))
    sr = modele[-1]["sampling_rate"]
    reference, _ = librosa.load(cfg["reference"], sr=sr)
    # longueur d'extrait de référence : la plus longue que la carte tient (voir calibrer)
    prompt_max = min(float(cfg.get("prompt_s", 5.0)), len(reference) / sr)

    reglage = {"pas": 10, "cfg": 0.7, "prompt": min(5.0, prompt_max)}

    def infer(entree_16k, block_16k, skip_head, skip_tail, return_length, difference):
        sortie = rt.custom_infer(modele, reference, cfg["reference"],
                                 torch.from_numpy(entree_16k).to(rt.device), block_16k, skip_head, skip_tail,
                                 return_length, reglage["pas"], reglage["cfg"], reglage["prompt"], difference)
        return sortie.float().cpu().numpy()

    def mesurer(bloc, pas, c):
        reglage.update(pas=pas, cfg=c)
        conv = Convertisseur(infer, sr, bloc)
        bruit = (np.random.default_rng(0).standard_normal(conv.block) * 0.1).astype(np.float32)
        conv.traiter(bruit)                     # 1er passage : préparation de la carte
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        for _ in range(3):
            conv.traiter(bruit)
        torch.cuda.synchronize()
        return (time.perf_counter() - t0) / 3

    print("CALIBRAGE en cours (quelques secondes)", flush=True)
    reactivite = cfg.get("reactivite", "equilibree")
    cle = f"seedvc|{reactivite}|{_nom_carte(torch)}|{round(prompt_max)}"
    connu = _cache(cfg).get(cle)
    trouve = None
    if connu:
        bloc_c, pas_c, cfg_c, prompt_c = connu
        reglage.update(prompt=min(prompt_c, prompt_max))
        if mesurer(bloc_c, pas_c, cfg_c) < MARGE * bloc_c:
            trouve = (bloc_c, pas_c, cfg_c)     # réglage déjà trouvé pour cette carte, juste vérifié
    if trouve:
        bloc_s, pas, c = trouve
    else:
        bloc_s, pas, c = calibrer(Convertisseur, sr, mesurer, prompt_max=prompt_max,
                                  regler_prompt=lambda p: reglage.update(prompt=p), reactivite=reactivite)
        _retenir(cfg, cle, [bloc_s, pas, c, reglage["prompt"]])
    reglage.update(pas=pas, cfg=c)
    conv = Convertisseur(infer, sr, bloc_s)
    delai = int((2 * bloc_s + 0.02) * 1000 + 100)
    return conv, sr, bloc_s, f"bloc={bloc_s:.2f}s pas={pas} cfg={c} extrait={reglage['prompt']:.0f}s delai≈{delai}ms"


# --------------------------------------------------------------------------- programme
def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        cfg = json.load(f)
    import sounddevice as sd
    import torch
    if not torch.cuda.is_available() and not cfg.get("essai_processeur"):
        raise RuntimeError("La voix en direct a besoin d'une carte graphique NVIDIA ou AMD fonctionnelle.")
    if cfg.get("moteur") == "rvc":
        conv, sr, bloc_s, info = charger_rvc(cfg)
    else:
        conv, sr, bloc_s, info = charger_seedvc(cfg)

    # Flux séparés : micro -> file -> conversion -> file -> micro virtuel (+ casque)
    trouver(sd, cfg["micro"], True)                # message clair tout de suite si un nom a disparu
    trouver(sd, cfg["sortie"], False)
    ecoute_voulue = bool(cfg.get("ecoute"))
    i_mon = True if ecoute_voulue else None        # passe à None si le casque refuse de s'ouvrir
    a_traiter, a_jouer, a_ecouter = queue.Queue(maxsize=3), queue.Queue(maxsize=3), queue.Queue(maxsize=3)
    # volume du retour dans le casque : modifiable en direct (« ecoute 0.4 », 0 = muet)
    volume_ecoute = [max(0.0, min(1.5, float(cfg.get("volume_ecoute", 0.6))))]

    def pousser(q, x):
        # File pleine : on jette le plus ancien plutôt que d'accumuler du retard
        try:
            q.put_nowait(x)
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            q.put_nowait(x)

    def rappel_micro(indata, frames, temps, statut):
        pousser(a_traiter, indata[:, 0].copy())

    def lecteur(q, gain):
        avance = {"n": 0}

        def rappel(outdata, frames, temps, statut):
            try:
                # Un bloc d'avance en trop qui DURE (plus de 8 tours) = du retard installé : on le rattrape.
                # Un bloc d'avance passager (gigue normale) est laissé tranquille : pas de petits sauts.
                avance["n"] = avance["n"] + 1 if q.qsize() >= 2 else 0
                if avance["n"] > 8 or q.qsize() >= 3:
                    while q.qsize() >= 2:
                        q.get_nowait()
                    avance["n"] = 0
                x = q.get_nowait()
            except queue.Empty:
                x = np.zeros(frames, dtype=np.float32)
            x = x[:frames]
            if len(x) < frames:
                x = np.pad(x, (0, frames - len(x)))
            g = gain[0] if isinstance(gain, list) else gain      # liste = volume réglable pendant la voix
            outdata[:] = np.repeat((x * g)[:, None], outdata.shape[1], axis=1)
        return rappel

    if sys.platform == "win32":
        # la voix en direct passe avant tout le reste (Sosie peut tourner en priorité basse sur les petits PC) :
        # pas de coupures dans la voix quand le jeu charge le PC
        try:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00008000)
        except Exception:
            pass
    arret = threading.Event()
    # push-to-talk : sans lui, toujours transformée ; avec lui, seulement pendant que la touche est maintenue
    transformer = threading.Event()
    if not cfg.get("ptt"):
        transformer.set()
    fondu = np.linspace(0.0, 1.0, max(1, int(0.015 * sr)), dtype=np.float32)
    force = str(cfg.get("antibruit", "doux"))
    antibruit = Antibruit(sr, force) if force in ("doux", "fort") else None

    niveau = Niveau()
    alerte = {"micro": 0.0}

    def travail():
        avant = transformer.is_set()
        while not arret.is_set():
            try:
                bloc = a_traiter.get(timeout=0.5)
            except queue.Empty:
                continue
            # Retard accumulé (le PC a eu un à-coup) : on rattrape tout de suite au lieu de garder ce
            # décalage pour le reste de la partie. Le bloc sauté est un minuscule saut, le retard, lui, durait.
            while a_traiter.qsize() >= 3:
                try:
                    bloc = a_traiter.get_nowait()
                except queue.Empty:
                    break
            maintenant_transforme = transformer.is_set()
            if niveau.micro_sature(bloc) and time.time() - alerte["micro"] > 30:
                alerte["micro"] = time.time()
                print("ALERTE micro_sature", flush=True)
            try:
                if antibruit is not None:
                    bloc = antibruit.traiter(bloc)
                sortie = conv.traiter(bloc, transformer=maintenant_transforme)
                sortie = niveau.traiter(sortie, voix=maintenant_transforme)
                if maintenant_transforme != avant:      # bascule : petit fondu, pas de clic
                    sortie[:len(fondu)] *= fondu[:len(sortie)]
                avant = maintenant_transforme
            except Exception as e:
                print(f"ERREUR conversion : {e}", flush=True)
                arret.set()
                return
            pousser(a_jouer, sortie)
            if i_mon is not None:
                pousser(a_ecouter, sortie)
    threading.Thread(target=travail, daemon=True).start()

    def ouvrir_flux():
        nonlocal i_mon
        i_mon = True if ecoute_voulue else None
        liste = [ouvrir(sd, cfg["micro"], True, samplerate=sr, channels=1, blocksize=conv.block, dtype="float32",
                        callback=rappel_micro),
                 ouvrir(sd, cfg["sortie"], False, samplerate=sr, channels=2, blocksize=conv.block, dtype="float32",
                        callback=lecteur(a_jouer, 1.0))]
        if ecoute_voulue:
            try:
                liste.append(ouvrir(sd, cfg["ecoute"], False, samplerate=sr, channels=2, blocksize=conv.block,
                                    dtype="float32", callback=lecteur(a_ecouter, volume_ecoute)))
            except Exception as e:
                # le retour dans le casque n'est qu'un confort : la voix part quand même chez les potes
                i_mon = None
                print(f"ALERTE ecoute_indisponible {e}", flush=True)
        for f in liste:
            f.start()
        return liste

    def fermer_flux(liste):
        for f in liste:
            try:
                f.stop()
                f.close()
            except Exception:
                pass
        for q in (a_traiter, a_jouer, a_ecouter):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    flux = ouvrir_flux()
    print(f"PRET {info}", flush=True)

    def surveiller_stdin():
        for ligne in sys.stdin:                 # « stop », « ptt 1 / ptt 0 », ou fermeture de Sosie
            ordre = ligne.strip()
            if ordre == "stop":
                break
            if ordre == "pause":
                # « Arrêter » dans Sosie : le son est coupé, mais le modèle reste chargé et calibré.
                # Relancer la même voix prend alors moins d'une seconde au lieu de 10 à 20.
                fermer_flux(flux)
                flux.clear()
                if hasattr(conv, "reinitialiser"):
                    conv.reinitialiser()
                print("EN_PAUSE", flush=True)
                continue
            if ordre == "reprendre":
                try:
                    if not flux:
                        flux.extend(ouvrir_flux())
                    print(f"PRET {info} reprise", flush=True)
                except Exception as e:
                    print(f"ERREUR_REPRISE {e}", flush=True)
                continue
            if ordre == "ptt 1":
                transformer.set()
            elif ordre == "ptt 0":
                transformer.clear()
            elif ordre.startswith(("hauteur ", "index ")) and hasattr(conv, "r"):
                # voix entraînée : réglage fin pendant que tu parles, sans couper la voix
                cle, _, valeur = ordre.partition(" ")
                try:
                    if cle == "hauteur":
                        conv.r["demi_tons"] = int(max(-24, min(24, round(float(valeur)))))
                    else:
                        conv.r["index_rate"] = max(0.0, min(1.0, float(valeur)))
                    print(f"REGLE {cle}={valeur}", flush=True)
                except ValueError:
                    pass
            elif ordre.startswith("ecoute "):
                try:
                    volume_ecoute[0] = max(0.0, min(1.5, float(ordre.split()[1])))
                except ValueError:
                    pass
        arret.set()
    threading.Thread(target=surveiller_stdin, daemon=True).start()
    while not arret.is_set():
        time.sleep(0.2)
    fermer_flux(flux)
    print("ARRETE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERREUR {e}", flush=True)
        sys.exit(1)
