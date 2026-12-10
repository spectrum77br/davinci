#!/bin/bash
# Ensaio do preparar_celular.sh inteiro com um "adb" falso (sem celular).
# Pega erro de fluxo do script (set -e, pipefail, stdin engolido, perguntas), não o Android.
#
#   testes/simular_preparo.sh
#
# Dois preparos completos: o de hoje (só Alemanha) e com --sp-host (2º túnel, só da tela,
# até São Paulo). Nos dois, o supervisor.sh que foi para o celular confere (--conferir) e
# mostra (--mostrar-ssh) o que o celular.conf e o known_hosts enviados pedem.
#
# Hiddify: o adb falso responde o dumpsys connectivity com a VPN certa (só o Chrome), errada
# (leva tudo, inclusive o Termux), desligada (liga depois do Enter, ou a pessoa pula) ou
# com o Chrome fora dela. A errada tem que parar o preparo antes do Termux.
#
# O pbcopy também é falso (a área de transferência do Mac não é tocada).
# Tudo fica numa pasta temporária apagada no fim.
set -u

AQUI=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/dvcel-ensaio.XXXXXX")
PIDS=()
encerrar() {
    local p
    for p in ${PIDS[@]+"${PIDS[@]}"}; do
        kill "$p" 2>/dev/null
        wait "$p" 2>/dev/null
    done
    rm -rf "$T"
}
trap encerrar EXIT

mkdir -p "$T/bin" "$T/cel" "$T/base/apks"
porta_livre() { python3 -I -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
P_CTL=$(porta_livre)
P_VNC=$(porta_livre)

# controle falso do celular: guarda o estado em $T/cel/vnc
cat >"$T/controle_falso.py" <<'EOF'
import socket, sys, os
estado = sys.argv[2]
open(estado, "w").write("desligado")
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(5)
while True:
    c, _ = s.accept()
    pedido = c.recv(64).decode().strip()
    atual = open(estado).read()
    if pedido == "start": atual = "ligado"
    elif pedido == "stop": atual = "desligado"
    elif pedido != "status": c.sendall(b"erro comando_invalido\n"); c.close(); continue
    open(estado, "w").write(atual)
    c.sendall(("ok %s\n" % atual).encode()); c.close()
EOF
cat >"$T/rfb.py" <<'EOF'
import socket, sys
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1]))); s.listen(5)
while True:
    c, _ = s.accept(); c.sendall(b"RFB 003.008\n"); c.close()
EOF
python3 -I "$T/controle_falso.py" "$P_CTL" "$T/cel/vnc" &
PIDS+=($!)
python3 -I "$T/rfb.py" "$P_VNC" &
PIDS+=($!)

cat >"$T/bin/pbcopy" <<EOF
#!/bin/bash
cat >"$T/clipboard"
EOF

cat >"$T/bin/adb" <<EOF
#!/bin/bash
CEL=$T/cel
P_CTL=$P_CTL
P_VNC=$P_VNC
EOF
cat >>"$T/bin/adb" <<'EOF'
printf '%s\n' "$*" >>"$CEL/adb.log"
[ "$1" = -s ] && shift 2
sub=$1
shift
case $sub in
devices) printf 'List of devices attached\nFAKE123\tdevice\n\n' ;;
install) echo "Performing Streamed Install"; echo "Success"; touch "$CEL/instalado.$(basename "$2")" ;;
push) cp "$1" "$CEL/push.$(basename "$1")"; echo "1 file pushed" ;;
forward)
    case "$*" in
    *--remove*) ;;
    *tcp:5901) echo "$P_CTL" ;;
    *tcp:5900) echo "$P_VNC" ;;
    esac
    ;;
