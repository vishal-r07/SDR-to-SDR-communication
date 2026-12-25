@echo off
setlocal
set "PY_EXE="
for %%P in (
    "%CONDA_PREFIX%\python.exe"
    "%USERPROFILE%\radioconda\python.exe"
    "%USERPROFILE%\miniforge3\python.exe"
    "%USERPROFILE%\miniconda3\python.exe"
    "C:\radioconda\python.exe"
    "D:\radioconda\python.exe"
    "D:\GNURadio\python.exe"
) do (
    if not defined PY_EXE if exist "%%~P" (
        set "PY_EXE=%%~P"
        for %%D in ("%%~dpP.") do (
            if exist "%%~fD\Library\bin" set "PATH=%%~fD\Library\bin;%%~fD\Scripts;%%~fD;%PATH%"
        )
    )
)
if not defined PY_EXE (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PY_EXE set "PY_EXE=%%P"
    )
)
if not defined PY_EXE (
    echo Could not find Python / Radioconda automatically.
    echo Run from Radioconda Prompt instead.
    pause
    exit /b 1
)

"%PY_EXE%" "%~dp0dashboard.py" --role both --freq 866e6 --tx-gain 35 --rx-gain 35 %*
pause
