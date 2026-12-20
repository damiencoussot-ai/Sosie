"""Taper pour parler : en plein jeu, un raccourci (ctrl+alt+t par défaut) ouvre une petite case par-dessus
le jeu. Tu tapes une phrase, Entrée : la voix choisie la dit dans Discord ou dans le jeu, et la main
revient au jeu. Échap ferme sans rien dire ; flèche du haut : les phrases précédentes.

La case est une fenêtre Tk qui vit dans son propre fil ; les autres fils lui parlent par une file.
Les phrases sont dites dans l'ordre, une à la fois, par un fil de travail (la case reste libre).
"""
from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Callable

from .journal import log

FOND = "#0b0e1c"
CARTE = "#12162a"
TEXTE = "#eaeeff"
DOUX = "#929cc4"
CYAN = "#00e5ff"
VIOLET = "#7c3aed"


def _fenetre_active() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def _mettre_au_premier_plan(hwnd: int):
    """Windows refuse souvent qu'un programme en arrière-plan prenne la main. L'astuce classique :
    simuler l'appui de la touche Alt (sans effet visible), puis demander le premier plan."""
    if sys.platform != "win32" or not hwnd:
        return
    import ctypes
    u = ctypes.windll.user32
    try:
        VK_MENU, KEYUP = 0x12, 0x0002
        u.keybd_event(VK_MENU, 0, 0, 0)
        u.keybd_event(VK_MENU, 0, KEYUP, 0)
        u.ShowWindow(hwnd, 5)          # SW_SHOW
        u.SetForegroundWindow(hwnd)
        u.BringWindowToTop(hwnd)
    except Exception as e:
        log.warning(f"premier plan : {e}")


