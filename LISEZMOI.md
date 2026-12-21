# Sosie : version de test

Donne-lui une voix une fois. Ensuite, elle dit tout ce que tu écris, change la voix de n'importe quelle vidéo, et joue le tout dans Discord, OBS ou en jeu.

## Installation (une seule fois)

1. Mets à jour le pilote de ta carte graphique :
   - **NVIDIA** : le dernier pilote Game Ready ou Studio.
   - **AMD** : le pilote **26.2.2 ou plus récent** (Radeon RX 7000 / RX 9000 récentes).
2. Double-clique sur **`Sosie-Setup.exe`** : quelques secondes, sans droits administrateur. Sosie s'installe dans ton dossier utilisateur, avec un raccourci sur le bureau.
3. Lance **Sosie** depuis le raccourci. Au premier lancement, il prépare tout seul son moteur de voix, avec une barre de progression : **20 à 45 minutes et environ 18 Go, une seule fois**. Il détecte ta carte (NVIDIA, AMD ou aucune) ; si elle ne répond pas, il passe en mode processeur (ça marche, mais plus lentement, et sans la voix en direct). Si c'est coupé, relance Sosie : il reprend là où il s'était arrêté.
4. Pour la soundboard et la voix en direct, installe **VB-Cable** (gratuit, vb-audio.com/Cable).

Ensuite, Sosie s'ouvre en quelques secondes, dans sa propre fenêtre : pas de fenêtre noire ni de navigateur. Pour garder la soundboard et la voix en direct pendant que tu joues, **réduis** la fenêtre au lieu de la fermer.

En cas de souci : le bouton **« Réparer l'installation »** en haut de la fenêtre revérifie tout et ne retélécharge que ce qui manque, et **« Journal »** ouvre les fichiers à m'envoyer (installation.log, moteur.log).

Pour les curieux : le moteur se trouve dans `%LOCALAPPDATA%\Programs\Sosie\moteur`, et `installer.bat` / `lancer.bat` y marchent encore à la main.

## Pour essayer tout de suite

- **Voix d'essai** : onglet 🎤 Voix → « 🧪 Ajouter les voix d'essai ». Trois voix prêtes en 1 à 2 minutes (naturelle, grave, aiguë) pour tester Faire parler, la soundboard et la voix en direct sans enregistrer personne. C'est la voix de démonstration fournie avec Chatterbox (licence MIT).
- **Enregistrer quand tu veux** (onglet 🎮 En jeu) : Sosie garde en mémoire les 30 dernières secondes de ce que tu entends (Discord, jeu…) et de ton micro. N'importe où, même en plein Discord : **ctrl+alt+r** garde ces 30 secondes, **ctrl+alt+e** démarre puis arrête un enregistrement (30 min max). Un bip confirme. Ensuite, un clic pour l'ajouter à ta soundboard, créer une voix avec, ou changer la voix dedans. Rien n'est écrit sur le disque tant que tu n'appuies pas. Préviens tes potes quand tu les enregistres.

## Nouveautés 1.2

- **⌨️ Taper pour parler** (onglet 🎮 En jeu) : en plein jeu, **ctrl+alt+t** ouvre une petite case par-dessus le jeu. Tu tapes, **Entrée** : la voix choisie le dit dans Discord ou le jeu, et tu reviens au jeu. **Échap** ferme, **↑** reprend une phrase précédente. Jeu en plein écran exclusif : passe-le en « fenêtré sans bordure ».
- **Push-to-talk** (voix en direct) : « Seulement quand je maintiens une touche » → ta voix n'est transformée que pendant que tu maintiens la touche (ex. **souris4**, **v**, **f8**). Le reste du temps, tes potes entendent ta vraie voix, et la carte graphique se repose pour le jeu.
- **Antibruit du micro** (voix en direct) : retire le ventilo, le souffle, le clavier lointain avant la transformation. Doux par défaut ; Fort pour une pièce bruyante.
- **Soundboard en pages** : range tes sons (Rires, Clashs, Mèmes…) dans « ✏️ Modifier mes sons » → Page ; un volume par son.
- **Replays cherchables** : ce qui est dit dans tes enregistrements est mis par écrit tout seul ; tape un mot pour retrouver l'extrait.
- **Enregistrements jamais perdus** : Sosie fermé ou PC éteint pendant un ctrl+alt+e ? L'enregistrement est récupéré au prochain lancement (♻️ Récupéré).
- **Installation plus rapide** (téléchargements en parallèle) et **mise à jour en un clic** quand une nouvelle version est publiée (bouton en haut de la fenêtre).

## Nouveautés 1.2.1

