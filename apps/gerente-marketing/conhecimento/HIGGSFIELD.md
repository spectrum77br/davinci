# Higgsfield: como a equipe gera imagem e vídeo

Vale para o subagente de imagem, o de vídeo e o gerente. Escrito em 16/12/2026.

## Como é o acesso

- A equipe usa o **app do Higgsfield do OpenBot** (Loja › Higgsfield). Uma pessoa clica em Conectar e entra na conta **uma vez**, no navegador dela. A senha não fica em arquivo nenhum e nenhum agente a vê.
- Enquanto o app não estiver conectado, ninguém gera. Se a ferramenta responder que não está conectada, que a sessão venceu ou pedir login: **pare e avise o gerente**, que avisa o Marco. Não digite senha nem código, não tente entrar pelo site, não procure a senha em lugar nenhum.
- **Toda geração gasta crédito da conta**, na tabela normal, mesmo se o plano for ilimitado no site (está escrito na página do app). Por isso existe o caderno de créditos.

## A ordem, sempre

1. **Fase.** `python3 ~/OpenBot/Shared/davinci/marketing/ferramentas/fase.py`. Na fase planejar não se gera: só se consulta (saldo, modelos, estimativa).
2. **Modelo.** Veja a lista de modelos do app e o que cada um aceita hoje (duração, formato, imagem de partida, fala). A lista muda; não confie na memória.
3. **Estimativa.** Peça ao app o custo da geração antes de gerar.
4. **Caderno.** `python3 …/ferramentas/creditos.py pode <créditos>`. Se responder que não pode, pare.
5. **Referências.** Envie as fotos de `refs/` (personagem e produto) como referência. Só arquivo da pasta de produção.
6. **Gerar**, em vertical (9:16), e esperar terminar.
7. **Anotar.** `python3 …/ferramentas/creditos.py gastei <créditos cobrados de verdade> --quem imagem|video --modelo "<modelo>" --o-que "cena N" --producao "<pasta>"`. Anote também a geração que saiu ruim: o crédito foi gasto.
8. **Baixar** o resultado para a pasta de produção e conferir olhando (ver o seu PAPEL).

Se o crédito cobrado for diferente da estimativa, anote o cobrado e diga a diferença ao gerente.

## As ferramentas do app (nomes vistos em 16/12/2026; use o que o app listar)

| Para | Ferramenta |
|---|---|
| saldo da conta | `balance` |
| modelos e o que aceitam | `models_explore` |
| custo antes de gerar | `estimate_image_cost`, `estimate_video_cost` |
| enviar referência | `media_upload` |
| gerar | `generate_image`, `generate_video` |
| esperar e ver o resultado | `jobs_wait`, `show_generations` |

## O que ninguém da equipe faz no Higgsfield

- Comprar crédito, mudar de plano, mexer em assinatura, em membros ou em limites da conta.
- **Publicar por lá.** O app tem ferramentas de TikTok e de anúncios (Meta Ads): não conectar, não publicar, não preparar publicação. Quem posta é o robô do DaVinci.
- Criar voz ou personagem a partir de gravação ou foto de pessoa real. Voz e rosto, só os do elenco da casa, e voz só quando o gerente mandar.
- Apagar ou arquivar o que já existe na conta; mexer no que não foi a equipe que gerou.
- Alugar máquina, criar site, treinar modelo, ou qualquer coisa que não seja gerar imagem e vídeo para a ficha em mãos.
- Gerar em lote. Uma geração por vez, cada uma com o seu `pode` e o seu `gastei`.

## Se precisar do site (higgsfield.ai) no navegador

Só se o app não fizer algo que a ficha exige, e só com a ordem do gerente. O login no site é de uma pessoa: ela entra uma vez no navegador do agente e a sessão fica guardada. Página pedindo login: pare e avise. Os mesmos limites acima valem no site.

## Custo de referência

Pelo que as agências declararam nas entregas (ver `RETRATO-DE-HOJE.md`): de 55 a 66 créditos por vídeo com Wan e Seedance, cerca de 21 com Kling. É referência, não tabela: vale a estimativa do app na hora.
