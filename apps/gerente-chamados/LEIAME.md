# Gerente de chamados (OpenBot)

O cérebro do agente que vai cuidar dos chamados nas lojas dentro do OpenBot, no lugar da IA de Chamado (`apps/ia-de-chamado`). Escrito em 14/12/2026 para revisão do Marco.

**Situação em 14/12/2026 (15:35):** o agente existe no OpenBot ("chamados · todas as lojas", Fable 5.2, pasta `agent-79d96bb4-4057-401b-98ab-4daadb82d306` no servidor), com o manual em `~/OpenBot/Shared/davinci/chamados/` e leitura dos casos liberada (linha "Gerente de Chamados" em `chamados_cerebros`, **desligada**: lê e não decide). Fase: ler tudo e dizer o que responderia. A IA de Chamado continua ligada e é ela que responde. Nada é enviado às lojas.

O levantamento que deu origem a isto (fluxo de hoje, números do banco, loops, casos ganhos) está em `chamados-levantamento-1412.md`, na pasta de notas da sessão.

**Primeira leitura (14/12/2026, 15:50, uns 15 minutos de trabalho do agente):** ele leu os 42 abertos que a IA de Chamado já tinha analisado (o banco tinha 44 abertos: 1 sem análise e 1 criado às 15:36, analisado depois), rodou a ficha em todos e escreveu `o-que-eu-responderia-2026-12-14.md` na pasta dele no servidor (31 KB): 8 blocos completos (os 5 presos e 3 de maior valor) e uma tabela com o resto. Disse que faria diferente da IA de Chamado em 13. Conferido contra o banco: 18 trechos do arquivo (valores, protocolos, datas, frases da plataforma) existem nas conversas dos casos; os totais batem (423 casos com análise e 42 abertos na hora da leitura; 424 e 43 logo depois); nenhuma análise, decisão ou mensagem foi gravada pela senha dele. Não conferido: os 8 blocos inteiros e a tabela, linha a linha (li 4 blocos).

**Defeito achado por ele e corrigido:** a ficha lia "não há decisão final" (309043) e "ainda não consigo abrir um recurso" (311007) como decisão final e dava PARE pelo motivo errado. Corrigido em `ficha_caso.py` (`_decisao_final`), com dois casos novos no teste (9 no total). Com a correção instalada no servidor (assinaturas conferidas, teste "ok: 9 casos"), o 309043 passou de PARE para MUDE e o 311007 para LIVRE (a ficha não vê o prazo "até 3 dias úteis", que está só na tela; o gerente manteve "esperar até 17/12"). Contagem final dos 42: 3 PARE (299959, 300121, 303842), 12 MUDE, 13 ESPERE, 14 LIVRE.

**Ferramentas de tela refeitas para o computador do OpenBot (14/12/2026, noite):** o Marco confirmou que a IA de Chamado roda em outro computador e que a ideia é substituí-la ("o agente vai trabalhar o dia inteiro cuidando desses chamados, fazendo tudo, pensando nas decisões"). O `adspower.py` e o `tela.mjs` da IA de Chamado já aceitavam outra pasta por variável (`DAVINCI_CEREBRO_DIR`, `PUPPETEER_DIR`, `ADSPOWER_API_BASE`) e vão sem mudança. O que é novo: `ferramentas/tela` + `tela_fase.py` (porteiro: com o `FASE.txt` em `olhar` o gerente abre a loja e lê, e o porteiro recusa escrever, anexar, tecla, ponto, js e clique em botão de ação), o `FASE.txt`, o `entrar.py` achando as ferramentas na própria pasta, e o `montar_pacote.sh`, que monta o zip do servidor. O `davinci_chamados.py` e o `shopee_evidencia.mjs` (decidir, guardar print, enviar prova) ficam de fora até a troca de guarda. Teste: "ok: 9 casos da ficha anti-loop, 8 da entrada nas contas e 9 do porteiro da tela".

## O que tem aqui

| Arquivo | Vai para onde no OpenBot |
|---|---|
| `DESCRICAO.txt` | Campos Nome, Título, Modelo e Descrição do agente novo. |
| `AGENTS.md` | Instruções do agente (o `AGENTS.md` da pasta dele). |
| `conhecimento/*.md` | `~/OpenBot/Shared/davinci/chamados/` |
| `ferramentas/ficha_caso.py` | `~/OpenBot/Shared/davinci/chamados/ferramentas/` (ficha anti-loop, só leitura) |
| `ferramentas/entrar.py` | idem (entrada na conta pelo AdsPower) |
| `ferramentas/ler_casos.py` | idem (leitura dos casos no DaVinci: `recentes`, `caso`, `manual` e, desde 15/12, `parecidos`, o que já fechou com valor em caso igual; não tem comando que decida ou envie) |
| `ferramentas/criar_senha.py` | idem (sorteia a senha no próprio servidor e mostra só a digital sha256) |
| `ferramentas/abrir.py` | abertura de chamado novo: `fila` e `provas` leem as filas do DaVinci (ML pelo Fale conosco; Shopee/TikTok só reembolso); `pegar`, `print` e `resultado` só com `FASE.txt = agir`. Desde 15/12: `achados` (só lê: prejuízo do Reembolso sem chamado, abertura parada, ocorrência dos robôs vigias) e `novo` (cria o chamado; só em `agir` e só com a guarda; `--ensaio` em qualquer fase) |
| `ferramentas/trabalho.py` | o trabalho da rodada no DaVinci, igual ao `davinci_chamados.py` da IA de Chamado: `pendentes`, `caso`, `exemplos`, `pagamento` e `prova-shopee` leem; `decidir` e `prova-shopee --enviar` só com `FASE.txt = agir` |
| `ferramentas/pronto.py` | conferência que só lê: separa ferramenta (tem de estar ok) de chave (ordem do Marco). "Pronto para ativar" = só faltam as chaves |
| `ativar.sql`, `voltar.sql`, `conferir.sql`, `ATIVAR.md` | a troca de guarda no banco, a volta atrás, a conferência e o roteiro do dia. Não vão no pacote do agente |
| `TELAS-CABECALHO.md` | cabeçalho do `TELAS-DAS-LOJAS.md` que o `montar_pacote.sh` monta com o manual da IA de Chamado |
| `ferramentas/evidencia.py` | porteiro do `shopee_evidencia.mjs` (Upload Evidence da Shopee): `conferir` e `fotos` olham; `enviar` só com `FASE.txt = agir` |
| `ferramentas/teste_ferramentas.py` | teste sem rede: `python3 ferramentas/teste_ferramentas.py` |

