// Sosie - couleurs et dessin dans le style de Velox : fond nuit, néon violet -> cyan, coins arrondis.
using System.ComponentModel;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Reflection;
using System.Runtime.InteropServices;

namespace Sosie
{
    internal static class Habillage
    {
        public static readonly Color Fond = Color.FromArgb(9, 11, 22);
        public static readonly Color FondHaut = Color.FromArgb(14, 17, 34);
        public static readonly Color Carte = Color.FromArgb(18, 22, 42);
        public static readonly Color Bord = Color.FromArgb(40, 48, 86);
        public static readonly Color Texte = Color.FromArgb(234, 238, 255);
        public static readonly Color TexteDoux = Color.FromArgb(146, 156, 196);
        public static readonly Color Violet = Color.FromArgb(124, 58, 237);
        public static readonly Color Cyan = Color.FromArgb(0, 229, 255);
        public static readonly Color Vert = Color.FromArgb(52, 211, 153);
        public static readonly Color Orange = Color.FromArgb(251, 146, 60);
        public static readonly Color Rouge = Color.FromArgb(248, 113, 113);

        public static GraphicsPath Arrondi(RectangleF r, float rayon)
        {
            var p = new GraphicsPath();
            float d = Math.Max(1f, Math.Min(rayon * 2, Math.Min(r.Width, r.Height)));
            p.AddArc(r.X, r.Y, d, d, 180, 90);
            p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }

        public static LinearGradientBrush Neon(RectangleF r)
        {
            if (r.Width < 1) r.Width = 1;
            if (r.Height < 1) r.Height = 1;
            return new LinearGradientBrush(r, Violet, Cyan, LinearGradientMode.Horizontal);
        }

        public static void Qualite(Graphics g)
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        }

        /// <summary>Halo de lumière flou (dégradé radial vers le transparent).</summary>
        public static void Halo(Graphics g, PointF centre, float rayon, Color c, int alpha)
        {
            using var p = new GraphicsPath();
            p.AddEllipse(centre.X - rayon, centre.Y - rayon, rayon * 2, rayon * 2);
            using var b = new PathGradientBrush(p)
            {
                CenterColor = Color.FromArgb(alpha, c),
                SurroundColors = new[] { Color.FromArgb(0, c) },
            };
            g.FillPath(b, p);
        }

        private static Icon icone;
        public static Icon Icone
        {
            get
            {
                if (icone != null) return icone;
                try
                {
                    using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Sosie.ico");
                    if (s != null) icone = new Icon(s);
                }
                catch (Exception e) { Journal.Erreur(e); }
                return icone ??= SystemIcons.Application;
            }
        }

        private static Image logo;
        public static Image Logo
        {
            get
            {
                if (logo != null) return logo;
                try
                {
                    using var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("sosie-256.png");
                    if (s != null) logo = new Bitmap(Image.FromStream(s));
                }
                catch (Exception e) { Journal.Erreur(e); }
                return logo;
            }
        }

        public static Font Police(float taille, FontStyle style = FontStyle.Regular, string nom = "Segoe UI")
            => new Font(nom, taille, style, GraphicsUnit.Point);

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribut, ref int valeur, int taille);

        /// <summary>Barre de titre Windows sombre et teintée (Windows 10 20H1+ / Windows 11 ; ignoré sinon).</summary>
        public static void BarreDeTitreSombre(IntPtr fenetre)
        {
            try
            {
                int oui = 1;
                DwmSetWindowAttribute(fenetre, 20, ref oui, sizeof(int));          // mode sombre
                int couleur = Fond.R | (Fond.G << 8) | (Fond.B << 16);            // COLORREF : 0x00BBGGRR
                DwmSetWindowAttribute(fenetre, 35, ref couleur, sizeof(int));      // couleur de la barre (Windows 11)
                int texte = Texte.R | (Texte.G << 8) | (Texte.B << 16);
                DwmSetWindowAttribute(fenetre, 36, ref texte, sizeof(int));        // couleur du titre (Windows 11)
            }
            catch { }
        }
    }

    /// <summary>Bouton plat dessiné : néon (principal) ou discret.</summary>
    internal sealed class BoutonNeon : Control
    {
        [Browsable(false), DesignerSerializationVisibility(DesignerSerializationVisibility.Hidden)]
        public bool Principal { get; set; }
        private bool survol, appuye;

        public BoutonNeon(string texte, bool principal)
        {
            Text = texte;
            Principal = principal;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint |
                     ControlStyles.ResizeRedraw | ControlStyles.SupportsTransparentBackColor, true);
            BackColor = Color.Transparent;
            ForeColor = Habillage.Texte;
            Font = Habillage.Police(10f, FontStyle.Bold);
            Cursor = Cursors.Hand;
            Size = new Size(170, 40);
        }

        protected override void OnMouseEnter(EventArgs e) { survol = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { survol = false; appuye = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) { appuye = true; Invalidate(); base.OnMouseDown(e); }
        protected override void OnMouseUp(MouseEventArgs e) { appuye = false; Invalidate(); base.OnMouseUp(e); }
        protected override void OnTextChanged(EventArgs e) { Invalidate(); base.OnTextChanged(e); }

        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            Habillage.Qualite(g);
            var r = new RectangleF(1, 1, Width - 3, Height - 3);
            float rayon = r.Height / 2;
            using var forme = Habillage.Arrondi(r, rayon);
            if (Principal)
            {
                using var b = Habillage.Neon(r);
                g.FillPath(b, forme);
                if (survol)
                {
                    using var voile = new SolidBrush(Color.FromArgb(appuye ? 50 : 30, Color.White));
                    g.FillPath(voile, forme);
                }
            }
            else
            {
                using var b = new SolidBrush(survol ? Color.FromArgb(32, 38, 70) : Habillage.Carte);
                g.FillPath(b, forme);
                using var stylo = new Pen(survol ? Habillage.Cyan : Habillage.Bord, 1.2f);
                g.DrawPath(stylo, forme);
            }
            TextRenderer.DrawText(g, Text, Font, Rectangle.Round(r), Principal ? Color.White : Habillage.Texte,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis);
        }
    }
}
