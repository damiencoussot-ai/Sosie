"""Interface de Sosie."""
import re
import threading
import time
import atexit
import os
from pathlib import Path
import tempfile

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")   # aucune statistique envoyée

import gradio as gr

from .effets import EFFETS, appliquer_fichier
from .capture import DOSSIER_CAPTURES, CaptureRapide, Transcripteur, lister_captures, texte_de
from .enregistreur import Enregistreur
from .taper import TaperPourParler
from .journal import log, rapport_diagnostic
from .entrainement import QUALITES as QUALITES_ENTRAINEMENT
from .moteur import (ANNULATION, DOSSIER_PADS, USAGE_PRIVE, Moteur, nettoyer_temporaires, diagnostic,
                     isolation_disponible, lister_profils, supprimer_profil, verifier_annulation)
from .style import CSS, THEME, entete
from .soundboard import (Soundboard, ajouter_pad, charger_pads, modifier_pad,
                         reglages, sauver_reglages, supprimer_pad)
from .telecommande import Telecommande
from .temps_reel import PoussePourParler, TempsReel, demi_tons_auto, mesurer_ma_voix, moteur_direct, seedvc_disponible

moteur = Moteur()
from .puissance import NIVEAUX, appliquer_priorite  # noqa: E402
moteur.choisir_puissance(reglages().get("puissance", "auto"))
appliquer_priorite(moteur.niveau)
sb = Soundboard()
telecommande = Telecommande(sb)
enregistreur = Enregistreur()
capture = CaptureRapide()


def _transcrire_capture(fichier: str) -> str:
    from .moteur import audio_whisper
    audio = audio_whisper(fichier)
    # chacun son tour avec les générations : jamais deux gros calculs en même temps sur le processeur
    with moteur.verrou:
        segs, _ = moteur.whisper.transcribe(audio, language="fr", beam_size=1, vad_filter=True)
        return " ".join(s.text.strip() for s in segs)


transcripteur = Transcripteur(_transcrire_capture)
if reglages().get("capture_transcrire", True):
    transcripteur.actif.set()


def _voix_taper() -> str:
    """La voix de « Taper pour parler » : celle choisie, sinon la première de la liste."""
    v = reglages().get("taper_voix") or ""
    profils = lister_profils()
    return v if v in profils else (profils[0] if profils else "")


def _dire_en_jeu(texte: str):
    profil = _voix_taper()
    if not profil:
        raise ValueError("Aucune voix : crée-en une, ou ajoute les voix d'essai (onglet 🎤 Voix).")
    if not sb.actif:
        raise ValueError("Le son en jeu est arrêté : active-le dans l'onglet 🎮 En jeu.")
    epoque = sb.epoque
    for _ in moteur.direct(profil, texte, usage_actuel(), 0.5, 0.5, 1,
                           lambda f, v: sb.jouer_fichier(f, v), annule=lambda: sb.epoque != epoque):
        pass
    if not reglages().get("premiere_phrase"):
        sauver_reglages({**reglages(), "premiere_phrase": True})


taper = TaperPourParler(_dire_en_jeu, _voix_taper)


def _prechauffer():
    """Charge les modèles en arrière-plan juste après le démarrage, pour que le premier « Générer »
    soit immédiat. PC puissant : tout ; équilibré : la voix seulement ; léger : rien (à la demande)."""
    import time as _t
    _t.sleep(8)          # l'interface s'affiche d'abord
    try:
        if moteur.niveau in ("puissant", "equilibre"):
            moteur.tts
        if moteur.niveau == "puissant":
            moteur.whisper
        log.info(f"modèles préchargés (mode {moteur.niveau})")
    except Exception as e:
        log.warning(f"préchargement des modèles : {e}")


threading.Thread(target=_prechauffer, daemon=True, name="prechauffage").start()
voix_direct = TempsReel()
pousse = PoussePourParler(voix_direct.envoyer)
sb.voix_direct = voix_direct


@atexit.register
def _fermeture():
    # Sosie se ferme : on arrête proprement la voix en direct et le son
    try:
        pousse.desactiver()
        voix_direct.arreter()
        sb.arreter()
    except Exception:
        pass


# Erreurs techniques -> phrases compréhensibles (le détail reste dans journaux/sosie.log)
TRADUCTIONS = [
    (("out of memory", "outofmemory", "hip error: out", "cuda error: out"),
     "Mémoire de la carte graphique pleine : ferme ton jeu ou les autres logiciels lourds, puis réessaie. "
     "Si ça continue, relance installer.bat cpu."),
    (("portaudio", "invalid device", "device unavailable", "error opening", "unanticipated host error"),
     "Périphérique audio introuvable ou débranché : rebranche-le, puis clique sur « 🔄 Relancer le son » "
     "ou « 🔎 Détecter à nouveau »."),
    (("connectionerror", "max retries", "name resolution", "timed out", "httperror", "ssl"),
     "Téléchargement impossible : vérifie ta connexion internet, puis réessaie."),
    (("no space left", "espace insuffisant", "errno 28"),
     "Disque plein : libère de la place (Velox peut t'aider), puis réessaie."),
    (("no kernel image", "hipErrorNoBinaryForGpu".lower(), "not compiled with cuda", "unsupported gpu"),
     "Ta carte graphique n'est pas compatible avec ce moteur : relance installer.bat cpu."),
    (("permission denied", "access is denied", "accès refusé"),
     "Windows refuse l'accès à un fichier : ferme les logiciels qui l'utilisent, ou lance Sosie hors d'un dossier protégé."),
]


def _erreur(e: Exception) -> gr.Error:
    """Message clair pour l'utilisateur + détail complet dans journaux/sosie.log."""
    if isinstance(e, ValueError):
        log.warning(str(e))
        return gr.Error(str(e) or type(e).__name__)
    log.exception(e)
    texte = f"{type(e).__name__} {e}".lower()
    for motifs, clair in TRADUCTIONS:
        if any(m in texte for m in motifs):
            return gr.Error(clair)
    return gr.Error(f"Une erreur est survenue ({type(e).__name__}). Onglet ❔ Aide → « Préparer le rapport » "
                    "et envoie-le sur Discord.")


USAGES = ["Usage privé entre nous", "Discord", "Stream en direct", "Vidéos / clips publiés"]
TONS = {"😌 Calme": 0.3, "🙂 Normal": 0.5, "😃 Animé": 0.8, "😡 Énervé": 1.2}
DEBITS = {"🐢 Posé": 0.7, "Normal": 0.5, "⚡ Rapide": 0.3}


DESTINATIONS = USAGES[1:]
LICENCES = """- **Chatterbox** (voix, changement de voix) : Resemble AI, licence MIT. Filigrane Perth : MIT.
- **Whisper** via faster-whisper (vérification des phrases) : OpenAI / SYSTRAN, licence MIT.
- **Isolation** : audio-separator (MIT) avec les modèles UVR (MDX-NET Voc_FT, DeNoise) de la communauté Ultimate Vocal Remover.
- **Applio / RVC** (optionnel) : licence MIT, mais Applio demande d'être contacté avant tout usage commercial.
- Tu restes responsable de l'usage des voix : uniquement avec l'accord des personnes."""


def usage_actuel() -> str:
    """Là où partent les sons quand tu les DIFFUSES (Discord par défaut).
    Créer et écouter une phrase chez toi reste toujours un usage privé."""
    u = reglages().get("usage_sons", "Discord")
    return u if u in DESTINATIONS else "Discord"
MAX_GROUPES = 4
PHRASES_A_LIRE = """Lis ces phrases naturellement, comme tu parlerais à tes potes (2-3 min suffisent pour commencer) :

1. Salut, ça va ? Moi ça va, je sors du boulot là, je suis mort.
2. Non mais attends, t'es sérieux ? Il a vraiment fait ça ?
3. Allez, on lance une partie, je suis chaud ce soir !
4. Oh non… j'ai encore perdu, c'est pas possible ce jeu.
5. Écoute, je t'explique calmement : on se retrouve à vingt heures devant chez moi.
6. HAHA, mais t'es trop nul, regarde-moi ça !
7. Bon, franchement, je suis fatigué, je vais aller dormir.
8. Quoi ?! Mais il est où ? Derrière toi, derrière toi !
9. Merci beaucoup, c'est vraiment gentil de ta part.
10. Un, deux, trois, quatre, cinq… on y va dans dix secondes.

Varie le ton : calme, énervé, content, chuchoté. Plus c'est varié, plus le clone sera réaliste."""


# ---------------------------------------------------------------- enregistreur
def sources_enregistrement():
    try:
        return enregistreur.sources()
    except Exception as e:
        return [f"Indisponible : {e}"]


def bloc_enregistreur(cible_state):
    """Petit enregistreur réutilisable : son du PC (Discord, jeu…) ou micro."""
    with gr.Accordion("⏺ Enregistrer directement (son du PC ou micro)", open=False) as acc:
        gr.Markdown("« Son du PC » capture ce que tu entends : appel Discord, partie, vidéo en cours…")
        sources = sources_enregistrement()
        source = gr.Dropdown(sources, value=sources[0] if sources else None, label="Source")
        with gr.Row():
            go = gr.Button("⏺ Démarrer")
            stop = gr.Button("⏹ Arrêter")
        etat = gr.Textbox(show_label=False)
        ecoute = gr.Audio(type="filepath", label="Dernier enregistrement")

    def demarrer(src):
        try:
            return enregistreur.demarrer(src)
        except Exception as e:
            return f"⚠️ {e}"

    def arreter(liste):
        fichier, msg = enregistreur.arreter()
        liste = list(liste or [])
        if fichier:
            liste.append(fichier)
            msg += f" ({len(liste)} enregistrement(s) prêt(s))"
        return msg, fichier, liste

    go.click(demarrer, source, etat)
    stop.click(arreter, cible_state, [etat, ecoute, cible_state])
    return acc


# ---------------------------------------------------------------- 1. voix
class Avancement:
    """Enveloppe de gr.Progress pour les longues opérations (analyse, changement de voix…) :
    la barre ne recule jamais, et le texte dit ce qui reste pour TOUTE l'opération,
    pas seulement l'étape en cours : « reste 58 % · fini dans environ 3 min (vers 17 h 42) »."""

    _TEMPS_ETAPE = re.compile(r"\s*·\s*(environ [^·]*restantes?|calcul du temps restant…)")

    def __init__(self, progress, mesure_apres: float = 0.06, nom: str = "opération"):
        ANNULATION.clear()              # une nouvelle opération repart sans l'annulation de la précédente
        self.progress = progress
        self.nom = nom
        self.etape = ""
        self.debut = time.time()
        self.fait = 0.0
        self.mesure_apres = mesure_apres
        self.vitesse = None              # secondes estimées pour toute l'opération (lissée)

    def texte_temps(self, x: float) -> str:
        ecoule = time.time() - self.debut
        if x < self.mesure_apres or ecoule < 6:
            return "calcul du temps restant…"
        total = ecoule / x
        # lissage : le temps estimé ne saute pas d'un coup quand une étape plus lente commence
        self.vitesse = total if self.vitesse is None else 0.7 * self.vitesse + 0.3 * total
        reste = max(0.0, self.vitesse - ecoule)
        if reste < 10:
            return "presque fini"
        fin = time.strftime("%H h %M", time.localtime(time.time() + reste))
        duree = f"environ {reste / 60:.0f} min" if reste >= 90 else f"environ {max(10, round(reste / 10) * 10):.0f} s"
        return f"fini dans {duree} (vers {fin})"

    def __call__(self, x, desc: str | None = None, **kw):
        verifier_annulation()           # « ⏹ Annuler » : arrêt propre au prochain point d'avancement
        x = max(self.fait, min(0.999, float(x or 0)))
        self.fait = x
        etape = self._TEMPS_ETAPE.sub("", desc or "").rstrip(" ·…") or "En cours"
        # journal : durée de chaque étape, pour savoir ce qui est lent sur un PC donné
        nom_etape = re.sub(r"[\d/]+", "", etape.split(" · ")[0]).strip()
        if nom_etape != self.etape:
            log.info(f"{self.nom} : « {nom_etape} » à {time.time() - self.debut:.0f} s ({int(x * 100)} %)")
            self.etape = nom_etape
        reste = 100 - int(x * 100)
        self.progress(x, desc=f"{etape} · reste {reste} % · {self.texte_temps(x)}", **kw)


def ui_analyser(fichiers, enregistrements, isoler_voix, verifier, seuil, progress=gr.Progress()):
    tous = [f if isinstance(f, str) else f.name for f in (fichiers or [])] + list(enregistrements or [])
    try:
        av = progress if isinstance(progress, Avancement) else Avancement(progress, nom="analyse")
        analyse = moteur.analyser(tous, isoler_voix, verifier, av)
        log.info(f"analyse terminée en {time.time() - av.debut:.0f} s")
        if abs(float(seuil) - analyse["seuil"]) > 1e-6:
            analyse = moteur.regrouper(analyse, float(seuil))
    except Exception as e:
        raise _erreur(e)
    return _affichage_groupes(analyse)


def ui_regrouper(analyse, seuil):
    if not analyse:
        raise gr.Error("Analyse d'abord des enregistrements.")
    try:
        return _affichage_groupes(moteur.regrouper(analyse, float(seuil)))
    except Exception as e:
        raise _erreur(e)


def _affichage_groupes(analyse):
    sorties = []
    for i in range(MAX_GROUPES):
        if i < len(analyse["groupes"]):
            g = analyse["groupes"][i]
            sorties.append(gr.update(value=g["apercu"], visible=True,
                                     label=f"Voix {g['id']} · {g['duree_min']} min"))
        else:
            sorties.append(gr.update(value=None, visible=False))
    choix = [f"Voix {g['id']} ({g['duree_min']} min)" for g in analyse["groupes"]]
    return [analyse["rapport"].replace("\n", "\n\n"), analyse, gr.update(choices=choix, value=choix[:1])] + sorties


def ui_creer(nom, analyse, choisis, accord, usages, note):
    ids = [int(c.split()[1]) for c in (choisis or [])]
    try:
        msg = moteur.creer_profil(nom, analyse, ids, {"accord": bool(accord), "usages": usages or [], "note": note or ""})
    except Exception as e:
        raise _erreur(e)
    import re
    profils = lister_profils()
    cree = re.sub(r"[^\w\- ]", "", nom or "").strip()
    choisi = cree if cree in profils else None
    msg += ("\n\n⚡ **Premier son en 1 minute** : va dans 💬 Faire parler, la voix est déjà choisie "
            "et une phrase t'attend. Clique sur « Générer ».")
    # On repart de zéro pour la voix suivante (évite de mélanger deux personnes)
    return (msg.replace("\n", "\n\n"), gr.update(choices=profils, value=choisi), gr.update(choices=profils, value=choisi),
            gr.update(choices=profils), gr.update(choices=profils), gr.update(choices=profils, value=choisi),
            [], None, None, gr.update(choices=[], value=[]),
            gr.update(value=f"Salut les gars, c'est {cree} ! On lance une partie ?") if choisi else gr.update())


