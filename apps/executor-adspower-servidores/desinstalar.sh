#!/usr/bin/env bash
# Para o serviço. Nada muda no AdsPower nem nos servidores já cadastrados por parar.
set -euo pipefail
PLIST="$HOME/Library/LaunchAgents/com.davinci.adspower-servidores.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "Serviço parado. Perfil novo do AdsPower volta a precisar ser cadastrado à mão em Cadastros."
