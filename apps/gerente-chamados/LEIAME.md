# Gerente de chamados (OpenBot)

O cérebro do agente que vai cuidar dos chamados nas lojas dentro do OpenBot, no lugar da IA de Chamado (`apps/ia-de-chamado`). Escrito em 14/12/2026 para revisão do Marco. **Nada aqui está ligado**: são arquivos.

O levantamento que deu origem a isto (fluxo de hoje, números do banco, loops, casos ganhos) está em `chamados-levantamento-1412.md`, na pasta de notas da sessão.

## O que tem aqui

| Arquivo | Vai para onde no OpenBot |
|---|---|
| `DESCRICAO.txt` | Campos Nome, Título, Modelo e Descrição do agente novo. |
| `AGENTS.md` | Instruções do agente (o `AGENTS.md` da pasta dele). |
| `conhecimento/*.md` | `~/OpenBot/Shared/davinci/chamados/` |
| `ferramentas/ficha_caso.py` | `~/OpenBot/Shared/davinci/chamados/ferramentas/` (ficha anti-loop, só leitura) |
| `ferramentas/entrar.py` | idem (entrada na conta pelo AdsPower) |
| `ferramentas/teste_ferramentas.py` | teste sem rede: `python3 ferramentas/teste_ferramentas.py` |

Reaproveitado da IA de Chamado, sem copiar para cá:

- `apps/ia-de-chamado/ferramentas/` (`davinci_chamados.py`, `adspower.py`, `tela`, `tela.mjs`, `shopee_evidencia.mjs`): vão para a mesma pasta `ferramentas/` do OpenBot.
- `apps/ia-de-chamado/CLAUDE.md`: os caminhos de tela de cada loja. Copiar como `~/OpenBot/Shared/davinci/chamados/TELAS-DAS-LOJAS.md` (os playbooks apontam para ele). Usar a cópia que roda no Mac da Makisa: ela está na frente do repositório (tem o comando `agendar`, que aqui não existe).

## O que muda em relação à IA de Chamado

1. **Memória do caso.** Antes de escrever, a ficha conta o que já foi pedido, quantos protocolos existem, se há prazo correndo e se houve decisão final. Hoje cada rodada decide do zero.
2. **Critério de parada.** Escada com fim por plataforma; perdeu o último degrau, fecha como perdido.
3. **Autonomia dentro do playbook.** A regra de hoje é "sem regra ou instrução, humano" (694 das 2.431 análises viraram "precisa de humano"). O gerente resolve o que o playbook cobre e pede pessoa só no que a lista do manual diz.
4. **Frete do ML por anúncio**, com teto por conta, no lugar de um chamado por venda.
5. **Retorno com data** no lugar de reanálise a cada rodada.

## Para pôr no ar (cada passo é decisão do Marco)

1. **Criar o agente** no OpenBot com o `DESCRICAO.txt` e o `AGENTS.md`, e copiar `conhecimento/` e `ferramentas/` para a pasta compartilhada do servidor.
2. **Instalar as ferramentas no computador do OpenBot**: Python 3, Node com `puppeteer-core` (o `tela.mjs` procura em `~/DaVinci/executor-leitura-chamado/node_modules` ou em `PUPPETEER_DIR`) e o AdsPower aberto. Variáveis: `CHAMADOS_FERRAMENTAS` (onde estão `ferramentas/adspower.py` e `tela`) e `DAVINCI_CEREBRO_DIR` (onde ficam `estado/` e `tmp/`).
3. **Dar uma senha de cérebro ao gerente** no DaVinci: uma linha nova em `chamados_cerebros` (nome "Gerente de Chamados", `ligada = false`, `exclusivo = false`). É escrita no banco de produção. Com `ligada = false` ele **lê** (`caso`, `exemplos`, `manual`) e **não decide** (a rota de decisão responde 409): é a fase 0 garantida pelo sistema, não só pelo texto.
4. **Fase 0** por alguns dias: ele relata o que faria em cada caso aberto; comparar com o que a IA de Chamado fez.
5. **Troca de guarda** (fase 1 em diante): desligar a IA de Chamado (`ligada = false` nela, parar o agendamento `com.davinci.ia-de-chamado` no Mac da Makisa) e ligar o gerente. Os dois ligados ao mesmo tempo recebem os **mesmos** casos e decidem em dobro: nunca os dois.
6. **Cadastrar as tarefas da área Chamados** na tela Gerente › Tarefas (hoje não há nenhuma) e ensinar o `gerente_robo.py` a conferi-las (hoje ele responde "ainda não sabe conferir esta tarefa").

## Decisões em aberto

- Os números do manual (2 pedidos iguais, 1 recurso depois da decisão final, 3 consultas de frete por conta por dia, aceitar parcial a partir de 70%, não abrir abaixo de R$ 15,00) são proposta.
- O robô "Chamado de frete do ML" continua criando um chamado por venda (modo silencioso). O playbook manda agrupar por anúncio: enquanto o robô não mudar, o gerente recebe a fila antiga.
- O "Lembrete automático" de 2 em 2 dias reacorda casos com prazo correndo. O gerente responde com `esperar`, mas o certo é o lembrete respeitar a data do retorno.
- Perfil 135 (KFA Amazon) está na lista "não mexer" dos gerentes e tem chamado aberto (288967).
- Os 5 casos abertos em PARE (299959, 300121, 303842, 309043, 311007): fechar como perdidos ou dar um último passo com pessoa.

## Não conferido

- `MANUAL-DO-GERENTE.md` e `MANUAL-DO-CHEFE.md` do servidor do OpenBot (o aplicativo não os mostra daqui). Os pontos que este manual pega de lá (CAPTCHA, perfis "não mexer", horário da tela) vieram das Instruções do Gerentão.
- `entrar.py` contra um perfil de verdade.
- Se o servidor do OpenBot e a IA de Chamado estão no mesmo computador (usuários diferentes: `ghusfring` e o da Makisa). Se forem dois, o mesmo perfil do AdsPower aberto nos dois derruba o login.
