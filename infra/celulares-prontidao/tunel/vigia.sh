#!/bin/sh
# Vigia do túnel (09/12/2026). Roda ao lado do sshd, como "tunel" (o mesmo
# usuário das conexões), e a cada VIGIA_INTERVALO (5 s):
#
# 1. Passa o log do sshd (o entrypoint manda o sshd escrever em $LOG, no /tmp)
#    para o log do contêiner e anota qual chave entrou em cada conexão
#    ("Accepted publickey … from IP port P … SHA256:…", LogLevel VERBOSE).
# 2. Linha que SAIU do authorized_keys (celular desativado ou com a chave
#    trocada na tela Celulares) → derruba a conexão que segura as portas dele.
# 3. Chave copiada (o celular fica sem bloqueio de tela; a chave está no
#    Termux): o servidor aceita a mesma chave duas vezes, e quem tiver a cópia
#    pode ficar esperando a porta do celular soltar para servir uma tela falsa.
#    Por isso:
#    - "sem_tunel": conexão autenticada há VIGIA_PARADA_S (30 s) sem segurar
#      nenhuma porta é derrubada. O celular de verdade nunca fica assim: o ssh
#      dele sai na hora se não consegue as portas (ExitOnForwardFailure).
#    - "duas_conexoes": a mesma chave em duas conexões vivas por duas voltas
#      seguidas → AVISO e derruba as duas.
#    - "disputa": a mesma chave tenta entrar de novo enquanto outra conexão dela
#      segura as portas, e isso continua VIGIA_DISPUTA_S (90 s) depois da 1ª
#      tentativa → AVISO. A queda normal (Wi-Fi → 4G) não chega a isso: o
#      sshd solta a conexão velha em ≤ 60 s (ClientAlive 15 s × 3).
#    O aviso vai para $ALERTAS (pasta "publico", que a api lê): uma linha
#    "<epoch> SHA256:<impressão> <motivo>". A tela Celulares mostra "chave usada
#    em dois lugares" e bloqueia o Abrir daquele celular até alguém conferir.
#
# Acha o processo dono de cada socket pelo /proc (porta/conexão → inode → fd).
# Sem `set -e`: um erro numa volta não pode matar a vigia (o entrypoint ainda a
# religa se cair). Os testes (apps/api/tests/test_celulares.py) rodam UMA volta
# com /proc, log e relógio de mentira (variáveis VIGIA_*).

ARQ="${VIGIA_ARQ:-/etc/celulares-tunel/chaves/authorized_keys}"
PROC="${VIGIA_PROC:-/proc}"
TMP="${VIGIA_TMP:-/tmp}"
LOG="${VIGIA_LOG:-/tmp/sshd.log}"
ALERTAS="${VIGIA_ALERTAS:-/var/lib/celulares-tunel/publico/alertas}"
INTERVALO="${VIGIA_INTERVALO:-5}"
PARADA_S="${VIGIA_PARADA_S:-30}"
DISPUTA_S="${VIGIA_DISPUTA_S:-90}"
# O log do sshd fica num tmpfs pequeno: passou disto, recomeça do zero.
LOG_MAX="${VIGIA_LOG_MAX:-1048576}"
PORTA_SSHD="${VIGIA_PORTA_SSHD:-2222}"

ANTES="$TMP/vigia.antes"
AGORA_ARQ="$TMP/vigia.agora"

agora() {
  if [ -n "${VIGIA_AGORA:-}" ]; then echo "$VIGIA_AGORA"; else date +%s; fi
}

matar() {
  if [ -n "${VIGIA_MATAR:-}" ]; then echo "$1" >> "$VIGIA_MATAR"; else kill "$1" 2>/dev/null; fi
}

ler() {
  if [ -r "$ARQ" ]; then grep -v '^#' "$ARQ" 2>/dev/null; fi
  return 0
}

