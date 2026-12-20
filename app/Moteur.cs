// Sosie - installation et démarrage du moteur de voix (Python), sans fenêtre noire.
// L'installation est faite par moteur\installer.bat (le même que celui qu'on peut lancer à la main) ;
// Sosie.exe en lit les messages pour afficher la progression, et tout est gardé dans moteur\journaux.
using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;

namespace Sosie
{
    internal sealed class Moteur
    {
        private Process python;
        private StreamWriter commandes;
        private readonly object verrouCommandes = new object();
        private Process installation;
        private readonly object verrouJournal = new object();
        private readonly LinkedList<string> dernieresLignes = new LinkedList<string>();
        private volatile bool arretDemande;

        /// <summary>Le moteur s'est arrêté tout seul (plantage) : le texte donne les dernières lignes du journal.</summary>
        public event Action<string> Arrete;

        public string Adresse { get; private set; }

        /// <summary>Le moteur a envoyé son état (Mode jeu, voix en direct, liste des voix) : sert au menu de l'icône.</summary>
        public event Action<EtatMoteur> EtatRecu;
        public EtatMoteur DernierEtat { get; private set; } = new EtatMoteur();

        /// <summary>Envoie une commande au moteur (« mode_jeu bascule », « couper », « voix Kiki »…).
        /// Sans effet si le moteur n'est pas en marche.</summary>
        public void Commande(string ligne)
        {
            lock (verrouCommandes)
            {
                try { commandes?.WriteLine(ligne.Replace("\r", " ").Replace("\n", " ")); }
                catch (Exception e) { Journal.Ecrire("Commande au moteur impossible : " + e.Message); }
            }
        }

        /// <summary>Faut-il (re)lancer l'installation ? Oui si rien n'est installé, si elle n'avait pas tout réussi,
        /// ou si Sosie a été mis à jour depuis (installer.bat ne refait alors que ce qui a changé).</summary>
        public static bool InstallationNecessaire()
        {
            if (!File.Exists(Chemins.Python)) return true;
            if (!File.Exists(Chemins.RepereOk)) return true;
            return Chemins.LireCourt(Chemins.VersionInstallee) != Base.Version;
        }