reverse | reboot | wait-for-device) ;;
shell)
    c="$*"
    case $c in
    "getprop ro.build.version.sdk") echo 34 ;;
    "getprop ro.build.version.release") echo 14 ;;
    "getprop ro.product.manufacturer") echo samsung ;;
    "getprop ro.product.model") echo SM-A155M ;;
    "getprop ro.product.cpu.abi") echo arm64-v8a ;;
    "getprop sys.boot_completed") echo 1 ;;
    "locksettings verify") echo "Lock credential verified successfully" ;;
    "locksettings get-disabled") cat "$CEL/bloqueio" 2>/dev/null || echo false ;;
    "locksettings set-disabled true") echo true >"$CEL/bloqueio" ;;
    "cmd package query-services -a android.net.VpnService")
        printf '1 services found:\n  Service #0:\n    ServiceInfo:\n      name=com.hiddify.hiddify.bg.VPNService\n      packageName=app.hiddify.com\n'
        ;;
    "settings get secure always_on_vpn_lockdown" | "settings get secure always_on_vpn_app") echo null ;;
    "pm path com.android.chrome") echo "package:/data/app/chrome/base.apk" ;;
    "pm path "*) ;;
    "cmd deviceidle whitelist") printf 'system-excidle,com.android.shell,2000\nuser,com.termux,10200\nuser,net.christianbeier.droidvnc_ng,10201\n' ;;
    "settings get secure enabled_accessibility_services") cat "$CEL/acess" 2>/dev/null || echo null ;;
    "settings put secure enabled_accessibility_services "*) printf '%s\n' "${c#settings put secure enabled_accessibility_services }" >"$CEL/acess" ;;
    "am force-stop net.christianbeier.droidvnc_ng") rm -f "$CEL/acess" ;; # como no Android
    "cat /sdcard/Android/data/net.christianbeier.droidvnc_ng/files/defaults.json") cat "$CEL/push.defaults.json" ;;
    "cat /sdcard/Download/dvprep/progresso.txt")
        n=$(cat "$CEL/leituras" 2>/dev/null || echo 0)
        n=$((n + 1))
        echo "$n" >"$CEL/leituras"
        echo INICIO
        [ "$n" -ge 2 ] && echo "SEGREDOS recebidos pelo cabo"
        [ "$n" -ge 3 ] && echo "PRONTO $(ssh-keygen -lf "$CEL/../base/celular-7/id_ed25519.pub" | awk '{print $2}')"
        ;;
    "dumpsys accessibility")
        # como no Android: o serviço só fica "Bound" se estiver ligado nas configurações
        if grep -q "net.christianbeier.droidvnc_ng/.InputService" "$CEL/acess" 2>/dev/null; then
            echo "     Bound services:{Service[label=droidVNC-NG, feedbackType[], capabilities=177]}"
        else
            echo "     Bound services:{}"
        fi
        ;;
    "wm size") echo "Physical size: 720x1600" ;;
    "cat /sdcard/dvprep_ui.xml")
        # tela de ajustes do droidVNC-NG, montada a partir do defaults.json enviado
        python3 -I -c '
