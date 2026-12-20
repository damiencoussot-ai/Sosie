// Sosie - point d'entrée : une seule fenêtre Sosie à la fois.
//   Sosie.exe                        : ouvre Sosie
//   Sosie.exe --reduit               : démarre caché, seulement l'icône à côté de l'horloge (démarrage avec Windows)
//   Sosie.exe --autocontrole [dossier] : vérifications de la fabrication (dessin de l'écran, fichiers), captures dans le dossier
namespace Sosie
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            if (args.Length > 0 && args[0] == "--autocontrole")
                return AutoControle.Lancer(args.Length > 1 ? args[1] : null);

            using var unique = new Mutex(true, "Sosie.UneSeuleFenetre", out bool premier);
            using var reveil = new EventWaitHandle(false, EventResetMode.AutoReset, "Sosie.Reveil");
            bool reduit = args.Contains(DemarrageWindows.Argument);
            if (!premier)
            {
                if (!reduit) reveil.Set();   // Sosie est déjà ouvert : on le ramène au premier plan
                return 0;
            }

            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += (s, e) =>
            {
                Journal.Erreur(e.Exception);
                MessageBox.Show("Un souci inattendu est survenu. Sosie continue ; le détail est dans moteur\\journaux\\logiciel.log.\n\n"
                                + e.Exception.Message, "Sosie", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            };
            AppDomain.CurrentDomain.UnhandledException += (s, e) => Journal.Erreur(e.ExceptionObject as Exception);

            Journal.Ecrire($"Sosie {Base.Version} démarré depuis {Chemins.Programme}");
            Application.Run(new FenetreSosie(reveil, reduit));
            Journal.Ecrire("Sosie fermé");
            return 0;
        }
    }
}
