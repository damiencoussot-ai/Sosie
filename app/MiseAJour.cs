// Sosie - mise à jour en un clic : Sosie regarde s'il existe une version plus récente sur la page des
// versions (Releases) du dépôt GitHub, la télécharge, vérifie son empreinte SHA-256 puis lance l'installateur.
// Dépôt privé ou pas de connexion : rien ne s'affiche, Sosie marche normalement.
using System.Diagnostics;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.Json;

namespace Sosie
{
    internal sealed class VersionDisponible
    {
        public string Version;
        public string AdresseInstallateur;
        public string AdresseEmpreinte;
        public string NomInstallateur;
    }

    internal static class MiseAJour
    {
        /// <summary>Le dépôt où sont publiées les versions (page « Releases »).</summary>
        public const string Depot = "damiencoussot-ai/Sosie";

        private static HttpClient Client()
        {
            var c = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
            c.DefaultRequestHeaders.UserAgent.ParseAdd("Sosie/" + Base.Version);
            c.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
            return c;
        }

        /// <summary>« 1.10.0 » est plus récent que « 1.9.2 » (comparaison nombre par nombre).</summary>
        public static bool PlusRecente(string candidate, string actuelle)
        {
            static int[] Lire(string v) => (v ?? "").TrimStart('v', 'V').Split('.')
                .Select(x => int.TryParse(new string(x.TakeWhile(char.IsDigit).ToArray()), out int n) ? n : 0)
                .Concat(new[] { 0, 0, 0 }).Take(3).ToArray();
            var a = Lire(candidate);
            var b = Lire(actuelle);
            for (int i = 0; i < 3; i++)
                if (a[i] != b[i]) return a[i] > b[i];
            return false;
        }

        /// <summary>La dernière version publiée si elle est plus récente, sinon null (jamais d'erreur).</summary>
        public static async Task<VersionDisponible> Chercher()
        {
            try
            {
                using var c = Client();
                using var r = await c.GetAsync($"https://api.github.com/repos/{Depot}/releases/latest");
                if (!r.IsSuccessStatusCode) return null;      // dépôt privé, aucune version publiée…
                using var doc = JsonDocument.Parse(await r.Content.ReadAsStringAsync());
                var racine = doc.RootElement;
                string version = racine.GetProperty("tag_name").GetString()?.TrimStart('v', 'V');
                if (string.IsNullOrEmpty(version) || !PlusRecente(version, Base.Version)) return null;
                var dispo = new VersionDisponible { Version = version };
                foreach (var a in racine.GetProperty("assets").EnumerateArray())
                {
                    string nom = a.GetProperty("name").GetString() ?? "";
                    string url = a.GetProperty("browser_download_url").GetString();
                    if (nom.Equals($"Sosie-Setup-{version}.exe", StringComparison.OrdinalIgnoreCase))
                    {
                        dispo.AdresseInstallateur = url;
                        dispo.NomInstallateur = nom;
                    }
                    else if (nom.Equals($"Sosie-Setup-{version}.sha256", StringComparison.OrdinalIgnoreCase))
                        dispo.AdresseEmpreinte = url;
                }
                // sans empreinte, pas d'installation : on ne lance jamais un fichier non vérifié
                return dispo.AdresseInstallateur != null && dispo.AdresseEmpreinte != null ? dispo : null;
            }
            catch (Exception e)
            {
                Journal.Ecrire("Recherche de mise à jour : " + e.Message);
                return null;
            }
        }

        /// <summary>Télécharge, vérifie l'empreinte, renvoie le chemin de l'installateur prêt à lancer.</summary>
        public static async Task<string> Telecharger(VersionDisponible v, IProgress<int> pourcent)
        {
            using var c = Client();
            c.Timeout = TimeSpan.FromMinutes(15);
            string attendue = (await c.GetStringAsync(v.AdresseEmpreinte)).Trim().Split(' ', '\t')[0].ToLowerInvariant();
            if (attendue.Length != 64) throw new InvalidOperationException("Empreinte de la mise à jour illisible.");

            string dossier = Path.Combine(Path.GetTempPath(), "sosie-mise-a-jour");
            Directory.CreateDirectory(dossier);
            string fichier = Path.Combine(dossier, v.NomInstallateur);
            using (var r = await c.GetAsync(v.AdresseInstallateur, HttpCompletionOption.ResponseHeadersRead))
            {
                r.EnsureSuccessStatusCode();
                long total = r.Content.Headers.ContentLength ?? -1;
                await using var source = await r.Content.ReadAsStreamAsync();
                await using var cible = File.Create(fichier);
                var tampon = new byte[1 << 16];
                long lu = 0;
                int n, dernier = -1;
                while ((n = await source.ReadAsync(tampon)) > 0)
                {
                    await cible.WriteAsync(tampon.AsMemory(0, n));
                    lu += n;
                    if (total > 0)
                    {
                        int p = (int)(lu * 100 / total);
                        if (p != dernier) { dernier = p; pourcent?.Report(p); }
                    }
                }
            }
            string obtenue;
            await using (var f = File.OpenRead(fichier))
                obtenue = Convert.ToHexString(await SHA256.HashDataAsync(f)).ToLowerInvariant();
            if (obtenue != attendue)
            {
                File.Delete(fichier);
                throw new InvalidOperationException("Le fichier téléchargé ne correspond pas à l'empreinte publiée : "
                                                    + "mise à jour annulée par sécurité.");
            }
            return fichier;
        }

        /// <summary>Lance l'installateur (il ferme Sosie lui-même, en prévenant, puis le relance à la fin).</summary>
        public static void Installer(string fichier)
        {
            Process.Start(new ProcessStartInfo(fichier) { UseShellExecute = true });
        }
    }
}
