# Puts a MixClip icon on the Desktop and in the Start menu (or takes them away with -Uninstall).
# The icon opens MixClip in its own window, with no black window; see tools\launch.pyw.
#   powershell -ExecutionPolicy Bypass -File tools\install.ps1 [-Uninstall]
param([switch]$Uninstall)
$root = Split-Path $PSScriptRoot -Parent
$places = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $places) {
  $lnk = Join-Path $dir 'MixClip.lnk'
  if ($Uninstall) {
    if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk; "Removed $lnk" }
    continue
  }
  $s = $shell.CreateShortcut($lnk)
  $s.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
  $s.Arguments = '"' + (Join-Path $root 'tools\launch.pyw') + '"'
  $s.WorkingDirectory = $root
  $s.IconLocation = (Join-Path $root 'ui\mixclip.ico') + ',0'
  $s.Description = 'MixClip: clip the drops out of a filmed DJ set'
  $s.Save()
  "Made $lnk"
}
