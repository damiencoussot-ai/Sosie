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

    def traiter(self, bloc: np.ndarray, maintenant: float | None = None) -> np.ndarray:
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


def calibrer(fabrique, sr, mesurer, journal=print):
    """Choisit la meilleure qualité qui tient en temps réel sur CETTE carte."""
    for cfg in (0.7, 0.0):                   # 0.0 : 1,5 fois plus rapide, à peine moins fidèle
        for bloc, pas in CANDIDATS:
            temps = mesurer(bloc, pas, cfg)
            journal(f"CALIBRAGE bloc={bloc:.2f}s pas={pas} cfg={cfg} -> {temps * 1000:.0f} ms")
            if temps < MARGE * bloc:
                return bloc, pas, cfg
    raise RuntimeError("Ta carte graphique est trop lente pour la voix en direct sans coupures. "
                       "Utilise « Dire en jeu maintenant » à la place.")


# --------------------------------------------------------------------------- programme
def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        cfg = json.load(f)
    sys.path.insert(0, os.getcwd())
    _sans_dac()
    import librosa
    import sounddevice as sd
    import torch
    _torch_load_compatible(torch)
    if not torch.cuda.is_available():
        raise RuntimeError("La voix en direct a besoin d'une carte graphique NVIDIA ou AMD fonctionnelle.")

    spec = importlib.util.spec_from_file_location("seedvc_temps_reel", os.path.join(os.getcwd(), "real-time-gui.py"))
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)                 # ne lance pas l'interface (protégée par __main__)
    rt.device = torch.device("cuda")
    rt.print = lambda *a, **k: None             # Seed-VC affiche 3 lignes par bloc : on les coupe
    print("CHARGEMENT modèle", flush=True)
    modele = rt.load_models(types.SimpleNamespace(checkpoint_path=None, config_path=None, fp16=True, gpu=0))
    sr = modele[-1]["sampling_rate"]
    reference, _ = librosa.load(cfg["reference"], sr=sr)
    prompt = float(cfg.get("prompt_s", 5.0))    # 5 s d'extrait : timbre plus fidèle que 3 s

    reglage = {"pas": 10, "cfg": 0.7}

    def infer(entree_16k, block_16k, skip_head, skip_tail, return_length, difference):
        sortie = rt.custom_infer(modele, reference, cfg["reference"],
                                 torch.from_numpy(entree_16k).to(rt.device), block_16k, skip_head, skip_tail,
                                 return_length, reglage["pas"], reglage["cfg"], prompt, difference)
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
    bloc_s, pas, c = calibrer(Convertisseur, sr, mesurer)
    reglage.update(pas=pas, cfg=c)
    conv = Convertisseur(infer, sr, bloc_s)

    # Flux séparés : micro -> file -> conversion -> file -> micro virtuel (+ casque)
    i_in = trouver(sd, cfg["micro"], True)
    i_out = trouver(sd, cfg["sortie"], False)
    i_mon = trouver(sd, cfg["ecoute"], False) if cfg.get("ecoute") else None
    try:
        extra = sd.WasapiSettings(auto_convert=True)
    except Exception:
        extra = None
    a_traiter, a_jouer, a_ecouter = queue.Queue(maxsize=3), queue.Queue(maxsize=3), queue.Queue(maxsize=3)
    volume_ecoute = float(cfg.get("volume_ecoute", 0.6))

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
        def rappel(outdata, frames, temps, statut):
            try:
                x = q.get_nowait()
            except queue.Empty:
                x = np.zeros(frames, dtype=np.float32)
            x = x[:frames]
            if len(x) < frames:
                x = np.pad(x, (0, frames - len(x)))
            outdata[:] = np.repeat((x * gain)[:, None], outdata.shape[1], axis=1)
        return rappel

    arret = threading.Event()

    def travail():
        while not arret.is_set():
            try:
                bloc = a_traiter.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                sortie = conv.traiter(bloc)
            except Exception as e:
                print(f"ERREUR conversion : {e}", flush=True)
                arret.set()
                return
            pousser(a_jouer, sortie)
            if i_mon is not None:
                pousser(a_ecouter, sortie)
    threading.Thread(target=travail, daemon=True).start()

    flux = [sd.InputStream(device=i_in, samplerate=sr, channels=1, blocksize=conv.block, dtype="float32",
                           extra_settings=extra, callback=rappel_micro),
            sd.OutputStream(device=i_out, samplerate=sr, channels=2, blocksize=conv.block, dtype="float32",
                            extra_settings=extra, callback=lecteur(a_jouer, 1.0))]
    if i_mon is not None:
        flux.append(sd.OutputStream(device=i_mon, samplerate=sr, channels=2, blocksize=conv.block,
                                    dtype="float32", extra_settings=extra, callback=lecteur(a_ecouter, volume_ecoute)))
    for f in flux:
        f.start()
    delai = int((2 * bloc_s + 0.02) * 1000 + 100)
    print(f"PRET bloc={bloc_s:.2f}s pas={pas} cfg={c} delai≈{delai}ms", flush=True)

    def surveiller_stdin():
        for ligne in sys.stdin:                 # « stop », ou fermeture de Sosie
            if ligne.strip() == "stop":
                break
        arret.set()
    threading.Thread(target=surveiller_stdin, daemon=True).start()
    while not arret.is_set():
        time.sleep(0.2)
    for f in flux:
        try:
            f.stop()
            f.close()
        except Exception:
            pass
    print("ARRETE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERREUR {e}", flush=True)
        sys.exit(1)
