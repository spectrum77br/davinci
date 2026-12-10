# Túnel dos celulares de prontidão (serviço `celulares_tunel`)

Plano do dono: `relatorios/celulares_prontidao/plano.md` (09/12/2026). Código da api:
`apps/api/app/celulares/` e `apps/api/app/routers/celulares.py`.

## O que é

Um sshd (Alpine, sem root, uid 10022) que só serve para o celular abrir um túnel
**reverso** de duas portas até o servidor:

| Celular (127.0.0.1) | Dentro do contêiner      | Para quê                             |
|---------------------|--------------------------|--------------------------------------|
| 5900 (droidVNC-NG)  | `0.0.0.0:15900+id`       | a tela (a api liga o noVNC aqui)     |
| 5901 (Termux)       | `0.0.0.0:16900+id`       | o controle: `start`/`stop`/`status`  |

`id` = o número do celular na tela Admin › Celulares (1 a 999). Essas portas só existem
dentro da rede `celulares_net` (api + túnel). Só a porta **2222** é publicada.

- Cada celular tem a sua chave; a linha do `authorized_keys` só deixa abrir **as duas portas
  dele** (`restrict,port-forwarding,permitlisten=…`). A api reescreve o arquivo a partir do
  banco (volume `data/celulares-tunel/chaves`, só leitura aqui); o sshd lê a cada conexão.
- Nada de shell, terminal, `-L`, agente, X11 (sshd_config). Conferido com o OpenSSH 10.3 em
  09/12: túnel certo funciona; outra porta, outro endereço, `-L`, comando, chave
  desconhecida, chave tirada do arquivo e 2ª conexão com a mesma chave são recusados.
- A `vigia.sh` (a cada 5 s, lendo o `/proc` e o log do sshd em `/tmp/sshd.log`):
  - derruba a conexão do celular que saiu do arquivo (desativado ou chave trocada);
  - derruba a conexão que autenticou e ficou 30 s sem segurar porta nenhuma (quem tem uma
    cópia da chave e fica esperando a porta do celular soltar);
  - **avisa** quando a mesma chave aparece em dois lugares: duas conexões vivas ao mesmo
    tempo (derruba as duas) ou tentativas de entrar por mais de 90 s enquanto outra conexão
    dela segura as portas. O aviso vai para `data/celulares-tunel/publico/alertas`
    (`<epoch> SHA256:<impressão> <motivo>`); a tela Celulares mostra "Chave usada em dois
    lugares" e bloqueia o Abrir daquele celular até prepará-lo de novo ou alguém liberar
    (Editar, com o segundo código). Tudo o que ela faz aparece no `docker logs` com
    `celulares_tunel vigia:`.
- A chave do servidor fica em `data/celulares-tunel/hostkeys` (os celulares a fixam). **Nunca
  apagar**: sem ela, todos param até serem preparados de novo. A parte pública vai para
  `data/celulares-tunel/publico` e aparece em `GET /api/celulares/servidor`.

## Publicar (só o dono, à mão)

O `davinci-deploy` recusa mudança em `docker-compose*.yml` e `infra/`. Como no IP da loja:

1. `df -h /` abaixo de 90% (liberar antes, se precisar).
2. `git pull` em `/opt/davinci`.
3. Pastas (uma vez):
   ```sh
   install -d -m 0755 data/celulares-tunel/chaves
   install -d -m 0700 -o 10022 -g 10022 data/celulares-tunel/hostkeys
   install -d -m 0755 -o 10022 -g 10022 data/celulares-tunel/publico
   ```
4. No `.env`, opcional: `CELULARES_USUARIOS=<id do admin de confiança>` (vazio = só o dono).
   É o **id** (UUID) do usuário, não o e-mail (o e-mail se troca na tela de Usuários):
   `select id from users where email = '…';`. E-mail na lista é ignorado (fica no log).
5. Build, migration (0600_celulares) com a imagem nova e `up -d` sem listar serviços (o roteiro de sempre).
   A api é recriada: entra na `celulares_net` e ganha os volumes.
