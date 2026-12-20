# Sosie : téléchargement de Seed-VC (voix en direct) ou d'Applio (entraînement des voix),
# version figée, empreinte du contenu vérifiée.
# Appelé par installer.bat. Les chemins arrivent en paramètres : aucun souci avec une apostrophe
# ou un espace dans le nom d'utilisateur Windows.
# L'empreinte porte sur le CONTENU (chaque fichier et son chemin), pas sur le zip lui-même :
# GitHub peut refabriquer l'archive d'un commit, mais les fichiers restent identiques.
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [Parameter(Mandatory = $true)][string]$Empreinte,
    [Parameter(Mandatory = $true)][string]$Temp,
    [Parameter(Mandatory = $true)][string]$Destination,
    [string]$Depot = 'Plachtaa/seed-vc',
    [string]$Nom = 'Seed-VC'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$court = ($Depot -split '/')[1]
$zip = Join-Path $Temp "$court.zip"
$x = Join-Path $Temp "$($court)_x"
$code = 1
try {
    if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force }
    Invoke-WebRequest -UseBasicParsing "https://github.com/$Depot/archive/$Version.zip" -OutFile $zip
    try {
        Expand-Archive -LiteralPath $zip -DestinationPath $x -Force
    }
    catch {
        # Expand-Archive de Windows PowerShell refuse certaines archives : tar (inclus dans Windows 10/11) les ouvre
        if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force }
        New-Item -ItemType Directory -Path $x | Out-Null
        & tar.exe -xf $zip -C $x
        if ($LASTEXITCODE -ne 0) {
            Remove-Item -LiteralPath $x -Recurse -Force
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $x)
        }
    }
    # le zip contient un seul dossier « <dépôt>-<version> »
    $racine = (Get-ChildItem -LiteralPath $x -Directory | Select-Object -First 1).FullName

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
        Write-Output "      [ATTENTION] $Nom téléchargé mais différent de la version attendue : refusé."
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
    Write-Output "      [ATTENTION] Téléchargement de $Nom impossible : $($_.Exception.Message)"
    $code = 1
}
finally {
    Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $x -Recurse -Force -ErrorAction SilentlyContinue
}
exit $code
