# O juiz de vídeo: como decidir se um vídeo está bom para postar

Este documento vale para o `marketing · juiz` (que dá a nota e o veredito, ver `PAPEL-JUIZ.md`), para o gerente (`marketing · vídeos e redes`, que executa) e para o `marketing · vídeo` (que roda a ferramenta). Ele diz como escolher, entre os vídeos pendentes, o que merece ir ao ar. O que a casa já aprovou e o que rendeu está em `LINHA-CRIATIVA.md`.

## O plantão, por enquanto em ENSAIO

Pedido do Marco (16/12/2026): "se até umas 11:45 ninguém aprovou um vídeo lá em marketing ele vai lá e aprova 1 para cada marca uranyx e charlots e às 18:45 ali também [...] mas ele tem que ser bem inteligente nessa questão de decidir se um vídeo tá bom ou não". No mesmo dia: "deixe só mostrando o fluxo".

- As vagas do robô do DaVinci são às **12:00** e às **18:40**, e ele roda no minuto 2 de cada hora: o vídeo sai perto de 12:04 e de 19:04. Sem vídeo aprovado, a conta fica sem postagem naquele horário.
- Às **11:45** e às **18:45** o gerente diz **qual vídeo pendente aprovaria** para cada marca e por quê. Marcas: uranyx e charlots (no DaVinci a charlots tem o slug `poofy`).
- **É ensaio: ninguém aprova, recusa nem escreve recado no DaVinci.** Quem aprova continua sendo pessoa. O ensaio serve para o Marco ver se a escolha do agente presta.
- **18/12/2026, ordem do Marco: "tem q ser td automatico".** Assim que a rota do plantão existir no DaVinci, o veredito do juiz passa a ser executado de verdade: um por marca, só com a vaga vazia e só perto do horário (ver o manual, seção 9). Até lá continua ensaio.
- Virar de verdade depende de ordem do Marco ou do Eduardo e de uma mudança no DaVinci que ainda não existe.

## Quem faz o quê

1. O `marketing · vídeo` roda `python3 ferramentas/olhar_video.py <vídeo>` em cada candidato e devolve a ficha, os alertas e o caminho da folha.
2. O `marketing · juiz` abre a folha e depois **cada quadro, na ordem**. Os quatro primeiros quadros são os 3 primeiros segundos.
3. O juiz aplica as barreiras, dá a nota e escolhe. O gerente executa o veredito e não muda a nota.

**Não viu, não aprova.** Sem ffmpeg, sem quadros ou com arquivo que não abre, a resposta é "não consegui ver" e o vídeo sai da disputa.

## De onde vêm os candidatos

Candidato é vídeo enviado e ainda sem decisão. No primeiro dia eles chegam do validador, em `~/OpenBot/Shared/davinci/marketing/plantao/candidatos/AAAA-MM-DD-HHMM/` ou anexados no chat, com um `candidatos.json`:

- `candidatos`: para cada vídeo, `id`, `marca`, `equipe`, `codigo` (do produto), `titulo` (do roteiro), `duracao_s`, `dias_esperando` e `arquivo`. Pode vir `famoso_ficcao_ia` (sim ou não).
- `ultimos_postados`: por marca, os últimos vídeos que saíram (código, personagens, duração, título). É o que alimenta o item "variedade".

Quando o DaVinci tiver rota de leitura dos pendentes, eles virão de lá. Sem `candidatos.json`, o gerente diz "sem candidatos" e não escolhe nada.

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

Dois casos reais de 16/12/2026. "Elias × F109: Siga o dardo" foi aprovado e postado com a imagem deitada no meio da tela e faixa preta em cima e embaixo: ocupava 32% do quadro. O "Jornada POV Futebol", de 90 segundos, foi postado em 15/12 e tinha 25 visualizações um dia depois.

## Barreiras de quem olha

A ferramenta não mede estas. Qualquer uma tira o vídeo:

- **Produto diferente da foto**: cor, forma, botão, câmera ou roda que o produto não tem.
- **Marca ou logo de terceiro legível.** Caso real: no quadro 5 de "O Lacre" a traseira do celular mostra o nome de outra marca.
- **Texto gerado pela IA** ilegível, com letra errada ou em outra língua.
- **Rosto ou mão deformados**, dedo a mais, objeto que atravessa o corpo.
- **Pessoa real ou famoso "ficção IA"**: o agente nunca escolhe. Vai para pessoa, sempre.
- **Criança** em cena.
- **Promessa que a página do produto não faz**: "inquebrável", "à prova d'água" em modelo sem IP68, preço, desconto, comparação com outra marca.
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

**O juiz não ouve.** Ele confere que há áudio e qual é o volume. O que é dito ele não sabe: fala errada, nome trocado ou promessa indevida na voz passam, até existir transcrição. Escreva isso em toda saída, na linha "não consegui conferir". O juiz também não sabe se o vídeo vai render: a nota é sobre defeito e sentido, e só o número depois da postagem diz se acertou.

## A saída: `plantao/AAAA-MM-DD-HHMM.md`

```
# Plantão em ENSAIO: DD/MM HH:MM
ENSAIO: nada foi aprovado. Quem aprova é pessoa.
Candidatos vistos: N da uranyx, N da charlots. Não consegui ver: N (quais e por quê)

## uranyx
Aprovaria: <id> "<título>" (código, equipe, duração) | ou: nenhum
Nota: gancho N · entender N · produto decide N · produto fiel N · ritmo N · áudio N · fim N · variedade N · risco N = N de 18
Por quê, em duas frases:
Descartados (uma linha cada): <id> "<título>": <barreira ou nota e o item mais fraco>

## charlots
(igual)

## Não consegui conferir
- A fala de nenhum vídeo (o juiz não ouve).
- …

## Para pessoa
- <o que precisa de olho humano: famoso "ficção IA", marca de terceiro, dúvida de produto>
```

Depois da saída, uma mensagem curta no chat: o escolhido de cada marca, a nota e o caminho do arquivo. Nada de colar o arquivo inteiro.

## O que o juiz não faz

- Não aprova, não recusa e não escreve recado no DaVinci.
- Não escolhe sem ter aberto a folha e os quadros.
- Não muda a nota para caber um escolhido: se ninguém passou, é "nenhum".
- Não baixa vídeo de fora nem entra em conta de rede social.