Reaproveitado da IA de Chamado, sem copiar para cá:

- `apps/ia-de-chamado/ferramentas/` (`adspower.py`, `tela.mjs`, `shopee_evidencia.mjs`): vão para a mesma pasta `ferramentas/` do OpenBot. O `davinci_chamados.py` não vai: o gerente tem o `trabalho.py` e o `abrir.py`.
- `apps/ia-de-chamado/CLAUDE.md`: os caminhos de tela de cada loja. O `montar_pacote.sh` monta o `TELAS-DAS-LOJAS.md` com ele (da seção "As quatro ações" em diante) e o `TELAS-CABECALHO.md`. A cópia que roda no Mac da Makisa está na frente do repositório (tem o comando `agendar`, que aqui não existe).

## O que muda em relação à IA de Chamado

1. **Memória do caso.** Antes de escrever, a ficha conta o que já foi pedido, quantos protocolos existem, se há prazo correndo e se houve decisão final. Hoje cada rodada decide do zero.
2. **Critério de parada.** Escada com fim por plataforma; perdeu o último degrau, fecha como perdido.
3. **Autonomia dentro do playbook.** A regra de hoje é "sem regra ou instrução, humano" (694 das 2.431 análises viraram "precisa de humano"). O gerente resolve o que o playbook cobre e pede pessoa só no que a lista do manual diz.
4. **Frete do ML por anúncio**, com teto por conta, no lugar de um chamado por venda.
5. **Retorno com data** no lugar de reanálise a cada rodada.

## Para pôr no ar (cada passo é decisão do Marco)

Feitos em 14/12/2026, com o OK do Marco: 1 (agente criado, manual e ferramentas no servidor, 16 arquivos conferidos por sha256) e 3 (linha `e0f3c298-1e90-4e27-ae35-32cfb78724c5`, `ligada = false`, `exclusivo = false`, `abre_ml = false`; a senha foi sorteada no servidor e fica no `.env` da pasta do agente, só a digital veio para o cadastro). O 4 começou: a primeira leitura saiu em 14/12 (acima). O 2 falta: no servidor do OpenBot não existem `davinci_chamados.py`, `adspower.py`, `tela` nem o Node com `puppeteer-core`; só fazem falta quando ele for olhar a tela das lojas (fase 1).

Para desfazer a leitura: `update davinci.chamados_cerebros set revoked_at = now() where id = 'e0f3c298-1e90-4e27-ae35-32cfb78724c5';`

1. **Criar o agente** no OpenBot com o `DESCRICAO.txt` e o `AGENTS.md`, e copiar `conhecimento/` e `ferramentas/` para a pasta compartilhada do servidor.
2. **Instalar as ferramentas no computador do OpenBot**: Python 3, Node com `puppeteer-core` (o `tela.mjs` procura em `~/DaVinci/executor-leitura-chamado/node_modules` ou em `PUPPETEER_DIR`) e o AdsPower aberto. Variáveis: `CHAMADOS_FERRAMENTAS` (onde estão `ferramentas/adspower.py` e `tela`) e `DAVINCI_CEREBRO_DIR` (onde ficam `estado/` e `tmp/`).
3. **Dar uma senha de cérebro ao gerente** no DaVinci: uma linha nova em `chamados_cerebros` (nome "Gerente de Chamados", `ligada = false`, `exclusivo = false`). É escrita no banco de produção. Com `ligada = false` ele **lê** (`caso`, `exemplos`, `manual`) e **não decide** (a rota de decisão responde 409 e a fila de trabalho vem vazia). Atenção: o sistema não trava tudo. Uma senha cadastrada, mesmo desligada, ainda é aceita em `anexo` (guardar print), em `abrir-loja` (pegar tarefa de abertura) e no `cerebro` (ligar o próprio `abre_ml`). O `ler_casos.py` não tem esses comandos e as Instruções proíbem; trava de sistema para isso seria uma mudança na API (não feita).
4. **Fase 0** por alguns dias: ele relata o que faria em cada caso aberto; comparar com o que a IA de Chamado fez.
5. **Troca de guarda** (fase 1 em diante): desligar a IA de Chamado (`ligada = false` nela, parar o agendamento `com.davinci.ia-de-chamado` no Mac da Makisa) e ligar o gerente. Os dois ligados ao mesmo tempo recebem os **mesmos** casos e decidem em dobro: nunca os dois.
6. **Cadastrar as tarefas da área Chamados** na tela Gerente › Tarefas (hoje não há nenhuma) e ensinar o `gerente_robo.py` a conferi-las (hoje ele responde "ainda não sabe conferir esta tarefa").

## Abrir chamado do zero (preparado em 15/12/2026, Marco: "Prepara")

