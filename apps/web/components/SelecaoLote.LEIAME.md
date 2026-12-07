# Peça comum do incluir/excluir vários (M-550)

O padrão do dono (regra 18): sem coluna Ações; caixinha na frente de cada linha (ou no canto do
cartão); "+ Incluir" na barra; à direita **Selecionar todos | extras | lixeira | "N cores · N
selecionadas" ×**; editar = clicar na linha. Modelos no ar: Estoque › Produtos
(`erp_local/static/product-list.js`, `productSelectionTools`) e Pedidos transições (M-543).

| Arquivo | O que é |
|---|---|
| `composables/useSelecaoLote.ts` | a lógica: seleção, contador, janela, ação, resultado |
| `components/SelecaoLoteBarra.vue` | a barra da direita + a janela "Excluir selecionados" (no `<body>`) |
| `components/SelecaoLoteCaixa.vue` | a caixinha da linha, do item de lista ou do canto do cartão |
| `components/SelecaoLoteResultado.vue` | o aviso do fim: "2 excluídas; 1 recusada:" + motivos |
| `apps/api/app/services/excluir_varios.py` | o contrato da rota de lote (`responder_lote`) |
| `tests/selecao-lote.cjs`, `apps/api/tests/test_excluir_varios.py` | os testes da peça |

O **"+ Incluir"** é da tela (botão branco `btn btn-sm h-7 py-0` depois do Atualizar), não da peça.

## 1. Na tela

```vue
<script setup lang="ts">
import { useSelecaoLote, rotaDeLote } from '~/composables/useSelecaoLote'
const { api } = useApi()
const isAdmin = useIsAdmin()

// As linhas VISÍVEIS (busca, filtro, sub-aba e página de agora).
const visiveis = computed(() => cores.value.filter(passaNoFiltro))
const rota = rotaDeLote<Cor>({ api, url: '/api/produto-cadastros/excluir-varios', idDe: (c) => c.id,
  corpo: () => ({ tipo_id: tipoAtual.value }) })

const selecao = useSelecaoLote<Cor>({
  itens: visiveis,
  idDe: (c) => c.id,
  nomeDe: (c) => c.nome,
  singular: 'cor', plural: 'cores', genero: 'a',      // "29 cores · 0 selecionadas"
  total: () => visiveis.value.length,                  // padrão: as visíveis
  limparAo: [busca, filtro, subAba, pagina],           // o que a pessoa troca limpa a seleção
  excluir: {
    pode: isAdmin, dica: 'Só administrador',           // sem ela: lixeira e caixinhas desligadas
    detalhe: rota.detalhe,                             // opcional: "em uso em 3 produtos"
    lote: rota.lote,
    frase: (l) => `${l.length} cores serão excluídas.`, // opcional
  },
  aoTerminar: () => load(),                            // a releitura NÃO limpa os recusados
})
async function atualizar() { selecao.limpar(); await load() }  // o Atualizar limpa
</script>

<template>
  <CadastrosTopo>
    <CadastrosSubAbas />
    <template #barra>
      <!-- Layout | Excel | Atualizar | + Incluir (da tela) -->
      <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_72rem))]">
        <template #janela="{ itens, detalhes }"><!-- avisos de hoje, menu, campo --></template>
      </SelecaoLoteBarra>
    </template>
  </CadastrosTopo>
  <SelecaoLoteResultado :selecao="selecao" class="max-w-6xl" />
  <table class="tabela-padrao …">
    <colgroup><col class="w-8" data-coluna="selecao" /> …</colgroup>
    <thead><tr><th class="px-2 py-2" aria-label="Seleção"></th> …</tr></thead>
    <tbody>
      <tr v-for="c in visiveis" :key="c.id" class="h-8 cursor-pointer" @click="editar(c)">
        <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
          <SelecaoLoteCaixa :selecao="selecao" :item="c" />
        </td>
        …
      </tr>
    </tbody>
  </table>
</template>
```

Cartões: o cartão com `relative` e `<SelecaoLoteCaixa :selecao="selecao" :item="c" canto />` (canto
de cima à esquerda). Lista: a caixinha antes do texto do item. A caixinha só marca: o clique nela
não abre a edição.

### Opções de `useSelecaoLote`

| Opção | Para quê |
|---|---|
| `itens` | as linhas visíveis (ref, computed ou função) — nunca vai ao servidor linha fora delas |
| `idDe`, `nomeDe` | o id (vai ao servidor em texto) e o nome (janela e recusados; ex. `"Shopee · Barbosa"`) |
| `singular`, `plural`, `genero` | o contador e o resultado: `'a'` → "selecionadas", "excluídas" |
| `total` | o N do contador com a busca/filtro de agora (padrão: as visíveis) |
| `limparAo` | refs que a pessoa troca (busca, filtro, aba, sub-aba, página). Não ponha a lista |
| `guardarEntrePaginas` | como o Estoque: a marcada escondida continua marcada, conta e vai na janela (tire a página/filtro do `limparAo`) |
| `podeMarcar` | quem marca, se não for "pode excluir ou algum extra" (ex. Operação › Produtos) |
| `excluir` | a lixeira (`AcaoLote` sem `chave`; `rotulo` padrão "Excluir") |
| `extras` | os botões ao lado: lista, ou função que troca com a aba (`() => inativas.value ? [ativar] : [inativar]`) |
| `aoTerminar` | a releitura depois da ação |

