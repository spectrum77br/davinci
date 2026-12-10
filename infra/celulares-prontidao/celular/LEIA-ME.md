# Celulares de prontidão: preparar o celular

Plano aprovado em 09/12/2026 (`relatorios/celulares_prontidao/plano.md`, fora do git).

Este guia é para quem prepara o celular **no escritório, uma vez**. A pessoa em casa não faz nada disso.

**O que não muda:** o IP da loja no celular (link, Hiddify, Cortar agora, Soltar o IP) continua igual.

## Como funciona

- **droidVNC-NG** mostra a tela. Atende só **dentro do celular** (127.0.0.1:5900), com senha. Não liga sozinho no boot.
- **Termux** mantém um túnel cifrado (SSH) até o servidor: `tunel@app.hadken.com`, porta **2222**. O túnel leva duas portas:
  - **15900 + número do celular**: a tela;
  - **16900 + número do celular**: o controle.
- **São Paulo (opcional, `--sp-host`)**: um **2º túnel**, com a mesma chave do celular, até `tunel@tela-sp.hadken.com`, porta **2222**. Leva **só a tela** (15900 + número do celular). Serve para a imagem andar só pelo Brasil, sem ir até a Alemanha e voltar.
  - O controle, o verde e toda a regra (quem abre, Encerrar, Histórico) continuam pela Alemanha.
  - Se o túnel de São Paulo cair ou não conectar, o DaVinci mostra a tela pela Alemanha, como antes, sem ninguém fazer nada.
  - Sem `--sp-host` o celular fica como sempre foi (só Alemanha).
- **Controle** (127.0.0.1:5901 no celular): o DaVinci manda `start`, `stop` ou `status`. Nada mais é aceito.
- **Vigia**: a cada 30 s, para a tela se ela ficar ligada mais de 30 min ou se escutar fora do celular.
- **Hiddify**: só o Chrome passa pelo IP da loja. O túnel usa a internet da casa. O preparo confere isso pelo Android.

Exemplo: o celular nº 7 usa as portas 15907 (tela) e 16907 (controle).

## Antes de começar (uma vez por Mac)

1. **adb** instalado: `brew install android-platform-tools`.
2. **APKs oficiais.** Precisa de ~400 MB livres.
   ```
   infra/celulares-prontidao/celular/baixar_apks.sh
   ```
   Eles vão para `~/.davinci-celulares/apks/`. O script confere o sha256 e a assinatura de cada um contra `apks.manifesto`:
   - Termux 0.118.3 e Termux:Boot 0.8.1, do F-Droid;
   - droidVNC-NG 2.22.3, do GitHub do autor;
   - Hiddify 5.9.15 arm64, do GitHub. Se o celular já tem o Hiddify **da Play Store**, o script deixa como está (é o mesmo app oficial; trocar apagaria o link já importado).
3. **Chave do servidor do túnel.** Só depois que o serviço `celulares_tunel` estiver no ar (`infra/celulares-prontidao/tunel/README.md`). Salve em `~/.davinci-celulares/servidor_tunel_ed25519.pub` por um destes caminhos:
   - no DaVinci, tela Celulares: a linha "known_hosts" do servidor (`GET /api/celulares/servidor`). Pode colar a linha inteira, com o `davinci-tunel` na frente;
   - ou quem tem acesso ao servidor:
     ```
     ssh -i ~/.ssh/coolify root@46.225.188.20 cat /opt/davinci/data/celulares-tunel/publico/ssh_host_ed25519_key.pub \
       > ~/.davinci-celulares/servidor_tunel_ed25519.pub
     ```
   - Nunca use `ssh-keyscan`: a chave tem que vir por um acesso já autenticado.
   - O preparo mostra a impressão digital. Compare com a do servidor.
