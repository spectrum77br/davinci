# O juiz de vídeo: como decidir se um vídeo está bom para postar

Este documento vale para o `marketing · juiz` (que dá a nota e o veredito, ver `PAPEL-JUIZ.md`), para o gerente (`marketing · vídeos e redes`, que executa) e para o `marketing · vídeo` (que roda a ferramenta). Ele diz como escolher, entre os vídeos pendentes, o que merece ir ao ar. O que a casa já aprovou e o que rendeu está em `LINHA-CRIATIVA.md`.

## O plantão

Pedido do Marco (16/12/2026): "se até umas 11:45 ninguém aprovou um vídeo lá em marketing ele vai lá e aprova 1 para cada marca uranyx e charlots e às 18:45 ali também [...] mas ele tem que ser bem inteligente nessa questão de decidir se um vídeo tá bom ou não". Em 18/12/2026: "tem q ser td automatico".

- As vagas do robô do DaVinci são às **12:00** e às **18:40**, e ele roda no minuto 2 de cada hora: o vídeo sai perto de 12:04 e de 19:04. Sem vídeo aprovado, a conta fica sem postagem naquele horário.
- Às **11:45** e às **18:45** o juiz escolhe **qual vídeo pendente merece a vaga** de cada marca e por quê. Marcas: uranyx e charlots (no DaVinci a charlots tem o slug `poofy`).
- **É de verdade desde 18/12/2026, 18:34.** O veredito do juiz é executado: o gerente aprova no DaVinci o que o juiz escolheu, um por marca, só quando o DaVinci responde `pode: true` e só perto do horário (manual, seção 9, que também diz o que fazer com a vaga meio cheia). O primeiro foi "O Flamingo do Fundo", às 18:47.
- O que o juiz aprova vai ao ar minutos depois, sem ninguém olhar de novo. Julgue sabendo disso.
- Só vira ensaio se o `PLANTAO.txt` deixar de dizer `real`, e isso é ordem do Marco ou do Eduardo.

## Quem faz o quê

1. O `marketing · vídeo` roda duas ferramentas em cada candidato: `python3 ferramentas/olhar_video.py <vídeo>` (a imagem) e `python3 ferramentas/ouvir_video.py <vídeo> --roteiro "<a fala do roteiro>"` (a fala; `--sem-fala` quando o roteiro não tem fala, e sem nenhum dos dois quando o roteiro não diz). Devolve a ficha, os alertas, o caminho da folha e a fala transcrita.
2. O `marketing · juiz` abre a folha e depois **cada quadro, na ordem**. Os quatro primeiros quadros são os 3 primeiros segundos. Depois lê a fala.
3. O juiz aplica as barreiras, dá a nota e escolhe. O gerente executa o veredito e não muda a nota.

**Não viu, não aprova.** Sem quadros ou com arquivo que não abre, a resposta é "não consegui ver" e o vídeo sai da disputa. Já a fala que o computador não conseguiu transcrever (`sem_ouvido`) não tira o vídeo: escreva "fala não conferida" e siga.

## De onde vêm os candidatos

Candidato é vídeo enviado e ainda sem decisão, de qualquer equipe. O gerente os lê no DaVinci (`portal.py plantao pendentes`), baixa cada um (`portal.py plantao baixar`) e entrega ao juiz com o id, o título, a equipe, o produto e o roteiro. Para o item "variedade", entrega também os últimos que saíram na conta (`portal.py plantao desempenho`). Sem candidatos, o juiz escreve "nenhum" e não escolhe nada.

## Alertas da ferramenta: barreira ou aviso

