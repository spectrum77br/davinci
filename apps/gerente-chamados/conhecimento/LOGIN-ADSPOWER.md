# Entrar nas contas pelo AdsPower

## Como o login funciona

Cada loja tem um **perfil** no AdsPower: um navegador separado que guarda a sessão da loja. Entrar na conta é abrir o perfil certo. **Ninguém digita usuário, senha ou código**: se a loja pedir, a sessão caiu e quem refaz o login é uma pessoa.

O computador do OpenBot não é o da IA de Chamado (Marco, 14/12/2026). As ferramentas de tela ficam junto das outras, em `ferramentas/` (`adspower.py`, `tela`, `tela_fase.py`, `tela.mjs`), e guardam `tmp/` e `estado/` na pasta do agente (`DAVINCI_CEREBRO_DIR`). Enquanto a IA de Chamado estiver ligada no outro computador, o mesmo perfil pode estar aberto lá: se o AdsPower recusar a abertura, é `erro` ou `perfil_em_uso`, e a regra é não insistir.

O AdsPower precisa estar aberto no computador. Ele atende em `http://local.adspower.net:50325` (uma chamada por segundo).

## O comando

```
python3 ferramentas/entrar.py --conta "Shopee Vita" --plataforma shopee
```

Sai uma linha de JSON com `situacao`:

| Situação | O que significa | O que fazer |
|---|---|---|
| `entrou` | Perfil aberto e loja logada. Vem o `perfil` para usar no `tela`. | Trabalhar: `ferramentas/tela <perfil> texto 3000`, `foto tmp/p.png`… |
| `login_caiu` | A loja mandou para a página de login. | Não tentar. Pular a loja, anotar "login caído" e tentar na próxima rodada. No resumo, pedir o login a uma pessoa **uma vez por dia**. |
| `captcha` | Desafio na tela. | Regra de CAPTCHA do `MANUAL-DO-GERENTE.md` (o que o Eduardo liberou em 07/12/2026). Quebra-cabeça: parar a loja. |
| `perfil_em_uso` | Outra pessoa ou outro robô está com o perfil aberto. | Não mexer. Pular e marcar retorno em 2 horas. Duas rodadas seguidas: avisar uma pessoa, uma vez. |
| `perfil_incerto` | Mais de um perfil serve, ou nenhum. | Não adivinhar. `humano` com os candidatos. |
| `nao_mexer` | Perfil da lista que o Eduardo mandou não abrir. | Não abrir. Os casos dessa loja ficam com pessoa. |
| `fora_da_fase` | O `FASE.txt` está em `ler`: o gerente ainda não abre loja. | Não abrir. Trabalhar pelo DaVinci. |
| `erro` | AdsPower fechado ou outro defeito. | Anotar e seguir com os casos que não precisam de tela. |

No fim: `python3 ferramentas/entrar.py --sair <perfil>`. Ele só fecha perfil que ele mesmo abriu.

## Como o perfil é achado

`entrar.py` usa o `adspower.py achar` da IA de Chamado:

- Nome do perfil no formato "Loja - Plataforma" ("Vita - Shopee", "Marquezini - Mercado Livre").
- Prefere os grupos de operação ("Lojas" e "Equipe 1 - …") às cópias da Contabilidade.
- Apelidos: zorvex = zortex; na Shopee, jlas = atlas e kia = fiore; Shopee Marquezini = perfil 160 (Mega - Shopee).
- Confiança baixa (dois perfis empatados): não abre.

Conferido em 14/12/2026 no Mac do Marco, só a busca, sem abrir perfil: Vita Shopee 128, Marquezini ML 70, Inova TikTok 121, KFA Amazon 135, Atv Shopee 136, Fiore ML 208, Barbosa Temu 115. Os números podem ser outros no computador do OpenBot: vale o que o `achar` devolver lá.

## Regras da tela

- **Fase 0**: não abrir perfil (a leitura vem do DaVinci). **Fase 1**: só olhar (`ir`, `texto`, `foto`, `estado`). **Fase 2 em diante**: `clicar`, `escrever`, `anexar`.
- Uma loja por vez. Fechar o perfil antes de abrir o próximo.
- Não usar a tela dos 25 aos 35 minutos de cada hora (robô de anúncios).
- Só mexer em perfil que você abriu. Perfil aberto por outro é de outro.
- Os perfis do AdsPower são as sessões das lojas: nunca apagar perfil, cache ou cookie.
- Perfis que não se abrem: a lista do `MANUAL-DO-GERENTE.md` (em 13/12/2026: 44, 124, 135 e 150). **O 135 (KFA Amazon) o Marco liberou para chamados em 14/12/2026**; os outros três continuam fechados. A lista está repetida no topo do `entrar.py`; mudou lá, mudar aqui.
- Login da Temu dura no máximo 24 horas: `login_caiu` nela é rotina, não defeito.
- No TikTok, uma abertura de perfil por loja por dia.

## Onde cada plataforma começa

| Plataforma | Página |
|---|---|
| Mercado Livre | `https://www.mercadolivre.com.br/minhas-consultas` |
| Shopee | `https://seller.shopee.com.br/portal/sale/returnrefundcancel` |
| TikTok | `https://seller-br.tiktok.com/` (devoluções pelo menu) |
| Amazon | `https://sellercentral.amazon.com.br/safet-claims` |
| Temu | `https://br.seller.temu.com/return-refund-list.html` |

Para ir direto a um caso, passe `--url` com o endereço do chamado (`chamado_url` do caso).

## O que ainda não foi testado

`entrar.py` foi testado sem rede (a leitura do endereço final e os avisos). **Não foi rodado contra um perfil de verdade**: o primeiro uso é com uma pessoa olhando.
