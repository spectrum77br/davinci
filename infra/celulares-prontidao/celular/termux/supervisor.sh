#!/data/data/com.termux/files/usr/bin/bash
# Supervisor do celular de prontidão (Termux). Sobe no boot pelo Termux:Boot.
#
# Mantém três laços (quatro com São Paulo):
#   controle  socat em 127.0.0.1:5901 -> controle.sh (start/stop/status da tela)
#   tunel     ssh reverso para o servidor: porta 15900+id -> tela (127.0.0.1:5900)
#                                          porta 16900+id -> controle (127.0.0.1:5901)
#             reconecta sozinho, com espera crescente (5 s ... 2 min)
#   tunel_sp  só com sp_host no celular.conf: o mesmo ssh até o servidor de São Paulo,
#             mas SÓ a tela (porta 15900+id), chave fixa davinci-tunel-sp, pid em
#             run/ssh_sp.pid e log em log/tunel_sp.log. Cair ou não conectar não mexe
#             no túnel da Alemanha (o DaVinci mostra a tela por lá, como antes).
#   vigia     a cada 30 s: para a tela se escutar fora do celular ou passar do tempo
#             máximo; gira os logs
#
# Uso:
#   supervisor.sh              roda (se já estiver rodando, sai sem fazer nada)
#   supervisor.sh --parar      para o supervisor que está rodando
#   supervisor.sh --conferir   confere arquivos e configuração (não conecta)
#   supervisor.sh --mostrar-ssh  mostra o comando ssh (sem segredos); com São Paulo,
#                              uma 2ª linha com o de lá
set -u
umask 077

AQUI=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=comum.sh
. "$AQUI/comum.sh"

DV_SSH=${DV_SSH:-ssh}
DV_SOCAT=${DV_SOCAT:-socat}
DV_BASH=${DV_BASH:-$(command -v bash)}
DV_TUNEL_BIND=${DV_TUNEL_BIND:-0.0.0.0}
DV_PROC=${DV_PROC:-/proc}
HOST_ALIAS=davinci-tunel
HOST_ALIAS_SP=davinci-tunel-sp

falhar() {
    echo "supervisor: $*" >&2
    registrar supervisor.log "ERRO: $*"
    exit 1
}

ssh_comum() { # ssh_comum <porta> <apelido da chave fixa>: o que os dois túneis têm igual
    SSH_ARGS=(
        -F /dev/null -N -T
        -p "$1"
        -i "$DV_DIR/id_ed25519"
        -o IdentitiesOnly=yes -o IdentityAgent=none
        -o BatchMode=yes
        -o PreferredAuthentications=publickey -o PasswordAuthentication=no
        -o KbdInteractiveAuthentication=no
        -o StrictHostKeyChecking=yes
        -o "UserKnownHostsFile=$DV_DIR/known_hosts" -o GlobalKnownHostsFile=/dev/null
        -o "HostKeyAlias=$2" -o HostKeyAlgorithms=ssh-ed25519
        -o CheckHostIP=no -o UpdateHostKeys=no
        -o ExitOnForwardFailure=yes
        -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o TCPKeepAlive=yes
        -o ConnectTimeout=20 -o ConnectionAttempts=1 -o AddressFamily=inet
        -o ForwardAgent=no -o ForwardX11=no
        -o PermitLocalCommand=no -o ControlMaster=no -o ControlPath=none
        -o LogLevel=ERROR
    )
}

montar_ssh() { # Alemanha: tela e controle
    ssh_comum "$TUNEL_PORTA" "$HOST_ALIAS"
    SSH_ARGS+=(
        -R "$DV_TUNEL_BIND:$PORTA_VNC:127.0.0.1:$DV_VNC_PORTA"
        -R "$DV_TUNEL_BIND:$PORTA_CTL:127.0.0.1:$DV_CTL_PORTA"
        "$TUNEL_USUARIO@$TUNEL_HOST"
    )
}

montar_ssh_sp() { # São Paulo: SÓ a tela (o controle continua só pela Alemanha)
    ssh_comum "$SP_PORTA" "$HOST_ALIAS_SP"
    SSH_ARGS+=(
        -R "$DV_TUNEL_BIND:$PORTA_VNC:127.0.0.1:$DV_VNC_PORTA"
        "$TUNEL_USUARIO@$SP_HOST"
    )
}

# O que cada ssh tem no comando (/proc/<pid>/cmdline, com espaço no lugar do \0). O
# espaço do fim separa o apelido da Alemanha (davinci-tunel) do de São Paulo
# (davinci-tunel-sp): um nunca casa com o processo do outro.
TRECHO_SSH="HostKeyAlias=$HOST_ALIAS "
TRECHO_SSH_SP="HostKeyAlias=$HOST_ALIAS_SP "

