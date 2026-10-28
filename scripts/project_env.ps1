#requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
$projectRoot = [IO.Path]::GetFullPath($projectRoot).TrimEnd([char[]]@([char]92, '/'))
$projectPrefix = $projectRoot + [IO.Path]::DirectorySeparatorChar

function Assert-ProjectComponents {
    param([Parameter(Mandatory = $true)][string]$Candidate)

    $relative = $Candidate.Substring($projectPrefix.Length)
    $componentPath = $projectRoot
    foreach ($segment in ($relative -split '[\\/]')) {
        if (-not $segment) { continue }
        $componentPath = Join-Path -Path $componentPath -ChildPath $segment
        if (Test-Path -LiteralPath $componentPath) {
            $item = Get-Item -LiteralPath $componentPath -Force
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Refusing a symbolic link or junction inside the project path: $componentPath"
            }
        }
    }
}

function Get-ProjectPath {
    param([Parameter(Mandatory = $true)][string]$RelativePath)

    $candidate = [IO.Path]::GetFullPath((Join-Path -Path $projectRoot -ChildPath $RelativePath))
    if (-not $candidate.Equals($projectRoot, [StringComparison]::OrdinalIgnoreCase) -and
        -not $candidate.StartsWith($projectPrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing path outside the project root: $RelativePath"
    }
    Assert-ProjectComponents -Candidate $candidate
    return $candidate
}

$venvPath = Get-ProjectPath -RelativePath '.venv'
$venvPython = Join-Path $venvPath 'Scripts/python.exe'
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw 'The project virtual environment is missing. Run scripts/bootstrap.ps1 first.'
}

$ffmpegRoot = Get-ProjectPath -RelativePath 'tooling/ffmpeg/windows-x86_64'
$bootstrapPath = Get-ProjectPath -RelativePath 'scripts/bootstrap.py'
$ffmpegCandidates = @(Get-ChildItem -LiteralPath $ffmpegRoot -Filter 'ffmpeg.exe' -File -Recurse -ErrorAction SilentlyContinue)
$ffprobeCandidates = @(Get-ChildItem -LiteralPath $ffmpegRoot -Filter 'ffprobe.exe' -File -Recurse -ErrorAction SilentlyContinue)
if ($ffmpegCandidates.Count -ne 1 -or $ffprobeCandidates.Count -ne 1 -or
    $ffmpegCandidates[0].Directory.FullName -ne $ffprobeCandidates[0].Directory.FullName) {
    throw 'The project-local FFmpeg installation is missing or ambiguous. Run scripts/bootstrap.ps1 and inspect tooling/ffmpeg.'
}
foreach ($tool in @($ffmpegCandidates[0], $ffprobeCandidates[0])) {
    Assert-ProjectComponents -Candidate ([IO.Path]::GetFullPath($tool.FullName))
    $item = Get-Item -LiteralPath $tool.FullName -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "Refusing a linked FFmpeg executable: $($tool.FullName)"
    }
}

& $venvPython $bootstrapPath --verify
if ($LASTEXITCODE -ne 0) {
    throw "Project deployment verification failed with exit code $LASTEXITCODE"
}

$cachePaths = @{
    TEMP = 'cache/tmp'
    TMP = 'cache/tmp'
    TMPDIR = 'cache/tmp'
    PIP_CACHE_DIR = 'cache/pip'
    HF_HOME = 'cache/huggingface'
    TORCH_HOME = 'cache/torch'
    XDG_CACHE_HOME = 'cache/xdg'
    PYTHONPYCACHEPREFIX = 'cache/pycache'
}
foreach ($name in $cachePaths.Keys) {
    $cachePath = Get-ProjectPath -RelativePath $cachePaths[$name]
    if (-not (Test-Path -LiteralPath $cachePath -PathType Container)) {
        New-Item -ItemType Directory -Path $cachePath | Out-Null
    }
    Set-Item -Path "Env:$name" -Value $cachePath
}

$env:FFMPEG_BINARY = $ffmpegCandidates[0].FullName
$env:FFPROBE_BINARY = $ffprobeCandidates[0].FullName
$env:VIRTUAL_ENV = $venvPath
$projectPathEntries = @((Join-Path $venvPath 'Scripts'), $ffmpegCandidates[0].Directory.FullName)
$existingPathEntries = @($env:Path -split [IO.Path]::PathSeparator)
$combinedPathEntries = @($projectPathEntries + $existingPathEntries | Select-Object -Unique)
$env:Path = $combinedPathEntries -join [IO.Path]::PathSeparator

Write-Host "Project environment active for this PowerShell process: $projectRoot"
Write-Host "Python: $venvPython"
Write-Host "FFmpeg: $($ffmpegCandidates[0].FullName)"