### `AcaoLote` (a lixeira e cada extra)

| Campo | Padrão / uso |
|---|---|
| `chave`, `rotulo` | `'arquivar'`, `'Arquivar'` (o botão; o título "Arquivar selecionadas") |
| `pode`, `dica` | a permissão de hoje (ref/função) e a dica de hoje ("Só administrador") |
| `titulo`, `frase(itens, detalhes)`, `lista` | a janela; `lista: false` se a frase já diz os nomes |
| `botao`, `verbo`, `andando` | "Excluir"; o resultado vem do rótulo (Arquivar → "arquivadas", Desabilitar → "desabilitados"); troque com `verbo: 'removid'` |
| `detalhe(itens)` | opcional: `{ id: 'em uso em 3 produtos' }` ou `{ id: { texto, …dados da tela } }`. Com ele, o botão só liga quando chega |
| `podeConfirmar()` | a condição extra da tela (campo EXCLUIR preenchido, situação escolhida) |
| `aoAbrir(itens)` | zera o campo/menu da tela a cada janela nova |
| `lote(ids, ctx)` | a rota de lote (`rotaDeLote(...).lote`) |
| `umPorUm(item, { detalhe, detalheVisto })` | sem rota de lote: a ação de hoje de UM item; erro = recusa; `{ nota }` = feito com nota |
| `executar(itens, ctx)` | a tela faz tudo (ex. um pedido por grupo) e devolve a resposta do contrato |
| `andamento` | "Excluindo 2 de 5…" (item por item; no `executar`, `ctx.aoAndar(n, total)`) |

A confirmação extra por item de hoje (ex. "tag em uso: confirmar") **só** vale para o item cujo
detalhe a janela mostrou: no lote vai `confirmados` (o `rotaDeLote` manda sozinho); no item por item,
`detalheVisto`. Nunca por padrão.

Até 1.000 de uma vez: acima, a janela avisa e o botão não liga (e o servidor recusa todos).

## 2. No servidor (a rota de lote)

```python
from app.services.excluir_varios import LoteIn, id_uuid, responder_lote

@router.post("/excluir-varios")
async def excluir_varios_cadastros(
    body: LoteIn,                                       # ids, confirmados, so_conferir
    _admin: Annotated[User, Depends(require_admin)],    # a MESMA permissão do DELETE de hoje
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict:
    async def conferir_um(id_: str) -> str:             # só lê: o detalhe da janela
        cad = await _cadastro(session, id_uuid(id_))   # inexistente/não-UUID → "Não encontrado."
        uso = await _uso(await _tipo(session, cad.tipo_id), cad.nome, session, cad.id)
        return f"em uso em {uso.produtos} produtos" if uso.produtos else "sem uso"

    async def fazer_um(id_: str) -> None:               # a exclusão de UM item de hoje
        await _excluir_um(session, id_uuid(id_), confirmar=body.confirmado(id_))

    return await responder_lote(
        body, fazer_um=fazer_um, conferir_um=conferir_um, sessao=session,
        nomes=lambda ids: _nomes(session, ids),
    )
```

- Cada id passa pela MESMA conferência da exclusão de um item de hoje (tipo/tela certos, uso,
  travas, permissão): o que hoje é recusado continua recusado. Tire a exclusão de hoje do `DELETE`
  para uma função e chame dos dois lados.
- Recusa = `HTTPException` (o motivo é `detail.mensagem`/`message`, o texto, ou a frase do código).
  `fazer_um` que devolve texto = feito com nota ("já estava inativa", "não encontrada").
- Com `sessao`: commit por item que passou, rollback em cada recusa/erro — o item sai inteiro ou não
  sai; os outros seguem. Histórico/Auditoria: o gatilho marca cada transação da pessoa, então fica
  igual ao de hoje (não registre nada a mais).
- Resposta: `{"excluidos": [ids], "recusados": [{id, nome, motivo}], "notas": [...]}`; nos extras,
  `chave="arquivados"` (a peça lê qualquer chave). `so_conferir`: `{"detalhes": {...}, "recusados"}`,
  com rollback no fim.
- Sem rota de lote ainda: use `umPorUm` na tela com o `DELETE` de hoje (mesmo resultado).

## 3. Testes de cada tela (o mínimo)

(a) contador "N plural · 0 selecionad(o/a)s"; marcar 1 → "1 selecionad(o/a)" e ×; × limpa;
(b) sem marcadas, lixeira e extras desligados; (c) trocar busca/filtro/sub-aba e Atualizar limpam;
(d) lote com 2 que passam e 1 recusado: "2 excluíd(o/a)s", o recusado com motivo e marcado;
(e) 1.001 ids → a rota recusa tudo; (f) detalhe/campo: o botão só liga depois; (g) sem permissão:
desligado com a dica, e a rota recusa. Só com linhas criadas e apagadas pelo próprio teste.