def ui_etat_entrainement(profil):
    from .entrainement import applio_disponible, etat
    if not applio_disponible():
        return ("⚠️ Le module d'entraînement n'est pas installé sur ce PC (il demande une carte graphique "
                "NVIDIA ou AMD). Mets Sosie à jour ou relance l'installation.")
    return etat(profil) if profil else "Choisis la voix à entraîner."


def ui_entrainer(profil, qualite, progress=gr.Progress()):
    from .entrainement import entrainer
    if not profil:
        raise gr.Error("Choisis la voix à entraîner.")
    av = Avancement(progress, nom="entraînement")
    try:
        # la carte graphique entière pour l'entraînement : modèles de Sosie déchargés, voix en direct coupée
        if voix_direct.actif or voix_direct.proc is not None:
            voix_direct.arreter()
        moteur.liberer_gpu()
        msg = entrainer(profil, qualite, lambda x, d="": av(x, desc=d))
    except Exception as e:
        raise _erreur(e)
    return msg, ui_etat_entrainement(profil)


def ui_voix_essai(progress=gr.Progress()):
    try:
        msg = moteur.creer_voix_essai(Avancement(progress))
    except Exception as e:
        raise _erreur(e)
    from .moteur import VOIX_ESSAI
    profils = lister_profils()
    premiere = VOIX_ESSAI[0][0] if VOIX_ESSAI[0][0] in profils else None
    maj = gr.update(choices=profils, value=premiere)
    return (msg, maj, maj, gr.update(choices=profils), gr.update(choices=profils), maj,
            gr.update(value="Salut les gars, c'est la voix d'essai de Sosie ! On lance une partie ?"),
            gr.update(visible=False))


def ui_nom_choisi(nom):
    """Voix existante : on reprend l'accord déjà donné, pour ne rien perdre en la complétant."""
    from .moteur import fiche_profil
    c = fiche_profil(nom).get("consentement") if nom in lister_profils() else None
    if not c:
        return gr.update(), gr.update(), gr.update()
    return gr.update(value=bool(c.get("accord"))), gr.update(value=c.get("usages", [])), gr.update(value=c.get("note", ""))


def ui_supprimer_voix(profil, confirme):
    if not confirme:
        raise gr.Error("Coche la case de confirmation : la suppression est définitive.")
    try:
        msg = supprimer_profil(profil)
    except Exception as e:
        raise _erreur(e)
    sb.cache.clear()
    if sb.actif:
        sb.activer_raccourcis()
    profils = lister_profils()
    maj = gr.update(choices=profils, value=None)
    if voix_direct.vivant and voix_direct.profil == profil:
        pousse.desactiver()
        voix_direct.arreter()
    return msg, maj, maj, maj, maj, maj, False, tableau_pads(), gr.update(choices=choix_pads(), value=None)


def ui_applio(profil):
    if not profil:
        return "Choisis une voix."
    return (f"Dossier prêt : {moteur.dossier_entrainement(profil)}\n"
            "Dans Applio : onglet Train, mets ce dossier comme Dataset, puis indique le .pth et le .index "
            "obtenus dans config.json.")


# ---------------------------------------------------------------- 2. faire parler
def _avec_effet(fichier: str, effet: str) -> str:
    """Effet de personnage + filigrane remis par-dessus."""
    if not effet or effet == "Aucun":
        return fichier
    import soundfile as sf
    from .journal import filigrane
    nouveau = appliquer_fichier(fichier, effet)
    w, sr = sf.read(nouveau, dtype="float32")
    sf.write(nouveau, filigrane(w, sr), sr)
    return nouveau


def ui_generer(profil, texte, ton, debit, nb, effet, progress=gr.Progress()):
    try:
        prises, texte_lu, bilan = moteur.generer(profil, texte, TONS.get(ton, 0.5), DEBITS.get(debit, 0.5),
                                                 int(nb), True, progress, usage=USAGE_PRIVE)
        if effet and effet != "Aucun":
            progress(0.97, desc=f"Effet {effet}…")
            for pr in prises:
                pr.fichier = _avec_effet(pr.fichier, effet)
    except Exception as e:
        raise _erreur(e)
    import math
    lignes = [[p.numero, "❌ " + p.rejet if p.rejet else "✅", p.score, p.intelligibilite,
               None if math.isnan(p.ressemblance) else p.ressemblance, p.duree, p.transcription] for p in prises]
    etat = {"prises": {p.numero: p.fichier for p in prises}, "texte": texte, "profil": profil}
    seconde = prises[1].fichier if len(prises) > 1 and prises[0].numero != "A" else None
    simple = ("⚠️ Pas parfait : clique sur « Autre version »." if prises[0].rejet
              else "✅ Prêt ! Écoute, puis ajoute-le à tes sons si ça te plaît.")
    return (simple, f"Texte lu : « {texte_lu} »\n{bilan}", prises[0].fichier, seconde, lignes,
            gr.update(choices=[p.numero for p in prises], value=prises[0].numero), etat)


def ui_ecouter(numero, etat):
    return (etat or {}).get("prises", {}).get(numero)


def ui_garder(numero, etat):
    if not etat or not numero:
        return "Génère d'abord une phrase.", gr.update()
    try:
        chemin = moteur.garder(etat["prises"][numero], etat["profil"], etat["texte"])
    except Exception as e:
        raise _erreur(e)
    ajouter_pad(chemin, nom=etat["texte"], voix=etat["profil"])
    if sb.actif:
        sb.activer_raccourcis()
    return "✅ Ajouté à tes sons (onglet 🎮 En jeu)", tableau_pads()


def ui_lot(profil, lignes, ton, debit, nb, progress=gr.Progress()):
    try:
        return (moteur.generer_lot(profil, lignes, TONS.get(ton, 0.5), DEBITS.get(debit, 0.5), int(nb), True,
                                   progress, usage=USAGE_PRIVE), tableau_pads())
    except Exception as e:
        raise _erreur(e)


def ui_direct(profil, texte, ton, debit, effet):
    try:
        if not sb.actif:
            raise ValueError("Le son en jeu n'est pas activé : va dans l'onglet 🎮 En jeu.")
        lignes = []
        jouer = lambda f, v: sb.jouer_fichier(_avec_effet(f, effet), v)
        epoque = sb.epoque                     # « Couper les sons » change l'époque : on arrête tout
        for etape in moteur.direct(profil, texte, usage_actuel(), TONS.get(ton, 0.5), DEBITS.get(debit, 0.5), 1,
                                   jouer, annule=lambda: sb.epoque != epoque):
            lignes.append(etape)
            yield "\n".join(lignes)
        sauver_reglages({**reglages(), "premiere_phrase": True})
        yield "\n".join(lignes) + "\n✅ Terminé"
    except Exception as e:
        raise _erreur(e)


# ---------------------------------------------------------------- 3. changer une voix
def ui_changer(fichier, enregistrements, profil, garder_fond, effet, progress=gr.Progress()):
    import os
    candidats = [c for c in [(fichier if isinstance(fichier, str) else getattr(fichier, "name", None)),
                             (enregistrements[-1] if enregistrements else None)] if c and os.path.exists(c)]
    source = max(candidats, key=os.path.getmtime) if candidats else None
    try:
        r = moteur.changer_voix(source, profil, garder_fond, True, Avancement(progress, nom="changement de voix"),
                                usage=USAGE_PRIVE, effet=effet)
    except Exception as e:
        raise _erreur(e)
    return r["bilan"].replace("\n", "\n\n"), r["audio"], gr.update(value=r["video"], visible=bool(r["video"])), r


def ui_changer_garder(resultat, profil, nom):
    if not resultat:
        return "Transforme d'abord un fichier.", gr.update()
    try:
        chemin = moteur.garder(resultat["audio"], profil, nom or "transformation")
    except Exception as e:
        raise _erreur(e)
    ajouter_pad(chemin, nom=nom or "Transformation", voix=profil)
    return "✅ Ajouté à tes sons (onglet 🎮 En jeu)", tableau_pads()


# ---------------------------------------------------------------- 4. soundboard
PAGE_DEFAUT = "Général"
TOUTES = "Toutes"


def page_de(p: dict) -> str:
    return (p.get("page") or "").strip() or PAGE_DEFAUT


def pages_existantes() -> list[str]:
    pages = sorted({page_de(p) for p in charger_pads()}, key=lambda s: (s != PAGE_DEFAUT, s.lower()))
    return pages or [PAGE_DEFAUT]


def tableau_pads():
    return [[p["nom"], page_de(p), p.get("voix", ""), p.get("raccourci", ""), p.get("volume", 1.0), p["id"]]
            for p in charger_pads()]


def choix_pads():
    return [f"{p['nom'][:40]} · {p['id']}" for p in charger_pads()]


def _id(choix):
    return choix.split("·")[-1].strip() if choix else None


def ui_peripheriques(forcer_auto: bool = False):
    """Remplit les 3 menus tout seul : réglage enregistré s'il existe encore,
    sinon ce que Windows utilise déjà (ton micro, ton casque) + VB-Cable."""
    try:
        sorties, entrees = Soundboard.peripheriques()
        auto = Soundboard.par_defaut()
    except Exception as e:
        return gr.update(), gr.update(), gr.update(), f"⚠️ Son indisponible : {e}"
    r = {} if forcer_auto else reglages()
    cable = Soundboard.retrouver(r.get("sortie_micro"), sorties) or auto["cable"]
    casque = Soundboard.retrouver(r.get("sortie_ecoute"), sorties) or auto["casque"]
    micro = Soundboard.retrouver(r.get("entree_micro"), entrees) or auto["micro"]
    if cable:
        msg = (f"✅ Micro : {Soundboard.nom(micro) or '?'} · Casque : {Soundboard.nom(casque) or '?'} · "
               f"Micro virtuel : {Soundboard.nom(cable)}")
    else:
        msg = ("⚠️ VB-Cable n'est pas installé : télécharge-le sur vb-audio.com/Cable (gratuit), lance "
               "VBCABLE_Setup_x64.exe en administrateur, redémarre le PC, puis clique sur « Détecter ».")
    return (gr.update(choices=sorties, value=cable), gr.update(choices=sorties, value=casque),
            gr.update(choices=entrees, value=micro), msg)


_verrou_demarrage = threading.Lock()


def demarrer_tout_seul() -> str:
    """Ce qui démarre tout seul : son en jeu (si VB-Cable est là), capture rapide, taper pour parler,
    raccourci du Mode jeu. Appelé à l'ouverture de la page, et au lancement du moteur quand Sosie
    démarre caché avec Windows (personne n'ouvre la page, les raccourcis doivent marcher quand même)."""
    with _verrou_demarrage:
        r = reglages()
        try:
            cable, casque, micro = _appareils()
            if cable and r.get("demarrage_auto", True) and not sb.actif:
                etat = sb.demarrer(cable, casque, micro)
            elif sb.actif:
                etat = "Son en jeu : actif."
            else:
                etat = "Son en jeu : arrêté." if cable else "Son en jeu : installe VB-Cable pour l'activer."
        except Exception as e:
            etat = f"⚠️ {e}"
        try:
            if not capture.active:
                _lancer_capture(reglages_capture())
        except Exception as e:
            log.error(f"capture rapide : {e}")
        try:
            if r.get("taper_actif", True) and not taper.actif:
                taper.activer(r.get("taper_raccourci", "ctrl+alt+t"))
        except Exception as e:
            log.error(f"taper pour parler : {e}")
        try:
            if not raccourci_mode_jeu.raccourci:
                raccourci_mode_jeu.activer(r.get("mode_jeu_raccourci", "ctrl+alt+j"))
        except Exception as e:
            log.error(f"raccourci du mode jeu : {e}")
        return etat


def ui_demarrage_auto():
    """Au lancement de la page : détecte les appareils et démarre ce qui doit l'être.
    Ta voix, elle, ne passe que si tu l'as autorisé une première fois (« Activer mon micro »)."""
    nettoyer_temporaires()
    from .journal import purger_journal
    purger_journal(jours=90)
    menus = ui_peripheriques()
    etat = demarrer_tout_seul()
    return (*menus[:3], menus[3], etat, _statut_html())


_cache_sorties = {"quand": 0.0, "sorties": []}


def _sorties_en_cache() -> list[str]:
    """Liste des sorties audio, relue au plus toutes les 30 s : la demander à Windows toutes les 3 s
    ralentissait l'interface."""
    import time as _t
    if _t.time() - _cache_sorties["quand"] > 30:
        try:
            _cache_sorties["sorties"] = Soundboard.peripheriques()[0]
        except Exception:
            _cache_sorties["sorties"] = []
        _cache_sorties["quand"] = _t.time()
    return _cache_sorties["sorties"]


_dernier_affichage: dict = {}


def _si_change(cle: str, valeur):
    """Ne renvoie la valeur au navigateur que si elle a changé : pas de clignotement, moins de travail."""
    if _dernier_affichage.get(cle) == valeur:
        return gr.update()
    _dernier_affichage[cle] = valeur
    return valeur


def ui_tick(nb_connu):
    """Une seule mise à jour toutes les 3 s pour tout l'onglet (au lieu de trois)."""
    etat_vd, statut = ui_surveiller_direct()
    capture_etat, liste, nb, ecoute = ui_capture_tick(nb_connu)
    if not isinstance(statut, dict):
        statut = _si_change("statut", statut)
    actif = _mode_jeu["actif"]
    if _dernier_affichage.get("bouton_jeu") == actif:
        bouton_jeu = gr.update()
    else:
        _dernier_affichage["bouton_jeu"] = actif
        bouton_jeu = _apparence_mode_jeu()[0]
    return (etat_vd, statut, _si_change("taper", ui_etat_taper()),
            _si_change("capture", capture_etat) if not isinstance(capture_etat, dict) else capture_etat,
            liste, nb, ecoute, _si_change("mode_jeu", _mode_jeu["message"]), bouton_jeu)


def _statut_html():
    """Le résumé, affiché par une action : on retient ce qui est à l'écran pour la mise à jour automatique."""
    html = _statut_brut()
    _dernier_affichage["statut"] = html
    return html


