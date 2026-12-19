// Sosie - écran affiché pendant l'installation et le démarrage : logo, étapes, barre de progression néon,
// détails (journal en direct) et boutons en cas de souci.
using System.Drawing.Drawing2D;
using System.Text.RegularExpressions;

namespace Sosie
{
    internal enum EtatEtape { Attente, EnCours, Faite, Sautee }

    internal sealed class EcranPreparation : Control
    {
        private static readonly string[] NomsEtapes =
        {
            "Vérifications", "Moteur de calcul", "Modules de Sosie", "Isolation de la voix",
            "Voix en direct", "Modèles de voix", "Vérification finale",
        };
        // part de chaque étape dans la barre (le moteur de calcul et les modèles sont les plus longs)
        private static readonly float[] Poids = { 0.03f, 0.34f, 0.24f, 0.09f, 0.04f, 0.23f, 0.03f };
        private static readonly Regex Etape = new Regex(@"^\[(\d)/7\]", RegexOptions.Compiled);
        private static readonly Regex Carte = new Regex(@"Carte graphique OK\s*:\s*(.+)$", RegexOptions.Compiled);

        private static readonly StringFormat UneLigne = new StringFormat { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap };
        private readonly Font policeDetail = Habillage.Police(10f);
        private readonly EtatEtape[] etats = new EtatEtape[7];
        private int etapeCourante = -1;
        private bool afficherEtapes;
        private string titre = "Préparation de Sosie", detail = "", info = "";
        private float progression;      // 0..1, -1 : sans durée connue
        private Color couleurTitre = Habillage.Texte;
        private float lueur;            // reflet qui parcourt la barre
        private readonly System.Windows.Forms.Timer animation;
        private DateTime debutEtape = DateTime.Now;

        public readonly TextBox Details;
        public readonly BoutonNeon BoutonPrincipal, BoutonDetails, BoutonJournal;
        public event EventHandler Principal;

        public EcranPreparation()
        {
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint |
                     ControlStyles.ResizeRedraw, true);
            BackColor = Habillage.Fond;
            ForeColor = Habillage.Texte;

            Details = new TextBox
            {
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                BorderStyle = BorderStyle.None,
                BackColor = Color.FromArgb(12, 15, 30),
                ForeColor = Color.FromArgb(170, 182, 222),
                Font = new Font("Consolas", 9f),
                Visible = false,
                WordWrap = true,
            };
            BoutonPrincipal = new BoutonNeon("Réessayer", true) { Visible = false };
            BoutonDetails = new BoutonNeon("Voir les détails", false);
            BoutonJournal = new BoutonNeon("Ouvrir le journal", false) { Visible = false };
            BoutonPrincipal.Click += (s, e) => Principal?.Invoke(this, EventArgs.Empty);
            BoutonDetails.Click += (s, e) =>
            {
                Details.Visible = !Details.Visible;
                BoutonDetails.Text = Details.Visible ? "Masquer les détails" : "Voir les détails";
                Placer();
                Invalidate();
            };
            Controls.Add(Details);
            Controls.Add(BoutonPrincipal);
            Controls.Add(BoutonDetails);
            Controls.Add(BoutonJournal);

