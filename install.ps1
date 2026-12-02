# Установка плагина в активный профиль Hermes
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$home_ = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $env:LOCALAPPDATA "hermes" }

$dst = Join-Path $home_ "plugins\deepseek-balance-rub"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item -Recurse -Force (Join-Path $here "plugin\*") $dst
Copy-Item -Force (Join-Path $here "balance_rub.py") $dst
Copy-Item -Force (Join-Path $here "balance_watch.py") $dst

$ui = Join-Path $home_ "desktop-plugins\deepseek-balance-rub"
New-Item -ItemType Directory -Force $ui | Out-Null
Copy-Item -Force (Join-Path $here "plugin\desktop\plugin.js") (Join-Path $ui "plugin.js")

Write-Host "Установлено в $dst"
Write-Host "Теперь: hermes plugins enable deepseek-balance-rub  и перезапустите приложение"