4. **Chave do servidor de São Paulo** (só para preparar com `--sp-host`). Depois que o servidor de São Paulo estiver no ar (`infra/celulares-prontidao/sp/README.md`), quem tem acesso a ele copia `/opt/celulares-sp/data/publico/ssh_host_ed25519_key.pub` para `~/.davinci-celulares/servidor_tunel_sp_ed25519.pub`.
   - Vale o `.pub` puro ou a linha `davinci-tunel-sp ssh-ed25519 …`. A linha `davinci-tunel …` (a da Alemanha) é recusada.
   - Cada servidor tem a sua chave: se as duas forem iguais, o preparo para (arquivo trocado).
   - Nunca `ssh-keyscan`. O preparo mostra a impressão digital: compare com a que o `instalar.sh` de São Paulo mostrou.

## Checklist no escritório (por celular, ~45 min)

### No celular, antes do script

- [ ] Android 14 ou mais novo, do modelo testado na Etapa 1.
- [ ] Se veio de outro titular: **zerar** (restaurar de fábrica). 1 celular = 1 titular.
- [ ] No assistente inicial: **pular** a conta Google. Nunca pôr conta Google.
- [ ] Tela de bloqueio: **Nenhum**. O script recusa celular com senha, PIN ou padrão.
- [ ] Samsung: desligar o **Auto Blocker** (Configurações › Segurança e privacidade). Ele bloqueia o cabo.
- [ ] Ligar a **depuração USB**:
  - Sobre o telefone › tocar 7× em "Número da versão";
  - Opções do desenvolvedor › Depuração USB;
  - ligar no Mac e tocar em "Sempre permitir".
- [ ] Wi-Fi do escritório (o Termux baixa pacotes).
- [ ] **Fique com o celular na mão durante a instalação.** O Play Protect mostra "App de risco bloqueado" para Termux, Termux:Boot e droidVNC-NG (não vieram da Play Store). Toque em **"Mais detalhes" › "Instalar assim mesmo"**. Se ninguém tocar em ~1 min, a instalação é recusada e é só rodar de novo. O script deixa a tela acesa enquanto está no cabo e devolve ao normal no fim.

### No DaVinci

- [ ] Celulares › cadastrar: nome e titular. **Anote o número** (id).

### No Mac

```
infra/celulares-prontidao/celular/preparar_celular.sh --id 7 --sp-host tela-sp.hadken.com
```

- `--sp-host` liga o 2º túnel, só da tela, até São Paulo (porta 2222; outra com `--sp-porta`). Sem ele, o celular fica só com a Alemanha, como antes.
- **Celular já preparado, para ligar São Paulo:** religue a depuração USB e rode o mesmo comando com `--pular-apks`. Como a chave foi apagada do Mac depois do verde, sai uma chave **nova**: cole no DaVinci (Editar, com o segundo código). A mesma chave vale nos dois servidores: o DaVinci manda para São Paulo sozinho, em até 1 min.
- `--sp-host` não combina com `--pular-termux` nem com `--so-testar`: a configuração de São Paulo só chega ao celular no passo do Termux.

O script:
1. confere o Android, a tela sem senha e que não há outro app de VPN;
2. instala os 4 apps pelo cabo, só se o sha256 e a assinatura baterem;
3. ajusta o celular:
   - tira os apps da economia de bateria;
   - desliga o "phantom process killer";
   - tela apaga em 10 min;
   - localização desligada;
   - câmera do Chrome liberada e localização do Chrome negada;
   - atualização automática do sistema desligada;
4. droidVNC-NG:
   - permissão fixa de ver a tela;
   - acessibilidade (toque e digitação);
   - `defaults.json` com: só dentro do celular, senha, chave de acesso e não ligar no boot;
5. **Hiddify: a VPN leva só o Chrome.** Com a VPN ligada, o Android diz quais apps ela leva (`dumpsys connectivity`):
   - se a VPN estiver desligada, o script pede: abra o Hiddify, ligue qualquer loja e aperte Enter no Mac (ele espera até 30 s a VPN aparecer);
   - leva o Termux = "Roteamento por aplicativo" desligado: o script **para** e diz o que mudar no Hiddify;
   - não leva o Chrome: avisa (a facial não sairia pelo IP da loja) e segue;
   - certo: "Ok: a VPN leva só o Chrome". Aí já pode desligar a VPN;
   - Hiddify ainda sem loja: digite `p` para pular. Sai um aviso forte e você confere depois (Checklist › Hiddify);
