// Sosie - auto-contrôle de la fabrication (GitHub Actions) : fichiers du moteur présents, icône et logo intégrés,
// écran de préparation dessiné dans tous ses états sans erreur (captures PNG pour vérifier l'allure).
namespace Sosie
{
    internal static class AutoControle
    {
        public static int Lancer(string dossierCaptures)
        {
            var erreurs = new List<string>();
            void Verifier(bool ok, string message) { if (!ok) erreurs.Add(message); Console.WriteLine((ok ? "OK      " : "ERREUR  ") + message); }

            Verifier(Habillage.Icone != null && Habillage.Icone != SystemIcons.Application, "icône intégrée");
            Verifier(Habillage.Logo != null, "logo intégré");
            // le dossier « moteur » n'existe qu'une fois Sosie installé (Sosie-Setup.exe) : on ne vérifie ses fichiers qu'alors
            bool moteurPresent = File.Exists(Chemins.Installateur);
            Console.WriteLine("Dossier du moteur : " + Chemins.Moteur + (moteurPresent ? "" : " (pas encore installé : normal à la compilation)"));
            if (moteurPresent)
            {
                foreach (var f in new[] { "installer.bat", "lancer.bat", "requirements.txt", "contraintes.txt",
                                          "contraintes_isolation.txt", "isoler.py", "temps_reel_seedvc.py",
                                          "temps_reel_applio.py", Path.Combine("sosie", "app.py"), Path.Combine("sosie", "moteur.py") })
                    Verifier(File.Exists(Path.Combine(Chemins.Moteur, f)), "moteur\\" + f);
            }

            try
            {
                if (!string.IsNullOrEmpty(dossierCaptures)) Directory.CreateDirectory(dossierCaptures);
                using var ecran = new EcranPreparation { Size = new Size(1280, 860) };
                ecran.CreateControl();
                var etats = new List<(string nom, Action action)>
                {
                    ("1-demarrage", () => ecran.Afficher("Démarrage de Sosie", "Chargement du moteur de voix…", -1)),
                    ("2-installation", () =>
                    {
                        ecran.CommencerInstallation();
                        foreach (var l in new[] { "[1/7] Vérifications...", "      Carte graphique OK : AMD Radeon RX 7900 XTX",
                                                  "[2/7] Moteur de calcul pour le mode amd - le plus long : plusieurs minutes...",
                                                  "      Déjà installé et fonctionnel, étape sautée.",
                                                  "[3/7] Sosie et ses modules - versions figées, testées ensemble..." })
                            ecran.Ligne(l);
                    }),
                    ("3-erreur", () => ecran.Erreur("L'installation n'a pas abouti",
                        "Le plus souvent : connexion internet coupée ou disque plein. Clique sur Réessayer.")),
                };
                foreach (var (nom, action) in etats)
                {
                    action();
                    using var image = new Bitmap(ecran.Width, ecran.Height);
                    ecran.DrawToBitmap(image, new Rectangle(0, 0, ecran.Width, ecran.Height));
                    if (!string.IsNullOrEmpty(dossierCaptures))
                        image.Save(Path.Combine(dossierCaptures, nom + ".png"), System.Drawing.Imaging.ImageFormat.Png);
                    Verifier(true, "écran « " + nom + " » dessiné");
                }
            }
            catch (Exception e)
            {
                Verifier(false, "dessin de l'écran : " + e);
            }

            try
            {
                using var f = new FenetreSosie(new EventWaitHandle(false, EventResetMode.AutoReset));
                Verifier(true, "fenêtre principale construite");
            }
            catch (Exception e) { Verifier(false, "fenêtre principale : " + e); }

            // état envoyé par le moteur pour l'icône à côté de l'horloge
            var etat = EtatMoteur.Lire("{\"mode_jeu\":true,\"son\":true,\"voix_direct\":\"Kiki\",\"voix_en_cours\":\"\","
                                        + "\"voix\":[\"Kiki\",\"Essai - Grave\",\"\"],\"raccourci\":\"ctrl+alt+j\",\"message\":\"é\"}");
            Verifier(etat != null && etat.ModeJeu && etat.Son && etat.VoixDirect == "Kiki" && etat.Voix.Count == 2
                     && etat.Raccourci == "ctrl+alt+j" && etat.Message == "é", "lecture de l'état du moteur");
            Verifier(EtatMoteur.Lire("pas du json") == null && EtatMoteur.Lire("{}") is { ModeJeu: false, Voix.Count: 0 },
                     "état du moteur illisible ignoré");
            try
            {
                bool avant = DemarrageWindows.Actif;
                DemarrageWindows.Regler(true);
                bool active = DemarrageWindows.Actif;
                DemarrageWindows.Regler(false);
                Verifier(active && !DemarrageWindows.Actif, "démarrage avec Windows : activer puis désactiver");
                if (avant) DemarrageWindows.Regler(true);
            }
            catch (Exception e) { Verifier(false, "démarrage avec Windows : " + e.Message); }

            Verifier(MiseAJour.PlusRecente("1.10.0", "1.9.2") && !MiseAJour.PlusRecente(Base.Version, Base.Version)
                     && !MiseAJour.PlusRecente("1.0.9", "1.1.0"), "comparaison des versions");
            try
            {
                var v = Task.Run(() => MiseAJour.Chercher()).GetAwaiter().GetResult();
                Verifier(true, "recherche de mise à jour sans erreur : " + (v == null ? "rien de plus récent ou dépôt privé" : "version " + v.Version));
            }
            catch (Exception e) { Verifier(false, "recherche de mise à jour : " + e.Message); }

            Console.WriteLine(erreurs.Count == 0 ? "Auto-contrôle réussi" : $"Auto-contrôle : {erreurs.Count} erreur(s)");
            return erreurs.Count == 0 ? 0 : 1;
        }
    }
}
