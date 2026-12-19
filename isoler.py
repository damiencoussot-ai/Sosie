"""Isolation de la voix : retire la musique et le son du jeu, puis les bruits
(tirs, explosions, clavier, souffle).

Ce script tourne dans son propre environnement (env_isolation) : audio-separator
exige des versions de bibliothèques incompatibles avec Chatterbox.

Usage : python isoler.py <dossier_sortie> <fichier1> [<fichier2> ...]
La dernière ligne affichée est un JSON
{fichier_source: {"voix": voix_propre, "fond": musique_et_jeu_sans_voix}}.
"""
import json
import logging
import os
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent

# audio-separator exige « ffmpeg » dans le PATH : installer.bat en copie un (celui d'imageio-ffmpeg)
# dans outils\, pour ne pas demander à l'utilisateur d'installer FFmpeg lui-même.
_OUTILS = RACINE / "outils"
if (_OUTILS / "ffmpeg.exe").exists() or (_OUTILS / "ffmpeg").exists():
    os.environ["PATH"] = str(_OUTILS) + os.pathsep + os.environ.get("PATH", "")

from audio_separator.separator import Separator  # noqa: E402  (après le réglage du PATH)

# Étape 1 : la voix contre tout le reste (musique, son du jeu).
# Étape 2 : nettoyage des bruits restants sur la voix extraite.
ETAPES = [
    ("UVR-MDX-NET-Voc_FT.onnx", "(Vocals)"),
    ("UVR-DeNoise.pth", "(No Noise)"),
]


def _choisir(fichiers, sortie: Path, marque: str):
    for f in fichiers:
        p = Path(f) if Path(f).is_absolute() else sortie / f
        if marque.lower() in p.name.lower():
            return p
    return None


def precharger():
    """Télécharge les modèles d'isolation pendant l'installation."""
    ok = True
    for modele, _ in ETAPES:
        try:
            sep = Separator(log_level=logging.WARNING, model_file_dir=str(RACINE / "modeles" / "uvr"),
                            output_dir=str(RACINE / "modeles" / "uvr"))
            sep.load_model(model_filename=modele)
            print(f"      - {modele} : OK", flush=True)
        except Exception as e:
            ok = False
            print(f"      - {modele} : ÉCHEC ({e})", flush=True)
    sys.exit(0 if ok else 1)


def main():
    if sys.argv[1:] == ["--precharger"]:
        precharger()
        return
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    sources = sys.argv[2:]
    courant = {s: s for s in sources}
    fond = {}

    for n, (modele, marque) in enumerate(ETAPES):
        sep = Separator(
            log_level=logging.WARNING,
            model_file_dir=str(RACINE / "modeles" / "uvr"),
            output_dir=str(sortie),
            use_soundfile=True,
        )
        sep.load_model(model_filename=modele)
        for source, fichier in list(courant.items()):
            try:
                fichiers = sep.separate(fichier)
                resultat = _choisir(fichiers, sortie, marque)
                if resultat and resultat.exists():
                    courant[source] = str(resultat)
                if n == 0:
                    reste = _choisir(fichiers, sortie, "(Instrumental)")
                    if reste and reste.exists():
                        fond[source] = str(reste)
            except Exception as e:  # un fichier raté garde sa version précédente
                print(f"[isolation] {modele} a échoué sur {fichier} : {e}", file=sys.stderr)
        print(f"[isolation] étape terminée : {modele}", file=sys.stderr)

    print(json.dumps({s: {"voix": courant[s], "fond": fond.get(s)} for s in sources}, ensure_ascii=False))


if __name__ == "__main__":
    main()
