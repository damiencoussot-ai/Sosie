"""Canal de commande entre Sosie.exe (icône à côté de l'horloge) et le moteur.

Sosie.exe écrit une commande par ligne sur l'entrée du moteur :
    mode_jeu on | off | bascule
    couper
    voix <nom>          (voix en direct avec cette voix ; « voix - » pour l'arrêter)
    etat
Le moteur répond par des lignes « SOSIE_ETAT {json} » sur sa sortie, que Sosie.exe lit
pour remplir le menu de l'icône. Le canal n'est ouvert que si SOSIE_CONTROLE=1
(lancé par Sosie.exe) : lancé à la main, l'entrée reste celle de la console.
"""
from __future__ import annotations

import json
import sys
import threading
from typing import Callable

PREFIXE = "SOSIE_ETAT "
_verrou_sortie = threading.Lock()


def publier(etat: dict):
    """Envoie l'état à Sosie.exe sur une seule ligne (jamais coupée par un autre message)."""
    ligne = PREFIXE + json.dumps(etat, ensure_ascii=False, separators=(",", ":"))
    with _verrou_sortie:
        try:
            sys.stdout.write(ligne + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def interpreter(ligne: str) -> tuple[str, str]:
    """« mode_jeu on » -> ("mode_jeu", "on"). Commande vide -> ("", "")."""
    ligne = (ligne or "").strip()
    if not ligne:
        return "", ""
    commande, _, argument = ligne.partition(" ")
    return commande.lower(), argument.strip()


def ecouter(actions: dict[str, Callable[[str], None]], etat: Callable[[], dict], entree=None):
    """Lit les commandes jusqu'à la fermeture de l'entrée. Une commande qui plante
    n'arrête jamais l'écoute : l'erreur est journalisée et l'état renvoyé."""
    from .journal import log
    entree = entree or sys.stdin
    for brute in entree:
        commande, argument = interpreter(brute)
        if not commande:
            continue
        action = actions.get(commande)
        try:
            if action:
                action(argument)
            elif commande != "etat":
                log.warning(f"commande inconnue de Sosie.exe : {commande}")
        except Exception as e:
            log.error(f"commande « {commande} » : {e}")
        publier(etat())


def demarrer(actions: dict[str, Callable[[str], None]], etat: Callable[[], dict]) -> threading.Thread:
    t = threading.Thread(target=ecouter, args=(actions, etat), daemon=True, name="controle")
    t.start()
    return t