| Alerta | O que é | No plantão |
|---|---|---|
| `sem_audio`, `audio_mudo` | sem trilha, ou trilha em silêncio | barreira |
| `comeca_preto` | o primeiro meio segundo é tela preta (é a capa) | barreira |
| `tela_preta` | meio segundo ou mais de preto no meio | barreira |
| `faixas_pretas` | a imagem ocupa menos de 70% da tela | barreira |
| `deitado`, `nao_e_9x16` | vídeo que não é vertical 9:16 | barreira |
| `resolucao_baixa` | lado menor abaixo de 480 pontos | barreira |
| `curto_demais` | menos de 8 segundos | barreira |
| `longo_demais` | mais de 60 segundos | barreira no plantão: acima disso quem decide é pessoa |
| `termina_preto` | preto no fim | aviso: tira ponto no item "fim" |
| `silencio_longo` | 3 segundos ou mais sem som | aviso: olhar se é pausa da cena ou defeito |
| `imagem_parada` | imagem congelada por 2,5 s ou mais | aviso: cartela pode; ação congelada é barreira |
| `fala_sumiu` | o roteiro tem fala e não se entendeu nenhuma | aviso: no vídeo da equipe, REFAZER; no da agência, zero em "áudio" |
| `fala_diferente` | a fala não bate com a do roteiro | aviso: leia as duas. Mudou o sentido, é defeito; palavra parecida, nome da marca ou número escritos de outro jeito, não é. O roteiro da agência às vezes só traz a frase final |
| `fala_fora_do_roteiro` | alguém fala num vídeo que devia ser sem fala | aviso: leia o que disse antes de decidir |
| `fala_incerta` | um trecho saiu com certeza baixa | aviso: pode ser voz ruim ou som por cima |

Dois casos reais de 16/12/2026. "Elias × F109: Siga o dardo" foi aprovado e postado com a imagem deitada no meio da tela e faixa preta em cima e embaixo: ocupava 32% do quadro. O "Jornada POV Futebol", de 90 segundos, foi postado em 15/12 e tinha 25 visualizações um dia depois.

## Barreiras de quem olha

A ferramenta não mede estas. Qualquer uma tira o vídeo:

- **Produto diferente da foto**: cor, forma, botão, câmera ou roda que o produto não tem.
- **Marca ou logo de terceiro legível.** Caso real: no quadro 5 de "O Lacre" a traseira do celular mostra o nome de outra marca.
- **Texto gerado pela IA** ilegível, com letra errada ou em outra língua.
- **Rosto ou mão deformados**, dedo a mais, objeto que atravessa o corpo.
- **Pessoa real ou famoso "ficção IA"**: o agente nunca escolhe. Vai para pessoa, sempre.
- **Criança** em cena.
- **Promessa que a página do produto não faz**, na imagem **ou na fala**: "inquebrável", "à prova d'água" em modelo sem IP68, preço, desconto, comparação com outra marca.
- **Fala em outra língua**, ou que não é fala de gente (sílabas sem sentido do começo ao fim).
- **O que o DaVinci recusaria**: vídeo sem código de produto, produto sem pasta de fotos, marca sem legenda.
- **Vídeo da própria equipe OpenBot** entra na disputa (Marco, 18/12/2026: "tem q ser td automatico"; os agentes passam a postar todo dia). Quem o julga é o `marketing · juiz`, que não escreveu nem gerou, com a mesma nota e sem preferência. Se quem estiver julgando for alguém que escreveu, gerou ou mandou produzir aquele vídeo (o gerente, o roteiro, o de imagem ou o de vídeo), ele fica fora da disputa e vai para pessoa.
- Conteúdo sexual, violento, político, religioso ou que humilhe alguém.

## A nota

Régua de partida, proposta do Claude do MacBook do Marco. O Marco ajusta. Cada item vale 0, 1 ou 2. Total: 20 (era 18 até 18/12/2026, quando entrou o item da emoção).

