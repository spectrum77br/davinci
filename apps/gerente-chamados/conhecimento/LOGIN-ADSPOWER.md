# Entrar nas contas pelo AdsPower

## Como o login funciona

Cada loja tem um **perfil** no AdsPower: um navegador separado que guarda a sessão da loja. Entrar na conta é abrir o perfil certo. **Você nunca digita usuário, senha ou código à mão** (nem com `tela … escrever`). Se a loja pedir login, a sessão caiu: nas plataformas liberadas quem refaz é a ferramenta (`entrar.py --logar`, seção "Login que caiu"); nas outras, e sempre que aparecer código ou CAPTCHA, é uma pessoa.

O computador do OpenBot não é o da IA de Chamado (Marco, 14/12/2026). As ferramentas de tela ficam junto das outras, em `ferramentas/` (`adspower.py`, `tela`, `tela_fase.py`, `tela.mjs`), e guardam `tmp/` e `estado/` na pasta do agente (`DAVINCI_CEREBRO_DIR`). Enquanto a IA de Chamado estiver ligada no outro computador, o mesmo perfil pode estar aberto lá: se o AdsPower recusar a abertura, é `erro` ou `perfil_em_uso`, e a regra é não insistir.

O AdsPower precisa estar aberto no computador. Ele atende em `http://local.adspower.net:50325` (uma chamada por segundo).

## O comando

```
python3 ferramentas/entrar.py --conta "Shopee Vita" --plataforma shopee
```

Sai uma linha de JSON com `situacao`:

| Situação | O que significa | O que fazer |
|---|---|---|
| `entrou` | Perfil aberto e loja logada. Vem o `perfil` para usar no `tela`. | Trabalhar: `ferramentas/tela <perfil> texto 3000`, `foto tmp/p.png`… |
| `login_caiu` | A loja mandou para a página de login. | Plataforma liberada (Temu, Shopee, TikTok Shop e Mercado Livre): rodar de novo com `--logar`, uma vez (seção "Login que caiu"). Nas outras (Amazon e o resto): não tentar. Pular a loja, anotar "login caído" e, no resumo, pedir o login a uma pessoa **uma vez por dia**. |
| `outra_pagina` | O navegador não chegou à loja: ficou na página inicial do AdsPower ou em outro site (a ferramenta já foi duas vezes). Nada foi digitado e a tentativa de login do dia não foi gasta. | Rodar o `entrar.py` de novo **uma vez**. Repetiu: pular a loja e avisar quem cuida da ferramenta, com o `endereco` que veio. Não ir à loja pelo `tela … ir` para contornar. |
| `captcha` | Desafio na tela. | Regra de CAPTCHA do `MANUAL-DO-GERENTE.md` (o que o Eduardo liberou em 07/12/2026). Quebra-cabeça: parar a loja. |
| `perfil_em_uso` | Outra pessoa ou outro robô está com o perfil aberto. | Não mexer. Pular e marcar retorno em 2 horas. Duas rodadas seguidas: avisar uma pessoa, uma vez. |
| `perfil_incerto` | Mais de um perfil serve, ou nenhum. | Não adivinhar. `humano` com os candidatos. |
| `nao_mexer` | Perfil da lista que o Eduardo mandou não abrir. | Não abrir. Os casos dessa loja ficam com pessoa. |
| `fora_da_fase` | O `FASE.txt` está em `ler`: o gerente ainda não abre loja. | Não abrir. Trabalhar pelo DaVinci. |
| `erro` | AdsPower fechado ou outro defeito. | Anotar e seguir com os casos que não precisam de tela. |

No fim: `python3 ferramentas/entrar.py --sair <perfil>`. Ele só fecha perfil que ele mesmo abriu.

## Login que caiu: refazer com os dados da loja (Marco, 15/12/2026)

```
python3 ferramentas/entrar.py --conta "Temu Barbosa" --plataforma temu --logar
```

Quando a situação seria `login_caiu`, o `--logar` busca no DaVinci o usuário e a senha daquela loja (os da tela Lojas), preenche a página de login e conta o que a loja respondeu em `login.resultado`. **A senha nunca aparece para você**: não está na saída, em arquivo nem em print. Não a procure, não a peça e não chame a rota por fora da ferramenta.

- **Liberadas (Marco, 15/12/2026): Temu, Shopee, TikTok Shop e Mercado Livre** ("e as outras contas q pedir ja vai chamar esse ngc pra logar" / "e ml tambem"). Na Amazon e nas outras o DaVinci recusa (`plataforma_fechada`) e vale a regra antiga (pessoa).
- **O login das lojas é e-mail** (Marco, 15/12/2026: "todas lá são e-mail"). A tela Lojas guarda quase sempre só a parte antes do @ ("21max"); o DaVinci completa com `@tuta.com` antes de entregar. Você não completa nada à mão. Se o cadastro tem um e-mail sem o fim do domínio ("sac@marca"), o DaVinci recusa antes de entregar a senha (`cadastro_incompleto`, tentativa NÃO gasta).
- **Uma tentativa por loja por dia.** O DaVinci recusa a segunda (`ja_tentou_hoje`) e registra cada entrega com o seu nome. Desde 15/12/2026 (Marco: "Sim, tira e sobe") a loja não precisa ter chamado aberto: vale também para o login que um gerente de loja pedir pelo Gerentão, com as mesmas travas (plataforma liberada, uma tentativa por loja por dia, parar em código ou quebra-cabeça).
- A ferramenta só digita em página da própria plataforma. Se o login estiver em outro endereço, ela para (`host_fora`) sem gastar a tentativa.

