# Ponte de São Paulo (SP) para a tela dos celulares

Etapa SP dos celulares de prontidão (10/12/2026). Código da DE: `apps/api/app/celulares/` e
`apps/api/app/routers/` (rotas `/api/celulares-sp/*`). O túnel é o mesmo de `../tunel` (ver
`../tunel/README.md`); o 2º túnel do celular, em `../celular`.

## O que é

Pela Alemanha (DE, app.hadken.com) cada quadro da tela cruza o Atlântico duas vezes
(~220 ms por perna): navegador (Brasil) → DE → túnel → celular (Brasil). Este servidor em São
Paulo (Vultr, `216.238.120.147`, DNS `tela-sp.hadken.com`, Ubuntu 24.04, Docker) é **só um
cano com pulso**: os BYTES passam navegador ⇄ SP ⇄ celular, tudo no Brasil (~15 ms). Toda a
regra (quem pode, ticket, trava da sessão, Encerrar, Histórico, stop da captura) continua na DE.

```
celular ── ssh -R 0.0.0.0:<15900+id>:127.0.0.1:5900 ──► tunel_sp (sshd, porta 2222)   só a tela
celular ── ssh -R tela+controle (como antes) ────────► túnel da DE (porta 2222)       igual
navegador ── wss://tela-sp.hadken.com/tela/<id> ──► caddy ──► ponte_sp ──► tunel_sp:<15900+id>
ponte_sp ── HTTPS (Bearer) ──► https://app.hadken.com/api/celulares-sp/{entrar,pulso,fim,chaves,estado}
```

Três contêineres (`docker-compose.yml`, projeto `celulares-sp`):

