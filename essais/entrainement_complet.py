"""Essai de bout en bout de l'entraînement d'une voix, sur un Windows sans carte graphique (processeur).

1. fabrique ~3,5 min de vraie parole (voix de synthèse de Windows) rangées comme les passages d'une voix ;
2. entraîne la voix avec le vrai code (Applio installé par installer.bat), en 2 passages seulement ;
3. vérifie le modèle rangé avec la voix (voix.pth, voix.index, modele.json) ;
4. passe un fichier par la voix entraînée (« Faire parler ») ;
5. fait tourner la voix entraînée EN DIRECT hors ligne (sans micro) : blocs successifs, sortie non muette.
Lancement (dossier du moteur) : env\\Scripts\\python.exe essais\\entrainement_complet.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

import numpy as np          # noqa: E402
import soundfile as sf      # noqa: E402
import librosa              # noqa: E402

from sosie import entrainement as E      # noqa: E402
from sosie.moteur import DOSSIER_VOIX, Moteur, lister_profils   # noqa: E402

PROFIL = "Essai Entraînement"
PHRASES = [
    "Salut tout le monde, aujourd'hui on lance une grosse partie ensemble.",
    "Je pense qu'on devrait passer par la gauche, il y a moins de monde.",
    "Attention, il y a quelqu'un derrière le mur, je l'entends marcher.",
    "Bon, je vais chercher des munitions, couvrez-moi deux secondes.",
    "Franchement, cette carte est la meilleure du jeu, je l'adore.",
    "Tu as vu le dernier match ? C'était complètement fou du début à la fin.",
    "Ce soir je mange des pâtes, et après on refait une partie si vous voulez.",
    "Il fait super beau dehors, mais je préfère rester jouer avec vous.",
    "On se retrouve dans le salon vocal dans cinq minutes, d'accord ?",
    "J'ai trouvé un fusil de précision, je monte sur le toit pour surveiller.",
    "Ne vous inquiétez pas, je gère la situation, restez groupés.",
    "Quelqu'un a un kit de soin ? Il me reste vraiment très peu de vie.",
]


def parole_windows(dossier: Path) -> float:
    """Fichiers de parole (synthèse vocale de Windows), voix et débits variés : durée totale en secondes."""
    dossier.mkdir(parents=True, exist_ok=True)
    script = dossier / "parler.ps1"
    lignes = ["Add-Type -AssemblyName System.Speech",
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer"]
    n = 0
    for tour, debit in enumerate((-2, 0, 2, -1, 1, 0)):
        for k, phrase in enumerate(PHRASES):
            n += 1
            fichier = dossier / f"{n:05d}.wav"
            texte = phrase.replace("'", "''")
            lignes += [f"$s.Rate = {debit}", f"$s.SetOutputToWaveFile('{fichier}')", f"$s.Speak('{texte}')",
                       "$s.SetOutputToNull()"]
    script.write_text("\n".join(lignes), encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                       capture_output=True, text=True)
    script.unlink()
    if r.returncode != 0 or not list(dossier.glob("*.wav")):
        # pas de voix de synthèse sur cette machine : « voyelles » chantées, hauteur et timbre variables
        print("synthèse vocale de Windows indisponible, son de remplacement :", r.stderr[-300:])
        rng = np.random.default_rng(0)
        for n in range(1, 61):
            t = np.arange(int(4.0 * 24000)) / 24000
            f0 = 110 + 40 * np.sin(2 * np.pi * rng.uniform(0.2, 0.8) * t) + rng.uniform(-10, 10)
            phase = 2 * np.pi * np.cumsum(f0) / 24000
            son = sum(np.sin(k * phase) / k * (1 + np.sin(2 * np.pi * rng.uniform(1, 4) * t + k)) for k in range(1, 12))
            enveloppe = (np.sin(2 * np.pi * rng.uniform(1.5, 3) * t) > -0.3).astype(float)
            sf.write(dossier / f"{n:05d}.wav", (0.1 * son * enveloppe).astype(np.float32), 24000)
    total = 0.0
    for f in sorted(dossier.glob("*.wav")):
        audio, sr = librosa.load(str(f), sr=24000)
        audio, _ = librosa.effects.trim(audio, top_db=35)
        sf.write(f, audio, 24000)
        total += len(audio) / 24000
    return total


def main():
    assert E.applio_disponible(), "Applio n'est pas installé (étape 5b de installer.bat)"
    shutil.rmtree(DOSSIER_VOIX / PROFIL, ignore_errors=True)
    extraits = DOSSIER_VOIX / PROFIL / "extraits"
    duree = parole_windows(extraits)
    print(f"parole de synthèse : {duree / 60:.1f} min dans {len(list(extraits.glob('*.wav')))} fichiers")
    assert duree / 60 >= E.MIN_MINUTES, "pas assez de parole fabriquée"
    # une voix complète pour Sosie : une référence et une fiche
    premier = sorted(extraits.glob("*.wav"))[0]
    shutil.copy(premier, DOSSIER_VOIX / PROFIL / "reference_1.wav")
    (DOSSIER_VOIX / PROFIL / "profil.json").write_text(json.dumps(
        {"nom": PROFIL, "consentement": {"accord": True, "usages": ["Discord"]}, "hauteur_hz": 120.0},
        ensure_ascii=False), encoding="utf-8")
    assert PROFIL in lister_profils()
    print("état avant :", E.etat(PROFIL).splitlines()[0])

    # 2. entraînement réel, raccourci à 2 passages pour la machine d'essai
    E.epoques = lambda minutes, facteur: 2
    etapes = []
    t0 = time.time()
    msg = E.entrainer(PROFIL, list(E.QUALITES)[0], lambda x, d="": etapes.append((round(x, 3), d)))
    print(msg)
    print(f"entraînement fait en {time.time() - t0:.0f} s ; étapes vues :",
          sorted({d.split(' :')[0].split(' (')[0] for _, d in etapes}))
    assert any("passage 2/2" in d for _, d in etapes), "l'avancement des passages n'a pas été lu"
    assert [x for x, _ in etapes] == sorted(x for x, _ in etapes), "l'avancement a reculé"

    # 3. modèle rangé avec la voix
    m = E.modele_entraine(PROFIL)
    assert m and Path(m["pth"]).stat().st_size > 1_000_000, m
    assert m["index"] and Path(m["index"]).exists(), "index manquant"
    assert not (E.DOSSIER_APPLIO / "logs" / E.nom_modele(PROFIL)).exists(), "fichiers intermédiaires non effacés"
    print("modèle :", Path(m["pth"]).stat().st_size // 1024, "Ko ; index :", Path(m["index"]).stat().st_size // 1024, "Ko")
    print("état après :", E.etat(PROFIL).splitlines()[0])

    # 4. un fichier passé par la voix entraînée
    travail = Path(tempfile.mkdtemp(prefix="essai_rvc_"))
    sortie = travail / "voix_entrainee.wav"
    ok = Moteur().voix_entrainee(sorted(extraits.glob("*.wav"))[5], sortie, PROFIL)
    audio, sr = librosa.load(str(sortie), sr=None)
    print(f"fichier converti : {ok}, {len(audio) / sr:.1f} s à {sr} Hz, crête {np.max(np.abs(audio)):.2f}")
    assert ok and len(audio) > sr and np.max(np.abs(audio)) > 0.01

    # 5. voix entraînée EN DIRECT, hors ligne : le même code que pendant une partie, sans micro
    cfg = travail / "direct.json"
    cfg.write_text(json.dumps({"pth": m["pth"], "index": m["index"], "fichier": str(sorted(extraits.glob("*.wav"))[7]),
                               "sortie": str(travail / "direct.wav")}, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, str(RACINE / "essais" / "rvc_direct_hors_ligne.py"), str(cfg)],
                       cwd=E.DOSSIER_APPLIO, env=E._environnement(), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=1800)
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-3000:])
        raise SystemExit("voix entraînée en direct : ÉCHEC")
    shutil.rmtree(DOSSIER_VOIX / PROFIL, ignore_errors=True)
    print("Entraînement et voix entraînée : tout est bon")


if __name__ == "__main__":
    main()