| `login.resultado` | O que aconteceu | O que fazer |
|---|---|---|
| `entrou` | A loja aceitou; a `situacao` já vem `entrou`. | Trabalhar normalmente. |
| `pede_codigo` | A loja pediu código (SMS, e-mail, aplicativo) ou outra verificação (link, QR, escolher um método). | Parar. Deixar o perfil aberto nessa tela. Pedir a uma pessoa, uma vez: "verificação no perfil nº N". Não clicar em reenviar nem em método nenhum. |
| `captcha` | CAPTCHA ou quebra-cabeça no login. | Parar. Deixar o perfil aberto. Pessoa resolve. Não tentar passar. |
| `recusou` | A loja disse que a senha ou o usuário não confere. | Não repetir. Pedir a uma pessoa para conferir a senha na tela Lojas do DaVinci. |
| `sem_campo` | Não há caixa de login em que a ferramenta possa digitar. O `aviso` diz por quê: caixa coberta por outra janela (idioma, cookies, aviso), tela de cadastro ou de troca de senha, mais de uma caixa de senha à vista. | Não tentar à mão. Copiar a saída no resumo; uma pessoa faz o login. A tentativa do dia NÃO foi gasta. |
| `usuario_nao_cabe` | O login do cadastro da loja não é do tipo que a página pede (`usuario_pede`: telefone, email ou email_ou_telefone; `cadastro_tem`: email, telefone ou usuario). Nada foi digitado; com `tentativa_gasta: false` nem a tentativa do dia foi gasta. | Pedir a uma pessoa para conferir o campo de login na tela Lojas do DaVinci e fazer o login. Dizer no resumo o nome da loja e o que a tela pede. |
| `host_fora`, `nao_sei`, `erro` | A página de login está em outro endereço, ou a loja não respondeu. | Não insistir. Copiar a saída inteira no resumo (ela não tem senha) para quem cuida da ferramenta. Em `nao_sei`, olhar a `foto` (se houver). |
| `ja_tentou_hoje`, `recusado_pelo_davinci`, `plataforma_fechada`, `fora_da_fase` | O DaVinci ou a fase não deixou. | Seguir a regra antiga: pular a loja e pedir o login a uma pessoa, uma vez por dia. |

O campo `login.falta` já traz, em uma linha, o que a pessoa precisa fazer. Para só ver o que a página de login mostra, sem digitar e sem gastar a tentativa: `python3 ferramentas/login_loja.py --olhar <perfil>`.

Como a ferramenta digita (desde a correção de 15/12/2026, depois do primeiro teste na Temu Barbosa):

- Só na caixa que está **na frente** (a que recebe o clique). Caixa coberta por outra janela não serve: a Temu tem dois formulários, um por cima do outro, e a senha tinha ido para o de trás.
- **Nunca** em tela de cadastro ou de troca de senha (caixa de "senha nova", ou senha + confirmar senha).
- Se o Enter não enviar em 5 s, clica uma vez no botão do próprio formulário ("Continuar", "Entrar", "Fazer login"). Nunca em "Entrar com o Google" e parecidos.
- Se a loja não entrou, apaga a senha da caixa antes de sair. Não tira foto enquanto houver senha digitada na tela (as bolinhas contam o tamanho).

### A tela de login de TODA plataforma fica guardada (Marco, 15/12/2026)

Em qualquer loja com `login_caiu`, de qualquer plataforma e mesmo sem `--logar`, o `entrar.py` olha a página de login (não digita, não pede senha), devolve em `tela_de_login` e guarda uma linha em `estado/telas-de-login.jsonl`. É assim que se confere se a ferramenta "se acha" em cada plataforma, nas quatro liberadas e nas que ainda não foram. No resumo da rodada, diga quais lojas caíram no login e copie a `tela_de_login` de cada uma (não tem usuário nem senha).

O que as páginas mostravam em 15/12/2026 (olhadas de fora, sem conta; dentro do perfil pode vir diferente, e é isso que o arquivo vai dizer):