O que existe: as filas de abertura do DaVinci (`/agent/abrir-ml/*` e `/agent/abrir-loja/*`), o `abrir.py` do gerente e o passo a passo de tela (`conhecimento/ABRIR-CHAMADOS.md`). Provado só contra um DaVinci de mentira neste Mac (fila, provas, pegar, print, resultado, trava de fase). **Nunca abriu um chamado de verdade.**

O que falta, tudo ordem do Marco ou do Eduardo:

1. `FASE.txt = agir` na pasta compartilhada (libera o `tela` e o `abrir.py`).
2. Para a fila do ML: `abre_ml = true` na linha do gerente em `chamados_cerebros` (hoje `false`). A fila da Shopee/TikTok aceita qualquer cérebro cadastrado.
3. A IA de Chamado fora das aberturas: `ABRIR_ML` e `ABRIR_LOJA` desligados no `.env` dela (Mac da Makisa) ou ela desligada de vez. As duas pegando ao mesmo tempo não duplicam (a tarefa pega some da fila por 30 minutos), mas disputam.
4. Uma abertura assistida por plataforma (ML, Shopee, TikTok) com alguém olhando a tela, antes de soltar.

Desde a noite de 15/12 o gerente **cria** a linha do chamado (seção seguinte); até ali, problema novo visto na tela ele só relatava. Amazon, Temu e Melhor Envio não têm fila: a abertura chega como recado da equipe no caso (informação; ordem só do Marco e do Eduardo, 15/12/2026). Decidir e responder chamado que já existe: seção abaixo.

## Procurar problema e criar o chamado (15/12/2026)

Marco: "tem q ver a qstao dele procurar problemas no davinci pra abrir os chamados por ele mesmo se estiver algo deslocado se os robos n estiverem fazendo certo ou se pedirem direto no chat tambem a tendencia e q esses robos ali saiam do davinci e as coisas sejam realmente controladas pelo openbot".

O que existe (`apps/api/app/routers/chamados_gerente.py`, testes em `apps/api/tests/test_chamados_gerente_achados.py`):

- `POST /api/chamados/agent/achados`, só leitura, qualquer cérebro cadastrado: linha do painel Reembolso com prejuízo, não conferida, de pedido sem chamado nenhum; abertura de chamado parada há mais de 24 h sem protocolo; ocorrência aberta da Ouvidoria nos robôs de chamados, margem e logística; avaliação de 1 a 3 estrelas com texto, dos últimos 30 dias, de pedido sem chamado de `vendas` (Marco, 15/12, 13h: "outro chamado q ele pode abrir e esse exemplo de avaliacao q n foi culpa nossa e sim de 1 perfume q nem vendemos"; em produção: 59 da Shopee e 6 do ML em 30 dias, 36 com texto). Não traz o nome do comprador nem dados de pagamento.
- `POST /api/chamados/agent/novo`: cria a linha e a abertura. Só o cérebro com a guarda (`exclusivo`) **e** ligado; hoje responde 403 ao gerente, então nada muda antes da troca. Mercado Livre nasce `pendente` (cai na fila `abrir-ml`, a mesma do robô do frete); as outras plataformas nascem `registrada`, fora de qualquer fila, e o gerente abre na tela e devolve o protocolo pela decisão. Freios: pedido que o DaVinci não conhece (404), chamado do mesmo pedido e origem aberto ou criado nos últimos 30 dias (409), 6 por hora (429).
- No gerente: `abrir.py achados` (qualquer fase), `abrir.py visto` (anota a conclusão de um achado, só na pasta dele), `abrir.py novo` (só `agir`; `--ensaio` em qualquer fase), `pronto.py` avisa se o DaVinci ainda não publicou a busca. Regras de quando criar: `conhecimento/ABRIR-CHAMADOS.md`.

O que isso **não** faz: não desliga nenhum robô do DaVinci. O robô do frete do ML, o de logística e a tela de Devolução continuam criando os chamados deles; o gerente pega o que eles deixam para trás. Tirar um robô do DaVinci é outra decisão, um por vez, depois de o gerente provar que cobre o que ele cobria.

Medido em produção em 15/12 às 12h40 (só leitura, com as mesmas condições da rota, 45 dias): 43 linhas de frete do ML sem chamado nenhum (R$ 772,32), das quais 39 têm mais de 30 dias (são de antes de o robô do frete existir, 17/11) e 3 têm entre 2 e 30 dias; 5 chamados com a abertura parada e sem protocolo (devolução Amazon 2, devolução ML 2, logística TikTok 1); 3 ocorrências abertas dos robôs vigias. As 9 linhas de Extraviado dos últimos 60 dias (R$ 2.392,50) **têm** chamado, todos já fechados (3 ganhos, 3 perdidos, 3 encerrados); o número do chamado só não foi escrito na linha do Reembolso. Ou seja: hoje os robôs deixam pouco para trás, e a busca é a rede de segurança para quando um deles parar.

Nunca provado de verdade: nenhum chamado foi criado por esta rota em produção, e o caminho de tela da contestação de avaliação ("Reportar Comentário" e o atendimento da Shopee) veio de um caso tratado por outro agente, não foi percorrido pelo gerente. Provado só nos testes da API e contra um DaVinci de mentira neste Mac.

## O que é da IA antiga não é exemplo (15/12/2026)

Marco: "essa parte de o que ela decidiu é pro antigo que não queremos replicar, então ele não pode considerar isso"; "as 13 regras ali tá ok de deixar"; os feedbacks "começa a partir de agora de novo quando a nova entrar".

Medido em produção em 15/12 às 13h15 (só leitura):

