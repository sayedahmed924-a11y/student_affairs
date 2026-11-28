param(
    [string]$BackupDirectory = ".backups",
    [int]$KeepDays = 30
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker غير متاح." }
$container = "studentaffairs-db"
$running = docker inspect -f "{{.State.Running}}" $container 2>$null
if ($LASTEXITCODE -ne 0 -or $running -ne "true") { throw "حاوية قاعدة البيانات غير عاملة. شغّل docker compose up -d أولاً." }
$target = Join-Path (Get-Location) $BackupDirectory
New-Item -ItemType Directory -Force -Path $target | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = Join-Path $target "studentaffairs-$stamp.dump"
$command = 'docker exec ' + $container + ' pg_dump -U studentaffairs -d studentaffairs -Fc > "' + $file + '"'
cmd.exe /d /c $command
if ($LASTEXITCODE -ne 0 -or !(Test-Path $file) -or (Get-Item $file).Length -lt 100) {
    Remove-Item $file -Force -ErrorAction SilentlyContinue
    throw "فشل إنشاء النسخة الاحتياطية."
}
$expired = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem $target -Filter "studentaffairs-*.dump" -File | Where-Object { $_.LastWriteTime -lt $expired } | Remove-Item -Force
Write-Host "تم إنشاء النسخة الاحتياطية: $file" -ForegroundColor Green
Write-Host "احتفظ بنسخة إضافية خارج جهاز الخادم."
