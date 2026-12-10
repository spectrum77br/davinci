#!/bin/bash
# preparar_celular.sh — prepara UM celular de prontidão, no escritório, pelo cabo USB.
#
# Uso (no Mac, com o celular ligado no cabo e a depuração USB autorizada):
#   infra/celulares-prontidao/celular/preparar_celular.sh --id 7
#
# Antes: cadastre o celular no DaVinci (Celulares) para saber o número (id), baixe os
# APKs (./baixar_apks.sh) e salve a chave pública de host do túnel (ver LEIA-ME.md) e,
# para a tela também por São Paulo (--sp-host), a do servidor de lá.
#
# Pode rodar de novo no mesmo celular: o que já está certo fica como está. Depois do
# verde o script APAGA do Mac a chave privada do túnel, a senha da tela e a chave de
# acesso (ficam só no celular e, a senha, no DaVinci): rodar de novo o preparo inteiro
# cria chave e senha NOVAS, que se colam de novo no DaVinci.
#
# Opções:
#   --id N               número do celular no DaVinci (1 a 999)            [obrigatório]
#   --serial S           qual aparelho, se houver mais de um no cabo
#   --host H             endereço do túnel (padrão app.hadken.com)
#   --porta P            porta do túnel (padrão 2222)
#   --chave-servidor F   chave pública de host do túnel (padrão ~/.davinci-celulares/servidor_tunel_ed25519.pub)
#   --sp-host H          liga o 2º túnel, SÓ da tela, até o servidor de São Paulo (ex. tela-sp.hadken.com);
#                        sem esta opção, nada de São Paulo (o celular fica como antes)
#   --sp-porta P         porta do túnel de São Paulo (padrão 2222)
#   --sp-chave-servidor F  chave pública de host do túnel de São Paulo
#                        (padrão ~/.davinci-celulares/servidor_tunel_sp_ed25519.pub)
#   --apks DIR           pasta com os APKs (padrão ~/.davinci-celulares/apks)
#   --nova-chave         gera outra chave do túnel (tem que colar de novo no DaVinci)
#   --nova-senha         gera outra senha da tela e chave de acesso (atualizar no DaVinci)
#   --pular-apks         não mexe nos apps instalados
#   --pular-termux       não refaz a parte do Termux (só com a chave e a senha de antes no Mac)
#   --so-testar          só as conferências (Hiddify só no Chrome, controle, tela, reinício)
#   --sem-reiniciar      pula o teste de reinício
#   --manter-depuracao   no fim, NÃO desliga a depuração USB
#   --ajuda
set -euo pipefail
umask 077

AQUI=$(cd "$(dirname "$0")" && pwd)
AJUDA_PY=$AQUI/ajuda_preparo.py
MANIFESTO=$AQUI/apks.manifesto
BASE=${DAVINCI_CELULARES_DIR:-$HOME/.davinci-celulares}

ID=""
SERIAL=""
HOST=app.hadken.com
PORTA_TUNEL=2222
USUARIO_TUNEL=tunel
CHAVE_SERVIDOR=$BASE/servidor_tunel_ed25519.pub
SP_HOST=""
SP_PORTA=2222
CHAVE_SERVIDOR_SP=$BASE/servidor_tunel_sp_ed25519.pub
SP_OPCAO=0
APKS=$BASE/apks
NOVA_CHAVE=0
NOVA_SENHA=0
PULAR_APKS=0
PULAR_TERMUX=0
SO_TESTAR=0
SEM_REINICIAR=0
MANTER_DEPURACAO=0
MAX_SESSAO_MIN=30

PKG_VNC=net.christianbeier.droidvnc_ng
PKG_TERMUX=com.termux
PKG_BOOT=com.termux.boot
PKG_HIDDIFY=app.hiddify.com
PKG_CHROME=com.android.chrome
DIR_DEFAULTS=/sdcard/Android/data/$PKG_VNC/files
DIR_PREP=/sdcard/Download/dvprep

# ------------------------------------------------------------------ mensagens

diga() { printf '%s\n' "$*"; }
passo() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
aviso() { printf '\033[33mATENÇÃO:\033[0m %s\n' "$*" >&2; }
pare() {
    printf '\033[31mPAROU:\033[0m %s\n' "$*" >&2
    exit 1
}
py() { /usr/bin/env python3 -I "$AJUDA_PY" "$@"; }

uso() {
    sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
    exit "${1:-0}"
}

while [ $# -gt 0 ]; do
    case $1 in
    --id) ID=${2:-}; shift 2 ;;
    --serial) SERIAL=${2:-}; shift 2 ;;
    --host) HOST=${2:-}; shift 2 ;;
    --porta) PORTA_TUNEL=${2:-}; shift 2 ;;
    --chave-servidor) CHAVE_SERVIDOR=${2:-}; shift 2 ;;
    --sp-host) SP_HOST=${2:-}; SP_OPCAO=1; shift 2 ;;
    --sp-porta) SP_PORTA=${2:-}; SP_OPCAO=1; shift 2 ;;
    --sp-chave-servidor) CHAVE_SERVIDOR_SP=${2:-}; SP_OPCAO=1; shift 2 ;;
    --apks) APKS=${2:-}; shift 2 ;;
    --nova-chave) NOVA_CHAVE=1; shift ;;
    --nova-senha) NOVA_SENHA=1; shift ;;
    --pular-apks) PULAR_APKS=1; shift ;;
    --pular-termux) PULAR_TERMUX=1; shift ;;
    --so-testar) SO_TESTAR=1; shift ;;
    --sem-reiniciar) SEM_REINICIAR=1; shift ;;
    --manter-depuracao) MANTER_DEPURACAO=1; shift ;;
    --ajuda | -h | --help) uso 0 ;;
    *) diga "opção desconhecida: $1"; uso 2 ;;
    esac
done

re_id='^[1-9][0-9]{0,2}$'
re_host='^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$'
re_porta='^[1-9][0-9]{0,4}$'
[[ $ID =~ $re_id ]] || pare "informe --id com o número do celular no DaVinci (1 a 999)"
[[ $HOST =~ $re_host ]] || pare "--host inválido"
[[ $PORTA_TUNEL =~ $re_porta ]] && [ "$PORTA_TUNEL" -le 65535 ] || pare "--porta inválida"
if [ -n "$SP_HOST" ]; then
    [[ $SP_HOST =~ $re_host ]] || pare "--sp-host inválido"
    [[ $SP_PORTA =~ $re_porta ]] && [ "$SP_PORTA" -le 65535 ] || pare "--sp-porta inválida"
    # o servidor da Alemanha veria a chave do celular em duas conexões ("Chave usada em dois lugares")
    [ "$SP_HOST:$SP_PORTA" != "$HOST:$PORTA_TUNEL" ] || pare "--sp-host/--sp-porta iguais ao túnel da Alemanha (--host/--porta)"
    # a configuração de São Paulo só chega ao celular no passo do Termux
    [ "$PULAR_TERMUX" = 0 ] && [ "$SO_TESTAR" = 0 ] ||
        pare "o túnel de São Paulo vai para o celular no passo do Termux: rode sem --pular-termux e sem --so-testar"