import json, sys
d = json.load(open(sys.argv[1]))
print("<hierarchy><node index=\"0\" text=\"%s\" resource-id=\"net.christianbeier.droidvnc_ng:id/settings_password\" checked=\"false\" />" % ("•" * len(d.get("password", ""))))
print("<node index=\"1\" text=\"\" resource-id=\"net.christianbeier.droidvnc_ng:id/settings_start_on_boot\" checked=\"%s\" /></hierarchy>" % str(bool(d.get("startOnBoot", True))).lower())
' "$CEL/push.defaults.json" 2>/dev/null
        ;;
    "(ss -ltn || netstat -ltn) 2>/dev/null || echo SEM_FERRAMENTA")
        echo "State Recv-Q Send-Q Local Peer"
        [ "$(cat "$CEL/vnc")" = ligado ] && echo "LISTEN 0 50 127.0.0.1:5900 0.0.0.0:*" && echo "LISTEN 0 50 [::1]:5900 [::]:*"
        echo "LISTEN 0 50 127.0.0.1:5901 0.0.0.0:*"
        ;;
    "input text "*) printf '%s\n' "$c" >"$CEL/digitado" ;;
    "dumpsys package com.termux")
        printf 'Packages:\n  Package [com.termux] (7c1f2a0):\n    userId=10200\n    sharedUser=SharedUserSetting{91b3e com.termux/10200}\n'
        ;;
    "dumpsys package com.android.chrome") printf 'Packages:\n  Package [com.android.chrome] (3e5d7f1):\n    userId=10168\n' ;;
    "dumpsys connectivity")
        # Como no Android 14: uma linha NetworkAgentInfo por rede, os pedidos dos apps
        # embaixo (o do Termux não conta). A VPN é do Hiddify (uid 10245). O modo fica em
        # $CEL/vpn: certa (padrão), errada (Roteamento por aplicativo desligado), nenhuma,
        # chrome_fora, liga_depois (desligada nas 2 primeiras leituras).
        modo=$(cat "$CEL/vpn" 2>/dev/null || echo certa)
        if [ "$modo" = liga_depois ]; then
            n=$(cat "$CEL/vpn_leituras" 2>/dev/null || echo 0)
            n=$((n + 1))
            echo "$n" >"$CEL/vpn_leituras"
            if [ "$n" -ge 3 ]; then modo=certa; else modo=nenhuma; fi
        fi
        case $modo in
        certa) uids='Uids: <{10168-10168, 20168-20168}>' ;;
        errada) uids='Uids: <{0-10244, 10246-20244, 20246-99999}>' ;;
        chrome_fora) uids='Uid: 10300' ;;
        *) uids='' ;;
        esac
        printf 'Active default network: 100\n\nCurrent Networks:\n'
        printf '  NetworkAgentInfo{network{100}  handle{432902426637}  ni{WIFI CONNECTED extra: }  nc{[ Transports: WIFI Capabilities: NOT_METERED&INTERNET&NOT_VPN&VALIDATED OwnerUid: 1000 AdminUids: [1000] SSID: "Casa"]}  factorySerialNumber=1}\n'
        printf '    Requests: REQUEST:1 LISTEN:0 BACKGROUND_REQUEST:0 total:1\n'
        printf '      NetworkRequest [ TRACK_DEFAULT id=55, [ Capabilities: INTERNET&NOT_RESTRICTED Uid: 10200 RequestorUid: 10200 RequestorPkg: com.termux] ]\n'
        if [ -n "$uids" ]; then
            printf '  NetworkAgentInfo{network{101}  handle{437197393933}  ni{VPN CONNECTED extra: VPN:app.hiddify.com}  nc{[ Transports: VPN Capabilities: INTERNET&NOT_RESTRICTED&VALIDATED %s OwnerUid: 10245 AdminUids: [10245] TransportInfo: <VpnTransportInfo{type=1, sessionId=hiddify}> UnderlyingNetworks: [100]]}  factorySerialNumber=-1}\n' "$uids"
            printf '    Requests: REQUEST:1 LISTEN:0 BACKGROUND_REQUEST:0 total:1\n'
            printf '      NetworkRequest [ TRACK_DEFAULT id=80, [ Capabilities: INTERNET&NOT_RESTRICTED Uid: 10168 RequestorUid: 10168 RequestorPkg: com.android.chrome] ]\n'
        fi
        printf '\nNetwork Requests:\n  uid/pid:10200/4321 activeRequest: null callbackRequest: 55 [NetworkRequest [ TRACK_DEFAULT id=55, [ Uid: 10200 RequestorUid: 10200 ] ]]\n'
        ;;
    *) ;; # settings put, cmd appops, pm grant, am, input, wm, rm, mkdir, ls...
    esac
    ;;
*) echo "adb falso: $sub não previsto" >&2; exit 1 ;;
esac
exit 0
EOF
chmod 700 "$T/bin/adb" "$T/bin/pbcopy"

# APKs falsos + manifesto correspondente não servem: o conferidor exige assinatura real.
# O ensaio pula os APKs (--pular-apks); a conferência de APK tem teste próprio.
ssh-keygen -q -t ed25519 -N "" -f "$T/host"
cp "$T/host.pub" "$T/base/servidor_tunel_ed25519.pub"

# Responde às perguntas pelo terminal (pty), como uma pessoa faria, na ordem em que vêm.
# PERGUNTAS (nomes do CATALOGO) troca a sequência padrão: os ensaios do Hiddify respondem
# à conferência da VPN e, com --so-testar, não têm o passo do Termux.
cat >"$T/dirigir.py" <<'PYEOF'
import os, pty, select, signal, sys, time
CATALOGO = {
    "vpn": ("Com a VPN ligada, aperte Enter", "\n"),         # liguei a VPN no Hiddify
    "vpn_pular": ("Com a VPN ligada, aperte Enter", "p\n"),
    "termux": ("aperte Enter aqui", "\n"),                   # o $ apareceu no Termux
    "senha": ("copiar a senha", "\n"),
    "senha_pular": ("copiar a senha", "p\n"),
    "verde": ("Ficou verde? (s/n)", "s\n"),
    "apagar": ("(ou digite guardar)", "\n"),                # apagar os segredos do Mac
    "depuracao": ("(ou digite manter)", "\n"),              # desligar a depuração
}
respostas = [CATALOGO[n] for n in os.environ.get("PERGUNTAS", "termux senha verde apagar depuracao").split()]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(sys.argv[1], sys.argv[1:])
saida = b""
i = 0
pos = 0
fim = time.monotonic() + 240
while True:
    resta = fim - time.monotonic()
    # pergunta fora do previsto: o preparo fica parado no read; encerra em vez de travar
    if resta <= 0:
        espera = respostas[i][0] if i < len(respostas) else "o fim"
        saida += ("\n[dirigir: 240 s sem chegar a %r; preparo encerrado]\n" % espera).encode()
        os.kill(pid, signal.SIGTERM)
        break
    if not select.select([fd], [], [], resta)[0]:
        continue
    try:
        pedaco = os.read(fd, 4096)
    except OSError:
        break
    if not pedaco:
        break
    saida += pedaco
    texto = saida.decode("utf-8", "replace")
    while i < len(respostas):
        k = texto.find(respostas[i][0], pos)
        if k < 0:
            break
        os.write(fd, respostas[i][1].encode())
        pos = k + len(respostas[i][0])
        i += 1
