// Sosie - version, emplacements des fichiers et journal du logiciel.
using System.Text;

namespace Sosie
{
    internal static class Base
    {
        /// <summary>Version du logiciel : la fabrication (GitHub Actions) la lit ici.</summary>
        public const string Version = "1.4.0";
    }

    internal static class Chemins
    {
        /// <summary>Dossier de Sosie.exe (pour un programme en un seul fichier : le dossier du .exe).</summary>
        public static readonly string Programme = AppContext.BaseDirectory;
        /// <summary>Le moteur de voix (Python) : installé à côté de Sosie.exe, dans un dossier où l'utilisateur peut écrire.</summary>
        public static readonly string Moteur = Path.Combine(Programme, "moteur");
        /// <summary>Données propres au logiciel (navigateur intégré).</summary>
        public static readonly string Donnees = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Sosie");

        public static string Journaux => Path.Combine(Moteur, "journaux");
        public static string Python => Path.Combine(Moteur, "env", "Scripts", "python.exe");
        public static string Installateur => Path.Combine(Moteur, "installer.bat");
        /// <summary>Écrit par installer.bat seulement si toute l'installation a réussi.</summary>
        public static string RepereOk => Path.Combine(Moteur, "installation_ok.txt");
        /// <summary>Version de Sosie pour laquelle l'installation a réussi.</summary>
        public static string VersionInstallee => Path.Combine(Moteur, "version_installee.txt");
        /// <summary>Mode choisi par installer.bat : nvidia, amd ou cpu.</summary>
        public static string Mode => Path.Combine(Moteur, "mode.txt");
        public static string JournalInstallation => Path.Combine(Journaux, "installation.log");
        public static string JournalMoteur => Path.Combine(Journaux, "moteur.log");
        public static string JournalLogiciel => Path.Combine(Journaux, "logiciel.log");

        public static string LireCourt(string fichier)
        {
            try { return File.Exists(fichier) ? File.ReadAllText(fichier, Encoding.UTF8).Trim() : ""; }
            catch { return ""; }
        }
    }

    /// <summary>Journal du logiciel lui-même (moteur\journaux\logiciel.log). Ne lève jamais d'erreur.</summary>
    internal static class Journal
    {
        private static readonly object verrou = new object();

        public static void Ecrire(string texte)
        {
            try
            {
                lock (verrou)
                {
                    Directory.CreateDirectory(Chemins.Journaux);
                    var f = new FileInfo(Chemins.JournalLogiciel);
                    if (f.Exists && f.Length > 2_000_000) f.Delete();
                    File.AppendAllText(Chemins.JournalLogiciel,
                        $"{DateTime.Now:yyyy-MM-dd HH:mm:ss}  {texte}{Environment.NewLine}", Encoding.UTF8);
                }
            }
            catch { }
        }

        public static void Erreur(Exception e) => Ecrire("ERREUR " + (e?.ToString() ?? "inconnue"));
    }
}
