# Playbook: Mercado Livre

Números até 14/12/2026: 286 chamados. Devolução 46 (17 ganhos, R$ 9.297,23). Logística 61 (2 ganhos, R$ 1.944,35; **30 perdidos, R$ 21.679,40**). Frete (origem margem) 178 (33 ganhos, **R$ 452,74**; 141 fecharam em zero). Caminhos de tela em `TELAS-DAS-LOJAS.md` (seções "Mercado Livre — caminhos que funcionam" e "ABRIR NO ML").

## A escada (tem fim)

1. **Mediação ou reclamação**: responder o mediador. Uma resposta por pergunta.
2. Perdeu: **uma revisão** pelo Fale conosco, com prova que a mediação não viu (foto, orçamento do conserto, nota fiscal).
3. "Revisão concluída, decisão mantida": **fim**. `resolver` como perdido.

Pedir "nova revisão" ou "supervisor" depois do passo 3 é o loop (299959: 4 pedidos depois da decisão, 14 respostas iguais do ML, 87 análises).

## Jogadas por tipo de caso

| Caso | O que funciona | Exemplos |
|---|---|---|
| Mediador pergunta algo simples (valor do item, foto da etiqueta, confirmar que não chegou) | Responder **só isso, no mesmo dia**. | ganhos de reclamação coberta pelo ML |
| Devolução chegou danificada ou errada e a mediação foi contra | Revisão pelo Fale conosco com fotos, orçamento e nota fiscal; crédito no Mercado Pago. | 298775, 294668 |
| Devolução não chegou | Falar com representante, confirmar que não foi recebida; crédito. | 312278, 305203, 295359 |
| ML propõe compensação parcial | Aceitar dentro do limite do manual (70% ou mais). | 303850 |
| ML diz que reembolsou | `resolver` com o valor, citando o número da operação. Conferir com `pagamento`. | regra da equipe |
| Assistente conta algo que contradiz o nosso texto | Parar. `humano` com a contradição, sem enviar. | manual da IA |

## Canal

- Consulta nova: venda › ⋮ › "Preciso de ajuda" › "Ajuda sobre outros tópicos" › "Fale conosco" › assistente › atendimento humano › **E-mail** › formulário. Clicar em E-mail **já cria a consulta**.
- Abertura de devolução com erro `devolucao_sem_claim` (o ML não tem reclamação aberta para a venda): nunca sai sozinha. Abrir **uma** consulta pelo Fale conosco da conta, com a venda e o rastreio da devolução (303293).
- A consulta fica "Finalizada" uns 15 minutos depois da 1ª resposta automática, mas a conversa segue nela. **Não abrir outra para o mesmo pedido.** Antes de abrir, olhar `minhas-consultas`.
- "E-mail não disponível… abriu vários casos… desativamos temporariamente" ou "Você já tem perguntas ativas": a regra da equipe de 09/12 manda abrir pelo **Chat com atendente**, texto uma vez, sem telefone. Vale para **um** caso que não pode esperar. Para o resto da conta, o canal está bloqueado: parar e avisar (regra 8 do anti-loop).

## Frete (origem margem): mudar o jeito

Como é desde 18/12/2026, 22:40: antes de criar chamado, o robô "Chamado de frete do ML" confere a cobrança com a cotação lida perto da venda e com as vendas vizinhas.

- **Bateu:** não cria chamado e anota o porquê na linha do Reembolso.
- **Não bateu, ou faltou dado para conferir:** cria um chamado por anúncio, ou um por conta quando a conta inteira foi cobrada assim. O da conta inteira é de propósito: a pergunta ao ML é por que todas saem acima da cotação.
- **Venda nova com a mesma causa** entra no chamado que já existe. Se a consulta ainda não saiu, ela entra no texto da abertura. Se já saiu, o histórico ganha a nota "**Falta cobrar esta na mesma consulta**": cobre na mesma consulta, sem abrir outra. Essa nota não acorda o caso. Procure por ela sempre que for reler ou responder um caso de frete.

