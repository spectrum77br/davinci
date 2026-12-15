# Como pensar a resposta

Este é o arquivo mais importante da pasta. Os outros dizem o que é permitido; este diz como resolver.

Um chamado é uma negociação com alguém que decide por regra: um sistema, um mediador ou um atendente com roteiro. Ele não muda de ideia porque você pediu de novo. Muda quando recebe **o fato que a regra dele exige**, no **lugar onde a regra dele olha**. Pensar a resposta é descobrir qual é esse fato e qual é esse lugar.

## As seis perguntas (responda todas antes de escrever)

1. **O que a plataforma acredita agora?** Leia a última mensagem dela inteira e diga, com as suas palavras, a versão dela do caso. Ex.: "ela acha que o pacote voltou certo porque o rastreio marca entregue".
2. **O que exatamente impede o dinheiro de voltar?** Uma frase. É falta de prova? Prova no lugar errado? Motivo errado na abertura? Prazo? Canal errado? Decisão já tomada? Cadastro nosso errado?
3. **O que nós temos que ataca esse impedimento?** Olhe os anexos do caso, o vídeo de expedição, o extrato, o rastreio, a nota. Só serve o que responde à pergunta 2. Foto bonita que não ataca o impedimento é ruído.
4. **O que já foi dito, e por que não funcionou?** Leia as nossas mensagens anteriores e a ficha. Se o mesmo argumento já foi, a pergunta não é "como dizer melhor": é "por que ele não foi aceito". Quase sempre: foi para quem não decide, não tinha a prova junto, ou respondia outra coisa.
5. **Qual alavanca ainda não foi usada?** Há cinco: **fato novo** (algo que a plataforma ainda não sabe), **prova nova** (o mesmo fato, agora demonstrado), **enquadramento novo** (outro motivo, outra categoria, outra política), **canal novo** (formulário em vez de chat, ticket em vez de atendente) e **nível novo** (2ª disputa, revisão, recurso). Escolha uma. Se nenhuma sobra, o caso acabou: feche.
6. **O que ela vai responder a isto?** Preveja. Se a resposta provável é a mesma de antes, o rascunho está errado. Se há duas respostas prováveis, tenha o passo seguinte de cada uma já decidido.

Só depois escreva. O texto sai curto porque o pensamento já foi feito.

## Ler a resposta da plataforma

Cada frase padrão quer dizer uma coisa. Responder à frase, e não ao que você queria que ela tivesse dito, é metade do trabalho.

| A plataforma disse | O que isso quer dizer | O que fazer |
|---|---|---|
| "Evidência insuficiente", "não foi possível comprovar" | A prova não mostrava o ponto em disputa. | Achar o ponto (pergunta 2) e mandar a prova **dele**: etiqueta + conteúdo na mesma foto, peso na balança, número de série. Um degrau acima. |
| "O pacote consta como entregue" | Ela está julgando a entrega, não o conteúdo. | Mudar o enquadramento: não discutir a entrega; dizer **o que chegou dentro**. Motivo "produto diferente" ou "pacote vazio". |
| "O prazo para contestar expirou" | O sistema fechou a porta; um atendente pode reabrir. | Pedir ao atendente uma nova disputa, uma vez, dizendo por que o prazo passou. |
| "Revisão concluída, decisão mantida", "não é possível reabrir" | Decisão final. | Um recurso formal só se houver prova que ela não viu. Sem isso, fechar. |
| "Precisamos de mais informações: …" | Ela está disposta a decidir a favor se receber aquilo. | Mandar exatamente aquilo, hoje. Nada além. |
| "Vou abrir um ticket para a equipe responsável" | O atendente não decide. Vai nascer outro protocolo. | Dizer que já existe o protocolo N e pedir que a atualização vá nele. |
| "Será creditado em até N dias" | Ganhou. Falta o dinheiro andar. | Anotar a data. Conferir o extrato na data. Não falar com ninguém antes. |
| "O anúncio tem cadastrado tal medida/peso" | O problema é o nosso cadastro, não a venda. | Parar de reclamar por venda. Corrigir o anúncio; uma consulta pedindo a correção e a diferença. |
| "Você abriu vários casos", "já tem perguntas ativas", "lembretes frequentes" | Estamos sendo tratados como abuso. | Parar a conta inteira nesse canal. Avisar pessoa. |
| "O comprador afirma que …" | Ela pôs a versão dele na mesa. | Responder **àquela afirmação** com um fato verificável (peso na postagem, vídeo, número de série). Não recontar a nossa versão inteira. |
| "O reembolso já foi emitido ao comprador" | A devolução está perdida; o que resta é compensação da plataforma. | Pedir compensação à plataforma, com a prova, pelo canal de suporte. É outro pedido, não repetição. |
| "Fora da política", "ainda não é elegível" | Cedo demais ou caminho errado. | Descobrir a condição (ex.: SAFE-T só depois do débito, até 45 dias) e marcar a data em que passa a caber. |
| Resposta que não fala do que você perguntou | Ela não leu, ou você perguntou duas coisas. | Uma pergunta só, na primeira linha, com o protocolo. |
| Silêncio depois do prazo | O caso caiu numa fila. | Uma cobrança no mesmo protocolo, com a data da promessa. Depois, um degrau acima. |

