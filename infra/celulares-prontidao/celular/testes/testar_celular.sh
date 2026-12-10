#!/bin/bash
# Testes do lado do celular, rodando no Mac (bash 3.2), sem celular e sem servidor.
#
#   testes/testar_celular.sh            controle.sh com "am" e /proc/net falsos,
#                                       supervisor --conferir/--mostrar-ssh (com e sem o
#                                       túnel de São Paulo), supervisor rodando com ssh/socat
#                                       falsos, ajuda_preparo.py (inclusive o leitor de quem a
#                                       VPN do Hiddify leva, o vpn-apps)
#   testes/testar_celular.sh --com-sshd também sobe um sshd descartável em 127.0.0.1 e testa
#                                       o comando ssh do supervisor (chave fixa, -R permitido
#                                       e -R recusado) e o de São Paulo (só a tela)
#   APKS_TESTE=pasta                    confere também os APKs reais que estiverem na pasta
#
# Tudo fica numa pasta temporária apagada no fim.
set -u

AQUI=$(cd "$(dirname "$0")/.." && pwd)
COM_SSHD=0
[ "${1:-}" = --com-sshd ] && COM_SSHD=1

T=$(mktemp -d "${TMPDIR:-/tmp}/dvcel-teste.XXXXXX")
PIDS=()
encerrar() {
    local i
    # do último para o primeiro: clientes ssh antes do sshd (a sessão aberta segura a porta)
    for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do
        kill "${PIDS[$i]}" 2>/dev/null
        wait "${PIDS[$i]}" 2>/dev/null
    done
    [ -f "$T/fake/srv.pid" ] && kill "$(cat "$T/fake/srv.pid")" 2>/dev/null
    pkill -f -- "$T/" 2>/dev/null # rede de segurança: qualquer processo deste teste
    rm -rf "$T"
}
trap encerrar EXIT

FALHAS=0
TOTAL=0
ok() { TOTAL=$((TOTAL + 1)); printf '  ok   %s\n' "$1"; }
ruim() { TOTAL=$((TOTAL + 1)); FALHAS=$((FALHAS + 1)); printf '  FALHA %s\n' "$1"; }
igual() { # igual <nome> <esperado> <obtido>
    if [ "$2" = "$3" ]; then ok "$1"; else ruim "$1 (esperado [$2], veio [$3])"; fi
}
contem() { # contem <nome> <trecho> <texto>
    case $3 in *"$2"*) ok "$1" ;; *) ruim "$1 (faltou [$2])" ;; esac
}

porta_livre() { python3 -I -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }

# ------------------------------------------------------------ ambiente falso

mkdir -p "$T/dv" "$T/fake/proc"
FAKE=$T/fake
export DV_DIR=$T/dv
export DV_AM=$FAKE/am
export DV_PROC_NET=$FAKE/proc
DV_VNC_PORTA=$(porta_livre)
export DV_VNC_PORTA
export DV_ESPERA_LIGAR=12 DV_ESPERA_PARAR=8 DV_TEMPO_LEITURA=2
export FAKE

cat >"$FAKE/rfb.py" <<'EOF'
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1])))
s.listen(5)
while True:
    c, _ = s.accept()
    try:
        c.sendall(sys.argv[2].encode() + b"\n")
    finally:
        c.close()
EOF

cat >"$FAKE/am" <<'EOF'
#!/bin/bash
# "am" falso: anota a chamada e imita o droidVNC-NG
printf '%s\n' "$*" >>"$FAKE/am.log"
modo=${FAKE_MODO:-normal}
cab='  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid'
case "$*" in
*ACTION_START*)
    [ "$modo" = mudo ] && exit 0
    python3 -I "$FAKE/rfb.py" "$DV_VNC_PORTA" "RFB 003.008" >/dev/null 2>&1 &
    echo $! >"$FAKE/srv.pid"
    if [ "$modo" != semproc ]; then
        ender=0100007F
        [ "$modo" = exposto ] && ender=00000000
        hex=$(printf '%04X' "$DV_VNC_PORTA")
        printf '%s\n   0: %s:%s 00000000:0000 0A 00000000:00000000 00:00000000 00000000 10123\n' \
            "$cab" "$ender" "$hex" >"$FAKE/proc/tcp"
    fi
    sleep 0.3
    ;;
*ACTION_STOP*)
    [ -f "$FAKE/srv.pid" ] && kill "$(cat "$FAKE/srv.pid")" 2>/dev/null
    rm -f "$FAKE/srv.pid"
    [ "$modo" != semproc ] && printf '%s\n' "$cab" >"$FAKE/proc/tcp"
    ;;
esac
echo "Starting service: Intent { cmp=net.christianbeier.droidvnc_ng/.MainService (has extras) }"
EOF
chmod 700 "$FAKE/am"
printf '  sl  local_address rem_address   st\n' >"$FAKE/proc/tcp"

escrever_config() { # escrever_config <id> [host] [porta] [usuario]
    printf 'id=%s\nporta_vnc=%s\nporta_ctl=%s\ntunel_host=%s\ntunel_porta=%s\ntunel_usuario=%s\nmax_sessao_min=30\n' \
        "$1" "$((15900 + $1))" "$((16900 + $1))" "${2:-app.hadken.com}" "${3:-2222}" "${4:-tunel}" >"$DV_DIR/celular.conf"
}
escrever_config 7
printf 'chave_acesso=0123456789abcdef0123456789abcdef\nsenha_vnc=Ab3dE6gH\n' >"$DV_DIR/segredos"
chmod 600 "$DV_DIR/segredos"

pedir() { printf '%b' "$1" | bash "$AQUI/termux/controle.sh"; }
n_start() { if [ -f "$FAKE/am.log" ]; then grep -c ACTION_START "$FAKE/am.log"; else echo 0; fi; }
n_stop() { if [ -f "$FAKE/am.log" ]; then grep -c ACTION_STOP "$FAKE/am.log"; else echo 0; fi; }
zerar() {
    [ -f "$FAKE/srv.pid" ] && kill "$(cat "$FAKE/srv.pid")" 2>/dev/null
    rm -f "$FAKE/srv.pid" "$FAKE/am.log" "$DV_DIR/run/vnc_ligado_em"
    rmdir "$DV_DIR/run/trava" 2>/dev/null
    printf '  sl  local_address rem_address   st\n' >"$FAKE/proc/tcp"
    sleep 0.2
}