        /// <summary>Lance installer.bat sans fenêtre et renvoie son code de sortie (0 : réussi).</summary>
        public async Task<int> Installer(Action<string> surLigne)
        {
            if (!File.Exists(Chemins.Installateur))
                throw new FileNotFoundException("Fichier du moteur absent : réinstalle Sosie.", Chemins.Installateur);
            Directory.CreateDirectory(Chemins.Journaux);
            var psi = new ProcessStartInfo
            {
                FileName = Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                Arguments = "/d /s /c \"\"" + Chemins.Installateur + "\"\"",
                WorkingDirectory = Chemins.Moteur,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                RedirectStandardInput = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            psi.Environment["SOSIE_AUTO"] = "1";          // pas de pause : personne pour appuyer sur une touche
            psi.Environment["PYTHONIOENCODING"] = "utf-8";
            psi.Environment["PYTHONUNBUFFERED"] = "1";
            psi.Environment["PIP_DISABLE_PIP_VERSION_CHECK"] = "1";
            psi.Environment["PIP_NO_INPUT"] = "1";

            using var journal = new StreamWriter(Chemins.JournalInstallation, append: true, new UTF8Encoding(false)) { AutoFlush = true };
            journal.WriteLine();
            journal.WriteLine($"===== Installation lancée par Sosie {Base.Version} le {DateTime.Now:yyyy-MM-dd HH:mm:ss} =====");
            void Recevoir(string ligne)
            {
                if (ligne == null) return;
                lock (verrouJournal)
                {
                    try { journal.WriteLine(ligne); } catch { }
                }
                try { surLigne?.Invoke(ligne); } catch (Exception e) { Journal.Erreur(e); }
            }

            using var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
            p.OutputDataReceived += (s, e) => Recevoir(e.Data);
            p.ErrorDataReceived += (s, e) => Recevoir(e.Data);
            p.Start();
            TacheCommune.Rattacher(p);
            installation = p;
            p.StandardInput.Close();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            try
            {
                await p.WaitForExitAsync();
                p.WaitForExit();   // attend la fin des lectures de sortie
            }
            finally { installation = null; }
            lock (verrouJournal) journal.WriteLine($"===== Fin de l'installation : code {p.ExitCode} =====");
            Journal.Ecrire("Installation terminée, code " + p.ExitCode);
            if (p.ExitCode == 0 && File.Exists(Chemins.RepereOk))
                File.WriteAllText(Chemins.VersionInstallee, Base.Version, new UTF8Encoding(false));
            return p.ExitCode;
        }

        private static int PortLibre()
        {
            var l = new TcpListener(IPAddress.Loopback, 0);
            l.Start();
            int port = ((IPEndPoint)l.LocalEndpoint).Port;
            l.Stop();
            return port;
        }

        /// <summary>Le port choisi a été pris par un autre programme entre-temps : on réessaie avec un autre.</summary>
        private sealed class PortPris : Exception
        {
            public PortPris(string m) : base(m) { }
        }

        /// <summary>Démarre le moteur et attend que sa page réponde. Renvoie l'adresse de la page.
        /// En cas d'échec, d'annulation ou de délai dépassé, le moteur est arrêté : jamais de Python orphelin.</summary>
        public async Task<string> Demarrer(Action<string> surLigne, CancellationToken annulation)
        {
            if (!File.Exists(Chemins.Python))
                throw new InvalidOperationException("Le moteur n'est pas installé.");
            for (int essai = 1; ; essai++)
            {
                try
                {
                    return await Essayer(surLigne, annulation);
                }
                catch (PortPris e) when (essai < 3)
                {
                    Journal.Ecrire("Port déjà pris, nouvel essai : " + e.Message);
                    Arreter();
                }
                catch
                {
                    Arreter();
                    throw;
                }
            }
        }

        private static bool SignalePortPris(string lignes) =>
            lignes.Contains("10048") || lignes.Contains("Address already in use", StringComparison.OrdinalIgnoreCase) ||
            lignes.Contains("Cannot find empty port", StringComparison.OrdinalIgnoreCase);

        private async Task<string> Essayer(Action<string> surLigne, CancellationToken annulation)
        {
            arretDemande = false;
            int port = PortLibre();
            string m = Chemins.Moteur;
            Directory.CreateDirectory(Path.Combine(m, "temp", "gradio"));
            Directory.CreateDirectory(Chemins.Journaux);
            var psi = new ProcessStartInfo
            {
                FileName = Chemins.Python,
                Arguments = "-m sosie.app",
                WorkingDirectory = m,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                RedirectStandardInput = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
                StandardInputEncoding = new UTF8Encoding(false),
            };
            // canal de commande : l'icône à côté de l'horloge pilote le moteur (Mode jeu, voix, couper les sons)
            psi.Environment["SOSIE_CONTROLE"] = "1";
            // mêmes réglages que lancer.bat : tout reste dans le dossier du moteur
            psi.Environment["HF_HOME"] = Path.Combine(m, "modeles", "hf");
            psi.Environment["TORCH_HOME"] = Path.Combine(m, "modeles", "torch");
            psi.Environment["TEMP"] = Path.Combine(m, "temp");
            psi.Environment["TMP"] = Path.Combine(m, "temp");
            psi.Environment["GRADIO_TEMP_DIR"] = Path.Combine(m, "temp", "gradio");
            psi.Environment["GRADIO_ANALYTICS_ENABLED"] = "False";
            psi.Environment["SOSIE_PORT"] = port.ToString();
            psi.Environment["PYTHONIOENCODING"] = "utf-8";
            psi.Environment["PYTHONUNBUFFERED"] = "1";
            // un proxy réglé dans Windows ne doit pas intercepter la page locale
            psi.Environment["NO_PROXY"] = "127.0.0.1,localhost";
            psi.Environment["no_proxy"] = "127.0.0.1,localhost";

            var journal = new StreamWriter(Chemins.JournalMoteur, append: false, new UTF8Encoding(false)) { AutoFlush = true };
            journal.WriteLine($"===== Moteur démarré par Sosie {Base.Version} le {DateTime.Now:yyyy-MM-dd HH:mm:ss}, port {port} =====");
            lock (verrouJournal) dernieresLignes.Clear();
            var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
            void Recevoir(string ligne)
            {
                if (ligne == null) return;
                if (ligne.StartsWith(EtatMoteur.Prefixe, StringComparison.Ordinal))
                {
                    // état pour l'icône : ni dans le journal ni à l'écran
                    var etat = EtatMoteur.Lire(ligne.Substring(EtatMoteur.Prefixe.Length));
                    if (etat != null && ReferenceEquals(python, p))
                    {
                        DernierEtat = etat;
                        try { EtatRecu?.Invoke(etat); } catch (Exception e) { Journal.Erreur(e); }
                    }
                    return;
                }
                lock (verrouJournal)
                {
                    try { journal.WriteLine(ligne); } catch { }
                    dernieresLignes.AddLast(ligne);
                    while (dernieresLignes.Count > 40) dernieresLignes.RemoveFirst();
                }
                try { surLigne?.Invoke(ligne); } catch (Exception e) { Journal.Erreur(e); }
            }

            p.OutputDataReceived += (s, e) => Recevoir(e.Data);
            p.ErrorDataReceived += (s, e) => Recevoir(e.Data);
            p.Exited += (s, e) =>
            {
                lock (verrouJournal) { try { journal.Dispose(); } catch { } }
                Journal.Ecrire("Moteur arrêté, code " + SansErreur(() => p.ExitCode));
                if (!arretDemande && ReferenceEquals(python, p)) Arrete?.Invoke(DernieresLignes());
            };
            p.Start();
            TacheCommune.Rattacher(p);
            python = p;
            lock (verrouCommandes)
            {
                commandes = p.StandardInput;
                commandes.AutoFlush = true;
            }
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();

            string adresse = $"http://127.0.0.1:{port}/";
            using var http = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(3) };
            var limite = DateTime.UtcNow.AddMinutes(4);
            while (DateTime.UtcNow < limite)
            {
                annulation.ThrowIfCancellationRequested();
                if (p.HasExited)
                {
                    p.WaitForExit();   // dernières lignes du journal reçues
                    string fin = DernieresLignes();
                    if (SignalePortPris(fin)) throw new PortPris("port " + port);
                    throw new InvalidOperationException("Le moteur de voix s'est arrêté au démarrage.\n\n" + fin);
                }
                try
                {
                    using var r = await http.GetAsync(adresse, annulation);
                    if (r.IsSuccessStatusCode) { Adresse = adresse; return adresse; }
                }
                catch (OperationCanceledException) when (annulation.IsCancellationRequested) { throw; }
                catch { }   // pas encore prêt
                await Task.Delay(700, annulation);
            }
            throw new TimeoutException("Le moteur de voix ne répond pas après 4 minutes.\n\n" + DernieresLignes());
        }

        private static string SansErreur(Func<int> f)
        {
            try { return f().ToString(); } catch { return "?"; }
        }

        public string DernieresLignes()
        {
            lock (verrouJournal) return string.Join(Environment.NewLine, dernieresLignes.TakeLast(15));
        }

        public bool EnMarche
        {
            get { try { return python != null && !python.HasExited; } catch { return false; } }
        }

        /// <summary>Arrête le moteur et tout ce qu'il a lancé (voix en direct, isolation...).</summary>
        public void Arreter()
        {
            arretDemande = true;
            var i = installation;
            if (i != null)
            {
                try { if (!i.HasExited) i.Kill(entireProcessTree: true); } catch (Exception e) { Journal.Erreur(e); }
            }
            var p = python;
            python = null;
            lock (verrouCommandes) commandes = null;
            DernierEtat = new EtatMoteur();
            if (p == null) return;
            try { if (!p.HasExited) { p.Kill(entireProcessTree: true); p.WaitForExit(5000); } }
            catch (Exception e) { Journal.Erreur(e); }
            finally { p.Dispose(); }
        }
    }
}
