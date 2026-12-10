# shellcheck shell=bash
# Funções comuns do celular de prontidão (roda no Termux; carregado por controle.sh e
# supervisor.sh). Escrito para funcionar também no bash 3.2 do Mac, onde rodam os testes.
#
# Arquivos em $DV_DIR (padrão ~/.davinci, só o Termux lê):
#   celular.conf   id, portas e endereço do túnel (sem segredo); sp_host/sp_porta opcionais
#                  ligam o 2º túnel, só da tela, até o servidor de São Paulo
#   segredos       chave_acesso= e senha_vnc= (600)
#   id_ed25519     chave do túnel deste celular (600; a mesma nos dois servidores)
#   known_hosts    chave FIXA de cada servidor (nunca aprendida pela rede):
#                  davinci-tunel (Alemanha) e, com São Paulo, davinci-tunel-sp
#   run/           pids, trava e marca "tela ligada desde"
#   log/           logs pequenos (giram sozinhos)

DV_DIR=${DV_DIR:-$HOME/.davinci}
DV_RUN=$DV_DIR/run
DV_LOG=$DV_DIR/log
DV_AM=${DV_AM:-am}
DV_PROC_NET=${DV_PROC_NET:-/proc/net}
DV_VNC_PORTA=${DV_VNC_PORTA:-5900}
DV_CTL_PORTA=${DV_CTL_PORTA:-5901}
# Esperas em passos de 0,5 s. Cabem nas esperas da api (apps/api/app/celulares/controle.py:
# start 25 s, stop 10 s, status 3 s).
DV_ESPERA_LIGAR=${DV_ESPERA_LIGAR:-36}
DV_ESPERA_PARAR=${DV_ESPERA_PARAR:-14}
DV_ESPERA_TRAVA=${DV_ESPERA_TRAVA:-8}
DV_LOG_MAX=${DV_LOG_MAX:-262144}

PACOTE_VNC=net.christianbeier.droidvnc_ng
MARCA_LIGADO=$DV_RUN/vnc_ligado_em

registrar() { # registrar <arquivo.log> <mensagem...>
    local arq=$DV_LOG/$1
    shift
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >>"$arq" 2>/dev/null || true
}

girar_log() { # copia e esvazia (o ssh continua escrevendo no mesmo arquivo)
    local arq=$1 tam
    [ -f "$arq" ] || return 0
    tam=$(wc -c <"$arq" 2>/dev/null | tr -d ' ')
    case $tam in '' | *[!0-9]*) return 0 ;; esac
    if [ "$tam" -gt "$DV_LOG_MAX" ]; then
        cp "$arq" "$arq.1" 2>/dev/null && : >"$arq"
    fi
    return 0
}

# --------------------------------------------------------------- configuração

carregar_config() {
    local arq=$DV_DIR/celular.conf ln chave valor
    CEL_ID="" PORTA_VNC="" PORTA_CTL="" TUNEL_HOST="" TUNEL_PORTA="" TUNEL_USUARIO="" MAX_SESSAO_MIN=""
    SP_HOST="" SP_PORTA=""
    [ -r "$arq" ] || return 1
    while IFS= read -r ln || [ -n "$ln" ]; do
        ln=${ln%$'\r'}
        case $ln in '' | '#'*) continue ;; *=*) ;; *) return 1 ;; esac
        chave=${ln%%=*}
        valor=${ln#*=}
        case $chave in
        id) CEL_ID=$valor ;;
        porta_vnc) PORTA_VNC=$valor ;;
        porta_ctl) PORTA_CTL=$valor ;;
        tunel_host) TUNEL_HOST=$valor ;;
        tunel_porta) TUNEL_PORTA=$valor ;;
        tunel_usuario) TUNEL_USUARIO=$valor ;;
        max_sessao_min) MAX_SESSAO_MIN=$valor ;;
        sp_host) SP_HOST=$valor ;;
        sp_porta) SP_PORTA=$valor ;;
        *) return 1 ;;
        esac
    done <"$arq"
    local re_id='^[1-9][0-9]{0,2}$'
    local re_host='^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$'
    local re_porta='^[1-9][0-9]{0,4}$'
    local re_usuario='^[a-z_][a-z0-9_-]{0,31}$'
    [[ $CEL_ID =~ $re_id ]] || return 1
    [ "$PORTA_VNC" = "$((15900 + CEL_ID))" ] || return 1
    [ "$PORTA_CTL" = "$((16900 + CEL_ID))" ] || return 1
    [[ $TUNEL_HOST =~ $re_host ]] || return 1
    [[ $TUNEL_PORTA =~ $re_porta ]] || return 1
    [ "$TUNEL_PORTA" -le 65535 ] || return 1
    [[ $TUNEL_USUARIO =~ $re_usuario ]] || return 1
    [[ $MAX_SESSAO_MIN =~ $re_id ]] || return 1
    # São Paulo (opcional): as duas chaves ou nenhuma. Sem elas, tudo como antes.
    if [ -n "$SP_HOST" ] || [ -n "$SP_PORTA" ]; then
        [[ $SP_HOST =~ $re_host ]] || return 1
        [[ $SP_PORTA =~ $re_porta ]] || return 1
        [ "$SP_PORTA" -le 65535 ] || return 1
        # o mesmo servidor da Alemanha veria a chave deste celular em duas conexões
        # ("Chave usada em dois lugares")
        [ "$SP_HOST:$SP_PORTA" != "$TUNEL_HOST:$TUNEL_PORTA" ] || return 1
    fi
    return 0
}