- IA de Chamado em 7 dias: 329 decisões para 56 chamados; 225 (68%) dizem "sem novidade / segue / continua"; 70 foram "pelo lembrete"; 40 pediram pessoa.
- Chamados abertos: 42 já analisados, 681 análises somadas, média de 16 por chamado, o maior com 87; 22 têm 10 ou mais.
- Lembrete automático do DaVinci (`lembrar_recursos`, a cada 2 dias em caso que espera; `lembrar_temu`, todo dia): 79 em 7 dias, em 39 chamados.
- ✓/✗ da equipe: 565 ✓ e 35 ✗ ao todo; em 30 dias, 442 ✓ e 13 ✗, com 339 dos ✓ (77%) em decisão de espera.
- As 13 regras do manual: nenhuma manda repetir; a 12 tem fim escrito (2ª disputa perdida, fechar).

O motor do loop de hoje é o lembrete somado ao ✓ em "sem novidade", não as regras. O que mudou no gerente:

- `ler_casos.py manual` entrega as regras inteiras e, do ✓/✗, só o ✗ dado em decisão assinada por ele (`correcoes`). O histórico da IA antiga fica de fora (`--antigo` mostra as correções dela, como registro). Lidas as 35 correções antigas: as que são fato sobre plataforma já estavam nas regras ou nos playbooks, menos duas, que entraram agora (erro `devolucao_sem_claim` no ML; resposta dos Correios ao PI no Gmail do perfil 70); as que falam da mecânica dela (comando `agendar`, a fila dela) não se aplicam; duas pedem o que ele não faz (passar de quebra-cabeça por conta própria, escrever ao comprador).
- Em `recentes`, `caso` e `trabalho.py pendentes`, a análise que não é dele sai com `vale_como: registro da IA antiga`.
- A instrução de autor `sistema` sai com `vale_como: lembrete automático`, e o manual manda responder com `esperar` em uma linha, sem tela, enquanto a data marcada não chega.

Em aberto (decisão do Marco, mexe no servidor): o lembrete do DaVinci não sabe a data que o gerente marcou. Hoje cada `esperar` zera o relógio de 2 dias, então um caso que espera 14 dias ainda recebe uns 6 lembretes. Proposta: a decisão `esperar` leva a data (e a hora), e o lembrete só sai nela. Isso também cobre o `agendar` que a IA antiga tem e o gerente não: sem ele, a regra 7 da equipe ("agende para segunda depois das 8h e peça a 2ª disputa ao atendente") depende do lembrete de 2 dias, e três correções de 03/12 foram por caso parado assim.

Não provado: nada disto rodou com o gerente ligado.

## O que falta para igualar a IA de Chamado (15/12/2026)

Marco, 15/12/2026: "veja oq falta pra estar 100% igual ao robo de chamado de hj tirando q o agente claro TEM Q SER mais inteligente resolver os casos corretamente ser autonomo". Comparado comando a comando com `apps/ia-de-chamado/ferramentas/davinci_chamados.py`:

| O que a IA de Chamado faz | No gerente |
|---|---|
| `precheck` e `pendentes` (fila da rodada) | `trabalho.py precheck` (uma linha: o que espera e o que falta para agir) e `trabalho.py pendentes`, com a ficha anti-loop em cada caso. A fila vem vazia enquanto `ligada = false`. |
| `decidir` (esperar, responder, resolver, humano) | `trabalho.py decidir`, travado até `FASE.txt = agir`; e o DaVinci recusa (`ia_desligada`) enquanto `ligada = false`. Com `--ensaio` passa por todas as travas e para antes do DaVinci (treino, qualquer fase). |
| `caso`, `manual`, `exemplos`, `pagamento`, `prova-shopee` | `trabalho.py` e `ler_casos.py`, leitura liberada; `prova-shopee --enviar` só em `agir`. |
| `anexos`, `guardar-print` | `abrir.py provas` e `trabalho.py guardar-print` (print da abertura: `abrir.py print`). |
| `abrir-ml`, `abrir-loja` | `abrir.py` (`pegar`, `print`, `resultado` só em `agir`; ML precisa de `abre_ml = true`). |
| `shopee_evidencia.mjs` (Upload Evidence) | `evidencia.py` (`enviar` só em `agir`). |
| Tela das lojas (`tela`, `adspower.py`) | igual, atrás do `tela_fase.py`; e o gerente tem o login pelo DaVinci (`entrar.py --logar`), que ela não tem. |
| Roda a cada 10 minutos, acordando o modelo só quando há trabalho | rodada a cada 2 horas, das 8h às 22h. **Falta**: resposta de atendente online na Shopee pede menos de 1 minuto; prova da Shopee tem prazo de cerca de 1 dia. |
| Pasta "fotos e videos subir chamado" (prova que uma pessoa deixa no Mac da Makisa) | A mesma pasta, dentro da pasta do agente no OpenBot (o `tela` cria). A pessoa entrega o arquivo pelo chat do agente. Vídeo do link do MEGA depende do MEGAcmd naquele computador (`pronto.py` avisa). Regras: `conhecimento/PROVAS.md`. |
| Manual das telas de cada loja (o `CLAUDE.md` dela) | Vai no pacote como `TELAS-DAS-LOJAS.md`, com um cabeçalho que troca os comandos dela pelos do gerente. |
| Aba Chamados › IA de Chamado (liga/desliga, decisões, ✓/✗) e coluna "Última ação" | Seguem quem tem a guarda desde 15/12/2026 (`291e30041`): na troca passam para o gerente sem mexer na tela. |
| Aviso no Threema quando para em captcha ou login | **Falta** conferir: o aviso sai do DaVinci pelo campo `parado` da decisão, que o `trabalho.py decidir` manda igual; nunca foi disparado pelo gerente. |
| `agendar` (existe só na cópia do Mac da Makisa, na frente do repositório) | **Falta**: não está no repositório, não foi portado. |
| `registrar` (cria a linha do chamado) | **Fica de fora**: a rota só aceita o token antigo. |