6. cria no Mac a chave do túnel, a senha da tela e a chave de acesso, em `~/.davinci-celulares/celular-7/` (só você lê);
7. **Termux, com você:**
   - o Termux abre no celular;
   - quando aparecer o `$`, aperte Enter no Mac;
   - o script digita o comando e acompanha;
   - os segredos vão pelo cabo e não passam pela memória compartilhada do celular;
8. testa:
   - o controle responde;
   - a tela liga e responde como VNC;
   - ela escuta só dentro do celular;
   - ela para;
   - o celular reinicia e o controle volta sozinho, com a tela desligada;
9. mostra a **chave pública** e copia a **senha da tela**, para colar no DaVinci: Celulares › no cartão do celular, **Editar** › "Chave do celular" e "Senha da tela" › **segundo código** (a mesma senha extra do Abrir) › Salvar. O resumo diz também se o celular tem o túnel de São Paulo;
10. pergunta se ficou verde. Se ficou:
   - **apaga do Mac** a chave privada do túnel, a senha da tela e a chave de acesso (ficam só no celular e, a senha, no DaVinci). Antes, confira que o cartão não diz "Falta a senha da tela". Para guardar, digite `guardar`;
   - **desliga a depuração USB** e as opções do desenvolvedor.

Para rodar de novo (atualizar apps ou scripts), religue a depuração USB e rode o mesmo comando. O que já está certo fica igual. Como a chave e a senha foram apagadas do Mac, o script cria **novas**: cole as duas de novo no DaVinci (Editar, com o segundo código). Com `--pular-termux` ele para, porque a chave nova precisa ir para o celular.

### No celular, depois do script

- [ ] **Hiddify:**
  - Região = Outro;
  - DNS falso ligado;
  - Configurações › Roteamento › Roteamento por aplicativo **LIGADO**, "Apenas proxy", Escolher aplicativos: **só o Chrome**. **O preparo confere** (passo 5) e para se a VPN levar o Termux;
    - se você pulou a conferência (`p`): com a depuração USB ligada, ligue a VPN e rode `preparar_celular.sh --id 7 --so-testar --sem-reiniciar --manter-depuracao`. Depois desligue a VPN e a depuração;
  - **não** ligar "VPN sempre ativa" nem "Bloquear conexões sem VPN": cortaria o túnel (o preparo também confere);
  - **Sintoma:** ligou a VPN e o celular ficou **sem sinal** no DaVinci = Roteamento por aplicativo **desligado**. O Hiddify leva todos os apps, inclusive o Termux; os túneis saem pelo IP da loja, que recusa o nosso servidor. Arrume como acima e desligue e ligue a VPN (celular 1, 10/12).
- [ ] **Chrome:**
  - abrir uma vez e "Usar sem conta";
  - desligar "Salvar senhas" e o preenchimento automático;
  - nunca usar aba anônima.
- [ ] Navegador separado só para o link do IP da loja (plano, item 1).
- [ ] Limite de carga em 85%:
  - Samsung: Bateria › Proteção da bateria;
  - Motorola: Otimizar carregamento.
- [ ] Atualização do sistema no menu do fabricante. Samsung: Atualização de software › baixar automaticamente por Wi-Fi = desligado.
- [ ] Troca automática de Wi-Fi para 4G desligada. Samsung: Wi-Fi › Intelligent Wi-Fi.
- [ ] Samsung: Bateria › Limites de uso em segundo plano › **Apps que nunca dormem**:
  - Termux;
  - Termux:Boot;
  - droidVNC-NG;
  - Hiddify.
- [ ] Wi-Fi da casa gravado, se tiver a senha, e chip 4G.
- [ ] Etiqueta com o nome do titular: "Só para a facial, não mexer".
- [ ] Opcional: religar o Auto Blocker. Para preparar de novo, desligue antes.

## Como testar

