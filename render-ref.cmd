@echo off
setlocal
rem Tela Ref2VA photo-reference render wrapper
rem Usage: render-ref.cmd <prompt_file> [frames] [output.mp4]

if "%~1"=="" (
  echo Usage: render-ref.cmd ^<prompt_file^> [frames] [output.mp4]
  echo Example: render-ref.cmd d:\tela\output\prompt_beach.txt 73 d:\tela\output\ref_test.mp4
  exit /b 1
)

set "PROMPT=%~1"
set "FRAMES=%~2"
if "%FRAMES%"=="" set "FRAMES=73"
set "OUT=%~3"
if "%OUT%"=="" set "OUT=d:\tela\output\ref_%FRAMES%f.mp4"

set "TELA_MODELS=d:\tela\models"
set "TELA_CACHE=d:\tela\cache"
set "TELA_OUTPUT_DIR=d:\tela\output"
set "COMFYUI_MODELS=E:\code\AI\comfyui\ComfyUI-aki-v3\ComfyUI\models"
set "PATH=d:\tela\bin;%PATH%"

set "WINDOW="
if %FRAMES% GTR 141 set "WINDOW=--window-frames 124 --window-overlap 22 --window-blend warmup:4:5 --window-rope local"

d:\tela\bin\tela.exe render ^
  --checkpoint minimax-h3-ref2va-int4.safetensors ^
  --quant dit=w4a8 --quant text=w4a8 --quant vae-video-dec=int8 ^
  --lora pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:branch ^
  --sampler lcm --knots 1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0 --cfg 1.0 ^
  --ref "d:\tela\output\ref_person.jpg:0.92mp" --audio generate --size 0.92mp ^
  --frames %FRAMES% --seed 1489 --spark on --vram-budget 8gb %WINDOW% ^
  --prompt "@%PROMPT%" -o "%OUT%"