elif [ "$SP_OPCAO" = 1 ]; then
    pare "falta o --sp-host (endereço de São Paulo): --sp-porta e --sp-chave-servidor só valem com ele"
fi
PORTA_VNC=$((15900 + ID))
PORTA_CTL=$((16900 + ID))
PASTA=$BASE/celular-$ID

# ------------------------------------------------------------------ adb

ADB=(adb)
# stdin sempre de /dev/null: o "adb shell" engoliria o resto de um "while read"
A() { "${ADB[@]}" "$@" </dev/null; }
# S: comando no celular, sem o \r que algumas versões do adb põem
S() { "${ADB[@]}" shell "$@" </dev/null | tr -d '\r'; }

TMP=""
SERV_PID=""
PORTA_REVERSE=""
PREP_NO_CELULAR=0
FORWARDS=()
TELA_ACESA_NO_CABO=0

limpar() {
    set +e
    # devolve o "tela acesa no cabo" (só se fomos nós que ligamos)
    [ "$TELA_ACESA_NO_CABO" = 1 ] && S svc power stayon false >/dev/null 2>&1
    [ -n "$SERV_PID" ] && kill "$SERV_PID" 2>/dev/null
    [ -n "$PORTA_REVERSE" ] && A reverse --remove "tcp:$PORTA_REVERSE" >/dev/null 2>&1
    [ "$PREP_NO_CELULAR" = 1 ] && S rm -rf "$DIR_PREP" >/dev/null 2>&1
    local f
    for f in ${FORWARDS[@]+"${FORWARDS[@]}"}; do
        A forward --remove "tcp:$f" >/dev/null 2>&1
    done
    [ -n "$TMP" ] && rm -rf "$TMP"
}
trap limpar EXIT

FWD_CTL=""
FWD_VNC=""

abrir_forwards() { # Mac 127.0.0.1:<livre> -> celular 127.0.0.1:5901 (controle) e :5900 (tela)
    local p
    p=$(A forward tcp:0 tcp:5901 | tr -d '\r')
    [[ $p =~ ^[0-9]+$ ]] || pare "adb forward falhou"
    FWD_CTL=$p
    FORWARDS+=("$p")
    p=$(A forward tcp:0 tcp:5900 | tr -d '\r')
    [[ $p =~ ^[0-9]+$ ]] || pare "adb forward falhou"
    FWD_VNC=$p
    FORWARDS+=("$p")
}

controle() { # controle <start|stop|status> <tempo> -> imprime a resposta
    py linha --porta "$FWD_CTL" --comando "$1" --tempo "$2" || true
}

# ------------------------------------------------------------------ 1. Mac e aparelho

conferir_mac() {
    passo "Conferindo o Mac"
    command -v adb >/dev/null || pare "falta o adb (brew install android-platform-tools)"
    command -v ssh-keygen >/dev/null || pare "falta o ssh-keygen"
    command -v python3 >/dev/null || pare "falta o python3"
    [ -t 0 ] || pare "rode num Terminal (o script faz perguntas)"
    mkdir -p "$BASE"
    chmod 700 "$BASE"
    TMP=$(mktemp -d "${TMPDIR:-/tmp}/dvcel.XXXXXX")
}

escolher_aparelho() {
    passo "Procurando o celular no cabo"
    local lista n
    lista=$(adb devices | awk 'NR>1 && NF>=2 {print $1" "$2}')
    if [ -z "$SERIAL" ]; then
        n=$(printf '%s\n' "$lista" | grep -c ' device$' || true)
        if printf '%s\n' "$lista" | grep -q ' unauthorized$'; then
            pare "o celular pediu autorização: desbloqueie a tela e toque em \"Permitir\" (marque \"Sempre permitir\")"
        fi
        [ "$n" = 1 ] || pare "preciso de exatamente 1 celular no cabo (achei $n). Use --serial."
        SERIAL=$(printf '%s\n' "$lista" | awk '$2=="device"{print $1}')
    else
        printf '%s\n' "$lista" | grep -q "^$SERIAL device$" || pare "não achei o aparelho $SERIAL pronto no cabo"
    fi
    ADB=(adb -s "$SERIAL")
}

conferir_android() {
    passo "Conferindo o Android"
    local sdk versao fab modelo abi
    sdk=$(S getprop ro.build.version.sdk)
    versao=$(S getprop ro.build.version.release)
    fab=$(S getprop ro.product.manufacturer)
    modelo=$(S getprop ro.product.model)
    abi=$(S getprop ro.product.cpu.abi)
    diga "Aparelho: $fab $modelo, Android $versao (SDK $sdk), $abi"
    [[ $sdk =~ ^[0-9]+$ ]] || pare "não consegui ler a versão do Android"
    [ "$sdk" -ge 34 ] || pare "precisa de Android 14 ou mais novo (este é $versao)"
    [ "$sdk" -ge 36 ] && aviso "Android 16+: apps podem recusar toque vindo da acessibilidade. O plano prefere Android 14/15. Nunca ligue a \"Proteção avançada\"."
    case $fab in
    [Xx]iaomi | [Rr]edmi | POCO | [Pp]oco)
        aviso "Xiaomi: os ajustes pelo cabo exigem \"Depuração USB (configurações de segurança)\", que pede conta Mi. O plano recomenda evitar Xiaomi."
        ;;
    esac
    [ "$abi" = arm64-v8a ] || pare "o Hiddify da lista é arm64 e este aparelho é $abi"
    INFO_APARELHO="$fab $modelo / Android $versao (SDK $sdk) / serial $SERIAL"
}

conferir_bloqueio() {
    passo "Conferindo o bloqueio de tela"
    local v d
    v=$(S locksettings verify 2>&1 || true)
    case $v in
    *"verified successfully"*) ;;
    *) pare "o celular tem senha, PIN ou padrão de tela. Tire em Configurações › Tela de bloqueio › Nenhum e rode de novo." ;;
    esac
    d=$(S locksettings get-disabled 2>&1 || true)
    if [ "$d" != true ]; then
        S locksettings set-disabled true >/dev/null 2>&1 || true
        d=$(S locksettings get-disabled 2>&1 || true)
        [ "$d" = true ] || aviso "não consegui pôr a tela de bloqueio em \"Nenhum\" (está em \"Deslizar\"); ajuste à mão"
    fi
    diga "Sem senha de tela (decisão do dono, plano item 7.4)."
}

