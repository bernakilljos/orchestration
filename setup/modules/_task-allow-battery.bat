@echo off
REM _task-allow-battery.bat <TaskName>
REM Turns off the schtasks /create defaults "do not start on battery" and "stop when going on battery",
REM and turns on StartWhenAvailable (missed runs execute at the next chance).
REM Why (2026-10-16): Orca_10MinLoop did not run for 2h+ after the laptop was unplugged (DisallowStartIfOnBatteries=True).
REM ASCII only on purpose: cmd reads .bat in the OEM code page and mis-splits UTF-8 Korean comment lines.
REM Exit codes (2026-12-19 R375 65272410): 0 = applied and verified, 1 = set failed, 2 = read-back differs, 3 = task not found.
REM Before: always 0, so a failed setting was silent and the 10-16 battery stall could come back unnoticed.
if "%~1"=="" exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=Get-ScheduledTask -TaskName '%~1' -ErrorAction SilentlyContinue; if(-not $t){exit 3}; try{$s=$t.Settings; $s.DisallowStartIfOnBatteries=$false; $s.StopIfGoingOnBatteries=$false; $s.StartWhenAvailable=$true; Set-ScheduledTask -TaskName '%~1' -Settings $s -ErrorAction Stop | Out-Null}catch{exit 1}; $v=(Get-ScheduledTask -TaskName '%~1' -ErrorAction SilentlyContinue).Settings; if((-not $v) -or $v.DisallowStartIfOnBatteries -or $v.StopIfGoingOnBatteries -or (-not $v.StartWhenAvailable)){exit 2}; exit 0" >nul 2>&1
exit /b %errorlevel%
