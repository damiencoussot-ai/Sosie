"""Isolation de la voix : retire la musique et le son du jeu, puis les bruits
(tirs, explosions, clavier, souffle).

Ce script tourne dans son propre environnement (env_isolation) : audio-separator
exige des versions de bibliothèques incompatibles avec Chatterbox.

Usage : python isoler.py <dossier_sortie> <fichier1> [<fichier2> ...]
La dernière ligne affichée est un JSON
{fichier_source: {"voix": voix_propre, "fond": musique_et_jeu_sans_voix}}.
"""
import faulthandler
import json
import logging
import os
import sys
from pathlib import Path

# Si l'isolation se fige (pilote de carte graphique, chargement d'une bibliothèque…), Python écrit
# toutes les 40 s où il est bloqué : Sosie le garde dans son journal pour qu'on voie la cause.
faulthandler.dump_traceback_later(40, repeat=True, file=sys.stderr)
print("[isolation] démarrage", file=sys.stderr, flush=True)

RACINE = Path(__file__).resolve().parent

# audio-separator exige « ffmpeg » dans le PATH : installer.bat en copie un (celui d'imageio-ffmpeg)
# dans outils\, pour ne pas demander à l'utilisateur d'installer FFmpeg lui-même.
_OUTILS = RACINE / "outils"
if (_OUTILS / "ffmpeg.exe").exists() or (_OUTILS / "ffmpeg").exists():
    os.environ["PATH"] = str(_OUTILS) + os.pathsep + os.environ.get("PATH", "")

from audio_separator.separator import Separator  # noqa: E402  (après le réglage du PATH)

print("[isolation] modules chargés", file=sys.stderr, flush=True)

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


def _carte_graphique() -> list[str] | None:
    """DirectML : la carte graphique sous Windows (AMD comme NVIDIA), 5 à 10 fois plus rapide que le
    processeur pour le modèle principal. None si indisponible (ou SOSIE_ISOLATION_CPU=1)."""
    if os.environ.get("SOSIE_ISOLATION_CPU") == "1":
        return None
    try:
        import onnxruntime as ort
        if "DmlExecutionProvider" in ort.get_available_providers():
            return ["DmlExecutionProvider", "CPUExecutionProvider"]
    except Exception:
        pass
    return None


def _separateur(dossier: Path, modele: str, fournisseurs: list[str] | None):
    sep = Separator(
        log_level=logging.WARNING,
        model_file_dir=str(RACINE / "modeles" / "uvr"),
        output_dir=str(dossier),
        use_soundfile=True,
    )
    if fournisseurs:
        sep.onnx_execution_provider = fournisseurs   # utilisé par load_model pour les modèles ONNX
    sep.load_model(model_filename=modele)
    return sep


def main():
    if sys.argv[1:] == ["--precharger"]:
        precharger()
        return
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    sources = sys.argv[2:]
    courant = {s: s for s in sources}
    fond = {}

    carte = _carte_graphique()
    print(f"[isolation] calcul sur : {'carte graphique (DirectML)' if carte else 'processeur'}", file=sys.stderr,
          flush=True)
    total = len(ETAPES) * len(sources)
    fait = 0
    for n, (modele, marque) in enumerate(ETAPES):
        sep = _separateur(sortie, modele, carte)
        sep_cpu = None
        for source, fichier in list(courant.items()):
            # Sosie lit ces lignes pour afficher l'avancement
            print(f"PROGRES {fait} {total} {n + 1} {len(ETAPES)}", file=sys.stderr, flush=True)
            try:
                try:
                    fichiers = sep.separate(fichier)
                except Exception as e:
                    if not carte:
                        raise
                    # pilote de carte graphique capricieux : on refait ce fichier sur le processeur
                    print(f"[isolation] carte graphique en échec ({e}) : nouvel essai sur le processeur",
                          file=sys.stderr, flush=True)
                    sep_cpu = sep_cpu or _separateur(sortie, modele, None)
                    fichiers = sep_cpu.separate(fichier)
                resultat = _choisir(fichiers, sortie, marque)
                if resultat and resultat.exists():
                    courant[source] = str(resultat)
                if n == 0:
                    reste = _choisir(fichiers, sortie, "(Instrumental)")
                    if reste and reste.exists():
                        fond[source] = str(reste)
            except Exception as e:  # un fichier raté garde sa version précédente
                print(f"[isolation] {modele} a échoué sur {fichier} : {e}", file=sys.stderr)
            fait += 1
        print(f"[isolation] étape terminée : {modele}", file=sys.stderr)
    print(f"PROGRES {total} {total} {len(ETAPES)} {len(ETAPES)}", file=sys.stderr, flush=True)

    print(json.dumps({s: {"voix": courant[s], "fond": fond.get(s)} for s in sources}, ensure_ascii=False))


if __name__ == "__main__":
    main()
