#!/bin/sh
# Túnel dos celulares (09/12/2026). Roda como "tunel" (uid 10022), sem root.
# 1. Gera a chave do servidor na PRIMEIRA vez (volume persistente: os celulares
#    a fixam no preparo — nunca apagar a pasta hostkeys).
# 2. Deixa a parte PÚBLICA na pasta "publico" (a api mostra na tela Celulares).
# 3. Liga a vigia (derruba o celular desativado / com a chave trocada).
# 4. Roda o sshd em primeiro plano (o log vai para o docker logs).
set -eu

CONF=/etc/celulares-tunel/sshd_config
CHAVES=/var/lib/celulares-tunel/hostkeys
PUBLICO=/var/lib/celulares-tunel/publico
HK="$CHAVES/ssh_host_ed25519_key"

if [ ! -s "$HK" ]; then
  if [ ! -w "$CHAVES" ]; then
    echo "celulares_tunel: a pasta $CHAVES não aceita escrita do uid $(id -u)." >&2
    echo "No servidor: install -d -m 0700 -o 10022 -g 10022 data/celulares-tunel/hostkeys" >&2
    exit 1
  fi
  umask 077
  ssh-keygen -q -t ed25519 -N "" -C "davinci-tunel" -f "$HK"
  echo "celulares_tunel: chave do servidor criada agora (celulares preparados antes NÃO a conhecem)." >&2
fi

if [ -w "$PUBLICO" ]; then
  ssh-keygen -y -f "$HK" > "$PUBLICO/.pub.tmp"
  chmod 0644 "$PUBLICO/.pub.tmp"
  mv -f "$PUBLICO/.pub.tmp" "$PUBLICO/ssh_host_ed25519_key.pub"
else
  echo "celulares_tunel: sem escrita em $PUBLICO (a tela não mostrará a chave do servidor)." >&2
fi

if [ ! -r /etc/celulares-tunel/chaves/authorized_keys ]; then
  echo "celulares_tunel: ainda sem authorized_keys (a api grava ao subir); ninguém entra até lá." >&2
fi

/usr/sbin/sshd -t -f "$CONF"
/usr/local/bin/vigia.sh &
exec /usr/sbin/sshd -D -e -f "$CONF"