tem_sp() { [ -n "${SP_HOST:-}" ]; } # depois do carregar_config

carregar_segredos() {
    local arq=$DV_DIR/segredos ln chave valor
    CHAVE_ACESSO="" SENHA_VNC=""
    [ -r "$arq" ] || return 1
    while IFS= read -r ln || [ -n "$ln" ]; do
        ln=${ln%$'\r'}
        case $ln in '' | '#'*) continue ;; *=*) ;; *) return 1 ;; esac
        chave=${ln%%=*}
        valor=${ln#*=}
        case $chave in
        chave_acesso) CHAVE_ACESSO=$valor ;;
        senha_vnc) SENHA_VNC=$valor ;;
        *) return 1 ;;
        esac
    done <"$arq"
    local re_chave='^[A-Za-z0-9]{16,64}$'
    local re_senha='^[A-Za-z0-9]{6,8}$'
    [[ $CHAVE_ACESSO =~ $re_chave ]] || return 1
    [[ $SENHA_VNC =~ $re_senha ]] || return 1
    return 0
}

# --------------------------------------------------------------- a tela (droidVNC-NG)

# escuta_vnc: olha /proc/net/tcp{,6} SEM conectar (conectar conta como cliente e acende a tela).
#   0 = a tela escuta só dentro do celular (127.0.0.1 / ::1)
#   1 = não escuta
#   2 = não deu para ler /proc/net (o Android pode negar)
#   3 = escuta FORA do loopback (rede da casa!) na porta da tela ou na do httpd (porta-100)
escuta_vnc() {
    local leu=0 achou=0 fora=0 p hex arq conteudo _sl ender _rem st _resto endereco
    for p in "$DV_VNC_PORTA" "$((DV_VNC_PORTA - 100))"; do
        hex=$(printf '%04X' "$p")
        for arq in "$DV_PROC_NET/tcp" "$DV_PROC_NET/tcp6"; do
            conteudo=$(cat "$arq" 2>/dev/null) || continue
            [ -n "$conteudo" ] || continue
            leu=1
            while read -r _sl ender _rem st _resto; do
                [ "$st" = 0A ] || continue
                case $ender in *":$hex") ;; *) continue ;; esac
                [ "$p" = "$DV_VNC_PORTA" ] && achou=1
                endereco=${ender%:*}
                case $endereco in
                ??????7F | 00000000000000000000000001000000 | 0000000000000000FFFF0000??????7F) ;;
                *) fora=1 ;;
                esac
            done <<EOF
$conteudo
EOF
        done
    done
    [ "$leu" = 1 ] || return 2
    [ "$fora" = 1 ] && return 3
    [ "$achou" = 1 ] && return 0
    return 1
}

# sonda_banner: conecta e lê "RFB 003.008". Só usar quando /proc/net não responde ou
# para confirmar: com a tela ligada, cada sonda conta como um cliente (acende a tela).
sonda_banner() {
    local b=""
    { exec 3<>"/dev/tcp/127.0.0.1/$DV_VNC_PORTA"; } 2>/dev/null || return 1
    IFS= read -r -t 2 -n 12 b <&3 || true
    exec 3<&- 3>&-
    case $b in "RFB 0"*) return 0 ;; esac
    return 1
}

vnc_am() { # vnc_am START|STOP — só estes dois pedidos existem
    local acao=$1 p=$PACOTE_VNC
    case $acao in
    START)
        "$DV_AM" startservice -n "$p/.MainService" -a "$p.ACTION_START" \
            --es "$p.EXTRA_ACCESS_KEY" "$CHAVE_ACESSO" \
            --es "$p.EXTRA_INTERFACE" lo \
            --ei "$p.EXTRA_PORT" "$DV_VNC_PORTA" \
            --es "$p.EXTRA_PASSWORD" "$SENHA_VNC" \
            --ez "$p.EXTRA_VIEW_ONLY" false \
            --ez "$p.EXTRA_SHOW_POINTERS" false \
            --ez "$p.EXTRA_FILE_TRANSFER" false \
            --ez "$p.EXTRA_FALLBACK_SCREEN_CAPTURE" false \
            >>"$DV_LOG/controle.log" 2>&1
        ;;
    STOP)
        "$DV_AM" startservice -n "$p/.MainService" -a "$p.ACTION_STOP" \
            --es "$p.EXTRA_ACCESS_KEY" "$CHAVE_ACESSO" \
            >>"$DV_LOG/controle.log" 2>&1
        ;;
    *) return 1 ;;
    esac
}

