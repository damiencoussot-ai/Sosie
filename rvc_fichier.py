"""Passe un fichier audio par la voix ENTRAÎNÉE d'une personne (modèle RVC appris par Sosie).

Lancé par Sosie, dossier courant : le dossier applio.
    python rvc_fichier.py <entree.wav> <sortie.wav> <voix.pth> <voix.index ou ""> <demi_tons> <index_rate>
"""
import os
import sys


def main():
    entree, sortie, pth, index, demi_tons, index_rate = sys.argv[1:7]
    sys.path.insert(0, os.getcwd())
    from rvc.infer.infer import VoiceConverter
    VoiceConverter().convert_audio(
        audio_input_path=entree, audio_output_path=sortie, model_path=pth, index_path=index or "",
        pitch=int(demi_tons), f0_method="rmvpe", index_rate=float(index_rate), volume_envelope=1.0,
        protect=0.33, embedder_model="contentvec", export_format="WAV",
    )
    if not os.path.exists(sortie):
        raise RuntimeError("aucun fichier produit")
    print("OK", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERREUR {e}", flush=True)
        sys.exit(1)
