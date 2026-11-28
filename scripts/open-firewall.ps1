# شغّل PowerShell كمسؤول على جهاز الخادم.
New-NetFirewallRule -DisplayName "Student Affairs Pro LAN" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
Write-Host "تم السماح بالاتصال على المنفذ 8000 ضمن الشبكات الخاصة فقط."