conferir() {
    local ok=0 sp=0
    if carregar_config; then
        tem_sp && sp=1
    else
        echo "celular.conf inválido ou ausente"
        ok=1
    fi
    carregar_segredos || {
        echo "segredos inválidos ou ausentes"
        ok=1
    }
    [ -r "$DV_DIR/id_ed25519" ] || {
        echo "falta a chave id_ed25519"
        ok=1
    }
    if [ -r "$DV_DIR/known_hosts" ]; then
        grep -q "^$HOST_ALIAS ssh-ed25519 AAAA" "$DV_DIR/known_hosts" || {
            echo "known_hosts sem a chave fixa do servidor"
            ok=1
        }
        if [ "$sp" = 1 ]; then
            grep -q "^$HOST_ALIAS_SP ssh-ed25519 AAAA" "$DV_DIR/known_hosts" || {
                echo "known_hosts sem a chave fixa do servidor de São Paulo ($HOST_ALIAS_SP)"
                ok=1
            }
        fi
    else
        echo "falta o known_hosts"
        ok=1
    fi
    for f in controle.sh comum.sh; do
        [ -r "$AQUI/$f" ] || {
            echo "falta $f"
            ok=1
        }
    done
    if [ "$ok" = 0 ]; then
        echo "ok: celular $CEL_ID, túnel $TUNEL_USUARIO@$TUNEL_HOST:$TUNEL_PORTA, portas $PORTA_VNC (tela) e $PORTA_CTL (controle)"
        if [ "$sp" = 1 ]; then
            echo "ok: São Paulo $TUNEL_USUARIO@$SP_HOST:$SP_PORTA, porta $PORTA_VNC (só a tela)"
        fi
    fi
    return "$ok"
}

pid_vivo() { # pid_vivo <pid> <trecho do comando>
    local pid=$1 trecho=$2
    case $pid in '' | *[!0-9]*) return 1 ;; esac
    kill -0 "$pid" 2>/dev/null || return 1
    if [ -r "$DV_PROC/$pid/cmdline" ]; then
        tr '\0' ' ' <"$DV_PROC/$pid/cmdline" | grep -q -- "$trecho" || return 1
    fi
    return 0
}

# matar_antigo <nome> [trecho]: mata ssh/socat que sobrou de um supervisor que morreu.
# Pidfile run/<nome>.pid; trecho = o que o comando dele tem (padrão: o próprio nome).
matar_antigo() {
    local nome=$1 trecho=${2:-$1} pid
    pid=$(cat "$DV_RUN/$nome.pid" 2>/dev/null) || return 0
    # só mata se /proc confirma que é mesmo o nosso processo (pid pode ter sido reusado)
    if [ -r "$DV_PROC/$pid/cmdline" ] && pid_vivo "$pid" "$trecho"; then
        kill "$pid" 2>/dev/null
    fi
    rm -f "$DV_RUN/$nome.pid"
}

matar_antigos() { # o que um supervisor que morreu pode ter deixado: os dois ssh e o socat
    matar_antigo ssh "$TRECHO_SSH"
    matar_antigo ssh_sp "$TRECHO_SSH_SP"
    matar_antigo socat
}

laco_controle() {
    local filho="" rc
    trap '[ -n "$filho" ] && kill "$filho" 2>/dev/null; exit 0' TERM
    while :; do
        "$DV_SOCAT" -T 60 \
            "TCP-LISTEN:$DV_CTL_PORTA,bind=127.0.0.1,reuseaddr,fork,max-children=3,backlog=8" \
            "EXEC:$DV_BASH $AQUI/controle.sh" \
            </dev/null >/dev/null 2>>"$DV_LOG/controle.log" &
        filho=$!
        echo "$filho" >"$DV_RUN/socat.pid"
        wait "$filho"
        rc=$?
        filho=""
        rm -f "$DV_RUN/socat.pid"
        registrar controle.log "ouvinte do controle caiu (código $rc); volta em 5 s"
        sleep 5 &
        filho=$!
        wait "$filho"
        filho=""
    done
}

# laco_ssh <nome> <log> <função que monta SSH_ARGS> <destino, só para o log>
# Mantém um túnel de pé (pid em run/<nome>.pid): reconecta sozinho, com espera
# crescente (5 s ... 2 min).
laco_ssh() {
    local nome=$1 log=$2 montar=$3 destino=$4 filho="" rc espera=5 inicio duracao pausa
    trap '[ -n "$filho" ] && kill "$filho" 2>/dev/null; exit 0' TERM
    "$montar"
    while :; do
        girar_log "$DV_LOG/$log"
        registrar "$log" "conectando em $destino"
        inicio=$(date +%s)
        "$DV_SSH" "${SSH_ARGS[@]}" </dev/null >>"$DV_LOG/$log" 2>&1 &
        filho=$!
        echo "$filho" >"$DV_RUN/$nome.pid"
        wait "$filho"
        rc=$?
        filho=""
        rm -f "$DV_RUN/$nome.pid"
        duracao=$(($(date +%s) - inicio))
        if [ "$duracao" -ge 120 ]; then
            espera=5
        else
            espera=$((espera * 2))
            [ "$espera" -gt 120 ] && espera=120
        fi
        pausa=$((espera + RANDOM % 5))
        registrar "$log" "túnel caiu (código $rc, durou ${duracao}s); tenta de novo em ${pausa}s"
        sleep "$pausa" &
        filho=$!
        wait "$filho"
        filho=""
    done
}