def _statut_brut():
    """Résumé en une ligne, compréhensible d'un coup d'œil."""
    from .style import pastille
    sorties = _sorties_en_cache()
    cable_ok = any("CABLE INPUT" in s.upper() for s in sorties)
    pastilles = [
        *([pastille("🎮 Mode jeu", ok=True)] if _mode_jeu["actif"] else []),
        pastille("Son en jeu actif" if sb.actif else "Son en jeu arrêté", ok=sb.actif),
        pastille(f"Voix transformée : {voix_direct.profil}" if voix_direct.actif else "Voix transformée éteinte",
                 ok=voix_direct.actif),
        pastille(f"PC : {NIVEAUX[moteur.niveau]}", ok=True),
        pastille("🔴 Enregistrement en cours" if capture.en_enregistrement else
                 ("Capture rapide prête" if capture.active else "Capture rapide arrêtée"), ok=capture.active),
    ]
    # Voyant du micro : il suit le son qui passe VRAIMENT, pas seulement l'autorisation
    etat = sb.etat_micro()
    if etat == "transmis":
        pastilles.insert(0, '<span style="display:inline-flex;align-items:center;gap:8px;padding:7px 14px;'
                         'border-radius:999px;background:#f43f5e;color:#fff;font-weight:800;font-size:13px;'
                         'box-shadow:0 0 18px rgba(244,63,94,.6)">🔴 TA VOIX EST TRANSMISE</span>')
    elif etat == "bloque":
        pastilles.insert(0, pastille("🟠 Voix autorisée mais rien ne passe (micro ou son en jeu arrêté)", ok=False))
    else:
        pastilles.insert(0, '<span style="display:inline-flex;align-items:center;gap:8px;padding:7px 14px;'
                         'border-radius:999px;border:1px solid #64748b55;color:#94a3b8;font-size:13px;font-weight:600">'
                         '⚪ Ton micro ne passe pas</span>')
    if sb.flux_en_panne():
        pastilles.insert(0, pastille("⚠️ Son en panne : clique sur « 🔄 Relancer le son »", ok=False))
    html = " ".join(pastilles)

    # Premier lancement : 3 étapes, visibles tant qu'elles ne sont pas faites
    etapes = [
        (cable_ok, 'Installe <a href="https://vb-audio.com/Cable/" target="_blank">VB-Cable</a> (gratuit), puis redémarre le PC'),
        (bool(lister_profils()), "Ajoute la voix d'un pote (onglet 🎤 Voix)"),
        (bool(reglages().get("premiere_phrase")), "Dis ta première phrase en jeu (💬 Faire parler → « Dire en jeu maintenant »)"),
    ]
    # tant que l'assistant du premier lancement est à l'écran, il fait ce travail
    if reglages().get("assistant_fini") and not all(ok for ok, _ in etapes):
        lignes = "".join(
            f'<div style="padding:4px 0;color:{"#8da2bf" if ok else "#e6f1ff"}">'
            f'{"✅" if ok else "⬜"} {i}. {texte}</div>' for i, (ok, texte) in enumerate(etapes, 1))
        html += ('<div style="margin-top:12px;padding:14px 18px;border-radius:14px;border:1px solid rgba(34,211,238,.35);'
                 'background:rgba(34,211,238,.06)"><div style="font-weight:800;margin-bottom:6px">🚀 Pour démarrer</div>'
                 f'{lignes}</div>')
    return html


def ui_micro_mixe(autoriser: bool):
    sauver_reglages({**reglages(), "micro_mixe": bool(autoriser)})
    sb.r = reglages()
    if autoriser:
        msg = ("🔴 Ta voix passe maintenant par Sosie, en plus des sons. "
               "C'est indispensable si Discord ou ton jeu utilise CABLE Output comme micro.")
    else:
        msg = "Ta voix ne passe plus par Sosie : seulement les sons."
    return msg, _statut_html(), gr.update(visible=not autoriser), gr.update(visible=autoriser)


def ui_tester_micro(micro, profil_cible):
    try:
        hz, niveau = mesurer_ma_voix(micro)
    except Exception as e:
        raise _erreur(e)
    if niveau < -55:
        etat = "🔇 Presque rien entendu : vérifie que c'est le bon micro et qu'il n'est pas coupé."
    elif niveau > -8:
        etat = "📢 Trop fort, ça sature : baisse le volume du micro dans Windows."
    else:
        etat = "✅ Ton micro fonctionne bien."
    if hz:
        sauver_reglages({**reglages(), "ma_hauteur_hz": round(hz, 1)})
        etat += f"\nHauteur de ta voix : {hz:.0f} Hz."
    dt = demi_tons_auto(profil_cible, hz) if profil_cible else 0
    return f"{etat} (niveau {niveau:.0f} dB)", gr.update(value=dt) if profil_cible and hz else gr.update()


def ui_son_test():
    """Bip de 1,5 s envoyé dans le micro virtuel et dans ton casque : si la
    barre de ton micro bouge dans Discord ou le jeu, tout est bien branché."""
    import numpy as np
    import soundfile as sf
    if not sb.actif:
        return "Active d'abord le son en jeu (bouton ▶ en haut de l'onglet)."
    sr = 48000
    t = np.arange(int(1.5 * sr)) / sr
    bip = (0.35 * np.sin(2 * np.pi * 660 * t) * np.minimum(1, np.minimum(t, 1.5 - t) * 20)).astype(np.float32)
    f = Path(tempfile.mkdtemp(prefix="sosie_test_")) / "bip.wav"
    sf.write(f, bip, sr)
    try:
        sb.jouer_fichier(str(f))
    except Exception as e:
        raise _erreur(e)
    return ("🔊 Bip envoyé. Tu l'entends dans ton casque ? Dans Discord (Paramètres → Voix et vidéo), la barre "
            "du micro « CABLE Output » doit bouger en même temps. Si oui : tout est bon ✅")


def ui_reglages_windows():
    import subprocess
    try:
        subprocess.Popen(["control", "mmsys.cpl,,1"])   # onglet Enregistrement
        return "Fenêtre Son de Windows ouverte (onglet Enregistrement)."
    except Exception as e:
        return f"Impossible d'ouvrir les réglages : {e}"


def direct_disponible() -> bool:
    return seedvc_disponible() or any(moteur_direct(p) for p in lister_profils())


def ui_profil_direct(profil):
    if not profil:
        return ""
    m = moteur_direct(profil)
    if m == "seedvc":
        return ("✅ Prête : aucun entraînement nécessaire. Au premier lancement, Sosie mesure ta carte "
                "graphique et choisit tout seul la meilleure qualité sans coupures.")
    if m == "applio":
        return "✅ Prête (modèle entraîné)."
    return "⚠️ Le moteur de voix en direct n'est pas installé : relance installer.bat."


MODES_PTT = ["Toujours transformée", "Seulement quand je maintiens une touche"]
ANTIBRUIT = {"Désactivé": "aucun", "Doux (conseillé)": "doux", "Fort (pièce bruyante)": "fort"}


def ui_voix_direct(profil, micro, cable, casque, latence, mode_ptt, touche_ptt, antibruit):
    usage = usage_actuel()
    ptt = mode_ptt == MODES_PTT[1]
    try:
        pousse.desactiver()
        if ptt:
            PoussePourParler._lire(touche_ptt)          # touche vérifiée avant de lancer le moteur
        sauver_reglages({**reglages(), "ptt_mode": mode_ptt, "ptt_touche": touche_ptt, "antibruit": antibruit,
                         "latence": int(latence)})
        ma_hauteur = reglages().get("ma_hauteur_hz")
        if not ma_hauteur:
            yield "🎤 Première fois : parle normalement pendant 5 secondes, je règle la hauteur tout seul…"
            ma_hauteur, _ = mesurer_ma_voix(micro)
            if ma_hauteur:
                sauver_reglages({**reglages(), "ma_hauteur_hz": round(ma_hauteur, 1)})
        demi_tons = demi_tons_auto(profil, ma_hauteur)
        fin = reglages().get("reglage_fin", {}).get(profil, {})
        if fin.get("hauteur") is not None:
            demi_tons = int(fin["hauteur"])          # réglée à la main pour cette voix
        moteur.liberer_gpu()   # PC moyen ou léger : la mémoire graphique va à la voix en direct
        r = reglages()
        # « M'entendre dans le casque » : le retour arrive avec le décalage de la transformation (écho).
        # Coupé : aucun flux vers le casque n'est ouvert. Le volume se règle pendant la voix.
        retour = Soundboard.nom(casque) if r.get("ecoute_direct", True) else None
        for etat in voix_direct.demarrer(profil, usage, Soundboard.nom(micro), Soundboard.nom(cable),
                                         retour, int(demi_tons), int(latence), ptt=ptt,
                                         antibruit=ANTIBRUIT.get(antibruit, "doux"),
                                         volume_ecoute=float(r.get("volume_ecoute_direct", 0.6)),
                                         fidelite=fin.get("fidelite"),
                                         reactivite=REACTIVITES.get(r.get("reactivite"), "equilibree")):
            yield etat
        if voix_direct.actif:
            # retenue pour le Mode jeu et le menu de l'icône : « reprendre la même voix » en un clic
            sauver_reglages({**reglages(), "voix_direct_derniere": profil, "premiere_phrase": True})
        if ptt and voix_direct.actif:
            pousse.activer(touche_ptt)
            yield (f"🟢 EN DIRECT : maintiens **{touche_ptt}** pour parler avec la voix de « {profil} ». "
                   "Le reste du temps, tes potes entendent ta vraie voix.")
    except Exception as e:
        raise _erreur(e)


def ui_ecoute_direct(entendre: bool, volume: float) -> str:
    """Change le retour de ta voix transformée dans le casque, si possible sans couper la voix."""
    avant = reglages().get("ecoute_direct", True)
    sauver_reglages({**reglages(), "ecoute_direct": bool(entendre), "volume_ecoute_direct": round(float(volume), 2)})
    if not voix_direct.actif:
        return ""
    if bool(entendre) != avant:
        # ouvrir ou fermer le flux vers le casque demande de relancer la voix
        return "↻ Pris en compte au prochain « 🟢 Activer » (arrête puis réactive la voix en direct)."
    if not entendre:
        return ""
    if voix_direct.regler_ecoute(volume):
        return f"🎧 Volume du retour : {int(round(volume * 100))} %"
    return "↻ Ce moteur de voix prend le nouveau volume au prochain « 🟢 Activer »."


def ui_reglage_fin_charger(profil):
    """Valeurs du réglage fin pour cette voix : celles choisies à la main, sinon l'automatique."""
    if not profil:
        return gr.update(), gr.update(), ""
    fin = reglages().get("reglage_fin", {}).get(profil, {})
    auto = demi_tons_auto(profil, reglages().get("ma_hauteur_hz"))
    from .entrainement import modele_entraine
    note = ("" if modele_entraine(profil) else
            "ℹ️ Ces réglages agissent sur une voix **entraînée** (🎤 Voix → 🎓). Celle-ci ne l'est pas encore.")
    return (gr.update(value=fin.get("hauteur", auto), info=f"Automatique pour ta voix : {auto:+d}"),
            gr.update(value=fin.get("fidelite", 0.5)), note)


def ui_reglage_fin(profil, hauteur, fidelite):
    if not profil:
        return "Choisis d'abord la voix."
    r = reglages()
    fins = dict(r.get("reglage_fin", {}))
    fins[profil] = {"hauteur": int(hauteur), "fidelite": round(float(fidelite), 2)}
    sauver_reglages({**r, "reglage_fin": fins})
    if voix_direct.actif and voix_direct.profil == profil and voix_direct.regler_fin(int(hauteur), float(fidelite)):
        return f"🎛️ Appliqué en direct : hauteur {int(hauteur):+d}, fidélité {float(fidelite):.2f}"
    return "🎛️ Gardé pour cette voix : pris en compte au prochain « 🟢 Activer »."


def ui_reglage_fin_auto(profil):
    r = reglages()
    fins = dict(r.get("reglage_fin", {}))
    fins.pop(profil, None)
    sauver_reglages({**r, "reglage_fin": fins})
    h, f, note = ui_reglage_fin_charger(profil)
    auto = demi_tons_auto(profil, r.get("ma_hauteur_hz")) if profil else 0
    if voix_direct.actif and voix_direct.profil == profil:
        voix_direct.regler_fin(auto, 0.5)
    return h, f, "↺ Réglages automatiques remis."


REACTIVITES = {"⚡ Réactive (≈ 0,3 s)": "reactive", "⚖️ Équilibrée": "equilibree",
               "🎯 Fidèle (plus de décalage)": "fidele"}


def ui_reactivite(choix):
    sauver_reglages({**reglages(), "reactivite": choix})
    if voix_direct.actif:
        return "↻ Pris en compte au prochain « 🟢 Activer » (arrête puis réactive la voix en direct)."
    return ""


def ui_essai_rendu(profil, micro, hauteur, fidelite):
    """Parle 6 secondes : tu entends ta vraie voix, puis la même phrase avec la voix entraînée.
    Pour régler la hauteur et la fidélité sans passer par Discord."""
    from .entrainement import modele_entraine
    from .temps_reel import enregistrer_micro
    if not profil:
        raise gr.Error("Choisis d'abord la voix.")
    if not modele_entraine(profil):
        raise gr.Error("Cette voix n'est pas encore entraînée (🎤 Voix → 🎓 Entraîner).")
    try:
        audio, sr = enregistrer_micro(Soundboard.nom(micro), 6.0)
        dossier = Path(tempfile.mkdtemp(prefix="sosie_essai_"))
        brut, rendu = dossier / "ma_voix.wav", dossier / "sa_voix.wav"
        import soundfile as sf
        sf.write(brut, audio, sr)
        if not moteur.voix_entrainee(brut, rendu, profil, int(hauteur), float(fidelite)):
            raise ValueError("La conversion a échoué : envoie le rapport d'erreur (❔ Aide).")
    except Exception as e:
        raise _erreur(e)
    return str(brut), str(rendu), "▶ Compare : ta vraie voix, puis la sienne. Ajuste et réessaie si besoin."


def _garder_voix() -> bool:
    """Garder le modèle de la voix en direct prêt après « Arrêter » : seulement si la carte a la place
    (PC puissant). Sinon, la mémoire de la carte est rendue tout de suite pour le reste (et pour le jeu)."""
    return getattr(moteur, "niveau", "") == "puissant"


def ui_voix_direct_stop():
    pousse.desactiver()
    return voix_direct.arreter(garder=_garder_voix())