_, st = os.waitpid(pid, 0)
sys.stdout.write(saida.decode("utf-8", "replace"))
sys.exit(os.waitstatus_to_exitcode(st) if hasattr(os, "waitstatus_to_exitcode") else (st >> 8))
PYEOF
saida=$(PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" \
    python3 -I "$T/dirigir.py" bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks 2>&1)
rc=$?
# De novo, pulando o Termux: a chave privada só está no celular, então tem que parar.
saida2=$(PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" \
    python3 -I "$T/dirigir.py" bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks --pular-termux 2>&1)
rc2=$?

FALHAS=0
ver() { # ver <nome> <condição>
    if eval "$2"; then printf '  ok   %s\n' "$1"; else
        printf '  FALHA %s\n' "$1"
        FALHAS=$((FALHAS + 1))
    fi
}
echo "== ensaio do preparo (adb falso)"
ver "terminou sem erro" '[ "$rc" = 0 ]'
ver "chegou ao fim" 'case $saida in *"Celular nº 7 preparado"*) true ;; *) false ;; esac'
ver "diz onde colar a chave" 'case $saida in *"Editar › cole em \"Chave do celular\""*) true ;; *) false ;; esac'
ver "pasta do celular 700" '[ "$(ls -ld "$T/base/celular-7" | cut -c1-10)" = drwx------ ]'
ver "chave pública fica (600)" '[ "$(ls -l "$T/base/celular-7/id_ed25519.pub" | cut -c1-10)" = -rw------- ]'
ver "de novo com --pular-termux: para e explica" '[ "$rc2" != 0 ] && case $saida2 in *"rode sem --pular-termux"*) true ;; *) false ;; esac'
ver "chave privada apagada do Mac depois do verde" '[ ! -e "$T/base/celular-7/id_ed25519" ]'
ver "senha da tela e chave de acesso apagadas do Mac" '[ ! -e "$T/base/celular-7/senha_vnc" ] && [ ! -e "$T/base/celular-7/chave_acesso" ]'
SENHA_ENSAIO=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["password"])' "$T/cel/push.defaults.json" 2>/dev/null)
ver "acessibilidade ligada no fim (depois do force-stop)" 'grep -q "net.christianbeier.droidvnc_ng/.InputService" "$T/cel/acess"'
ver "defaults.json enviado" '[ -f "$T/cel/push.defaults.json" ]'
ver "celular.conf com portas 15907/16907" 'grep -q "^porta_vnc=15907$" "$T/cel/push.celular.conf" && grep -q "^porta_ctl=16907$" "$T/cel/push.celular.conf"'
ver "known_hosts com a chave fixa" 'grep -q "^davinci-tunel ssh-ed25519 " "$T/cel/push.known_hosts"'
ver "entrega.conf enviado" '[ -f "$T/cel/push.entrega.conf" ]'
ver "nenhum segredo nos arquivos do /sdcard" '[ -n "$SENHA_ENSAIO" ] && ! grep -lqF "$SENHA_ENSAIO" "$T"/cel/push.{celular.conf,known_hosts,entrega.conf,instalar.sh}'
ver "comando digitado no Termux" 'grep -q "bash%s/sdcard/Download/dvprep/instalar.sh" "$T/cel/digitado"'
ver "testou start/stop e reinício" 'case $saida in *"Reinício ok"*) true ;; *) false ;; esac'
ver "esperou o toque (acessibilidade) ficar ativo" 'case $saida in *"toque (acessibilidade) ativo"*) true ;; *) false ;; esac'
ver "conferiu o defaults.json pela tela de ajustes" 'case $saida in *"defaults.json valendo"*) true ;; *) false ;; esac'
ver "senha copiada (pbcopy falso) e depois limpa" '[ -f "$T/clipboard" ] && [ ! -s "$T/clipboard" ]'
ver "desligou a depuração USB" 'grep -q "shell settings put global adb_enabled 0" "$T/cel/adb.log"'
ver "removeu a pasta dvprep do celular" 'grep -q "shell rm -rf /sdcard/Download/dvprep" "$T/cel/adb.log"'
ver "tirou os adb forward no fim" 'grep -q "forward --remove" "$T/cel/adb.log"'

# ~/.davinci falso com o que o preparo mandou ao celular (scripts, celular.conf,
# known_hosts). Os segredos e a chave chegam pelo cabo no Termux, que o ensaio não roda:
# aqui são de mentira (o supervisor só confere que existem).
montar_dv() { # montar_dv <pasta com os push.*> <pasta nova>
    local f
    mkdir -p "$2"
    for f in comum.sh controle.sh supervisor.sh celular.conf known_hosts; do
        cp "$1/push.$f" "$2/$f"
    done
    printf 'chave_acesso=0123456789abcdef0123456789abcdef\nsenha_vnc=Ab3dE6gH\n' >"$2/segredos"
    : >"$2/id_ed25519"
}
sup() { DV_DIR=$1 bash "$1/supervisor.sh" "$2" 2>&1; } # sup <pasta> <--conferir|--mostrar-ssh>
linhas() { printf '%s\n' "$1" | grep -c .; }

echo "== sem São Paulo (como hoje)"
mkdir -p "$T/sem_sp"
mv "$T"/cel/push.* "$T/sem_sp/"
montar_dv "$T/sem_sp" "$T/dv_sem_sp"
conf_sem=$(sup "$T/dv_sem_sp" --conferir)
rc_conf_sem=$?
ssh_sem=$(sup "$T/dv_sem_sp" --mostrar-ssh)
ver "celular.conf sem sp_host/sp_porta" '! grep -q "^sp_" "$T/sem_sp/push.celular.conf"'
ver "known_hosts só com a linha da Alemanha" '[ "$(linhas "$(cat "$T/sem_sp/push.known_hosts")")" = 1 ]'
ver "supervisor --conferir ok" '[ "$rc_conf_sem" = 0 ] && case $conf_sem in "ok: celular 7, túnel tunel@app.hadken.com:2222, portas 15907 (tela) e 16907 (controle)") true ;; *) false ;; esac'
ver "supervisor --mostrar-ssh: um túnel só" '[ "$(linhas "$ssh_sem")" = 1 ]'
ver "  com a tela e o controle" 'case $ssh_sem in *"-R 0.0.0.0:15907:127.0.0.1:5900 -R 0.0.0.0:16907:127.0.0.1:5901 tunel@app.hadken.com"*) true ;; *) false ;; esac'
ver "  chave fixa davinci-tunel" 'case $ssh_sem in *"HostKeyAlias=davinci-tunel -o"*) true ;; *) false ;; esac'
ver "resumo diz que não há túnel de São Paulo" 'case $saida in *"São Paulo — sem túnel"*) true ;; *) false ;; esac'

echo "== com São Paulo (--sp-host)"
# Chave do servidor de lá no formato da linha do known_hosts (o .pub puro também vale).
ssh-keygen -q -t ed25519 -N "" -f "$T/host_sp"
printf 'davinci-tunel-sp %s\n' "$(awk '{print $1" "$2}' "$T/host_sp.pub")" >"$T/base/servidor_tunel_sp_ed25519.pub"
echo 0 >"$T/cel/leituras"
saida3=$(PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" \
    python3 -I "$T/dirigir.py" bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks --sp-host tela-sp.hadken.com 2>&1)
rc3=$?
ver "terminou sem erro" '[ "$rc3" = 0 ] && case $saida3 in *"Celular nº 7 preparado"*) true ;; *) false ;; esac'
ver "mostrou a impressão da chave de São Paulo" 'case $saida3 in *"Chave fixa do servidor de São Paulo"*"$(ssh-keygen -lf "$T/host_sp.pub" | awk "{print \$2}")"*) true ;; *) false ;; esac'
ver "celular.conf com sp_host e sp_porta (padrão 2222)" 'grep -q "^sp_host=tela-sp.hadken.com$" "$T/cel/push.celular.conf" && grep -q "^sp_porta=2222$" "$T/cel/push.celular.conf"'
ver "celular.conf: o resto igual ao de hoje" '[ "$(grep -v "^sp_" "$T/cel/push.celular.conf")" = "$(cat "$T/sem_sp/push.celular.conf")" ]'
ver "known_hosts: Alemanha + davinci-tunel-sp" '[ "$(linhas "$(cat "$T/cel/push.known_hosts")")" = 2 ] && grep -q "^davinci-tunel ssh-ed25519 " "$T/cel/push.known_hosts"'
ver "  a linha de São Paulo é a chave de lá" 'grep -qxF "davinci-tunel-sp $(awk "{print \$1\" \"\$2}" "$T/host_sp.pub")" "$T/cel/push.known_hosts"'
ver "resumo mostra o túnel de São Paulo" 'case $saida3 in *"São Paulo — túnel tunel@tela-sp.hadken.com:2222, porta 15907 (só a tela"*) true ;; *) false ;; esac'
ver "info.txt com São Paulo" 'grep -q "^sao paulo tela-sp.hadken.com:2222 porta 15907" "$T/base/celular-7/info.txt"'
SENHA_SP=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["password"])' "$T/cel/push.defaults.json" 2>/dev/null)
ver "nenhum segredo nos arquivos do /sdcard" '[ -n "$SENHA_SP" ] && ! grep -lqF "$SENHA_SP" "$T"/cel/push.{celular.conf,known_hosts,entrega.conf,instalar.sh}'
montar_dv "$T/cel" "$T/dv_sp"
conf_sp=$(sup "$T/dv_sp" --conferir)
rc_conf_sp=$?
ssh_sp=$(sup "$T/dv_sp" --mostrar-ssh)
ssh_sp1=$(printf '%s\n' "$ssh_sp" | sed -n 1p)
ssh_sp2=$(printf '%s\n' "$ssh_sp" | sed -n 2p)
ssh_sp1_mesma_pasta=$(printf '%s\n' "$ssh_sp1" | sed "s#/dv_sp/#/dv_sem_sp/#g")
ver "supervisor --conferir ok com os dois" '[ "$rc_conf_sp" = 0 ] && [ "$(printf "%s\n" "$conf_sp" | sed -n 1p)" = "$conf_sem" ]'
ver "  e mostra São Paulo" 'case $conf_sp in *"ok: São Paulo tunel@tela-sp.hadken.com:2222, porta 15907 (só a tela)"*) true ;; *) false ;; esac'
ver "supervisor --mostrar-ssh: dois túneis" '[ "$(linhas "$ssh_sp")" = 2 ]'
ver "  o da Alemanha igual ao de hoje" '[ "$ssh_sp1_mesma_pasta" = "$ssh_sem" ]'
ver "  São Paulo: só a tela" 'case $ssh_sp2 in *"-R 0.0.0.0:15907:127.0.0.1:5900 tunel@tela-sp.hadken.com "*) true ;; *) false ;; esac && case $ssh_sp2 in *16907*) false ;; *) true ;; esac'
ver "  São Paulo: porta e chave fixa davinci-tunel-sp" 'case $ssh_sp2 in *"-p 2222 "*"StrictHostKeyChecking=yes"*"HostKeyAlias=davinci-tunel-sp -o"*"ExitOnForwardFailure=yes"*) true ;; *) false ;; esac'
ver "  São Paulo: mesma chave do celular e o known_hosts dele" 'case $ssh_sp2 in *"-i $T/dv_sp/id_ed25519 "*"UserKnownHostsFile=$T/dv_sp/known_hosts "*) true ;; *) false ;; esac'
printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/host.pub")" >"$T/dv_sp/known_hosts"
ver "--conferir recusa São Paulo sem a chave de lá" '! r=$(sup "$T/dv_sp" --conferir) && case $r in *"sem a chave fixa do servidor de São Paulo"*) true ;; *) false ;; esac'

echo "== com São Paulo: o que o preparo recusa"
envios_antes=$(grep -c "^-s FAKE123 push " "$T/cel/adb.log")
# param antes de mexer no celular (sem perguntas: não precisa do terminal)
neg() { PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks "$@" </dev/null 2>&1; }
ver "--sp-porta sem --sp-host" '! r=$(neg --sp-porta 2222) && case $r in *"falta o --sp-host"*) true ;; *) false ;; esac'
ver "--sp-host inválido" '! r=$(neg --sp-host "tela-sp.hadken.com;id") && case $r in *"--sp-host inválido"*) true ;; *) false ;; esac'
ver "--sp-porta inválida" '! r=$(neg --sp-host tela-sp.hadken.com --sp-porta 70000) && case $r in *"--sp-porta inválida"*) true ;; *) false ;; esac'
ver "São Paulo igual à Alemanha" '! r=$(neg --sp-host app.hadken.com) && case $r in *"iguais ao túnel da Alemanha"*) true ;; *) false ;; esac'
ver "--sp-host com --pular-termux" '! r=$(neg --sp-host tela-sp.hadken.com --pular-termux) && case $r in *"rode sem --pular-termux"*) true ;; *) false ;; esac'
# param na conferência da chave (depois das perguntas do Mac: pelo terminal)
cp "$T/base/servidor_tunel_ed25519.pub" "$T/igual_de.pub"
printf 'davinci-tunel %s\n' "$(awk '{print $1" "$2}' "$T/host_sp.pub")" >"$T/apelido_trocado.pub"
saida_igual=$(PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" python3 -I "$T/dirigir.py" \
    bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks --sp-host tela-sp.hadken.com --sp-chave-servidor "$T/igual_de.pub" 2>&1)
rc_igual=$?
ver "chave de São Paulo igual à da Alemanha" '[ "$rc_igual" != 0 ] && case $saida_igual in *"é a mesma da Alemanha"*) true ;; *) false ;; esac'
saida_apelido=$(PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" python3 -I "$T/dirigir.py" \
    bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks --sp-host tela-sp.hadken.com --sp-chave-servidor "$T/apelido_trocado.pub" 2>&1)
rc_apelido=$?
ver "linha com o apelido da Alemanha no arquivo de São Paulo" '[ "$rc_apelido" != 0 ] && case $saida_apelido in *"não é uma chave ssh-ed25519"*) true ;; *) false ;; esac'
ver "nada foi para o celular nas recusas" '[ "$envios_antes" -gt 0 ] && [ "$(grep -c "^-s FAKE123 push " "$T/cel/adb.log")" = "$envios_antes" ]'

echo "== Hiddify: a VPN leva só o Chrome (o Termux fora)"
CERTO="No Hiddify: Configurações › Roteamento › Roteamento por aplicativo LIGADO, Apenas proxy, Escolher aplicativos: só o Chrome"
FIM_COR=$'\033[0m' # o "PAROU:" sai em vermelho
# o 1º preparo do ensaio já rodou com a VPN certa (o padrão do adb falso)
ver "leu o uid do Termux e o do Chrome" 'grep -q "shell dumpsys package com.termux$" "$T/cel/adb.log" && grep -q "shell dumpsys package com.android.chrome$" "$T/cel/adb.log"'
ver "VPN certa: diz que leva só o Chrome e que já pode desligar" 'case $saida in *"A VPN leva os uids 10168,20168 (Termux 10200, Chrome 10168)"*"Ok: a VPN leva só o Chrome."*"Já pode desligar a VPN no Hiddify."*) true ;; *) false ;; esac'
ver "  sem perguntar nada (a VPN já estava ligada)" 'case $saida in *"Com a VPN ligada"*) false ;; *) true ;; esac'
ver "  antes do Termux" 'case $saida in *"Ok: a VPN leva só o Chrome."*"== Termux"*) true ;; *) false ;; esac'

hiddify() { # hiddify <modo da VPN no adb falso> "<perguntas>" <opções...>: um preparo inteiro
    local modo=$1 perguntas=$2
    shift 2
    echo "$modo" >"$T/cel/vpn"
    echo 0 >"$T/cel/vpn_leituras"
    echo 0 >"$T/cel/leituras"
    PATH="$T/bin:$PATH" DAVINCI_CELULARES_DIR="$T/base" PERGUNTAS=$perguntas \
        python3 -I "$T/dirigir.py" bash "$AQUI/preparar_celular.sh" --id 7 --pular-apks "$@" 2>&1
}
digitados_antes=$(grep -c "shell input text " "$T/cel/adb.log")
saida_errada=$(hiddify errada "")
rc_errada=$?
ver "VPN errada (leva tudo): para" '[ "$rc_errada" != 0 ] && case $saida_errada in *"A VPN leva o Termux"*) true ;; *) false ;; esac'
ver "  com a instrução exata" 'case $saida_errada in *"PAROU:$FIM_COR $CERTO; depois desligue e ligue a VPN e rode de novo"*) true ;; *) false ;; esac'
ver "  mostra o que a VPN leva" 'case $saida_errada in *"A VPN leva os uids 0-10244,10246-20244,20246-99999 (Termux 10200, Chrome 10168)"*) true ;; *) false ;; esac'
ver "  parou antes do Termux" 'case $saida_errada in *"== Termux"*) false ;; *) true ;; esac && [ "$(grep -c "shell input text " "$T/cel/adb.log")" = "$digitados_antes" ]'

# os outros com --so-testar: a conferência roda também nele (antes dos testes)
saida_liga=$(hiddify liga_depois "vpn senha_pular verde apagar depuracao" --so-testar --sem-reiniciar)
rc_liga=$?
ver "sem VPN: pede para ligar e espera" 'case $saida_liga in *"A VPN está desligada. No celular: abra o Hiddify e ligue qualquer loja."*"Esperando a VPN aparecer"*) true ;; *) false ;; esac'
ver "  com a VPN ligada, confere" '[ "$rc_liga" = 0 ] && [ "$(cat "$T/cel/vpn_leituras")" = 3 ] && case $saida_liga in *"Ok: a VPN leva só o Chrome."*"Celular nº 7 preparado"*) true ;; *) false ;; esac'
ver "  --so-testar confere o Hiddify antes dos testes" 'case $saida_liga in *"Hiddify: a VPN leva só o Chrome"*"== Testes"*) true ;; *) false ;; esac'

# o --so-testar de antes apagou a senha do Mac (verde): não há mais o que copiar
saida_pulou=$(hiddify nenhuma "vpn_pular verde apagar depuracao" --so-testar --sem-reiniciar)
rc_pulou=$?
ver "sem VPN e p: segue com aviso forte" '[ "$rc_pulou" = 0 ] && case $saida_pulou in *"Hiddify NÃO conferido!"*"SEM SINAL"*"$CERTO"*"Celular nº 7 preparado"*) true ;; *) false ;; esac'
ver "  sem esperar a VPN nem dizer Ok" 'case $saida_pulou in *"Esperando a VPN"* | *"Ok: a VPN"* | *"Ok: o Termux"*) false ;; *) true ;; esac'
ver "--so-testar depois do verde: não pede a senha apagada" 'case $saida_pulou in *"copiar a senha"*) false ;; *"Senha da tela (VNC): já apagada do Mac"*) true ;; *) false ;; esac'

saida_chrome=$(hiddify chrome_fora "verde apagar depuracao" --so-testar --sem-reiniciar)
rc_chrome=$?
ver "Chrome fora da VPN: avisa e segue" '[ "$rc_chrome" = 0 ] && case $saida_chrome in *"o Chrome está FORA da VPN: a facial não vai sair pelo IP da loja"*"Celular nº 7 preparado"*) true ;; *) false ;; esac'
ver "  avisa do app a mais na VPN" 'case $saida_chrome in *"a VPN leva também outros apps além do Chrome (uids a mais: 1)"*) true ;; *) false ;; esac'
ver "  Ok só do Termux" 'case $saida_chrome in *"Ok: a VPN leva só o Chrome"*) false ;; *"Ok: o Termux fica fora da VPN"*) true ;; *) false ;; esac'

if [ "$FALHAS" != 0 ] || [ -n "${MOSTRAR:-}" ]; then
    echo "---- saída do preparo ----"
    printf '%s\n' "$saida" | tail -"${MOSTRAR:-40}"
    echo "---- saída do preparo com São Paulo ----"
    printf '%s\n' "$saida3" | tail -"${MOSTRAR:-40}"
    for v in saida_errada saida_liga saida_pulou saida_chrome; do
        echo "---- $v ----"
        printf '%s\n' "${!v}" | tail -"${MOSTRAR:-25}"
    done
fi
echo "$FALHAS falhas"
[ "$FALHAS" = 0 ]
