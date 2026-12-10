#!/data/data/com.termux/files/usr/bin/bash
# Roda UMA vez dentro do Termux, no escritório, durante o preparo.
# Quem chama é o preparar_celular.sh (no Mac): ele copia esta pasta para
# /sdcard/Download/dvprep e digita "bash /sdcard/Download/dvprep/instalar.sh" no Termux.
#
# O que faz:
#   1. busca os segredos no Mac pelo cabo (adb reverse) — eles NÃO passam pelo /sdcard
#   2. instala openssh e socat
#   3. grava ~/.davinci (scripts, config, chave fixa do servidor) e o script de boot.
#      Com São Paulo, o celular.conf traz sp_host/sp_porta e o known_hosts uma 2ª linha
#      (davinci-tunel-sp); o supervisor --conferir confere as duas
#   4. sobe o supervisor e confere que o controle responde
# Progresso em /sdcard/Download/dvprep/progresso.txt (o Mac acompanha; sem segredos).
set -eEu
umask 077

ORIGEM=$(cd "$(dirname "$0")" && pwd)
PROG=$ORIGEM/progresso.txt
DV_DIR=$HOME/.davinci
BOOT=$HOME/.termux/boot/10-davinci-celular

etapa() {
    printf '%s\n' "$*" >>"$PROG"
    printf '\n== %s\n' "$*"
}
falha() {
    etapa "ERRO $*"
    exit 1
}
trap 'falha "parou na linha $LINENO"' ERR

[ -n "${PREFIX:-}" ] && [ -d "$PREFIX" ] || falha "isto precisa rodar dentro do Termux"
: >"$PROG"
etapa "INICIO"

# ------------------------------------------------------------ 1. segredos pelo cabo

ler_entrega() {
    local arq=$ORIGEM/entrega.conf ln
    PORTA_ENTREGA="" TOKEN=""
    [ -r "$arq" ] || falha "falta entrega.conf"
    while IFS= read -r ln || [ -n "$ln" ]; do
        case $ln in
        porta=*) PORTA_ENTREGA=${ln#porta=} ;;
        token=*) TOKEN=${ln#token=} ;;
        '') ;;
        *) falha "entrega.conf com linha estranha" ;;
        esac
    done <"$arq"
    rm -f "$arq"
    local re_porta='^[1-9][0-9]{3,4}$' re_token='^[0-9a-f]{32}$'
    [[ $PORTA_ENTREGA =~ $re_porta ]] || falha "porta de entrega inválida"
    [[ $TOKEN =~ $re_token ]] || falha "token de entrega inválido"
}

receber_segredos() {
    local ln chave valor ca="" sv="" pub="" priv="" fim=0
    if ! { exec 3<>"/dev/tcp/127.0.0.1/$PORTA_ENTREGA"; } 2>/dev/null; then
        falha "não conectou no Mac pelo cabo (adb reverse)"
    fi
    printf 'DV1 %s\n' "$TOKEN" >&3
    IFS= read -r -t 20 ln <&3 || falha "o Mac não respondeu"
    [ "$ln" = DV1 ] || falha "resposta estranha do Mac"
    while IFS= read -r -t 20 ln <&3; do
        [ "$ln" = FIM ] && {
            fim=1
            break
        }
        case $ln in *=*) ;; *) falha "linha estranha nos segredos" ;; esac
        chave=${ln%%=*}
        valor=${ln#*=}
        case $chave in
        chave_acesso) ca=$valor ;;
        senha_vnc) sv=$valor ;;
        chave_publica) pub=$valor ;;
        chave_privada_b64) priv=$valor ;;
        *) falha "campo desconhecido nos segredos" ;;
        esac
    done
    exec 3<&- 3>&-
    [ "$fim" = 1 ] || falha "segredos incompletos"
    local re_ca='^[0-9a-f]{32}$' re_sv='^[A-Za-z0-9]{8}$'
    local re_pub='^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5[0-9A-Za-z+/]+={0,2}( [A-Za-z0-9._@-]{1,64})?$'
    local re_b64='^[A-Za-z0-9+/]+={0,2}$'
    [[ $ca =~ $re_ca ]] || falha "chave de acesso inválida"
    [[ $sv =~ $re_sv ]] || falha "senha da tela inválida"
    [[ $pub =~ $re_pub ]] || falha "chave pública inválida"
    [[ $priv =~ $re_b64 ]] && [ "${#priv}" -ge 100 ] && [ "${#priv}" -le 8000 ] ||
        falha "chave privada inválida"

    mkdir -p "$DV_DIR"
    chmod 700 "$DV_DIR"
    printf 'chave_acesso=%s\nsenha_vnc=%s\n' "$ca" "$sv" >"$DV_DIR/segredos.tmp"
    chmod 600 "$DV_DIR/segredos.tmp"
    mv -f "$DV_DIR/segredos.tmp" "$DV_DIR/segredos"
    printf '%s' "$priv" | base64 -d >"$DV_DIR/id_ed25519.tmp"
    chmod 600 "$DV_DIR/id_ed25519.tmp"
    mv -f "$DV_DIR/id_ed25519.tmp" "$DV_DIR/id_ed25519"
    printf '%s\n' "$pub" >"$DV_DIR/id_ed25519.pub"
    chmod 600 "$DV_DIR/id_ed25519.pub"
}

