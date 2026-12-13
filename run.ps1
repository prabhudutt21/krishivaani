Write-Host "Starting KrishiVaani (PS1 Voice Crop-Health Agent)..." -ForegroundColor Green
if (-Not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. Add your GNANI_API_KEY inside .env for live Gnani speech APIs!" -ForegroundColor Yellow
}
& ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