conferir_vpns() {
    passo "Procurando outros apps de VPN/túnel"
    local saida pacotes outros="" p lock app
    saida=$(S cmd package query-services -a android.net.VpnService 2>/dev/null || true)
    pacotes=$(printf '%s\n' "$saida" | grep -oE 'packageName=[A-Za-z0-9_.]+' | sed 's/packageName=//' | sort -u || true)
    for p in $pacotes; do
        [ "$p" = "$PKG_HIDDIFY" ] || outros="$outros $p"
    done
    if [ -n "$outros" ]; then
        diga "Apps de VPN encontrados:$outros"
        diga "Remova (app comum):   adb -s $SERIAL shell pm uninstall --user 0 <pacote>"
        diga "ou desative (do sistema, ex. Secure Wi-Fi da Samsung): adb -s $SERIAL shell pm disable-user --user 0 <pacote>"
        pare "o celular só pode ter o Hiddify como VPN (o Android aceita um túnel por vez)"
    fi
    lock=$(S settings get secure always_on_vpn_lockdown 2>/dev/null || true)
    app=$(S settings get secure always_on_vpn_app 2>/dev/null || true)
    [ "$lock" = 1 ] && pare "\"Bloquear conexões sem VPN\" está ligado: isso cortaria o túnel do DaVinci. Desligue em Configurações › VPN."
    case $app in '' | null | "$PKG_HIDDIFY") ;; *) pare "VPN sempre ativa aponta para $app; desligue" ;; esac
    diga "Ok: nenhuma outra VPN."
}

# ------------------------------------------------------------------ 2. pasta local

preparar_pasta() {
    passo "Pasta deste celular no Mac: $PASTA"
    mkdir -p "$PASTA"
    chmod 700 "$PASTA"
    # Chave ou senha novas só valem indo para o Termux (o celular guarda as dele).
    if [ "$PULAR_TERMUX" = 1 ] && { [ "$NOVA_CHAVE" = 1 ] || [ "$NOVA_SENHA" = 1 ] ||
        [ ! -f "$PASTA/id_ed25519" ] || [ ! -f "$PASTA/senha_vnc" ] || [ ! -f "$PASTA/chave_acesso" ]; }; then
        pare "chave ou senha novas precisam ir para o celular (a do preparo anterior foi apagada do Mac depois do verde): rode sem --pular-termux"
    fi
    if [ "$NOVA_CHAVE" = 1 ] && [ -f "$PASTA/id_ed25519" ]; then
        mv -f "$PASTA/id_ed25519" "$PASTA/id_ed25519.antiga"
        mv -f "$PASTA/id_ed25519.pub" "$PASTA/id_ed25519.pub.antiga"
        aviso "chave antiga guardada como id_ed25519.antiga; a nova precisa ser colada no DaVinci"
    fi
    if [ ! -f "$PASTA/id_ed25519" ] && [ -f "$PASTA/id_ed25519.pub" ]; then
        # Depois do verde o Mac apaga a privada (só o celular a tem): chave nova.
        mv -f "$PASTA/id_ed25519.pub" "$PASTA/id_ed25519.pub.antiga"
        aviso "a chave privada deste celular não está mais no Mac (apagada depois do verde): vou criar uma NOVA; cole a nova no DaVinci"
    fi
    if [ ! -f "$PASTA/id_ed25519" ]; then
        ssh-keygen -q -t ed25519 -N "" -C "davinci-celular-$ID" -f "$PASTA/id_ed25519"
        diga "Chave do túnel criada."
    fi
    if [ "$NOVA_SENHA" = 1 ] || [ ! -f "$PASTA/senha_vnc" ] || [ ! -f "$PASTA/chave_acesso" ]; then
        py aleatorio --tipo senha --tam 8 >"$PASTA/senha_vnc"
        py aleatorio --tipo hex --tam 32 >"$PASTA/chave_acesso"
        diga "Senha da tela e chave de acesso criadas."
    fi
    chmod 600 "$PASTA"/id_ed25519 "$PASTA"/id_ed25519.pub "$PASTA"/senha_vnc "$PASTA"/chave_acesso
    printf 'celular %s\naparelho %s\npreparado em %s\nportas %s (tela) %s (controle)\n' \
        "$ID" "$INFO_APARELHO" "$(date '+%d/%m/%Y %H:%M')" "$PORTA_VNC" "$PORTA_CTL" >"$PASTA/info.txt"
    if [ -n "$SP_HOST" ]; then
        printf 'sao paulo %s:%s porta %s (só a tela)\n' "$SP_HOST" "$SP_PORTA" "$PORTA_VNC" >>"$PASTA/info.txt"
    fi
}

# ler_chave_servidor <arquivo> <apelido>: põe em LINHA_KH a linha do known_hosts
# ("<apelido> ssh-ed25519 AAAA…") e mostra a impressão digital.
ler_chave_servidor() {
    local arq=$1 apelido=$2 linha
    [ -r "$arq" ] || pare "falta $arq (chave pública de host do túnel; ver LEIA-ME.md › Antes de começar). Nunca use ssh-keyscan."
    # aceita o .pub do servidor ou a linha "known_hosts" (<apelido> ssh-ed25519 …); a linha
    # com o apelido do OUTRO servidor não passa (davinci-tunel × davinci-tunel-sp)
    linha=$(sed "s/^$apelido //" "$arq" |
        grep -E '^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5[0-9A-Za-z+/]+={0,2}( .*)?$' | head -1 || true)
    [ -n "$linha" ] || pare "$arq não é uma chave ssh-ed25519"
    LINHA_KH="$apelido $(printf '%s\n' "$linha" | awk '{print $1" "$2}')"
    printf '%s\n' "$linha" >"$TMP/servidor.pub"
    diga "Impressão digital: $(ssh-keygen -lf "$TMP/servidor.pub" | awk '{print $2}')"
    diga "(compare com a que o dono do servidor informou)"
}

conferir_chave_servidor() {
    passo "Chave fixa do servidor do túnel"
    ler_chave_servidor "$CHAVE_SERVIDOR" davinci-tunel
    KNOWN_HOSTS_LINHA=$LINHA_KH
    [ -n "$SP_HOST" ] || return 0
    passo "Chave fixa do servidor de São Paulo (só a tela)"
    ler_chave_servidor "$CHAVE_SERVIDOR_SP" davinci-tunel-sp
    KNOWN_HOSTS_LINHA_SP=$LINHA_KH
    # cada servidor gera a sua: chave igual = arquivo trocado (o túnel de lá nunca subiria)
    [ "${KNOWN_HOSTS_LINHA_SP#davinci-tunel-sp }" != "${KNOWN_HOSTS_LINHA#davinci-tunel }" ] ||
        pare "a chave de São Paulo ($CHAVE_SERVIDOR_SP) é a mesma da Alemanha: confira os arquivos"
}