- **O script já testa** controle, tela, portas e reinício.
- **Verde no DaVinci:** depois de colar a chave, a bolinha fica verde em até 2 min.
- **Reinício à mão:** desligue e ligue o celular. Tem que voltar a verde em até 3 min, sem ninguém tocar nele.
- **Rede da casa:** de outro aparelho no mesmo Wi-Fi, `nc -vz <IP do celular> 5900` tem que ser **recusado**.
- **De ponta a ponta:**
  - no DaVinci, Abrir;
  - a tela aparece. Com `--sp-host`, a barra de cima diz "via São Paulo" (até 1 min depois de salvar a chave no DaVinci, ainda pode não dizer: aí não aparece "via" nenhum, ou aparece "via Alemanha");
  - tocar e digitar no Chrome;
  - Encerrar;
  - a notificação do droidVNC-NG some.

## O que a pessoa em casa nunca faz

- Não abre o droidVNC-NG nem o Termux.
- Não toca em **Exit** na notificação do Termux.
- Não desliga a acessibilidade, mesmo se o Android avisar que o app "tem controle total".
- Não atualiza nem instala apps.
- Não põe senha de tela.
- Não liga VPN, nem "Secure Wi-Fi".
- Não tira o celular da tomada nem do Wi-Fi.

Ela só atende o telefone, aperta o botão de ligar se a tela estiver apagada e faz a facial.

## Tirar um celular (perdido, roubado, troca de titular)

1. **No DaVinci:** Celulares › desativar o celular. A chave sai do servidor e ele não conecta mais.
   - A conexão que já estava aberta cai em até ~5 s (a vigia do túnel derruba).
   - Em São Paulo a chave sai em até ~1 min (a ponte de lá busca a lista no DaVinci a cada 60 s) e a vigia de lá derruba o 2º túnel.
2. **No Mac:** apagar a pasta do celular (depois do verde ela só tem a chave pública e o `info.txt`; se alguém digitou `guardar`, tem também a chave privada e a senha da tela).
   ```
   rm -rf ~/.davinci-celulares/celular-7
   ```
3. **Se o celular voltar:** zerar e preparar do zero.

**Só trocar a chave** (suspeita de vazamento, ou a tela Celulares mostra "Chave usada em dois lugares"):
```
preparar_celular.sh --id 7 --nova-chave --pular-apks
```
Depois, cole a nova chave no DaVinci (Editar, com o segundo código). Com `--nova-senha`, troca também a senha da tela.

**"Chave usada em dois lugares"** na tela Celulares: a vigia do túnel viu a chave deste celular em duas conexões ao mesmo tempo, ou tentando entrar de outro lugar enquanto ele estava conectado. O Abrir fica bloqueado, porque a tela que abriria pode ser de outra máquina (alguém que copiou a chave do Termux). O certo é preparar de novo com `--nova-chave`. Se for um engano conhecido (ex.: preparou o mesmo número em dois aparelhos), Editar › "Já conferi: liberar o Abrir" › segundo código.

## Não ficou verde

1. **A chave colada é a mesma?** Compare a impressão digital que o script mostrou.
2. **A porta 2222 passa no firewall?** De um celular no 4G: `nc -vz app.hadken.com 2222`.
   - Recusado ou conectado = passa.
   - Tempo esgotado = falta a regra no firewall da Hetzner.
3. **Ficou sem sinal logo depois de ligar a VPN?** Roteamento por aplicativo desligado no Hiddify (Checklist › Hiddify). O `--so-testar` abaixo confere isso também.
4. **O controle está de pé?** Com a depuração ligada:
   ```
   preparar_celular.sh --id 7 --so-testar --sem-reiniciar --manter-depuracao
   ```
5. **Logs no celular**, no Termux:
   - `tail ~/.davinci/log/tunel.log`
     - "Permission denied" = chave não cadastrada;
     - "remote port forwarding failed" = número ou portas trocados;
     - "Host key verification failed" = chave do servidor errada.
   - `bash ~/.davinci/supervisor.sh --conferir`

## A tela não vai por São Paulo (a barra não diz "via São Paulo")

O verde é só da Alemanha (o controle). São Paulo leva só a tela: quando ele falha, a tela abre pela Alemanha, mais lenta, mas abre. A barra diz "via Alemanha" quando São Paulo foi tentado e não abriu; não diz "via" nenhum quando o DaVinci nem ofereceu São Paulo (São Paulo sem a chave deste celular em dia, sem notícia de São Paulo há mais de 2 min ou aviso de chave em dois lugares).