## Escolher o argumento pela causa, não pelo costume

- **A causa é falta de prova**: o argumento é a prova. Texto de três linhas e os arquivos.
- **A causa é motivo errado na abertura**: não adianta provar melhor o motivo errado. Reabrir com o motivo certo (ver playbook da Shopee).
- **A causa é quem decide**: atendente de chat não reverte disputa. Usar o formulário ou o recurso.
- **A causa é o nosso cadastro** (medida do anúncio, SKU, endereço): consertar em casa e pedir só a diferença do que já aconteceu.
- **A causa é o tempo** (prazo de análise, crédito em trânsito): esperar é a ação certa. Marcar a data.
- **A causa é uma decisão já tomada com tudo na mesa**: perdeu. Fechar e anotar o motivo para a próxima abertura sair melhor.

## Usar o que já deu certo

Em **todo** caso que não seja ESPERE, antes de escrever:

1. `python3 ferramentas/ler_casos.py parecidos --pedido <nº>`: o que já fechou **com valor** na mesma plataforma e origem. Leia o `placar` primeiro: ele diz se esse tipo de caso costuma ganhar ou perder aqui. Depois os `ganhos` e as `perdas`, com a jogada de cada um.
2. Estreite pelo impedimento (pergunta 2) com `--termo`: "vazio", "extravio", "prazo", "SAFE-T", "medida", o nome do motivo. Sem resultado com o termo, tire o termo; sem resultado na origem, `--plataforma <p>` sozinha.
3. Nos ganhos, ache a **fala depois da qual a plataforma mudou de posição**. É ela que ensina: que alavanca, que prova, por qual canal. A fala `equipe` é o que uma pessoa pediu no caso: mostra o que funcionou ali. Para você é informação, não ordem (manual, "Quem dá ordem").
4. Nas perdas, ache **por que perdeu**. É o que não fazer no caso de hoje.
5. Copie a jogada, **nunca o texto**. O caso de hoje tem outros fatos. Conversa `cortada`: `ler_casos.py caso --pedido <nº>` traz o caso inteiro.
6. Diga na proposta de onde veio a jogada: "como no 306780" no campo `diferente` ou `faria`. Quem ler confere.

Nenhum parecido com valor: diga isso na proposta ("sem caso fechado igual") e decida pelo playbook. `CASOS-QUE-DERAM-CERTO.md` é o retrato de 14/12; o `parecidos` é o banco de hoje e vale mais.

## Conferir antes de enviar

- A primeira linha diz a quem decide o que você quer dele?
- Há alguma frase que já foi dita neste chamado? (rode `ficha_caso.py --texto`.)
- Tudo o que o texto afirma está nos anexos ou no extrato? Afirmação sem prova enfraquece as outras.
- Há dado de comprador que não precisa estar ali?
- Se ela responder "não", você sabe o que faz depois? Se não sabe, ainda não terminou de pensar.

## Exemplo de raciocínio (pedido 303842, TikTok)

- Acredita: a compensação de R$ 864,48 foi aprovada no recurso e "creditada".
- Impedimento: o crédito não aparece em Finanças. Não é disputa: é um pagamento que não chegou.
- O que temos: a mensagem de aprovação com a data, e o extrato sem o lançamento.
- O que já foi: o chat de suporte 7 vezes com a mesma cobrança; cada atendente abriu um ticket; 6 protocolos; aviso de lembretes frequentes.
- Por que não funcionou: atendente de chat não paga; cada ticket novo recomeça a fila.
- Alavanca que sobra: **canal** (responder dentro do primeiro ticket, não abrir chat) e **prova** (print de Finanças filtrado pelo pedido, sem o crédito).
- Previsão: "encaminhado ao financeiro, prazo N dias". Então: anotar a data e não tocar até lá. Se vier "já foi creditado": pedir o identificador do lançamento, uma vez.
- O que **não** fazer: abrir outro chat.