laco_tunel() {
    laco_ssh ssh tunel.log montar_ssh "$TUNEL_HOST:$TUNEL_PORTA (portas $PORTA_VNC e $PORTA_CTL)"
}

laco_tunel_sp() {
    laco_ssh ssh_sp tunel_sp.log montar_ssh_sp "$SP_HOST:$SP_PORTA, São Paulo (porta $PORTA_VNC, só a tela)"
}

laco_vigia() {
    local filho=""
    trap '[ -n "$filho" ] && kill "$filho" 2>/dev/null; exit 0' TERM
    while :; do
        vigiar_tela
        girar_log "$DV_LOG/tunel.log"
        girar_log "$DV_LOG/tunel_sp.log"
        girar_log "$DV_LOG/controle.log"
        girar_log "$DV_LOG/supervisor.log"
        sleep 30 &
        filho=$!
        wait "$filho"
        filho=""
    done
}

parar() {
    local pid i=0
    pid=$(cat "$DV_RUN/supervisor.pid" 2>/dev/null) || {
        echo "supervisor não está rodando"
        return 0
    }
    if ! pid_vivo "$pid" supervisor.sh; then
        rm -f "$DV_RUN/supervisor.pid"
        echo "supervisor não está rodando"
        return 0
    fi
    kill "$pid" 2>/dev/null
    while pid_vivo "$pid" supervisor.sh && [ "$i" -lt 20 ]; do
        sleep 0.5
        i=$((i + 1))
    done
    pid_vivo "$pid" supervisor.sh && kill -9 "$pid" 2>/dev/null
    matar_antigos
    rm -f "$DV_RUN/supervisor.pid"
    echo "supervisor parado"
}

pegar_pidfile() { # cria o pidfile de forma atômica; devolve 1 se outro supervisor vive
    local pid
    while :; do
        if (set -o noclobber && echo "$$" >"$DV_RUN/supervisor.pid") 2>/dev/null; then
            return 0
        fi
        pid=$(cat "$DV_RUN/supervisor.pid" 2>/dev/null)
        if pid_vivo "$pid" supervisor.sh; then
            return 1
        fi
        rm -f "$DV_RUN/supervisor.pid"
    done
}

P_CTL="" P_TUN="" P_VIG="" P_SP="" P_SONO=""

encerrar() {
    # o sono do laço principal também: sem isso o "wait" esperava até 30 s e o --parar
    # acabava no kill -9
    # shellcheck disable=SC2086
    kill $P_CTL $P_TUN $P_VIG $P_SP $P_SONO 2>/dev/null
    wait
    rm -f "$DV_RUN/supervisor.pid"
    registrar supervisor.log "parado"
    exit 0
}

rodar() {
    mkdir -p "$DV_RUN" "$DV_LOG"
    chmod 700 "$DV_DIR" "$DV_RUN" "$DV_LOG" 2>/dev/null
    conferir >/dev/null || falhar "configuração incompleta (rode supervisor.sh --conferir)"
    if ! pegar_pidfile; then
        echo "supervisor já está rodando"
        exit 0
    fi
    trap encerrar TERM INT
    matar_antigos
    if tem_sp; then
        registrar supervisor.log "subindo (celular $CEL_ID, com o túnel de São Paulo)"
    else
        registrar supervisor.log "subindo (celular $CEL_ID)"
    fi

    laco_controle &
    P_CTL=$!
    laco_tunel &
    P_TUN=$!
    laco_vigia &
    P_VIG=$!
    if tem_sp; then
        laco_tunel_sp &
        P_SP=$!
    fi

    while :; do
        sleep 30 &
        P_SONO=$!
        wait "$P_SONO"
        P_SONO=""
        kill -0 "$P_CTL" 2>/dev/null || {
            registrar supervisor.log "laço do controle morreu; subindo de novo"
            laco_controle &
            P_CTL=$!
        }
        kill -0 "$P_TUN" 2>/dev/null || {
            registrar supervisor.log "laço do túnel morreu; subindo de novo"
            laco_tunel &
            P_TUN=$!
        }
        kill -0 "$P_VIG" 2>/dev/null || {
            registrar supervisor.log "vigia morreu; subindo de novo"
            laco_vigia &
            P_VIG=$!
        }
        if tem_sp && ! kill -0 "$P_SP" 2>/dev/null; then
            registrar supervisor.log "laço do túnel de São Paulo morreu; subindo de novo"
            laco_tunel_sp &
            P_SP=$!
        fi
    done
}

case ${1:-} in
'') rodar ;;
--parar) parar ;;
--conferir) conferir ;;
--mostrar-ssh)
    carregar_config || falhar "celular.conf inválido"
    montar_ssh
    printf '%q ' "$DV_SSH" "${SSH_ARGS[@]}"
    echo
    if tem_sp; then
        montar_ssh_sp
        printf '%q ' "$DV_SSH" "${SSH_ARGS[@]}"
        echo
    fi
    ;;
*)
    echo "uso: supervisor.sh [--parar|--conferir|--mostrar-ssh]" >&2
    exit 2
    ;;
esac