# ------------------------------------------------------------------ 3. apps

sha_instalado() { # sha256 do base.apk instalado (vazio se não instalado)
    local caminho
    caminho=$(S pm path "$1" 2>/dev/null | grep -m1 'base.apk' | sed 's/^package://' || true)
    [ -n "$caminho" ] || return 0
    S sha256sum "$caminho" 2>/dev/null | awk '{print $1}' || true
}

instalar_apks() {
    passo "Apps (conferidos pelo sha256 e pela assinatura)"
    local pacote arquivo versao sha cert fonte motivo atual saida
    [ -d "$APKS" ] || pare "falta a pasta $APKS (rode ./baixar_apks.sh)"
    # Tela acesa enquanto está no cabo: o aviso do Play Protect some se a tela apaga
    # (FOSSiBOT S7, 09/12: a tela apagava em 15 s e a instalação era recusada sozinha).
    S svc power stayon usb >/dev/null 2>&1 && TELA_ACESA_NO_CABO=1
    S input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true
    diga "Fique com o celular na mão. Se aparecer \"App de risco bloqueado\" (Play Protect) para"
    diga "Termux, Termux:Boot ou droidVNC-NG: toque em \"Mais detalhes\" › \"Instalar assim mesmo\"."
    diga "(o aviso é porque o app não veio da Play Store; o arquivo já foi conferido acima)"
    while IFS='|' read -r pacote arquivo versao sha cert fonte; do
        case $pacote in '' | '#'*) continue ;; esac
        # Hiddify da Play Store (mesmo app oficial, assinatura da Play): fica como está.
        # Trocar pelo do GitHub exigiria desinstalar e perder o link já importado.
        if [ "$pacote" = "$PKG_HIDDIFY" ] && case $(S pm list packages -i "$pacote" 2>/dev/null || true) in *"package:$pacote "*"installer=com.android.vending"*) true ;; *) false ;; esac; then
            diga "$pacote: já instalado pela Play Store (fica como está)"
            continue
        fi
        motivo=$(py conferir-apk --apk "$APKS/$arquivo" --sha256 "$sha" --cert "$cert" || true)
        [ "$motivo" = ok ] || pare "$arquivo: $motivo (baixe de novo de $fonte)"
        atual=$(sha_instalado "$pacote")
        if [ "$atual" = "$sha" ]; then
            diga "$pacote $versao: já instalado"
            continue
        fi
        diga "$pacote $versao: instalando..."
        saida=$(A install -r "$APKS/$arquivo" 2>&1 || true)
        case $saida in
        *Success*) diga "  instalado" ;;
        *UPDATE_INCOMPATIBLE*)
            pare "já existe um $pacote de outra fonte (assinatura diferente). Desinstale: adb -s $SERIAL uninstall $pacote — e rode de novo"
            ;;
        *VERSION_DOWNGRADE*)
            pare "o celular tem um $pacote mais novo que o da lista; atualize apks.manifesto ou desinstale"
            ;;
        *VERIFICATION_FAILURE*)
            diga "$saida"
            pare "o Play Protect recusou $arquivo (ninguém tocou em \"Mais detalhes › Instalar assim mesmo\" a tempo). Rode de novo com o celular na mão."
            ;;
        *)
            diga "$saida"
            pare "não instalou $arquivo. Se foi o Play Protect/Auto Blocker: desligue o Auto Blocker (Samsung) e tente de novo."
            ;;
        esac
    done <"$MANIFESTO"
}

# ------------------------------------------------------------------ 4. ajustes

ajustes_bateria() {
    passo "Bateria: apps sempre acordados"
    local p lista
    for p in "$PKG_TERMUX" "$PKG_BOOT" "$PKG_VNC" "$PKG_HIDDIFY"; do
        S cmd deviceidle whitelist "+$p" >/dev/null 2>&1 || true
        S cmd appops set "$p" RUN_IN_BACKGROUND allow 2>/dev/null || true
        S cmd appops set "$p" RUN_ANY_IN_BACKGROUND allow 2>/dev/null || true
        S cmd appops set "$p" AUTO_REVOKE_PERMISSIONS_IF_UNUSED ignore 2>/dev/null || true
        S cmd app_hibernation set-state --global "$p" false >/dev/null 2>&1 || true
    done
    lista=$(S cmd deviceidle whitelist 2>/dev/null || true)
    case $lista in *"$PKG_TERMUX"*) ;; *) pare "o Termux não entrou na lista de bateria liberada" ;; esac
    case $lista in *"$PKG_VNC"*) ;; *) pare "o droidVNC-NG não entrou na lista de bateria liberada" ;; esac
    diga "Termux, droidVNC-NG e Hiddify liberados (nem economia nem \"pausar app sem uso\")"
    S settings put global settings_enable_monitor_phantom_procs false || pare "não consegui desligar o phantom process killer"
    diga "Android não mata os processos do Termux (phantom process killer desligado)"
}

ajustes_permissoes() {
    passo "Permissões e ajustes"
    local atual chrome comp=$PKG_VNC/.InputService
    S cmd appops set "$PKG_VNC" PROJECT_MEDIA allow || pare "não consegui dar a permissão fixa de ver a tela"
    diga "droidVNC-NG: ver a tela sem perguntar"

    # Atenção: "am force-stop" no droidVNC-NG tira ele da acessibilidade. Nada de
    # force-stop depois daqui.
    atual=$(S settings get secure enabled_accessibility_services || true)
    case $atual in
    *"$PKG_VNC/"*InputService*) ;;
    '' | null) S settings put secure enabled_accessibility_services "$comp" ;;
    *) S settings put secure enabled_accessibility_services "$comp:$atual" ;;
    esac
    S settings put secure accessibility_enabled 1
    conferir_acessibilidade
    diga "droidVNC-NG: tocar e digitar (acessibilidade)"

    S pm grant "$PKG_VNC" android.permission.POST_NOTIFICATIONS 2>/dev/null || true
    S pm grant "$PKG_TERMUX" android.permission.POST_NOTIFICATIONS 2>/dev/null || true
    S pm grant "$PKG_TERMUX" android.permission.READ_EXTERNAL_STORAGE 2>/dev/null || true
    S pm grant "$PKG_TERMUX" android.permission.WRITE_EXTERNAL_STORAGE 2>/dev/null || true

    S settings put system screen_off_timeout 600000 || aviso "não consegui pôr a tela para apagar em 10 min"
    diga "Tela apaga em 10 min"

    S cmd location set-location-enabled false 2>/dev/null || S settings put secure location_mode 0 ||
        aviso "não consegui desligar a localização; desligue à mão"
    diga "Localização desligada"

    S settings put global ota_disable_automatic_update 1 2>/dev/null || true
    diga "Atualização automática do sistema desligada (confira também no menu do fabricante)"

    chrome=$(S pm path "$PKG_CHROME" 2>/dev/null || true)
    case $chrome in
    *package:*)
        S pm grant "$PKG_CHROME" android.permission.CAMERA || aviso "não consegui liberar a câmera do Chrome"
        S pm revoke "$PKG_CHROME" android.permission.ACCESS_FINE_LOCATION 2>/dev/null || true
        S pm revoke "$PKG_CHROME" android.permission.ACCESS_COARSE_LOCATION 2>/dev/null || true
        diga "Chrome: câmera liberada, localização negada"
        ;;
    *) aviso "o Chrome não está instalado: a facial do ML abre no Chrome; instale e rode de novo" ;;
    esac
}