- **Isolation de la voix sur la carte graphique** (AMD ou NVIDIA, via DirectML) : 5 à 10 fois plus rapide. Si la carte refuse, Sosie bascule tout seul sur le processeur.
- **Pourcentage et temps restant** pendant l'analyse des voix et le changement de voix.
- **Sosie s'adapte à ton PC** (❔ Aide → ⚡ Puissance de ton PC) : *Puissant* (tout sur la carte, le plus rapide), *Équilibré* (un gros modèle à la fois, Sosie passe après le jeu), *Léger* (moins d'essais, moins de processeur). Détecté automatiquement ; tu peux le forcer.
- La voix en direct garde la priorité : pas de coupures quand le jeu charge le PC.
- Correctif : « Générer » plantait (erreur metadata_errors).
- **Onglet 🎮 En jeu rangé en sous-onglets** : Soundboard, Voix en direct, Taper pour parler, Enregistrer, Réglages. En haut, une seule rangée : son en jeu, ton micro, couper les sons.
- **Plus fluide** : l'interface ne se redessine que si quelque chose change ; les modèles se chargent en arrière-plan au démarrage, le premier « Générer » est immédiat.

## Nouveautés 1.3 : encore plus simple

- **🎮 Mode jeu** (gros bouton en haut, ou **ctrl+alt+j** même en plein jeu) : un geste et tout est prêt. Son en jeu, ta voix qui passe, ta dernière voix en direct, les replays et « taper pour parler ». Rappuie pour l'arrêter : les sons se coupent, ta vraie voix continue de passer.
- **Sosie à côté de l'horloge** : la croix de la fenêtre ne ferme plus Sosie, elle le range à côté de l'horloge. La soundboard et ta voix continuent pendant que tu joues. Clic droit sur l'icône : Mode jeu, voix en direct (choisir une voix ou revenir à ta vraie voix), couper les sons, **démarrer avec Windows**, quitter.
- **🎧 La voix d'un pote sur Discord en un bouton** (onglet 🎤 Voix) : pendant un appel, avec son accord, Sosie écoute une minute pendant qu'il parle, puis analyse tout seul. Il ne reste qu'à choisir sa voix, son prénom et son accord.
- **Assistant du premier lancement** : 3 écrans (le micro virtuel VB-Cable, ta première voix, le réglage de Discord avec un schéma).
- **Mode 😊 Simple / 🛠️ Expert** (en haut à droite) : en simple, seulement l'essentiel ; en expert, tous les réglages (latence, seuils, périphériques, puissance…).

## Nouveautés 1.4.3 : la voix en direct se lance bien plus vite

- **Relance instantanée** : « Arrêter » (ou couper le Mode jeu) coupe le son mais garde la voix prête pendant 15 minutes. La réactiver prend moins d'une seconde au lieu de 10 à 20 secondes (sur un PC puissant ; ailleurs, la mémoire de la carte est rendue tout de suite).
- **Calibrage mémorisé** : le réglage trouvé pour ta carte est gardé. Les démarrages suivants le vérifient en un instant au lieu de tout retester.
- Changer de voix, d'appareils ou de réactivité relance proprement le moteur (jamais une voix périmée).

## Nouveautés 1.4.2 : voix en direct plus réactive

- **Réglage « Réactivité »** (🎮 En jeu → Voix en direct) : ⚡ Réactive (≈ 0,3 à 0,4 s de délai), ⚖️ Équilibrée (par défaut) ou 🎯 Fidèle (timbre le plus fin, plus de décalage). Sosie choisit ensuite le meilleur réglage que ta carte tient sans coupure.
- **Le délai ne grimpe plus au fil de la partie** : après un à-coup du PC, la voix rattrapait son retard… jamais. Maintenant, un retard qui s'installe est rattrapé automatiquement.
- Flux audio en faible latence du pilote (30 à 80 ms de moins), avec repli automatique si le périphérique refuse.
- La voix **entraînée** en mode ⚡ Réactive descend à des blocs de 0,08 à 0,1 s : le plus réactif de tous.
- Correctif : arrêter la voix en direct pendant son démarrage ne provoque plus d'erreur.

## Nouveautés 1.4.1 : plus fluide, plus solide

- **Interface bien plus légère** : le fond n'est plus animé et les panneaux ne sont plus floutés en temps réel (la carte graphique redessinait toute la page en permanence, ce qui ralentissait aussi le jeu). Même look, beaucoup moins de calcul.
- **Plus de voile qui clignote à chaque clic** : seules les opérations longues (analyse, phrases, changement de voix, entraînement…) affichent la grande barre ; les autres boutons répondent avec un petit indicateur discret.
- **Fenêtre cachée près de l'horloge = page en veille** : toute la puissance va au jeu ; la soundboard, la voix et les raccourcis continuent.
- **Son plus robuste** : si ton casque ou ton micro refuse de s'ouvrir (débranché, occupé par une autre appli), la soundboard et la voix en direct marchent quand même, avec un message clair. Un périphérique qui refuse en WASAPI est réessayé autrement (MME, DirectSound), et en latence normale si la faible latence est refusée.
- Mode 🛠️ Expert en une simple case. Correctifs de cas limites (texte vide, etc.) trouvés par un audit automatique de toutes les fonctions de l'interface.