1. **O celular foi preparado com `--sp-host`?** O resumo do preparo e o `info.txt` da pasta do celular no Mac dizem. No Termux, `bash ~/.davinci/supervisor.sh --conferir` mostra uma linha "ok: São Paulo …".
2. **Acabou de salvar a chave no DaVinci?** São Paulo a recebe em até 1 min.
3. **A porta 2222 de São Paulo passa?** Do 4G: `nc -vz tela-sp.hadken.com 2222`.
4. **Log no celular**, no Termux: `tail ~/.davinci/log/tunel_sp.log`. Mesmas mensagens do `tunel.log`:
   - "Permission denied" = a chave ainda não chegou a São Paulo (ou o celular está desativado);
   - "remote port forwarding failed" = número ou porta trocados;
   - "Host key verification failed" = chave de São Paulo errada no preparo (`servidor_tunel_sp_ed25519.pub`).

## Por dentro (para quem mexe no DaVinci)

| Onde | O quê |
|---|---|
| Mac `~/.davinci-celulares/celular-N/` | Durante o preparo: `id_ed25519` (+`.pub`), `senha_vnc`, `chave_acesso`, `info.txt`. Depois do verde: só `id_ed25519.pub` e `info.txt` (com a linha `sao paulo …` se tiver o 2º túnel). Pasta 700, arquivos 600. |
| Mac `~/.davinci-celulares/` | `servidor_tunel_ed25519.pub` (Alemanha) e, para `--sp-host`, `servidor_tunel_sp_ed25519.pub` (São Paulo) |
| Celular, Termux `~/.davinci/` | `celular.conf` (com São Paulo: `sp_host=` e `sp_porta=`, as duas ou nenhuma), `segredos`, `id_ed25519`, `known_hosts` (servidor fixo como `davinci-tunel` e, com São Paulo, `davinci-tunel-sp`), `comum.sh`, `controle.sh`, `supervisor.sh`, `log/` (`tunel.log`, `tunel_sp.log`, …), `run/` (`ssh.pid`, `ssh_sp.pid`, …) |
| Celular, `~/.termux/boot/10-davinci-celular` | Pega o wake lock e sobe o supervisor no boot |
| Celular, `Android/data/net.christianbeier.droidvnc_ng/files/defaults.json` | `interfaceName=lo`, porta 5900, senha, chave de acesso, `startOnBoot=false`, sem transferência de arquivo. Só o app e o adb leem. |

**Túnel.** O celular roda:

```
ssh -N -p 2222 … -R 0.0.0.0:<15900+id>:127.0.0.1:5900 -R 0.0.0.0:<16900+id>:127.0.0.1:5901 tunel@app.hadken.com
```

- Opções: `ExitOnForwardFailure`, `ServerAliveInterval=15` × 3, chave do servidor fixa (`HostKeyAlias=davinci-tunel`, só ssh-ed25519).
- Se cair, tenta de novo: espera 5 s, dobrando até 2 min.
- A linha que o servidor precisa no `authorized_keys`:
  ```
  restrict,port-forwarding,permitlisten="0.0.0.0:<15900+id>",permitlisten="0.0.0.0:<16900+id>" <chave pública colada>
  ```

**Túnel de São Paulo** (só com `sp_host` no `celular.conf`). Um 4º laço do supervisor roda, ao lado do da Alemanha:

```
ssh -N -p 2222 … -o HostKeyAlias=davinci-tunel-sp -R 0.0.0.0:<15900+id>:127.0.0.1:5900 tunel@tela-sp.hadken.com
```

