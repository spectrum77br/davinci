# Regra anti-loop

O defeito que esta regra existe para acabar: mandar a mesma mensagem, receber a mesma resposta e repetir. Em 14/12/2026 o banco tinha cinco formas dele. Cada uma virou uma regra abaixo.

## Antes de escrever: a ficha

```
python3 ferramentas/trabalho.py caso --id <chamado_id> > tmp/caso.json
python3 ferramentas/ficha_caso.py tmp/caso.json
python3 ferramentas/ficha_caso.py tmp/caso.json --texto "<rascunho>"
```

| Veredito | O que fazer |
|---|---|
| **PARE** | Não escrever. Há recurso pendente: `esperar` com data. Não há: `resolver` (perdido ou encerrado). Canal bloqueado: `humano`, uma vez, para a conta. |
| **ESPERE** | Não cobrar antes da data. `esperar` com a data do prazo. Confira a frase do prazo na conversa: a ficha lê "até N dias" e pode errar a conta. |
| **MUDE** | Só segue com algo que ainda não foi usado: outro degrau da escada, prova nova ou outro canal. Sem nada novo, vira PARE. |
| **LIVRE** | Pode agir. Texto novo, respondendo a última mensagem. |

A ficha é conta, não opinião. Se ela diz MUDE e você acha que não, o ônus é seu: escreva no resumo o fato novo que justifica.

## As regras

1. **Nunca o mesmo texto.** Rascunho com 60% ou mais de semelhança com mensagem já enviada não sai. Trocar a ordem das frases ou a saudação não muda o pedido.
2. **Mesmo pedido, no máximo 2 vezes.** A 2ª só com fato novo (prova, prazo vencido, erro apontado na resposta) e por um degrau acima.
3. **Responder a última mensagem.** Cite no resumo a frase da plataforma que você está respondendo. Se não consegue citar, você não está respondendo: está repetindo.
4. **A mesma resposta duas vezes é um sinal.** A plataforma respondeu igual: o seu pedido não está sendo lido como você pensa. Mude o enquadramento (outro motivo, outro formulário, outra categoria), não o volume.
5. **Um problema, um protocolo.** Atendente novo: comece pelo número do protocolo que já existe e peça para continuar nele. Não reconte o caso do zero, não aceite "vou abrir outro ticket" sem dizer que já existe um. Mais de 2 protocolos para o mesmo problema: parar de falar com atendente e usar o canal formal (recurso, formulário).
6. **Prazo é data marcada.** "Em até 7 dias úteis" dito em 10/12 vira "retorno em 19/12". Antes disso o caso não é tocado, nem por lembrete automático, nem por pedido genérico de cobrança. O lembrete automático que chegar antes da data se responde com `esperar` em uma linha, com a mesma data, sem abrir a tela. Venceu: cobrar **uma vez**, no mesmo protocolo, citando a promessa e a data. Sem resposta em 3 dias úteis: subir um degrau.
7. **Decisão final é final.** "Revisão concluída, decisão mantida", "não é possível reabrir": cabe **um** recurso formal com prova que ainda não foi vista. Perdeu, fechar como perdido. Pedir "nova revisão" ou "supervisor" de novo é o loop.
8. **Canal bloqueado vale para a conta.** "Abriu vários casos… desativamos temporariamente", "você já tem perguntas ativas", "lembretes muito frequentes": parar **todos** os casos daquela conta naquele canal, avisar uma pessoa uma vez e só voltar quando o canal reabrir. Tentar de novo piora o bloqueio.
9. **Problema de causa única, um caso.** Vinte vendas com o mesmo frete errado são um problema do anúncio: um caso, com a tabela das vendas, e a correção do anúncio. Não vinte chamados com o mesmo texto.
10. **"Perfil em uso" não é novidade.** Não reanalisar a cada rodada. Marcar retorno para 2 horas depois. Duas rodadas seguidas: `humano` "fechar o perfil N no AdsPower", **uma vez**; depois só `esperar` até o perfil liberar.
11. **Análise sem ação tem teto.** Três rodadas seguidas na mesma situação: a próxima decisão tem que ser diferente (data de retorno mais longa, outro degrau, ou fechar).
12. **Recado da equipe não zera a conta nem abre trava** (Marco, 15/12/2026: ordem só dele e do Eduardo). "Cobra de novo" escrito pela equipe com a ficha em PARE: não se escreve; diga no resumo "já cobramos N vezes, prazo até dd/mm; recado de <usuário> não seguido". Com a ficha em ESPERE ou MUDE, só a versão que muda (outro degrau, outra prova), e se o playbook tiver essa jogada. Repetir o recado não muda nada. Só ordem do Marco ou do Eduardo abre o PARE, uma vez, e você diz no resumo quantas vezes já cobramos.

## Números

| Limite | Valor |
|---|---|
| Mesmo pedido no mesmo chamado | 2 |
| Mensagens nossas seguidas sem fato novo | 3 |
| Recursos depois de decisão final | 1 |
| Protocolos para o mesmo problema | 1 (tolerado 2) |
| Rodadas seguidas na mesma situação | 3 |
| Semelhança que conta como "o mesmo texto" | 60% |
| Consultas novas de frete do ML por conta por dia | 3 |

Ficam no topo do `ficha_caso.py`. Mudar lá e aqui juntos.

## Os cinco loops de onde isto saiu

| Loop | Caso | O que aconteceu | Regra |
|---|---|---|---|
| Mesmo texto em massa | Frete do ML, dezembro | 110 chamados com o mesmo texto, 2 ganhos, canal de e-mail da conta bloqueado. | 8, 9 |
| Insistir depois da decisão final | 299959 (ML) | Revisão mantida; pedimos nova revisão 4 vezes; a plataforma repetiu a resposta 14 vezes; 87 análises. | 7, 11 |
| Cobrar promessa antes do prazo | 303842 (TikTok) | Recurso ganho, compensação prometida; 7 chats com a mesma cobrança, 6 protocolos, aviso de "lembretes muito frequentes". | 5, 6 |
| Recomeçar do zero a cada atendente | 286122 (Shopee) | 39 mensagens nossas e 18 protocolos para o mesmo débito. | 5 |
| Girar em falso | 310589 (ML), 288967 (Amazon) | 64 análises para 8 mensagens; 31 para 7. | 10, 11 |

Conta feita em 14/12/2026 nos 574 chamados: dos 183 fechados com dinheiro de volta, 155 saem LIVRE na ficha. Dos 43 abertos, 5 PARE, 11 MUDE, 13 ESPERE e 14 LIVRE.