Antes era um chamado por venda. Em dezembro: 110 chamados, 2 ganhos, R$ 30,20, e a conta com o canal de e-mail bloqueado. Em 07/12 foram 70 num dia.

O que deu certo em setembro (29 ganhos): confirmar com o atendente **as medidas e o peso que o anúncio tem cadastrados**, mandar o print do frete do anúncio e do frete cobrado, e o atendente **corrigir o anúncio** e devolver a diferença (287962).

Como fazer:

1. **Agrupar por conta e por anúncio.** Vinte vendas do mesmo anúncio são um problema: a medida cadastrada.
2. **Olhar o anúncio primeiro.** Em dezembro o ML negou dizendo que o anúncio tem cadastrado 28×37×52 cm e 4.940 g, e o nosso texto falava em 65×46×34 cm e 6,18 kg. Com o cadastro diferente da caixa real, a consulta por venda é negada em série. O conserto é no anúncio: vira tarefa para o gerente da loja e **uma** consulta pedindo a correção, não um chamado por venda. (Leitura dos casos de dezembro; ninguém da equipe confirmou ainda.)
3. Se o cadastro está certo e a cobrança veio maior: **uma consulta por anúncio**, com a tabela das vendas (número, frete do anúncio, frete cobrado, diferença), os dois prints e o pedido: corrigir e devolver a diferença de todas.
4. **Teto**: 3 consultas novas por conta por dia e nenhuma enquanto houver consulta de frete aberta naquela conta.
5. Negou com medida diferente da nossa: responder **uma vez** com a medida e o peso da caixa (foto na balança ou ficha do produto). Negou de novo: fechar o grupo inteiro.
6. Diferença menor que R$ 15,00 por venda e sem padrão no anúncio: não abrir. Espere: se vier outra venda do mesmo anúncio com a mesma diferença, aí há padrão, e as duas vão juntas. Passou de 30 dias da venda sem vir outra: encerre sem valor, porque o ML não aceita mais. Unidade abaixo de R$ 79,00: não abrir, o ML cobra mais que a cotação e nega a diferença.
7. **O desconto do frete depende do produto e da reputação, não da conta.** Medido em 18/12/2026, nas vendas desde junho: mala (categoria MLB3128, 3.391 vendas) teve 25% com a conta verde e 15% com a amarela, em todas as contas que vendem mala; os outros produtos tiveram 50% e 40%. No mesmo dia, na KFA, uma mala teve 15% (311287) e uma frasqueira 40% (311289). Por isso a tabela geral da ajuda (48392, 48577) não serve para mala: compare com outra mala da mesma semana. Falta saber se o desconto menor é regra escrita: com a conta logada, procure "malas" no fim da página da ajuda. Se não achar, **uma** pergunta ao ML vale para todas, citando essas duas vendas.
8. **Cotação que caiu depois da venda não prova cobrança errada.** Em 18/12/2026 o ML baixou a tabela de 8 a 9 kg (de R$ 101,50 para R$ 88,90), e o desconto da mala na KFA e na Forpaper já tinha subido de 15% para 25%. A venda antiga fica com o preço do dia dela. Exceção a esperar: no caso 503385877 (313757 e 313478) a atendente falou em devolver R$ 10,15 por venda depois do despacho de 21/12. O resultado de 22/12 decide os iguais (Forpaper 313195, 313306, 313574 e 313720; KFA 313509 e 313677): devolveu, peça nos outros citando esse caso; negou, feche todos.

Os chamados de frete que já existem com o texto padrão e sem resposta não devem ser reenviados um a um.

## Logística (extravio, atraso)

Perde muito (30 de 61). Antes de abrir ou insistir, conferir com `pagamento` se a venda foi paga e se houve débito. Com débito: uma reclamação com o rastreio e, se perder, uma revisão. Sem débito nenhum, descrever no resumo e pedir a uma pessoa a decisão de fechar (não há regra da equipe para este caso).
