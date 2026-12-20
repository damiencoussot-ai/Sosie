# Licences des modèles et outils utilisés par Sosie

- **Chatterbox** (Resemble AI) — voix et changement de voix — licence MIT.
- **Perth** (Resemble AI) — filigrane audio — licence MIT.
- **faster-whisper** (SYSTRAN) et modèles **Whisper** (OpenAI) — vérification des phrases — licence MIT.
- **audio-separator** — isolation de la voix — licence MIT ; modèles UVR (MDX-NET Voc_FT, DeNoise) issus de la communauté Ultimate Vocal Remover.
- **Seed-VC** (Plachtaa) — voix en direct sans entraînement — licence **GPL-3.0** ; le fichier temps_reel_seedvc.py, qui l'utilise, est donc lui aussi sous GPL-3.0 et tourne dans un processus séparé.
- **Applio** (IAHispano) — entraînement des voix et voix entraînée en direct (RVC) — licence **MIT**. Les modèles de base (pré-entraînés RVC, RMVPE, ContentVec) sont téléchargés depuis le dépôt Hugging Face d'Applio au premier entraînement.
- **Applio / RVC** (optionnel, installé à part) — licence MIT ; Applio demande d'être contacté avant tout usage commercial.
- **Gradio** (Apache 2.0), **PyTorch** (BSD), **librosa** (ISC), **sounddevice** (MIT), **pynput** (LGPL), **soundcard** (BSD).

Les téléchargements de modèles passent par Hugging Face, qui reprend un téléchargement interrompu et vérifie la taille et l'empreinte des fichiers.
Tu restes responsable de l'usage des voix : uniquement avec l'accord des personnes concernées.
