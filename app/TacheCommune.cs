// Sosie - « tâche » Windows commune : si Sosie.exe se ferme ou plante, Windows arrête aussi le moteur Python
// et l'installation en cours (sinon un Python orphelin garderait le micro et la carte graphique).
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace Sosie
{
    internal static class TacheCommune
    {
        private const int InfoLimitesEtendues = 9;
        private const uint TuerALaFermeture = 0x2000;   // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

        [StructLayout(LayoutKind.Sequential)]
        private struct LimitesDeBase
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct CompteursES
        {
            public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
            public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct LimitesEtendues
        {
            public LimitesDeBase BasicLimitInformation;
            public CompteursES IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr attributs, string nom);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr tache, int classe, ref LimitesEtendues info, int taille);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr tache, IntPtr processus);

        private static IntPtr tache = IntPtr.Zero;
        private static readonly object verrou = new object();

        /// <summary>Rattache un processus à Sosie : il s'arrêtera avec lui. Sans effet si Windows refuse.</summary>
        public static void Rattacher(Process p)
        {
            try
            {
                lock (verrou)
                {
                    if (tache == IntPtr.Zero)
                    {
                        IntPtr t = CreateJobObject(IntPtr.Zero, null);
                        if (t == IntPtr.Zero) return;
                        var info = new LimitesEtendues();
                        info.BasicLimitInformation.LimitFlags = TuerALaFermeture;
                        if (!SetInformationJobObject(t, InfoLimitesEtendues, ref info, Marshal.SizeOf<LimitesEtendues>()))
                        {
                            Journal.Ecrire("Tâche commune refusée par Windows : code " + Marshal.GetLastWin32Error());
                            return;
                        }
                        tache = t;   // jamais fermée : Windows la ferme à la sortie de Sosie.exe, ce qui arrête tout
                    }
                    if (!AssignProcessToJobObject(tache, p.Handle))
                        Journal.Ecrire("Rattachement refusé par Windows : code " + Marshal.GetLastWin32Error());
                }
            }
            catch (Exception e) { Journal.Erreur(e); }
        }
    }
}
