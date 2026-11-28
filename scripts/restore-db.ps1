param(
    [Parameter(Mandatory=$true)]
    [string]$BackupFile
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$resolved = Resolve-Path $BackupFile -ErrorAction Stop
if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker غير متاح." }
$container = "studentaffairs-db"
$running = docker inspect -f "{{.State.Running}}" $container 2>$null
if ($LASTEXITCODE -ne 0 -or $running -ne "true") { throw "حاوية قاعدة البيانات غير عاملة." }
Write-Warning "الاستعادة تستبدل محتويات قاعدة البيانات الحالية وقد تفقد التغييرات التي تمت بعد تاريخ النسخة."
$confirm = Read-Host "اكتب RESTORE للتأكيد"
if ($confirm -cne "RESTORE") { throw "تم إلغاء الاستعادة." }
$command = 'docker exec -i ' + $container + ' pg_restore -U studentaffairs -d studentaffairs --clean --if-exists --no-owner < "' + $resolved.Path + '"'
cmd.exe /d /c $command
if ($LASTEXITCODE -ne 0) { throw "فشلت الاستعادة. افحص رسالة pg_restore وقاعدة البيانات." }
Write-Host "اكتملت الاستعادة. أعد تشغيل التطبيق وافحص السجلات." -ForegroundColor Green
