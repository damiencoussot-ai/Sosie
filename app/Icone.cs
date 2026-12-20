// Sosie - l'icône à côté de l'horloge : Sosie reste ouvert quand on ferme la fenêtre, et se pilote d'un clic droit
// (Mode jeu, voix en direct, couper les sons) sans quitter le jeu. Démarrage avec Windows au choix.
using System.Diagnostics;
using System.Text.Json;
using Microsoft.Win32;

namespace Sosie
{
    /// <summary>État envoyé par le moteur sur une ligne « SOSIE_ETAT {json} ».</summary>
    internal sealed class EtatMoteur
    {
        public const string Prefixe = "SOSIE_ETAT ";
        public bool ModeJeu;
        public bool Son;
        public string VoixDirect = "";
        public string VoixEnCours = "";
        public string Raccourci = "";
        public string Message = "";
        public List<string> Voix = new List<string>();

        /// <summary>Lecture sans réflexion (aucun risque avec la publication en un seul fichier). Null si illisible.</summary>
        public static EtatMoteur Lire(string json)
        {
            try
            {
                using var doc = JsonDocument.Parse(json);
                var r = doc.RootElement;
                var e = new EtatMoteur
                {
                    ModeJeu = Booleen(r, "mode_jeu"),
                    Son = Booleen(r, "son"),
                    VoixDirect = Texte(r, "voix_direct"),
                    VoixEnCours = Texte(r, "voix_en_cours"),
                    Raccourci = Texte(r, "raccourci"),
                    Message = Texte(r, "message"),
                };
                if (r.TryGetProperty("voix", out var v) && v.ValueKind == JsonValueKind.Array)
                    foreach (var x in v.EnumerateArray())
                        if (x.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(x.GetString())) e.Voix.Add(x.GetString());
                return e;
            }
            catch (JsonException) { return null; }
        }

        private static bool Booleen(JsonElement r, string nom) =>
            r.TryGetProperty(nom, out var v) && v.ValueKind == JsonValueKind.True;

        private static string Texte(JsonElement r, string nom) =>
            r.TryGetProperty(nom, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";
    }

    /// <summary>Démarrage avec Windows : une valeur dans HKCU\...\Run (pas besoin d'être administrateur).</summary>
    internal static class DemarrageWindows
    {
        private const string Cle = @"Software\Microsoft\Windows\CurrentVersion\Run";
        private const string Nom = "Sosie";
        public const string Argument = "--reduit";

        private static string Commande => "\"" + Environment.ProcessPath + "\" " + Argument;

        public static bool Actif
        {
            get
            {
                try
                {
                    using var k = Registry.CurrentUser.OpenSubKey(Cle);
                    return k?.GetValue(Nom) is string v && v.Length > 0;
                }
                catch (Exception e) { Journal.Erreur(e); return false; }
            }
        }

        public static void Regler(bool actif)
        {
            using var k = Registry.CurrentUser.CreateSubKey(Cle, true);
            if (actif) k.SetValue(Nom, Commande, RegistryValueKind.String);
            else if (k.GetValue(Nom) != null) k.DeleteValue(Nom, false);
        }

        /// <summary>Sosie a été déplacé ou réinstallé ailleurs : le démarrage pointe vers le bon Sosie.exe.</summary>
        public static void Reparer()
        {
            try
            {
                using var k = Registry.CurrentUser.OpenSubKey(Cle, true);
                if (k?.GetValue(Nom) is string v && v.Length > 0 && v != Commande) k.SetValue(Nom, Commande, RegistryValueKind.String);
            }
            catch (Exception e) { Journal.Erreur(e); }
        }
    }

    internal sealed class IconeSosie : IDisposable
    {
        private readonly NotifyIcon icone;
        private readonly ContextMenuStrip menu;
        private readonly ToolStripMenuItem ouvrir, modeJeu, voix, couper, demarrage, quitter;
        private readonly Moteur moteur;
        private EtatMoteur etat = new EtatMoteur();
        private bool premierEtat = true;

        public event Action Ouvrir;
        public event Action Quitter;

