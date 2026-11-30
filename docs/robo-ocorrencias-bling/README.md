# Ocorrências do Bling no Pedidos 2 (30/11/2026)

O DaVinci grava cada troca de situação que ele faz desde 29/11/2026 23:10. O que veio antes, e o que
alguém muda direto na tela do Bling, só as "Ocorrências" do Bling têm, e a API do Bling não as
entrega. Um leitor, num navegador logado no Bling e no DaVinci, lê as ocorrências pedido a pedido e
manda ao ERP, que só guarda e mostra em Pedidos 2 › Situações do pedido. Nada é alterado no Bling.

## Rotas do ERP (`https://app.hadken.com`, sessão do DaVinci, cabeçalho `X-ERP-Local: 1` no POST)

- `GET /api/erp-local/bling-ocorrencias/pendentes[?limite=N]` devolve
  `{"total": n, "pedidos": [{"numero", "bling_id"}]}`: pedidos dos últimos 45 dias nunca lidos, ou
  cuja situação mudou desde a leitura. Os que ainda estão em andamento vêm primeiro.
- `POST /api/erp-local/bling-ocorrencias` com
  `{"pedidos": [{"numero", "bling_id", "situacao_atual", "ocorrencias": [...]}]}`, até 400 pedidos
  por envio. Cada ocorrência vai como o Bling devolve: `id`, `data` (DD/MM/AAAA), `hora` (HH:MM),
  `ocorrencia`, `usuario`, `situacao: {id, nome}`. Responde `{"pedidos", "novas", "iguais"}`.
  Mandar de novo não duplica (a chave é o `id` da ocorrência).
- `GET /api/erp-local/store-sales/ocorrencias?numero=N`: o que a tela usa.

## Leitura no Bling (tela logada, só consulta)

`POST https://www.bling.com.br/services/vendas.server.php?f=listarOcorrenciasDaVenda`, formulário:
`xajax=#services\vendas\#listarOcorrenciasDaVenda`, `xajaxr=<agora em ms>`, `xajaxargs[]=<bling_id>`.
Resposta em JSON: `ocorrencias` (a mais nova primeiro), `venda.idSituacao`, `nomeUsuario`.

## Como rodar numa aba só

`window.name` atravessa a troca de site na mesma aba: é por ele que a lista e o resultado passam,
sem arquivo e sem copiar sessão.

1. Em `app.hadken.com`: `passo1_pendentes.js` (põe a lista em `window.name`).
2. Na mesma aba, em `www.bling.com.br/vendas.php`: `passo2_ler.js` (lê 4 por segundo, guarda o
   resultado em `window.name`; o andamento fica em `document.documentElement.dataset.ocLeitor`).
3. De volta a `app.hadken.com`: `passo3_enviar.js` (envia em lotes de 300 e limpa `window.name`).