6. Conferir:
   - `docker compose ps celulares_tunel` = healthy; `docker logs davinci-celulares_tunel-1`;
   - `cat data/celulares-tunel/publico/ssh_host_ed25519_key.pub` (a chave que os celulares fixam);
   - `cat data/celulares-tunel/chaves/authorized_keys` (só o cabeçalho até cadastrar celulares);
   - `data/celulares-tunel/publico/alertas` não existe (só aparece com um aviso da vigia);
   - `docker exec davinci-celulares_tunel-1 id -u` = 10022; de dentro, `pg18` e `redis7` não resolvem;
   - de fora (do 4G, não do escritório): `nc -vz app.hadken.com 2222` conecta. A regra TCP 2222
     já existe no Firewall da Hetzner: conferir que a origem é "Any IPv4".

Caddy: nada muda (o `/api/*` já leva o WebSocket da tela). Nunca recarregar o Caddy.

Desfazer: `docker compose … stop celulares_tunel` (os celulares param de conectar). A tabela
`celulares` fica; o IP da loja (porta 21080) não tem nada a ver com isto.

## O que o celular faz (contrato para o preparo)

```
ssh -N -T -p 2222 -i ~/.ssh/id_davinci \
  -o BatchMode=yes -o IdentitiesOnly=yes \
  -o StrictHostKeyChecking=yes -o UserKnownHostsFile=~/.ssh/known_hosts_davinci \
  -o HostKeyAlias=davinci-tunel \
  -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
  -o ConnectTimeout=15 \
  -R 0.0.0.0:<15900+id>:127.0.0.1:5900 \
  -R 0.0.0.0:<16900+id>:127.0.0.1:5901 \
  tunel@app.hadken.com
```

- `known_hosts_davinci` = uma linha `davinci-tunel ssh-ed25519 AAAA…` (o campo `known_hosts` de
  `GET /api/celulares/servidor`).
- Pedir **exatamente** `0.0.0.0:<porta>`: outro endereço não casa com o `permitlisten`.
- Repetir em laço com espera crescente: depois de uma queda, a porta fica presa até ~45 s
  (ClientAlive) e a reconexão é recusada nesse meio-tempo.
- Controle (ouvinte em 127.0.0.1:5901): lê uma linha (`start`, `stop` ou `status`), responde uma
  linha e fecha: `ok ligado`, `ok desligado` ou `erro <motivo>`. Detalhes em
  `apps/api/app/celulares/controle.py`.

### 2º túnel: São Paulo, só a tela (opcional)

Celular preparado com `--sp-host` (`sp_host=`/`sp_porta=` no `celular.conf`) roda, ao lado do
de cima e sem mexer nele, um 2º ssh até o MESMO contêiner deste túnel publicado em São Paulo
(`infra/celulares-prontidao/sp`, `tela-sp.hadken.com:2222`):

```
ssh -N -T -p 2222 -i ~/.ssh/id_davinci \
  … (as mesmas opções de cima) \
  -o HostKeyAlias=davinci-tunel-sp \
  -R 0.0.0.0:<15900+id>:127.0.0.1:5900 \
  tunel@tela-sp.hadken.com
```

- A **mesma chave** do celular. O `authorized_keys` de lá vem da DE
  (`GET /api/celulares-sp/chaves`) e libera só a porta da tela:
  `restrict,port-forwarding,permitlisten="0.0.0.0:<15900+id>" …`. Pedir o controle lá derrubaria
  o túnel (`ExitOnForwardFailure`): o controle é só pela DE.
- Chave fixa própria: o `known_hosts` do celular ganha a linha
  `davinci-tunel-sp ssh-ed25519 AAAA…` (a pública de `/opt/celulares-sp/data/publico`), além da
  `davinci-tunel`. Cada servidor tem a sua.
- Laço e espera crescente iguais aos de cima, com pid e log próprios no celular
  (`run/ssh_sp.pid`, `log/tunel_sp.log`). Se ele cair, a tela abre pela DE como antes.
- A vigia deste contêiner em São Paulo só vê as conexões de lá: a mesma chave na DE e em São
  Paulo ao mesmo tempo é o normal, não "chave usada em dois lugares".
