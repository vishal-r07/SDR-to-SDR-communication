@echo off
setlocal
set "GRC_EXE="
for %%G in (
    "%CONDA_PREFIX%\Library\bin\gnuradio-companion.exe"
    "%USERPROFILE%\radioconda\Library\bin\gnuradio-companion.exe"
    "C:\radioconda\Library\bin\gnuradio-companion.exe"
    "D:\radioconda\Library\bin\gnuradio-companion.exe"
    "D:\GNURadio\Library\bin\gnuradio-companion.exe"
) do (
    if not defined GRC_EXE if exist "%%~G" (
        set "GRC_EXE=%%~G"
        for %%D in ("%%~dpG..") do set "PATH=%%~fD\bin;%%~fD\..\Scripts;%%~fD\..;%PATH%"
    )
)
if not defined GRC_EXE (
    for /f "delims=" %%G in ('where gnuradio-companion 2^>nul') do (
        if not defined GRC_EXE set "GRC_EXE=%%G"
    )
)
if not defined GRC_EXE (
    echo Could not find gnuradio-companion.exe automatically.
    pause
    exit /b 1
)
start "" "%GRC_EXE%" "%~dp0rx_spectrum.grc"
