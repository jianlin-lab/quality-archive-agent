@echo off
chcp 65001 >nul
where ollama >nul 2>nul
if errorlevel 1 (
 echo 请先安装 Windows Ollama：https://ollama.com/download/windows
 pause
 exit /b 1
)
ollama pull qwen3.5:9b
echo 模型准备完成后，双击可执行程序中的质量档案智能体.exe。
pause