class TaperPourParler:
    def __init__(self, dire: Callable[[str], None], titre_voix: Callable[[], str]):
        """dire(texte) : fait dire la phrase (appelé dans un fil de travail, peut prendre du temps).
        titre_voix() : nom de la voix affichée dans la case."""
        self.dire = dire
        self.titre_voix = titre_voix
        self.ordres: queue.Queue = queue.Queue()
        self.phrases: queue.Queue = queue.Queue()
        self.historique: list[str] = []
        self.ecouteur = None
        self.raccourci = ""
        self.dernier_etat = ""
        self._fil_tk: threading.Thread | None = None
        self._pret = threading.Event()
        threading.Thread(target=self._travail, daemon=True, name="taper-travail").start()

    # ------------------------------------------------------------ raccourci
    def activer(self, raccourci: str = "ctrl+alt+t") -> str:
        from .soundboard import vers_pynput
        self.desactiver()
        try:
            from pynput import keyboard
            r = vers_pynput(raccourci)
            keyboard.HotKey.parse(r)
        except Exception:
            return f"⚠️ Raccourci « {raccourci} » non reconnu (exemple : ctrl+alt+t)."
        self._demarrer_tk()
        self.ecouteur = keyboard.GlobalHotKeys({r: self.ouvrir})
        self.ecouteur.start()
        self.raccourci = raccourci
        return f"🟢 Taper pour parler prêt : appuie sur {raccourci} n'importe où, même en jeu."

    def desactiver(self):
        if self.ecouteur:
            try:
                self.ecouteur.stop()
            except Exception:
                pass
            self.ecouteur = None
        self.raccourci = ""

    @property
    def actif(self) -> bool:
        return self.ecouteur is not None

    def ouvrir(self):
        """Appelé par le raccourci : retient la fenêtre du jeu, puis ouvre la case."""
        self.ordres.put(("ouvrir", _fenetre_active()))

    # ------------------------------------------------------------ fil de travail : dit les phrases dans l'ordre
    def _travail(self):
        while True:
            texte = self.phrases.get()
            try:
                self.dernier_etat = f"🗣️ « {texte[:60]} »…"
                self.dire(texte)
                self.dernier_etat = f"✅ Dit : « {texte[:60]} »"
            except Exception as e:
                self.dernier_etat = f"⚠️ {e}"
                log.error(f"taper pour parler : {e}")
                _bip_erreur()

    # ------------------------------------------------------------ la case (fil Tk)
    def _demarrer_tk(self):
        if self._fil_tk and self._fil_tk.is_alive():
            return
        self._pret.clear()
        self._fil_tk = threading.Thread(target=self._boucle_tk, daemon=True, name="taper-case")
        self._fil_tk.start()
        self._pret.wait(5)

    def _boucle_tk(self):
        try:
            import tkinter as tk
        except Exception as e:
            log.error(f"Taper pour parler indisponible (tkinter) : {e}")
            self._pret.set()
            return
        racine = tk.Tk()
        racine.withdraw()
        racine.overrideredirect(True)
        racine.attributes("-topmost", True)
        try:
            racine.attributes("-alpha", 0.96)
        except Exception:
            pass
        racine.configure(bg=VIOLET)
        cadre = tk.Frame(racine, bg=CARTE, padx=16, pady=12)
        cadre.pack(padx=2, pady=2, fill="both", expand=True)
        entete = tk.Label(cadre, text="", bg=CARTE, fg=CYAN, font=("Segoe UI", 10, "bold"), anchor="w")
        entete.pack(fill="x")
        champ = tk.Entry(cadre, bg=FOND, fg=TEXTE, insertbackground=CYAN, relief="flat",
                         font=("Segoe UI", 15), highlightthickness=1, highlightbackground="#283056",
                         highlightcolor=CYAN)
        champ.pack(fill="x", pady=(8, 6), ipady=6)
        aide = tk.Label(cadre, text="Entrée : dire   ·   Échap : fermer   ·   ↑ : phrases précédentes",
                        bg=CARTE, fg=DOUX, font=("Segoe UI", 9), anchor="w")
        aide.pack(fill="x")
        etat = {"jeu": 0, "pos": 0}

        def placer():
            racine.update_idletasks()
            largeur = min(760, racine.winfo_screenwidth() - 40)
            hauteur = racine.winfo_reqheight()
            x = (racine.winfo_screenwidth() - largeur) // 2
            y = int(racine.winfo_screenheight() * 0.72) - hauteur // 2
            racine.geometry(f"{largeur}x{hauteur}+{x}+{y}")

        def montrer(fenetre_jeu: int):
            etat["jeu"] = fenetre_jeu
            etat["pos"] = len(self.historique)
            voix = self.titre_voix() or "aucune voix choisie"
            entete.config(text=f"🗣️  Taper pour parler  ·  voix : {voix}")
            champ.delete(0, "end")
            placer()
            racine.deiconify()
            racine.lift()
            racine.attributes("-topmost", True)
            racine.update()
            if sys.platform == "win32":
                try:
                    _mettre_au_premier_plan(int(racine.wm_frame(), 16))   # la vraie fenêtre Windows de la case
                except (ValueError, tk.TclError):
                    pass
            racine.focus_force()
            champ.focus_set()

        def cacher(rendre_la_main=True):
            racine.withdraw()
            if rendre_la_main and etat["jeu"]:
                _mettre_au_premier_plan(etat["jeu"])

        def valider(_=None):
            texte = champ.get().strip()
            cacher()
            if texte:
                if not self.historique or self.historique[-1] != texte:
                    self.historique.append(texte)
                    del self.historique[:-50]
                self.phrases.put(texte)

        def annuler(_=None):
            cacher()

        def precedent(_=None):
            if self.historique and etat["pos"] > 0:
                etat["pos"] -= 1
                champ.delete(0, "end")
                champ.insert(0, self.historique[etat["pos"]])

        def suivant(_=None):
            if etat["pos"] < len(self.historique) - 1:
                etat["pos"] += 1
                champ.delete(0, "end")
                champ.insert(0, self.historique[etat["pos"]])
            else:
                etat["pos"] = len(self.historique)
                champ.delete(0, "end")

        champ.bind("<Return>", valider)
        champ.bind("<KP_Enter>", valider)
        champ.bind("<Escape>", annuler)
        champ.bind("<Up>", precedent)
        champ.bind("<Down>", suivant)
        # clic ailleurs (retour au jeu) : la case se ferme d'elle-même
        racine.bind("<FocusOut>", lambda e: racine.after(150, lambda: (
            racine.focus_get() is None and racine.state() != "withdrawn" and cacher(False))))

        def relever():
            try:
                while True:
                    ordre, valeur = self.ordres.get_nowait()
                    if ordre == "ouvrir":
                        montrer(valeur)
                    elif ordre == "fermer":
                        cacher(False)
                    elif ordre == "taper":          # essais automatiques
                        champ.delete(0, "end")
                        champ.insert(0, valeur)
                    elif ordre == "touche":         # essais automatiques
                        {"Return": valider, "Escape": annuler, "Up": precedent, "Down": suivant}[valeur]()
            except queue.Empty:
                pass
            racine.after(40, relever)

        self._racine = racine
        self._champ = champ
        relever()
        self._pret.set()
        racine.mainloop()


def _bip_erreur():
    if sys.platform != "win32":
        return
    try:
        import winsound
        winsound.MessageBeep(0x10)   # MB_ICONHAND : son d'erreur de Windows
    except Exception:
        pass


def attendre_vide(t: TaperPourParler, delai: float = 10.0):
    """Pour les essais : attend que toutes les phrases aient été dites."""
    fin = time.time() + delai
    while time.time() < fin and not t.phrases.empty():
        time.sleep(0.05)
    time.sleep(0.2)