| serviço    | o que faz | rede |
|------------|-----------|------|
| `tunel_sp` | o MESMO sshd de `../tunel` (uid 10022, sem root, sem `.env`); aqui cada chave só abre a porta da **tela** (`15900+id`). Porta **2222** publicada. | `sp_net` |
| `ponte_sp` | `ponte/ponte_sp.py` (aiohttp, uid 10022): WebSocket do navegador ⇄ TCP do túnel, com pulso na DE; grava o `authorized_keys` do túnel com o que a DE manda e relata à DE o que está no disco (o `authorized_keys` e os avisos da vigia, `data/publico` montada só leitura). | `web_net` + `sp_net` |
| `caddy`    | TLS (Let's Encrypt) e só `/tela/*` para a ponte; o resto é 404. **Sem access log**. | `web_net` |

O Caddy não alcança as portas dos celulares; o túnel (exposto na internet) não alcança o Caddy.
Memória: 96 + 128 + 128 MB no máximo (servidor de 1 GB).

### A abertura (tudo ANTES de aceitar o WebSocket)

1. id 1..999 e `Origin` em `ORIGENS` → senão 403;
2. ticket só no subprotocolo `tkt.<t>` (`^[A-Za-z0-9_-]{32,64}$`); qualquer `?…` no endereço → 403;
3. IP de castigo (abaixo) → 429; no máximo 30 aberturas por minuto por IP → 429 (o escritório
   divide um IP: sobra folga); no máximo 20 aberturas em andamento ao mesmo tempo → 503, e 3 do
   mesmo IP → 429. IPv6 conta pela rede /64;
4. TCP até `tunel_sp:15900+id` **e o cumprimento do VNC** (`RFB 003.008`), 2 s no total. Só
   conectar não basta: o sshd do túnel aceita a porta mesmo com a sessão do celular morta (o
   celular reiniciou, até ~60 s) ou com a tela parada. Sem túnel SP daquele celular → 503
   `sem_tunel`; túnel sem cumprimento (a porta fecha na hora, fica calada ou responde outra coisa)
   → 503 `sem_tela`. Nos dois, **sem gastar o ticket**. O cumprimento lido vai ao navegador antes
   de tudo. O navegador que foi embora durante a sonda → 499 `navegador_saiu`, sem ir à DE (na
   produção o aiohttp não cancela a rota quando a conexão cai: sem isto, o ticket iria embora
   para ninguém);
5. `POST /api/celulares-sp/entrar` na DE (gasta o ticket; 4 s: com os 2 s do passo 4, fica abaixo
   dos 8 s que o navegador espera a SP), com o IP do navegador (`X-Forwarded-For` do Caddy) e a
   origem. DE fora/erro HTTP → 502 (o ticket pode ter sido gasto: o navegador cai para a DE e vê
   "Ticket inválido"). **Se a DE passar dos 4 s, a ponte desiste** (502) e o navegador cai para a
   DE com o mesmo ticket: a DE devolve o ticket se notar a desistência antes de registrar a
   sessão e, depois disso, a Alemanha retoma a sessão que nunca pulsou. Recusa da DE (`ok:false`)
   → aceita e fecha com o código e o texto dela (4401, 4404, 4409, 1008, 4500).

Recusa antes de aceitar = o navegador vê 1006 e **cai sozinho para a ligação pela DE** com o
mesmo ticket. Então SP fora do ar, sem túnel SP ou DNS errado não impedem ninguém de abrir.

**Castigo (ticket inventado).** A ponte não tem como saber se um ticket vale (só a DE sabe), e
quem não tem login consegue mandar um ticket qualquer com o formato certo: cada um custa um TCP
até o celular (pelo 4G) e uma consulta à DE. A DE responde 4401 sem gravar nada no Histórico (só
o log `celulares_sp_ticket_invalido`, sem o ticket). Contam como erro do IP (IPv6: o /64):

- o **4401 da DE** (4404/4409/1008 vêm de ticket que vale: não contam);
- o **503 `sem_tela` por EOF ou lixo**: a porta fechou sem cumprimentar (fora de sessão o
  celular não escuta a tela; o sshd aceita e fecha) ou cumprimentou com outra coisa. Sem isso, um
  ticket inventado contra um celular com a tela parada nunca chegaria ao 4401 e só o limite por
  minuto o seguraria. O tempo esgotado (a sessão SSH morta logo depois de o celular reiniciar) e
  o erro de rede (RST) **não** contam: são do celular, não de quem pede;
- o **499 `navegador_saiu`**: a sonda já abriu o TCP (e o cliente VNC) no celular; sem isso,
  quem fecha logo depois do pedido sondaria um celular de tela ligada sem nunca ser castigado.

**5 erros seguidos** (sem nenhuma abertura boa no meio; cada um a menos de 10 min do anterior) =
**10 min levando 429** logo no passo 3 — nem TCP, nem DE — e o log diz `ip_castigado`. Errou de
novo até 10 min depois do fim do castigo = castigo de novo no 1º erro. Para quem é de verdade, o
429 só faz o navegador abrir pela DE (mais lento), nada quebra (o Abrir só entrega o ticket com a
tela já ligada, então quem é de verdade quase nunca colhe `sem_tela`). Limite conhecido: o castigo
é por IP, e o escritório divide um IP. Um celular com defeito (a tela cai logo depois do "ok
ligado") que alguém tente abrir 5 vezes seguidas manda o escritório inteiro para a Alemanha por
10 min: mais lento, mas abre.

### A sessão

Igual à ponte da DE (`apps/api/app/celulares/ponte.py`): os bytes passam sem mexer; tempo máximo
e sem uso com os limites que a DE mandou no entrar (pedido de quadro não conta como uso). Como o
cumprimento é lido **antes** de aceitar, fechar depois é, na prática, sempre 4503 (o celular
caiu); o 4502 (a tela não abriu) só vem pela Alemanha. No lugar da trava do Redis, o **pulso**: a
cada 2 s `POST /pulso` (5 s); `{"parar": "<motivo>"}` fecha com o código daquele motivo; 30 s
seguidos sem falar com a DE → fecha com "erro" (4500). Quando o celular cai, uma última
conferida na DE: se foi o Encerrar (que manda o stop), o navegador vê "Sessão encerrada", não "O
celular caiu".

No fim: fecha o TCP e o WebSocket e manda `POST /fim` com o motivo (3 tentativas em ~10 s). A
DE solta a trava, manda o stop e grava o Histórico (com "via São Paulo"). Se o fim não chegar, a
DE fecha sozinha a sessão sem pulso há 30 s ("A ponte de São Paulo parou de responder").

Códigos: 4001 Sessão encerrada · 4002 Tempo máximo · 4003 Sem uso · 4004 Aberta de novo em
outra aba · 4005 Encerrada em outra tela · 4502 A tela do celular não abriu · 4503 O celular
caiu · 4500 Erro na ponte.

### As chaves dos celulares

A cada 60 s (e ao subir) a ponte pede `GET /api/celulares-sp/chaves` e só grava
`data/chaves/authorized_keys` (temporário + rename, 0644, dono 10022) se mudou e se TODAS as
linhas forem vazias, comentário ou exatamente

```
restrict,port-forwarding,permitlisten="0.0.0.0:<15900+id>" ssh-ed25519 <base64> davinci-celular-<id>
```

com id 1..999, a porta da tela daquele id e uma chave ed25519 de verdade, um celular por
linha. Qualquer outra coisa (ou a DE fora) = **o arquivo velho fica** e o log avisa
(`chaves_recusadas` / `chaves_falhou`). A vigia do túnel derruba o celular cuja linha saiu.

**Relato.** Logo depois de cada busca (no boot também, e **mesmo quando a busca ou a gravação
falhou**) a ponte manda `POST /api/celulares-sp/estado` com o `authorized_keys` que está no
disco (`null` = sem arquivo ou ilegível) e o fim (até 256 KiB) de `data/publico/alertas`, os
avisos "chave usada em dois lugares" da vigia do túnel SP (`""` = nenhum aviso). A DE só
oferece a SP a um celular (o Abrir devolve `ws_url_sp`; o `entrar` confere de novo, antes de
gastar o ticket) com relato de menos de 150 s em que a linha DELE bate com o cadastro e sem
aviso da vigia de nenhum dos dois túneis. Senão o navegador vai pela Alemanha, como antes: a
chave trocada há pouco (ou a busca daqui falhando, com o arquivo velho valendo) e o aviso da
vigia daqui não passam pela SP. Sem a pasta `data/publico` montada (ou sem leitura) a ponte
**não relata** (`relato_sem_avisos` no log), em vez de dizer que não há aviso.

### O que nunca vai para log

O ticket (vai no cabeçalho `Sec-WebSocket-Protocol`), o `SP_TOKEN`, senhas. A ponte loga uma
linha JSON por evento (`tela_aberta`, `tela_recusada`, `tela_nao_abriu`, `ip_castigado`,
`tela_fechou`, `pulso_falhou`, `fim_falhou`, `chaves_*`, `relato_*`) sem nada disso; o access log do aiohttp está desligado.
O Caddy não tem access log e os registros de erro do proxy (que trazem os cabeçalhos) ficam de
fora do log dele. O `.env` nunca é impresso (nem pelo `instalar.sh`).

## Arquivos

| arquivo | |
|---|---|
| `docker-compose.yml` | os três serviços; no servidor, o `docker-compose.override.yml` (gerado pelo `instalar.sh`) troca o build do túnel de `../tunel` para `./tunel` |
| `Caddyfile` | `tela-sp.hadken.com`: `/tela/*` → `ponte_sp:8080`, resto 404, sem log de acesso |
| `ponte/ponte_sp.py` | a ponte |
| `ponte/requirements.txt` | aiohttp e dependências, versões e hashes fixos (só rodas, sem compilar) |
| `ponte/Dockerfile` | `python:3.12-alpine`, uid 10022 |
| `ponte/test_ponte_sp.py` | testes (DE e celular de mentira) |
| `instalar.sh` | instala/atualiza no servidor (root, idempotente) |

## Publicar (o coordenador, à mão)

Antes, uma vez:

- **DNS**: `tela-sp.hadken.com` A → `216.238.120.147`, **sem o proxy do Cloudflare** (nuvem
  cinza): o TLS é do Caddy e o celular usa o mesmo nome na porta 2222.
- **Firewall** (no servidor SP). O Ubuntu da Vultr vem com o ufw ligado e só a 22:
  ```sh
  ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 2222/tcp && ufw enable
  ufw status
  ```
  Atenção: porta publicada pelo Docker passa por fora do ufw. As únicas publicadas aqui são
  80, 443 e 2222 (a ponte e as portas dos celulares não saem da máquina). Se a conta da Vultr
  usar "Firewall Group", liberar as mesmas quatro lá também. UDP 443 não precisa (sem HTTP/3).
- **Segredo** (`SP_TOKEN` = `CELULARES_SP_TOKEN` da DE, ≥ 32 caracteres, só ASCII sem espaço;
  ex. `openssl rand -hex 32`). Gerar uma vez sem mostrar na tela e pôr nos dois `.env`.
- **`/opt/celulares-sp/.env`** (root, modo 600; criar a pasta antes com
  `install -d -m 0755 /opt/celulares-sp`; o `instalar.sh` confere, acerta dono/modo e não mostra):
  ```
  DE_URL=https://app.hadken.com
  SP_TOKEN=<o mesmo CELULARES_SP_TOKEN da DE, sem aspas>
  ORIGENS=https://app.hadken.com
  TUNEL_HOST=tunel_sp
  ```

A cada publicação:

1. Copiar as DUAS pastas, lado a lado, para o servidor (ex. do Mac, da raiz do repositório):
   ```sh
   ssh root@216.238.120.147 mkdir -p /root/celulares-prontidao
   scp -r infra/celulares-prontidao/sp infra/celulares-prontidao/tunel root@216.238.120.147:/root/celulares-prontidao/
   ```
2. No servidor: `bash /root/celulares-prontidao/sp/instalar.sh`. Ele copia o código para
   `/opt/celulares-sp` (`sp/` → `./`, `tunel/` → `./tunel`), grava o
   `docker-compose.override.yml`, cria `data/{chaves,hostkeys,publico,caddy}` com dono e modo
   certos, confere o `.env`, roda `docker compose up -d --build` e mostra `docker compose ps` e a
   impressão digital da chave do servidor do túnel.
3. Só na 1ª vez: a chave pública do servidor do túnel SP
   (`/opt/celulares-sp/data/publico/ssh_host_ed25519_key.pub`) vai para o Mac do preparo em
   `~/.davinci-celulares/servidor_tunel_sp_ed25519.pub`; o `preparar_celular.sh --sp-host
   tela-sp.hadken.com` a fixa no celular como `davinci-tunel-sp`. Conferir a impressão digital
   (`ssh-keygen -l -f …`) com a que o `instalar.sh` mostrou. Nunca `ssh-keygen`/`ssh-keyscan`
   para "descobrir" a chave pela rede.
4. Na DE (`.env` + api, roteiro de sempre): `CELULARES_SP_TOKEN=<o mesmo>`,
   `CELULARES_SP_IPS=216.238.120.147` e, por último, `CELULARES_SP_WS_URL=wss://tela-sp.hadken.com/tela`
   (com ele vazio, nada muda para ninguém).

Sempre rodar o `docker compose` de dentro de `/opt/celulares-sp` (sem `-f`): é assim que o
`docker-compose.override.yml` entra. Nunca `docker compose down -v`.

## Conferir

No servidor (`cd /opt/celulares-sp`):

- `docker compose ps`: `tunel_sp` e `ponte_sp` healthy, `caddy` up.
- `docker compose logs ponte_sp`: `ponte_sp_subiu`, `chaves_gravadas` e `relato_enviado`.
  `chaves_falhou`/`relato_falhou` com `http_404` = a DE ainda sem o
  `CELULARES_SP_TOKEN`/`CELULARES_SP_IPS` certos (o arquivo velho fica; a DE não oferece a SP).
  `relato_sem_avisos` = `data/publico` não montada na ponte (a DE não oferece a SP). A ponte sai para a DE só por IPv4; se a DE vir outro IP (ex.: um proxy na frente de
  app.hadken.com), o `CELULARES_SP_IPS` não casa e tudo dá 404. `config_invalida` = `.env`
  errado (o contêiner reinicia em laço até corrigir).
- `cat data/chaves/authorized_keys`: o cabeçalho e uma linha por celular ativo, só com
  `permitlisten="0.0.0.0:<15900+id>"`; `ls -ln data/chaves` = dono 10022, `-rw-r--r--`.
- `docker compose exec ponte_sp python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8080/saude').read().decode())"`
  → `{"ok": true, "sessoes": 0, "chaves": "ok", "relato": "ok"}`.
- Celular com o 2º túnel ligado: `docker compose exec tunel_sp netstat -ltn` mostra
  `0.0.0.0:<15900+id>`; `docker compose logs tunel_sp` mostra a chave aceita.
- `docker compose exec tunel_sp id -u` = 10022; `docker compose exec ponte_sp id -u` = 10022.
- `data/publico/alertas` não existe. A vigia do túnel SP avisa ali "chave usada em dois
  lugares" como na DE; a ponte manda o arquivo à DE no relato (a cada 60 s) e o aviso trava o
  Abrir daquele celular como um aviso da vigia de lá (e a SP deixa de ser oferecida a ele).
  Também em `docker compose logs tunel_sp | grep AVISO`.
- Na DE, o log da api não tem `celulares_sp_nao_oferecida` (com `motivo=sem_relato`,
  `relato_velho` ou `chaves` = o relato não chega ou não bate; `alerta` = aviso da vigia).

De fora:

- `curl -sI https://tela-sp.hadken.com/` → 404 (certificado válido); `…/saude` → 404;
  `…/tela/1` sem Origin → 403.
- Do 4G (não do escritório): `nc -vz tela-sp.hadken.com 2222` conecta.
- No DaVinci: abrir a tela de um celular com o túnel SP → a barra mostra "via São Paulo"; no
  log da ponte, `tela_aberta` e depois `tela_fechou` com o motivo; o Histórico da DE com "via
  São Paulo". Celular sem o túnel SP → abre "via Alemanha" (a ponte loga `tela_recusada`
  `sem_tunel` 503); com o túnel SP e a tela parada → `sem_tela` 503 (o `erro` diz qual:
  `IncompleteReadError` = a porta fechou, `TimeoutError` = calada, `ValueError` = não é VNC).
- `docker compose logs caddy` não tem `tkt.` nem caminho `/tela/` de ninguém.

## Desfazer

- **Rápido, sem tocar na SP**: na DE, `CELULARES_SP_WS_URL=` (vazio) e recriar a api. O Abrir
  para de mandar `ws_url_sp` e todo mundo volta a abrir pela DE.
- **Parar a SP**: `cd /opt/celulares-sp && docker compose down` (SEM `-v`; `data/` fica). O
  navegador que tentar a SP cai para a DE sozinho; o 2º túnel dos celulares fica tentando
  reconectar em laço (inofensivo) até prepará-los de novo sem `--sp-host`.
- Nunca apagar `data/hostkeys`: sem ela, os celulares preparados com a SP recusam o servidor até
  serem preparados de novo.

## Testes (no Mac)

```sh
V=/caminho/do/venv   # python 3.12 com aiohttp==3.14.5, pytest e pytest-aiohttp
uv venv --python 3.12 "$V" && uv pip install --python "$V/bin/python" aiohttp==3.14.5 pytest pytest-aiohttp
~/DaVinci/umporvez.pl testes 600 "$V/bin/python" -m pytest -p no:cacheprovider \
  -o asyncio_default_fixture_loop_scope=function infra/celulares-prontidao/sp/ponte/test_ponte_sp.py
```

Os testes não abrem rede de fora: DE de mentira (aiohttp) e "celular" de mentira (TCP que manda
`RFB 003.008`) em 127.0.0.1.

## Pendências

- **Quem tem túnel SP fica visível de fora**: o 503 junta "sem túnel" e "sem tela", mas o tempo
  dele separa os dois: sem túnel = recusa na hora (nada escuta a porta no `tunel_sp`); com túnel
  e tela parada = uma ida ao celular pelo 4G até o EOF (ou os 2 s inteiros, com a sessão morta).
  E 101 + 4401 diz quais estão com a tela ligada agora. Vem do contrato (a sonda vem antes do
  entrar para não gastar o ticket de quem cai para a DE); o limite por minuto e o castigo (que
  agora conta também o `sem_tela` por EOF ou lixo) só deixam a varredura lenta. Esconder exigiria
  a DE conferir o ticket sem gastá-lo antes da sonda (mudança de contrato).
- ~~DE grava "não abriu" no Histórico para o 4401 da SP~~ — **feito**: o `entrar` responde 4401
  sem Histórico (só o log `celulares_sp_ticket_invalido`, sem o ticket).
