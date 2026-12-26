@echo off
rem Builds the native env server into kart-native\build\ on Windows. Needs one of: clang++ (LLVM), g++ (MinGW-w64)
rem or cl (Visual Studio "x64 Native Tools" prompt). Not run by the author: this project was built and checked on
rem macOS; tell us what the compiler says if this script fails.
rem The floating-point settings are part of the engine: no contraction of a*b+c into a fused multiply-add and no
rem fast-math, so every operation rounds the way the JS engine's does.
setlocal
cd /d "%~dp0"
if not exist build mkdir build
set SRC=src\driving_core.cpp src\driving_tires.cpp src\driving_contact.cpp src\driving_state.cpp src\item_effects.cpp src\world.cpp src\obstacles.cpp src\moving.cpp src\events.cpp src\motion.cpp src\scene.cpp src\env.cpp src\warp.cpp src\traps.cpp src\multi.cpp src\solo.cpp src\rl.cpp src\server.cpp
set OUT=build\kart-native-env.exe

where clang++ >nul 2>nul
if not errorlevel 1 (
  clang++ -std=c++17 -O2 -ffp-contract=off -fno-fast-math -o %OUT%.tmp %SRC% || exit /b 1
  goto done
)
where g++ >nul 2>nul
if not errorlevel 1 (
  g++ -std=c++17 -O2 -ffp-contract=off -fno-fast-math -static -o %OUT%.tmp %SRC% || exit /b 1
  goto done
)
where cl >nul 2>nul
if not errorlevel 1 (
  cl /nologo /utf-8 /std:c++17 /O2 /EHsc /fp:strict /Fe:%OUT%.tmp /Fo:build\ %SRC% || exit /b 1
  goto done
)
echo kart-native: no C++ compiler found. Install LLVM (clang++) or MinGW-w64 (g++), or run this from a Visual Studio x64 prompt. 1>&2
exit /b 1

:done
move /y %OUT%.tmp %OUT% >nul
echo built %OUT%
