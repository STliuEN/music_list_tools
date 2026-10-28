#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$PythonCommand = 'python'
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
$projectRoot = [IO.Path]::GetFullPath($projectRoot).TrimEnd([char[]]@([char]92, '/'))
$projectPrefix = $projectRoot + [IO.Path]::DirectorySeparatorChar
$bootstrapPath = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'bootstrap.py'))
if (-not $bootstrapPath.StartsWith($projectPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Refusing a deployment script outside the project root.'
}

$current = $projectRoot
$relative = $bootstrapPath.Substring($projectPrefix.Length)
foreach ($segment in ($relative -split '[\\/]')) {
    if (-not $segment) { continue }
    $current = Join-Path -Path $current -ChildPath $segment
    if (Test-Path -LiteralPath $current) {
        $item = Get-Item -LiteralPath $current -Force
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing a symbolic link or junction in the deployment script path: $current"
        }
    }
}

$python = Get-Command -Name $PythonCommand -ErrorAction Stop
if (-not $python.Source) {
    throw "The selected Python command has no executable path: $PythonCommand"
}
& $python.Source $bootstrapPath
if ($LASTEXITCODE -ne 0) {
    throw "Project deployment failed with exit code $LASTEXITCODE"
}
