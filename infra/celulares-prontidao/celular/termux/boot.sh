#!/data/data/com.termux/files/usr/bin/sh
# DaVinci — celular de prontidão. Instalado como ~/.termux/boot/10-davinci-celular.
# O Termux:Boot roda isto depois de cada reinício. Segura o celular acordado (wake lock,
# necessário mesmo na tomada para o túnel não cair) e sobe o supervisor.
termux-wake-lock
exec /data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/.davinci/supervisor.sh </dev/null >/dev/null 2>&1