O que o gerente tem a mais: a ficha anti-loop dentro da decisão (não repete texto, não insiste depois de decisão final, não deixa `esperar` sem data), os playbooks por plataforma com o que já ganhou e perdeu, os parecidos, a proposta gravada antes de agir e o login das lojas pelo DaVinci.

Tudo acima foi provado contra um DaVinci de mentira neste Mac. **Nenhuma decisão foi gravada e nenhuma mensagem saiu de verdade.**

**A troca de guarda está em `ATIVAR.md`**: cinco chaves (quatro no cadastro dos cérebros, pelo `ativar.sql`, e o `FASE.txt`), a conferência antes (`ferramentas/pronto.py`, `conferir.sql`), a volta atrás (`voltar.sql`) e o que ainda não foi provado de verdade. Tudo ordem do Marco ou do Eduardo; nada foi executado.

## Decisões em aberto

- Os números do manual (2 pedidos iguais, 1 recurso depois da decisão final, 3 consultas de frete por conta por dia, aceitar parcial a partir de 70%, não abrir abaixo de R$ 15,00): Marco, 14/12, "se o limite fizer sentido no contexto aplique". Viraram padrão que o gerente pode passar dizendo qual e por quê.
- Frete do ML por anúncio: Marco, 14/12, "ok".
- O robô "Chamado de frete do ML" criava um chamado por venda. Desde 18/12/2026, 22:40, confere a cobrança antes e junta as vendas da mesma causa (registro de 18/12).
- O "Lembrete automático" de 2 em 2 dias reacorda casos com prazo correndo. O gerente responde com `esperar`, mas o certo é o lembrete respeitar a data do retorno.
- Perfil 135 (KFA Amazon): Marco, 14/12, "pode mexer também" (saiu da lista do `entrar.py`). Em 18/12 o manual dos gerentes voltou a listar: ver o registro de 18/12.
- Os 5 casos abertos em PARE (299959, 300121, 303842, 309043, 311007): Marco, 14/12, ficam com a IA de Chamado; o gerente só mostra o que falaria e como resolveria.
- Desligar a IA de Chamado e permitir envio às lojas: Marco, 14/12, "vem pra depois".
- Área Chamados da tela Gerente: Marco, 14/12, a disposição deve ser outra (não são tarefas; é o gerente trabalhando nos chamados), no mesmo padrão visual. Feito em 14/12 à noite: sub-aba **Casos** em Pós-venda › Chamados › Gerente (`apps/web/components/GerenteChamadosCasos.vue`), na frente de Tarefas e Resumo, com o que o gerente responderia em cada chamado. O gerente grava com `ferramentas/propor.py` (rota `POST /api/chamados/agent/proposta`, tabela `chamado_propostas`, migration `0651_chamado_propostas`); a tela lê `GET /api/chamados/ia/propostas`, só do administrador. A proposta não é mensagem nem decisão. **Só vale em produção depois do deploy e do `alembic upgrade head`** (e do `app.historico.instalar`, por ser tabela nova), que esperam o OK do Marco.
- Modelo: Marco, 14/12, Fable 5.2.

## Não conferido

- O arquivo da primeira leitura fica só no servidor do OpenBot (pasta do agente); não há cópia no repositório nem no DaVinci. Quem quiser ler abre o agente no OpenBot.
- O `recentes` não traz chamado que a IA de Chamado ainda não analisou. Quando ela for desligada, o gerente precisa de outra entrada (a fila `analisar`, que só responde com a linha ligada).

- `MANUAL-DO-GERENTE.md` e `MANUAL-DO-CHEFE.md` do servidor do OpenBot (o aplicativo não os mostra daqui). Os pontos que este manual pega de lá (CAPTCHA, perfis "não mexer", horário da tela) vieram das Instruções do Gerentão.
- `entrar.py` contra um perfil de verdade (e ele depende de `adspower.py` e `tela`, que não estão no servidor do OpenBot).
- Se o servidor do OpenBot e a IA de Chamado estão no mesmo computador (usuários diferentes: `ghusfring` e o da Makisa). No servidor do OpenBot o AdsPower responde (`{"code":0,"msg":"success"}`, dito pelo agente). Se forem dois computadores, o mesmo perfil do AdsPower aberto nos dois derruba o login.

## Login pela ferramenta: duas falhas da Shopee Oliveira (15/12/2026, 13:45)

O que aconteceu no perfil 94 (navegador tipo Firefox), contado pelo agente e conferido no código:

1. `entrar.py` respondeu `entrou` com o navegador parado na página inicial do AdsPower. Ele só conferia se o endereço era de login; qualquer outro endereço valia como loja. Agora `entrou` exige o endereço final no site da plataforma (lista `SITES`) ou no site do `--url` pedido; página do AdsPower nunca vale. Se a primeira ida não chega à loja, a ferramenta espera 4 s e vai mais uma vez; se não chegou, responde `outra_pagina` (nada digitado, tentativa do dia não gasta).
2. `login.mjs` leu um iframe em branco no lugar da página de login e recusou com `host_fora`. No Firefox (BiDi) o puppeteer devolve cada iframe como "página"; o `tela.mjs` já filtrava só as abas de verdade e o `login.mjs` não. Agora ele usa o mesmo filtro (cópia do `abas` do `tela.mjs`).

