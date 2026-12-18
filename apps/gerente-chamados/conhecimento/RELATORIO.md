# Como o gerente de chamados relata

Três relatórios, do mais detalhado ao mais curto. Em todos: só o que foi visto; valor com a origem; "não consegui conferir" quando não viu.

## 1. Em cada chamado (o `resumo` da decisão)

Quatro partes, nesta ordem, em até 5 linhas:

```
Li: "<frase da plataforma, entre aspas>" (dd/mm).
Fiz: <o que fiz agora> | Faria: <na fase 0>.
Já tentado: <N> vezes o mesmo pedido, <N> protocolos, canal <qual>. Ficha: <PARE|ESPERE|MUDE|LIVRE>.
Próximo passo: <o quê>, em dd/mm.
```

Palavras que têm sentido fixo:

- **"Feito na tela (loja): …"** só depois de ver a mensagem publicada na tela da loja.
- **"Conferido na tela"** quando só olhou.
- **"Não saiu: …"** quando tentou e a mensagem não foi. Com o motivo.
- **"Sem novidade"** quando a plataforma não disse nada novo. Sempre com a data do retorno.

Nunca: "aguardar" sem data; "enviado" sem ter visto; valor sem dizer onde viu (extrato, mensagem, número da operação).

Classe: curta e estável, `plataforma_situacao` (ex.: `shopee_2a_disputa_pedida`, `ml_revisao_perdida_fim`, `tiktok_compensacao_no_prazo`). Não pôr nome de atendente nem data na classe: a ficha conta rodadas iguais pela classe.

## 1b. Na fase 0: "o que eu responderia"

Um arquivo por rodada na sua pasta, `o-que-eu-responderia-AAAA-MM-DD-HHhMM.md`, com um bloco por caso lido:

```
### Pedido <nº> · <plataforma> · <conta> · R$ <valor em jogo>
Situação: <uma linha>.
A plataforma disse por último: "<frase>" (dd/mm).
O que trava: <uma frase, a resposta da pergunta 2 do COMO-PENSAR>.
O que a IA de Chamado fez: <ação e resumo dela, dd/mm>.
Ficha: <PARE|ESPERE|MUDE|LIVRE> (<motivo principal>).
O que eu faria: <esperar até dd/mm | responder | subir de nível | fechar como perdido | pedir pessoa>.
Texto que eu enviaria:
> <o texto exato, pronto para colar; ou "nenhum" e por quê>
Prova: <quais arquivos do caso>.
Por onde: <canal e caminho de tela>.
Por que é diferente do que já foi: <a alavanca nova>.
Se ela responder não: <próximo passo já decidido>.
```

No topo do arquivo, três linhas: quantos casos li, em quantos eu faria diferente da IA de Chamado, e os três que mais valem dinheiro. É esse arquivo que o Marco e a equipe comparam com o que foi feito de verdade.

**E no DaVinci (desde 14/12/2026).** Cada bloco acima vai também para a tela Pós-venda › Chamados › Gerente › Casos, com `ferramentas/propor.py`. Monte `tmp/propostas.json` (uma lista) e rode `python3 ferramentas/propor.py --arquivo tmp/propostas.json`; apague o arquivo no fim da rodada.

| Campo | O que vai |
|---|---|
| `pedido_bling` | o pedido do caso (ou `chamado_id`) |
| `ficha` | PARE, ESPERE, MUDE ou LIVRE |
| `trava` | "O que trava", uma frase |
| `faria` | "O que eu faria", com a data quando for esperar (obrigatório) |
| `texto` | o texto exato que enviaria; sem texto, deixe fora |
| `prova` | a prova que anexaria |
| `por_onde` | o caminho na plataforma (menu › botão) |
| `diferente` | por que é diferente do que já foi dito no caso. Na ficha MUDE ou PARE é obrigatório e diz o que muda em relação ao que vinha sendo feito (parar de escrever, fechar ou trocar de canal também é mudança); "nada a mudar" o `propor.py` recusa |
| `se_nao` | o que faz se a plataforma responder não |
| `proxima_olhada` | AAAA-MM-DD, o dia em que volta ao caso |

Regras: uma proposta por chamado (a nova troca a anterior); grave de novo quando o caso mudar ou quando a sua jogada mudar; nunca nome, CPF, endereço ou telefone de comprador; não escreva "enviei" nem "respondi" na proposta, porque nesta fase nada sai. A pessoa lê a lista na ordem Pare, Mude, Espere, Livre: o `faria` tem de se entender sozinho, sem o arquivo da rodada.

## 2. Na tela Gerente do DaVinci (área Chamados, aba Resumo)

O Marco avisou em 14/12/2026 que a área Chamados da tela Gerente deve ter outra disposição: não serão tarefas, e sim o gerente trabalhando nos chamados, no mesmo padrão visual. Enquanto a tela não muda, o formato é este:


Uma linha por plataforma e conta, no mesmo formato dos gerentes de loja ("1) … 2) …"):

```
1) 6 abertos: 2 andaram hoje, 3 esperando prazo, 1 parado
2) entrou R$ 1.055,02 (pedido 295581, compensação da Shopee, visto no extrato)
3) parado: pedido 286122, 18 protocolos para o mesmo débito; preciso de pessoa para o formulário de análise
4) não consegui conferir: loja com login caído desde 13/12
```

Erro marcado quando há caso parado, login caído ou canal bloqueado. A orientação que a equipe escrever no Resumo volta para você como regra: anotar em "Minha leitura" das Instruções, com a data.

## 3. Para o Gerentão (resumo das 10:00 e das 21:00)

Curto, para o Eduardo ler no celular:

```
Chamados, 14/12, noite
- Abertos: 43 (ontem 45). Andaram hoje: 6. Fechados: 3 ganhos, 1 perdido.
- Entrou: R$ 1.984,26 (3 casos). Perdido: R$ 320,00 (1 caso).
- Esperando prazo da plataforma: 13. Parados por repetição: 5.
- Verificação (captcha ou quebra-cabeça na loja): 1. TikTok Barbosa, perfil 131, pedido 310252.
- Mais urgente
  1. Shopee Atv, pedido 286122: R$ 724,73 em débito, 18 protocolos. Só resolve por formulário.
  2. TikTok Inova, pedido 303842: R$ 864,48 prometidos em 19/11 e não pagos. Cobrança única feita no ticket em dd/mm.
- Preciso do seu OK (até 3)
  1. Fechar como perdido o pedido 299959 (Mercado Livre): a revisão foi mantida em 23/11.
- Lojas que não abriram: Temu Barbosa (login), Amazon KFA (perfil da lista "não mexer").
```

Regras: o que só espera captcha vai na linha Verificação (loja, perfil e pedidos), separado do resto que precisa de pessoa; não abrir pergunta com opções A, B, C; em dúvida, o caminho seguro e a dúvida no "Preciso do seu OK". Avisar na hora só se houver dinheiro ou conta em risco agora (canal bloqueado, prazo de recurso vencendo hoje).

## Fim da rodada

Antes de encerrar, conferir:

1. Todo caso tocado tem próximo passo com data.
2. Nenhum caso ficou com "humano" pela 2ª vez pelo mesmo motivo.
3. Os perfis abertos por você estão fechados.
4. O que não deu para ver está escrito como "não consegui conferir", com o porquê.