# Portas (permitlisten) das linhas que saíram do authorized_keys desde a última volta.
portas_que_sairam() {
  ler > "$AGORA_ARQ"
  if ! cmp -s "$ANTES" "$AGORA_ARQ"; then
    # Arquivo novo vazio (ou sumiu): todas as linhas de antes saíram.
    if [ -s "$AGORA_ARQ" ]; then grep -vxF -f "$AGORA_ARQ" "$ANTES"; else cat "$ANTES"; fi |
      grep -o 'permitlisten="0\.0\.0\.0:[0-9]*"' | sed 's/.*:\([0-9]*\)"$/\1/' | tr '\n' ' '
    mv -f "$AGORA_ARQ" "$ANTES"
  fi
  return 0
}

# Linhas novas do log do sshd: vão para o log do contêiner; as de chave aceita
# viram "ip:porta SHA256:…" em $TMP/vigia.novas.
ler_log() {
  : > "$TMP/vigia.novas"
  [ -f "$LOG" ] || return 0
  tam=$(wc -c < "$LOG" | tr -d ' ')
  off=$(cat "$TMP/vigia.off" 2>/dev/null)
  case $off in '' | *[!0-9]*) off=0 ;; esac
  [ "$tam" -lt "$off" ] && off=0
  [ "$tam" -gt "$off" ] || return 0
  usado=$((tam - off))
  tail -c +$((off + 1)) "$LOG" 2>/dev/null | head -c "$usado" > "$TMP/vigia.pedaco"
  # Só linhas inteiras: o pedaço da linha que o sshd ainda escreve fica para a próxima.
  if [ "$(tail -c 1 "$TMP/vigia.pedaco" | wc -l | tr -d ' ')" != 1 ]; then
    resto=$(tail -n 1 "$TMP/vigia.pedaco" | wc -c | tr -d ' ')
    usado=$((usado - resto))
    [ "$usado" -gt 0 ] || return 0
    head -c "$usado" "$TMP/vigia.pedaco" > "$TMP/vigia.pedaco2"
    mv -f "$TMP/vigia.pedaco2" "$TMP/vigia.pedaco"
  fi
  tr -d '\r' < "$TMP/vigia.pedaco" >&2
  sed -n 's|.*Accepted publickey for [^ ]* from \([0-9.]*\) port \([0-9]*\) ssh2: [A-Z0-9-]* \(SHA256:[A-Za-z0-9+/=]*\).*|\1:\2 \3|p' \
    "$TMP/vigia.pedaco" > "$TMP/vigia.novas"
  off=$((off + usado))
  if [ "$off" -gt "$LOG_MAX" ]; then
    : > "$LOG"
    off=0
  fi
  echo "$off" > "$TMP/vigia.off"
  return 0
}

