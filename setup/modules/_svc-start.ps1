# _svc-start.ps1 -- register a logon Run entry for a silent .vbs launcher and start it once (R375 fc9d6559).
#   Shared by install.bat and 05-services.bat. ASCII only.
#   Missing / empty / folder path = nothing is registered and nothing is started ([WARN], rc 2).
#   Before this, an unset variable reached wscript as "" and Windows Script Host showed an error dialog.
#   rc: 0 = registered and launcher ended normally, 1 = registration or start failed, 2 = script file unusable
#   The launcher ending normally does not prove that the service itself keeps running.
param(
  [string]$Name = "",
  [string]$Vbs = "",
  [string]$Exe = "wscript.exe",
  [string]$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
)
$ErrorActionPreference = "Stop"
$path = $Vbs.Trim().Trim('"').Trim()
if (-not $Name.Trim() -or -not $path -or -not (Test-Path -LiteralPath $path -PathType Leaf)) {
  Write-Output "[WARN] $Name script file not found - not registered, not started: '$path'"
  exit 2
}
$path = (Get-Item -LiteralPath $path).FullName
$argLine = "//B //NoLogo `"$path`""
$rc = 0
try {
  New-ItemProperty -Path $RunKey -Name $Name -Value "$Exe $argLine" -PropertyType String -Force | Out-Null
  Write-Output "      $Name registered"
} catch {
  Write-Output "[WARN] $Name registration failed: $($_.Exception.Message)"
  $rc = 1
}
try {
  $p = Start-Process -FilePath $Exe -ArgumentList $argLine -WindowStyle Hidden -PassThru
  $null = $p.Handle
} catch {
  Write-Output "[WARN] $Name start failed: $($_.Exception.Message)"
  exit 1
}
if ($p.WaitForExit(10000) -and $p.ExitCode -ne 0) {
  Write-Output "[WARN] $Name launcher ended with code $($p.ExitCode)"
  exit 1
}
Write-Output "      $Name start requested (service itself not verified)"
exit $rc
