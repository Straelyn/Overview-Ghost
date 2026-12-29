# Builds dist\GhostOverview.exe (one file, no console window). Needs: py -m pip install pywebview pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --windowed --name GhostOverview `
  --icon "$PSScriptRoot\icon.ico" `
  --add-data "$PSScriptRoot\index.html;." `
  --add-data "$PSScriptRoot\sounds;sounds" `
  --add-data "$PSScriptRoot\stars.bin;." `
  --distpath dist --workpath build --specpath build `
  "$PSScriptRoot\overlay.py"