ler_entrega
receber_segredos
etapa "SEGREDOS recebidos pelo cabo"

# ------------------------------------------------------------ 2. pacotes

etapa "PACOTES (pode levar alguns minutos)"
export DEBIAN_FRONTEND=noninteractive
pkg update -y
yes | pkg upgrade -y -o Dpkg::Options::=--force-confnew
pkg install -y openssh socat termux-am termux-tools findutils coreutils
command -v ssh >/dev/null || falha "ssh não instalou"
command -v socat >/dev/null || falha "socat não instalou"
command -v am >/dev/null || falha "am (termux-am) não instalou"

# ------------------------------------------------------------ 3. arquivos

etapa "ARQUIVOS"
if [ -r "$DV_DIR/supervisor.sh" ]; then
    bash "$DV_DIR/supervisor.sh" --parar || true
fi
for f in comum.sh controle.sh supervisor.sh; do
    cp "$ORIGEM/$f" "$DV_DIR/$f.tmp"
    chmod 700 "$DV_DIR/$f.tmp"
    mv -f "$DV_DIR/$f.tmp" "$DV_DIR/$f"
done
cp "$ORIGEM/celular.conf" "$DV_DIR/celular.conf"
chmod 600 "$DV_DIR/celular.conf"
cp "$ORIGEM/known_hosts" "$DV_DIR/known_hosts"
chmod 600 "$DV_DIR/known_hosts"
mkdir -p "$HOME/.termux/boot" "$DV_DIR/run" "$DV_DIR/log"
chmod 700 "$HOME/.termux/boot" "$DV_DIR/run" "$DV_DIR/log"
cp "$ORIGEM/boot.sh" "$BOOT"
chmod 700 "$BOOT"

# a chave privada recebida tem que ser o par da pública
calc=$(ssh-keygen -y -f "$DV_DIR/id_ed25519" | awk '{print $1" "$2}')
esperado=$(awk '{print $1" "$2}' "$DV_DIR/id_ed25519.pub")
[ "$calc" = "$esperado" ] || falha "a chave privada não é o par da pública"

bash "$DV_DIR/supervisor.sh" --conferir || falha "configuração incompleta"
if grep -q '^sp_host=' "$DV_DIR/celular.conf"; then
    etapa "SAO PAULO: 2º túnel, só da tela, configurado"
fi

# ------------------------------------------------------------ 4. liga e confere

etapa "LIGANDO o supervisor"
nohup sh "$BOOT" >/dev/null 2>&1 &

conferir_controle() {
    local i=0 r=""
    while [ "$i" -lt 30 ]; do
        sleep 1
        i=$((i + 1))
        { exec 4<>/dev/tcp/127.0.0.1/5901; } 2>/dev/null || continue
        printf 'status\n' >&4
        r=""
        IFS= read -r -t 15 r <&4 || true
        exec 4<&- 4>&-
        case $r in "ok "*) return 0 ;; esac
    done
    return 1
}
conferir_controle || falha "o controle não respondeu em 127.0.0.1:5901"

impressao=$(ssh-keygen -lf "$DV_DIR/id_ed25519.pub" | awk '{print $2}')
etapa "PRONTO $impressao"
echo
echo "Pronto. Pode voltar ao Mac. NÃO toque em \"Exit\" na notificação do Termux."
