#!/bin/bash
# instalar.sh — instala/atualiza a ponte de São Paulo (10/12/2026). Ver README.md.
#
# Roda NO servidor de São Paulo, como root, a partir de uma cópia do repositório
# (pelo menos infra/celulares-prontidao/sp e infra/celulares-prontidao/tunel):
#   sudo bash infra/celulares-prontidao/sp/instalar.sh
#
# Idempotente (rodar de novo a cada mudança do código):
#   1. copia o código para /opt/celulares-sp (sp/ → ./, tunel/ → ./tunel) e grava
#      o docker-compose.override.yml que aponta o build do túnel para ./tunel;
#   2. cria as pastas de dados com dono e modo certos (nunca apaga nada: a pasta
#      hostkeys guarda a chave do servidor que os celulares fixam);
#   3. confere o /opt/celulares-sp/.env (existe, root e modo 600 — acerta se não —,
#      tem DE_URL, SP_TOKEN, ORIGENS e TUNEL_HOST) SEM mostrar os valores; NÃO
#      gera o segredo;
#   4. docker compose up -d --build e docker compose ps.
set -euo pipefail
umask 022

# CELULARES_SP_DESTINO: só para simular a instalação fora do servidor.
DESTINO=${CELULARES_SP_DESTINO:-/opt/celulares-sp}
UID_TUNEL=10022
AQUI=$(cd "$(dirname "$0")" && pwd)

falha() {
  echo "instalar.sh: $*" >&2
  exit 1
}

[ "$(id -u)" = 0 ] || falha "rode como root (sudo bash $0)."
command -v docker > /dev/null || falha "falta o docker."
docker compose version > /dev/null 2>&1 || falha "falta o docker compose (plugin)."

# ── 1. Código ────────────────────────────────────────────────────────────────
if [ "$AQUI" != "$DESTINO" ]; then
  TUNEL=$(cd "$AQUI/../tunel" 2> /dev/null && pwd) ||
    falha "não achei $AQUI/../tunel (copie a pasta infra/celulares-prontidao inteira)."
  for f in docker-compose.yml Caddyfile README.md instalar.sh ponte/Dockerfile \
    ponte/ponte_sp.py ponte/requirements.txt; do
    [ -f "$AQUI/$f" ] || falha "falta $AQUI/$f"
  done
  for f in Dockerfile entrypoint.sh sshd_config vigia.sh; do
    [ -f "$TUNEL/$f" ] || falha "falta $TUNEL/$f"
  done
  install -d -m 0755 "$DESTINO" "$DESTINO/ponte" "$DESTINO/tunel"
  install -m 0644 "$AQUI/docker-compose.yml" "$AQUI/Caddyfile" "$AQUI/README.md" "$DESTINO/"
  install -m 0755 "$AQUI/instalar.sh" "$DESTINO/"
  install -m 0644 "$AQUI/ponte/Dockerfile" "$AQUI/ponte/ponte_sp.py" \
    "$AQUI/ponte/requirements.txt" "$DESTINO/ponte/"
  install -m 0644 "$TUNEL/Dockerfile" "$TUNEL/sshd_config" "$DESTINO/tunel/"
  install -m 0755 "$TUNEL/entrypoint.sh" "$TUNEL/vigia.sh" "$DESTINO/tunel/"
  echo "código copiado para $DESTINO"
else
  echo "rodando de $DESTINO: o código fica como está"
fi
[ -f "$DESTINO/tunel/Dockerfile" ] || falha "falta $DESTINO/tunel (rode a partir do repositório)."

# No repositório o túnel fica em ../tunel (ao lado de sp/); aqui, em ./tunel. O
# compose junta este arquivo sozinho (mesma pasta do docker-compose.yml).
cat > "$DESTINO/docker-compose.override.yml.tmp" << 'EOF'
# Gerado pelo instalar.sh (não editar): no servidor o túnel fica em ./tunel
# (no repositório, ../tunel, ao lado da pasta sp).
services:
  tunel_sp:
    build:
      context: ./tunel
EOF
chmod 0644 "$DESTINO/docker-compose.override.yml.tmp"
mv -f "$DESTINO/docker-compose.override.yml.tmp" "$DESTINO/docker-compose.override.yml"