## Nouveautés 1.4 : la voix en direct vraiment réaliste

- **🎓 Entraîner une voix** (onglet 🎤 Voix) : Sosie apprend vraiment la voix de ton pote à partir de tous ses passages, au lieu de la copier à la volée. Il faut **au moins 3 minutes de son, 10 ou plus pour un rendu bluffant**. Compte 30 min à 1 h sur une bonne carte graphique ; bouton ⏹ Annuler disponible.
- Une fois entraînée, **la voix en direct l'utilise automatiquement** : timbre bien plus fidèle, plus naturel, et souvent moins de décalage. « Faire parler » passe aussi le résultat par la voix entraînée.
- **Réglage fin en direct** (🎮 En jeu → Voix en direct) : hauteur et fidélité du timbre, changées pendant que tu parles, sans couper. Bouton « 🎙️ Essayer » : tu parles 6 secondes et tu entends le rendu, sans passer par Discord.
- **Écoute Discord de 1, 3 ou 5 minutes** : pour réunir vite les 10 minutes conseillées (crée la voix avec le même prénom à chaque fois, les passages s'ajoutent).
- **Phrases plus rapides** : l'empreinte de la voix est gardée en mémoire, et Sosie s'arrête dès qu'une prise est excellente (le nombre de prises devient un maximum). Pauses plus naturelles entre les phrases.

## Nouveautés 1.3.7

- **Fini la voix en direct saturée** : le modèle sortait parfois trop fort, et Windows écrêtait le son. Sosie règle maintenant le volume de la voix transformée tout seul (niveau régulier, aucune crête au-delà du maximum, transitions douces).
- Si c'est ton micro qui arrive déjà saturé (gain trop fort, par exemple sur la GoXLR), Sosie te prévient sous « Voix en direct » : il faut alors baisser le gain à la source.

## Nouveautés 1.3.6

- **Voix en direct plus ressemblante** : Sosie lui donne maintenant jusqu'à 15 s des meilleurs passages de la voix (silences retirés, volume égalisé), au lieu de 5 s d'un seul passage. Sur une carte puissante, c'est l'extrait de 15 s qui est gardé ; sinon il est raccourci tout seul pour éviter les coupures.
- Pour une voix encore plus fidèle : donne-lui plus de son. Refais une analyse avec d'autres enregistrements et crée la voix **avec le même prénom** : les nouveaux passages s'ajoutent aux anciens.

## Nouveautés 1.3.5

- **Bouton ⏹ Annuler** à côté de « Analyser » et de « Changer la voix » : arrête tout de suite le calcul en cours (isolation comprise). Avant, une analyse bloquée faisait attendre la suivante.
- Sur un PC puissant, la vérification des passages utilise 3/4 du processeur au lieu de la moitié : plus rapide.
- Le journal note la durée de chaque étape de l'analyse, pour repérer ce qui est lent.

## Nouveautés 1.3.4

- L'isolation figée est détectée plus vite (environ 2 min 30 au lieu de 4 à 5 min), aussi sur le processeur. Si elle se fige partout, l'analyse continue sans elle au lieu d'attendre 30 min, et les analyses suivantes sautent directement cette étape (jusqu'à la prochaine version de Sosie, qui réessaie).
- En cas de blocage, le journal indique l'endroit exact où l'isolation s'est figée : envoie le rapport d'erreur.

## Nouveautés 1.3.3

- **Correctif : l'analyse restait bloquée 30 minutes** sur certaines cartes graphiques (isolation de la voix figée dans le pilote). Sosie surveille maintenant l'avancement : si la carte ne répond plus, il recommence tout seul sur le processeur et s'en souvient pour les fois suivantes (fichier moteur\isolation_processeur.txt : supprime-le pour réessayer la carte, par exemple après une mise à jour du pilote).

## Nouveautés 1.3.2

- **Barre d'avancement claire** pour l'analyse d'une voix, d'une vidéo, le changement de voix et les voix d'essai : grande barre, pourcentage fait, **pourcentage restant** et **heure de fin estimée** pour toute l'opération (« reste 47 % · fini dans environ 3 min (vers 17 h 42) »). La barre ne recule jamais.

## Nouveautés 1.3.1

