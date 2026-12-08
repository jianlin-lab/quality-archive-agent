$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m PyInstaller --noconfirm --clean --onedir --name '质量档案智能体' --collect-all rapidocr_onnxruntime --collect-all onnxruntime --collect-all cv2 --collect-all pyclipper --collect-all shapely --collect-all pymupdf --add-data 'web;web' --add-data 'samples;samples' --add-data 'prompts;prompts' --add-data 'schema.sql;.' app.py
if ($LASTEXITCODE -ne 0) { throw 'Windows build failed' }
