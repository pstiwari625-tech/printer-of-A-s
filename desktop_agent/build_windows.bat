@echo off
echo Installing Windows Print Agent dependencies...
python -m pip install --upgrade pip
pip install -r desktop_agent\requirements.txt pyinstaller
echo Building PrinterOfAs-Agent.exe...
pyinstaller --noconfirm desktop_agent\build_win.spec
echo.
echo Build complete! Find your single-file app at: dist\PrinterOfAs-Agent.exe
pause
