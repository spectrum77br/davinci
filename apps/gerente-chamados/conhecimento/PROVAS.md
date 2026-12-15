# Provas: de onde vêm as fotos e os vídeos do caso

A prova certa, junto, na primeira vez, é o que mais ganha disputa. Ela vem de três lugares, nesta ordem.

## 1. Fotos que já estão no chamado

`python3 ferramentas/abrir.py provas --id <chamado_id>` baixa as fotos da abertura em `tmp/<pedido>/`; com `--todas`, todas as do caso. Em chamado de devolução sem foto, o DaVinci entrega as fotos da linha da devolução (o que a expedição fotografou na conferência). Vale em qualquer fase.

O DaVinci só guarda **imagem** no chamado (PNG, JPG, WEBP ou GIF, até 8 MB cada). Vídeo não entra no chamado.

## 2. Vídeo da devolução (link)

O caso de devolução traz dois campos: `link_envio` (como embalamos, a etiqueta do envio) e `link_abertura` (como o pacote devolvido chegou). São links do MEGA que a equipe cola na linha da devolução. Campo vazio = não temos esse vídeo.

- Loja que aceita link no texto: mande o link.
- Loja que só aceita arquivo (TikTok, Upload Evidence da Shopee): `ferramentas/tela - mega "<link>"` baixa o vídeo em `tmp/` (fase `agir`; precisa do MEGAcmd neste computador, o `pronto.py` diz se tem). Depois `encolher` se passar do limite, e `anexar`.
- Use o `link_envio` quando pedirem a embalagem ou a etiqueta, e o `link_abertura` quando pedirem como o produto chegou.

## 3. Pasta de entrada

`fotos e videos subir chamado/`, dentro da SUA pasta. É para o que uma pessoa precisa te entregar e não está no chamado: o vídeo da expedição, uma foto nova, um comprovante.

- **Como chega:** a pessoa anexa o arquivo no seu chat e diz o pedido. Salve na pasta de entrada com o pedido no começo do nome (`291234 video expedicao.mp4`). Arquivo sem pedido: pergunte antes de usar.
- `ferramentas/tela - entrada` lista o que há lá (nome, tamanho, data).
- A rodada não apaga essa pasta.

## Regras

- **Tamanho:** `ferramentas/tela - encolher "<arquivo>" 720` faz uma cópia menor em `tmp/` (se ainda for grande, 540; TikTok, 480: só .mp4, até uns 15 MB, e recusa sem avisar).
- **Anexar** só aceita arquivo de `tmp/` ou da pasta de entrada. Confira pelo print que o arquivo entrou antes de enviar.
- **Depois de enviado, com a prova na tela:** `ferramentas/tela - apagar "<arquivo>"` tira o arquivo da pasta de entrada, e o resumo diz que apagou. Não enviou, não apaga.
- **Fim da rodada:** apague o que baixou em `tmp/`. Foto e vídeo de cliente não ficam no computador.
- **Falta a prova:** não insista nem invente. `humano`, uma vez, dizendo qual prova falta, de qual pedido, e que a pessoa pode anexar no seu chat ou colar o link na linha da devolução.
- **Fase `olhar`:** valem `abrir.py provas`, `tela - entrada` e `tela - encolher`. `mega`, `apagar` e `anexar` só com `FASE.txt = agir`.
- Nunca mande à plataforma print ou vídeo com dado do comprador além do que a própria tela do caso já mostra.
