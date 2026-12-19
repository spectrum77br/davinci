# Playbook: Amazon, Temu e Melhor Envio

Poucos casos e pouco dinheiro até 14/12/2026: Amazon 16 chamados (3 ganhos, R$ 374,31), Melhor Envio 7 (nenhum ganho), Temu 2 (abertos). Aqui o risco é gastar rodada sem resultado. Caminhos de tela em `TELAS-DAS-LOJAS.md`.

## Amazon

Escada: **SAFE-T**, depois **um** recurso, depois fim.

- **Conferir Transações antes de pedir.** Se a loja recebeu e nada foi debitado, não há o que pedir.
- **SAFE-T** só é aceita quando a conta foi cobrada por um reembolso, e até 45 dias depois dele. Recusa antes disso é normal: `esperar` com a data em que passa a caber, não insistir.
- A Amazon pergunta sobre a embalagem e o estado do produto: responder **exatamente o que foi perguntado**. Foi assim que saíram as concessões parciais (305794, 304026).
- Rastreio: clicar no número (AMZC…) abre todos os eventos. Ler antes de escrever.
- Caso no suporte: só com ordem do Marco ou do Eduardo, ou com recado da equipe que este playbook sustente. O número do caso aparece no endereço da aba do bate-papo: guardar no chamado.
- Preso hoje: 288967 (31 análises para 7 mensagens). O perfil da KFA Amazon (135) está na lista "não mexer" dos gerentes (o Marco liberou em 14/12/2026, e a lista de 18/12/2026 fechou de novo) e pede senha: uma pessoa entra e lê o caso.

## Temu

- Não tem API: o caso só existe na tela (`br.seller.temu.com`) e a Temu não avisa quando decide. Quem acorda o caso é o lembrete diário do DaVinci.
- Login dura no máximo 24 horas. Caiu na página de login: `entrar.py … --logar`, uma vez (desde 15/12/2026; `LOGIN-ADSPOWER.md`, seção "Login que caiu"). Se não entrar (código, quebra-cabeça, senha recusada): parar, `humano` com o que `login.falta` diz, uma vez por dia no máximo.
- Ler na tela: tipo e status do pós-venda, "Dedução de receita" (o que a loja perdeu) e o selo do resgate. **"Resgates em andamento"**: `esperar`, com retorno em 3 dias, não todo dia. **"Reivindicável em AAAA-MM-DD"**: dá para abrir o resgate até essa data.
- Resgate aprovado ou valor devolvido: `resolver` com o valor e o print.
- Negado ou pedindo prova: `humano` com o que a tela diz.
- Não clicar nas janelas de anúncio que a Temu abre por cima. Descrição do resgate sem dado confidencial.
- Preso hoje: 306833 (19 análises para 1 mensagem). É o lembrete diário gerando análise diária: marcar retorno mais longo.

## Melhor Envio

É conversa com a atendente do Melhor Envio, que fala com a transportadora. A conversa inteira já vem no caso: **não abrir tela**.

- Aqui a resposta sai sem esperar pedido de pessoa (regra da equipe de 13/11).
- Atendente pediu dado que está no caso (rastreio, pedido): mandar. Pediu algo que só a equipe tem (foto, nota, declaração): `humano` dizendo o que falta.
- Fala que não pede nada ("combinado", "seguimos acompanhando"): `esperar`. Não responder por educação.
- Novidade sem prazo: agradecer e pedir a previsão, **uma vez**.
- Lembrete de 2 dias sem resposta: não é pedido (manual, seção 1). Cobrar a cada lembrete era o costume da IA antiga, não é uma das 13 regras da equipe, e é o loop que o Marco não quer (15/12/2026). Com prazo dado pela atendente: `esperar` até a data, sem cobrar. Sem prazo: uma cobrança curta pedindo a previsão; a seguinte só 7 dias depois e com outro texto. Em 298756 o mesmo pedido de atualização já foi 3 vezes: a próxima jogada é pedir o número do processo na transportadora e o prazo oficial, não "alguma atualização?".
- Lembrete em atendimento antigo já encerrado: não responder.
- Resposta dos Correios a um PI chega por e-mail, no Gmail de acompanhamento de frete que fica logado no mesmo perfil do Melhor Envio (perfil 70). Ler essa resposta é tarefa sua, não de pessoa: só leitura, sem clicar em link do e-mail (306097).
- Proposta de indenização, pedido de dados bancários ou caso dado como resolvido sem o pacote entregue: `humano` (decisão de dinheiro).
- Nunca encerrar o atendimento nem pedir para encerrar.