_relance_auto_faite = {"oui": False}


def ui_surveiller_direct():
    """Toutes les 3 s : voix en direct plantée -> ta vraie voix repasse et on
    te prévient ; périphérique débranché -> une relance automatique, puis un
    message clair si ça ne suffit pas."""
    if sb.flux_en_panne():
        if not _relance_auto_faite["oui"]:
            _relance_auto_faite["oui"] = True
            log.warning("flux audio en panne : relance automatique")
            return sb.relancer(), _statut_brut()
        return ("⚠️ Le son est en panne (périphérique débranché ?). Rebranche-le puis clique sur "
                "« 🔄 Relancer le son ».", _statut_brut())
    if sb.actif:
        _relance_auto_faite["oui"] = False
    if voix_direct.proc is not None and not voix_direct.vivant:
        derniere = voix_direct.lignes[-1] if voix_direct.lignes else ""
        pousse.desactiver()
        voix_direct.arreter()
        log.error(f"voix en direct arrêtée toute seule : {derniere}")
        return (f"⚠️ La voix en direct s'est arrêtée toute seule ({derniere}). Ta vraie voix repasse.",
                _statut_brut())
    if voix_direct.actif and voix_direct.alerte:
        alerte, voix_direct.alerte = voix_direct.alerte, ""
        return alerte, _statut_brut()
    return gr.update(), _statut_brut()


# ============================================================ 🎮 MODE JEU
def _appareils() -> tuple[str | None, str | None, str | None]:
    """VB-Cable, casque et micro : ceux enregistrés s'ils existent encore, sinon ceux de Windows."""
    sorties, entrees = Soundboard.peripheriques()
    r = reglages()
    auto = Soundboard.par_defaut()
    return (Soundboard.retrouver(r.get("sortie_micro"), sorties) or auto["cable"],
            Soundboard.retrouver(r.get("sortie_ecoute"), sorties) or auto["casque"],
            Soundboard.retrouver(r.get("entree_micro"), entrees) or auto["micro"])


_mode_jeu = {"actif": False, "message": "", "voix_en_cours": ""}
_verrou_mode = threading.Lock()


def mode_jeu_actif() -> bool:
    return _mode_jeu["actif"]


def _voix_directe_fond(profil: str):
    """Lance la voix en direct sans bloquer : appelée par le Mode jeu et par le menu de l'icône."""
    _mode_jeu["voix_en_cours"] = profil
    try:
        cable, casque, micro = _appareils()
        r = reglages()
        for etat in ui_voix_direct(profil, micro, cable, casque, r.get("latence", 250),
                                   r.get("ptt_mode", MODES_PTT[0]), r.get("ptt_touche", "souris4"),
                                   r.get("antibruit", "Doux (conseillé)")):
            _mode_jeu["message"] = etat
    except Exception as e:
        _mode_jeu["message"] = f"⚠️ Voix en direct : {e}"
        log.error(f"voix en direct (mode jeu) : {e}")
    finally:
        _mode_jeu["voix_en_cours"] = ""


def lancer_voix_directe(profil: str) -> str:
    if not profil or profil == "-":
        pousse.desactiver()
        voix_direct.arreter(garder=_garder_voix())
        return "Voix en direct arrêtée : ta vraie voix repasse."
    if profil not in lister_profils():
        return f"⚠️ La voix « {profil} » n'existe plus."
    if not direct_disponible():
        return "⚠️ La voix en direct n'est pas installée sur ce PC."
    if _mode_jeu["voix_en_cours"]:
        return "La voix en direct est déjà en train de démarrer…"
    threading.Thread(target=_voix_directe_fond, args=(profil,), daemon=True, name="voix-directe").start()
    return f"🎭 Voix de « {profil} » en préparation (quelques secondes)…"


def basculer_mode_jeu(activer: bool | None = None) -> str:
    """Un seul geste pour jouer : son en jeu + ta voix qui passe + dernière voix en direct
    + capture rapide + taper pour parler. À l'arrêt : sons coupés, voix transformée et
    taper éteints ; ta vraie voix continue de passer (sinon Discord n'entendrait plus rien)."""
    with _verrou_mode:
        if activer is None:
            activer = not _mode_jeu["actif"]
        if activer:
            try:
                cable, casque, micro = _appareils()
            except Exception as e:
                log.error(f"mode jeu, appareils : {e}")
                _mode_jeu["message"] = f"⚠️ Mode jeu impossible : le son de Windows ne répond pas ({e})."
                return _mode_jeu["message"]
            if not cable:
                _mode_jeu["message"] = ("⚠️ Mode jeu impossible sans VB-Cable : installe-le (vb-audio.com/Cable, "
                                        "gratuit), redémarre le PC, puis réessaie.")
                return _mode_jeu["message"]
            morceaux = []
            if not sb.actif:
                try:
                    sb.demarrer(cable, casque, micro)
                except Exception as e:
                    log.error(f"mode jeu, son en jeu : {e}")
                    _mode_jeu["message"] = f"⚠️ Mode jeu impossible : {_erreur(e).message}"
                    return _mode_jeu["message"]
            sauver_reglages({**reglages(), "micro_mixe": True})
            sb.r = reglages()
            morceaux.append("sons et micro prêts")
            try:
                if not capture.active:
                    _lancer_capture(reglages_capture())
                morceaux.append("replays prêts (ctrl+alt+r)")
            except Exception as e:
                log.error(f"mode jeu, capture : {e}")
            r = reglages()
            try:
                if r.get("taper_actif", True) and not taper.actif:
                    taper.activer(r.get("taper_raccourci", "ctrl+alt+t"))
                if taper.actif:
                    morceaux.append(f"taper pour parler ({taper.raccourci})")
            except Exception as e:
                log.error(f"mode jeu, taper : {e}")
            derniere = r.get("voix_direct_derniere")
            if derniere in lister_profils() and direct_disponible() and not voix_direct.actif:
                lancer_voix_directe(derniere)
                morceaux.append(f"voix de « {derniere} » en préparation")
            _mode_jeu["actif"] = True
            _mode_jeu["message"] = "🎮 Mode jeu activé : " + ", ".join(morceaux) + "."
        else:
            pousse.desactiver()
            if voix_direct.vivant:
                voix_direct.arreter(garder=_garder_voix())
            sb.tout_couper()
            taper.desactiver()
            _mode_jeu["actif"] = False
            _mode_jeu["message"] = "⏸ Mode jeu arrêté : sons coupés, ta vraie voix passe toujours."
        log.info(_mode_jeu["message"])
        return _mode_jeu["message"]


class RaccourciModeJeu:
    """Raccourci clavier global (par défaut ctrl+alt+j) qui allume ou éteint le Mode jeu, même en plein jeu."""

    def __init__(self):
        self.ecouteur = None
        self.raccourci = ""

    def activer(self, raccourci: str) -> str:
        from .soundboard import vers_pynput
        self.desactiver()
        if not raccourci:
            return "Raccourci du Mode jeu désactivé."
        try:
            from pynput import keyboard
            r = vers_pynput(raccourci)
            keyboard.HotKey.parse(r)
        except Exception:
            return f"⚠️ Raccourci « {raccourci} » non reconnu (exemple : ctrl+alt+j)."
        # la bascule part dans un fil : l'écouteur clavier ne doit jamais attendre le son
        self.ecouteur = keyboard.GlobalHotKeys(
            {r: lambda: threading.Thread(target=basculer_mode_jeu, daemon=True).start()})
        self.ecouteur.start()
        self.raccourci = raccourci
        return f"Raccourci du Mode jeu : {raccourci}"

    def desactiver(self):
        if self.ecouteur:
            try:
                self.ecouteur.stop()
            except Exception:
                pass
        self.ecouteur = None
        self.raccourci = ""


raccourci_mode_jeu = RaccourciModeJeu()


def ui_mode_jeu():
    msg = basculer_mode_jeu()
    _dernier_affichage["bouton_jeu"] = _mode_jeu["actif"]
    _dernier_affichage["mode_jeu"] = msg
    return msg, *_apparence_mode_jeu(), _statut_html()


def _apparence_mode_jeu():
    actif = _mode_jeu["actif"]
    return (gr.update(value="⏸ Arrêter le Mode jeu" if actif else "🎮 Mode jeu : tout activer",
                      variant="stop" if actif else "primary"),)


def ui_raccourci_mode_jeu(raccourci):
    raccourci = (raccourci or "").strip().lower()
    msg = raccourci_mode_jeu.activer(raccourci)
    if not msg.startswith("⚠️"):
        sauver_reglages({**reglages(), "mode_jeu_raccourci": raccourci})
    return msg


def etat_pour_icone() -> dict:
    """Ce que Sosie.exe affiche dans le menu de l'icône à côté de l'horloge."""
    return {
        "mode_jeu": _mode_jeu["actif"],
        "son": sb.actif,
        "voix_direct": voix_direct.profil if voix_direct.actif else "",
        "voix_en_cours": _mode_jeu["voix_en_cours"],
        "voix": lister_profils() if direct_disponible() else [],
        "raccourci": raccourci_mode_jeu.raccourci,
        "message": _mode_jeu["message"],
    }


def _actions_icone() -> dict:
    return {
        "mode_jeu": lambda a: basculer_mode_jeu({"on": True, "off": False}.get(a.lower())),
        "couper": lambda a: sb.tout_couper(),
        "voix": lambda a: _mode_jeu.__setitem__("message", lancer_voix_directe(a)),
    }


def _surveiller_pour_icone():
    """Renvoie l'état à Sosie.exe dès qu'il change (voix en direct prête, son arrêté…)."""
    import time as _t
    from .controle import publier
    dernier = None
    while True:
        try:
            e = etat_pour_icone()
            if e != dernier:
                publier(e)
                dernier = e
        except Exception as ex:
            log.warning(f"état pour l'icône : {ex}")
        _t.sleep(1.5)


# ============================================================ 🎧 VOIX D'UN POTE DEPUIS DISCORD
DUREE_DISCORD = 60


DUREES_DISCORD = {"1 min": 60, "3 min": 180, "5 min (idéal pour entraîner)": 300}


def ui_discord_ecouter(enregistrements, duree_choisie=None, progress=gr.Progress()):
    """Écoute le son du PC pendant une minute (le pote parle sur Discord), puis lance l'analyse.
    Le reste (prénom, accord) se fait comme d'habitude, en dessous."""
    import time as _t
    sources = [s for s in Enregistreur.sources() if s.startswith("Son du PC")]
    if not sources:
        raise gr.Error("Aucune sortie son trouvée : branche ton casque, puis réessaie.")
    # le casque d'abord : c'est là que Discord joue la voix du pote
    _, casque, _ = _appareils()
    nom_casque = Soundboard.nom(casque) if casque else ""
    source = next((s for s in sources if nom_casque and nom_casque in s), sources[0])
    try:
        msg = enregistreur.demarrer(source)
    except Exception as e:
        raise _erreur(e)
    if not msg.startswith("⏺"):
        raise gr.Error(msg)
    debut = _t.time()
    try:
        ANNULATION.clear()
        duree = DUREES_DISCORD.get(duree_choisie, DUREE_DISCORD)
        while (ecoule := _t.time() - debut) < duree:
            if ANNULATION.is_set():
                raise gr.Error("⏹ Écoute annulée.")
            progress(ecoule / duree,
                     desc=f"🎧 J'écoute Discord… encore {int(duree - ecoule)} s. Fais parler ton pote "
                          "(il raconte sa journée, il lit un texte). Toi, coupe ton micro.")
            _t.sleep(0.5)
    finally:
        fichier, msg = enregistreur.arreter()
    if not fichier:
        raise gr.Error(f"{msg} Vérifie que le son de Discord sort bien dans ton casque.")
    liste = list(enregistrements or []) + [fichier]
    progress(1.0, desc="Écoute terminée : j'analyse…")
    # Discord ne mélange pas le son du jeu : l'analyse classique fait le tri entre les personnes
    sortie = ui_analyser(None, liste, isolation_disponible(), True, 0.42, progress=progress)
    return (liste, *sortie)


# ============================================================ 🚀 ASSISTANT DU PREMIER LANCEMENT
def _cable_present() -> bool:
    return any("CABLE INPUT" in s.upper() for s in _sorties_en_cache())


def assistant_a_montrer() -> bool:
    """Au premier lancement seulement. Quelqu'un qui a déjà tout réglé (mise à jour) ne le voit pas."""
    r = reglages()
    if r.get("assistant_fini"):
        return False
    return not (r.get("premiere_phrase") and lister_profils())


def html_etape_cable() -> str:
    if _cable_present():
        return ('<div class="sosie-ok">✅ <b>VB-Cable est installé.</b> C\'est le micro virtuel par lequel Sosie parle '
                'dans Discord et dans tes jeux. Rien d\'autre à faire ici : clique sur « Suivant ».</div>')
    return ('<div class="sosie-attention">⬜ <b>VB-Cable n\'est pas encore installé.</b> C\'est un micro virtuel gratuit : '
            'Sosie parle dedans, et Discord ou ton jeu l\'écoute comme un vrai micro.<ol>'
            '<li>Ouvre <a href="https://vb-audio.com/Cable/" target="_blank">vb-audio.com/Cable</a> et télécharge le pack Windows.</li>'
            '<li>Décompresse-le, clic droit sur <b>VBCABLE_Setup_x64.exe</b> → « Exécuter en tant qu\'administrateur » → Install.</li>'
            '<li>Redémarre le PC, rouvre Sosie : l\'assistant reprend ici.</li></ol>'
            'Tu peux aussi passer cette étape : créer des voix et des sons marche sans VB-Cable.</div>')