# ------------------------------------------------------------ sintaxe

echo "== sintaxe"
for f in "$AQUI"/preparar_celular.sh "$AQUI"/baixar_apks.sh "$AQUI"/termux/*.sh "$AQUI"/testes/*.sh; do
    if bash -n "$f" 2>"$T/err"; then ok "bash -n $(basename "$f")"; else ruim "bash -n $(basename "$f"): $(cat "$T/err")"; fi
done
if sh -n "$AQUI/termux/boot.sh"; then ok "sh -n boot.sh"; else ruim "sh -n boot.sh"; fi
if python3 -I -m py_compile "$AQUI/ajuda_preparo.py" 2>"$T/err"; then ok "py_compile ajuda_preparo.py"; else ruim "py_compile: $(cat "$T/err")"; fi
find "$AQUI" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null

# ------------------------------------------------------------ pedidos recusados

echo "== controle: só start/stop/status"
zerar
igual "linha vazia" "erro comando_invalido" "$(pedir '\n')"
igual "maiúsculas" "erro comando_invalido" "$(pedir 'START\n')"
igual "com argumento" "erro comando_invalido" "$(pedir 'start now\n')"
igual "com ;" "erro comando_invalido" "$(pedir 'status;id\n')"
igual "com \$( )" "erro comando_invalido" "$(pedir '$(id)\n')"
igual "comprido" "erro comando_invalido" "$(pedir "$(printf 'a%.0s' $(seq 1 100))\n")"
igual "com byte zero" "erro comando_invalido" "$(pedir 'sta\0tus\n' 2>/dev/null)"
igual "status com espaço" "erro comando_invalido" "$(pedir ' status\n')"
igual "am nunca chamado" "0 0" "$(n_start) $(n_stop)"
igual "sem nada (tempo)" "erro tempo" "$( (sleep 4) | DV_TEMPO_LEITURA=1 bash "$AQUI/termux/controle.sh")"
igual "status sem \\\\n no fim (EOF)" "ok desligado" "$(pedir 'status')"
igual "status com \\\\r\\\\n" "ok desligado" "$(pedir 'status\r\n')"

echo "== controle: arquivos ruins"
cp "$DV_DIR/segredos" "$T/segredos.bom"
printf 'chave_acesso=curta\nsenha_vnc=Ab3dE6gH\n' >"$DV_DIR/segredos"
igual "chave de acesso inválida" "erro sem_chave" "$(pedir 'status\n')"
printf 'chave_acesso=0123456789abcdef0123456789abcdef\nsenha_vnc=Ab3dE6gH\nextra=1\n' >"$DV_DIR/segredos"
igual "campo extra nos segredos" "erro sem_chave" "$(pedir 'status\n')"
rm -f "$DV_DIR/segredos"
igual "sem segredos" "erro sem_chave" "$(pedir 'start\n')"
cp "$T/segredos.bom" "$DV_DIR/segredos"
printf 'id=7\nporta_vnc=15908\nporta_ctl=16907\ntunel_host=app.hadken.com\ntunel_porta=2222\ntunel_usuario=tunel\nmax_sessao_min=30\n' >"$DV_DIR/celular.conf"
igual "porta da tela fora da regra 15900+id" "erro config" "$(pedir 'status\n')"
escrever_config 7 'app.hadken.com;rm'
igual "host com ;" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'comando=rm -rf /\n' >>"$DV_DIR/celular.conf"
igual "chave desconhecida na config" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_host=tela-sp.hadken.com\n' >>"$DV_DIR/celular.conf"
igual "sp_host sem sp_porta" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_porta=2222\n' >>"$DV_DIR/celular.conf"
igual "sp_porta sem sp_host" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_host=tela-sp.hadken.com;rm\nsp_porta=2222\n' >>"$DV_DIR/celular.conf"
igual "sp_host com ;" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_host=tela-sp.hadken.com\nsp_porta=70000\n' >>"$DV_DIR/celular.conf"
igual "sp_porta fora do limite" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_host=app.hadken.com\nsp_porta=2222\n' >>"$DV_DIR/celular.conf"
igual "São Paulo igual à Alemanha" "erro config" "$(pedir 'status\n')"
escrever_config 7
printf 'sp_host=tela-sp.hadken.com\nsp_porta=2222\n' >>"$DV_DIR/celular.conf"
igual "com São Paulo o controle responde" "ok desligado" "$(pedir 'status\n')"
escrever_config 7
igual "am nunca chamado com arquivo ruim" "0 0" "$(n_start) $(n_stop)"

echo "== controle: liga e para"
zerar
igual "status inicial" "ok desligado" "$(pedir 'status\n')"
igual "start" "ok ligado" "$(pedir 'start\n')"
igual "1 pedido de START" "1" "$(n_start)"
contem "START com interface lo" "EXTRA_INTERFACE lo" "$(cat "$FAKE/am.log")"
contem "START com senha" "EXTRA_PASSWORD Ab3dE6gH" "$(cat "$FAKE/am.log")"
contem "START com chave de acesso" "EXTRA_ACCESS_KEY 0123456789abcdef0123456789abcdef" "$(cat "$FAKE/am.log")"
contem "START sem transferência de arquivo" "EXTRA_FILE_TRANSFER false" "$(cat "$FAKE/am.log")"
igual "start de novo (já ligada)" "ok ligado" "$(pedir 'start\n')"
igual "não mandou START duas vezes" "1" "$(n_start)"
igual "status ligada" "ok ligado" "$(pedir 'status\n')"
igual "stop" "ok desligado" "$(pedir 'stop\n')"
igual "status depois do stop" "ok desligado" "$(pedir 'status\n')"
igual "stop com ela parada" "ok desligado" "$(pedir 'stop\n')"
if grep -q "Ab3dE6gH\|0123456789abcdef0123456789abcdef" "$DV_DIR"/log/*.log 2>/dev/null; then
    ruim "segredo apareceu no log"
else
    ok "nenhum segredo no log"
fi

echo "== controle: tela escutando fora do celular"
zerar
igual "start exposto" "erro exposto" "$(FAKE_MODO=exposto pedir 'start\n')"
igual "mandou STOP ao ver exposta" "1" "$(n_stop)"
zerar
FAKE_MODO=exposto "$DV_AM" startservice x.ACTION_START >/dev/null
igual "status exposto" "erro exposto" "$(FAKE_MODO=exposto pedir 'status\n')"
igual "status exposto mandou STOP" "1" "$(n_stop)"

echo "== controle: sem /proc/net (cai na sonda)"
zerar
igual "start sem proc" "ok ligado" "$(DV_PROC_NET=$FAKE/nao_existe FAKE_MODO=semproc pedir 'start\n')"
igual "status sem proc (marca + sonda)" "ok ligado" "$(DV_PROC_NET=$FAKE/nao_existe FAKE_MODO=semproc pedir 'status\n')"
igual "stop sem proc" "ok desligado" "$(DV_PROC_NET=$FAKE/nao_existe FAKE_MODO=semproc pedir 'stop\n')"
igual "status sem proc depois" "ok desligado" "$(DV_PROC_NET=$FAKE/nao_existe FAKE_MODO=semproc pedir 'status\n')"

echo "== controle: a tela não liga"
zerar
igual "start sem resposta do app" "erro nao_ligou" "$(FAKE_MODO=mudo DV_ESPERA_LIGAR=4 pedir 'start\n')"
igual "desfez com STOP" "1" "$(n_stop)"
igual "sem marca de ligada" "nao" "$([ -f "$DV_DIR/run/vnc_ligado_em" ] && echo sim || echo nao)"

echo "== controle: trava"
zerar
mkdir -p "$DV_DIR/run/trava"
igual "outro pedido em andamento" "erro ocupado" "$( (
    . "$AQUI/termux/comum.sh"
    trava_pegar() { return 1; }
    carregar_config && carregar_segredos && acao_ligar
))"
rmdir "$DV_DIR/run/trava"

echo "== vigia"
zerar
pedir 'start\n' >/dev/null
echo $(($(date +%s) - 3600)) >"$DV_DIR/run/vnc_ligado_em"
(
    . "$AQUI/termux/comum.sh"
    carregar_config && carregar_segredos && MAX_SESSAO_MIN=30 vigiar_tela
)
igual "vigia parou a tela depois do tempo máximo" "1" "$(n_stop)"
igual "status depois do vigia" "ok desligado" "$(pedir 'status\n')"
zerar
FAKE_MODO=exposto "$DV_AM" startservice x.ACTION_START >/dev/null
(
    . "$AQUI/termux/comum.sh"
    carregar_config && carregar_segredos && vigiar_tela
)
igual "vigia parou a tela exposta" "1" "$(n_stop)"
zerar

echo "== supervisor"
mkdir -p "$DV_DIR"
ssh-keygen -q -t ed25519 -N "" -C davinci-celular-7 -f "$DV_DIR/id_ed25519"
ssh-keygen -q -t ed25519 -N "" -f "$T/host_ed25519"
printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/host_ed25519.pub")" >"$DV_DIR/known_hosts"
cp "$AQUI/termux/comum.sh" "$AQUI/termux/controle.sh" "$AQUI/termux/supervisor.sh" "$DV_DIR/"
contem "--conferir" "ok: celular 7" "$(bash "$DV_DIR/supervisor.sh" --conferir)"
cmd=$(bash "$DV_DIR/supervisor.sh" --mostrar-ssh)
contem "ssh: -R da tela" "-R 0.0.0.0:15907:127.0.0.1:$DV_VNC_PORTA" "$cmd"
contem "ssh: -R do controle" "-R 0.0.0.0:16907:127.0.0.1:5901" "$cmd"
contem "ssh: chave fixa" "StrictHostKeyChecking=yes" "$cmd"
contem "ssh: alias da chave" "HostKeyAlias=davinci-tunel" "$cmd"
contem "ssh: só ed25519" "HostKeyAlgorithms=ssh-ed25519" "$cmd"
contem "ssh: cai se o -R for recusado" "ExitOnForwardFailure=yes" "$cmd"
contem "ssh: ignora ~/.ssh/config" "-F /dev/null" "$cmd"
contem "ssh: usuário e porta" "-p 2222" "$cmd"
contem "ssh: destino" "tunel@app.hadken.com" "$cmd"
printf 'davinci-tunel ssh-rsa AAAA\n' >"$DV_DIR/known_hosts.ruim"
mv "$DV_DIR/known_hosts" "$DV_DIR/known_hosts.bom"
mv "$DV_DIR/known_hosts.ruim" "$DV_DIR/known_hosts"
contem "--conferir recusa known_hosts sem ed25519" "known_hosts sem a chave fixa" "$(bash "$DV_DIR/supervisor.sh" --conferir)"
mv -f "$DV_DIR/known_hosts.bom" "$DV_DIR/known_hosts"
contem "--parar sem supervisor" "não está rodando" "$(bash "$DV_DIR/supervisor.sh" --parar)"
igual "sem São Paulo: --mostrar-ssh com 1 linha" "1" "$(printf '%s\n' "$cmd" | grep -c .)"

echo "== supervisor: túnel de São Paulo (só a tela)"
ssh-keygen -q -t ed25519 -N "" -f "$T/host_sp_ed25519"
cp "$DV_DIR/known_hosts" "$T/known_hosts.so_de"
printf 'davinci-tunel-sp %s\n' "$(awk '{print $1" "$2}' "$T/host_sp_ed25519.pub")" >>"$DV_DIR/known_hosts"
printf 'sp_host=tela-sp.hadken.com\nsp_porta=2222\n' >>"$DV_DIR/celular.conf"
conf=$(bash "$DV_DIR/supervisor.sh" --conferir)
contem "--conferir: Alemanha" "ok: celular 7, túnel tunel@app.hadken.com:2222" "$conf"
contem "--conferir: São Paulo" "ok: São Paulo tunel@tela-sp.hadken.com:2222, porta 15907 (só a tela)" "$conf"
cmd2=$(bash "$DV_DIR/supervisor.sh" --mostrar-ssh)
igual "--mostrar-ssh com 2 linhas" "2" "$(printf '%s\n' "$cmd2" | grep -c .)"
igual "o da Alemanha não mudou" "$cmd" "$(printf '%s\n' "$cmd2" | sed -n 1p)"
sp=$(printf '%s\n' "$cmd2" | sed -n 2p)
contem "SP: só a tela" "-R 0.0.0.0:15907:127.0.0.1:$DV_VNC_PORTA tunel@tela-sp.hadken.com" "$sp"
case $sp in *16907* | *127.0.0.1:5901*) ruim "SP: levou o controle" ;; *) ok "SP: sem o controle" ;; esac
contem "SP: chave fixa de lá" "HostKeyAlias=davinci-tunel-sp -o" "$sp"
contem "SP: mesma chave do celular" "-i $DV_DIR/id_ed25519" "$sp"
contem "SP: cai se o -R for recusado" "ExitOnForwardFailure=yes" "$sp"
contem "SP: porta" "-p 2222" "$sp"
cp "$T/known_hosts.so_de" "$DV_DIR/known_hosts"
contem "--conferir recusa São Paulo sem a chave de lá" "sem a chave fixa do servidor de São Paulo" "$(bash "$DV_DIR/supervisor.sh" --conferir)"
printf 'davinci-tunel-sp %s\n' "$(awk '{print $1" "$2}' "$T/host_sp_ed25519.pub")" >>"$DV_DIR/known_hosts"

echo "== supervisor: cada ssh só pelo seu pidfile"
# /proc falso: dois processos de verdade (sleep, fora deste shell para não virarem
# zumbis), com o comando de um ssh da Alemanha e de um de São Paulo
PROC=$T/proc_falso
mkdir -p "$PROC" "$DV_DIR/run"
solto() { (sleep 300 </dev/null >/dev/null 2>&1 & echo $!); }
vivo() { kill -0 "$1" 2>/dev/null && echo vivo || echo morto; }
comando_falso() { # comando_falso <pid> <apelido>
    mkdir -p "$PROC/$1"
    printf 'ssh\0-N\0-o\0HostKeyAlias=%s\0-o\0HostKeyAlgorithms=ssh-ed25519\0tunel@x\0' "$2" >"$PROC/$1/cmdline"
}
supervisor_falso() { # um "supervisor" vivo, para o --parar chegar a limpar os ssh
    local p
    p=$(solto)
    PIDS+=("$p")
    mkdir -p "$PROC/$p"
    printf 'bash\0%s\0' "$DV_DIR/supervisor.sh" >"$PROC/$p/cmdline"
    echo "$p" >"$DV_DIR/run/supervisor.pid"
}
p_de=$(solto)
p_sp=$(solto)
PIDS+=("$p_de" "$p_sp")
comando_falso "$p_de" davinci-tunel
comando_falso "$p_sp" davinci-tunel-sp
# pidfiles trocados (pid reusado): ninguém pode morrer
echo "$p_sp" >"$DV_DIR/run/ssh.pid"
echo "$p_de" >"$DV_DIR/run/ssh_sp.pid"
supervisor_falso
DV_PROC=$PROC bash "$DV_DIR/supervisor.sh" --parar >/dev/null
igual "ssh.pid com o pid do ssh de SP: não mata" "vivo vivo" "$(vivo "$p_de") $(vivo "$p_sp")"
igual "pidfiles apagados" "nao nao" "$([ -e "$DV_DIR/run/ssh.pid" ] && echo sim || echo nao) $([ -e "$DV_DIR/run/ssh_sp.pid" ] && echo sim || echo nao)"
# cada um no seu: os dois morrem
echo "$p_de" >"$DV_DIR/run/ssh.pid"
echo "$p_sp" >"$DV_DIR/run/ssh_sp.pid"
supervisor_falso
DV_PROC=$PROC bash "$DV_DIR/supervisor.sh" --parar >/dev/null
sleep 0.3
igual "--parar mata o ssh da Alemanha e o de São Paulo" "morto morto" "$(vivo "$p_de") $(vivo "$p_sp")"

echo "== supervisor rodando (ssh e socat falsos)"
cat >"$FAKE/ssh" <<'EOF'
#!/bin/bash
printf '%s\n' "$*" >>"$FAKE/ssh.log"
exec sleep 300
EOF
cat >"$FAKE/socat" <<'EOF'
#!/bin/bash
exec sleep 300
EOF
chmod 700 "$FAKE/ssh" "$FAKE/socat"
rodar_supervisor() { # solto (fora deste shell), como o Termux:Boot
    (DV_SSH=$FAKE/ssh DV_SOCAT=$FAKE/socat DV_PROC=$T/proc_vazio \
        bash "$DV_DIR/supervisor.sh" </dev/null >/dev/null 2>&1 &)
}
esperar_ssh() { # esperar_ssh <quantos>: até 5 s pelas chamadas do ssh falso
    local i=0
    while [ "$i" -lt 25 ]; do
        [ "$(grep -c . "$FAKE/ssh.log" 2>/dev/null || true)" -ge "$1" ] && return 0
        sleep 0.2
        i=$((i + 1))
    done
    return 1
}
parar_supervisor() { DV_PROC=$T/proc_vazio bash "$DV_DIR/supervisor.sh" --parar; }
: >"$FAKE/ssh.log"
rodar_supervisor
esperar_ssh 2
sleep 0.5
igual "com São Paulo: dois ssh" "2" "$(grep -c . "$FAKE/ssh.log")"
contem "um para a Alemanha" "HostKeyAlias=davinci-tunel -o" "$(grep -v davinci-tunel-sp "$FAKE/ssh.log")"
contem "outro para São Paulo" "tunel@tela-sp.hadken.com" "$(grep davinci-tunel-sp "$FAKE/ssh.log")"
igual "pidfiles ssh.pid e ssh_sp.pid" "sim sim" "$([ -s "$DV_DIR/run/ssh.pid" ] && echo sim || echo nao) $([ -s "$DV_DIR/run/ssh_sp.pid" ] && echo sim || echo nao)"
contem "log do túnel de São Paulo" "conectando em tela-sp.hadken.com:2222" "$(cat "$DV_DIR/log/tunel_sp.log" 2>/dev/null)"
p_de=$(cat "$DV_DIR/run/ssh.pid" 2>/dev/null)
p_sp=$(cat "$DV_DIR/run/ssh_sp.pid" 2>/dev/null)
inicio=$(date +%s)
contem "--parar" "supervisor parado" "$(parar_supervisor)"
igual "--parar rápido (sem esperar o sono de 30 s)" "sim" "$([ $(($(date +%s) - inicio)) -le 4 ] && echo sim || echo nao)"
sleep 0.3
igual "--parar derrubou os dois ssh" "morto morto" "$(vivo "$p_de") $(vivo "$p_sp")"
contem "supervisor.log: parado" "parado" "$(tail -1 "$DV_DIR/log/supervisor.log")"
escrever_config 7
cp "$T/known_hosts.so_de" "$DV_DIR/known_hosts"
: >"$FAKE/ssh.log"
rodar_supervisor
esperar_ssh 1
sleep 1
igual "sem São Paulo: um ssh só" "1" "$(grep -c . "$FAKE/ssh.log")"
igual "sem São Paulo: sem ssh_sp.pid" "nao" "$([ -e "$DV_DIR/run/ssh_sp.pid" ] && echo sim || echo nao)"
contem "--parar sem São Paulo" "supervisor parado" "$(parar_supervisor)"
rm -f "$FAKE/ssh.log"

echo "== ajuda_preparo.py"
PY="python3 -I $AQUI/ajuda_preparo.py"
s=$($PY aleatorio --tipo senha --tam 8)
if [[ $s =~ ^[A-Za-z0-9]{8}$ ]]; then ok "senha de 8"; else ruim "senha de 8 ($s)"; fi
s=$($PY aleatorio --tipo hex --tam 32)
if [[ $s =~ ^[0-9a-f]{32}$ ]]; then ok "chave hex de 32"; else ruim "chave hex de 32 ($s)"; fi
igual "escuta: loopback v4" "loopback" "$(printf 'State Recv-Q Send-Q Local Peer\nLISTEN 0 50 127.0.0.1:5900 0.0.0.0:*\nLISTEN 0 50 [::1]:5900 [::]:*\n' | $PY escuta --porta 5900)"
igual "escuta: netstat ::ffff:127.0.0.1" "loopback" "$(printf 'tcp6 0 0 ::ffff:127.0.0.1:5900 :::* LISTEN\n' | $PY escuta --porta 5900)"
igual "escuta: todas as interfaces" "exposto 0.0.0.0" "$(printf 'LISTEN 0 50 0.0.0.0:5900 0.0.0.0:*\n' | $PY escuta --porta 5900)"
igual "escuta: [::]" "exposto [::]" "$(printf 'LISTEN 0 50 [::]:5900 [::]:*\n' | $PY escuta --porta 5900)"
igual "escuta: *" "exposto *" "$(printf 'LISTEN 0 50 *:5900 *:*\n' | $PY escuta --porta 5900)"
igual "escuta: IP da casa" "exposto 192.168.0.12" "$(printf 'tcp 0 0 192.168.0.12:5900 0.0.0.0:* LISTEN\n' | $PY escuta --porta 5900)"
igual "escuta: outra porta" "nada" "$(printf 'LISTEN 0 50 0.0.0.0:22 0.0.0.0:*\nLISTEN 0 50 127.0.0.1:59001 0.0.0.0:*\n' | $PY escuta --porta 5900)"
igual "escuta: sem ferramenta" "desconhecido" "$(printf 'SEM_FERRAMENTA\n' | $PY escuta --porta 5900)"

mkdir -p "$T/pasta"
cp "$DV_DIR/id_ed25519" "$DV_DIR/id_ed25519.pub" "$T/pasta/"
printf 'Ab3dE6gH\n' >"$T/pasta/senha_vnc"
printf '0123456789abcdef0123456789abcdef\n' >"$T/pasta/chave_acesso"
$PY defaults --pasta "$T/pasta" --saida "$T/defaults.json"
r=$(python3 -I - "$T/defaults.json" "$AQUI/ajuda_preparo.py" <<'EOF'
import json, sys, importlib.util
spec = importlib.util.spec_from_file_location("a", sys.argv[2]); a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)
d = json.load(open(sys.argv[1]))
erros = []
if set(d) - a.CHAVES_DEFAULTS_ACEITAS: erros.append("chave desconhecida %s" % (set(d) - a.CHAVES_DEFAULTS_ACEITAS))
tipos = {"interfaceName": str, "port": int, "password": str, "accessKey": str, "startOnBoot": bool, "fileTransfer": bool, "viewOnly": bool, "showPointers": bool}
for k, t in tipos.items():
    if type(d.get(k)) is not t: erros.append("tipo de %s" % k)
if d.get("interfaceName") != "lo" or d.get("startOnBoot") is not False or d.get("port") != 5900: erros.append("valores")
print("ok" if not erros else ";".join(erros))
EOF
)
igual "defaults.json: só chaves conhecidas, tipos certos, lo, sem boot" "ok" "$r"
igual "defaults.json 600" "-rw-------" "$(ls -l "$T/defaults.json" | cut -c1-10)"

# pacote de segredos: o que o Termux recebe
porta_arq=$T/porta_entrega
DV_TOKEN=00112233445566778899aabbccddeeff python3 -I "$AQUI/ajuda_preparo.py" servir --pasta "$T/pasta" --tempo 20 --arquivo-porta "$porta_arq" &
PIDS+=($!)
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$porta_arq" ] && break; sleep 0.2; done
pe=$(cat "$porta_arq")
errado=$(python3 -I -c 'import socket,sys;c=socket.create_connection(("127.0.0.1",int(sys.argv[1])));c.sendall(b"DV1 ffffffffffffffffffffffffffffffff\n");c.settimeout(3);print(len(c.recv(100)))' "$pe" 2>&1)
igual "entrega: token errado não leva nada" "0" "$errado"
pacote=$(python3 -I -c 'import socket,sys
c=socket.create_connection(("127.0.0.1",int(sys.argv[1])));c.sendall(b"DV1 00112233445566778899aabbccddeeff\n");c.settimeout(3)
b=b""
while True:
    x=c.recv(4096)
    if not x: break
    b+=x
sys.stdout.write(b.decode())' "$pe")
contem "entrega: começa com DV1" "DV1" "$(printf '%s\n' "$pacote" | head -1)"
contem "entrega: termina com FIM" "FIM" "$(printf '%s\n' "$pacote" | tail -1)"
b64=$(printf '%s\n' "$pacote" | sed -n 's/^chave_privada_b64=//p')
igual "entrega: chave privada íntegra" "$(shasum -a 256 <"$DV_DIR/id_ed25519" | awk '{print $1}')" "$(printf '%s' "$b64" | base64 -D | shasum -a 256 | awk '{print $1}')"

# leitor de assinatura: APK sintético (sem bloco v2/v3) e APKs reais opcionais
python3 -I -c 'import zipfile,sys;z=zipfile.ZipFile(sys.argv[1],"w");z.writestr("AndroidManifest.xml","x");z.close()' "$T/v1.apk"
contem "APK só v1 é recusado" "sem assinatura v2/v3" "$($PY conferir-apk --apk "$T/v1.apk" --sha256 "$(shasum -a 256 "$T/v1.apk" | awk '{print $1}')" --cert "$(printf '0%.0s' $(seq 1 64))")"
contem "sha256 errado é recusado" "sha256 do arquivo não bate" "$($PY conferir-apk --apk "$T/v1.apk" --sha256 "$(printf 'a%.0s' $(seq 1 64))" --cert "$(printf '0%.0s' $(seq 1 64))")"
if [ -n "${APKS_TESTE:-}" ]; then
    while IFS='|' read -r pacote_m arquivo _v sha cert _f; do
        case $pacote_m in '' | '#'*) continue ;; esac
        [ -f "$APKS_TESTE/$arquivo" ] || continue
        igual "APK real confere: $arquivo" "ok" "$($PY conferir-apk --apk "$APKS_TESTE/$arquivo" --sha256 "$sha" --cert "$cert")"
    done <"$AQUI/apks.manifesto"
fi

echo "== ajuda_preparo.py: vpn-apps (quem a VPN do Hiddify leva)"
# Como no `dumpsys connectivity` do Android 14: uma linha NetworkAgentInfo por rede e,
# embaixo, os pedidos dos apps. Termux = 10200, Chrome = 10168, Hiddify = 10245.
wifi() {
    printf '  NetworkAgentInfo{network{100}  ni{WIFI CONNECTED extra: }  nc{[ Transports: WIFI Capabilities: INTERNET&NOT_VPN OwnerUid: 1000 AdminUids: [1000] SSID: "Casa"]}  factorySerialNumber=1}\n'
    printf '    Requests: REQUEST:1 LISTEN:0 BACKGROUND_REQUEST:0 total:1\n'
    printf '      NetworkRequest [ TRACK_DEFAULT id=55, [ Capabilities: INTERNET Uid: 10200 RequestorUid: 10200 RequestorPkg: com.termux] ]\n'
}
vpn_rede() { # vpn_rede <rede> <trecho com os uids> [estado]
    printf '  NetworkAgentInfo{network{%s}  ni{VPN %s extra: VPN:app.hiddify.com}  nc{[ Transports: VPN Capabilities: INTERNET&VALIDATED %s OwnerUid: 10245 AdminUids: [10245] UnderlyingNetworks: [100]]}  factorySerialNumber=-1}\n' \
        "$1" "${3:-CONNECTED}" "$2"
}
vpn_apps() { $PY vpn-apps --uid 10200 --uid 10168 | paste -sd ' ' -; }
SO_CHROME='Uids: <{10168-10168, 20168-20168}>'
CERTA="vpn 10168,20168 outros 0 10200 fora 10168 dentro"
igual "vpn: só Wi-Fi" "sem_vpn" "$(wifi | vpn_apps)"
igual "vpn: só o Chrome (certo)" "$CERTA" "$({ wifi; vpn_rede 101 "$SO_CHROME"; } | vpn_apps)"
igual "vpn: tudo menos o Hiddify (Roteamento por aplicativo desligado)" \
    "vpn 0-10244,10246-20244,20246-99999 outros 99994 10200 dentro 10168 dentro" \
    "$({ wifi; vpn_rede 101 'Uids: <{0-10244, 10246-20244, 20246-99999}>'; } | vpn_apps)"
igual "vpn: uma faixa só (Uid: N)" "vpn 10168 outros 0 10200 fora 10168 dentro" "$({ wifi; vpn_rede 101 'Uid: 10168'; } | vpn_apps)"
igual "vpn: faixa larga que pega o Termux" "vpn 10100-10299 outros 198 10200 dentro 10168 dentro" \
    "$({ wifi; vpn_rede 101 'Uids: <{10100-10299}>'; } | vpn_apps)"
igual "vpn: Uids vazio (não leva ninguém)" "vpn nenhum outros 0 10200 fora 10168 fora" "$({ wifi; vpn_rede 101 'Uids: <{}>'; } | vpn_apps)"
igual "vpn: duas VPNs, a 2ª de outro usuário" "vpn 10168,20168 + 1010000-1099999 outros 90000 10200 fora 10168 dentro" \
    "$({ vpn_rede 101 "$SO_CHROME"; wifi; vpn_rede 102 'Uids: <{1010000-1099999}>'; } | vpn_apps)"
igual "vpn: duas VPNs, a 2ª leva o Termux" "vpn 10168,20168 + 10200 outros 0 10200 dentro 10168 dentro" \
    "$({ vpn_rede 101 "$SO_CHROME"; vpn_rede 102 'Uid: 10200'; } | vpn_apps)"
igual "vpn: pedido do Termux embaixo da VPN não conta" "$CERTA" "$({
    vpn_rede 101 "$SO_CHROME"
    printf '    Requests: REQUEST:1 LISTEN:1 BACKGROUND_REQUEST:0 total:2\n'
    printf '      NetworkRequest [ LISTEN id=9, [ Uid: 10200 RequestorUid: 10200 RequestorPkg: com.termux] ]\n'
    printf '      NetworkRequest [ REQUEST id=12, [ Uids: <{10200-10200, 20200-20200}> RequestorUid: 10200] ]\n'
} | vpn_apps)"
igual "vpn: OwnerUid/AdminUids/AllowedUids não contam" "$CERTA" \
    "$(vpn_rede 101 "$SO_CHROME AllowedUids: <{10200-10200}> RequestorUid: 10200" | vpn_apps)"
igual "vpn: Uids numa linha de baixo (com linha em branco no meio)" "$CERTA" "$(printf '%s\n' \
    '  NetworkAgentInfo{network{101}  ni{VPN CONNECTED extra: VPN:app.hiddify.com}' \
    '    nc{[ Transports: VPN Capabilities: INTERNET OwnerUid: 10245 ]}' '' \
    "    $SO_CHROME" '  NetworkAgentInfo{network{100}  ni{WIFI CONNECTED extra: }}' '    Uid: 10200' | vpn_apps)"
igual "vpn: Uids antes do ni{} na mesma linha" "$CERTA" \
    "$(printf '  NetworkAgentInfo{network{101}  nc{[ Transports: VPN %s ]}  ni{VPN CONNECTED extra: }}\n' "$SO_CHROME" | vpn_apps)"
igual "vpn: outra rede citada embaixo não corta o bloco" "$CERTA" "$(printf '%s\n' \
    '  NetworkAgentInfo{network{101}  ni{VPN CONNECTED extra: VPN:app.hiddify.com}}' \
    '    Underlying: NetworkAgentInfo [WIFI () - 100]' "    nc{[ $SO_CHROME ]}" | vpn_apps)"
igual "vpn: NetworkInfo por extenso" "$CERTA" \
    "$(printf '  NetworkAgentInfo{network{101}  ni{[type: VPN[], state: CONNECTED/CONNECTED, reason: (unspecified)]}  nc{[ %s ]}}\n' "$SO_CHROME" | vpn_apps)"
igual "vpn: sem NetworkAgentInfo (outro formato)" "vpn 0-10244,10246-99999 outros 99995 10200 dentro 10168 dentro" \
    "$(printf 'VPN CONNECTED app.hiddify.com\n    Uids: <{0-10244, 10246-99999}>\nOutra coisa: Uid: 10200\n' | vpn_apps)"
igual "vpn: ainda conectando" "sem_vpn" "$({ wifi; vpn_rede 101 "$SO_CHROME" CONNECTING; } | vpn_apps)"
igual "vpn: desconectada" "sem_vpn" "$({ wifi; vpn_rede 101 "$SO_CHROME" DISCONNECTED; } | vpn_apps)"
igual "vpn: só o resumo do mLegacyTypeTracker" "sem_vpn" \
    "$({ wifi; printf 'mLegacyTypeTracker:\n  Current state:\n    17 NetworkAgentInfo [VPN () - 101]\n'; } | vpn_apps)"
igual "vpn: sem Uids (não dá para saber)" "vpn ? outros ? 10200 desconhecido 10168 desconhecido" \
    "$({ wifi; vpn_rede 101 'MaisNada: 1'; } | vpn_apps)"
igual "vpn: Uids ilegível" "vpn ? outros ? 10200 desconhecido 10168 desconhecido" "$(vpn_rede 101 'Uids: <{u0a168}>' | vpn_apps)"
igual "vpn: uma ilegível e outra com o Chrome" "vpn 10168,20168 + ? outros ? 10200 desconhecido 10168 dentro" \
    "$({ vpn_rede 101 "$SO_CHROME"; vpn_rede 102 'Uids: <{20-10}>'; } | vpn_apps)"
igual "vpn: \\\\r\\\\n e nome de Wi-Fi fora do UTF-8" "$CERTA" \
    "$({ printf '  NetworkAgentInfo{network{100}  ni{WIFI CONNECTED extra: }  nc{[ SSID: "Caf\351"]}}\r\n'; vpn_rede 101 "$SO_CHROME" | awk '{ printf "%s\r\n", $0 }'; } | vpn_apps)"

# ------------------------------------------------------------ sshd descartável

if [ "$COM_SSHD" = 1 ]; then
    echo "== túnel com sshd local (127.0.0.1)"
    S=$T/sshd
    mkdir -p "$S"
    porta_sshd=$(porta_livre)
    eu=$(id -un)
    porta_ctl_fake=$(porta_livre)
    escrever_config 997 127.0.0.1 "$porta_sshd" "$eu"
    # o celular: um "controle" falso em 127.0.0.1:<porta_ctl_fake>
    python3 -I "$FAKE/rfb.py" "$porta_ctl_fake" "ok desligado" >/dev/null 2>&1 &
    PIDS+=($!)
    cp "$T/host_ed25519" "$T/host_ed25519.pub" "$S/"
    printf 'restrict,port-forwarding,permitlisten="127.0.0.1:16897",permitlisten="127.0.0.1:17897" %s\n' \
        "$(cat "$DV_DIR/id_ed25519.pub")" >"$S/authorized_keys"
    cat >"$S/sshd_config" <<EOF
Port $porta_sshd
ListenAddress 127.0.0.1
HostKey $S/host_ed25519
PidFile none
AuthorizedKeysFile $S/authorized_keys
StrictModes no
UsePAM no
AuthenticationMethods publickey
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowTcpForwarding remote
GatewayPorts clientspecified
PermitOpen none
AllowStreamLocalForwarding no
PermitTunnel no
X11Forwarding no
AllowAgentForwarding no
PermitTTY no
PermitUserRC no
MaxSessions 0
ForceCommand /usr/bin/false
ClientAliveInterval 15
ClientAliveCountMax 3
LogLevel ERROR
EOF
    /usr/sbin/sshd -D -e -f "$S/sshd_config" 2>"$S/sshd.log" &
    PIDS+=($!)
    sleep 1
    # 1) portas da regra (15900+id, 16900+id) recusadas pelo permitlisten 16897/17897?
    #    Não: o id 997 dá 16897 e 17897 — exatamente as permitidas.
    cmd=$(DV_TUNEL_BIND=127.0.0.1 DV_CTL_PORTA=$porta_ctl_fake bash "$DV_DIR/supervisor.sh" --mostrar-ssh)
    eval "set -- $cmd"
    "$@" 2>"$S/ssh.log" &
    sp=$!
    PIDS+=($sp)
    r=""
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        sleep 0.5
        r=$(python3 -I -c 'import socket,sys
try:
    c=socket.create_connection(("127.0.0.1",17897),timeout=2);c.settimeout(3);print(c.recv(64).decode().strip())
except OSError as e: print("sem")' 2>/dev/null)
        [ "$r" = "ok desligado" ] && break
    done
    igual "túnel: controle do celular chega pelo servidor" "ok desligado" "$r"
    if [ "$r" != "ok desligado" ]; then
        echo "    ssh: $(tail -5 "$S/ssh.log" 2>/dev/null)"
        echo "    sshd: $(tail -5 "$S/sshd.log" 2>/dev/null)"
    fi
    kill "$sp" 2>/dev/null
    wait "$sp" 2>/dev/null
    # 2) chave do servidor diferente da fixada: não conecta
    ssh-keygen -q -t ed25519 -N "" -f "$T/outra_host"
    printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/outra_host.pub")" >"$DV_DIR/known_hosts"
    eval "set -- $cmd"
    "$@" 2>"$S/ssh2.log"
    rc=$?
    if [ "$rc" != 0 ] && grep -qi "host key\|IDENTIFICATION" "$S/ssh2.log"; then ok "túnel: recusa servidor com outra chave"; else ruim "túnel: aceitou outra chave (rc=$rc)"; fi
    printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/host_ed25519.pub")" >"$DV_DIR/known_hosts"
    # 3) -R fora do permitlisten: ExitOnForwardFailure derruba
    escrever_config 996 127.0.0.1 "$porta_sshd" "$eu"
    cmd=$(DV_TUNEL_BIND=127.0.0.1 bash "$DV_DIR/supervisor.sh" --mostrar-ssh)
    eval "set -- $cmd"
    "$@" 2>"$S/ssh3.log" &
    sp=$!
    PIDS+=($sp)
    n=0
    while kill -0 "$sp" 2>/dev/null && [ "$n" -lt 20 ]; do sleep 0.5; n=$((n + 1)); done
    if kill -0 "$sp" 2>/dev/null; then
        kill "$sp"
        ruim "túnel: portas de outro celular não foram recusadas"
    else
        ok "túnel: portas de outro celular recusadas (ssh saiu)"
    fi
    contem "túnel: motivo no log" "forwarding failed" "$(cat "$S/ssh3.log")"
    # 4) São Paulo: o sshd daqui faz o papel do de lá, com a linha que a api manda para
    #    São Paulo (só a porta da tela). O ssh de SP tem que ficar de pé com ela (não pede
    #    o controle) e trazer a tela.
    printf 'restrict,port-forwarding,permitlisten="127.0.0.1:16897" %s\n' \
        "$(cat "$DV_DIR/id_ed25519.pub")" >"$S/authorized_keys"
    escrever_config 997 127.0.0.1 "$(porta_livre)" "$eu" # Alemanha: não conecta neste passo
    printf 'sp_host=127.0.0.1\nsp_porta=%s\n' "$porta_sshd" >>"$DV_DIR/celular.conf"
    printf 'davinci-tunel %s\ndavinci-tunel-sp %s\n' "$(awk '{print $1" "$2}' "$T/outra_host.pub")" \
        "$(awk '{print $1" "$2}' "$T/host_ed25519.pub")" >"$DV_DIR/known_hosts"
    python3 -I "$FAKE/rfb.py" "$DV_VNC_PORTA" "RFB 003.008" >/dev/null 2>&1 &
    PIDS+=($!)
    cmd_sp=$(DV_TUNEL_BIND=127.0.0.1 bash "$DV_DIR/supervisor.sh" --mostrar-ssh | sed -n 2p)
    eval "set -- $cmd_sp"
    "$@" 2>"$S/ssh_sp.log" &
    sp=$!
    PIDS+=($sp)
    ler_porta() { python3 -I -c 'import socket,sys
try:
    c=socket.create_connection(("127.0.0.1",int(sys.argv[1])),timeout=2);c.settimeout(3);print(c.recv(64).decode().strip())
except OSError as e: print("sem")' "$1" 2>/dev/null; }
    r=""
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        sleep 0.5
        r=$(ler_porta 16897)
        [ "$r" = "RFB 003.008" ] && break
    done
    igual "SP: a tela do celular chega pelo servidor de São Paulo" "RFB 003.008" "$r"
    sleep 1
    if kill -0 "$sp" 2>/dev/null; then ok "SP: continua de pé (pediu só a porta da tela)"; else ruim "SP: caiu: $(tail -3 "$S/ssh_sp.log")"; fi
    igual "SP: a porta do controle não existe lá" "sem" "$(ler_porta 17897)"
    kill "$sp" 2>/dev/null
    wait "$sp" 2>/dev/null
    # chave fixa de São Paulo errada (a da Alemanha certa não serve para lá): não conecta
    printf 'davinci-tunel %s\ndavinci-tunel-sp %s\n' "$(awk '{print $1" "$2}' "$T/host_ed25519.pub")" \
        "$(awk '{print $1" "$2}' "$T/outra_host.pub")" >"$DV_DIR/known_hosts"
    eval "set -- $cmd_sp"
    "$@" 2>"$S/ssh_sp2.log" & # em segundo plano: se conectar (erro), não trava o teste
    sp=$!
    PIDS+=($sp)
    n=0
    while kill -0 "$sp" 2>/dev/null && [ "$n" -lt 20 ]; do sleep 0.5; n=$((n + 1)); done
    if kill -0 "$sp" 2>/dev/null; then
        kill "$sp" 2>/dev/null
        wait "$sp" 2>/dev/null
        ruim "SP: conectou num servidor com outra chave"
    else
        wait "$sp"
        rc=$?
        if [ "$rc" != 0 ] && grep -qi "host key\|IDENTIFICATION" "$S/ssh_sp2.log"; then ok "SP: recusa servidor com outra chave (apelido davinci-tunel-sp)"; else ruim "SP: aceitou outra chave (rc=$rc)"; fi
    fi
    printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/host_ed25519.pub")" >"$DV_DIR/known_hosts"
    escrever_config 7
fi

echo
echo "$TOTAL verificações, $FALHAS falhas"
[ "$FALHAS" = 0 ]
