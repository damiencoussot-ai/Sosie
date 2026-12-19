# Sosie : téléchargement de Seed-VC (voix en direct), version figée, empreinte du contenu vérifiée.
# Appelé par installer.bat. Les chemins arrivent en paramètres : aucun souci avec une apostrophe
# ou un espace dans le nom d'utilisateur Windows.
# L'empreinte porte sur le CONTENU (chaque fichier et son chemin), pas sur le zip lui-même :
# GitHub peut refabriquer l'archive d'un commit, mais les fichiers restent identiques.
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [Parameter(Mandatory = $true)][string]$Empreinte,
    [Parameter(Mandatory = $true)][string]$Temp,
    [Parameter(Mandatory = $true)][string]$Destination
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$zip = Join-Path $Temp 'seedvc.zip'
$x = Join-Path $Temp 'seedvc_x'
$code = 1
try {
    if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force }
    Invoke-WebRequest -UseBasicParsing "https://github.com/Plachtaa/seed-vc/archive/$Version.zip" -OutFile $zip
    Expand-Archive -LiteralPath $zip -DestinationPath $x -Force
    $racine = (Resolve-Path -LiteralPath (Join-Path $x "seed-vc-$Version")).Path

    $sha = [Security.Cryptography.SHA256]::Create()
    $lignes = [Collections.Generic.List[string]]::new()
    foreach ($f in Get-ChildItem -LiteralPath $racine -Recurse -File -Force) {
        $relatif = $f.FullName.Substring($racine.Length + 1).Replace('\', '/')
        $h = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        $lignes.Add("$relatif`n$h`n")
    }
    $tableau = $lignes.ToArray()
    [Array]::Sort($tableau, [StringComparer]::Ordinal)
    $octets = [Text.Encoding]::UTF8.GetBytes([string]::Concat($tableau))
    $obtenue = ([BitConverter]::ToString($sha.ComputeHash($octets)) -replace '-', '').ToLowerInvariant()
    if ($obtenue -ne $Empreinte.ToLowerInvariant()) {
        Write-Output "      [ATTENTION] Seed-VC téléchargé mais différent de la version attendue : refusé."
        Write-Output "      Empreinte obtenue $obtenue, $($tableau.Count) fichiers."
        $code = 2
    }
    else {
        if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Recurse -Force }
        Move-Item -LiteralPath $racine -Destination $Destination
        Write-Output "      Empreinte vérifiée : $($tableau.Count) fichiers conformes."
        $code = 0
    }
}
catch {
    Write-Output "      [ATTENTION] Téléchargement de Seed-VC impossible : $($_.Exception.Message)"
    $code = 1
}
finally {
    Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $x -Recurse -Force -ErrorAction SilentlyContinue
}
exit $code