- As mesmas opções e a mesma chave do celular do túnel da Alemanha; só muda a chave fixa do servidor (`davinci-tunel-sp`) e que leva **só a tela**.
- Reconecta sozinho com a mesma espera crescente. Pid em `run/ssh_sp.pid`, log em `log/tunel_sp.log` (gira junto com os outros). Cair, ou nunca conectar, não mexe no túnel da Alemanha.
- `supervisor.sh --parar` derruba os dois. Cada ssh só morre pelo seu pidfile, conferindo o apelido no comando dele (o de um nunca casa com o do outro).
- `supervisor.sh --mostrar-ssh` mostra os dois comandos (o de São Paulo na 2ª linha).
- A linha que São Paulo tem no `authorized_keys` (a ponte de lá grava com o que o DaVinci manda):
  ```
  restrict,port-forwarding,permitlisten="0.0.0.0:<15900+id>" <chave pública colada>
  ```
- Um celular com `sp_host` precisa dos scripts novos: os antigos recusam o `celular.conf` ("chave desconhecida"). O preparo sempre manda os dois juntos.

**Controle.** ASCII, uma linha de cada lado, e a conexão fecha.

| Pedido | Respostas | Demora máxima |
|---|---|---|
| `status` | `ok ligado`, `ok desligado` | ~1 s (até 2 s) |
| `start` | `ok ligado`, `erro nao_ligou`, `erro ocupado` | ~21 s |
| `stop` | `ok desligado`, `erro nao_desligou`, `erro ocupado` | ~9 s |

A api espera 3, 25 e 10 s (`apps/api/app/celulares/controle.py`). `erro ocupado` = outro `start`/`stop` do mesmo celular em andamento há mais de 4 s.

Qualquer pedido também pode receber:
- `erro exposto`: a tela escutava fora do celular, e o controle já mandou parar;
- `erro comando_invalido`, `erro tempo`, `erro config`, `erro sem_chave`.

Regras para o DaVinci:
- **Verde = o controle responde `ok …`** ao `status`.
  - Não sondar a porta da tela para saber se está online. Com a tela parada nada escuta lá.
  - Com a tela ligada, cada sonda conta como cliente e acende a tela.
- Mandar `start` antes de abrir a tela e `stop` ao encerrar. Os dois podem ser repetidos sem problema.
- `start` com a tela já ligada responde `ok ligado` sem fazer nada.
- **Senha da tela:** 8 letras ou números. O VNC só usa os 8 primeiros caracteres.
- **A chave de acesso** só precisa existir no celular. O DaVinci não usa.

## Testes

No Mac, sem celular e sem servidor:

```
infra/celulares-prontidao/celular/testes/testar_celular.sh            # controle, supervisor, ajudante
infra/celulares-prontidao/celular/testes/testar_celular.sh --com-sshd  # + túnel com um sshd descartável
infra/celulares-prontidao/celular/testes/simular_preparo.sh           # o preparo inteiro com um adb falso
```

- `--com-sshd` confere três coisas: a chave fixa, o `permitlisten` e o `ExitOnForwardFailure`. E o túnel de São Paulo: fica de pé com a linha que só libera a tela, traz a tela e recusa outra chave de servidor.
- `simular_preparo.sh` prepara duas vezes, sem e com `--sp-host`, e roda o `supervisor.sh --conferir`/`--mostrar-ssh` com o `celular.conf` e o `known_hosts` que iriam para o celular. Também confere o que o preparo recusa com `--sp-host`.
- O mesmo ensaio passa pela conferência do Hiddify: VPN certa, errada (leva o Termux: para antes do Termux), desligada (liga depois do Enter), pulada com `p` e com o Chrome fora da VPN. O `testar_celular.sh` testa o leitor do `dumpsys connectivity` (várias faixas, uma só, vazia, duas VPNs, outros formatos).
- `APKS_TESTE=<pasta>` confere também os APKs que estiverem na pasta.

## O que só um celular de verdade confirma (Etapa 1)

