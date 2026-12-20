"""Puissance du PC : Sosie s'adapte à la machine sur laquelle il tourne.

Sur un PC costaud, tout va sur la carte graphique et les modèles restent chargés (rapide).
Sur un petit PC, Sosie en fait moins à la fois : moins d'essais par phrase, moins de cœurs du processeur,
modèles déchargés entre deux tâches, priorité plus basse que le jeu. Le but : que personne ne voie
son PC ramer ou se figer à cause de Sosie.

L'utilisateur peut forcer un niveau (onglet ❔ Aide) ; sinon c'est « Automatique ».
"""
from __future__ import annotations

import ctypes
import os
import sys

NIVEAUX = {
    "puissant": "🚀 Puissant",
    "equilibre": "⚖️ Équilibré",
    "leger": "🪶 Léger",
}

# ce que chaque niveau change
REGLAGES = {
    #             essais par phrase, part des cœurs pour Whisper, modèles gardés en mémoire graphique, priorité basse
    "puissant":  {"prises": 4, "part_coeurs": 0.75, "garder_modeles": True, "priorite_basse": False},
    "equilibre": {"prises": 3, "part_coeurs": 0.5, "garder_modeles": False, "priorite_basse": True},
    "leger":     {"prises": 2, "part_coeurs": 0.34, "garder_modeles": False, "priorite_basse": True},
}


def memoire_vive_go() -> float:
    """Mémoire vive totale (Go), sans module supplémentaire."""
    try:
        if sys.platform == "win32":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEMORYSTATUSEX()
            m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 1e9
        with open("/proc/meminfo") as f:
            return int(f.readline().split()[1]) / 1e6
    except Exception:
        return 0.0


def detecter(vram_go: float | None, gpu: bool) -> tuple[str, str]:
    """(niveau, explication). vram_go : mémoire de la carte graphique (None si aucune carte utilisable)."""
    coeurs = os.cpu_count() or 4
    ram = memoire_vive_go()
    if gpu and (vram_go or 0) >= 10 and ram >= 15:
        niveau = "puissant"
    elif gpu and (vram_go or 0) >= 6 and ram >= 7:
        niveau = "equilibre"
    else:
        niveau = "leger"
    carte = f"carte graphique {vram_go:.0f} Go" if gpu and vram_go else "pas de carte graphique utilisable"
    return niveau, f"{carte} · {ram:.0f} Go de mémoire vive · {coeurs} cœurs"


def coeurs_whisper(niveau: str) -> int:
    return max(2, int((os.cpu_count() or 4) * REGLAGES[niveau]["part_coeurs"]))


def appliquer_priorite(niveau: str):
    """Priorité un cran sous la normale : le jeu et Discord passent avant Sosie quand le PC est chargé.
    Le son de la soundboard n'en souffre pas : ses fils audio ont leur propre priorité (Windows MMCSS)."""
    if sys.platform != "win32":
        return
    try:
        classe = 0x00004000 if REGLAGES[niveau]["priorite_basse"] else 0x00000020   # sous la normale / normale
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), classe)
    except Exception:
        pass