def illustration_discord() -> str:
    """Schéma maison (pas une capture d'écran) de l'écran de réglage de la voix dans Discord."""
    ligne = ('<div style="margin:10px 0"><div style="font-size:11px;letter-spacing:.06em;color:#94a3b8;'
             'text-transform:uppercase;font-weight:700">{t}</div><div style="margin-top:4px;padding:9px 12px;'
             'border-radius:8px;background:#0f172a;border:{b};color:#e2e8f0;display:flex;justify-content:space-between">'
             '<span>{v}</span><span style="color:#64748b">▾</span></div>{n}</div>')
    note = '<div style="color:#22d3ee;font-size:12px;margin-top:4px">{}</div>'
    return ('<div style="display:flex;gap:18px;flex-wrap:wrap;align-items:flex-start">'
            '<div style="flex:1 1 300px;max-width:420px;padding:16px 18px;border-radius:14px;background:#1e293b;'
            'border:1px solid #334155;font-size:14px">'
            '<div style="color:#94a3b8;font-size:12px">Discord › ⚙️ Paramètres utilisateur › <b style="color:#e2e8f0">'
            'Voix et vidéo</b></div>'
            + ligne.format(t="Périphérique d'entrée", b="2px solid #22d3ee", v="🎤 CABLE Output (VB-Audio Virtual Cable)",
                           n=note.format("👆 Le seul réglage indispensable"))
            + ligne.format(t="Périphérique de sortie", b="1px solid #334155", v="🎧 Ton casque", n="")
            + ligne.format(t="Suppression du bruit", b="1px solid #334155", v="Aucune (ou Standard)",
                           n=note.format("Sinon Discord efface les sons de Sosie"))
            + '</div><div style="flex:1 1 220px;font-size:14px;line-height:1.6">'
              '<b>Dans Discord</b> : Paramètres (roue dentée en bas à gauche) → Voix et vidéo → '
              'Périphérique d\'entrée : <b>CABLE Output</b>.<br><br>'
              '<b>Dans tes jeux</b> (Call of Duty…) : même chose dans les réglages du chat vocal.<br><br>'
              '<b>Ta vraie voix passe aussi</b> grâce au bouton « 🎤 Activer mon micro » de l\'onglet 🎮 En jeu, '
              'ou d\'un coup avec le <b>🎮 Mode jeu</b> en haut de Sosie.</div></div>')


def _assistant_vue(etape: int):
    etape = max(1, min(3, int(etape)))
    points = "".join(
        f'<span style="display:inline-block;width:{28 if i == etape else 10}px;height:10px;border-radius:99px;'
        f'margin-right:6px;background:{"#22d3ee" if i <= etape else "#334155"}"></span>' for i in (1, 2, 3))
    titre = ["Le micro virtuel", "Ta première voix", "Régler Discord"][etape - 1]
    entete_html = (f'<div style="display:flex;align-items:center;gap:12px"><b style="font-size:18px">🚀 Bienvenue ! '
                   f'Étape {etape}/3 : {titre}</b><span>{points}</span></div>')
    # Gradio 6 ne fait jamais apparaître un HTML caché au départ dans ce cadre : il reste visible,
    # vide aux étapes 1 et 2, et l'illustration y est mise en arrivant à l'étape 3
    discord = illustration_discord() if etape == 3 else ""
    return (etape, entete_html, gr.update(visible=etape == 1), gr.update(visible=etape == 2),
            discord, gr.update(visible=etape > 1),
            gr.update(value="✅ C'est parti !" if etape == 3 else "Suivant →"),
            html_etape_cable() if etape == 1 else gr.update())


# Attention (Gradio 6) : rendre le cadre visible dans la même réponse que les écrans remet les écrans
# à leur état de départ. Le cadre n'est donc touché que pour le cacher, à la fin.
def ui_assistant_suivant(etape):
    if int(etape) >= 3:
        return ui_assistant_fin()
    return (*_assistant_vue(int(etape) + 1), gr.update(), gr.update())


def ui_assistant_retour(etape):
    return (*_assistant_vue(int(etape) - 1), gr.update(), gr.update())


def ui_assistant_fin():
    sauver_reglages({**reglages(), "assistant_fini": True})
    return (*[gr.update()] * 8, gr.update(visible=False), _statut_html())


def ui_assistant_discord():
    """Étape 2, « la voix d'un pote » : direction l'onglet 🎤 Voix, l'assistant passe à Discord."""
    return (*_assistant_vue(3), gr.update(), gr.update(selected="voix"))


# ============================================================ 👁️ MODE SIMPLE / EXPERT
MODES_AFFICHAGE = ["😊 Simple", "🛠️ Expert"]


def mode_expert() -> bool:
    return reglages().get("mode_affichage") == "expert"


def ui_mode_affichage(choix, nb_composants: int):
    expert = choix is True or choix == MODES_AFFICHAGE[1]
    if choix is not None:
        sauver_reglages({**reglages(), "mode_affichage": "expert" if expert else "simple"})
    return [gr.update(visible=expert) for _ in range(nb_composants)]


def ui_selection(choix):
    p = next((p for p in charger_pads() if p["id"] == _id(choix)), None)
    if not p:
        return "", "", 1.0, None, gr.update(choices=pages_existantes(), value=PAGE_DEFAUT)
    return (p["nom"], p.get("raccourci", ""), p.get("volume", 1.0), p["fichier"],
            gr.update(choices=pages_existantes(), value=page_de(p)))


def ui_enregistrer_pad(choix, nom, raccourci, volume, page):
    page = (page or "").strip()[:30] or PAGE_DEFAUT
    if not modifier_pad(_id(choix), nom=nom, raccourci=raccourci, volume=float(volume), page=page):
        return "Choisis un son.", tableau_pads(), gr.update()
    sb.cache.clear()
    msg = "✅ Enregistré"
    if sb.actif:
        _, refuses = sb.activer_raccourcis()
        if refuses:
            msg += f" · ⚠️ raccourci non reconnu : {', '.join(refuses)}"
    return msg, tableau_pads(), gr.update(choices=choix_pads())


def ui_supprimer_pad(choix):
    supprimer_pad(_id(choix))
    return "🗑️ Supprimé", tableau_pads(), gr.update(choices=choix_pads(), value=None)


def ui_importer(fichiers):
    import shutil
    from pathlib import Path
    dest = DOSSIER_PADS / "importes"
    dest.mkdir(parents=True, exist_ok=True)
    for f in fichiers or []:
        chemin = Path(f if isinstance(f, str) else f.name)
        copie, n = dest / chemin.name, 2
        while copie.exists():                      # ne jamais écraser un son déjà importé
            copie = dest / f"{chemin.stem}-{n}{chemin.suffix}"
            n += 1
        shutil.copy(chemin, copie)
        ajouter_pad(str(copie), nom=chemin.stem)
    return tableau_pads(), gr.update(choices=choix_pads())


# ---------------------------------------------------------------- capture rapide
CAPTURE_DEFAUT = {"capture_active": True, "capture_pc": True, "capture_micro": True, "capture_secondes": 30,
                  "capture_garder": "ctrl+alt+r", "capture_libre": "ctrl+alt+e"}


def reglages_capture() -> dict:
    r = reglages()
    return {k: r.get(k, v) for k, v in CAPTURE_DEFAUT.items()}


def _lancer_capture(rc: dict) -> str:
    if not rc["capture_active"]:
        capture.arreter()
        return capture.etat()
    return capture.demarrer(rc["capture_pc"], rc["capture_micro"], rc["capture_secondes"],
                            nom_micro=reglages().get("entree_micro"),
                            raccourci_garder=rc["capture_garder"], raccourci_libre=rc["capture_libre"])


def ui_appliquer_capture(active, pc, micro, secondes, garder, libre):
    rc = {"capture_active": bool(active), "capture_pc": bool(pc), "capture_micro": bool(micro),
          "capture_secondes": int(secondes), "capture_garder": (garder or "").strip(),
          "capture_libre": (libre or "").strip()}
    sauver_reglages({**reglages(), **rc})
    return _lancer_capture(rc), _texte_capture()


def _texte_capture() -> str:
    rc = reglages_capture()
    return (f"Sosie garde en mémoire les **{rc['capture_secondes']} dernières secondes** de ce que tu entends "
            f"(Discord, jeu…) et de ton micro. N'importe où, même en plein Discord : **{rc['capture_garder']}** "
            f"pour les garder, **{rc['capture_libre']}** pour démarrer puis arrêter un enregistrement. "
            "Un bip te confirme. Rien n'est enregistré sur le disque tant que tu n'appuies pas. "
            "*Préviens tes potes quand tu les enregistres.*")


def choix_captures(cherche: str = "") -> list[tuple[str, str]]:
    import soundfile as sf
    sortie = []
    mots = [m for m in (cherche or "").lower().split() if m]
    for f in lister_captures():
        if mots:
            texte = (texte_de(f) + " " + Path(f).stem).lower()
            if not all(m in texte for m in mots):
                continue
        nom = Path(f).stem
        type_ = ("💾 Replay" if nom.startswith("replay") else
                 "♻️ Récupéré" if nom.endswith("_recupere") else "⏺ Enregistrement")
        try:
            jour, heure = nom.split("_")[1:3]
            quand = f"{jour[8:10]}/{jour[5:7]} à {heure.replace('-', ':')}"
        except Exception:
            quand = nom
        try:
            d = sf.info(f).duration
            duree = f"{d:.0f} s" if d < 60 else f"{int(d // 60)} min {int(d % 60):02d}"
        except Exception:
            duree = "?"
        sortie.append((f"{type_} · {quand} · {duree}", f))
    return sortie


def _rafraichir_captures(choisi=None, cherche: str = ""):
    choix = choix_captures(cherche)
    valeur = choisi if choisi in [c[1] for c in choix] else (choix[0][1] if choix else None)
    return gr.update(choices=choix, value=valeur)


def ui_capture_garder():
    fichier, msg = capture.garder()
    return msg, _rafraichir_captures(fichier), fichier


def ui_capture_libre():
    fichier, msg = capture.basculer_libre()
    return msg, _rafraichir_captures(fichier), fichier


def ui_capture_tick(nb_connu):
    n = len(lister_captures())
    if n != nb_connu:   # une capture faite au raccourci (Discord, jeu) apparaît toute seule
        choix = _rafraichir_captures()
        return capture.etat(), choix, n, (choix["value"] if isinstance(choix, dict) else None)
    return capture.etat(), gr.update(), n, gr.update()


def _capture_existe(f) -> bool:
    import os
    return bool(f) and os.path.exists(f) and DOSSIER_CAPTURES.resolve() in Path(f).resolve().parents


def ui_capture_pad(f):
    import shutil
    if not _capture_existe(f):
        return "Choisis un enregistrement.", tableau_pads(), gr.update()
    dest = DOSSIER_PADS / "captures"
    dest.mkdir(parents=True, exist_ok=True)
    copie = dest / Path(f).name
    shutil.copy(f, copie)   # copie : la soundboard garde le son même si la capture est effacée
    ajouter_pad(str(copie), nom=Path(f).stem.replace("_", " "))
    sb.cache.clear()
    return "➕ Ajouté à ta soundboard (onglet 🎮 En jeu, « Mes sons »).", tableau_pads(), gr.update(choices=choix_pads())


def ui_capture_vers(f, liste):
    if not _capture_existe(f):
        return "Choisis un enregistrement.", liste
    liste = list(liste or [])
    if f not in liste:
        liste.append(f)
    return f"✅ Ajouté ({len(liste)} enregistrement(s) prêt(s)) : va dans l'onglet correspondant pour continuer.", liste


def ui_texte_capture(f):
    if not f:
        return ""
    texte = texte_de(f)
    if texte:
        return f"📝 *{texte}*"
    if transcripteur.actif.is_set():
        return "📝 *Mise par écrit en cours… (quelques secondes à quelques minutes)*"
    return ""


def ui_chercher_captures(cherche):
    choix = choix_captures(cherche)
    if cherche and not choix:
        return gr.update(choices=[], value=None), "Rien trouvé avec ces mots."
    return gr.update(choices=choix, value=choix[0][1] if choix else None), ""


def ui_capture_suppr(f):
    if not _capture_existe(f):
        return "Choisis un enregistrement.", _rafraichir_captures(), None
    try:
        Path(f).with_suffix(".txt").unlink(missing_ok=True)
        Path(f).unlink()
    except OSError as e:
        return f"Impossible de supprimer : {e}", _rafraichir_captures(f), f
    choix = _rafraichir_captures()
    return "🗑️ Supprimé.", choix, choix["value"] if isinstance(choix, dict) else None


def ui_appliquer_taper(actif, voix, raccourci):
    raccourci = (raccourci or "ctrl+alt+t").strip()
    sauver_reglages({**reglages(), "taper_actif": bool(actif), "taper_voix": voix or "", "taper_raccourci": raccourci})
    if not actif:
        taper.desactiver()
        return "⚪ Taper pour parler désactivé."
    return taper.activer(raccourci)


def ui_etat_taper():
    base = (f"🟢 Prêt : **{taper.raccourci}** n'importe où, même en jeu · voix : **{_voix_taper() or 'aucune'}**"
            if taper.actif else "⚪ Taper pour parler désactivé.")
    return base + (f"\n\nDernière phrase : {taper.dernier_etat}" if taper.dernier_etat else "")


def ui_puissance(choix):
    cle = {v: k for k, v in NIVEAUX.items()}.get(choix, "auto")
    sauver_reglages({**reglages(), "puissance": cle})
    with moteur.verrou:
        niveau = moteur.choisir_puissance(cle)
        moteur._whisper = None                  # rechargé avec le bon nombre de cœurs
    appliquer_priorite(niveau)
    return (f"✅ Sosie fonctionne maintenant en mode **{NIVEAUX[niveau]}**.",
            gr.update(value=moteur.reglages_puissance["prises"]))


def ui_nouveau_code():
    telecommande.regenerer_jeton()
    return ui_telecommande()


def ui_telecommande():
    try:
        adresse = telecommande.demarrer()
        message = (f"Scanne le QR code avec ton téléphone (même Wi-Fi que le PC).\n{adresse}\n"
                   "Si Windows demande l'autorisation du pare-feu, accepte pour les réseaux privés.")
        return message, telecommande.qr()
    except Exception as e:
        return f"⚠️ {e}", None


