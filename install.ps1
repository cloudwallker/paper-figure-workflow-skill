<#
Installs only the self-contained Skill. It never copies paper projects or tools.
Updates are backed up; modified installations require -AllowModified.
#>
[CmdletBinding()]
param(
    [string]$Source,
    [string]$Destination,
    [string]$Python = 'python',
    [switch]$Update,
    [switch]$AllowModified,
    [switch]$InstallDependencies
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-Sha256([string]$Path) {
    $algorithm = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}

function Assert-NoReparsePath([string]$Path) {
    $probe = [IO.Path]::GetFullPath($Path)
    while ($probe) {
        if (Test-Path -LiteralPath $probe) {
            $entry = Get-Item -LiteralPath $probe -Force
            if (($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Junctions or symbolic links cannot redirect distribution operations.' }
        }
        $probe = [IO.Path]::GetDirectoryName($probe.TrimEnd([IO.Path]::DirectorySeparatorChar))
    }
}

function Assert-ChildPath([string]$Path, [string]$Parent) {
    $resolvedPath = [IO.Path]::GetFullPath($Path).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $resolvedParent = [IO.Path]::GetFullPath($Parent).TrimEnd([IO.Path]::DirectorySeparatorChar)
    if (-not $resolvedPath.StartsWith($resolvedParent + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing file operation outside the explicitly selected destination.'
    }
    return $resolvedPath
}

function Get-ComparisonPath([string]$Path) {
    # Compare physical Windows paths in one spelling. Resolve-Path preserves
    # 8.3 aliases while .NET expands them; extended namespace prefixes also
    # denote the same ordinary path and must not bypass the source boundary.
    $resolved = [IO.Path]::GetFullPath($Path)
    if ($resolved.StartsWith('\\?\UNC\', [StringComparison]::OrdinalIgnoreCase)) {
        $resolved = '\\' + $resolved.Substring(8)
    } elseif ($resolved.StartsWith('\\?\', [StringComparison]::OrdinalIgnoreCase)) {
        $resolved = $resolved.Substring(4)
    }
    return [IO.Path]::GetFullPath($resolved).TrimEnd([IO.Path]::DirectorySeparatorChar)
}

function Get-SkillFiles([string]$Root) {
    $rootPath = [IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $excluded = @('.git', '.venv', 'venv', '.tools', '.cache', '__pycache__', 'inputs', 'build', 'artifacts', 'projects', 'private', 'sessions', 'logs')
    $rootFiles = @('SKILL.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'README.md', 'requirements.txt', 'requirements-lock.txt', 'requirements-py311-lock.txt', 'requirements-py312-lock.txt', 'distribution-manifest.json')
    $files = [ordered]@{}
    foreach ($file in Get-ChildItem -LiteralPath $rootPath -Recurse -File -Force) {
        $relative = $file.FullName.Substring($rootPath.Length + 1).Replace('\', '/')
        $parts = $relative.Split('/')
        $ignore = $false
        foreach ($part in $parts) { if (($excluded -contains $part.ToLowerInvariant()) -or $part.ToLowerInvariant().StartsWith('.env')) { $ignore = $true } }
        if ($ignore) { continue }
        $allowed = ($parts.Count -eq 1 -and $rootFiles -contains $relative)
        if ($parts.Count -gt 1) {
            $extension = $file.Extension.ToLowerInvariant()
            if ($parts[0] -eq 'scripts' -and $extension -eq '.py') { $allowed = $true }
            if ($parts[0] -eq 'references' -and @('.md', '.json') -contains $extension) { $allowed = $true }
            if ($parts[0] -eq 'schemas' -and $extension -eq '.json') { $allowed = $true }
            if ($parts[0] -eq 'agents' -and @('.yaml', '.yml') -contains $extension) { $allowed = $true }
            if ($parts[0] -eq 'assets' -and @('.json', '.svg', '.drawio', '.png') -contains $extension) { $allowed = $true }
        }
        if (-not $allowed) { continue }
        $null = Assert-ChildPath $file.FullName $rootPath
        $probePath = $file
        while ($probePath.FullName -ne $rootPath) {
            if (($probePath.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Linked distribution files are not supported.' }
            $probePath = Get-Item -LiteralPath (Split-Path -Parent $probePath.FullName) -Force
        }
        $content = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($file.FullName))
        foreach ($pattern in @('-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----', 'gh[pousr]_[A-Za-z0-9]{32,}', 'github_pat_[A-Za-z0-9_]{40,}', 'AKIA[A-Z0-9]{16}', 'sk-(?:proj-)?[A-Za-z0-9_-]{32,}')) {
            if ([regex]::IsMatch($content, $pattern)) { throw "Potential secret in distributable file: $relative (value withheld)." }
        }
        $files[$relative] = @{ sha256 = (Get-Sha256 $file.FullName); size = $file.Length }
    }
    foreach ($required in @('SKILL.md', 'scripts/workflow.py', 'scripts/paperfigure/__init__.py', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'requirements.txt')) {
        if (-not $files.Contains($required)) { throw "Required Skill file is missing: $required" }
    }
    return $files
}

function Get-BackendInventory {
    $result = [ordered]@{ python = @{ status = 'UNAVAILABLE'; version = $null }; packages = @{}; inkscape = @{ status = 'UNAVAILABLE'; version = $null } }
    $probe = @'
import importlib.metadata as m, json, sys
packages = {}
for name in ['matplotlib','numpy','scipy','openpyxl','pillow','python-docx','lxml','svgutils','pypdfium2','pypdf','jsonschema','pyyaml','reportlab','svglib','pandas']:
    try: packages[name] = {'status': 'AVAILABLE', 'version': m.version(name)}
    except m.PackageNotFoundError: packages[name] = {'status': 'UNAVAILABLE', 'version': None}
print(json.dumps({'python': {'status': 'AVAILABLE', 'version': sys.version.split()[0], 'supported': (3,11) <= sys.version_info[:2] <= (3,12)}, 'packages': packages}))
'@
    try {
        $encoded = @(& $Python -X utf8 -c $probe 2>$null) -join "`n"
        if ($LASTEXITCODE -eq 0) { $pythonResult = $encoded | ConvertFrom-Json; $result.python = $pythonResult.python; $result.packages = $pythonResult.packages }
    } catch { }
    $inkscapeCommand = $null
    if ($env:PAPERFIGURE_INKSCAPE -and (Test-Path -LiteralPath $env:PAPERFIGURE_INKSCAPE -PathType Leaf)) { $inkscapeCommand = $env:PAPERFIGURE_INKSCAPE }
    else { $command = Get-Command 'inkscape.com', 'inkscape' -ErrorAction SilentlyContinue | Select-Object -First 1; if ($command) { $inkscapeCommand = $command.Source } }
    if ($inkscapeCommand) {
        try { $inkscapeVersion = @(& $inkscapeCommand --version 2>$null) -join ' '; if ($LASTEXITCODE -eq 0) { $result.inkscape = @{ status = 'AVAILABLE'; version = $inkscapeVersion.Trim() } } } catch { }
    }
    return $result
}

$staging = $null
$backup = $null
$oldMoved = $false
try {
    if (-not $Source) {
        $Source = Join-Path $PSScriptRoot 'skills/paper-figure-workflow'
        if (-not (Test-Path -LiteralPath $Source -PathType Container)) { $Source = Join-Path $PSScriptRoot 'paper-figure-workflow' }
    }
    Assert-NoReparsePath $Source
    $sourcePath = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $Source).ProviderPath).TrimEnd([IO.Path]::DirectorySeparatorChar)
    if (-not $Destination) {
        if ($env:CODEX_HOME) { $Destination = Join-Path $env:CODEX_HOME 'skills' }
        else { $Destination = Join-Path $env:USERPROFILE '.codex/skills' }
    }
    $destinationPath = [IO.Path]::GetFullPath($Destination).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $sourceComparison = Get-ComparisonPath $sourcePath
    $destinationComparison = Get-ComparisonPath $destinationPath
    if ($destinationComparison.Equals($sourceComparison, [StringComparison]::OrdinalIgnoreCase) -or $destinationComparison.StartsWith($sourceComparison + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Destination must be outside the Skill source directory.' }
    Assert-NoReparsePath $destinationPath
    $target = Assert-ChildPath (Join-Path $destinationPath 'paper-figure-workflow') $destinationPath
    Assert-NoReparsePath $target
    $files = Get-SkillFiles $sourcePath
    $sourceManifest = Join-Path $sourcePath 'distribution-manifest.json'
    if (Test-Path -LiteralPath $sourceManifest -PathType Leaf) {
        $manifest = Get-Content -LiteralPath $sourceManifest -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($property in $manifest.files.PSObject.Properties) {
            if (-not $files.Contains($property.Name) -or $files[$property.Name].sha256 -ne $property.Value.sha256) { throw 'The release inventory does not match its distribution manifest.' }
        }
        if (@($manifest.files.PSObject.Properties).Count -ne ($files.Count - 1)) { throw 'The release contains unexpected distributable files.' }
    }
    if (Test-Path -LiteralPath $target) {
        if (-not $Update) { throw 'Skill already exists. Use -Update to retain a backup before replacing it.' }
        $receiptPath = Join-Path $target '.install-receipt.json'
        if (-not (Test-Path -LiteralPath $receiptPath -PathType Leaf)) { throw 'Existing installation has no trusted receipt; it was not modified.' }
        $receipt = Get-Content -LiteralPath $receiptPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($receipt.name -ne 'paper-figure-workflow') { throw 'Existing receipt belongs to another project.' }
        $modified = $false
        foreach ($property in $receipt.files.PSObject.Properties) {
            $checkPath = Assert-ChildPath (Join-Path $target $property.Name) $target
            Assert-NoReparsePath $checkPath
            if (-not (Test-Path -LiteralPath $checkPath -PathType Leaf) -or (Get-Sha256 $checkPath) -ne $property.Value.sha256) { $modified = $true }
        }
        foreach ($file in Get-ChildItem -LiteralPath $target -Recurse -File -Force) {
            $relative = $file.FullName.Substring($target.Length + 1).Replace('\', '/')
            if ($relative -eq '.install-receipt.json' -or $relative.Split('/') -contains '__pycache__' -or $file.Extension -eq '.pyc') { continue }
            if (-not $receipt.files.PSObject.Properties[$relative]) { $modified = $true }
        }
        if ($modified -and -not $AllowModified) { throw 'Local modifications detected. Review them or use -AllowModified to preserve them in the backup.' }
    }
    $null = New-Item -ItemType Directory -Path $destinationPath -Force
    $destinationItem = Get-Item -LiteralPath $destinationPath -Force
    if (($destinationItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Destination junctions or symbolic links are not supported.' }
    $staging = Assert-ChildPath (Join-Path $destinationPath ('.paperfigure-staging-' + [guid]::NewGuid().ToString('N'))) $destinationPath
    $null = New-Item -ItemType Directory -Path $staging
    foreach ($relative in $files.Keys) {
        $sourceFile = Assert-ChildPath (Join-Path $sourcePath $relative) $sourcePath
        $destinationFile = Assert-ChildPath (Join-Path $staging $relative) $staging
        $null = New-Item -ItemType Directory -Path (Split-Path -Parent $destinationFile) -Force
        Copy-Item -LiteralPath $sourceFile -Destination $destinationFile
        if ((Get-Sha256 $destinationFile) -ne $files[$relative].sha256) { throw 'Source changed during installation; installation aborted.' }
    }
    $versionText = Get-Content -LiteralPath (Join-Path $staging 'scripts/paperfigure/__init__.py') -Raw -Encoding UTF8
    $versionMatch = [regex]::Match($versionText, '__version__\s*=\s*["'']([^"'']+)["'']')
    if (-not $versionMatch.Success) { throw 'Skill version metadata is missing.' }
    if ($InstallDependencies) {
        & $Python -m pip install --requirement (Join-Path $staging 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed; existing Skill retained.' }
    }
    $newReceipt = [ordered]@{ schema_version = 1; name = 'paper-figure-workflow'; skill_version = $versionMatch.Groups[1].Value; installed_at = [DateTime]::UtcNow.ToString('o'); files = $files; backends = (Get-BackendInventory) }
    [IO.File]::WriteAllText((Join-Path $staging '.install-receipt.json'), ($newReceipt | ConvertTo-Json -Depth 12), (New-Object Text.UTF8Encoding($false)))
    if (Test-Path -LiteralPath $target) {
        $backupRoot = Assert-ChildPath (Join-Path $destinationPath '.paperfigure-backups') $destinationPath
        Assert-NoReparsePath $backupRoot
        $null = New-Item -ItemType Directory -Path $backupRoot -Force
        $backup = Assert-ChildPath (Join-Path $backupRoot ([DateTime]::UtcNow.ToString('yyyyMMddTHHmmssffff') + '-' + [guid]::NewGuid().ToString('N'))) $destinationPath
        $null = Assert-ChildPath $target $destinationPath
        Move-Item -LiteralPath $target -Destination $backup
        $oldMoved = $true
    }
    $null = Assert-ChildPath $staging $destinationPath
    $null = Assert-ChildPath $target $destinationPath
    Move-Item -LiteralPath $staging -Destination $target
    $staging = $null
    [ordered]@{ status = 'INSTALLED'; path = $target; backup = $backup; version = $newReceipt.skill_version; dependency_install_requested = [bool]$InstallDependencies } | ConvertTo-Json
} catch {
    if ($oldMoved -and $backup -and -not (Test-Path -LiteralPath $target)) {
        $null = Assert-ChildPath $backup $destinationPath
        $null = Assert-ChildPath $target $destinationPath
        Move-Item -LiteralPath $backup -Destination $target
    }
    Write-Error $_.Exception.Message
    exit 1
} finally {
    if ($staging -and (Test-Path -LiteralPath $staging)) {
        $null = Assert-ChildPath $staging $destinationPath
        Remove-Item -LiteralPath $staging -Recurse -Force
    }
}
