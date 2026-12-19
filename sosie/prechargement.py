"""Télécharge (sans les charger en mémoire) tous les modèles pendant
l'installation : le premier « Analyser » ou « Générer » est immédiat.
Hugging Face reprend un téléchargement interrompu et vérifie les fichiers."""
import sys

DEPOT = "ResembleAI/chatterbox"
# Fichiers que Chatterbox multilingue et Chatterbox VC vont chercher (chatterbox-tts 0.1.7)
FICHIERS_MULTILINGUE = ["ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json",
                        "conds.pt", "Cangjie5_TC.json"]
FICHIERS_VC = ["s3gen.safetensors", "conds.pt"]


def etape(nom, fonction) -> bool:
    print(f"      - {nom}...", flush=True)
    try:
        fonction()
        print("        OK", flush=True)
        return True
    except Exception as e:
        print(f"        ÉCHEC : {e}", flush=True)
        return False


def main():
    from huggingface_hub import hf_hub_download, snapshot_download
    resultats = [
        etape("Voix (Chatterbox multilingue, environ 3 Go)",
              lambda: snapshot_download(repo_id=DEPOT, allow_patterns=FICHIERS_MULTILINGUE)),
        etape("Changement de voix (Chatterbox VC)",
              lambda: [hf_hub_download(repo_id=DEPOT, filename=f) for f in FICHIERS_VC]),
    ]

    from pathlib import Path
    seedvc = Path(__file__).resolve().parent.parent / "seedvc"
    if (seedvc / "real-time-gui.py").exists():
        cache = str(seedvc / "checkpoints")        # là où Seed-VC les cherche
        def voix_directe():
            hf_hub_download("Plachta/Seed-VC", "DiT_uvit_tat_xlsr_ema.pth", cache_dir=cache)
            hf_hub_download("Plachta/Seed-VC", "config_dit_mel_seed_uvit_xlsr_tiny.yml", cache_dir=cache)
            hf_hub_download("funasr/campplus", "campplus_cn_common.bin", cache_dir=cache)
            hf_hub_download("FunAudioLLM/CosyVoice-300M", "hift.pt", cache_dir=cache)
            snapshot_download("facebook/wav2vec2-xls-r-300m",
                              allow_patterns=["*.json", "*.safetensors", "pytorch_model.bin"])
        resultats.append(etape("Voix en direct (Seed-VC, environ 1,5 Go)", voix_directe))

    def whisper():
        from faster_whisper import download_model
        from .moteur import config
        download_model(config().get("whisper", "small"))
    resultats.append(etape("Vérification des phrases (Whisper)", whisper))
    sys.exit(0 if all(resultats) else 1)


if __name__ == "__main__":
    main()