esperar_acessibilidade_ligada() { # até 60 s pelo serviço de toque ATIVO (não só configurado)
    local n=0 saida
    # (sem "| grep -q": com pipefail, o grep saindo cedo faria o pipe falhar)
    while :; do
        saida=$(S dumpsys accessibility 2>/dev/null || true)
        [ "$(printf '%s\n' "$saida" | grep -c "Bound services:.*label=droidVNC-NG" || true)" -gt 0 ] && break
        sleep 2
        n=$((n + 1))
        [ "$n" -lt 30 ] || pare "o toque do droidVNC-NG (acessibilidade) está configurado mas não ligou em 60 s; desligue e ligue em Configurações › Acessibilidade › droidVNC-NG"
    done
    diga "droidVNC-NG: toque (acessibilidade) ativo"
}

# O droidVNC-NG oficial não grava log (a versão do GitHub sai sem). Para saber se o
# defaults.json valeu, lemos a tela de ajustes dele: senha da tela com o tamanho certo
# e "Iniciar no arranque" desligado.
conferir_defaults_na_tela() {
    local xml r tam=0 tela larg alt
    [ -f "$PASTA/senha_vnc" ] && tam=$(tr -d '\n' <"$PASTA/senha_vnc" | wc -c | tr -d ' ')
    tela=$(S wm size 2>/dev/null | awk '/size/ {print $NF}' | tail -1)
    larg=${tela%x*}
    alt=${tela#*x}
    case "$larg$alt" in '' | *[!0-9]*) larg=720 alt=1600 ;; esac
    S am start -n "$PKG_VNC/.MainActivity" >/dev/null 2>&1 || true
    sleep 3
    S input swipe $((larg / 2)) $((alt * 3 / 10)) $((larg / 2)) $((alt * 9 / 10)) 300 >/dev/null 2>&1 || true
    S input swipe $((larg / 2)) $((alt * 3 / 10)) $((larg / 2)) $((alt * 9 / 10)) 300 >/dev/null 2>&1 || true
    sleep 1
    S uiautomator dump /sdcard/dvprep_ui.xml >/dev/null 2>&1 || true
    xml=$(S cat /sdcard/dvprep_ui.xml 2>/dev/null || true)
    S rm -f /sdcard/dvprep_ui.xml >/dev/null 2>&1 || true
    S input keyevent KEYCODE_HOME >/dev/null 2>&1 || true
    r=$(printf '%s' "$xml" | /usr/bin/env python3 -I -c '
import re, sys
x = sys.stdin.read(); tam = int(sys.argv[1])
def no(rid):
    m = re.search(r"<node [^>]*resource-id=\"net\.christianbeier\.droidvnc_ng:id/" + rid + r"\"[^>]*>", x)
    return m.group(0) if m else None
p, b = no("settings_password"), no("settings_start_on_boot")
if not p or not b:
    print("nao_achei_os_campos"); sys.exit()
senha = re.search(r" text=\"([^\"]*)\"", p).group(1)
if re.search(r" checked=\"([^\"]*)\"", b).group(1) != "false":
    print("liga_sozinho_no_boot")
elif not senha or (tam and len(senha) != tam):
    print("senha_diferente")
else:
    print("ok")
' "$tam" || true)
    case $r in
    ok) diga "droidVNC-NG: defaults.json valendo (senha da tela e \"não ligar sozinho\")" ;;
    *) pare "o droidVNC-NG não está com a configuração do preparo ($r) — sem ela o app pode ligar sozinho, sem senha, na rede da casa" ;;
    esac
}

conferir_acessibilidade() {
    local atual
    atual=$(S settings get secure enabled_accessibility_services || true)
    case $atual in
    *"$PKG_VNC/"*InputService*) ;;
    *) pare "o droidVNC-NG não está na acessibilidade (sem isso não há toque nem início sem ninguém)" ;;
    esac
}

defaults_droidvnc() {
    passo "droidVNC-NG: só dentro do celular, com senha, sem ligar sozinho"
    local lido
    py defaults --pasta "$PASTA" --saida "$TMP/defaults.json"
    S am force-stop "$PKG_VNC"
    # o app cria a própria pasta (com o dono certo) ao subir o serviço; sem a chave de
    # acesso ele não liga nada e para em seguida
    S am startservice -n "$PKG_VNC/.MainService" -a "$PKG_VNC.ACTION_GET_CLIENTS" >/dev/null 2>&1 || true
    sleep 2
    S "ls -d $DIR_DEFAULTS" >/dev/null 2>&1 || S mkdir -p "$DIR_DEFAULTS"
    A push "$TMP/defaults.json" "$DIR_DEFAULTS/defaults.json" >/dev/null
    lido=$(S cat "$DIR_DEFAULTS/defaults.json")
    [ "$lido" = "$(cat "$TMP/defaults.json")" ] || pare "o defaults.json gravado no celular não confere"
    rm -f "$TMP/defaults.json"
    S am force-stop "$PKG_VNC"
    diga "defaults.json gravado (a leitura pelo app é conferida no teste)"
}

# ------------------------------------------------------------------ 4b. Hiddify só no Chrome

