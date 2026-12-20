"""Essai du canal entre Sosie.exe (icône à côté de l'horloge) et le moteur, sur le vrai moteur :
lance « python -m sosie.app » comme Sosie.exe (SOSIE_CONTROLE=1), attend la page, envoie des
commandes sur l'entrée et vérifie les lignes « SOSIE_ETAT {json} » renvoyées.
Lancement : env\\Scripts\\python.exe essais\\controle_icone.py   (depuis le dossier du moteur)"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request

# la console de Windows n'affiche pas les emoji des messages (⚠️) : sortie en UTF-8
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PORT = "7898"
env = {**os.environ, "SOSIE_PORT": PORT, "SOSIE_CONTROLE": "1", "PYTHONIOENCODING": "utf-8",
       "PYTHONUNBUFFERED": "1", "NO_PROXY": "127.0.0.1,localhost"}
p = subprocess.Popen([sys.executable, "-m", "sosie.app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT, env=env, text=True, encoding="utf-8", errors="replace")
etats: queue.Queue = queue.Queue()
journal: list[str] = []


def lire():
    for ligne in p.stdout:
        ligne = ligne.rstrip("\n")
        if ligne.startswith("SOSIE_ETAT "):
            etats.put(json.loads(ligne[11:]))      # une ligne illisible ferait échouer l'essai : c'est voulu
        else:
            journal.append(ligne)


threading.Thread(target=lire, daemon=True).start()


def echec(message: str):
    print("\n".join(journal[-40:]))
    print("ÉCHEC :", message)
    p.kill()
    sys.exit(1)


def attendre_etat(condition, delai=30.0):
    fin = time.time() + delai
    dernier = None
    while time.time() < fin:
        try:
            dernier = etats.get(timeout=max(0.1, fin - time.time()))
        except queue.Empty:
            break
        if condition(dernier):
            return dernier
    echec(f"état attendu non reçu (dernier : {dernier})")


def envoyer(commande: str):
    p.stdin.write(commande + "\n")
    p.stdin.flush()


# 1. la page répond
for _ in range(120):
    if p.poll() is not None:
        echec(f"le moteur s'est arrêté (code {p.returncode})")
    try:
        if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=3).status == 200:
            break
    except Exception:
        time.sleep(2)
else:
    echec("la page ne répond pas")
print("page : 200")

# 2. un état arrive tout seul (surveillance), puis à la demande
e = attendre_etat(lambda e: "mode_jeu" in e)
print("premier état :", e)
envoyer("etat")
attendre_etat(lambda e: "voix" in e and isinstance(e["voix"], list))
print("état à la demande : ok")

# 3. une commande inconnue ou ratée n'arrête jamais l'écoute
envoyer("n_importe_quoi")
envoyer("voix Personne")
e = attendre_etat(lambda e: "n'existe plus" in e.get("message", "") or "pas installée" in e.get("message", ""))
print("voix inconnue :", e["message"])

# 4. Mode jeu : sans VB-Cable (machine de test), un message clair et le mode reste éteint
envoyer("mode_jeu on")
e = attendre_etat(lambda e: e.get("mode_jeu") or "Mode jeu impossible" in e.get("message", ""))
print("mode jeu :", e["mode_jeu"], "|", e["message"])
envoyer("mode_jeu off")
attendre_etat(lambda e: not e.get("mode_jeu"))
envoyer("couper")
envoyer("etat")
attendre_etat(lambda e: True)

# 5. le moteur tourne toujours et la page répond encore
if p.poll() is not None:
    echec("le moteur s'est arrêté pendant les commandes")
if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=5).status != 200:
    echec("la page ne répond plus")
erreurs = [l for l in journal if "Traceback" in l]
if erreurs:
    echec("erreur Python dans le journal")
p.kill()
print("Canal de l'icône : tout est bon")