Provado: 15 casos novos no `teste_ferramentas.py` (endereço da loja, `--url` de outro site, segunda ida) e a sintaxe do `login.mjs`. **Provado em 15/12/2026, 14:47:** o login inteiro no perfil 94 (tipo Firefox) entrou na primeira tentativa, sem código nem quebra-cabeça (`chamado_login_usos`: shopee, 94, oliveira, `entrou`). Para isso o Marco mandou tirar do DaVinci a trava de "loja sem chamado aberto" ("Sim, tira e sobe", commit `91625910a`, no ar às 14:44): a Oliveira não tinha chamado e o pedido vinha do Gerentão.

## Os casos em "Humano": a cobrança da devolução por peça (18/12/2026)

Marco, 18/12: "cheque por que o gerente de chamados ta deixando tantos casos no precisa de humano sera q ele nao consegue resolver por ele mesmo faca ele conseguir oq da e tambem dar o veredito pra ele se ele precisar do q falta tambem".

**O que o banco mostrou (18/12, 18h).** 16 chamados em Análise Humano. **9** são da devolução por peça (M-835, janela nova de Pedidos › Devolução, 17 e 18/12): o chamado nasce com o valor a cobrar, mas a chave `CHAMADOS_COBRANCA_PLATAFORMA_ATIVA` está desligada, então nada sai e o caso não tem fala nenhuma ("registrado à mão"). Nenhuma fila do gerente trazia esses casos. Somam R$ 2.070,00; 5 já tinham passado do prazo da loja (R$ 1.525,50). Os 9 têm o vídeo da abertura no MEGA e nenhum tem foto. Os outros **7** foram para uma pessoa pela regra: quebra-cabeça no TikTok (perfis 129 e 131), senha da Amazon (perfil 135), ML KFA e Jlas2 suspensos, ML Barbosa (perfil 34, 403), Shopee Victor Flex (conferência física). O gerente pede pessoa em 12% das decisões; a IA antiga pedia em 29%.

**Feito.**
- `POST /agent/achados` ganhou o grupo `cobrancas` (`apps/api/app/routers/chamados_gerente.py`): chamado da devolução por peça, vivo, sem protocolo e sem nenhuma fala. Traz o valor e as peças, a ação e o prazo da loja (rastreio da devolução), o vídeo da abertura de cada peça, os anexos e a última decisão. Ordem: o que vence primeiro, depois os sem prazo, e os vencidos por último (do maior valor ao menor). O caso sai do grupo quando a cobrança é gravada com a conversa, ou quando é decidido ou encerrado. Teste: `tests/test_chamados_gerente_achados.py` (6 passam).
- `abrir.py achados`: o resumo conta `cobrancas_sem_envio` e `valor_a_cobrar`. O grupo não sai com `visto`. `teste_ferramentas.py` passa.
- Manual: seção nova "Devolução por peça" no `ABRIR-CHAMADOS.md` (o que é, por que aparece Humano, como achar, ordem, o que fazer por loja, prova, registrar, não criar outro). A linha da Devolução em "Criar chamado" foi corrigida, e o item 6 do `MANUAL-DO-GERENTE-DE-CHAMADOS.md` ganhou a fonte nova.
- No chat do gerente (18/12, 18:33–18:50, pelo validador): a lista dos 9 com prazo e o link do vídeo de cada um, os vereditos do que falta e o pacote `chamados-pacote-2026-12-18b.zip` (sha256 `7385092b…0965a253`), pedindo a troca só dos 4 arquivos que mudaram.

**Vereditos dados ao gerente** (no recado de 18:33): o perfil 135 continua "não mexer" até o Marco dizer outra coisa. Quebra-cabeça: um aviso por dia, sem tentar resolver. O "li e compreendi" da Shopee é a pessoa que marca (não aceitar termos). Foto que a loja exige e não existe vira `humano` uma vez, pedindo a foto da peça.

**Publicado (18/12, 19:26).** O Marco: "pode publicar a lista nova dos chamados no servidor arrumando td q precisar de humano ja pra ele resolver na prox tbm". O servidor foi para o `ff0d547a7` pelo `davinci-deploy`, sem migração nova; a api ficou saudável e os 2 ajudantes `/app/_*.py` foram devolvidos. Conferido lendo o banco pela própria função do grupo: 9 casos, R$ 2.070,00 (6 Shopee, 2 ML, 1 TikTok), 6 vencidos e 3 no prazo, todos com o vídeo da abertura, nenhum decidido. Às 19:27 a coluna Status tinha 15 casos em Humano: os 9 "registrado à mão" e 6 "o robô pediu revisão humana". Recado ao gerente (19:29) para a rodada das 20h: trocar os 4 arquivos do pacote 18b se a conferência bater, cobrar os 9 pela ordem do grupo e registrar cada um. Para os 6, o veredito:
- 307827 (ML barbosa, 403 nas consultas do perfil 34): tentar uma vez; se der 403 de novo, fica humano.
- 314149 (Shopee victor mei, Flex): o DaVinci não tem a volta do A18 lançada; continua com a expedição.
- 310252 (TikTok Barbosa): quebra-cabeça, sem tentar resolver.
- 293734 e 299483 (ML KFA 2 e Jlas 2): só o representante legal; o prazo dos R$ 1.299,00 do 293734 é 28/12.
- 288967 (Amazon KFA): perfil 135, não mexer.

Esses vão uma vez só, em "Preciso de pessoa", no resumo das 21h ao Gerentão.

