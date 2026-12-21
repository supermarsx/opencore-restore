$ErrorActionPreference = 'Stop'
$env:OPENCORE_LIBRARY_ONLY = '1'
. (Join-Path $PSScriptRoot '..\create_usb.ps1')

$testRoot = Join-Path $PSScriptRoot 'test_windows_usb'
$efi = Join-Path $testRoot 'EFI'
$failures = 0

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if ($Condition) {
        Write-Host "[PASS] $Message"
    }
    else {
        Write-Host "[FAIL] $Message"
        $script:failures++
    }
}

try {
    New-Item -ItemType Directory -Force -Path (Join-Path $efi 'BOOT'), (Join-Path $efi 'OC') | Out-Null
    Set-Content -LiteralPath (Join-Path $efi 'BOOT\BOOTx64.efi') -Value 'boot'
    Set-Content -LiteralPath (Join-Path $efi 'OC\OpenCore.efi') -Value 'oc'
    Set-Content -LiteralPath (Join-Path $efi 'OC\config.plist') -Value '<plist version="1.0"><dict/></plist>'

    Assert-True (Test-EfiFolder -Path $efi -Quiet) 'complete EFI passes validation'
    Assert-True ((Resolve-EfiFolder -Path $testRoot) -eq (Resolve-Path $efi).Path) 'parent path resolves to its EFI folder'

    $renamed = Join-Path $testRoot 'known-good-backup'
    Copy-Item -LiteralPath $efi -Destination $renamed -Recurse
    Assert-True (-not (Test-EfiFolder -Path $renamed -Quiet)) 'renamed tree refused before copy or erasure'
    Assert-True ((Select-EfiFolder -InitialPath $testRoot) -eq (Resolve-Path $efi).Path) 'parent wrapper selects its correctly named EFI child'
    Assert-True ((Select-EfiFolder -InitialPath $efi) -eq (Resolve-Path $efi).Path) 'direct EFI folder is accepted'

    # Drive the actual entry point until it rejects the named input and the
    # operator quits. Stub every disk operation even on elevated CI runners.
    $preflightCounters = @{ Disk = 0; Prompts = 0 }
    function Read-Host { $preflightCounters.Prompts++; return 'q' }
    foreach ($cmd in @('Get-Disk','Set-Disk','Get-Partition','Clear-Disk','Initialize-Disk',
                        'New-Partition','Format-Volume','Add-PartitionAccessPath','Get-Volume','mountvol')) {
        Set-Item -Path ("Function:" + $cmd) -Value { $preflightCounters.Disk++; throw 'Unexpected disk operation in preflight' }
    }
    Remove-Item Env:OPENCORE_LIBRARY_ONLY
    try {
        $messages = & (Join-Path $PSScriptRoot '..\create_usb.ps1') -EfiSource $renamed 6>&1 | Out-String
        Assert-True ($LASTEXITCODE -eq 0 -and $messages -match 'renamed backup' -and $messages -match 'Cancelled') 'actual entry point refused the renamed folder before elevation and permitted cancellation'
        Assert-True ($preflightCounters.Prompts -gt 0 -and $preflightCounters.Disk -eq 0) 'zero disk enumeration, format or write commands after refusal'
    }
    finally {
        $env:OPENCORE_LIBRARY_ONLY = '1'
    }

    $manifestBefore = Get-EfiManifest -Path $efi
    Add-Content -LiteralPath (Join-Path $efi 'OC\OpenCore.efi') -Value 'changed'
    $manifestAfter = Get-EfiManifest -Path $efi
    $difference = @(Compare-Object $manifestBefore $manifestAfter -Property RelativePath, Length, Hash)
    Assert-True ($difference.Count -gt 0) 'manifest detects a changed EFI file'

    Remove-Item -LiteralPath (Join-Path $efi 'OC\config.plist')
    Assert-True (-not (Test-EfiFolder -Path $efi -Quiet)) 'missing config.plist fails validation'

    $diskA = [pscustomobject]@{ Number = 3; UniqueId = 'A'; SerialNumber = 'S'; FriendlyName = 'USB'; Size = 1GB; BusType = 'USB' }
    $diskB = [pscustomobject]@{ Number = 3; UniqueId = 'B'; SerialNumber = 'S'; FriendlyName = 'USB'; Size = 1GB; BusType = 'USB' }
    Assert-True ((Get-DiskIdentity $diskA) -ne (Get-DiskIdentity $diskB)) 'disk identity detects device replacement'
}
finally {
    Remove-Item -LiteralPath $testRoot -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item Env:OPENCORE_LIBRARY_ONLY -ErrorAction SilentlyContinue
}

if ($failures -gt 0) {
    throw "$failures PowerShell USB test(s) failed."
}
Write-Host 'All PowerShell USB tests passed.'
