# Plan de test Sosie 1.0 (logiciel Windows) — sur un vrai PC Windows 11

Note chaque étape : ✅ marche, ❌ ne marche pas (+ capture), ⏱ temps mesuré.
En cas de problème : onglet ❔ Aide → « Préparer le rapport » → copie-le avec ta réponse.

## A. Installation (PC « propre » si possible)
1. Double-clic sur Sosie-Setup.exe, puis lance Sosie. ⏱ durée de la préparation : ___  Carte détectée (en haut de la fenêtre) : ___
2. La barre de progression et les 7 étapes avancent-elles ? « Voir les détails » montre-t-il ce qui se passe ? ___
3. Ferme et relance Sosie : il s'ouvre directement, en quelques secondes ? ___
4. Coupe internet pendant l'étape 3 : message clair et bouton Réessayer qui reprend ? ___

## B. Lancement et audio
5. L'interface s'affiche dans la fenêtre de Sosie, sans navigateur ? Les 3 appareils détectés sont-ils les bons ? ___
6. « Son de test » : bip dans le casque ? Barre de CABLE Output qui bouge dans Discord ? ___
7. Voyant : ⚪ au départ ; 🔴 après « Faire passer ma voix » en parlant ; 🟠 si tu débranches le micro ? ___
8. Débranche le casque pendant un son : relance auto ou bouton « Relancer le son » qui répare ? ___

## C. Voix (avec l'accord du pote)
9. Analyse d'une vraie partie de Call of Duty (5-10 min) : ⏱ ___  Les voix sont-elles bien séparées ? ___
10. Faire parler : ⏱ par phrase ___  Ressemblance (1 à 10) : ___  Bons mots prononcés ? ___
11. Dire en jeu maintenant : tes potes entendent-ils la phrase sur Discord ? Et dans le chat vocal du jeu ? ___
12. « Couper les sons » pendant un texte long : tout s'arrête, rien ne repart ? ___
13. Changer une voix sur une vidéo : synchro avec l'image ? fond sonore gardé ? ___

## D. Voix en direct (30 s à 1 min de sa voix, carte NVIDIA ou AMD)
14. Délai entendu par tes potes (secondes) : ___  Coupures sur 30 min : ___
15. Gestionnaire des tâches : % carte graphique ___  mémoire carte ___  processeur ___
16. Ta vraie voix passe-t-elle en même temps (double voix, écho) ? ___

## D bis. Nouveautés
14b. Voix d'essai : 🧪 Ajouter les voix d'essai → ⏱ ___  Les 3 voix parlent-elles français correctement ? ___
14c. En plein Discord, ctrl+alt+r : bip entendu ? Le replay apparaît-il dans « Mes enregistrements » ? On entend tes potes ET ta voix ? ___
14d. ctrl+alt+e, parle 1 min, ctrl+alt+e : deux bips puis un bip ? Fichier complet ? ___
14e. « Ajouter à ma soundboard » sur un replay : le son se joue dans Discord ? ___

## D ter. Nouveautés 1.2
14f. En jeu (fenêtré sans bordure), ctrl+alt+t : la case apparaît par-dessus ? Entrée : la phrase est dite dans Discord et tu reviens au jeu sans clic ? ___
14g. Push-to-talk sur souris4 : vraie voix sans la touche, voix transformée en la maintenant, sans clic à la bascule ? ___
14h. Antibruit Doux puis Fort avec le ventilo à fond : bruit réduit, voix toujours naturelle (pas métallique) ? ___
14i. Ranger 3 sons dans une page « Rires » : la page apparaît et filtre bien ? ___
14j. Un replay où quelqu'un dit un mot précis : on le retrouve en tapant ce mot ? ___
14k. ctrl+alt+e, parle 20 s, ferme Sosie sans arrêter : au relancement, l'enregistrement « ♻️ Récupéré » est là ? ___

## D quater. Nouveautés 1.3
14l. 🎮 Mode jeu en haut : son en jeu, micro, dernière voix en direct, replays et taper pour parler s'allument d'un coup ? Rappuyer : sons coupés et vraie voix toujours transmise ? ___
14m. En plein jeu, ctrl+alt+j allume puis éteint le Mode jeu sans quitter le jeu ? ___
14n. La croix range Sosie à côté de l'horloge (bulle la première fois), la soundboard marche toujours ? Clic droit : Mode jeu, voix en direct, couper, quitter fonctionnent ? ___
14o. « Démarrer avec Windows » coché, redémarre le PC : Sosie est à côté de l'horloge sans fenêtre, ctrl+alt+j marche, la fenêtre s'ouvre d'un clic ? ___
14p. En appel Discord, « 🎧 Écouter Discord 1 minute » : le compte à rebours s'affiche, puis l'analyse démarre seule et propose la voix du pote ? ___
14q. Premier lancement (supprime « assistant_fini » dans reglages.json) : les 3 écrans s'enchaînent, « Retour » et « Passer » marchent, le schéma Discord s'affiche ? ___
14r. Mode Simple : options avancées cachées ; Expert : elles reviennent, et le choix est gardé au prochain lancement ? ___

14s. Voix en direct, « M'entendre dans le casque » décoché puis réactivé : plus d'écho dans le casque, et tes potes t'entendent toujours ? Le curseur de volume change le retour sans couper la voix ? ___

## D quinquies. Nouveautés 1.4 (voix entraînée)
14t. 🎓 Entraîner une voix de 10 min ou plus : la barre avance (passage N/M, heure de fin), « Annuler » arrête vraiment (plus de Python qui tourne dans le Gestionnaire des tâches) ? ___
14u. Voix en direct avec la voix entraînée : le message dit « voix entraînée 🎓 » ; ressemblance, naturel, délai ? ___
14v. Réglage fin : hauteur et fidélité changent pendant que tu parles, sans coupure ; « 🎙️ Essayer » joue ta voix puis la sienne ? ___
14w. Faire parler avec une voix entraînée : le résultat sonne plus comme ton pote qu'avant ? Combien de secondes en tout ? ___

## E. Récupération
17. Ferme Sosie pendant la voix en direct : le micro est-il libéré tout de suite ? Relance : tout redémarre ? ___

## F. Test débutant
18. Donne Sosie à quelqu'un qui ne l'a jamais vu, sans l'aider : où bloque-t-il ? ___