**18/12, 19:40–19:55 (Marco: "os do captcha da pra dxar diferet tipo precisa captcha algo assim? verificacao ne? / e o da shopee victor mei checa no davinci ai td as movimentacoes se n tira dos chamados por eqt ela / e esta criando chamdos novos e chamdos novos tao chegando no gerente de chamados corretamente").**
- **314149 encerrado.** No DaVinci não há devolução lançada, entrada no estoque nem vídeo; na conciliação só a taxa de R$ 0,49 da Shopee; o Bling está em "Problemas". Encerrado pela tela (sem valor, situação do pedido sem mudar), com a observação de que foi a pedido do Marco e de que se reabre se a peça não voltar à loja ou se aparecer cobrança. O Flex só abre chamado novo com outra tentativa de entrega no Tracken, e o pedido já voltou como "Pedido devolvido" em 16/12.
- **Status Verificação** (commit `956814d8f`): o caso que pede gente por captcha, quebra-cabeça, "verificação de segurança" ou "código de verificação" (na análise que termina em "precisa de humano" ou no erro do envio, como o `shopee_captcha_humano`) sai de Humano e vai para Verificação, com filtro próprio na aba. "em verificação" do ML (299483) não conta, nem "sem captcha". O status é calculado na leitura, sem migração.
- **O gerente precisa saber** (Marco: "sim e o gerente tem q saber a captcha agr vira ai o verificacao"; commit `82989f17c`): o manual (seção 4, "Captcha é Verificação, não Humano"), o `ABRIR-CHAMADOS.md` e o `RELATORIO.md` (linha própria no resumo das 21h) ensinam a escrever "captcha" ou "quebra-cabeça" e o perfil. Na API, a decisão `humano` com `"parado": "captcha"` passa a escrever "(parou no captcha da loja)" na análise quando o resumo não diz, e o caso vai para Verificação do mesmo jeito.
- **Publicado às 20:34**, com o OK do Marco, depois da rodada das 20h. Servidor em `82989f17c`, sem migração; api saudável e 8 ajudantes `/app/_*.py` devolvidos. Conferido pela própria listagem da api e na tela: 97 abertos, 1 em Verificação (310252, TikTok Barbosa), 12 em Humano (eram 15), 314149 fora. O build levou uns 7 minutos, porque desta vez o web também mudou.
- **A lista das cobranças já rende:** até as 22:14 o gerente abriu disputa em 5 das 9, R$ 1.724,50 dos R$ 2.070,00, todas na Shopee e com o vídeo: 310687 (Victor) e 306596 (Atlas) pelo atendente, 307952 (Vortan), 302296 (ATV) e 307656 (Marquezini) pela tela, as três com prazo até 19/12. A 309677 (Inova, vencida) ele pede ao atendente em 21/12 às 8h, porque o chat só atende de segunda a sexta. Faltam 311110 e 311340 (ML) e 311547 (TikTok Mini). Humano caiu de 12 para 7 às 22:22.
- **Entrega ao gerente:** pacote `chamados-pacote-2026-12-18c.zip` (sha256 `538043dd…6fd593f1`), que substitui o 18b, com 6 arquivos para trocar (`ABRIR-CHAMADOS.md`, `MANUAL-DO-GERENTE-DE-CHAMADOS.md`, `PLAYBOOK-MERCADO-LIVRE.md`, `RELATORIO.md`, `ferramentas/abrir.py`, `ferramentas/teste_ferramentas.py`). Entregue no chat dele em 18/12, 22:23, quando a tela do Mac foi desbloqueada.
- **Resposta dele (22:30).** O código do zip e os 30 de dentro bateram; trocou os 4 textos que diferiam (as duas ferramentas já eram iguais) e o teste passou. Passou a escrever "20 visíveis", a citar outra venda pelo pedido (visto no 313306) e vai procurar "malas" na ajuda do ML na rodada das 8h de 19/12. O `SHA256.txt` instalado ficou o antigo porque não estava na lista: pôr sempre na lista de troca (o `pronto.py` não usa esse arquivo). A rodada das 20h foi até as 22:30, e a das 22h começou depois dela.
- **Recado das 22:33:** conferir a disputa do 307952 (Shopee Vortan, R$ 200,00) já na rodada das 8h de 19/12, porque ele não viu o aviso de sucesso e o prazo é 19/12, 12:10; trocar o `SHA256.txt`; mandar o JSON da recusa do `evidencia.py`.
- **Falta consertar (o que ele apontou).** (1) ~~`evidencia.py enviar` desiste quando há vídeo~~: consertado no `87e2834e2`. O JSON que ele mandou (310687: 3 miniaturas, 3 prontas, Enviar ativo, `subidas` 2) mostrou que só as fotos dão o `notify`. Testado numa página local que imita a janela "Enviar Prova", com vídeo que sobe, que não sobe e que pisca, e com foto que falha. Na Shopee de verdade ainda não. (2) 313478 e 313757 dividem a consulta 503385877: gravar a decisão de um faz o DaVinci recusar a do outro, e ele precisou reler. (3) O `clicar` marcou outro motivo de disputa na ATV; ele viu no print e corrigiu.
- **Perfil 135 (Amazon KFA):** o Marco liberou em 14/12, e o manual dos gerentes de 18/12 voltou a listar. Os textos daqui diziam só "liberado"; agora dizem os dois fatos e mandam não abrir até o Marco ou o Eduardo decidir. Foi no pacote 18d. O `NAO_MEXER` do `entrar.py` ainda não tem o 135.
- **Chamado novo chega ao gerente, menos parte do frete do ML** (corrigido às 20:43; a primeira versão deste registro dizia que ele lia todos, e não lia). Resposta da loja, mensagem travada e instrução chegam pelo `trabalho.py pendentes`; as 9 devoluções por peça, pelo grupo `cobrancas`. Abertura nova só aparece no `abrir.py fila`, e a api devolve apenas as 20 mais antigas de cada fila (`_entregar(session, conds, 20, marcar=False)`). Às 20:42 havia 41 na fila do ML (32 da Marquezini) e nenhuma na de Shopee e TikTok: 21 não apareciam para ele, que no relatório das 19h contou "20 aberturas". Só 8 das 41 tinham análise dele. O conserto é o commit `5be0a9fbf` (as duas filas mostram até 200), publicado às 22:40, quando havia 51 na fila e 31 fora da vista dele.
- **Por que ele não abre as que vê:** os limites da seção 7 do manual (3 consultas novas por conta por dia, uma por anúncio, nenhuma com outra aberta) explicam parte, mas só a Forpaper tem consulta aberta. O motivo das da Marquezini não está escrito em lugar nenhum. A última abertura de frete que saiu foi a de 15/12, 12:54, quando a IA de Chamado foi desligada.
- **Frete do ML, o que está provado:** dos criados em 18/12 ele conferiu dois. O 313502 (fiore) bate com a tabela. No 313677 (KFA) o ML deu 15% de desconto e a ajuda 48577 dá 40% para reputação amarela (R$ 60,90, cobrado R$ 86,28). O assistente do ML respondeu que a tabela muda com a forma de envio, mas no DaVinci todas as contas postam por agência (`ml_prazo_agenda.logistic_type = xd_drop_off`).
- **O desconto do frete depende do produto** (corrigido às 21:30; às 20:43 este registro dizia que mudava de conta para conta). Nas vendas desde junho, a mala (categoria MLB3128, 3.391 vendas) nunca passou de 30%: é 25% com a conta verde e 15% com a amarela, em toda conta que vende mala. Nos outros produtos é 50% ou 40%. Na mesma tabela de R$ 101,50 a fiore paga R$ 50,75 e a Marquezini R$ 76,13 porque a Marquezini vende mala. A KFA trocou celular por mala em setembro, e no mesmo 29/11 teve mala com 15% (311287) e frasqueira com 40% (311289). A 50%, as malas da Marquezini teriam custado R$ 22.324,89 a menos em 30 dias, mas ninguém provou que o ML deve isso. Uma página de terceiro diz que "algumas categorias especiais" têm tabela própria, sem citar mala, e a ajuda do ML recusa leitura automática: o gerente confere com a conta logada.
- **Robô do frete** (sessão à parte, commits `1487e7f8b`, `260f88192`, `5be0a9fbf` e `55c864c9f`, publicados às 22:40): confere a cobrança com a cotação lida perto da venda e com as vendas vizinhas; se bate, não abre chamado e anota o porquê no Reembolso; o que sobra vira um chamado por anúncio. Conferido por fora: dos 46 na fila às 21:22, os 36 da Marquezini têm de 92 a 179 vendas iguais cada um em 7 dias. Os 6 com mala a 15% (Forpaper 313195, 313306, 313574, 313720; KFA 313509, 313677) ficam abertos até 22/12, porque no caso 503385877 a atendente do ML falou em devolver a mesma diferença depois do despacho.
- **Frete publicado (18/12, 22:40)**, com o OK do Marco ("pode sim", à pergunta de publicar o conserto e encerrar sem valor os chamados de frete sem nada a cobrar). Servidor em `d06a3351f`, sem migração, api saudável, 10 ajudantes devolvidos, menos de 2 minutos. Às 22:43 e 22:45 foram encerradas 44 aberturas paradas (39 Marquezini, 3 fiore e 2 Poofy; R$ 418,34 no Reembolso), com o motivo anotado no chamado e na linha do Reembolso. Cada uma reabre pela tela. A fila do ML foi de 51 para 7: as 6 de mala a 15% (esperam 22/12) e a 313647 (Marquezini, R$ 9,46). Na aba, de 107 abertos para 63; com o robô, de 51 para 7.
- **Primeira rodada com a regra nova (22:50):** nenhum chamado criado. 13 vendas conferidas e resolvidas no Reembolso; 1 cancelada (313028, que a simulação esperava abrir: o ML devolveu a venda inteira); 2 sem diferença (312560 e 312564: a mesma venda lida pelo número do pedido e pelo do pacote, e no dia da venda a cotação já era o valor cobrado).
- **Pacote 18d entregue (22:54):** `chamados-pacote-2026-12-18d.zip` (sha256 `12504e0b…479b399e2f`), 7 arquivos para trocar. Às 22:56 ele respondeu: códigos conferidos, trocados os 7, teste ok, 7 aberturas na fila e nenhum caso pendente. A primeira prova com vídeo pela ferramenta nova deve ser a do 309677, em 21/12.
- **Linha do Reembolso apagada:** 61 dos 164 chamados de frete de dezembro apontam (`origem_ref`) para uma linha que não existe mais, e em parte deles a rotina recriou a linha com outro id. O robô acha o chamado pelo pedido, então não duplica, mas o número da consulta e o "resolvido" não voltam para a linha nova. Abertos assim: 313306, 313509 e 313757. Os chamados criados pela regra nova não têm esse problema (`chamado_pedidos`).
- **Citar "consulta" e o número de outra venda liga a conversa errada ao caso** (aconteceu no 313677 e no 313502). O manual agora manda citar o pedido.

**Falta (decisão do Marco).** (1) ~~Publicar o código do grupo `cobrancas`~~: feito em 18/12, 19:26. (2) Ligar `CHAMADOS_COBRANCA_PLATAFORMA_ATIVA`, que muda o `.env` e recria a api: aí o DaVinci manda sozinho a cobrança com valor pela API (ML, Shopee, TikTok). Melhor depois de existir na janela da devolução um campo para a foto da peça, e um "reenviar" para os chamados que já nasceram com a chave desligada (`chamados_cobranca.py`, o `if acao != "igual"` só manda quando abre ou refaz). (3) Negócio: perfil 135 (os documentos se contradizem), ML suspenso (representante legal, caso de R$ 1.299 antes de 28/12), regra do Flex e a logística do ML sem débito.