**09/12/2026 — testado num FOSSiBOT S7, Android 16 (SDK 36), pelo cabo:**
- ligar pelo controle em ~5 s, **sem nenhum pedido de permissão**; senha da tela aceita; imagem em 0,1 s; tecla Início pelo VNC funcionou; desligar em ~3 s;
- a tela só escuta em 127.0.0.1/::1 e, depois do stop, nada fica escutando;
- depois de reiniciar, o controle voltou sozinho em < 1 min (Termux:Boot sem desbloquear), com a tela desligada e o toque (acessibilidade) ativo;
- o droidVNC-NG oficial **não grava log**: a conferência do `defaults.json` passou a ser pela tela de ajustes dele (senha com o tamanho certo e "Iniciar no arranque" desligado);
- logo depois do preparo, o toque (acessibilidade) leva alguns segundos para ficar ativo. Sem ele, o droidVNC-NG tenta abrir uma janela por trás e o Android 14+ bloqueia ("Background activity launch blocked" → `erro nao_ligou`). O teste agora espera o toque ficar ativo;
- a tela de ajustes do droidVNC-NG mostra a interface como "Qualquer" mesmo com `lo` no defaults.json. O controle sempre manda `lo` ao ligar (conferido: só loopback). Não aperte "COMEÇAR" no app do celular;
- a resolução padrão sai em 360×800 (escala 0,5). Se ficar difícil de ler no DaVinci, subir a escala.

**10/12/2026 — celular 1, Hiddify:**
- com o Roteamento por aplicativo desligado, ligar a VPN levou o Termux junto e o celular ficou sem sinal (corrigido à mão: ligado, "Apenas proxy", só o Chrome);
- pelo adb, `dumpsys connectivity` mostra a rede "VPN CONNECTED" com `Uids: <{10168-10168, 20168-20168}>` quando está certo (o Chrome e o sandbox dele) e `Uids: <{0-10244, 10246-20244, 20246-99999}>` quando leva tudo (menos o próprio Hiddify). É isso que o passo 5 do preparo lê;
- o passo 5 inteiro ainda não rodou num celular de verdade (só no ensaio com o adb falso).

Ainda falta com o túnel publicado: verde no DaVinci, demora Alemanha ↔ Brasil, Wi-Fi ↔ 4G, Hiddify ligado junto e a facial de verdade. O resto abaixo era o que faltava antes do teste:

**O Termux ligando a tela sozinho:**
- o Termux liga o droidVNC-NG em segundo plano (`am startservice` + lista de bateria) no Android 14/15, em Samsung e Motorola;
- a permissão fixa de tela (`PROJECT_MEDIA`) pula o pedido "Começar a gravar?", inclusive com a **tela apagada**. Se travar, a pessoa aperta o botão de ligar, ou usamos "manter acesa na tomada".

**O que o preparo grava:**
- a acessibilidade ligada pelo cabo continua ligada. Atenção: `am force-stop` no droidVNC-NG a desliga. O script só faz isso **antes** de ligá-la;
- o droidVNC-NG lê o `defaults.json`. O preparo confere pela tela de ajustes dele e para se não valer (o app oficial não grava log);
- o desligamento do phantom process killer e a tela sem bloqueio continuam depois de desligar as opções do desenvolvedor.

**Leituras que o controle faz no celular:**
- o Termux consegue ler `/proc/net/tcp`. Sem isso:
  - o controle usa a sonda e a marca "ligada desde";
  - o vigia de "escutando fora do celular" fica cego. O preparo confere as portas pelo `ss` do adb.

**O passo do Termux no preparo:**
- o `input text` digita no Termux;
- o `adb reverse` com `/dev/tcp` do bash funciona no Termux;
- o Termux:Boot sobe o supervisor depois do reinício, sem ninguém desbloquear.

**Comandos que mudam por fabricante:**
- o texto de `locksettings verify`;
- o formato de `cmd package query-services`.

**No dia a dia:**
- Android 15: a proteção de tela compartilhada pode esconder o código do ML nas notificações e campos de senha durante a transmissão. A permissão fixa não isenta. O ajuste `disable_screen_share_protections_for_apps_and_notifications` existe, mas o script **não** liga. Decidir depois do teste;
- o Hiddify ligado no Chrome não derruba o túnel;
- o tempo para reconectar na troca Wi-Fi ↔ 4G (~1 min esperado);
- a demora da tela (Alemanha ↔ Brasil);
- o túnel fica estável dias seguidos com a tela apagada (wake lock na tomada);
- com São Paulo: a demora da tela "via São Paulo", e os dois túneis juntos estáveis (inclusive na troca Wi-Fi ↔ 4G).