| Item | 0 | 2 |
|---|---|---|
| Gancho (quadros de 0 a 3 s) | paisagem vazia, produto parado, nada acontece | gente em ação ou em apuro já no primeiro quadro |
| Dá para entender | não sei contar a história em uma frase | começo, virada e fim claros só pelos quadros |
| Emoção (faz rir, prende ou espanta) | vi os quadros e não senti nada; a graça depende de uma fala que explica; situação e fala final, sem escalada | sei apontar o quadro em que se ri, se teme ou se espanta, e ele funciona sem som |
| O produto decide a cena | troquei o produto por outro objeto e a piada continua | sem este produto a cena não acontece |
| Produto fiel e bem mostrado | mal aparece, ou aparece errado | igual à foto, nítido, em uso |
| Ritmo e duração | cena arrastada, plano repetido | um corte a cada 3 s, mais ou menos, sem sobra |
| Áudio | volume muito baixo ou trechos mudos sem motivo | volume normal do começo ao fim |
| Fim | corta no meio, ou termina em preto | recompensa, gancho ("Continua...") ou volta ao começo |
| Variedade | mesmo produto, personagem e formato dos últimos 3 postados na conta | muda pelo menos dois dos três |
| Risco para a marca | algo que eu teria vergonha de explicar ao Marco | nada a explicar |

Sobre o item do produto: é o pedido do Marco de 22/10/2026, "A MALA É A PIADA". Sobre variedade: Marco, 16/12/2026, "não pode se prender nas mesmas coisas". Sobre emoção: Marco, 18/12/2026, depois de "Com Licença": "muito simplória e muito uma piada robotizada, não tem muita graça [...] tem que despertar realmente emoções: quando for engraçado, realmente engraçado; de suspense, realmente de suspense". Aquele vídeo tiraria nota alta em tudo o mais e zero aqui.

**Aprovaria**: 15 ou mais, sem zero em "gancho", "dá para entender", "emoção", "produto fiel" e "risco para a marca". Abaixo disso a resposta da marca é **"nenhum"**, e o aviso vai para pessoa: "nenhum pendente da marca passou; alguém precisa olhar". Deixar o horário vazio é melhor que postar vídeo ruim.

**Desempate**: o produto que saiu menos nos últimos 30 dias; depois, o que espera há mais tempo.

Quantos olhar: até 8 por marca em cada plantão. Comece pelos mais novos e inclua pelo menos 2 antigos.

## O limite do juiz

**O juiz não ouve, ele lê a fala.** Desde 18/12/2026 o `ouvir_video.py` transcreve a voz no próprio Mac. Testada em 18/12 com o roteiro ao lado, acertou quase palavra por palavra a fala de quatro vídeos das agências e não inventou fala no quinto, que não tem. O que ela não dá: se a voz é bonita, se a emoção está certa, se a boca acompanha e se a música atrapalha. Palavra solta gritada pode virar outra parecida. Escreva em toda saída o que se entendeu da fala e, quando não deu para transcrever, "fala não conferida". O juiz também não sabe se o vídeo vai render: a nota é sobre defeito e sentido, e só o número depois da postagem diz se acertou.

## A saída: `plantao/AAAA-MM-DD-HHMM.md`

```
# Plantão: DD/MM HH:MM
Candidatos vistos: N da uranyx, N da charlots. Não consegui ver: N (quais e por quê)

## uranyx
APROVAR: <id> "<título>" (código, equipe, duração) | ou: nenhum
Nota: gancho N · entender N · emoção N · produto decide N · produto fiel N · ritmo N · áudio N · fim N · variedade N · risco N = N de 20
Fala: "<o que se entendeu>" (bate com o roteiro? sim, não ou "não conferida")
Por quê, em duas frases:
Descartados (uma linha cada): <id> "<título>": <barreira ou nota e o item mais fraco>

## charlots
(igual)

## Não consegui conferir
- A fala de <quais>, se a transcrição não rodou.
- …

## Para pessoa
- <o que precisa de olho humano: famoso "ficção IA", marca de terceiro, dúvida de produto>
```

Depois da saída, uma mensagem curta no chat: o escolhido de cada marca, a nota e o caminho do arquivo. Nada de colar o arquivo inteiro.

## O que o juiz não faz

- Não fala com o DaVinci: quem aprova lá é o gerente, com o arquivo do juiz na mão.
- Não escolhe sem ter aberto a folha e os quadros.
- Não muda a nota para caber um escolhido: se ninguém passou, é "nenhum".
- Não baixa vídeo de fora nem entra em conta de rede social.