# ==================================================================== interface
with gr.Blocks(title="Sosie") as app:
    gr.HTML(entete(diagnostic()))
    with gr.Row(equal_height=False):
        bouton_mode_jeu = gr.Button("🎮 Mode jeu : tout activer", variant="primary", size="lg", scale=4)
        mode_affichage = gr.Checkbox(value=mode_expert(), label="🛠️ Expert : tous les réglages", scale=1,
                                     min_width=200, container=False)
    msg_mode_jeu = gr.Markdown()
    statut = gr.HTML()

    # ------------------------------------------------ assistant du premier lancement (3 écrans)
    etape_assistant = gr.State(1)
    with gr.Column(visible=assistant_a_montrer(), elem_classes=["sosie-assistant"]) as bloc_assistant:
        titre_assistant = gr.HTML()
        with gr.Column(visible=True) as assistant_1:
            html_cable = gr.HTML(html_etape_cable())
            bouton_assistant_cable = gr.Button("🔎 Vérifier à nouveau", size="sm")
        with gr.Column(visible=False) as assistant_2:
            gr.Markdown("**Avec quelle voix tu commences ?**\n\n"
                        "- **Les voix d'essai** : 9 voix prêtes en 2 à 3 minutes, pour tout tester tout de suite.\n"
                        "- **La voix d'un pote** : pendant un appel Discord avec lui (et avec son accord), "
                        "Sosie l'écoute une minute et crée sa voix.")
            with gr.Row():
                bouton_assistant_essai = gr.Button("🧪 Ajouter les voix d'essai", variant="primary")
                bouton_assistant_pote = gr.Button("🎧 La voix d'un pote (onglet 🎤 Voix)")
            msg_assistant_essai = gr.Markdown()
        html_discord = gr.HTML("")
        with gr.Row():
            bouton_assistant_retour = gr.Button("← Retour", visible=False, size="sm", scale=1)
            bouton_assistant_passer = gr.Button("Passer l'assistant", size="sm", scale=1)
            bouton_assistant_suivant = gr.Button("Suivant →", variant="primary", scale=2)
    enregistrements_voix = gr.State([])
    enregistrements_vc = gr.State([])
    analyse_state = gr.State()
    pads_version = gr.State(0)

    # onglets principaux : l'assistant et les boutons « Aller à… » peuvent y emmener directement
    with gr.Tabs() as onglets:
        # ============================================================ 🎤 VOIX
        with gr.Tab("🎤 Voix", id="voix"):
            with gr.Group(visible=not lister_profils()) as bloc_essai:
                gr.Markdown("### 🧪 Pas encore de voix ? Essaie tout de suite\nNeuf voix d'essai prêtes à l'emploi "
                            "(naturelle, grave, très grave, aiguë, petite voix, énergique, commentateur, calme, conteur), "
                            "pour tester « Faire parler », la soundboard et la voix "
                            "en direct sans enregistrer personne. C'est la voix de démonstration fournie avec Chatterbox, "
                            "le moteur de Sosie. Environ 2 à 3 minutes.")
                bouton_essai = gr.Button("🧪 Ajouter les voix d'essai", variant="primary")
            msg_essai = gr.Markdown()
            with gr.Group():
                gr.Markdown("### 🎧 La voix d'un pote, pendant que vous êtes sur Discord\n"
                            "Un clic : Sosie écoute l'appel (**1, 3 ou 5 minutes**) pendant que ton pote parle (il raconte sa "
                            "journée, il lit un texte). Coupe ton micro et ne lance pas de sons pendant ce temps. "
                            "Ensuite, Sosie analyse tout seul : il ne reste qu'à choisir sa voix, son prénom et son accord, "
                            "juste en dessous.")
                with gr.Row(equal_height=True):
                    bouton_discord = gr.Button("🎧 Écouter Discord et créer sa voix", variant="primary", size="lg",
                                               scale=3)
                    duree_discord = gr.Radio(list(DUREES_DISCORD), value="1 min", show_label=False, scale=2,
                                             container=False)
            gr.Markdown("### Ou dépose ses enregistrements\nVocaux, clips ou vidéos de parties, même avec le son du jeu. "
                        "Sosie fait le tri tout seul.")
            fichiers = gr.File(label="Glisse ses enregistrements ici (audio ou vidéo)", file_count="multiple", height=150)
            acc_enreg_voix = bloc_enregistreur(enregistrements_voix)
            with gr.Row():
                bouton_analyser = gr.Button("🔍 Analyser", variant="primary", size="lg", scale=4)
                bouton_annuler_analyse = gr.Button("⏹ Annuler", size="lg", scale=1)
            # assez haut pour que la barre d'avancement (pourcentage, temps restant) se voie bien sous le bouton
            rapport = gr.Markdown(min_height=110)
            bouton_essai_2 = gr.Button("🧪 Ajouter ou refaire les voix d'essai", size="sm")

            with gr.Group(visible=True):
                with gr.Row():
                    apercus = [gr.Audio(type="filepath", visible=False, interactive=False, show_label=True)
                               for _ in range(MAX_GROUPES)]
                choisis = gr.CheckboxGroup([], label="C'est qui, ton pote ? (écoute et coche)")
                with gr.Row():
                    nom = gr.Dropdown(lister_profils(), value=None, allow_custom_value=True, scale=2,
                                      label="Son prénom")
                    usages = gr.CheckboxGroup(USAGES, value=["Usage privé entre nous"], scale=3,
                                              label="Il ou elle est d'accord pour")
                accord = gr.Checkbox(label="✋ Je confirme : cette personne est d'accord pour que sa voix soit clonée")
                note = gr.Textbox(visible=False)
                bouton_creer = gr.Button("✅ Ajouter la voix", variant="primary", size="lg")
                resultat_creation = gr.Markdown()

            # ------------------------------------------------ 🎓 entraînement : la voix en direct la plus fidèle
            with gr.Group():
                gr.Markdown("### 🎓 Entraîner une voix : la voix en direct la plus réaliste\n"
                            "Sosie apprend vraiment la voix (au lieu de la copier à la volée) à partir de tous ses "
                            "passages : **10 minutes ou plus** de son propre pour un résultat bluffant. Compte "
                            "30 min à 1 h sur une bonne carte graphique ; tu peux réduire Sosie pendant ce temps. "
                            "Ensuite, la voix en direct et « Faire parler » l'utilisent automatiquement.")
                with gr.Row():
                    profil_entr = gr.Dropdown(lister_profils(), value=None, label="Voix à entraîner", scale=2)
                    qualite_entr = gr.Radio(list(QUALITES_ENTRAINEMENT), value=list(QUALITES_ENTRAINEMENT)[1],
                                            label="Qualité", scale=3)
                etat_entr = gr.Markdown()
                with gr.Row():
                    bouton_entr = gr.Button("🎓 Entraîner cette voix", variant="primary", size="lg", scale=4)
                    bouton_annuler_entr = gr.Button("⏹ Annuler", size="lg", scale=1)
                rapport_entr = gr.Markdown(min_height=60)

            with gr.Accordion("⚙️ Options", open=False) as acc_options_voix:
                with gr.Row():
                    isoler_voix = gr.Checkbox(value=isolation_disponible(), interactive=isolation_disponible(),
                                              label="Retirer le son du jeu et la musique")
                    verifier = gr.Checkbox(value=True, label="Écarter les cris et le bruit")
                seuil_voix = gr.Slider(0.25, 0.65, value=0.42, step=0.01,
                                       label="Séparation des voix : baisse si deux personnes sont mélangées, monte si une personne est coupée en deux")
                bouton_regrouper = gr.Button("🔁 Refaire les groupes")
                with gr.Accordion("📄 Phrases à lire (si ton pote est à côté de toi)", open=False):
                    gr.Markdown(PHRASES_A_LIRE)
                with gr.Accordion("🚀 Réalisme maximal et voix en direct (entraînement Applio)", open=False):
                    gr.Markdown("Avec 10 min de voix ou plus, un entraînement dans Applio rend le timbre quasi parfait "
                                "et permet la voix en direct.")
                    profil_applio = gr.Dropdown(lister_profils(), label="Voix")
                    bouton_applio = gr.Button("Préparer le dossier pour Applio")
                    msg_applio = gr.Textbox(show_label=False, lines=3)
                with gr.Accordion("🗑️ Supprimer une voix", open=False):
                    profil_suppr = gr.Dropdown(lister_profils(), value=None, label="Voix à supprimer")
                    confirme_suppr = gr.Checkbox(label="Je confirme : tout sera effacé définitivement")
                    bouton_suppr = gr.Button("Supprimer", variant="stop")
                    msg_suppr = gr.Markdown()

        # ============================================================ 💬 FAIRE PARLER
        with gr.Tab("💬 Faire parler", id="parler"):
            with gr.Row():
                profil = gr.Dropdown(lister_profils(), label="Voix", scale=1)
                ton = gr.Radio(list(TONS), value="🙂 Normal", label="Ton", scale=2)
                effet = gr.Dropdown(EFFETS, value="Aucun", label="Effet de personnage", scale=1)
            texte = gr.Textbox(label="Ce qu'il doit dire", lines=3, placeholder="Écris n'importe quoi…")
            with gr.Row():
                bouton_gen = gr.Button("🗣️ Générer", variant="primary", size="lg", scale=2)
                bouton_direct = gr.Button("📢 Dire en jeu maintenant", size="lg", scale=1)
            message_gen = gr.Markdown()
            audio1 = gr.Audio(label="Résultat", type="filepath")
            with gr.Row():
                bouton_garder = gr.Button("➕ Ajouter à mes sons", variant="primary")
                bouton_autre = gr.Button("🔁 Autre version")
            message_garder = gr.Markdown()
            etat = gr.State()

            with gr.Accordion("⚙️ Options et détails", open=False) as acc_options_parler:
                with gr.Row():
                    debit = gr.Radio(list(DEBITS), value="Normal", label="Débit")
                    nb = gr.Slider(1, 8, value=moteur.reglages_puissance["prises"], step=1,
                                   label="Essais (plus = meilleur mais plus lent)")
                bilan = gr.Textbox(label="Détails", lines=2)
                audio2 = gr.Audio(label="Deuxième meilleure version", type="filepath")
                tableau = gr.Dataframe(headers=["Version", "Statut", "Score", "Compréhension", "Ressemblance", "Durée (s)",
                                                "Entendu"], interactive=False, wrap=True)
                with gr.Row():
                    choix = gr.Radio([], label="Choisir une autre version")
                    ecoute = gr.Audio(label="Écoute", type="filepath")
                etat_direct = gr.Textbox(label="Dire en jeu", lines=3)
                with gr.Accordion("📦 Plusieurs phrases d'un coup", open=False):
                    lot = gr.Textbox(label="Une phrase par ligne (chacune devient un son)", lines=6)
                    bouton_lot = gr.Button("Tout créer")
                    rapport_lot = gr.Textbox(show_label=False, lines=6)

        # ============================================================ 🎭 CHANGER UNE VOIX
        with gr.Tab("🎭 Changer une voix", id="changer"):
            gr.Markdown("### Mets la voix de ton pote sur n'importe quelle vidéo\nLe timing et le son du jeu sont gardés.")
            fichier_vc = gr.File(label="Glisse une vidéo ou un audio ici", height=150)
            bloc_enregistreur(enregistrements_vc)
            with gr.Row():
                profil_vc = gr.Dropdown(lister_profils(), label="Voix à mettre", scale=2)
                effet_vc = gr.Dropdown(EFFETS, value="Aucun", label="Effet de personnage", scale=1)
                bouton_vc = gr.Button("🎭 Changer la voix", variant="primary", size="lg", scale=1)
                bouton_annuler_vc = gr.Button("⏹ Annuler", size="lg", scale=0, min_width=110)
            bilan_vc = gr.Markdown()
            video_vc = gr.Video(label="Résultat vidéo", visible=False)
            audio_vc = gr.Audio(type="filepath", label="Résultat audio")
            resultat_vc = gr.State()
            with gr.Row():
                nom_vc = gr.Textbox(show_label=False, placeholder="Nom du son (ex : Kiki commentateur)", scale=2)
                bouton_vc_garder = gr.Button("➕ Ajouter à mes sons", scale=1)
            msg_vc = gr.Markdown()
            with gr.Accordion("⚙️ Options", open=False) as acc_options_vc:
                garder_fond = gr.Checkbox(value=True, label="Garder le son du jeu et la musique")

        # ============================================================ 🎮 EN JEU
        with gr.Tab("🎮 En jeu", id="jeu"):
            # une seule rangée : le son en jeu, ta voix, et le bouton panique
            with gr.Row(equal_height=True):
                bouton_on = gr.Button("▶ Activer le son en jeu", variant="primary", scale=3)
                bouton_off = gr.Button("⏸ Pause", scale=1)
                micro_ok = reglages().get("micro_mixe", False)
                bouton_micro_on = gr.Button("🎤 Activer mon micro", visible=not micro_ok, scale=2)
                bouton_micro_off = gr.Button("🔇 Couper mon micro", visible=micro_ok, scale=2)
                bouton_stop = gr.Button("⏹ Couper les sons", variant="stop", scale=2)
            etat_sb = gr.Markdown()
            etat_micro = gr.Markdown("<small>Discord ou ton jeu sur **CABLE Output** ? « Activer mon micro » : tes potes "
                                     "t'entendent aussi, en plus des sons.</small>" if not reglages().get("micro_mixe") else "")

            surveillance = gr.Timer(3)

            # sous-onglets : chaque fonction à sa place, rien à faire défiler
            with gr.Tabs():
                with gr.Tab("🎛️ Soundboard"):
                    gr.Markdown("### 🎛️ Mes sons")
                    with gr.Row():
                        page_sel = gr.Radio([TOUTES] + pages_existantes(), value=TOUTES, show_label=False, scale=3)
                        recherche = gr.Textbox(show_label=False, placeholder="🔍 Chercher un son…", scale=2)

                    @gr.render(inputs=[pads_version, recherche, page_sel])
                    def grille(_version, filtre, page):
                        pads = [p for p in charger_pads() if (not filtre or filtre.lower() in p["nom"].lower())
                                and (not page or page == TOUTES or page_de(p) == page)]
                        if not pads:
                            gr.Markdown("Aucun son ici : crée-en dans « 💬 Faire parler », ou importe-en plus bas.")
                            return
                        groupes = {}
                        for p in pads:
                            groupes.setdefault(page_de(p), []).append(p)
                        for nom_page in sorted(groupes, key=lambda s: (s != PAGE_DEFAUT, s.lower())):
                            if len(groupes) > 1:
                                gr.Markdown(f"**{nom_page}**")
                            with gr.Row(equal_height=True):
                                for p in groupes[nom_page]:
                                    etiquette = p["nom"][:42] + (f"  ·  {p['raccourci']}" if p.get("raccourci") else "")
                                    b = gr.Button(etiquette, min_width=180, scale=0, elem_classes=["pad"])
                                    b.click(lambda pid=p["id"]: sb.jouer(pid), None, etat_sb)

                    with gr.Accordion("✏️ Modifier mes sons (raccourcis, volume, import)", open=False):
                        pads_tab = gr.Dataframe(tableau_pads(), headers=["Nom", "Page", "Voix", "Raccourci", "Volume", "id"],
                                                interactive=False, wrap=True)
                        with gr.Row():
                            pad_choix = gr.Dropdown(choix_pads(), label="Son")
                            pad_nom = gr.Textbox(label="Nom")
                            pad_raccourci = gr.Textbox(label="Raccourci (ex : ctrl+alt+1, f9)")
                            pad_volume = gr.Slider(0, 2, value=1.0, step=0.05, label="Volume de ce son")
                            pad_page = gr.Dropdown(pages_existantes(), value=PAGE_DEFAUT, allow_custom_value=True,
                                                   label="Page (choisis ou tape un nouveau nom)")
                        pad_apercu = gr.Audio(type="filepath", label="Aperçu")
                        with gr.Row():
                            bouton_pad_ok = gr.Button("💾 Enregistrer")
                            bouton_pad_del = gr.Button("🗑️ Supprimer")
                        msg_pad = gr.Markdown()
                        importer = gr.File(label="Importer d'autres sons (mp3, wav…)", file_count="multiple", height=110)

                    with gr.Accordion("📱 Télécommande sur ton téléphone", open=False):
                        with gr.Row():
                            bouton_tel = gr.Button("Afficher le QR code")
                            bouton_code = gr.Button("🔄 Nouveau code")
                        msg_tel = gr.Markdown()
                        qr = gr.Image(show_label=False, height=240)

                with gr.Tab("🎭 Voix en direct"):
                    with gr.Group(visible=direct_disponible()) as bloc_direct:
                        gr.Markdown("### 🎭 Parle en direct avec sa voix")
                        with gr.Row():
                            profil_direct = gr.Dropdown(lister_profils(), label="Parler avec la voix de", scale=2)
                            bouton_vd_on = gr.Button("🟢 Activer", variant="primary", scale=1)
                            bouton_vd_off = gr.Button("🔴 Arrêter", scale=1)
                        info_direct = gr.Markdown("Tu parles normalement : tes potes entendent sa voix, homme ou femme. "
                                                  "Ça marche tout de suite ; pour un rendu vraiment réaliste, entraîne "
                                                  "la voix (🎤 Voix → 🎓 Entraîner), Sosie l'utilisera tout seul.")
                        with gr.Row():
                            mode_ptt = gr.Radio(MODES_PTT, value=reglages().get("ptt_mode", MODES_PTT[0]),
                                                label="Ta voix transformée", scale=3)
                            touche_ptt = gr.Textbox(value=reglages().get("ptt_touche", "souris4"), scale=1,
                                                    label="Touche à maintenir (ex. v, f8, alt, souris4)")
                        antibruit = gr.Radio(list(ANTIBRUIT), value=reglages().get("antibruit", "Doux (conseillé)"),
                                             label="Antibruit du micro (ventilo, souffle, clavier) : agit avant la transformation")
                        reactivite = gr.Radio(list(REACTIVITES), value=reglages().get("reactivite", "⚖️ Équilibrée"),
                                              label="Réactivité : délai entre ta parole et sa voix",
                                              info="Réactive : la voix suit presque tout de suite, timbre un peu moins fin. "
                                                   "Fidèle : timbre le plus fin, mais plus de décalage.")
                        with gr.Row(equal_height=True):
                            ecoute_direct = gr.Checkbox(value=reglages().get("ecoute_direct", True), scale=2,
                                                        label="🎧 M'entendre dans le casque",
                                                        info="Tu entends ce que tes potes entendent, avec un petit "
                                                             "décalage (≈ 0,3 s) : ça fait un écho. Décoche si ça te gêne. "
                                                             "Tes potes, eux, n'entendent jamais d'écho.")
                            volume_ecoute_direct = gr.Slider(0, 1.5, value=reglages().get("volume_ecoute_direct", 0.6),
                                                             step=0.05, scale=2, label="Volume du retour")
                        msg_ecoute_direct = gr.Markdown()
                        with gr.Accordion("🎛️ Réglage fin de la voix entraînée (pendant que tu parles)", open=False):
                            gr.Markdown("**Hauteur** : si la voix sonne trop aiguë ou trop grave par rapport à ton pote, "
                                        "décale de 1 ou 2. **Fidélité du timbre** : plus haut = plus proche de sa voix, "
                                        "plus bas = plus naturel et plus clair. Change en direct, sans couper.")
                            with gr.Row():
                                hauteur_fin = gr.Slider(-12, 12, value=0, step=1, label="Hauteur (demi-tons)", scale=2)
                                fidelite_fin = gr.Slider(0, 1, value=0.5, step=0.05, label="Fidélité du timbre", scale=2)
                                bouton_fin_auto = gr.Button("↺ Automatique", scale=1)
                            msg_fin = gr.Markdown()
                            bouton_essai_rendu = gr.Button("🎙️ Essayer : parle 6 secondes, écoute le rendu")
                            with gr.Row():
                                essai_brut = gr.Audio(label="Ta vraie voix", interactive=False)
                                essai_rendu = gr.Audio(label="Avec sa voix entraînée", interactive=False)
                        etat_vd = gr.Markdown()
                    if not direct_disponible():
                        gr.Markdown("🎭 *La voix en direct a besoin d'une carte graphique NVIDIA ou AMD : relance installer.bat "
                                    "sur un PC équipé. En attendant : « 📢 Dire en jeu maintenant ».*")

                with gr.Tab("⌨️ Taper pour parler"):
                    gr.Markdown("En plein jeu, appuie sur le raccourci : une petite case s'ouvre par-dessus le jeu. "
                                "Tape ta phrase, **Entrée** : la voix choisie la dit dans Discord ou dans le jeu, et tu "
                                "reviens au jeu. **Échap** ferme, **↑** reprend une phrase précédente. "
                                "*Si ton jeu est en plein écran exclusif, passe-le en « fenêtré sans bordure » pour voir la case.*")
                    r_t = reglages()
                    with gr.Row():
                        taper_actif = gr.Checkbox(value=r_t.get("taper_actif", True), label="Activé")
                        taper_voix = gr.Dropdown(lister_profils(), value=_voix_taper() or None, label="Voix utilisée", scale=2)
                        taper_raccourci = gr.Textbox(value=r_t.get("taper_raccourci", "ctrl+alt+t"), label="Raccourci")
                        bouton_taper_ok = gr.Button("✔ Appliquer")
                    etat_taper = gr.Markdown(ui_etat_taper())

                with gr.Tab("⏺ Enregistrer"):
                    texte_capture = gr.Markdown(_texte_capture())
                    etat_capture = gr.Markdown(capture.etat())
                    with gr.Row():
                        bouton_cap_garder = gr.Button("💾 Garder les dernières secondes", variant="primary")
                        bouton_cap_libre = gr.Button("⏺ Démarrer / ⏹ Arrêter un enregistrement")
                    cherche_capture = gr.Textbox(show_label=False,
                                                 placeholder="🔍 Retrouver un extrait par ce qui a été dit (ex. « t'es mort »)")
                    with gr.Row():
                        liste_captures = gr.Dropdown(choix_captures(), label="Mes enregistrements (le plus récent en haut)",
                                                     value=None, scale=2)
                        ecoute_capture = gr.Audio(type="filepath", label="Écoute", scale=2)
                    texte_capture_lu = gr.Markdown()
                    with gr.Row():
                        bouton_cap_pad = gr.Button("➕ Ajouter à ma soundboard", size="sm")
                        bouton_cap_voix = gr.Button("🎤 Créer une voix avec", size="sm")
                        bouton_cap_vc = gr.Button("🎭 Changer la voix dedans", size="sm")
                        bouton_cap_suppr = gr.Button("🗑️ Supprimer", size="sm")
                    msg_capture = gr.Markdown()
                    nb_captures = gr.State(len(lister_captures()))
                    with gr.Accordion("Réglages de l'enregistrement", open=False) as acc_reglages_capture:
                        rc0 = reglages_capture()
                        with gr.Row():
                            cap_active = gr.Checkbox(value=rc0["capture_active"], label="Capture rapide active")
                            cap_pc = gr.Checkbox(value=rc0["capture_pc"], label="Le son du PC (tes potes, le jeu)")
                            cap_micro = gr.Checkbox(value=rc0["capture_micro"], label="Mon micro")
                        with gr.Row():
                            cap_secondes = gr.Slider(10, 120, value=rc0["capture_secondes"], step=5,
                                                     label="Secondes gardées en mémoire")
                            cap_garder = gr.Textbox(value=rc0["capture_garder"], label="Raccourci : garder")
                            cap_libre = gr.Textbox(value=rc0["capture_libre"], label="Raccourci : démarrer / arrêter")
                        bouton_cap_ok = gr.Button("✔ Appliquer")

                with gr.Tab("⚙️ Réglages"):
                    bouton_relancer = gr.Button("🔄 Relancer le son (si plus rien ne passe)", size="sm")
                    with gr.Accordion("📖 Discord et Call of Duty : la seule chose à régler", open=False):
                        gr.Markdown(
                            "Dans **Discord** (Paramètres → Voix et vidéo) et dans **Call of Duty** (Paramètres → Audio → "
                            "Chat vocal), choisis **CABLE Output** comme micro. C'est tout.\n\n"
                            "Encore plus simple : bouton « Réglages son de Windows » ci-dessous → onglet Enregistrement → "
                            "clic droit sur **CABLE Output** → « Définir en tant que périphérique par défaut ». "
                            "Tous les jeux l'utiliseront.\n\n"
                            "Dans Discord, mets la suppression de bruit sur **Aucune** ou **Standard**, sinon les sons sont "
                            "effacés. En jeu avec « Appuyer pour parler », garde la touche enfoncée pendant que Sosie parle.")

                    with gr.Accordion("🧭 Assistant audio et réglages (tout est détecté automatiquement)", open=False) as acc_audio:
                        gr.Markdown("**1.** Vérifie les 3 appareils ci-dessous.  **2.** « Tester mon micro ».  "
                                    "**3.** « Son de test » : la barre de **CABLE Output** doit bouger dans Discord ou le jeu.")
                        with gr.Row():
                            entree_micro = gr.Dropdown([], label="🎤 Ton micro")
                            sortie_ecoute = gr.Dropdown([], label="🎧 Ton casque")
                            sortie_micro = gr.Dropdown([], label="🔌 Micro virtuel (CABLE Input)")
                        with gr.Row():
                            actualiser = gr.Button("🔎 Détecter à nouveau")
                            bouton_test_micro = gr.Button("🎤 Tester mon micro")
                            bouton_bip = gr.Button("🔊 Son de test")
                            bouton_windows = gr.Button("⚙️ Réglages son de Windows")
                        etat_appareils = gr.Markdown()
                        with gr.Row():
                            usage_sb = gr.Dropdown(DESTINATIONS, value=usage_actuel(), label="Où tu diffuses tes sons")
                            arret = gr.Textbox(value=reglages().get("arret", "ctrl+alt+0"), label="Touche d'arrêt d'urgence")
                            vol_micro = gr.Slider(0, 2, value=reglages().get("volume_micro", 1.0), step=0.05, label="Volume de ta voix")
                            vol_ecoute = gr.Slider(0, 1.5, value=reglages().get("volume_ecoute", 0.6), step=0.05,
                                                   label="Volume dans ton casque")
                        latence = gr.Slider(120, 500, value=250, step=10,
                                            label="Voix en direct : délai (plus bas = plus réactif, plus haut = plus stable)")
                        demarrage_auto = gr.Checkbox(value=reglages().get("demarrage_auto", True),
                                                     label="Activer le son en jeu tout seul au lancement de Sosie")
                    with gr.Row():
                        raccourci_jeu = gr.Textbox(value=reglages().get("mode_jeu_raccourci", "ctrl+alt+j"), scale=2,
                                                   label="🎮 Raccourci du Mode jeu (marche même en plein jeu ; vide = aucun)")
                        bouton_raccourci_jeu = gr.Button("✔ Appliquer", scale=1)
                    msg_raccourci_jeu = gr.Markdown()


        # ============================================================ ❔ AIDE
        with gr.Tab("❔ Aide", id="aide"):
            gr.Markdown("### Ça ne marche pas ?\nClique ci-dessous, copie le rapport et envoie-le sur Discord.")
            bouton_rapport = gr.Button("📋 Préparer le rapport", variant="primary")
            rapport_diag = gr.Textbox(show_label=False, lines=12, buttons=["copy"])
            with gr.Accordion("⚡ Puissance de ton PC", open=False) as acc_puissance:
                gr.Markdown("Sosie s'adapte à ton PC pour ne jamais le faire ramer. **Puissant** : tout sur la carte "
                            "graphique, modèles gardés en mémoire, le plus rapide. **Équilibré** : un gros modèle à la fois, "
                            "Sosie passe après le jeu. **Léger** : moins d'essais par phrase et moins de processeur, "
                            "pour les petites machines.\n\n"
                            f"Détecté chez toi : **{NIVEAUX[moteur.niveau_detecte]}** ({moteur.explication_puissance}).")
                choix_puissance = gr.Radio(["Automatique"] + list(NIVEAUX.values()),
                                           value=NIVEAUX.get(reglages().get("puissance"), "Automatique"),
                                           label="Niveau")
                msg_puissance = gr.Markdown()
            with gr.Accordion("Matériel détecté", open=False) as acc_materiel:
                gr.JSON(diagnostic())
            with gr.Accordion("📜 Licences des modèles", open=False) as acc_licences:
                gr.Markdown(LICENCES)
            with gr.Accordion("🗒️ Journal des sons créés", open=False) as acc_journal:
                gr.Markdown("Sosie garde la trace de chaque son créé (voix, texte, date) pendant 90 jours, "
                            "pour pouvoir prouver d'où vient un son. Les lignes d'une voix supprimée sont effacées.")
                bouton_journal = gr.Button("Effacer tout le journal", variant="stop")
                msg_journal = gr.Markdown()

    # ============================================================ liaisons
    plus_un = lambda v: (v or 0) + 1

    app.load(ui_demarrage_auto, None, [sortie_micro, sortie_ecoute, entree_micro, etat_appareils, etat_sb, statut])
    app.load(lambda: gr.update(visible=direct_disponible()), None, bloc_direct)

    # Voix
    evt_analyse = bouton_analyser.click(ui_analyser, [fichiers, enregistrements_voix, isoler_voix, verifier, seuil_voix],
                                        [rapport, analyse_state, choisis] + apercus, show_progress="full",
                                        show_progress_on=[rapport])
    bouton_regrouper.click(ui_regrouper, [analyse_state, seuil_voix], [rapport, analyse_state, choisis] + apercus)
    bouton_creer.click(ui_creer, [nom, analyse_state, choisis, accord, usages, note],
                       [resultat_creation, profil, profil_vc, profil_applio, profil_suppr, profil_direct,
                        enregistrements_voix, fichiers, analyse_state, choisis, texte]).then(
        lambda: (gr.update(choices=lister_profils(), value=None), False), None, [nom, accord])
    nom.change(ui_nom_choisi, nom, [accord, usages, note])
    for b in (bouton_essai, bouton_essai_2):
        b.click(ui_voix_essai, None, [msg_essai, profil, profil_vc, profil_applio, profil_suppr, profil_direct,
                                      texte, bloc_essai])
    bouton_applio.click(ui_applio, profil_applio, msg_applio)
    profil_entr.focus(lambda: gr.update(choices=lister_profils()), None, profil_entr)
    profil_entr.change(ui_etat_entrainement, profil_entr, etat_entr)
    evt_entr = bouton_entr.click(ui_entrainer, [profil_entr, qualite_entr], [rapport_entr, etat_entr],
                                 show_progress="full", show_progress_on=[rapport_entr])
    bouton_suppr.click(ui_supprimer_voix, [profil_suppr, confirme_suppr],
                       [msg_suppr, profil, profil_vc, profil_applio, profil_suppr, profil_direct, confirme_suppr,
                        pads_tab, pad_choix]).then(plus_un, pads_version, pads_version)

    # Faire parler
    sorties_gen = [message_gen, bilan, audio1, audio2, tableau, choix, etat]
    bouton_gen.click(ui_generer, [profil, texte, ton, debit, nb, effet], sorties_gen)
    bouton_autre.click(ui_generer, [profil, texte, ton, debit, nb, effet], sorties_gen)
    choix.change(ui_ecouter, [choix, etat], ecoute)
    bouton_garder.click(ui_garder, [choix, etat], [message_garder, pads_tab]).then(
        lambda: gr.update(choices=choix_pads()), None, pad_choix).then(plus_un, pads_version, pads_version)
    bouton_direct.click(ui_direct, [profil, texte, ton, debit, effet], etat_direct).then(
        lambda m: m.splitlines()[-1] if m else "", etat_direct, message_gen)
    bouton_lot.click(ui_lot, [profil, lot, ton, debit, nb], [rapport_lot, pads_tab]).then(
        lambda: gr.update(choices=choix_pads()), None, pad_choix).then(plus_un, pads_version, pads_version)

    # Changer une voix
    evt_vc = bouton_vc.click(ui_changer, [fichier_vc, enregistrements_vc, profil_vc, garder_fond, effet_vc],
                             [bilan_vc, audio_vc, video_vc, resultat_vc])

    def _annuler():
        ANNULATION.set()       # le calcul en cours (isolation comprise) s'arrête dans la seconde
        log.info("annulation demandée")
        return "⏹ Annulé. Tu peux relancer quand tu veux."

    bouton_annuler_vc.click(_annuler, None, bilan_vc, cancels=[evt_vc])
    bouton_annuler_entr.click(_annuler, None, rapport_entr, cancels=[evt_entr])
    bouton_vc_garder.click(ui_changer_garder, [resultat_vc, profil_vc, nom_vc], [msg_vc, pads_tab]).then(
        lambda: gr.update(choices=choix_pads()), None, pad_choix).then(plus_un, pads_version, pads_version)

    # En jeu
    def demarrer_sb(m, e, i, a, vm, ve):
        sauver_reglages({**reglages(), "arret": a, "volume_micro": vm, "volume_ecoute": ve})
        return sb.demarrer(m, e, i), _statut_html()

    bouton_on.click(demarrer_sb, [sortie_micro, sortie_ecoute, entree_micro, arret, vol_micro, vol_ecoute],
                    [etat_sb, statut])
    bouton_off.click(lambda: (sb.arreter(), _statut_html()), None, [etat_sb, statut])
    bouton_stop.click(lambda: sb.tout_couper(), None, etat_sb)
    bouton_relancer.click(lambda: (sb.relancer(), _statut_html()), None, [etat_sb, statut])
    profil_direct.change(ui_profil_direct, profil_direct, info_direct)
    bouton_vd_on.click(ui_voix_direct, [profil_direct, entree_micro, sortie_micro, sortie_ecoute, latence,
                                        mode_ptt, touche_ptt, antibruit],
                       etat_vd).then(_statut_html, None, statut)
    bouton_vd_off.click(ui_voix_direct_stop, None, etat_vd).then(_statut_html, None, statut)
    profil_direct.change(ui_reglage_fin_charger, profil_direct, [hauteur_fin, fidelite_fin, msg_fin])
    hauteur_fin.release(ui_reglage_fin, [profil_direct, hauteur_fin, fidelite_fin], msg_fin)
    fidelite_fin.release(ui_reglage_fin, [profil_direct, hauteur_fin, fidelite_fin], msg_fin)
    bouton_fin_auto.click(ui_reglage_fin_auto, profil_direct, [hauteur_fin, fidelite_fin, msg_fin])
    bouton_essai_rendu.click(lambda: "🎙️ Parle maintenant, 6 secondes…", None, msg_fin).then(
        ui_essai_rendu, [profil_direct, entree_micro, hauteur_fin, fidelite_fin], [essai_brut, essai_rendu, msg_fin])
    ecoute_direct.change(ui_ecoute_direct, [ecoute_direct, volume_ecoute_direct], msg_ecoute_direct)
    reactivite.change(ui_reactivite, reactivite, msg_ecoute_direct)
    volume_ecoute_direct.release(ui_ecoute_direct, [ecoute_direct, volume_ecoute_direct], msg_ecoute_direct)
    surveillance.tick(ui_tick, nb_captures, [etat_vd, statut, etat_taper, etat_capture, liste_captures,
                                             nb_captures, ecoute_capture, msg_mode_jeu, bouton_mode_jeu],
                      show_progress="hidden")

    # ------------------------------------------------ 🎮 Mode jeu
    bouton_mode_jeu.click(ui_mode_jeu, None, [msg_mode_jeu, bouton_mode_jeu, statut])
    bouton_raccourci_jeu.click(ui_raccourci_mode_jeu, raccourci_jeu, msg_raccourci_jeu)
    app.load(lambda: (_apparence_mode_jeu()[0], _mode_jeu["message"]), None, [bouton_mode_jeu, msg_mode_jeu])

    # ------------------------------------------------ 🎧 voix d'un pote depuis Discord
    evt_discord = bouton_discord.click(ui_discord_ecouter, [enregistrements_voix, duree_discord],
                                       [enregistrements_voix, rapport, analyse_state, choisis] + apercus,
                                       show_progress_on=[rapport])
    bouton_annuler_analyse.click(_annuler, None, rapport, cancels=[evt_analyse, evt_discord])

    # ------------------------------------------------ 🚀 assistant du premier lancement
    vue_assistant = [etape_assistant, titre_assistant, assistant_1, assistant_2, html_discord,
                     bouton_assistant_retour, bouton_assistant_suivant, html_cable, bloc_assistant]
    bouton_assistant_suivant.click(ui_assistant_suivant, etape_assistant, vue_assistant + [statut])
    bouton_assistant_retour.click(ui_assistant_retour, etape_assistant, vue_assistant + [statut])
    bouton_assistant_passer.click(ui_assistant_fin, None, vue_assistant + [statut])
    bouton_assistant_pote.click(ui_assistant_discord, None, vue_assistant + [onglets])

    def _verifier_cable():
        _cache_sorties["quand"] = 0.0      # relit la liste de Windows tout de suite
        return html_etape_cable()

    bouton_assistant_cable.click(_verifier_cable, None, html_cable)
    bouton_assistant_essai.click(ui_voix_essai, None, [msg_assistant_essai, profil, profil_vc, profil_applio, profil_suppr,
                                                       profil_direct, texte, bloc_essai])
    # (pas de mise à jour du cadre au chargement : voir la remarque Gradio 6 plus haut)

    # ------------------------------------------------ 👁️ mode simple / expert
    reserves_expert = [acc_enreg_voix, acc_options_voix, bouton_essai_2, acc_options_parler, acc_options_vc,
                       acc_reglages_capture, acc_audio, acc_puissance, acc_materiel, acc_licences, acc_journal]
    mode_affichage.change(lambda c: ui_mode_affichage(c, len(reserves_expert)), mode_affichage, reserves_expert)
    app.load(lambda: [gr.update(visible=mode_expert())] * len(reserves_expert), None, reserves_expert)
    taper_voix.focus(lambda v: gr.update(choices=lister_profils(), value=v), taper_voix, taper_voix)
    bouton_taper_ok.click(ui_appliquer_taper, [taper_actif, taper_voix, taper_raccourci], etat_taper)
    bouton_cap_garder.click(ui_capture_garder, None, [msg_capture, liste_captures, ecoute_capture])
    bouton_cap_libre.click(ui_capture_libre, None, [msg_capture, liste_captures, ecoute_capture])
    liste_captures.change(lambda f: f, liste_captures, ecoute_capture).then(
        ui_texte_capture, liste_captures, texte_capture_lu)
    cherche_capture.submit(ui_chercher_captures, cherche_capture, [liste_captures, msg_capture])
    cherche_capture.change(ui_chercher_captures, cherche_capture, [liste_captures, msg_capture])
    bouton_cap_pad.click(ui_capture_pad, liste_captures, [msg_capture, pads_tab, pad_choix]).then(
        plus_un, pads_version, pads_version)
    bouton_cap_voix.click(ui_capture_vers, [liste_captures, enregistrements_voix], [msg_capture, enregistrements_voix])
    bouton_cap_vc.click(ui_capture_vers, [liste_captures, enregistrements_vc], [msg_capture, enregistrements_vc])
    bouton_cap_suppr.click(ui_capture_suppr, liste_captures, [msg_capture, liste_captures, ecoute_capture])
    bouton_cap_ok.click(ui_appliquer_capture, [cap_active, cap_pc, cap_micro, cap_secondes, cap_garder, cap_libre],
                        [etat_capture, texte_capture])

    pad_choix.change(ui_selection, pad_choix, [pad_nom, pad_raccourci, pad_volume, pad_apercu, pad_page])
    bouton_pad_ok.click(ui_enregistrer_pad, [pad_choix, pad_nom, pad_raccourci, pad_volume, pad_page],
                        [msg_pad, pads_tab, pad_choix]).then(plus_un, pads_version, pads_version).then(
        lambda v: gr.update(choices=[TOUTES] + pages_existantes(), value=v if v in [TOUTES] + pages_existantes() else TOUTES),
        page_sel, page_sel)
    bouton_pad_del.click(ui_supprimer_pad, pad_choix, [msg_pad, pads_tab, pad_choix]).then(
        plus_un, pads_version, pads_version)
    importer.upload(ui_importer, importer, [pads_tab, pad_choix]).then(plus_un, pads_version, pads_version)
    bouton_tel.click(ui_telecommande, None, [msg_tel, qr])
    bouton_code.click(ui_nouveau_code, None, [msg_tel, qr])

    # Réglages
    actualiser.click(lambda: ui_peripheriques(forcer_auto=True), None,
                     [sortie_micro, sortie_ecoute, entree_micro, etat_appareils])
    bouton_test_micro.click(lambda m, pr: ui_tester_micro(m, pr)[0], [entree_micro, profil_direct], etat_appareils)
    bouton_windows.click(ui_reglages_windows, None, etat_appareils)
    bouton_bip.click(ui_son_test, None, etat_appareils)

    def enregistrer_reglages(u, vm, ve, auto, m, e, i):
        sauver_reglages({**reglages(), "usage_sons": u, "volume_micro": vm, "volume_ecoute": ve,
                         "demarrage_auto": bool(auto), "sortie_micro": m, "sortie_ecoute": e, "entree_micro": i})
        sb.r = reglages()

    for composant in (usage_sb, demarrage_auto, sortie_micro, sortie_ecoute, entree_micro):
        composant.change(enregistrer_reglages,
                         [usage_sb, vol_micro, vol_ecoute, demarrage_auto, sortie_micro, sortie_ecoute, entree_micro], None)
    for curseur in (vol_micro, vol_ecoute):
        curseur.release(enregistrer_reglages,
                        [usage_sb, vol_micro, vol_ecoute, demarrage_auto, sortie_micro, sortie_ecoute, entree_micro], None)

    choix_puissance.change(ui_puissance, choix_puissance, [msg_puissance, nb])
    bouton_rapport.click(lambda: rapport_diagnostic(diagnostic()), None, rapport_diag)

    def effacer_journal():
        from .journal import purger_journal
        return f"Journal effacé ({purger_journal(voix=None, jours=None)} ligne(s))."

    bouton_journal.click(effacer_journal, None, msg_journal)
    bouton_micro_on.click(lambda: ui_micro_mixe(True), None, [etat_micro, statut, bouton_micro_on, bouton_micro_off])
    bouton_micro_off.click(lambda: ui_micro_mixe(False), None, [etat_micro, statut, bouton_micro_on, bouton_micro_off])