# "pid inode" de todo socket aberto (uma passada pelo /proc).
sockets() {
  : > "$TMP/vigia.socks"
  for fd in "$PROC"/[0-9]*/fd/*; do
    alvo=$(readlink "$fd" 2>/dev/null) || continue
    case $alvo in socket:\[*\]) ;; *) continue ;; esac
    p=${fd#"$PROC"/}
    p=${p%%/*}
    i=${alvo#socket:\[}
    i=${i%\]}
    echo "$p $i" >> "$TMP/vigia.socks"
  done
  return 0
}

# Do /proc/net/tcp: "L <porta> <inode>" (escutando) e "C <ip:porta remota> <inode>"
# (conexão estabelecida na porta do sshd).
tcp() {
  awk -v porta="$PORTA_SSHD" '
    function hx(h,   i, n, c) {
      n = 0; h = toupper(h)
      for (i = 1; i <= length(h); i++) {
        c = index("0123456789ABCDEF", substr(h, i, 1))
        if (!c) return -1
        n = n * 16 + c - 1
      }
      return n
    }
    function ip(h) { return hx(substr(h, 7, 2)) "." hx(substr(h, 5, 2)) "." hx(substr(h, 3, 2)) "." hx(substr(h, 1, 2)) }
    NR > 1 {
      split($2, l, ":"); split($3, r, ":")
      if ($4 == "0A") print "L", hx(l[2]), $10
      else if ($4 == "01" && hx(l[2]) == porta) print "C", ip(r[1]) ":" hx(r[2]), $10
    }' "$PROC/net/tcp" 2>/dev/null > "$TMP/vigia.tcp"
  return 0
}

# Decide o que fazer. Lê os arquivos de estado e escreve os novos + as ações
# ("MATAR <pid> <motivo> <conexão>", "ALERTA <SHA256:…> <motivo>", "LOG <texto>").
decidir() {
  for f in vistas conexoes disputas avisos; do [ -f "$TMP/vigia.$f" ] || : > "$TMP/vigia.$f"; done
  awk -v AGORA="$1" -v SAIRAM="$2" -v INTERVALO="$INTERVALO" -v PARADA_S="$PARADA_S" \
      -v DISPUTA_S="$DISPUTA_S" -v T="$TMP" '
    function matar(c, motivo,   n, ps, j) {
      n = split(dono[vivo[c]], ps, " ")
      for (j = 1; j <= n; j++) if (!((ps[j] " " motivo) in morto)) {
        print "MATAR", ps[j], motivo, c > ACOES; morto[ps[j] " " motivo] = 1
      }
      return n
    }
    function alerta(k, motivo) {
      if ((k " " motivo) in aviso && AGORA - aviso[k " " motivo] < 300) return
      aviso[k " " motivo] = AGORA
      print "ALERTA", k, motivo > ACOES
    }
    BEGIN {
      ACOES = T "/vigia.acoes"
      printf "" > ACOES
      while ((getline ln < (T "/vigia.tcp")) > 0) {
        split(ln, f, " ")
        if (f[1] == "L") { escuta[f[3]] = 1; inode_porta[f[2]] = f[3] }
        else if (f[1] == "C") vivo[f[2]] = f[3]
      }
      while ((getline ln < (T "/vigia.socks")) > 0) {
        split(ln, f, " ")
        dono[f[2]] = dono[f[2]] " " f[1]
        if (f[2] in escuta) segura[f[1]] = 1
      }
      while ((getline ln < (T "/vigia.vistas")) > 0) {
        split(ln, f, " ")
        if ((f[1] in vivo) && vivo[f[1]] == f[2]) primeiro[f[1]] = f[3]
      }
      for (c in vivo) if (!(c in primeiro)) primeiro[c] = AGORA
      while ((getline ln < (T "/vigia.conexoes")) > 0) {
        split(ln, f, " ")
        if (f[1] in vivo) chave[f[1]] = f[2]
      }
      while ((getline ln < (T "/vigia.disputas")) > 0) {
        split(ln, f, " ")
        if ((f[2] in vivo) && AGORA - f[3] < 3600) { dprim[f[1] " " f[2]] = f[3]; davisou[f[1] " " f[2]] = f[4] }
      }
      while ((getline ln < (T "/vigia.avisos")) > 0) {
        split(ln, f, " ")
        if (AGORA - f[3] < 300) aviso[f[1] " " f[2]] = f[3]
      }
      # Chaves que acabaram de entrar.
      while ((getline ln < (T "/vigia.novas")) > 0) {
        split(ln, f, " "); c = f[1]; k = f[2]
        if (k !~ /^SHA256:/) continue
        for (o in chave) if (o != c && chave[o] == k) {
          dk = k " " o
          if (!(dk in dprim)) { dprim[dk] = AGORA; davisou[dk] = 0 }
          else if (AGORA - dprim[dk] >= DISPUTA_S && davisou[dk] == 0) {
            alerta(k, "disputa"); davisou[dk] = 1
            print "LOG a chave " k " tenta entrar de novo há " (AGORA - dprim[dk]) " s enquanto a conexão " o " segura as portas" > ACOES
          }
        }
        if (c in vivo) chave[c] = k
      }
      # Linhas que saíram do authorized_keys: derruba quem segura as portas.
      n = split(SAIRAM, ps, " ")
      for (j = 1; j <= n; j++) {
        p = ps[j]
        if (!(p in inode_porta)) continue
        m = split(dono[inode_porta[p]], qs, " ")
        if (m == 0) { print "LOG a porta " p " saiu do authorized_keys, mas não achei o processo" > ACOES; continue }
        for (i = 1; i <= m; i++) if (!((qs[i] " chave_saiu") in morto)) {
          print "MATAR", qs[i], "chave_saiu", "porta_" p > ACOES; morto[qs[i] " chave_saiu"] = 1
        }
      }
      # A mesma chave em duas conexões vivas por duas voltas seguidas.
      for (c in chave) if (primeiro[c] <= AGORA - INTERVALO) { qtd[chave[c]]++; lista[chave[c]] = lista[chave[c]] " " c }
      for (k in qtd) if (qtd[k] >= 2) {
        alerta(k, "duas_conexoes")
        m = split(lista[k], cs, " ")
        for (i = 1; i <= m; i++) matar(cs[i], "duas_conexoes")
      }
      # Conexão autenticada (passou do LoginGraceTime) sem segurar porta nenhuma.
      for (c in vivo) if (AGORA - primeiro[c] >= PARADA_S) {
        m = split(dono[vivo[c]], qs, " ")
        if (m == 0) continue  # sem acesso ao processo: não decide
        tem = 0
        for (i = 1; i <= m; i++) if (qs[i] in segura) tem = 1
        if (!tem) matar(c, "sem_tunel")
      }
      # Estado para a próxima volta.
      printf "" > (T "/vigia.vistas.novo")
      for (c in vivo) print c, vivo[c], primeiro[c] > (T "/vigia.vistas.novo")
      printf "" > (T "/vigia.conexoes.novo")
      for (c in chave) print c, chave[c] > (T "/vigia.conexoes.novo")
      printf "" > (T "/vigia.disputas.novo")
      for (dk in dprim) print dk, dprim[dk], davisou[dk] > (T "/vigia.disputas.novo")
      printf "" > (T "/vigia.avisos.novo")
      for (a in aviso) print a, aviso[a] > (T "/vigia.avisos.novo")
    }'
  for f in vistas conexoes disputas avisos; do mv -f "$TMP/vigia.$f.novo" "$TMP/vigia.$f" 2>/dev/null; done
  return 0
}

agir() {
  t=$1
  [ -f "$TMP/vigia.acoes" ] || return 0
  while read -r tipo a b c; do
    case $tipo in
      MATAR)
        case $b in
          chave_saiu) echo "celulares_tunel vigia: a porta ${c#porta_} saiu do authorized_keys; derrubando a conexão (pid $a)" >&2 ;;
          sem_tunel) echo "celulares_tunel vigia: conexão $c autenticada sem túnel; derrubando (pid $a)" >&2 ;;
          *) echo "celulares_tunel vigia: conexão $c derrubada ($b, pid $a)" >&2 ;;
        esac
        matar "$a"
        ;;
      ALERTA)
        echo "celulares_tunel vigia: AVISO chave $a usada em dois lugares ($b)" >&2
        if [ -w "$(dirname "$ALERTAS")" ]; then
          { tail -n 499 "$ALERTAS" 2>/dev/null; echo "$t $a $b"; } > "$ALERTAS.tmp" &&
            chmod 0644 "$ALERTAS.tmp" && mv -f "$ALERTAS.tmp" "$ALERTAS"
        fi
        ;;
      LOG)
        echo "celulares_tunel vigia: $a $b $c" >&2
        ;;
    esac
  done < "$TMP/vigia.acoes"
  return 0
}

volta() {
  t=$(agora)
  sairam=$(portas_que_sairam)
  ler_log
  sockets
  tcp
  decidir "$t" "$sairam"
  agir "$t"
}

[ -f "$ANTES" ] || ler > "$ANTES"
if [ "${VIGIA_UMA_VEZ:-}" = 1 ]; then
  volta
  exit 0
fi
while :; do
  sleep "$INTERVALO"
  volta
done
