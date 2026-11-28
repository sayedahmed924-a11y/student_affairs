$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "تم إنشاء .env. عدّل SECRET_KEY وكلمة مرور قاعدة البيانات وكلمة مرور المدير قبل التشغيل." -ForegroundColor Yellow
    throw "أوقفنا التشغيل لحمايتك. عدّل ملف .env ثم أعد تشغيل السكربت."
}
if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker Desktop غير مثبت أو غير متاح في PATH." }
if (!(Test-Path ".venv")) { py -3.11 -m venv .venv }
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\pip.exe" install -r requirements.txt
docker compose up -d
Write-Host "انتظار قاعدة البيانات..."
Start-Sleep -Seconds 8
Write-Host "الخادم يعمل على http://0.0.0.0:8000" -ForegroundColor Green
Write-Host "افتح من أجهزة الشبكة: http://IP-OF-SERVER:8000"
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