# Opérations longues : barre d'avancement complète sur leur zone de résultat. Toutes les autres
# (boutons, listes, réglages) : petit indicateur discret, sans voile qui clignote sur la page à chaque clic.
OPERATIONS_LONGUES = {"ui_analyser", "ui_generer", "ui_changer", "ui_discord_ecouter", "ui_entrainer", "ui_voix_essai",
                      "ui_lot", "ui_direct", "ui_regrouper", "ui_creer", "ui_essai_rendu", "ui_importer"}


def regler_fluidite():
    for bf in app.fns.values():
        nom = getattr(bf.fn, "__name__", "")
        if nom == "ui_tick":
            continue
        if nom not in OPERATIONS_LONGUES and bf.show_progress == "full":
            bf.show_progress = "minimal"
    app.config = app.get_config_file()


regler_fluidite()


def main():
    DOSSIER_PADS.mkdir(exist_ok=True)
    # Lancé par Sosie.exe : port choisi par le logiciel, pas de navigateur (la page s'affiche dans sa fenêtre)
    port = os.environ.get("SOSIE_PORT")
    integre = bool(port)
    if os.environ.get("SOSIE_CONTROLE") == "1":
        # icône à côté de l'horloge : Sosie.exe envoie des commandes et lit l'état
        from . import controle
        controle.demarrer(_actions_icone(), etat_pour_icone)
        # le son et les raccourcis démarrent sans attendre la page (Sosie lancé caché avec Windows)
        threading.Thread(target=demarrer_tout_seul, daemon=True, name="demarrage").start()
        threading.Thread(target=_surveiller_pour_icone, daemon=True, name="etat-icone").start()
    app.queue().launch(server_name="127.0.0.1", server_port=int(port) if port else None, inbrowser=not integre,
                       theme=THEME, css=CSS, footer_links=[],
                       allowed_paths=[str(DOSSIER_PADS), str(DOSSIER_CAPTURES), tempfile.gettempdir()])


if __name__ == "__main__":
    main()
