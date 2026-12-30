param(
    [string]$Python = 'python',
    [string]$GeckoDriver = "$env:USERPROFILE\.cache\selenium\geckodriver\win64\0.37.1\geckodriver.exe"
)
$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$distRoot = Join-Path $appRoot 'dist'
$releaseRoot = Join-Path $distRoot 'Latch-Auto'
$packageRoot = Join-Path $appRoot 'build\package'
$arguments = @(
    '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
    '--name', 'Latch-Auto', '--distpath', $packageRoot,
    '--workpath', (Join-Path $appRoot 'build'), '--specpath', $appRoot,
    '--add-data', ((Join-Path $appRoot 'latchin_field_schema.json') + ';.'),
    '--collect-submodules', 'selenium.webdriver',
    '--exclude-module', 'PyQt5', '--exclude-module', 'matplotlib',
    '--exclude-module', 'pandas', '--exclude-module', 'IPython',
    (Join-Path $appRoot 'latchin_queue.py')
)
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

# PyInstaller replaces its output folder. Stage generated files separately so
# rebuilding can never remove the user's release workbooks, config or traces.
New-Item -ItemType Directory -Path $releaseRoot -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $packageRoot 'Latch-Auto') | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $releaseRoot -Recurse -Force
}

# Editable files are kept outside _internal. Preserve existing release data on rebuild.
foreach ($name in @('config.json', 'Latchin-input-template.xlsx', 'LATCH DATA (legacy backup).xlsx')) {
    $destination = Join-Path $releaseRoot $name
    if (-not (Test-Path -LiteralPath $destination)) {
        Copy-Item -LiteralPath (Join-Path $appRoot $name) -Destination $destination
    }
}
# Add new routing keys without replacing existing Firefox profile settings.
$sourceConfig = Get-Content -LiteralPath (Join-Path $appRoot 'config.json') -Raw | ConvertFrom-Json
$releaseConfigPath = Join-Path $releaseRoot 'config.json'
$releaseConfig = Get-Content -LiteralPath $releaseConfigPath -Raw | ConvertFrom-Json
foreach ($computer in $sourceConfig.laptops.PSObject.Properties) {
    $releaseComputer = $releaseConfig.laptops.($computer.Name)
    if ($null -ne $releaseComputer -and -not $releaseComputer.PSObject.Properties['latch_data_path']) {
        $releaseComputer | Add-Member -NotePropertyName 'latch_data_path' -NotePropertyValue $computer.Value.latch_data_path
    }
}
$releaseConfigText = $releaseConfig | ConvertTo-Json -Depth 30
[System.IO.File]::WriteAllText($releaseConfigPath, $releaseConfigText, [System.Text.UTF8Encoding]::new($false))
Copy-Item -LiteralPath (Join-Path $appRoot 'DISTRIBUTION.md') -Destination (Join-Path $releaseRoot 'START HERE.md') -Force
New-Item -ItemType Directory -Path (Join-Path $releaseRoot 'run_helpers') -Force | Out-Null
if (-not (Test-Path -LiteralPath $GeckoDriver -PathType Leaf)) {
    throw 'Pass -GeckoDriver with the path to your local geckodriver.exe.'
}
New-Item -ItemType Directory -Path (Join-Path $releaseRoot 'drivers') -Force | Out-Null
Copy-Item -LiteralPath $GeckoDriver -Destination (Join-Path $releaseRoot 'drivers\geckodriver.exe') -Force
Write-Output "Built: $(Join-Path $releaseRoot 'Latch-Auto.exe')"