| Plataforma | Endereço do login | Como é | Ferramenta |
|---|---|---|---|
| Temu | `br.seller.temu.com/login.html` | Dois formulários iguais, um numa janela por cima do outro. Para quem a Temu não reconhece, abre em **cadastro** (login atrás de "Faça login"). No perfil Barbosa veio só a caixa de senha (conta lembrada). Botão "Continuar". | Liberada. Um passo, caixa da frente. |
| Shopee | `accounts.shopee.com.br/seller/login` | Uma caixa "telefone / nome do usuário / e-mail" + senha, botão "ENTRAR". Pode abrir com janela de idioma por cima (a ferramenta para: `sem_campo`). Depois da senha costuma pedir verificação por link, e-mail ou SMS (`pede_codigo`). | **Liberada** em 15/12. Ainda sem tentativa real. |
| TikTok Shop | `seller-br.tiktok.com/account/login` | Abre pedindo **telefone** + senha; e-mail fica atrás de "Iniciar sessão com o e-mail". Não aceita nome de usuário (isso é "Fazer login com a conta do TikTok", outro caminho). Costuma pedir quebra-cabeça depois. | **Liberada** em 15/12. Troca telefone ↔ e-mail. Desde 15/12 (11:04) o DaVinci manda o login como e-mail completo (`@tuta.com`), então a ferramenta troca para "Iniciar sessão com o e-mail" e digita. Ainda sem tentativa real. |
| Mercado Livre | `www.mercadolivre.com.br/jms/mlb/lgz/login` → `/login/identification` → `/login/challenges` (visto pelo gerente na Forpaper, 15/12/2026) | Três telas: (1) uma caixa "e-mail ou telefone" (nome de usuário não serve; o DaVinci manda o e-mail completo); (2) a escolha do método: Senha, Chave de acesso, Código QR, Reconhecimento facial, Google Authenticator, SMS, WhatsApp, E-mail. A ferramenta clica **só em "Senha"** (a saída traz `escolheu_senha: true`); qualquer outro método é de uma pessoa; (3) a caixa de senha. Depois da senha o ML pode pedir uma segunda verificação: `pede_codigo`, pessoa. | **Liberada** em 15/12. O e-mail passou na Forpaper; a senha ainda não foi digitada em nenhuma conta do ML. Com a conta lembrada o ML pode abrir direto na tela (2): o `olhar` traz `escolhe_senha: true` e o `--logar` segue. Copiar a saída inteira do `--logar` no resumo. |

## Como o perfil é achado

`entrar.py` usa o `adspower.py achar` da IA de Chamado:

- Nome do perfil no formato "Loja - Plataforma" ("Vita - Shopee", "Marquezini - Mercado Livre").
- Prefere os grupos de operação ("Lojas" e "Equipe 1 - …") às cópias da Contabilidade.
- Apelidos: zorvex = zortex; na Shopee, jlas = atlas e kia = fiore; Shopee Marquezini = perfil 160 (Mega - Shopee).
- Confiança baixa (dois perfis empatados): não abre.

Conferido em 14/12/2026 no Mac do Marco, só a busca, sem abrir perfil: Vita Shopee 128, Marquezini ML 70, Inova TikTok 121, KFA Amazon 135, Atv Shopee 136, Fiore ML 208, Barbosa Temu 115. Os números podem ser outros no computador do OpenBot: vale o que o `achar` devolver lá.

## Regras da tela

- **Fase 0**: não abrir perfil (a leitura vem do DaVinci). **Fase 1**: só olhar (`ir`, `texto`, `foto`, `estado`). **Fase 2 em diante**: `clicar`, `escrever`, `anexar`.
- Uma loja por vez. Fechar o perfil antes de abrir o próximo.
- Não usar a tela dos 25 aos 35 minutos de cada hora (robô de anúncios).
- Só mexer em perfil que você abriu. Perfil aberto por outro é de outro.
- Os perfis do AdsPower são as sessões das lojas: nunca apagar perfil, cache ou cookie.
- Perfis que não se abrem: a lista do `MANUAL-DO-GERENTE.md` (em 13/12/2026: 44, 124, 135 e 150). **O 135 (KFA Amazon)** o Marco liberou para chamados em 14/12/2026, e o manual dos gerentes de 18/12/2026 voltou a listar: não abrir até ele ou o Eduardo dizer de novo. A Amazon também pede senha nesse perfil, e senha é de pessoa. Os outros três continuam fechados. O topo do `entrar.py` repete a lista e ainda deixa o 135 passar: vale o manual.
- Login da Temu dura no máximo 24 horas: `login_caiu` nela é rotina, não defeito.
- No TikTok, uma abertura de perfil por loja por dia.

## Onde cada plataforma começa

| Plataforma | Página |
|---|---|
| Mercado Livre | `https://www.mercadolivre.com.br/minhas-consultas` |
| Shopee | `https://seller.shopee.com.br/portal/sale/returnrefundcancel` |
| TikTok | `https://seller-br.tiktok.com/` (devoluções pelo menu) |
| Amazon | `https://sellercentral.amazon.com.br/safet-claims` |
| Temu | `https://br.seller.temu.com/return-refund-list.html` |

Para ir direto a um caso, passe `--url` com o endereço do chamado (`chamado_url` do caso).

## O que ainda não foi testado

`entrar.py` foi testado sem rede (a leitura do endereço final e os avisos). **Não foi rodado contra um perfil de verdade**: o primeiro uso é com uma pessoa olhando.
