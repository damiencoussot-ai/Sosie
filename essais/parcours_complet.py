"""Essai de bout en bout, comme un vrai utilisateur (GitHub Actions, Windows, processeur) :
faire parler une voix d'essai, créer la voix d'un « pote » à partir d'un enregistrement (isolation +
reconnaissance + vérification par Whisper), changer la voix d'un fichier, retranscrire une capture.
Lancé depuis le dossier du moteur, après les voix d'essai."""
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sosie.moteur import Moteur, audio_whisper, lister_profils, references  # noqa: E402


def etape(nom):
    print(f"\n=== {nom} ({time.strftime('%H:%M:%S')})", flush=True)


m = Moteur()

etape("Faire parler : Générer avec une voix d'essai")
prises, texte_lu, bilan = m.generer("Essai - Naturelle", "Salut les gars, on lance une partie ce soir ?",
                                    nb_prises=1, avec_rvc=False)
assert prises, "aucune prise générée"
p = prises[0]
print(f"prise {p.fichier} | entendu : « {p.transcription} » | intelligibilité {p.intelligibilite:.2f}")
assert Path(p.fichier).exists() and p.duree > 0.5
assert p.transcription.strip(), "Whisper n'a rien entendu"

etape("Un « enregistrement de pote » : 40 s de voix d'essai + un fond sonore")
extraits = sorted((Path("voix") / "Essai - Grave" / "extraits").glob("*.wav"))
morceaux = [sf.read(f)[0] for f in extraits]
voix = np.concatenate([np.concatenate([x, np.zeros(int(0.4 * 24000))]) for x in morceaux])
fond = 0.03 * np.sin(2 * np.pi * 90 * np.arange(len(voix)) / 24000)
enreg = Path("temp") / "enregistrement_pote.wav"
enreg.parent.mkdir(exist_ok=True)
sf.write(enreg, (voix + fond).astype(np.float32), 24000)
print(f"{enreg} : {len(voix) / 24000:.0f} s")

etape("Créer une voix : analyse (isolation, Whisper, regroupement)")
analyse = m.analyser([str(enreg)], isoler_voix=True, verifier=True)
print(analyse["rapport"])
assert analyse["groupes"], "aucune voix trouvée"
groupe = max(analyse["groupes"], key=lambda g: len(g["segments"]))
print(m.creer_profil("Pote Test", analyse, [groupe["id"]],
                     {"accord": True, "usages": ["Usage privé entre nous"], "note": "essai automatique"}))
assert "Pote Test" in lister_profils() and references("Pote Test")

etape("Changer une voix : le fichier redit avec une autre voix, fond gardé")
r = m.changer_voix(str(enreg), "Essai - Naturelle", garder_fond=True, avec_rvc=False)
print(r)
sortie = next((v for v in (r.values() if isinstance(r, dict) else []) if isinstance(v, str) and Path(v).is_file()), None)
assert sortie, "aucun fichier produit"
print("fichier :", sortie, f"{sf.info(sortie).duration:.1f} s")

etape("Retranscrire une capture")
segs, _ = m.whisper.transcribe(audio_whisper(p.fichier), language="fr", beam_size=1, vad_filter=True)
texte = " ".join(s.text.strip() for s in segs)
print("capture :", texte)
assert texte.strip()

print("\nPARCOURS COMPLET RÉUSSI")