- **🎧 M'entendre dans le casque** (🎮 En jeu → Voix en direct) : décoche pour ne plus entendre ta voix transformée en retour (l'écho d'environ 0,3 s). Le volume du retour se règle pendant que tu parles. Tes potes n'entendent jamais d'écho, quel que soit ce réglage.

## Les 4 onglets

1. **Ajouter une voix** : dépose des vidéos ou des audios (une partie de Call of Duty, des vocaux Discord…), ou enregistre directement le son du PC ou un micro. Clique sur Analyser : Sosie isole la voix, écarte les cris et le bruit, puis sépare les personnes. Écoute les aperçus, coche ton ami, confirme son accord, et c'est terminé. Tu peux compléter une voix plus tard avec d'autres fichiers.
2. **Faire parler** : écris n'importe quoi. Sosie génère plusieurs prises, les réécoute, élimine celles qui sont ratées et garde la meilleure. Les textes longs sont découpés en phrases puis réassemblés. Tu peux aussi écrire une phrase par ligne pour en générer plusieurs d'un coup.
3. **Changer une voix** : donne une vidéo ou un audio de n'importe qui, et Sosie y met la voix choisie (un homme, une femme, peu importe). Le timing et le fond sonore sont conservés. Si c'est une vidéo, tu récupères la vidéo modifiée.
   **Parler en direct** (onglet 2) : écris une phrase, elle part dans le micro virtuel dès qu'elle est prête, phrase par phrase pour les textes longs.
4. **Micro, Discord et jeux** :
   - **Détection automatique** de ton micro, de ton casque et de VB-Cable, un bouton « Tester mon micro », et un guide pour régler Discord et Call of Duty.
   - **Parle en direct avec sa voix** : tu parles normalement, tes potes entendent la voix de ton ami ou de ton amie, sans effet robot. **30 secondes à 1 minute de sa voix suffisent, sans aucun entraînement** (moteur Seed-VC, installé tout seul). Au premier lancement, Sosie mesure ta carte graphique et choisit la meilleure qualité possible sans coupures (environ 0,6 à 1 s de délai). Il faut une carte graphique NVIDIA ou AMD.
   - **Soundboard** : raccourcis clavier qui marchent même en jeu, ton vrai micro mélangé aux sons, arrêt d'urgence (ctrl+alt+0 par défaut), import de tes propres sons, et une télécommande sur ton téléphone (QR code).

## Ta voix et tes potes

- Au lancement, Sosie active **les sons** tout seul. **Ta voix** ne passe par Sosie que si tu cliques une fois sur « 🎤 Faire passer ma voix » (onglet 🎮 En jeu). Le voyant suit le son réel : ⚪ ton micro ne passe pas · 🔴 ta voix est vraiment transmise · 🟠 autorisée mais rien ne passe (micro coupé, son en jeu arrêté).
- Si le son s'arrête (casque débranché…), Sosie tente une relance automatique, sinon clique sur « 🔄 Relancer le son ».
- Créer et écouter une phrase chez toi est toujours permis. Pour **diffuser** (Discord, stream), la personne doit avoir autorisé cet usage.
- Le filigrane invisible aide à prouver qu'un son vient de Sosie, mais la compression (MP3, vidéos) peut l'affaiblir : ce n'est pas une preuve absolue.

## Bon à savoir

- Au tout premier lancement, l'antivirus peut analyser les modèles (plusieurs Go) : Sosie peut mettre une minute de plus à démarrer.
- Une très longue vidéo est plus fiable découpée en morceaux de 10 à 20 minutes.

## Si quelque chose ne marche pas

Onglet **Diagnostic** → « Préparer le rapport de diagnostic » → bouton copier → colle-le sur Discord. Le détail des erreurs est aussi dans `journaux/sosie.log`, et `journaux/generations.jsonl` garde la trace de chaque son créé (voix, texte, date, usage).

## Le meilleur réalisme

- **10 minutes ou plus** de la voix, avec des tons variés. Le bot Discord **Craig** enregistre chaque personne sur une piste séparée : c'est la source idéale.
- Ensuite, onglet 1 → « Réalisme maximal » : prépare le dossier, entraîne un modèle dans **Applio**, puis renseigne-le dans `config.json` (voir `config.exemple.json`).

## Ce qui n'est pas encore vérifié

- Toute la logique a été testée avec de faux modèles (analyse, isolation, regroupement des voix, références, assemblage, changement de voix d'une vidéo, soundboard, télécommande). **Les vrais modèles n'ont encore tourné sur aucune carte graphique** : c'est le but de ce test.
- La soundboard (VB-Cable, raccourcis) et l'enregistrement du son du PC n'ont pas pu être testés ici, faute de carte son.
- Si un jeu est lancé en administrateur, les raccourcis n'y marcheront que si Sosie est lancé lui aussi en administrateur.