            animation = new System.Windows.Forms.Timer { Interval = 33 };
            animation.Tick += (s, e) =>
            {
                lueur += 0.012f;
                if (lueur > 1.4f) lueur = -0.4f;
                Invalidate(ZoneBarre());
                if (etapeCourante >= 0) Invalidate(ZoneTemps());
            };
            animation.Start();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) { animation.Dispose(); policeDetail.Dispose(); }
            base.Dispose(disposing);
        }

        private float K => DeviceDpi / 96f;

        // ------------------------------------------------------------------ mise en page
        private RectangleF ZoneCarte()
        {
            float k = K;
            float largeur = Math.Min(Width - 60 * k, 640 * k);
            float hauteur = (afficherEtapes ? 380 : 210) * k;
            float haut = Math.Max(150 * k, Height * 0.22f);
            if (progression == -2)
            {
                // message d'erreur : la carte suit la longueur du texte
                var taille = TextRenderer.MeasureText(detail, policeDetail, new Size((int)(largeur - 56 * k), int.MaxValue),
                                                      TextFormatFlags.WordBreak);
                float maxi = Math.Max(200 * k, Height - haut - 140 * k);
                hauteur = Math.Clamp(taille.Height + 100 * k, 200 * k, maxi);
            }
            return new RectangleF((Width - largeur) / 2, haut, largeur, hauteur);
        }

        private Rectangle ZoneBarre()
        {
            var c = ZoneCarte();
            float k = K;
            return Rectangle.Round(new RectangleF(c.X + 28 * k, c.Y + 92 * k, c.Width - 56 * k, 14 * k)).InflatedBy(2);
        }

        private Rectangle ZoneTemps()
        {
            var c = ZoneCarte();
            float k = K;
            return Rectangle.Round(new RectangleF(c.Right - 220 * k, c.Y + 112 * k, 192 * k, 24 * k));
        }

        private void Placer()
        {
            float k = K;
            var c = ZoneCarte();
            int y = (int)(c.Bottom + 22 * k);
            int h = (int)(40 * k), w = (int)(190 * k), gap = (int)(12 * k);
            var boutons = new[] { BoutonPrincipal, BoutonDetails, BoutonJournal }.Where(b => b.Visible).ToList();
            int total = boutons.Count * w + Math.Max(0, boutons.Count - 1) * gap;
            int x = (Width - total) / 2;
            foreach (var b in boutons) { b.SetBounds(x, y, w, h); x += w + gap; }
            int yd = y + h + (int)(16 * k);
            Details.SetBounds((int)c.X, yd, (int)c.Width, Math.Max((int)(80 * k), Height - yd - (int)(24 * k)));
        }

        protected override void OnResize(EventArgs e) { base.OnResize(e); Placer(); }
        protected override void OnDpiChangedAfterParent(EventArgs e) { base.OnDpiChangedAfterParent(e); Placer(); Invalidate(); }

        // ------------------------------------------------------------------ état
        public void Afficher(string titre, string detail, float progression = -1)
        {
            this.titre = titre;
            this.detail = detail ?? "";
            this.progression = progression;
            couleurTitre = Habillage.Texte;
            BoutonPrincipal.Visible = false;
            BoutonJournal.Visible = false;
            Placer();
            Invalidate();
        }

        public void CommencerInstallation()
        {
            afficherEtapes = true;
            for (int i = 0; i < 7; i++) etats[i] = EtatEtape.Attente;
            etapeCourante = -1;
            Afficher("Installation du moteur de voix", "Une seule fois. Garde le PC allumé et connecté à internet.", 0);
        }

        /// <summary>Une ligne de installer.bat : met à jour l'étape, la barre et les détails.</summary>
        public void Ligne(string ligne)
        {
            AjouterDetail(ligne);
            var m = Etape.Match(ligne);
            if (m.Success)
            {
                int n = int.Parse(m.Groups[1].Value) - 1;
                for (int i = 0; i < n; i++) if (etats[i] != EtatEtape.Sautee) etats[i] = EtatEtape.Faite;
                etats[n] = EtatEtape.EnCours;
                etapeCourante = n;
                debutEtape = DateTime.Now;
                progression = Poids.Take(n).Sum();
                detail = NomsEtapes[n] + "…";
                if (n == 1) info = "Étape la plus longue : 10 à 30 minutes selon ta connexion.";
                else if (n == 5) info = "Environ 5,5 Go à télécharger, une seule fois.";
                else info = "";
            }
            else if (etapeCourante >= 0 && (ligne.Contains("étape sautée") || ligne.Contains("Ignoré")))
            {
                etats[etapeCourante] = EtatEtape.Sautee;
            }
            var c = Carte.Match(ligne);
            if (c.Success) info = "Carte graphique détectée : " + c.Groups[1].Value.Trim();
            if (ligne.Contains("[ATTENTION]") || ligne.Contains("[ERREUR]")) info = ligne.Trim();
            Invalidate();
        }

        public void FinInstallation()
        {
            for (int i = 0; i < 7; i++) if (etats[i] != EtatEtape.Sautee) etats[i] = EtatEtape.Faite;
            etapeCourante = -1;
            progression = 1;
            Invalidate();
        }

        public void AjouterDetail(string ligne)
        {
            if (Details.TextLength > 200_000) Details.Text = Details.Text.Substring(100_000);
            Details.AppendText(ligne + Environment.NewLine);
        }

        public void Erreur(string titre, string explication, string bouton = "Réessayer")
        {
            this.titre = titre;
            detail = explication ?? "";
            couleurTitre = Habillage.Rouge;
            progression = -2;   // barre masquée
            etapeCourante = -1;
            BoutonPrincipal.Text = bouton;
            BoutonPrincipal.Visible = true;
            BoutonJournal.Visible = true;
            Placer();
            Invalidate();
        }

        // ------------------------------------------------------------------ dessin
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            var g = e.Graphics;
            Habillage.Qualite(g);
            using (var fond = new LinearGradientBrush(ClientRectangle.Width > 0 && ClientRectangle.Height > 0 ? ClientRectangle : new Rectangle(0, 0, 1, 1),
                       Habillage.FondHaut, Habillage.Fond, LinearGradientMode.Vertical))
                g.FillRectangle(fond, ClientRectangle);
            float k = K;
            Habillage.Halo(g, new PointF(Width * 0.18f, Height * 0.12f), 340 * k, Habillage.Violet, 70);
            Habillage.Halo(g, new PointF(Width * 0.86f, Height * 0.9f), 380 * k, Habillage.Cyan, 45);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            Habillage.Qualite(g);
            float k = K;
            var carte = ZoneCarte();

            // logo + nom
            float yLogo = carte.Y - 118 * k;
            float tailleLogo = 64 * k;
            using var policeNom = Habillage.Police(30f, FontStyle.Bold, "Segoe UI Black");
            var tNom = g.MeasureString("SOSIE", policeNom);
            float largeurTete = tailleLogo + 14 * k + tNom.Width;
            float xLogo = (Width - largeurTete) / 2;
            if (Habillage.Logo != null) g.DrawImage(Habillage.Logo, xLogo, yLogo, tailleLogo, tailleLogo);
            var zoneNom = new RectangleF(xLogo + tailleLogo + 14 * k, yLogo + (tailleLogo - tNom.Height) / 2, tNom.Width, tNom.Height);
            using (var b = Habillage.Neon(zoneNom)) g.DrawString("SOSIE", policeNom, b, zoneNom.Location);
            using (var p = Habillage.Police(9.5f))
            using (var b = new SolidBrush(Habillage.TexteDoux))
            {
                const string accroche = "Les voix de tes amis, avec leur accord";
                var t = g.MeasureString(accroche, p);
                g.DrawString(accroche, p, b, (Width - t.Width) / 2, yLogo + tailleLogo + 8 * k);
            }

            // carte
            using (var forme = Habillage.Arrondi(carte, 18 * k))
            {
                using var b = new SolidBrush(Color.FromArgb(235, Habillage.Carte));
                g.FillPath(b, forme);
                using var stylo = new Pen(Color.FromArgb(120, Habillage.Bord), 1f);
                g.DrawPath(stylo, forme);
            }
            using (var trait = Habillage.Neon(new RectangleF(carte.X + 30 * k, carte.Y, carte.Width - 60 * k, 2 * k)))
                g.FillRectangle(trait, carte.X + 30 * k, carte.Y, carte.Width - 60 * k, 2 * k);

            float x = carte.X + 28 * k, w = carte.Width - 56 * k;
            using (var p = Habillage.Police(15f, FontStyle.Bold))
            using (var b = new SolidBrush(couleurTitre))
                g.DrawString(titre, p, b, new RectangleF(x, carte.Y + 22 * k, w, 30 * k), UneLigne);
            using (var b = new SolidBrush(Habillage.TexteDoux))
            {
                var p = policeDetail;
                float hDetail = progression == -2 ? carte.Height - 70 * k : 34 * k;
                g.DrawString(detail, p, b, new RectangleF(x, carte.Y + 54 * k, w, hDetail));
            }

            if (progression != -2)
            {
                // barre de progression
                var barre = new RectangleF(x, carte.Y + 92 * k, w, 12 * k);
                using (var forme = Habillage.Arrondi(barre, barre.Height / 2))
                using (var b = new SolidBrush(Color.FromArgb(28, 34, 62)))
                    g.FillPath(b, forme);
                float part = progression < 0 ? 1f : Math.Clamp(progression + EnCoursDansEtape(), 0f, 1f);
                if (part > 0.004f)
                {
                    var plein = new RectangleF(barre.X, barre.Y, Math.Max(barre.Height, barre.Width * part), barre.Height);
                    using var forme = Habillage.Arrondi(plein, plein.Height / 2);
                    using (var b = Habillage.Neon(barre))
                    {
                        if (progression < 0)
                            using (var voile = new SolidBrush(Color.FromArgb(60, Habillage.Carte))) { g.FillPath(b, forme); g.FillPath(voile, forme); }
                        else g.FillPath(b, forme);
                    }
                    // reflet qui glisse
                    float lx = barre.X + barre.Width * lueur;
                    var zoneReflet = new RectangleF(lx - 60 * k, barre.Y, 120 * k, barre.Height);
                    var ancien = g.Clip;
                    g.SetClip(forme, CombineMode.Intersect);
                    using (var reflet = new LinearGradientBrush(zoneReflet, Color.FromArgb(0, Color.White), Color.FromArgb(0, Color.White), LinearGradientMode.Horizontal))
                    {
                        var mel = new ColorBlend
                        {
                            Colors = new[] { Color.FromArgb(0, Color.White), Color.FromArgb(110, Color.White), Color.FromArgb(0, Color.White) },
                            Positions = new[] { 0f, 0.5f, 1f },
                        };
                        reflet.InterpolationColors = mel;
                        g.FillRectangle(reflet, zoneReflet);
                    }
                    g.Clip = ancien;
                }
                using (var p = Habillage.Police(9f))
                {
                    if (progression >= 0)
                    {
                        using var b = new SolidBrush(Habillage.Cyan);
                        g.DrawString($"{Math.Round(part * 100)} %", p, b, x, carte.Y + 112 * k);
                    }
                    if (etapeCourante >= 0)
                    {
                        var duree = DateTime.Now - debutEtape;
                        string t = $"étape {etapeCourante + 1}/7 · {(int)duree.TotalMinutes}:{duree.Seconds:00}";
                        using var b = new SolidBrush(Habillage.TexteDoux);
                        var mesure = g.MeasureString(t, p);
                        g.DrawString(t, p, b, carte.Right - 28 * k - mesure.Width, carte.Y + 112 * k);
                    }
                }
                if (!string.IsNullOrEmpty(info) && afficherEtapes)
                {
                    using var p = Habillage.Police(9f);
                    using var b = new SolidBrush(info.StartsWith("[") ? Habillage.Orange : Habillage.TexteDoux);
                    g.DrawString(info, p, b, new RectangleF(x, carte.Y + 136 * k, w, 34 * k));
                }
            }

            // liste des étapes
            if (afficherEtapes && progression != -2)
            {
                float y0 = carte.Y + 176 * k;
                float colonne = w / 2;
                for (int i = 0; i < 7; i++)
                {
                    float cx = x + (i < 4 ? 0 : colonne);
                    float cy = y0 + (i % 4) * 46 * k;
                    DessinerEtape(g, i, cx, cy, colonne - 12 * k);
                }
            }
        }

        /// <summary>Avance un peu la barre pendant une longue étape (sans jamais dépasser l'étape).</summary>
        private float EnCoursDansEtape()
        {
            if (etapeCourante < 0) return 0;
            double minutes = (DateTime.Now - debutEtape).TotalMinutes;
            double attendu = etapeCourante switch { 1 => 15, 2 => 8, 5 => 12, 3 => 3, _ => 0.5 };
            double f = 1 - Math.Exp(-minutes / attendu);   // s'approche de la fin sans l'atteindre
            return (float)(Poids[etapeCourante] * 0.92 * f);
        }

        private void DessinerEtape(Graphics g, int i, float x, float y, float largeur)
        {
            float k = K;
            float d = 26 * k;
            var rond = new RectangleF(x, y, d, d);
            var etat = etats[i];
            Color c = etat switch
            {
                EtatEtape.Faite => Habillage.Vert,
                EtatEtape.Sautee => Habillage.Vert,
                EtatEtape.EnCours => Habillage.Cyan,
                _ => Habillage.Bord,
            };
            if (etat == EtatEtape.EnCours) Habillage.Halo(g, new PointF(x + d / 2, y + d / 2), d, Habillage.Cyan, 90);
            using (var b = new SolidBrush(Color.FromArgb(etat == EtatEtape.Attente ? 255 : 40, etat == EtatEtape.Attente ? Habillage.Carte : c)))
                g.FillEllipse(b, rond);
            using (var stylo = new Pen(c, 1.6f * k)) g.DrawEllipse(stylo, rond);
            string symbole = etat == EtatEtape.Faite || etat == EtatEtape.Sautee ? "✓" : (i + 1).ToString();
            using (var p = Habillage.Police(9f, FontStyle.Bold))
                TextRenderer.DrawText(g, symbole, p, Rectangle.Round(rond), etat == EtatEtape.Attente ? Habillage.TexteDoux : c,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding);
            using (var p = Habillage.Police(10f, etat == EtatEtape.EnCours ? FontStyle.Bold : FontStyle.Regular))
            using (var b = new SolidBrush(etat == EtatEtape.Attente ? Habillage.TexteDoux : Habillage.Texte))
                g.DrawString(NomsEtapes[i], p, b, new RectangleF(x + d + 10 * k, y + 3 * k, largeur - d - 10 * k, d), UneLigne);
        }
    }

    internal static class OutilsRectangle
    {
        public static Rectangle InflatedBy(this Rectangle r, int n) { r.Inflate(n, n); return r; }
    }
}