        public IconeSosie(Moteur moteur)
        {
            this.moteur = moteur;
            menu = new ContextMenuStrip { ShowImageMargin = false, ShowCheckMargin = true };
            ouvrir = new ToolStripMenuItem("Ouvrir Sosie") { Font = new Font(menu.Font, FontStyle.Bold) };
            ouvrir.Click += (s, e) => Ouvrir?.Invoke();
            modeJeu = new ToolStripMenuItem("🎮 Mode jeu");
            modeJeu.Click += (s, e) => moteur.Commande(modeJeu.Checked ? "mode_jeu off" : "mode_jeu on");
            voix = new ToolStripMenuItem("🎭 Voix en direct");
            couper = new ToolStripMenuItem("⏹ Couper les sons");
            couper.Click += (s, e) => moteur.Commande("couper");
            demarrage = new ToolStripMenuItem("Démarrer avec Windows");
            demarrage.Click += (s, e) =>
            {
                try { DemarrageWindows.Regler(!demarrage.Checked); }
                catch (Exception ex)
                {
                    Journal.Erreur(ex);
                    MessageBox.Show("Windows refuse de modifier le démarrage automatique :\n\n" + ex.Message, "Sosie",
                        MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
                demarrage.Checked = DemarrageWindows.Actif;
            };
            quitter = new ToolStripMenuItem("Quitter Sosie");
            quitter.Click += (s, e) => Quitter?.Invoke();
            menu.Items.AddRange(new ToolStripItem[]
            {
                ouvrir, new ToolStripSeparator(), modeJeu, voix, couper, new ToolStripSeparator(), demarrage, quitter,
            });
            menu.Opening += (s, e) =>
            {
                demarrage.Checked = DemarrageWindows.Actif;
                Remplir();
            };

            icone = new NotifyIcon
            {
                Icon = Habillage.Icone,
                Text = "Sosie",
                ContextMenuStrip = menu,
                Visible = true,
            };
            icone.MouseClick += (s, e) => { if (e.Button == MouseButtons.Left) Ouvrir?.Invoke(); };
            moteur.EtatRecu += e => Sur(() => Appliquer(e));
            Remplir();
        }

        /// <summary>Le menu peut être touché depuis le fil qui lit le moteur : tout repasse par le fil de l'interface.</summary>
        private void Sur(Action a)
        {
            try
            {
                if (menu.IsHandleCreated && !menu.IsDisposed) menu.BeginInvoke(a);
                else Application.OpenForms.Cast<Form>().FirstOrDefault()?.BeginInvoke(a);
            }
            catch (Exception e) { Journal.Erreur(e); }
        }

        private void Appliquer(EtatMoteur e)
        {
            bool change = !premierEtat && e.ModeJeu != etat.ModeJeu;
            etat = e;
            premierEtat = false;
            Remplir();
            if (change)
                Bulle(e.ModeJeu ? "Mode jeu activé" : "Mode jeu arrêté",
                      string.IsNullOrEmpty(e.Message) ? "Sosie" : e.Message);
        }

        private void Remplir()
        {
            bool enMarche = moteur.EnMarche;
            modeJeu.Enabled = couper.Enabled = enMarche;
            modeJeu.Checked = etat.ModeJeu;
            modeJeu.Text = "🎮 Mode jeu" + (string.IsNullOrEmpty(etat.Raccourci) ? "" : "\t" + etat.Raccourci);

            voix.DropDownItems.Clear();
            voix.Enabled = enMarche && etat.Voix.Count > 0;
            foreach (var nom in etat.Voix)
            {
                var n = nom;
                var item = new ToolStripMenuItem(n.Replace("&", "&&"))
                {
                    Checked = n == etat.VoixDirect,
                    Enabled = string.IsNullOrEmpty(etat.VoixEnCours),
                };
                item.Click += (s, e) => moteur.Commande("voix " + n);
                voix.DropDownItems.Add(item);
            }
            if (!string.IsNullOrEmpty(etat.VoixDirect) || !string.IsNullOrEmpty(etat.VoixEnCours))
            {
                voix.DropDownItems.Add(new ToolStripSeparator());
                var stop = new ToolStripMenuItem("Arrêter : ma vraie voix");
                stop.Click += (s, e) => moteur.Commande("voix -");
                voix.DropDownItems.Add(stop);
            }
            voix.Text = !string.IsNullOrEmpty(etat.VoixEnCours) ? $"🎭 Voix en direct : {etat.VoixEnCours}…"
                      : !string.IsNullOrEmpty(etat.VoixDirect) ? $"🎭 Voix en direct : {etat.VoixDirect}"
                      : "🎭 Voix en direct";

            string info = !enMarche ? "Sosie · en préparation"
                        : etat.ModeJeu ? "Sosie · Mode jeu"
                        : etat.Son ? "Sosie · son en jeu actif"
                        : "Sosie";
            if (!string.IsNullOrEmpty(etat.VoixDirect)) info += " · voix de " + etat.VoixDirect;
            icone.Text = info.Length > 120 ? info.Substring(0, 120) : info;
        }

        public void Bulle(string titre, string texte)
        {
            try { icone.ShowBalloonTip(3000, titre, string.IsNullOrEmpty(texte) ? " " : texte, ToolTipIcon.None); }
            catch (Exception e) { Journal.Erreur(e); }
        }

        private bool libere;

        public void Dispose()
        {
            if (libere) return;
            libere = true;
            try { icone.Visible = false; } catch { }
            icone.Dispose();
            menu.Dispose();
        }
    }
}
