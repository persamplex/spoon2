param([string]$ExtensionPath)

$ErrorActionPreference = 'Stop'
if (-not $ExtensionPath) {
    $ExtensionPath = Read-Host 'Enter the existing Spoon2 extension folder'
}
$ExtensionPath = (Resolve-Path -LiteralPath $ExtensionPath -ErrorAction Stop).Path
$manifestFile = Join-Path $ExtensionPath 'manifest.json'
$installed = Get-Content -LiteralPath $manifestFile -Raw | ConvertFrom-Json
if ($installed.name -cne 'Spoon2' -or $installed.manifest_version -ne 3) {
    throw 'Select the original Spoon2 folder containing manifest.json.'
}

$base = 'https://hello.saow.dpdns.org/spoon2/updates'
$release = Invoke-RestMethod -Uri "$base/latest.json"
if ($release.version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$' -or
    $release.file -cne "Spoon2-$($release.version).zip" -or
    $release.sha256 -notmatch '^[a-fA-F0-9]{64}$') {
    throw 'Invalid Spoon2 release metadata.'
}
if ([version]$release.version -le [version]$installed.version) {
    Write-Host "Spoon2 $($installed.version) is current."
    return
}

$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("Spoon2-" + [guid]::NewGuid())
$stage = Join-Path $temp 'stage'
$backup = Join-Path $temp 'backup'
New-Item -ItemType Directory -Path $stage, $backup | Out-Null
$keepBackup = $false
try {
    $zip = Join-Path $temp $release.file
    Invoke-WebRequest -UseBasicParsing -Uri "$base/$($release.file)" -OutFile $zip
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ine $release.sha256) {
        throw 'Spoon2 download failed checksum verification.'
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $names = @($archive.Entries | ForEach-Object { $_.FullName })
        if ($names.Count -eq 0 -or
            ($names | Where-Object { $_ -notmatch '^[a-zA-Z0-9_-]+\.(js|json|css|html|png)$' }) -or
            ($names | Group-Object | Where-Object { $_.Count -gt 1 }) -or
            'manifest.json' -notin $names) {
            throw 'Unexpected files in the Spoon2 package.'
        }
    } finally {
        $archive.Dispose()
    }

    [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $stage)
    $stagedManifest = Join-Path $stage 'manifest.json'
    $updated = Get-Content -LiteralPath $stagedManifest -Raw | ConvertFrom-Json
    if ($updated.name -cne $installed.name -or $updated.manifest_version -ne $installed.manifest_version -or
        $updated.version -cne $release.version -or $updated.PSObject.Properties['key']) {
        throw 'The downloaded manifest does not match the existing Spoon2 install.'
    }
    if ($installed.PSObject.Properties['key']) {
        $updated | Add-Member -NotePropertyName key -NotePropertyValue $installed.key
        [System.IO.File]::WriteAllText($stagedManifest, ($updated | ConvertTo-Json -Depth 20) + [Environment]::NewLine)
    }
    $names = @($names | Where-Object { $_ -ine 'manifest.json' }) + 'manifest.json'
    foreach ($name in $names) {
        $file = Get-Item -LiteralPath (Join-Path $ExtensionPath $name) -ErrorAction SilentlyContinue
        if ($file) {
            if ($file.PSIsContainer -or ($file.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
                throw "Unexpected destination for $name."
            }
            Copy-Item -LiteralPath $file.FullName -Destination (Join-Path $backup $name)
        }
    }

    $changed = [System.Collections.Generic.List[string]]::new()
    try {
        foreach ($name in $names) {
            $changed.Add($name)
            Copy-Item -LiteralPath (Join-Path $stage $name) -Destination (Join-Path $ExtensionPath $name) -Force
        }
    } catch {
        $updateError = $_
        try {
            foreach ($name in $changed) {
                $destination = Join-Path $ExtensionPath $name
                $original = Join-Path $backup $name
                if (Test-Path -LiteralPath $original) {
                    Copy-Item -LiteralPath $original -Destination $destination -Force
                } elseif (Test-Path -LiteralPath $destination) {
                    Remove-Item -LiteralPath $destination
                }
            }
        } catch {
            $keepBackup = $true
            throw "Could not roll back automatically. Original files are in $backup. $updateError"
        }
        throw $updateError
    }
    Write-Host "Spoon2 updated in place to $($updated.version). Reload Spoon2 at chrome://extensions."
} finally {
    if (-not $keepBackup) {
        Remove-Item -LiteralPath $temp -Recurse -Force
    }
}
