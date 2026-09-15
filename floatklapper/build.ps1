$ErrorActionPreference = "Stop"

# Run from the floatklapper directory:  .\build.ps1
Set-Location $PSScriptRoot

py -m PyInstaller --clean --noconfirm .\FloatKlapper.spec

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Build complete:"
Get-Item .\dist\FloatKlapper.exe |
    Select-Object FullName,
        @{Name="SizeMB";Expression={
            [math]::Round($_.Length / 1MB, 1)
        }}

Write-Host ""
Get-FileHash .\dist\FloatKlapper.exe -Algorithm SHA256
