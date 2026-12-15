# Ativar o Gerente de Chamados (a troca de guarda)

Marco, 15/12/2026: "vai fazendo td q dar pra gente so ativar e o agente nosso comecara a criar os chamados trabalhar nos chamados". Este é o roteiro do dia. **A troca foi feita em 15/12/2026, às 13:45:52, por ordem do Marco** ("faca a troca pras 14"; "Leva a minha ordem"): o agente passou o `FASE.txt` para `agir` às 13:44 e o `ativar.sql` rodou em seguida. A coluna "Depois" da tabela é o estado de agora. Voltar atrás (`voltar.sql`) só com a ordem do Marco ou do Eduardo, dada na hora.

## O que a ativação é

Cinco chaves. Quatro ficam no cadastro dos cérebros no DaVinci e viram juntas, numa transação (`ativar.sql`); a quinta é o arquivo de fase no computador do OpenBot.

| Chave | Hoje | Depois |
|---|---|---|
| IA de Chamado: ligada, guarda dos chamados, abre no ML | sim, sim, sim | não, não, não |
| Gerente de Chamados: ligado | não | sim (recebe a fila e pode decidir) |
| Gerente de Chamados: guarda | não | sim (único dono; o cérebro antigo continua parado) |
| Gerente de Chamados: abre no ML | não | sim (pega abertura pelo Fale conosco) |
| `FASE.txt` na pasta do OpenBot | `olhar` | `agir` |

## Antes (só lê, pode fazer a qualquer hora)

1. No chat do agente "chamados · todas as lojas": `python3 ferramentas/pronto.py --curto`. Tem de responder **"Pronto para ativar"**. Se disser que falta ferramenta, resolver antes. Aviso de MEGAcmd ou avconvert não impede: só limita o vídeo ao que uma pessoa entregar (ver `PROVAS.md`).
2. Estado no banco: `conferir.sql` (quem está ligado, quem tem a guarda, quantas decisões cada um gravou em 24 horas).
3. Hora: fora de 11:55–12:20 e 18:55–19:20, com alguém para olhar a primeira rodada, e de preferência no começo de uma hora par (é quando o gerente pode usar a tela das lojas no computador do OpenBot).

## A troca (nesta ordem, em poucos minutos)

1. **Banco.** `ativar.sql`, pelo comando que está na primeira linha do arquivo. Confere antes de gravar: se não achar exatamente um cadastro de cada, ou se sobrar mais de uma guarda, não muda nada. A última linha mostra como ficou.
2. **Fase.** O Marco ou o Eduardo escreve no chat do agente: "fase agir a partir de agora". O agente troca a última linha do `FASE.txt` da pasta compartilhada para `agir` e anota a ordem, com a data, nas Instruções dele.
3. **Primeira rodada, acompanhada.** Pedir a rodada no chat. O agente começa por `python3 ferramentas/trabalho.py precheck`: `falta_para_agir` tem de vir vazio. Conferir uma decisão de cada tipo e uma abertura por plataforma antes de deixar sozinho.

Banco antes da fase: se a fase virar primeiro, o `decidir` do gerente só leva recusa do DaVinci (não quebra nada). Se o banco virar e a fase demorar, ninguém responde chamado nesse intervalo: a IA de Chamado já saiu e o gerente ainda só propõe.

## O que muda na tela do DaVinci

- A aba Chamados › IA de Chamado passa a mostrar e a **ligar/desligar o gerente** (ela segue quem tem a guarda; no ar desde 15/12/2026, commit `291e30041`). Desligar ali para o gerente na hora: a fila dele vem vazia e a decisão é recusada.
- As decisões novas saem assinadas "Gerente de Chamados". As antigas da IA de Chamado continuam na lista e aceitam ✓ e ✗.
- O ✗ da equipe volta para o gerente como pedido de pessoa no caso, e o manual de regras da aba é o mesmo que ele lê a cada rodada.
- A coluna "Última ação" conta o "Feito na tela (loja): …" dele como ação.
- O aviso no Threema quando ele para em CAPTCHA ou login é o mesmo ("IA de Chamado parada").

## No Mac da Makisa (onde roda a IA de Chamado)

Com o cadastro dela desligado, a checagem de 10 em 10 minutos responde "sem trabalho" e ela não acorda: não é preciso mexer lá na hora da troca. Para aposentar de vez, uma pessoa naquele Mac para o agendamento `com.davinci.ia-de-chamado`.

## Voltar atrás

1. `voltar.sql` (o inverso do `ativar.sql`, mesma conferência). A IA de Chamado volta na próxima checagem dela.
2. No chat do agente: "fase olhar". Ele volta a só propor.

Parar só o gerente, sem religar a IA de Chamado: o botão da aba.

## Depois da troca

- **Intervalo da rodada.** A IA de Chamado checa a cada 10 minutos; o gerente roda de 2 em 2 horas, das 8h às 22h. Atendente ao vivo da Shopee pede resposta em menos de 1 minuto e a prova da Shopee tem prazo de cerca de 1 dia. Encurtar é pedido no chat do agente; o `trabalho.py precheck` existe para a checagem custar pouco. A tela do computador do OpenBot é dividida com outros gerentes: combinar com o Eduardo.
- **Pacote novo não muda a fase.** O `FASE.txt` saiu do pacote; a fase só muda no lugar, por ordem.
- **Não religar o cadastro da IA de Chamado pelo banco** com o gerente ligado: as duas pegariam os mesmos casos.

## O que ainda não foi provado de verdade

- Provado nas duas primeiras rodadas (15/12, 14h e 16h), conferido no banco: 6 decisões gravadas, 1 resposta pela API (Melhor Envio), mensagens na tela do Mercado Livre e a 2ª disputa da Shopee com prova nova, nenhum envio com falha, nenhum erro 5xx nas rotas dele; login inteiro pela ferramenta na Shopee Oliveira (perfil tipo Firefox), às 14:47.
- Ainda sem prova de verdade: abrir ou criar chamado (`abrir.py`), contestar avaliação, e um caso fechado por ele com dinheiro de volta.
- O clique em "Senha" no login do Mercado Livre nunca rodou numa conta real.
- O aviso de CAPTCHA pelo Threema nunca foi disparado pelo gerente.
- MEGAcmd e avconvert no computador do OpenBot: o `pronto.py` responde.