# Com o "Roteamento por aplicativo" desligado, o Hiddify leva TODOS os apps pela VPN,
# inclusive o Termux: os túneis saem pelo IP da loja, que recusa o nosso servidor, e o
# celular fica sem sinal no DaVinci (celular 1, 10/12). Quem a VPN leva, o Android diz
# no dumpsys connectivity ("Uids: <{...}>"); o uid de cada app, no dumpsys package.
HIDDIFY_CERTO="No Hiddify: Configurações › Roteamento › Roteamento por aplicativo LIGADO, Apenas proxy, Escolher aplicativos: só o Chrome"

uid_do_app() { # uid_do_app <pacote> -> uid (vazio se não está instalado)
    # o awk lê até o fim: um grep -m1 fecharia o pipe cedo e, com pipefail, o pipe falharia
    S dumpsys package "$1" 2>/dev/null |
        awk '!u && match($0, /userId=[0-9]+/) { u = substr($0, RSTART + 7, RLENGTH - 7) } END { print u }' || true
}

ler_vpn() { # ler_vpn --uid N [--uid M] -> sem_vpn | "vpn …", "outros …" e "<uid> <estado>"
    S dumpsys connectivity 2>/dev/null | py vpn-apps "$@" || true
}

conferir_hiddify() {
    passo "Hiddify: a VPN leva só o Chrome (o Termux fica fora)"
    local u_termux u_chrome r resp n estado_t estado_c="" outros tudo_certo=1
    local -a args
    u_termux=$(uid_do_app "$PKG_TERMUX")
    [[ $u_termux =~ ^[0-9]+$ ]] || pare "não consegui ler o uid do Termux ($PKG_TERMUX está instalado?)"
    args=(--uid "$u_termux")
    u_chrome=$(uid_do_app "$PKG_CHROME")
    if [[ $u_chrome =~ ^[0-9]+$ ]]; then
        args+=(--uid "$u_chrome")
    else
        u_chrome=""
        tudo_certo=0
        aviso "o Chrome não está instalado: confiro só o Termux"
    fi

    r=$(ler_vpn "${args[@]}")
    while [ "$r" = sem_vpn ]; do
        diga "A VPN está desligada. No celular: abra o Hiddify e ligue qualquer loja."
        read -r -p "Com a VPN ligada, aperte Enter (ou digite p para pular a conferência): " resp
        if [ "$resp" = p ] || [ "$resp" = P ]; then
            aviso "Hiddify NÃO conferido! Com o Roteamento por aplicativo desligado, ligar a VPN leva o Termux junto: os túneis caem e o celular fica SEM SINAL no DaVinci. Antes de entregar o celular: $HIDDIFY_CERTO."
            return 0
        fi
        diga "Esperando a VPN aparecer no Android (até 30 s)..."
        n=0
        while :; do
            r=$(ler_vpn "${args[@]}")
            [ "$r" = sem_vpn ] || break
            n=$((n + 1))
            [ "$n" -lt 10 ] || break
            sleep 3
        done
        if [ "$r" = sem_vpn ]; then
            diga "A VPN não apareceu em 30 s. Confira no Hiddify se ela ligou mesmo."
        fi
    done

    estado_t=$(printf '%s\n' "$r" | awk -v u="$u_termux" '$1 == u { print $2 }')
    [ -z "$u_chrome" ] || estado_c=$(printf '%s\n' "$r" | awk -v u="$u_chrome" '$1 == u { print $2 }')
    outros=$(printf '%s\n' "$r" | awk '$1 == "outros" { print $2 }')
    diga "A VPN leva os uids $(printf '%s\n' "$r" | sed -n 's/^vpn //p') (Termux $u_termux${u_chrome:+, Chrome $u_chrome})"
    case $estado_t in
    fora) ;;
    dentro)
        diga "A VPN leva o Termux: os túneis do DaVinci saem pelo IP da loja, que recusa o nosso servidor, e o celular fica sem sinal."
        pare "$HIDDIFY_CERTO; depois desligue e ligue a VPN e rode de novo"
        ;;
    *)
        tudo_certo=0
        aviso "não consegui ler pelo Android se a VPN leva o Termux. Confira à mão: $HIDDIFY_CERTO."
        ;;
    esac
    case $estado_c in
    dentro | '') ;;
    fora)
        tudo_certo=0
        aviso "o Chrome está FORA da VPN: a facial não vai sair pelo IP da loja. $HIDDIFY_CERTO; depois desligue e ligue a VPN."
        ;;
    *) tudo_certo=0 ;; # desconhecido: o aviso do Termux já pediu para conferir à mão
    esac
    case $outros in
    0) ;;
    *[!0-9]* | '') tudo_certo=0 ;;
    *)
        tudo_certo=0
        # sem o Chrome no celular, tudo o que a VPN leva é "outro": o aviso de cima basta
        [ -z "$u_chrome" ] ||
            aviso "a VPN leva também outros apps além do Chrome (uids a mais: $outros). Não derruba os túneis, mas o certo é: $HIDDIFY_CERTO."
        ;;
    esac
    if [ "$tudo_certo" = 1 ]; then
        diga "Ok: a VPN leva só o Chrome."
    elif [ "$estado_t" = fora ]; then
        diga "Ok: o Termux fica fora da VPN (os túneis não caem)."
    fi
    diga "Já pode desligar a VPN no Hiddify."
}

# ------------------------------------------------------------------ 5. Termux

