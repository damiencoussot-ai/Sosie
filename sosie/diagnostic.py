"""Vérifie que la carte graphique (NVIDIA ou AMD) est utilisable et mesure la vitesse."""
import json
import time

import torch

from .moteur import diagnostic

info = diagnostic()
print(json.dumps(info, indent=2, ensure_ascii=False))

if info["gpu_disponible"]:
    marque = "AMD" if info.get("rocm") else "NVIDIA"
    try:
        x = torch.randn(4096, 4096, device="cuda")
        x @ x                                  # premier calcul : préparation de la carte
        torch.cuda.synchronize()
        t = time.time()
        for _ in range(20):
            x @ x
        torch.cuda.synchronize()
        tflops = 20 * 2 * 4096**3 / (time.time() - t) / 1e12
        print(f"\nOK : la carte {marque} ({info.get('gpu')}) calcule à {tflops:.1f} TFLOPS.")
    except Exception as e:
        print(f"\n⚠️ La carte {marque} est détectée mais le calcul échoue : {e}")
        print("Sosie basculera sur le processeur. Mets à jour le pilote puis relance installer.bat.")
else:
    print("\nPas de carte graphique utilisable : Sosie tournera sur le processeur (plus lent).")
    print("NVIDIA : mets à jour le pilote. AMD : pilote « PyTorch on Windows » 26.2.2 ou plus.")
    print("Puis relance installer.bat.")
