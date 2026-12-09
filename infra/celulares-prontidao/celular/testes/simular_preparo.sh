#!/bin/bash
# Ensaio do preparar_celular.sh inteiro com um "adb" falso (sem celular).
# Pega erro de fluxo do script (set -e, pipefail, stdin engolido, perguntas), não o Android.
#
#   testes/simular_preparo.sh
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

# Responde às perguntas pelo terminal (pty), como uma pessoa faria.
cat >"$T/dirigir.py" <<'PYEOF'
import os, pty, sys, time
respostas = [
    ("aperte Enter aqui", "\n"),          # o $ apareceu no Termux
    ("digite p para pular", "\n"),        # copiar a senha
    ("Ficou verde? (s/n)", "s\n"),
    ("(ou digite guardar)", "\n"),       # apagar os segredos do Mac
    ("(ou digite manter)", "\n"),         # desligar a depuração
]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(sys.argv[1], sys.argv[1:])
saida = b""
i = 0
pos = 0
fim = time.monotonic() + 240
while time.monotonic() < fim:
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
if [ "$FALHAS" != 0 ] || [ -n "${MOSTRAR:-}" ]; then
    echo "---- saída do preparo ----"
    printf '%s\n' "$saida" | tail -"${MOSTRAR:-40}"
fi
echo "$FALHAS falhas"
[ "$FALHAS" = 0 ]
