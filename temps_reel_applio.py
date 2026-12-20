"""Changement de voix EN DIRECT (pilote du module temps réel d'Applio).

Lancé par Sosie avec le Python d'Applio :
    <applio>/env/python.exe temps_reel_applio.py <reglages.json>
Lit ton micro, convertit ta voix avec le modèle RVC de ton ami, et l'envoie
dans le micro virtuel (VB-Cable) : Discord, Call of Duty... entendent sa voix.
Affiche « PRET » quand la conversion tourne ; s'arrête quand Sosie écrit
« stop » ou se ferme.
"""
import json
import os
import sys
import time


def trouver(sd, nom: str, entree: bool):
    """Index WASAPI d'un périphérique d'après son nom (les numéros changent)."""
    apis = sd.query_hostapis()
    candidats = []
    for i, d in enumerate(sd.query_devices()):
        canaux = d["max_input_channels"] if entree else d["max_output_channels"]
        if canaux <= 0:
            continue
        wasapi = "WASAPI" in apis[d["hostapi"]]["name"]
        if d["name"] == nom:
            candidats.append((0 if wasapi else 1, i))
        elif nom and (nom in d["name"] or d["name"] in nom):
            candidats.append((2 if wasapi else 3, i))
    if not candidats:
        raise ValueError(f"Périphérique introuvable : {nom}")
    return sorted(candidats)[0][1]


def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        cfg = json.load(f)
    applio = cfg["applio"]
    os.chdir(applio)
    sys.path.insert(0, applio)

    import sounddevice as sd
    from rvc.realtime.audio import resolve_sample_rate
    from rvc.realtime.callbacks import AudioCallbacks

    entree = trouver(sd, cfg["micro"], entree=True)
    sortie = trouver(sd, cfg["sortie"], entree=False)
    ecoute = trouver(sd, cfg["ecoute"], entree=False) if cfg.get("ecoute") else None
    sr = resolve_sample_rate(entree, False, 48000)
    block = int(cfg.get("latence_ms", 250) * sr / 1000)

    cb = AudioCallbacks(
        pass_through=False, block_frame=block, cross_fade_overlap_size=0.05, extra_convert_size=2.5,
        model_path=cfg["pth"], index_path=cfg.get("index", ""), f0_method="rmvpe",
        embedder_model="contentvec", embedder_model_custom=None, silent_threshold=-60,
        f0_up_key=int(cfg.get("demi_tons", 0)), index_rate=float(cfg.get("index_rate", 0.5)),
        protect=0.33, volume_envelope=1.0, input_audio_gain=1.0, output_audio_gain=1.0,
        monitor_audio_gain=float(cfg.get("volume_ecoute", 0.6)), monitor=ecoute is not None,
        vad_enabled=True, vad_sensitivity=3, vad_frame_ms=30, sid=0, audio_sample_rate=sr,
    )
    cb.audio.start(input_device_id=entree, output_device_id=sortie, output_monitor_id=ecoute,
                   exclusive_mode=False, asio_input_channel=-1, asio_output_channel=-1,
                   asio_output_monitor_channel=-1, block_frame=block, audio_sample_rate=sr)

    debut = time.time()
    while True:
        pret = getattr(cb.vc, "ready", False)
        pret = pret() if callable(pret) else pret
        if pret:
            break
        processus = getattr(cb.vc, "_process", None)
        if processus is not None and not processus.is_alive():
            raise RuntimeError("Le moteur de conversion s'est arrêté pendant le chargement du modèle.")
        if time.time() - debut > 300:
            raise RuntimeError("Le chargement du modèle a pris plus de 5 minutes.")
        time.sleep(0.2)
    print("PRET", flush=True)

    try:
        if cfg.get("ptt") and hasattr(cb, "pass_through"):
            cb.pass_through = True        # push-to-talk : vraie voix tant que la touche n'est pas maintenue
        for ligne in sys.stdin:           # Sosie écrit « stop », « ptt 1 / ptt 0 » ; fermeture = arrêt aussi
            ordre = ligne.strip()
            if ordre == "stop":
                break
            if ordre in ("ptt 1", "ptt 0") and hasattr(cb, "pass_through"):
                cb.pass_through = ordre == "ptt 0"
    finally:
        try:
            cb.audio.stop()
        finally:
            cb.vc.stop()
        print("ARRETE", flush=True)


if __name__ == "__main__":       # indispensable : Applio lance des sous-processus (spawn)
    try:
        main()
    except Exception as e:
        print(f"ERREUR {e}", flush=True)
        sys.exit(1)