termux() {
    passo "Termux (uma vez só: você confirma na tela do celular)"
    local token progresso visto n limite r
    S am start -n "$PKG_BOOT/.BootActivity" >/dev/null 2>&1 || true
    sleep 2
    S input keyevent KEYCODE_HOME >/dev/null 2>&1 || true

    mkdir -p "$TMP/dvprep"
    cp "$AQUI/termux/instalar.sh" "$AQUI/termux/comum.sh" "$AQUI/termux/controle.sh" \
        "$AQUI/termux/supervisor.sh" "$AQUI/termux/boot.sh" "$TMP/dvprep/"
    printf 'id=%s\nporta_vnc=%s\nporta_ctl=%s\ntunel_host=%s\ntunel_porta=%s\ntunel_usuario=%s\nmax_sessao_min=%s\n' \
        "$ID" "$PORTA_VNC" "$PORTA_CTL" "$HOST" "$PORTA_TUNEL" "$USUARIO_TUNEL" "$MAX_SESSAO_MIN" >"$TMP/dvprep/celular.conf"
    printf '%s\n' "$KNOWN_HOSTS_LINHA" >"$TMP/dvprep/known_hosts"
    if [ -n "$SP_HOST" ]; then
        # 2º túnel, só da tela, até São Paulo (o supervisor sobe um laço a mais)
        printf 'sp_host=%s\nsp_porta=%s\n' "$SP_HOST" "$SP_PORTA" >>"$TMP/dvprep/celular.conf"
        printf '%s\n' "$KNOWN_HOSTS_LINHA_SP" >>"$TMP/dvprep/known_hosts"
    fi

    # entrega dos segredos pelo cabo: o Mac escuta em 127.0.0.1, o adb reverse liga o
    # 127.0.0.1 do celular a ele. Só quem sabe o token leva, e só uma vez.
    token=$(py aleatorio --tipo hex --tam 32)
    DV_TOKEN=$token DV_PASTA=$PASTA /usr/bin/env python3 -I "$AJUDA_PY" servir \
        --pasta "$PASTA" --tempo 1800 --arquivo-porta "$TMP/porta_entrega" &
    SERV_PID=$!
    n=0
    while [ ! -s "$TMP/porta_entrega" ]; do
        sleep 0.2
        n=$((n + 1))
        [ "$n" -lt 50 ] || pare "o entregador de segredos não subiu"
    done
    PORTA_REVERSE=$(cat "$TMP/porta_entrega")
    A reverse "tcp:$PORTA_REVERSE" "tcp:$PORTA_REVERSE" >/dev/null
    printf 'porta=%s\ntoken=%s\n' "$PORTA_REVERSE" "$token" >"$TMP/dvprep/entrega.conf"

    S rm -rf "$DIR_PREP"
    PREP_NO_CELULAR=1
    S mkdir -p "$DIR_PREP"
    local f
    for f in "$TMP"/dvprep/*; do
        A push "$f" "$DIR_PREP/" >/dev/null
    done
    rm -f "$TMP/dvprep/entrega.conf"

    S input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true
    S wm dismiss-keyguard >/dev/null 2>&1 || true
    S am start -n "$PKG_TERMUX/.app.TermuxActivity" >/dev/null
    diga ""
    diga "No celular: espere o Termux terminar de instalar e mostrar o \"\$\" no fim da tela."
    diga "Se aparecer aviso de \"feito para versão antiga do Android\", toque em OK."
    read -r -p "Quando o \"\$\" aparecer, aperte Enter aqui... " _
    S input text 'bash%s/sdcard/Download/dvprep/instalar.sh'
    S input keyevent 66
    diga "Digitei no Termux: bash /sdcard/Download/dvprep/instalar.sh"
    diga "(se não apareceu, digite você mesmo no Termux e aperte Enter)"

    visto=0
    limite=$(($(date +%s) + 1800))
    while :; do
        progresso=$(S cat "$DIR_PREP/progresso.txt" 2>/dev/null || true)
        n=$(printf '%s\n' "$progresso" | grep -c . || true)
        if [ "$n" -gt "$visto" ]; then
            printf '%s\n' "$progresso" | sed -n "$((visto + 1)),${n}p" | sed 's/^/  celular: /'
            visto=$n
        fi
        case $progresso in
        *PRONTO*) break ;;
        *ERRO*) pare "o Termux parou (veja a tela do celular)" ;;
        esac
        [ "$(date +%s)" -lt "$limite" ] || pare "o Termux demorou mais de 30 min"
        sleep 3
    done
    kill "$SERV_PID" 2>/dev/null || true
    SERV_PID=""
    A reverse --remove "tcp:$PORTA_REVERSE" >/dev/null 2>&1 || true
    PORTA_REVERSE=""
    S rm -rf "$DIR_PREP"
    PREP_NO_CELULAR=0
    r=$(printf '%s\n' "$progresso" | awk '/^PRONTO/{print $2}')
    diga "Chave no celular: $r"
    diga "Chave no Mac:     $(ssh-keygen -lf "$PASTA/id_ed25519.pub" | awk '{print $2}')"
    [ "$r" = "$(ssh-keygen -lf "$PASTA/id_ed25519.pub" | awk '{print $2}')" ] ||
        pare "a chave que ficou no celular não é a deste Mac"
    S input keyevent KEYCODE_HOME >/dev/null 2>&1 || true
}

# ------------------------------------------------------------------ 6. testes

escuta() { # escuta <porta> -> nada | loopback | exposto X | desconhecido
    S '(ss -ltn || netstat -ltn) 2>/dev/null || echo SEM_FERRAMENTA' | py escuta --porta "$1" || true
}

PORTAS=""

checar_portas() { # põe em PORTAS: nada | loopback | desconhecido ; para se estiver exposta
    local e1 e2
    e1=$(escuta 5900)
    e2=$(escuta 5800)
    case "$e1 $e2" in
    *exposto*)
        controle stop 20 >/dev/null
        pare "a tela está escutando na rede da casa ($e1 / $e2)! NÃO entregue o celular."
        ;;
    *desconhecido*)
        aviso "não deu para listar as portas; teste de outro aparelho no mesmo Wi-Fi (tem que ser recusado)"
        PORTAS=desconhecido
        return 0
        ;;
    esac
    PORTAS=$e1
}

testes() {
    passo "Testes"
    local r log
    conferir_acessibilidade
    abrir_forwards
    r=$(controle status 10)
    diga "controle › status: $r"
    case $r in "ok "*) ;; *) pare "o controle não respondeu (o supervisor do Termux está rodando?)" ;; esac
    if [ "$r" = "ok ligado" ]; then
        r=$(controle stop 20)
        diga "controle › stop: $r"
    fi

    # O toque (acessibilidade) liga alguns segundos depois do settings put. Sem ele ligado,
    # o droidVNC-NG tenta abrir uma janela por trás e o Android 14+ bloqueia (FOSSiBOT,
    # Android 16, 09/12: "Background activity launch blocked" → erro nao_ligou).
    esperar_acessibilidade_ligada

    conferir_defaults_na_tela

    r=$(controle start 45)
    diga "controle › start: $r"
    if [ "$r" != "ok ligado" ]; then
        diga "Olhe a tela do celular: se apareceu um pedido de permissão, a permissão fixa não pegou."
        pare "a tela não ligou pelo controle"
    fi

    r=$(py banner --porta "$FWD_VNC" --tempo 5 || true)
    diga "tela › cumprimento: $r"
    case $r in "RFB "*) ;; *) controle stop 20 >/dev/null; pare "a tela não respondeu como VNC" ;; esac

    checar_portas
    diga "portas da tela: $PORTAS"

    r=$(controle stop 20)
    diga "controle › stop: $r"
    [ "$r" = "ok desligado" ] || pare "a tela não parou"
    checar_portas
    [ "$PORTAS" = loopback ] && pare "a tela continua escutando depois do stop"
    diga "Testes ok."
}

teste_reinicio() {
    passo "Teste de reinício (o celular liga de novo sozinho)"
    local n=0 r
    A reboot
    diga "Reiniciando..."
    A wait-for-device
    while [ "$(S getprop sys.boot_completed 2>/dev/null || true)" != 1 ]; do
        sleep 3
        n=$((n + 1))
        [ "$n" -lt 100 ] || pare "o celular não terminou de ligar"
    done
    diga "Ligou. Esperando o Termux:Boot subir o controle (até 3 min)..."
    abrir_forwards
    n=0
    while :; do
        r=$(controle status 10)
        case $r in "ok "*) break ;; esac
        sleep 5
        n=$((n + 1))
        [ "$n" -lt 36 ] || pare "o controle não voltou depois do reinício (Termux:Boot aberto uma vez? bateria liberada?)"
    done
    diga "controle › status: $r"
    if [ "$r" = "ok ligado" ]; then
        controle stop 20 >/dev/null
        pare "a tela ligou sozinha no boot (startOnBoot não pode estar ligado)"
    fi
    checar_portas
    [ "$PORTAS" = nada ] || [ "$PORTAS" = desconhecido ] || pare "depois do reinício a porta da tela está aberta ($PORTAS)"
    conferir_acessibilidade
    diga "Reinício ok: controle de volta, tela desligada."
}

# ------------------------------------------------------------------ 7. fim

resultado() {
    passo "Cadastro no DaVinci"
    diga "Celular nº $ID — túnel $USUARIO_TUNEL@$HOST:$PORTA_TUNEL, portas $PORTA_VNC (tela) e $PORTA_CTL (controle)"
    if [ -n "$SP_HOST" ]; then
        diga "São Paulo — túnel $USUARIO_TUNEL@$SP_HOST:$SP_PORTA, porta $PORTA_VNC (só a tela; a mesma chave do celular)"
    elif [ "$SO_TESTAR" = 0 ]; then
        diga "São Paulo — sem túnel (a tela só pela Alemanha; para ligar: --sp-host)"
    fi
    diga ""
    diga "1) No DaVinci: Celulares › no cartão nº $ID, Editar › cole em \"Chave do celular\" esta linha:"
    diga ""
    cat "$PASTA/id_ed25519.pub"
    diga ""
    local r
    if [ -f "$PASTA/senha_vnc" ]; then
        diga "2) Senha da tela (VNC): está em $PASTA/senha_vnc"
        read -r -p "   Aperte Enter para copiar a senha para a área de transferência do Mac (ou digite p para pular): " r
        if [ "$r" != p ]; then
            tr -d '\n' <"$PASTA/senha_vnc" | pbcopy
            diga "   Copiada. Cole no campo \"Senha da tela\" do DaVinci."
        fi
    else
        # --so-testar depois do verde: a senha já saiu do Mac (sem isto o tr parava o script)
        diga "2) Senha da tela (VNC): já apagada do Mac depois do verde; a do DaVinci continua valendo."
    fi
    diga ""
    diga "3) Digite o segundo código (a senha extra do Abrir), Salve e espere a bolinha ficar verde (até 2 min)."
    read -r -p "   Ficou verde? (s/n) " r
    printf '' | pbcopy
    if [ "$r" != s ] && [ "$r" != S ]; then
        diga ""
        diga "Sem verde, a depuração USB fica LIGADA para investigar. Veja LEIA-ME.md › Não ficou verde."
        MANTER_DEPURACAO=1
        FICOU_VERDE=0
    else
        FICOU_VERDE=1
    fi
}

# A chave privada e a chave de acesso já estão no celular; a senha da tela, no DaVinci.
# Uma cópia no Mac é mais um lugar de onde a chave pode vazar (e quem tem a chave
# serve uma tela falsa no lugar do celular).
apagar_segredos() {
    [ "$FICOU_VERDE" = 1 ] || return 0
    passo "Apagar do Mac a chave privada e a senha da tela"
    diga "Confira antes: no DaVinci o cartão do nº $ID NÃO diz \"Falta a senha da tela\"."
    diga "Depois de apagar, preparar de novo cria chave e senha NOVAS (cola de novo no DaVinci)."
    local r
    read -r -p "Aperte Enter para apagar (ou digite guardar): " r
    if [ "$r" = guardar ]; then
        aviso "segredos guardados em $PASTA (id_ed25519, senha_vnc, chave_acesso). Apague assim que der."
        return 0
    fi
    rm -f "$PASTA/id_ed25519" "$PASTA/id_ed25519.antiga" "$PASTA/senha_vnc" "$PASTA/chave_acesso"
    diga "Apagados. Ficaram só id_ed25519.pub e info.txt (nada secreto)."
}

desligar_depuracao() {
    if [ "$MANTER_DEPURACAO" = 1 ]; then
        aviso "a depuração USB continua LIGADA. Antes de entregar o celular, rode de novo sem --manter-depuracao ou desligue em Configurações › Opções do desenvolvedor."
        return 0
    fi
    passo "Desligar a depuração USB e as opções do desenvolvedor"
    aviso "depois disto o cabo não mexe mais no celular. Para preparar de novo: Configurações › Sobre o telefone › tocar 7× em \"Número da versão\" e ligar a depuração USB."
    local r
    read -r -p "Aperte Enter para desligar agora (ou digite manter): " r
    if [ "$r" = manter ]; then
        aviso "depuração USB mantida LIGADA. Não entregue o celular assim."
        return 0
    fi
    S settings put global adb_wifi_enabled 0 >/dev/null 2>&1 || true
    S settings put global development_settings_enabled 0 >/dev/null 2>&1 || true
    S settings put global adb_enabled 0 >/dev/null 2>&1 || true
    diga "Depuração USB e opções do desenvolvedor desligadas."
}

# ------------------------------------------------------------------ principal

INFO_APARELHO=""
KNOWN_HOSTS_LINHA=""
KNOWN_HOSTS_LINHA_SP=""
LINHA_KH=""
FICOU_VERDE=0

conferir_mac
escolher_aparelho
conferir_android
if [ "$SO_TESTAR" = 0 ]; then
    conferir_bloqueio
    conferir_vpns
    conferir_chave_servidor
    preparar_pasta
    [ "$PULAR_APKS" = 1 ] || instalar_apks
    ajustes_bateria
    defaults_droidvnc
    ajustes_permissoes
    conferir_hiddify
    [ "$PULAR_TERMUX" = 1 ] || termux
else
    [ -f "$PASTA/id_ed25519.pub" ] || pare "não há pasta preparada para o celular $ID em $PASTA"
    conferir_hiddify
fi
testes
[ "$SEM_REINICIAR" = 1 ] || teste_reinicio
resultado
apagar_segredos
desligar_depuracao
passo "Fim"
diga "Celular nº $ID preparado. Falta o que é à mão: LEIA-ME.md › Checklist (Hiddify, Chrome, etiqueta)."