# ── 2. Pastas de dados ───────────────────────────────────────────────────────
# chaves:   a ponte (10022) grava o authorized_keys; o túnel lê (StrictModes:
#           dono 10022, sem escrita de grupo/outros).
# hostkeys: a chave do servidor do túnel (0700, 10022). NUNCA apagar.
# publico:  a parte pública da chave do servidor e os avisos da vigia (o
#           túnel escreve; a ponte lê, só leitura, e relata à DE).
# caddy:    certificados (root, 0700).
pasta() { # pasta <caminho> <modo> <dono>
  mkdir -p "$1"
  chown "$3" "$1"
  chmod "$2" "$1"
}
pasta "$DESTINO/data" 0755 root:root
pasta "$DESTINO/data/chaves" 0755 "$UID_TUNEL:$UID_TUNEL"
pasta "$DESTINO/data/hostkeys" 0700 "$UID_TUNEL:$UID_TUNEL"
pasta "$DESTINO/data/publico" 0755 "$UID_TUNEL:$UID_TUNEL"
pasta "$DESTINO/data/caddy" 0700 root:root
pasta "$DESTINO/data/caddy/data" 0700 root:root
pasta "$DESTINO/data/caddy/config" 0700 root:root
# O authorized_keys que já estiver lá (de uma volta anterior) fica com o dono certo.
if [ -f "$DESTINO/data/chaves/authorized_keys" ]; then
  chown "$UID_TUNEL:$UID_TUNEL" "$DESTINO/data/chaves/authorized_keys"
  chmod 0644 "$DESTINO/data/chaves/authorized_keys"
fi

# ── 3. .env (sem mostrar valor nenhum) ───────────────────────────────────────
ENV_ARQ="$DESTINO/.env"
[ -f "$ENV_ARQ" ] || falha "falta $ENV_ARQ (modo 600, root) com DE_URL, SP_TOKEN, ORIGENS e TUNEL_HOST — ver README.md."
if [ "$(stat -c '%u %a' "$ENV_ARQ")" != "0 600" ]; then
  chown root:root "$ENV_ARQ"
  chmod 0600 "$ENV_ARQ"
  echo "aviso: $ENV_ARQ estava com outro dono/modo; agora root e 600." >&2
fi
valor_de() { # o valor da variável (só para conferir; nunca mostrar)
  sed -n "s/^$1=//p" "$ENV_ARQ" | tail -n 1 | tr -d '\r'
}
for v in DE_URL SP_TOKEN ORIGENS TUNEL_HOST; do
  [ -n "$(valor_de "$v")" ] || falha "$v vazio ou ausente em $ENV_ARQ."
done
case $(valor_de DE_URL) in https://*) ;; *) falha "DE_URL tem de começar com https://." ;; esac
[ "$(valor_de SP_TOKEN | tr -d '\n' | wc -c)" -ge 32 ] ||
  falha "SP_TOKEN com menos de 32 caracteres (a DE recusa; use o mesmo CELULARES_SP_TOKEN da DE)."
valor_de SP_TOKEN | LC_ALL=C grep -q '^[!-~]*$' ||
  falha "SP_TOKEN com espaço, aspas de outra linha ou caractere fora do ASCII."
[ "$(valor_de TUNEL_HOST)" = tunel_sp ] ||
  echo "aviso: TUNEL_HOST não é tunel_sp (o nome do túnel neste compose)." >&2
echo ".env conferido (valores não mostrados)."

# ── 4. Sobe ──────────────────────────────────────────────────────────────────
cd "$DESTINO"
docker compose up -d --build
docker compose ps
echo
echo "Chave do servidor do túnel SP (os celulares fixam como davinci-tunel-sp):"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  [ -s data/publico/ssh_host_ed25519_key.pub ] && break
  sleep 1
done
if [ -s data/publico/ssh_host_ed25519_key.pub ]; then
  echo "  $DESTINO/data/publico/ssh_host_ed25519_key.pub"
  ssh-keygen -l -f data/publico/ssh_host_ed25519_key.pub 2> /dev/null | sed 's/^/  /' || true
else
  echo "  ainda não apareceu: docker compose logs tunel_sp" >&2
fi