trava_pegar() { # uma ligação/parada por vez (mkdir é atômico)
    local i=0
    mkdir -p "$DV_RUN" 2>/dev/null
    while ! mkdir "$DV_RUN/trava" 2>/dev/null; do
        # trava esquecida (processo morto) some depois de 2 min
        if [ -n "$(find "$DV_RUN/trava" -maxdepth 0 -mmin +2 2>/dev/null)" ]; then
            rmdir "$DV_RUN/trava" 2>/dev/null
            continue
        fi
        i=$((i + 1))
        [ "$i" -ge "$DV_ESPERA_TRAVA" ] && return 1
        sleep 0.5
    done
    return 0
}

trava_soltar() { rmdir "$DV_RUN/trava" 2>/dev/null || true; }

marcar_ligado() { [ -f "$MARCA_LIGADO" ] || date +%s >"$MARCA_LIGADO" 2>/dev/null || true; }
desmarcar_ligado() { rm -f "$MARCA_LIGADO"; }

parar_por_exposicao() {
    registrar controle.log "PERIGO: a tela escutava fora do celular; mandei parar"
    vnc_am STOP || true
    desmarcar_ligado
}

# As três ações devolvem UMA linha de resposta no stdout.

acao_status() {
    local e
    escuta_vnc
    e=$?
    case $e in
    3)
        parar_por_exposicao
        echo "erro exposto"
        ;;
    0)
        marcar_ligado
        echo "ok ligado"
        ;;
    *)
        # /proc/net não ajudou: só sonda se achamos que está ligada (sessão aberta)
        if [ -f "$MARCA_LIGADO" ]; then
            if sonda_banner; then
                echo "ok ligado"
            else
                desmarcar_ligado
                echo "ok desligado"
            fi
        else
            echo "ok desligado"
        fi
        ;;
    esac
}

acao_ligar() {
    local e i=0
    trava_pegar || {
        echo "erro ocupado"
        return 0
    }
    escuta_vnc
    e=$?
    if [ "$e" = 3 ]; then
        parar_por_exposicao
        trava_soltar
        echo "erro exposto"
        return 0
    fi
    if [ "$e" = 0 ] || { [ "$e" != 1 ] && sonda_banner; }; then
        marcar_ligado
        trava_soltar
        echo "ok ligado"
        return 0
    fi
    registrar controle.log "ligando a tela"
    vnc_am START || true
    while [ "$i" -lt "$DV_ESPERA_LIGAR" ]; do
        sleep 0.5
        i=$((i + 1))
        escuta_vnc
        e=$?
        if [ "$e" = 3 ]; then
            parar_por_exposicao
            trava_soltar
            echo "erro exposto"
            return 0
        fi
        # sem /proc/net (ou /proc/net filtrado), sonda a cada 2 s
        if [ "$e" = 0 ] || { [ $((i % 4)) = 0 ] && sonda_banner; }; then
            date +%s >"$MARCA_LIGADO" 2>/dev/null || true
            registrar controle.log "tela ligada"
            trava_soltar
            echo "ok ligado"
            return 0
        fi
    done
    # Não deixa pedido pela metade (ex.: tela de permissão aberta esperando alguém).
    registrar controle.log "a tela não ligou a tempo; desfazendo"
    vnc_am STOP || true
    desmarcar_ligado
    trava_soltar
    echo "erro nao_ligou"
}

acao_parar() {
    local e i=0
    trava_pegar || {
        echo "erro ocupado"
        return 0
    }
    escuta_vnc
    e=$?
    if [ "$e" = 1 ] && [ ! -f "$MARCA_LIGADO" ]; then
        trava_soltar
        echo "ok desligado"
        return 0
    fi
    registrar controle.log "parando a tela"
    vnc_am STOP || true
    while [ "$i" -lt "$DV_ESPERA_PARAR" ]; do
        sleep 0.5
        i=$((i + 1))
        escuta_vnc
        e=$?
        if [ "$e" = 1 ] || { [ "$e" = 2 ] && ! sonda_banner; }; then
            desmarcar_ligado
            registrar controle.log "tela parada"
            trava_soltar
            echo "ok desligado"
            return 0
        fi
    done
    registrar controle.log "a tela não parou a tempo"
    trava_soltar
    echo "erro nao_desligou"
}

# Vigia (a cada 30 s pelo supervisor): para a tela se ela escutar fora do celular ou se
# ficar ligada mais que max_sessao_min (rede de segurança caso o DaVinci não mande parar).
vigiar_tela() {
    local e agora desde
    escuta_vnc
    e=$?
    case $e in
    3)
        trava_pegar && {
            parar_por_exposicao
            trava_soltar
        }
        return 0
        ;;
    0) marcar_ligado ;;
    1) desmarcar_ligado ;;
    esac
    [ -f "$MARCA_LIGADO" ] || return 0
    desde=$(cat "$MARCA_LIGADO" 2>/dev/null)
    case $desde in '' | *[!0-9]*) desde=0 ;; esac
    agora=$(date +%s)
    if [ $((agora - desde)) -gt $((MAX_SESSAO_MIN * 60)) ]; then
        registrar controle.log "tela ligada há mais de ${MAX_SESSAO_MIN} min; parando"
        acao_parar >/dev/null
    fi
}
