$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectRoot

$temporaryRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
$stagingRoot = Join-Path $temporaryRoot (
    "flipkart-printer-build-" + [guid]::NewGuid().ToString("N")
)
New-Item -ItemType Directory -Path $stagingRoot | Out-Null

try {
    python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --name "FlipkartBatchPrinter" `
        --hidden-import win32print `
        --paths $projectRoot `
        --distpath (Join-Path $stagingRoot "dist") `
        --workpath (Join-Path $stagingRoot "build") `
        --specpath $stagingRoot `
        (Join-Path $projectRoot "print_batch_gui.pyw")

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    $builtExecutable = Join-Path $stagingRoot "dist\FlipkartBatchPrinter.exe"
    $destination = Join-Path $projectRoot "dist\FlipkartBatchPrinter.exe"
    New-Item -ItemType Directory -Path (Split-Path $destination -Parent) -Force |
        Out-Null
    Copy-Item -LiteralPath $builtExecutable -Destination $destination -Force
    Write-Host "Built: $destination"
}
finally {
    $resolvedStagingRoot = [System.IO.Path]::GetFullPath($stagingRoot)
    $safeStagingDirectory = (
        $resolvedStagingRoot.StartsWith(
            $temporaryRoot,
            [System.StringComparison]::OrdinalIgnoreCase
        ) -and
        (Split-Path $resolvedStagingRoot -Leaf) -like "flipkart-printer-build-*"
    )
    if ($safeStagingDirectory -and (Test-Path -LiteralPath $resolvedStagingRoot)) {
        try {
            Remove-Item -LiteralPath $resolvedStagingRoot -Recurse -Force
        }
        catch {
            Write-Warning "Could not remove temporary build files: $_"
        }
    }
}
