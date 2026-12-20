# Sosie : fermeture propre pendant une mise à jour ou une désinstallation (appelé par sosie.nsi).
#   -Dossier : dossier d'installation de Sosie. Seuls Sosie.exe et le Python de CE dossier sont visés.
#   sans -Fermer : code 0 si Sosie tourne, 1 sinon.   avec -Fermer : ferme et attend, code 0 si tout est arrêté.
# Passe par Windows (CIM) : le chemin des programmes est visible même depuis l'installateur 32 bits.
param([Parameter(Mandatory = $true)][string]$Dossier, [switch]$Fermer)
$journal = Join-Path $env:TEMP 'sosie-installation.log'
function Noter($t) { try { Add-Content -LiteralPath $journal -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $t) -Encoding UTF8 } catch { } }
$prefixe = $Dossier.TrimEnd('\') + '\'
# toujours appeler @(Trouver) : un résultat unique serait sinon un objet seul, sans .Count fiable
function Trouver {
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefixe, [StringComparison]::OrdinalIgnoreCase) -and
        @('sosie.exe', 'python.exe', 'pythonw.exe') -contains $_.Name.ToLowerInvariant()
    })
}
$p = @(Trouver)
Noter ("Dossier {0} : {1} processus de Sosie" -f $Dossier, $p.Count)
if (-not $Fermer) { if ($p.Count) { exit 0 } else { exit 1 } }
foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue }
$fin = (Get-Date).AddSeconds(20)
do { Start-Sleep -Milliseconds 300; $p = @(Trouver) } while ($p.Count -and (Get-Date) -lt $fin)
Noter ("Après fermeture : {0} processus restants" -f $p.Count)
if ($p.Count) { exit 1 } else { exit 0 }
