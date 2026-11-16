# 본가 PC 세팅: 가상환경 + 패키지 + 구글 드라이브 데이터 복원
# 실행 (프로젝트 루트에서): powershell -ExecutionPolicy Bypass -File .\scripts\setup_home.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent   # scripts\ 의 상위 = 프로젝트 루트
$crawler = Join-Path $root 'crawler'

# 1) Python 확인
try { $v = & python --version 2>&1; Write-Host "[1/4] $v" }
catch {
    Write-Host "Python이 없어요. 아래 명령으로 설치하고 새 창에서 다시 실행하세요:" -ForegroundColor Red
    Write-Host "  winget install Python.Python.3.12"
    exit 1
}

# 2) 가상환경 (프로젝트 루트에 하나)
Set-Location $root
if (-not (Test-Path '.venv')) { Write-Host "[2/4] .venv 생성"; python -m venv .venv }
else { Write-Host "[2/4] .venv 이미 있음" }
$py = Join-Path $root '.venv\Scripts\python.exe'

# 3) 패키지
Write-Host "[3/4] 패키지 설치"
& $py -m pip install --upgrade pip -q
& $py -m pip install -r requirements.txt

# 4) 데이터 zip 복원 (다운로드 폴더에서 가장 최근 guitar_llm_data_*.zip)
$zip = Get-ChildItem "$env:USERPROFILE\Downloads\guitar_llm_data_*.zip" -ErrorAction SilentlyContinue |
       Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $zip) {
    Write-Host "[4/4] 다운로드 폴더에 guitar_llm_data_*.zip 이 없어서 데이터는 건너뜀" -ForegroundColor Yellow
} else {
    Write-Host "[4/4] $($zip.Name) 압축 해제"
    $tmp = Join-Path $env:TEMP "guitar_llm_unzip"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip.FullName $tmp
    $dataDir = Get-ChildItem $tmp -Directory -Recurse | Where-Object Name -eq 'data' | Select-Object -First 1
    if ($dataDir) {
        New-Item (Join-Path $crawler 'data') -ItemType Directory -Force | Out-Null
        Copy-Item "$($dataDir.FullName)\*" (Join-Path $crawler 'data') -Recurse -Force
        Write-Host "  data -> crawler\data"
    }
    $exports = Join-Path $root 'exports'
    New-Item $exports -ItemType Directory -Force | Out-Null
    Get-ChildItem $tmp -Filter *.xlsx -Recurse | ForEach-Object {
        Copy-Item $_.FullName $exports -Force; Write-Host "  $($_.Name) -> exports"
    }
    Remove-Item $tmp -Recurse -Force
}

Write-Host "`n완료. 확인:" -ForegroundColor Green
& $py -c "import requests, bs4, openpyxl, pyautogui; print('패키지 OK')"
Write-Host "다음부터는 프로젝트 루트에서  .venv\Scripts\activate  후  cd crawler  로 시작하면 돼요."
