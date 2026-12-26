@echo off
rem Builds the Windows plugin with the Visual Studio C++ tools (run from an "x64 Native Tools" prompt).
cd /d "%~dp0"
set E=..\..\kart-native\src
if not exist ..\Unity\Assets\Plugins\Windows\x86_64 mkdir ..\Unity\Assets\Plugins\Windows\x86_64
if not exist build mkdir build
cl /nologo /I%E% /std:c++17 /O2 /fp:precise /EHsc /utf-8 /LD /Fobuild\ /Fe..\Unity\Assets\Plugins\Windows\x86_64\kartclient.dll ^
  kart_client.cpp %E%\driving_core.cpp %E%\driving_tires.cpp %E%\driving_contact.cpp %E%\driving_state.cpp %E%\item_effects.cpp ^
  %E%\world.cpp %E%\obstacles.cpp %E%\moving.cpp %E%\events.cpp %E%\motion.cpp %E%\scene.cpp %E%\env.cpp %E%\warp.cpp %E%\traps.cpp %E%\multi.cpp %E%\solo.cpp
