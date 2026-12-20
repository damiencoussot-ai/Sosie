// Sosie - fenêtre principale : écran de préparation (installation, démarrage), puis l'interface de Sosie
// affichée dans la fenêtre (WebView2, le moteur d'Edge intégré à Windows) : pas de navigateur, pas de fenêtre noire.
using System.Diagnostics;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Sosie
{
    internal sealed class FenetreSosie : Form
    {
        private readonly EcranPreparation ecran;
        private readonly Panel barre;
        private readonly Label nomBarre, etatBarre;
        private readonly BoutonNeon boutonRecharger, boutonJournal, boutonReparer, boutonMaj;
        private VersionDisponible miseAJour;
        private bool miseAJourCherchee, miseAJourEnCours;
        private WebView2 web;
        private readonly Moteur moteur = new Moteur();
        private readonly EventWaitHandle reveil;
        private CancellationTokenSource annulation = new CancellationTokenSource();
        private bool enCours, fermetureConfirmee, reparer;
        private readonly IconeSosie icone;
        private bool demarrerCache, dejaDemarre;
        private string adresseEnAttente;

        public FenetreSosie(EventWaitHandle reveil, bool reduit = false)
        {
            this.reveil = reveil;
            demarrerCache = reduit;
            Text = "Sosie";
            Icon = Habillage.Icone;
            BackColor = Habillage.Fond;
            ForeColor = Habillage.Texte;
            AutoScaleDimensions = new SizeF(96f, 96f);
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(900, 640);
            Size = new Size(1280, 860);
            KeyPreview = true;

            ecran = new EcranPreparation { Dock = DockStyle.Fill };
            ecran.Principal += async (s, e) => await Demarrer();
            ecran.BoutonJournal.Click += (s, e) => OuvrirJournal();

            // bandeau du haut, visible avec l'interface : nom, état du moteur, raccourcis utiles
            barre = new Panel { Dock = DockStyle.Top, Height = 42, BackColor = Habillage.FondHaut, Visible = false };
            barre.Paint += (s, e) =>
            {
                using var b = Habillage.Neon(new RectangleF(0, barre.Height - 2, barre.Width, 2));
                e.Graphics.FillRectangle(b, 0, barre.Height - 2, barre.Width, 2);
            };
            nomBarre = new Label
            {
                Text = "SOSIE",
                Font = Habillage.Police(12f, FontStyle.Bold, "Segoe UI Black"),
                ForeColor = Habillage.Cyan,
                AutoSize = true,
                Location = new Point(14, 9),
                BackColor = Color.Transparent,
            };
            etatBarre = new Label
            {
                Text = "",
                Font = Habillage.Police(9f),
                ForeColor = Habillage.TexteDoux,
                AutoSize = true,
                Location = new Point(96, 13),
                BackColor = Color.Transparent,
            };
            boutonRecharger = PetitBouton("Recharger");
            boutonJournal = PetitBouton("Journal");
            boutonReparer = PetitBouton("Réparer l'installation");
            boutonMaj = PetitBouton("Mise à jour disponible");
            boutonMaj.Principal = true;
            boutonMaj.Visible = false;
            boutonMaj.Click += async (s, e) => await InstallerMiseAJour();
            boutonRecharger.Click += (s, e) => { try { web?.CoreWebView2?.Reload(); } catch (Exception ex) { Journal.Erreur(ex); } };
            boutonJournal.Click += (s, e) => OuvrirJournal();
            boutonReparer.Click += async (s, e) =>
            {
                if (MessageBox.Show(this, "Sosie va revérifier et réparer son installation. Seul ce qui manque sera retéléchargé.\n\nContinuer ?",
                        "Réparer l'installation", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
                reparer = true;
                await Demarrer();
            };
            barre.Controls.AddRange(new Control[] { nomBarre, etatBarre, boutonMaj, boutonReparer, boutonJournal, boutonRecharger });
            barre.Resize += (s, e) => PlacerBarre();

            Controls.Add(ecran);
            Controls.Add(barre);

            moteur.Arrete += texte => BeginInvokeSur(() => MoteurArrete(texte));

            // l'icône à côté de l'horloge : Sosie y reste quand on ferme la fenêtre
            icone = new IconeSosie(moteur);
            icone.Ouvrir += Ramener;
            icone.Quitter += QuitterDepuisIcone;
            DemarrageWindows.Reparer();

            // une deuxième ouverture de Sosie ramène cette fenêtre au premier plan
            ThreadPool.RegisterWaitForSingleObject(reveil, (o, t) => BeginInvokeSur(Ramener), null, Timeout.Infinite, false);
        }

        private BoutonNeon PetitBouton(string texte)
        {
            var b = new BoutonNeon(texte, false) { Font = Habillage.Police(8.5f, FontStyle.Bold) };
            b.Size = new Size(TextRenderer.MeasureText(texte, b.Font).Width + 30, 28);
            return b;
        }

        private void PlacerBarre()
        {
            int x = barre.ClientSize.Width - 10;
            foreach (var b in new[] { boutonRecharger, boutonJournal, boutonReparer, boutonMaj })
            {
                if (!b.Visible) continue;
                x -= b.Width;
                b.Location = new Point(x, (barre.ClientSize.Height - 2 - b.Height) / 2);
                x -= 8;
            }
            etatBarre.Left = nomBarre.Right + 12;
            etatBarre.Top = (barre.ClientSize.Height - 2 - etatBarre.Height) / 2;
            nomBarre.Top = (barre.ClientSize.Height - 2 - nomBarre.Height) / 2;
        }

        private void BeginInvokeSur(Action a)
        {
            try { if (IsHandleCreated && !IsDisposed) BeginInvoke(a); } catch (Exception e) { Journal.Erreur(e); }
        }

        private async void Ramener()
        {
            try
            {
                Show();
                if (web != null && !web.Visible && !ecran.Visible) web.Visible = true;   // réveille la page
                if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
                Activate();
                BringToFront();
                // lancé avec Windows : la page n'a pas encore été affichée
                if (adresseEnAttente != null && !enCours)
                {
                    string a = adresseEnAttente;
                    adresseEnAttente = null;
                    await AfficherInterface(a);
                }
            }
            catch (Exception e) { Journal.Erreur(e); }
        }

        /// <summary>Lancé avec Windows (--reduit) : pas de fenêtre, seulement l'icône ; le moteur démarre quand même,
        /// pour que le Mode jeu, les raccourcis et la soundboard soient prêts.</summary>
        protected override void SetVisibleCore(bool value)
        {
            if (demarrerCache)
            {
                demarrerCache = false;
                value = false;
                if (!IsHandleCreated) CreateHandle();
                dejaDemarre = true;
                BeginInvoke(new Action(async () => await Demarrer()));
            }
            base.SetVisibleCore(value);
        }

        private void CacherDansIcone()
        {
            Hide();
            MettreEnVeille();
            string repere = Path.Combine(Chemins.Donnees, "icone_expliquee.txt");
            if (File.Exists(repere)) return;
            icone.Bulle("Sosie continue à côté de l'horloge",
                "La soundboard et ta voix marchent toujours. Clic droit sur l'icône : Mode jeu, voix en direct, quitter.");
            try
            {
                Directory.CreateDirectory(Chemins.Donnees);
                File.WriteAllText(repere, DateTime.Now.ToString("s"));
            }
            catch (Exception e) { Journal.Erreur(e); }
        }

        /// <summary>Fenêtre cachée : la page est mise en veille (plus de dessin ni de calcul côté page) pour laisser
        /// toute la puissance au jeu. La soundboard, la voix et les raccourcis tournent dans le moteur : ils continuent.
        /// La page se réveille d'elle-même quand la fenêtre réapparaît.</summary>
        private async void MettreEnVeille()
        {
            try
            {
                if (web?.CoreWebView2 == null) return;
                web.Visible = false;
                await web.CoreWebView2.TrySuspendAsync();
            }
            catch (Exception e) { Journal.Ecrire("Mise en veille de la page impossible : " + e.Message); }
        }

        private void QuitterDepuisIcone()
        {
            if (moteur.EnMarche &&
                MessageBox.Show(Visible ? this : null, "Quitter Sosie ? La soundboard, le Mode jeu et la voix en direct s'arrêteront aussi.",
                    "Quitter Sosie", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
            fermetureConfirmee = true;
            Close();
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            Habillage.BarreDeTitreSombre(Handle);
        }

        protected override async void OnShown(EventArgs e)
        {
            base.OnShown(e);
            PlacerBarre();
            if (dejaDemarre)
            {
                // démarré caché : la fenêtre s'ouvre pour la première fois
                if (adresseEnAttente != null && !enCours) { string a = adresseEnAttente; adresseEnAttente = null; await AfficherInterface(a); }
                return;
            }
            dejaDemarre = true;
            await Demarrer();
        }

        // ------------------------------------------------------------------ démarrage
        private async Task Demarrer()
        {
            if (enCours) return;
            enCours = true;
            try
            {
                annulation.Cancel();
                annulation.Dispose();
                annulation = new CancellationTokenSource();
                var jeton = annulation.Token;
                moteur.Arreter();
                MontrerEcran();
                ecran.Details.Clear();

                if (!File.Exists(Chemins.Installateur))
                {
                    ecran.Erreur("Fichiers de Sosie incomplets",
                        "Le dossier « moteur » est introuvable à côté de Sosie.exe. Réinstalle Sosie avec Sosie-Setup.exe.",
                        "Réessayer");
                    return;
                }

                if (reparer || Moteur.InstallationNecessaire())
                {
                    reparer = false;
                    ecran.CommencerInstallation();
                    int code = await moteur.Installer(l => BeginInvokeSur(() => ecran.Ligne(l)));
                    if (fermetureConfirmee) return;
                    if (code != 0 || !File.Exists(Chemins.Python))
                    {
                        ecran.Erreur("L'installation n'a pas abouti",
                            "Le plus souvent : connexion internet coupée ou disque plein. Clique sur Réessayer : "
                            + "Sosie reprend là où il s'était arrêté, sans tout retélécharger.\n\n"
                            + "Si ça recommence, clique sur « Ouvrir le journal » et envoie le fichier installation.log.");
                        return;
                    }
                    ecran.FinInstallation();
                    if (!File.Exists(Chemins.RepereOk))
                        ecran.AjouterDetail("[ATTENTION] Certains modèles manquent : Sosie les téléchargera au premier usage, "
                                            + "ou au prochain démarrage.");
                }

                ecran.Afficher("Démarrage de Sosie", "Chargement du moteur de voix…", -1);
                string adresse = await moteur.Demarrer(l => BeginInvokeSur(() => ecran.AjouterDetail(l)), jeton);
                if (fermetureConfirmee) return;
                await AfficherInterface(adresse);
            }
            catch (OperationCanceledException) { }
            catch (Exception ex)
            {
                Journal.Erreur(ex);
                if (fermetureConfirmee || IsDisposed) return;
                moteur.Arreter();
                ecran.Erreur("Sosie n'a pas pu démarrer", ex.Message, "Réessayer");
            }
            finally { enCours = false; }
        }

        private void MontrerEcran()
        {
            barre.Visible = false;
            if (web != null) web.Visible = false;
            ecran.Visible = true;
            ecran.BringToFront();
        }

        private async Task AfficherInterface(string adresse)
        {
            if (!Visible)
            {
                // caché (lancé avec Windows) : la page se chargera à la première ouverture, rien ne tourne pour rien
                adresseEnAttente = adresse;
                return;
            }
            if (web == null)
            {
                string version;
                try { version = CoreWebView2Environment.GetAvailableBrowserVersionString(); }
                catch (WebView2RuntimeNotFoundException) { version = null; }
                if (string.IsNullOrEmpty(version))
                {
                    // Windows sans WebView2 (très rare) : on ouvre la page dans le navigateur à la place
                    OuvrirDehors(adresse);
                    ecran.Erreur("Sosie est ouvert dans ton navigateur",
                        "Le composant d'affichage de Windows (WebView2) est absent. Sosie fonctionne quand même : "
                        + "garde cette fenêtre ouverte pendant que tu l'utilises.\n\nPour l'avoir dans la fenêtre : "
                        + "installe « Microsoft Edge WebView2 Runtime » depuis le site de Microsoft, puis relance Sosie.",
                        "Rouvrir la page");
                    return;
                }
                web = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Habillage.Fond, Visible = false };
                Controls.Add(web);
                var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Chemins.Donnees, "webview"));
                await web.EnsureCoreWebView2Async(env);
                var c = web.CoreWebView2;
                c.Settings.AreDevToolsEnabled = false;
                c.Settings.IsStatusBarEnabled = false;
                c.Settings.AreBrowserAcceleratorKeysEnabled = true;
                c.Settings.IsGeneralAutofillEnabled = false;
                c.Settings.IsPasswordAutosaveEnabled = false;
                c.PermissionRequested += (s, e) =>
                {
                    // micro, notifications, presse-papiers : seulement pour la page de Sosie
                    e.State = EstLaPageDeSosie(e.Uri) ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
                };
                c.NewWindowRequested += (s, e) => { e.Handled = true; OuvrirDehors(e.Uri); };
                c.NavigationStarting += (s, e) =>
                {
                    if (EstLaPageDeSosie(e.Uri)) return;
                    if (e.Uri.StartsWith("about:blank", StringComparison.OrdinalIgnoreCase)) return;
                    e.Cancel = true;
                    OuvrirDehors(e.Uri);
                };
                c.ProcessFailed += (s, e) =>
                {
                    Journal.Ecrire("Affichage : processus " + e.ProcessFailedKind + " arrêté");
                    if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited) return;
                    BeginInvokeSur(() => { try { web.CoreWebView2?.Reload(); } catch { } });
                };
            }
            web.Source = new Uri(adresse);
            string mode = Chemins.LireCourt(Chemins.Mode).ToLowerInvariant();
            etatBarre.Text = "● Moteur en marche · " + (mode switch
            {
                "nvidia" => "carte NVIDIA",
                "amd" => "carte AMD",
                "cpu" => "mode processeur",
                _ => "prêt",
            });
            etatBarre.ForeColor = Habillage.Vert;
            ecran.Visible = false;
            barre.Visible = true;
            web.Visible = true;
            web.BringToFront();
            barre.SendToBack();   // ordre de docking : la barre en haut, la page dessous
            PlacerBarre();
            web.Focus();
            if (!miseAJourCherchee)
            {
                miseAJourCherchee = true;
                _ = ChercherMiseAJour();
            }
        }

        // ------------------------------------------------------------------ mise à jour en un clic
        private async Task ChercherMiseAJour()
        {
            var v = await MiseAJour.Chercher();
            if (v == null || IsDisposed) return;
            miseAJour = v;
            Journal.Ecrire("Mise à jour disponible : " + v.Version);
            boutonMaj.Text = $"⬆ Mettre à jour en {v.Version}";
            boutonMaj.Size = new Size(TextRenderer.MeasureText(boutonMaj.Text, boutonMaj.Font).Width + 30, boutonMaj.Height);
            boutonMaj.Visible = true;
            PlacerBarre();
        }

        private async Task InstallerMiseAJour()
        {
            if (miseAJour == null || miseAJourEnCours) return;
            if (MessageBox.Show(this, $"Installer Sosie {miseAJour.Version} ?\n\nSosie va télécharger la mise à jour, vérifier "
                    + "qu'elle est intacte, puis se fermer le temps de l'installer. Tes voix, ta soundboard et tes "
                    + "enregistrements sont gardés.", "Mise à jour de Sosie", MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question) != DialogResult.Yes) return;
            miseAJourEnCours = true;
            boutonMaj.Enabled = false;
            try
            {
                var progression = new Progress<int>(p => { boutonMaj.Text = $"Téléchargement {p} %"; });
                string fichier = await MiseAJour.Telecharger(miseAJour, progression);
                boutonMaj.Text = "Installation…";
                MiseAJour.Installer(fichier);
                fermetureConfirmee = true;
                Close();
            }
            catch (Exception ex)
            {
                Journal.Erreur(ex);
                MessageBox.Show(this, "La mise à jour n'a pas pu se faire :\n\n" + ex.Message + "\n\nSosie continue normalement.",
                    "Mise à jour de Sosie", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                boutonMaj.Text = $"⬆ Mettre à jour en {miseAJour.Version}";
                boutonMaj.Enabled = true;
            }
            finally { miseAJourEnCours = false; }
        }

        private void MoteurArrete(string dernieresLignes)
        {
            if (fermetureConfirmee || IsDisposed) return;
            adresseEnAttente = null;
            if (!Visible) Ramener();
            MontrerEcran();
            ecran.Erreur("Le moteur de voix s'est arrêté",
                "Clique sur Relancer. Si ça recommence, ouvre le journal (moteur.log) et envoie-le.\n\n" + dernieresLignes,
                "Relancer");
        }

        // ------------------------------------------------------------------ outils
        /// <summary>L'adresse est-elle exactement la page locale de Sosie (même schéma, hôte et port) ?
        /// Jamais un test de début de chaîne : « http://127.0.0.1:7860@autre-site/ » ou le port 78601 ne passent pas.</summary>
        private bool EstLaPageDeSosie(string adresse)
        {
            if (moteur.Adresse == null || string.IsNullOrEmpty(adresse)) return false;
            // téléchargement créé par la page elle-même : « blob:http://127.0.0.1:PORT/... »
            if (adresse.StartsWith("blob:", StringComparison.OrdinalIgnoreCase)) adresse = adresse.Substring(5);
            if (!Uri.TryCreate(adresse, UriKind.Absolute, out var u) || !Uri.TryCreate(moteur.Adresse, UriKind.Absolute, out var sosie))
                return false;
            return u.Scheme == sosie.Scheme && string.IsNullOrEmpty(u.UserInfo) &&
                   string.Equals(u.Host, sosie.Host, StringComparison.OrdinalIgnoreCase) && u.Port == sosie.Port;
        }

        private static void OuvrirDehors(string adresse)
        {
            try
            {
                if (Uri.TryCreate(adresse, UriKind.Absolute, out var u) && (u.Scheme == Uri.UriSchemeHttp || u.Scheme == Uri.UriSchemeHttps))
                    Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true });
            }
            catch (Exception e) { Journal.Erreur(e); }
        }

        private void OuvrirJournal()
        {
            try
            {
                Directory.CreateDirectory(Chemins.Journaux);
                Process.Start(new ProcessStartInfo("explorer.exe", "\"" + Chemins.Journaux + "\"") { UseShellExecute = true });
            }
            catch (Exception e) { Journal.Erreur(e); }
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            if (e.KeyCode == Keys.F5 && web != null && web.Visible) { try { web.CoreWebView2?.Reload(); } catch { } e.Handled = true; }
            base.OnKeyDown(e);
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!fermetureConfirmee && e.CloseReason == CloseReason.UserClosing)
            {
                if (enCours && ecran.Visible)
                {
                    if (MessageBox.Show(this, "L'installation est en cours. Si tu fermes, elle reprendra au prochain lancement de Sosie.\n\nFermer quand même ?",
                            "Fermer Sosie", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                    {
                        e.Cancel = true;
                        return;
                    }
                }
                else if (moteur.EnMarche)
                {
                    // la croix range Sosie à côté de l'horloge : la soundboard et la voix continuent pendant le jeu
                    e.Cancel = true;
                    CacherDansIcone();
                    return;
                }
            }
            fermetureConfirmee = true;
            try { annulation.Cancel(); } catch { }
            moteur.Arreter();
            base.OnFormClosing(e);
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            icone.Dispose();
            base.OnFormClosed(e);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) icone?.Dispose();
            base.Dispose(disposing);
        }
    }
}
