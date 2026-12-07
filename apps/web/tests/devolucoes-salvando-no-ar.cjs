// node tests/devolucoes-salvando-no-ar.cjs
// Salvamento lento da linha (lançamento no Bling) não pode parecer erro nem
// apagar o que foi digitado enquanto ele estava no ar.
//
// Caso 294247 (25/09): Condição = Usado → zXXXX. O PATCH levou 15,7 s (Bling
// devolvendo 429) e nesse tempo a linha mostrava só "não salvo" — a operadora
// achou que não tinha lançado, mas o z0340 foi criado com 1 unidade. E uma
// edição feita nesse meio-tempo era descartada (saveRow saía cedo com o save
// no ar) e a resposta ainda sobrescrevia a linha, apagando o texto da tela.
//
// Roda as funções REAIS da página, extraídas do <script setup>.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const pageFile = path.join(__dirname, '../pages/devolucoes-antigo.vue')
const page = parse(fs.readFileSync(pageFile, 'utf8'), { filename: pageFile })
assert.deepEqual(page.errors, [])
const src = page.descriptor.scriptSetup.content
const ast = ts.createSourceFile('devolucoes.ts', src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

function pick(name) {
  const node = ast.statements.find((n) => ts.isFunctionDeclaration(n) && n.name?.text === name)
  assert.ok(node, `a página ainda tem a função ${name}`)
  return src.slice(node.getStart(ast), node.getEnd())
}
function pickVar(name) {
  const node = ast.statements.find(
    (n) => ts.isVariableStatement(n) && n.declarationList.declarations.some((d) => d.name.text === name),
  )
  assert.ok(node, `a página ainda tem ${name}`)
  return src.slice(node.getStart(ast), node.getEnd())
}

const fonte = [
  'let _toastId = 0',
  pickVar('rowVersion'),
  pickVar('resaveRows'),
  pick('pushToast'),
  pick('dismissToast'),
  pick('markDirty'),
  pick('clearDirty'),
  pick('hasDirty'),
  pick('setSaving'),
  pick('isSaving'),
  pick('setRowText'),
  pick('linkEnvioInvalido'),
  pick('linkEnvioLegado'),
  // 07/12/2026 (M-596, acabamento): as respostas da janela só vão no PATCH junto com ela.
  pickVar('camposDaJanela'),
  pick('rowPatchPayload'),
  pick('applyStockModalFields'),
  // M-597: o PATCH passa pela janela "Devolver ao estoque" (a recusa dos campos volta para ela).
  pickVar('ESTOQUE_FECHADO'),
  pickVar('estoqueModal'),
  pickVar('CODIGOS_DO_NOVO'),
  pick('recusaDoNovo'),
  pick('destinoDaJanela'),
  pick('onEstoqueConfirm'),
  pick('comJanelaDoEstoque'),
  pick('saveRow'),
].join('\n\n')

// PATCH controlado pelo teste: cada chamada fica pendurada até `responder`.
function montar(linhaInicial) {
  const ctx = {
    toasts: { value: [] },
    dirtyRows: { value: new Set() },
    savingRows: { value: new Set() },
    linkEnvioTocado: { value: new Set() },
    items: { value: [linhaInicial] },
    canEdit: { value: true },
    error: { value: null },
    chamadas: [],
    stockToasts: [],
  }
  const api = (url, init) => new Promise((resolve, reject) => {
    ctx.chamadas.push({ url, body: JSON.parse(JSON.stringify(init.body)), responder: resolve, recusar: reject })
  })
  const nomes = [
    'window', 'toasts', 'dirtyRows', 'savingRows', 'linkEnvioTocado', 'items', 'canEdit', 'error', 'api',
    'linkRequired', 'linkEnvioRequired', 'linkEnvioNaoMegaRow', 'videoFraudeRequired', 'bloqueiaSave',
    'showTrocaMotivoToast', 'platNome', 'refreshTotals', 'showStockToast',
    'agendarConferencia', 'apiError', 'ref',
  ]
  const fns = new Function(...nomes, transpile(`${fonte}
return { saveRow, setRowText, markDirty, hasDirty, isSaving, estoqueModal, onEstoqueConfirm, applyStockModalFields, camposDaJanela };`))(
    { setTimeout: () => 0 },
    ctx.toasts, ctx.dirtyRows, ctx.savingRows, ctx.linkEnvioTocado, ctx.items, ctx.canEdit, ctx.error, api,
    () => false, () => false, () => null, () => false,
    (msg) => { throw new Error(`save barrado: ${msg}`) },
    () => {}, () => '', async () => {},
    (sr) => ctx.stockToasts.push(sr),
    () => {}, (e) => String(e), (v) => ({ value: v }),
  )
  return { ctx, ...fns }
}

const tick = () => new Promise((r) => setImmediate(r))

function linha(extra) {
  return {
    id: 'row-294247',
    sku: 'dg011.pi',
    pedido_bling: '294247',
    cliente: 'Paulino',
    motivo_devolucao: 'Dano funcional / Não funciona',
    condicao_produto: 'Usado',
    link_abertura: 'https://drive.google.com/x',
    link_envio: null,
    custo_produto: null,
    custo_manutencao: 120,
    reembolso: true,
    tecnico: null,
    devolver_estoque: true,
    observacao: null,
    quantidade: 1,
    troca_sku: null,
    troca_condicao: null,
    estoque_suffix: null,
    manutencao_destino: null,
    estoque_destino_sku: null,
    estoque_nova_tag: '-',
    ...extra,
  }
}

async function main() {
  // 1) Save de estoque demorado: "salvando…" + aviso fixo enquanto está no ar;
  //    na resposta o aviso some, a linha fica salva e o resultado do Bling aparece.
  {
    const { ctx, saveRow, markDirty, hasDirty, isSaving } = montar(linha())
    const row = ctx.items.value[0]
    markDirty(row.id)
    const salvando = saveRow(row, { estoque: true })
    await tick()
    assert.equal(ctx.chamadas.length, 1, 'mandou o PATCH')
    assert.equal(isSaving(row.id), true, 'linha em "salvando…" enquanto o PATCH está no ar')
    assert.equal(ctx.toasts.value.length, 1)
    assert.equal(ctx.toasts.value[0].kind, 'info')
    assert.match(ctx.toasts.value[0].title, /Bling/)
    ctx.chamadas[0].responder({ ...linha(), cliente: null, bling_stock_result: { ok: true, action: 'product_created_usado' } })
    await salvando
    assert.equal(isSaving(row.id), false)
    assert.equal(hasDirty(row.id), false, 'salvo: sai o "não salvo"')
    assert.equal(ctx.toasts.value.length, 0, 'aviso de "Atualizando…" some com a resposta')
    assert.equal(ctx.stockToasts.length, 1, 'mostra o resultado do Bling')
    assert.equal(ctx.items.value[0].cliente, 'Paulino', 'cliente da listagem preservado')
  }

  // 2) Edição durante o PATCH: o texto digitado não some com a resposta e é
  //    salvo logo em seguida (antes o segundo save era descartado).
  {
    const { ctx, saveRow, setRowText, markDirty, hasDirty } = montar(linha())
    const row = ctx.items.value[0]
    markDirty(row.id)
    const salvando = saveRow(row, { estoque: true })
    await tick()
    setRowText(row, 'observacao', 'tela trincada')
    const segundo = saveRow(row) // blur do campo Observação com o save no ar
    await segundo
    assert.equal(ctx.chamadas.length, 1, 'não manda PATCH em paralelo')
    ctx.chamadas[0].responder({ ...linha(), observacao: null })
    await tick()
    assert.equal(ctx.items.value[0].observacao, 'tela trincada', 'a resposta não apaga o que foi digitado')
    assert.equal(ctx.chamadas.length, 2, 'salva a edição logo depois')
    assert.equal(ctx.chamadas[1].body.observacao, 'tela trincada')
    assert.equal(hasDirty(row.id), true, 'segue "não salvo" até o segundo PATCH responder')
    ctx.chamadas[1].responder({ ...linha(), observacao: 'tela trincada' })
    await salvando
    assert.equal(hasDirty(row.id), false)
    assert.equal(ctx.items.value[0].observacao, 'tela trincada')
  }

  // 3) Save comum (sem estoque) não mostra o aviso do Bling.
  {
    const { ctx, saveRow, markDirty } = montar(linha())
    const row = ctx.items.value[0]
    markDirty(row.id)
    const salvando = saveRow(row)
    await tick()
    assert.equal(ctx.toasts.value.length, 0)
    ctx.chamadas[0].responder(linha())
    await salvando
  }

  // 4) M-597: "Criar novo" recusado pelo servidor (422 dos campos do produto novo): a janela,
  //    que esperava aberta, recebe a recusa; confirmar de novo reenvia o PATCH com as respostas
  //    novas e, salvo, a janela fecha. O aviso do Bling sai enquanto a pessoa responde.
  {
    const { ctx, saveRow, markDirty, hasDirty, estoqueModal, onEstoqueConfirm, applyStockModalFields, camposDaJanela } = montar(linha({ estoque_novo_campos: null }))
    const row = ctx.items.value[0]
    markDirty(row.id)
    estoqueModal.value = { ...estoqueModal.value, open: true, sku: 'dg011.pi', condicao: 'Usado', enviando: true, seq: 7 }
    // a janela respondeu (sem campos): é o que vai no PATCH
    applyStockModalFields(row, { troca_sku: null, troca_condicao: null, estoque_suffix: null, manutencao_destino: null, estoque_destino_sku: null, estoque_nova_tag: '-', estoque_novo_campos: null })
    const salvando = saveRow(row, { estoque: true, janela: true })
    await tick()
    assert.equal(ctx.chamadas[0].body.estoque_novo_campos, null)
    ctx.chamadas[0].recusar(Object.assign(new Error('422'), { data: { detail: { code: 'falta_preencher', message: 'Falta preencher: Cor. Nada foi criado.', faltam: ['Cor'] } } }))
    await tick()
    assert.equal(estoqueModal.value.open, true, 'a janela continua aberta')
    assert.equal(estoqueModal.value.enviando, false)
    assert.equal(estoqueModal.value.recusa.message, 'Falta preencher: Cor. Nada foi criado.')
    assert.equal(ctx.toasts.value.length, 0, 'sem o aviso do Bling enquanto a pessoa responde')
    onEstoqueConfirm({ nova_tag: '-', campos: { cor_id: 'cor-preto' } })
    assert.equal(estoqueModal.value.enviando, true, 'confirmou: a janela volta a esperar o servidor')
    await tick()
    assert.equal(ctx.chamadas.length, 2, 'reenviou')
    assert.deepEqual(ctx.chamadas[1].body.estoque_novo_campos, { cor_id: 'cor-preto' })
    assert.equal(ctx.chamadas[1].body.estoque_nova_tag, '-')
    ctx.chamadas[1].responder({ ...linha(), estoque_novo_campos: { cor_id: 'cor-preto' } })
    await salvando
    assert.equal(hasDirty(row.id), false)
    assert.equal(estoqueModal.value.open, false, 'salvo: a janela fecha')
    assert.equal(camposDaJanela.has(row.id), false, 'as respostas chegaram ao servidor: saem da fila')
    // save comum (blur de outro campo) com a janela esperando: não mexe nela
    markDirty(row.id)
    estoqueModal.value = { ...estoqueModal.value, open: true, enviando: true, seq: 8 }
    const comum = saveRow(row)
    await tick()
    assert.ok(!('estoque_novo_campos' in ctx.chamadas[2].body), 'o save comum não reenvia as respostas da janela')
    ctx.chamadas[2].recusar(Object.assign(new Error('422'), { data: { detail: { code: 'falta_preencher', message: 'x', faltam: ['Cor'] } } }))
    await assert.rejects(comum, /save barrado/, 'o erro segue o caminho de sempre')
    assert.equal(estoqueModal.value.recusa, null, 'a recusa de outro save não vai para a janela')
    assert.deepEqual([estoqueModal.value.open, estoqueModal.value.enviando], [true, true], 'nem a fecha')
  }

  // 6) M-596 (acabamento, 07/12/2026): a linha já tem respostas guardadas (de uma janela antiga);
  //    um save comum (Observação) não as manda de novo — senão o servidor as tomaria por uma
  //    resposta nova da janela. Só a janela manda; e, se o PATCH dela falha, elas continuam na fila.
  {
    const { ctx, saveRow, markDirty, setRowText, applyStockModalFields, camposDaJanela } = montar(linha({ estoque_novo_campos: { cor_id: 'cor-azul' } }))
    const row = ctx.items.value[0]
    markDirty(row.id)
    setRowText(row, 'observacao', 'caixa amassada')
    const comum = saveRow(row)
    await tick()
    assert.ok(!('estoque_novo_campos' in ctx.chamadas[0].body), 'sem a janela, sem estoque_novo_campos')
    assert.equal(ctx.chamadas[0].body.observacao, 'caixa amassada')
    ctx.chamadas[0].responder(linha({ estoque_novo_campos: { cor_id: 'cor-azul' }, observacao: 'caixa amassada' }))
    await comum
    const r2 = ctx.items.value[0]
    applyStockModalFields(r2, { troca_sku: null, troca_condicao: null, estoque_suffix: null, manutencao_destino: null, estoque_destino_sku: null, estoque_nova_tag: '-', estoque_novo_campos: { cor_id: 'cor-preto' } })
    markDirty(r2.id)
    const comJanela = saveRow(r2, { estoque: true })
    await tick()
    assert.deepEqual(ctx.chamadas[1].body.estoque_novo_campos, { cor_id: 'cor-preto' }, 'com a janela, vão as respostas dela')
    ctx.chamadas[1].recusar(Object.assign(new Error('500'), { data: { detail: 'erro' } }))
    await assert.rejects(comJanela, /save barrado/)
    assert.deepEqual(camposDaJanela.get(r2.id), { cor_id: 'cor-preto' }, 'falhou: as respostas seguem esperando o próximo save')
  }

  // 5) M-596 (revisão, 07/12/2026): o produto novo nasceu e o ERP recusou a Categoria: o aviso
  //    verde fica na tela até a pessoa fechar (como o da Tag de envio); o de sempre fecha sozinho.
  {
    const tempos = []
    const toasts = { value: [] }
    const { showStockToast } = new Function(
      'window', 'toasts', 'tentandoSozinho', 'fecharAvisoConferindo', 'avisoConferindo',
      transpile(`let _toastId = 0\n\n${pick('pushToast')}\n\n${pick('showStockToast')}\nreturn { showStockToast };`),
    )({ setTimeout: (_fn, ms) => { tempos.push(ms); return 0 } }, toasts, () => false, () => {}, new Map())
    const categoria = 'Produto z2841 criado · +1 unidade(s). A Categoria Mala não entrou no ERP (Categoria ou categoria superior inativa.): Escolha a Categoria de z2841 no Produtos 2.'
    showStockToast({ ok: true, action: 'product_created_avulso', sku: 'z2841', message: categoria })
    assert.deepEqual(tempos, [], 'o aviso da Categoria fica')
    showStockToast({ ok: true, action: 'product_created_avulso', sku: 'z2842', message: 'Produto z2842 criado · +1 unidade(s)' })
    assert.deepEqual(tempos, [6000], 'o de sempre fecha sozinho')
    assert.deepEqual(toasts.value.map((t) => [t.kind, t.lines[0]]), [['success', categoria], ['success', 'Produto z2842 criado · +1 unidade(s)']])
  }

  console.log('ok devolucoes-salvando-no-ar (6 casos)')
}

main().catch((e) => { console.error(e); process.exit(1) })
