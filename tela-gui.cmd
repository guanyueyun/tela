@echo off
rem Tela Studio launcher - starts local server and opens browser UI
setlocal
set "TELA_MODELS=d:\tela\models"
set "TELA_CACHE=d:\tela\cache"
set "TELA_OUTPUT_DIR=d:\tela\output"
set "COMFYUI_MODELS=E:\code\AI\comfyui\ComfyUI-aki-v3\ComfyUI\models"
set "PATH=d:\tela\bin;%PATH%"
set "TELA_GUI_OPEN_BROWSER=1"
start "" pyw -3 "d:\tela\ui\server.py"
