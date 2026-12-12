// Run from apps/web: node tests/pricing-clique-envia.cjs
// Tabela de Preços — M-197 (30/11/2026): sai o aviãozinho; clicar no número
// envia o preço ao marketplace, com uma pergunta da tela antes (Cancelar |
// Enviar), só para quem pode enviar. Executa as funções e computeds reais da
// página (sem API nem DOM, com um pushCell de mentira que conta os envios),
// confere o template e compila o SFC inteiro.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (t) => {
  const out = ts.transpileModule(t, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const texto = (nome) => {
  // "watch(x," = a chamada de primeiro nível que começa assim (os vigias da página).
  const st = nome.startsWith('watch(')
    ? source.statements.find((s) => ts.isExpressionStatement(s) && s.getText(source).startsWith(nome))
    : source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
      || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe na página`)
  return st.getText(source)
}
const temDeclaracao = (nome) => source.statements.some((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
  || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
// M-335: a lista das variações da pergunta vem de lib/cartaoVermelho.ts.
const L = {}
new Function('exports', 'require', ts.transpileModule(fs.readFileSync(path.resolve(__dirname, '../lib/cartaoVermelho.ts'), 'utf8'), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText)(L, () => { throw new Error('lib/cartaoVermelho.ts não importa nada') })
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
// `watch` de mentira: guarda o callback e roda quando o teste pede (vigiar()).
let vigias = []
const watch = (fonte, fn) => { vigias.push([fonte, fn]) }
const vigiar = (lista) => { for (const [fonte, fn] of lista) fn(typeof fonte === 'function' ? fonte() : fonte.value) }
function modulo(nomes, ctx, expor) {
  const chaves = ['ref', 'computed', 'watch', ...Object.keys(ctx)]
  const corpo = nomes.map((n) => js(texto(n))).join('\n')
  return new Function(...chaves, `${corpo}\nreturn { ${expor.join(', ')} }`)(ref, computed, watch, ...Object.values(ctx))
}

// Celular: a linha do exemplo do pedido e três contas.
const KIA = { id: 'kia', name: 'kia', platform: 'amazon', listing_type: null, canal: 'kit', kit_number: 1 }
const ATLAS = { id: 'atlas-c', name: 'atlas', platform: 'mercadolivre', listing_type: 'ml classico', canal: 'kit', kit_number: 1 }
const CAT = { id: 'cat', name: 'atlas catálogo', platform: 'mercadolivre', listing_type: 'ml classico', canal: 'catalogo', conta_base_id: 'atlas-c', kit_number: 1 }
const C2 = { id: 'c2', name: 'Oukitel C2 4.256 AVULSO', sku: 'dg1000,dg1033' }
const A17 = { id: 'a17', name: 'uranyx A17 pro max 12.128', sku: 'dg052' }
const celula = (prod, acc, extra = {}) => ({
  pricing_product_id: prod.id, pricing_account_id: acc.id, price: '998.00', source: 'computed', cell_status: 'auto', ...extra,
})

// `resposta(c)`: o que o servidor devolve ao pushCell de mentira (padrão: ok,
// com o preço da célula — o servidor recalcula e, com a grade em dia, dá o mesmo).
// M-335: `conferidas` = a última conferência das células; `admin` = isAdmin.
function montar({ pode = true, celulas, resposta, conferidas = [], admin = false } = {}) {
  vigias = []
  const enviados = []
  const avisos = []
  const pushing = ref(false)
  const lastPushResults = ref([])
  const cellMap = new Map((celulas ?? [
    celula(C2, KIA),
    celula(C2, ATLAS, { price: '1049.00' }),
    celula(C2, CAT, { price: '1010.00', catalogo: { bloqueio: 'sem_anuncio', texto: 'Sem anúncio', anuncios: [] } }),
    celula(A17, KIA, { price: null, source: 'missing_inputs' }),
    celula(A17, ATLAS, { cell_status: 'NA' }),
    celula(A17, CAT, { source: 'disabled' }),
  ]).map((c) => [`${c.pricing_product_id}::${c.pricing_account_id}`, c]))
  const ctx = {
    // M-768: os nomes das plataformas vêm do cadastro (dublê com as 11 de hoje).
    ...require('./plataformas-vendas-duble.cjs').vendas(),
    podeEnviarPreco: ref(pode),
    pushing,
    cellOf: (p, a) => cellMap.get(`${p}::${a}`),
    editing: ref(null), editValue: ref(''), parseDec: Number, computePrice: () => null,
    filteredGridProducts: ref([C2, A17]),
    gridAccounts: ref([KIA, ATLAS, CAT]),
    accounts: ref([]),
    grid: ref({ accounts: [KIA, ATLAS, CAT] }),
    // O pushCell de verdade liga o `pushing` antes de esperar o servidor e
    // grava a resposta em lastPushResults; o de mentira também.
    pushCell: async (c) => {
      pushing.value = true
      enviados.push(`${c.pricing_product_id}::${c.pricing_account_id}`)
      lastPushResults.value = resposta ? resposta(c) : [{
        pricing_product_id: c.pricing_product_id, pricing_account_id: c.pricing_account_id, ok: true, code: 'ok', price: c.price,
      }]
    },
    lastPushResults,
    toast: { warning: (...a) => avisos.push(a) },
    conferenciaPorCelula: ref(new Map(conferidas.map((c) => [`${c.pricing_product_id}::${c.pricing_account_id}`, c]))),
    isAdmin: ref(admin),
    variacoesDaPergunta: L.variacoesDaPergunta,
  }
  const m = modulo(
    ['PLATFORMS', 'platformLabel', 'ehCatalogo', 'contasPorId', 'contaBase', 'contaParametros', 'nomeColuna', 'tipoDe',
      'chavePlataforma', 'rotuloPlataforma', 'grupoDaConta', 'agruparContas', 'accountGroups', 'cellLabel', 'liveCellLabel', 'catalogoBloqueado',
      'ROTULOS_SEM_PRECO', 'numeroEnviavel', 'perguntaEnvio', 'grupoPorConta', 'perguntaEnvioInfo', 'perguntaAbertaEm',
      'abrirPerguntaEnvio', 'fecharPerguntaEnvio', 'aoMudarPerguntaEnvio', 'fechouClicandoFora', 'aoInteragirForaDaPergunta',
      'aoFecharPerguntaFoco', 'ultimaAncoraEnvio', 'watch(perguntaEnvioInfo,', 'variacoesDaCelula', 'perguntaVariacoes',
      'watch(perguntaEnvio,', ...['avisarSePrecoMudou'].filter(temDeclaracao), 'confirmarEnvio'],
    ctx,
    ['numeroEnviavel', 'perguntaEnvio', 'perguntaEnvioInfo', 'perguntaAbertaEm', 'abrirPerguntaEnvio', 'fecharPerguntaEnvio',
      'aoMudarPerguntaEnvio', 'aoInteragirForaDaPergunta', 'aoFecharPerguntaFoco', 'confirmarEnvio', 'perguntaVariacoes'],
  )
  return { ...m, enviados, avisos, pushing, ctx, cellMap, vigias }
}
const clique = (el = {}) => ({ currentTarget: el })

// ---------- 1) quando o número é clicável
{
  const t = montar()
  assert.equal(t.numeroEnviavel(C2, KIA), true, 'pode enviar, há preço, conta de kit')
  assert.equal(t.numeroEnviavel(C2, ATLAS), true)
  assert.equal(t.numeroEnviavel(C2, CAT), false, 'catálogo bloqueado: o número fica texto')
  assert.equal(t.numeroEnviavel(A17, KIA), false, 'sem preço ("—"): hoje não havia aviãozinho, continua texto')
  assert.equal(t.numeroEnviavel(A17, ATLAS), false, 'NA')
  assert.equal(t.numeroEnviavel(A17, CAT), false, '∅ (desligada)')
  assert.equal(t.numeroEnviavel({ id: 'nada' }, KIA), false, 'sem célula')
  const sv = montar({ celulas: [celula(C2, KIA, { cell_status: 'SV' })] })
  assert.equal(sv.numeroEnviavel(C2, KIA), false, 'SV')
  // Quem não pode enviar (tabela_precos editar): nunca clicável.
  const leitor = montar({ pode: false })
  assert.equal(leitor.numeroEnviavel(C2, KIA), false)
  leitor.abrirPerguntaEnvio(C2, KIA, clique())
  assert.equal(leitor.perguntaEnvio.value, null, 'sem permissão não abre a pergunta')
  console.log('pricing-clique-envia: quando é clicável ok')
}

// ---------- 2) a pergunta: abre no clique, texto do pedido, uma por vez
{
  const t = montar()
  const num = { id: 'n1' }
  t.abrirPerguntaEnvio(C2, KIA, clique(num))
  assert.deepEqual({ ...t.perguntaEnvio.value }, { prodId: 'c2', accId: 'kia', ancora: num })
  assert.deepEqual(t.perguntaEnvioInfo.value, {
    preco: '998', conta: 'kia', plataforma: 'Amazon', produto: 'Oukitel C2 4.256 AVULSO', grupo: 'Amazon kit 1',
  }, '"Enviar 998 para kia (Amazon)?" e "Oukitel C2 4.256 AVULSO · Amazon kit 1"')
  assert.equal(t.perguntaAbertaEm('c2', 'kia'), true, 'anel azul no número')
  assert.equal(t.perguntaAbertaEm('c2', 'atlas-c'), false)
  // Outro número: fecha a primeira e abre a nova.
  t.abrirPerguntaEnvio(C2, ATLAS, clique({ id: 'n2' }))
  assert.equal(t.perguntaEnvio.value.accId, 'atlas-c')
  assert.equal(t.perguntaAbertaEm('c2', 'kia'), false)
  assert.equal(t.perguntaEnvioInfo.value.plataforma, 'ml classico')
  assert.equal(t.perguntaEnvioInfo.value.grupo, 'ML kit 1')
  assert.equal(t.enviados.length, 0, 'abrir a pergunta não envia nada')
  // Clicar em outro número não é "clicar fora" (não fecha antes de trocar); o resto é.
  let prevenido = false
  const ev = (alvo) => ({ target: alvo, preventDefault() { prevenido = true } })
  t.aoInteragirForaDaPergunta(ev({ closest: (sel) => (sel === '[data-numero-envia]' ? {} : null) }))
  assert.equal(prevenido, true)
  prevenido = false
  t.aoInteragirForaDaPergunta(ev({ closest: () => null }))
  assert.equal(prevenido, false, 'clique em outro lugar fecha (o reka fecha)')
  console.log('pricing-clique-envia: pergunta ok')
}

// ---------- 3) Cancelar, Esc e clique fora fecham sem enviar
{
  const t = montar()
  t.abrirPerguntaEnvio(C2, KIA, clique())
  t.fecharPerguntaEnvio() // Cancelar
  assert.equal(t.perguntaEnvio.value, null)
  t.abrirPerguntaEnvio(C2, KIA, clique())
  t.aoMudarPerguntaEnvio(false) // Esc ou clique fora (o reka manda open = false)
  assert.equal(t.perguntaEnvio.value, null)
  // Depois de fechada, um "Enviar" atrasado não faz nada.
  t.confirmarEnvio()
  assert.deepEqual(t.enviados, [])
  // O foco: volta ao número com Cancelar/Esc/Enviar; clicando fora, fica onde a pessoa clicou.
  const u = montar()
  let focado = 0
  const num = { isConnected: true, focus() { focado++ } }
  const fe = { preventDefault() {} }
  u.abrirPerguntaEnvio(C2, KIA, clique(num)); vigiar(u.vigias)
  u.fecharPerguntaEnvio(); u.aoFecharPerguntaFoco(fe)
  assert.equal(focado, 1)
  u.abrirPerguntaEnvio(C2, KIA, clique(num)); vigiar(u.vigias)
  u.aoInteragirForaDaPergunta({ target: { closest: () => null }, preventDefault() {} })
  u.aoMudarPerguntaEnvio(false); u.aoFecharPerguntaFoco(fe)
  assert.equal(focado, 1, 'clique fora não rouba o foco')
  console.log('pricing-clique-envia: cancelar ok')
}

// ---------- 4) Enviar: fecha e chama o MESMO pushCell, uma vez só
{
  const t = montar()
  t.abrirPerguntaEnvio(C2, KIA, clique())
  t.confirmarEnvio()
  assert.deepEqual(t.enviados, ['c2::kia'], 'enviou a célula da pergunta')
  assert.equal(t.perguntaEnvio.value, null, 'a pergunta fechou')
  // Duplo clique / Enter repetido no Enviar: não envia de novo.
  t.confirmarEnvio()
  t.confirmarEnvio()
  assert.deepEqual(t.enviados, ['c2::kia'])
  // Com um envio em andamento, o clique no número é ignorado (nem abre).
  assert.equal(t.pushing.value, true)
  t.abrirPerguntaEnvio(C2, ATLAS, clique())
  assert.equal(t.perguntaEnvio.value, null)
  // Pergunta aberta antes de um envio (ex.: em lote) começar: o Enviar não manda.
  const u = montar()
  u.abrirPerguntaEnvio(C2, KIA, clique())
  u.pushing.value = true
  u.confirmarEnvio()
  assert.deepEqual(u.enviados, [])
  // A célula deixou de ser enviável com a pergunta aberta (recarga da grade): a pergunta fecha e nada vai.
  const v = montar()
  v.abrirPerguntaEnvio(C2, KIA, clique())
  v.cellMap.get('c2::kia').price = null
  assert.equal(v.perguntaEnvioInfo.value, null)
  vigiar(v.vigias)
  assert.equal(v.perguntaEnvio.value, null)
  v.confirmarEnvio()
  assert.deepEqual(v.enviados, [])
  // A linha saiu da tela (busca/filtro): também fecha.
  const w = montar()
  w.abrirPerguntaEnvio(C2, KIA, clique())
  w.ctx.filteredGridProducts.value = [A17]
  assert.equal(w.perguntaEnvioInfo.value, null)
  console.log('pricing-clique-envia: enviar ok')
}

// ---------- 4b) revisão (30/11/2026): o número da pergunta é o da tela; o
// servidor recalcula o preço na hora de enviar (rota /push e pushCell iguais).
// Se o enviado não é o confirmado (a grade ficou velha: custo, comissão ou
// margem mudaram em outra aba), avisa logo depois do envio.
;(async () => {
  const outro = (preco, extra = {}) => (c) => [{
    pricing_product_id: c.pricing_product_id, pricing_account_id: c.pricing_account_id, ok: true, code: 'ok', price: preco, ...extra,
  }]
  const t = montar({ resposta: outro('1010.00') })
  t.abrirPerguntaEnvio(C2, KIA, clique())
  assert.equal(t.perguntaEnvioInfo.value.preco, '998', 'a pergunta diz 998')
  await t.confirmarEnvio()
  assert.deepEqual(t.enviados, ['c2::kia'], 'enviou (o envio não muda)')
  assert.deepEqual(t.avisos, [[
    'Foi enviado 1010, não 998',
    'O servidor calcula o preço na hora do envio, e o custo, a comissão ou a margem mudaram depois que a tabela carregou. Atualize a planilha para ver os números de agora.',
  ]], 'avisa que o preço enviado não é o da pergunta')
  // O mesmo preço (o caso de sempre): nenhum aviso a mais além do do pushCell.
  const u = montar()
  u.abrirPerguntaEnvio(C2, KIA, clique())
  await u.confirmarEnvio()
  assert.deepEqual(u.enviados, ['c2::kia'])
  assert.deepEqual(u.avisos, [])
  // Centavos que arredondam para o número da tela (997,60 → 998): igual, sem aviso.
  const v = montar({ resposta: outro('997.60') })
  v.abrirPerguntaEnvio(C2, KIA, clique())
  await v.confirmarEnvio()
  assert.deepEqual(v.avisos, [])
  // O envio falhou ou foi bloqueado: o pushCell já avisou; nada a mais.
  const w = montar({ resposta: outro('1010.00', { ok: false, code: 'no_link' }) })
  w.abrirPerguntaEnvio(C2, KIA, clique())
  await w.confirmarEnvio()
  assert.deepEqual(w.avisos, [])
  // Parcial (parte dos anúncios recebeu) com outro preço: avisa também.
  const x = montar({ resposta: outro('1010.00', { code: 'partial' }) })
  x.abrirPerguntaEnvio(C2, ATLAS, clique())
  await x.confirmarEnvio()
  assert.deepEqual(x.avisos.map((a) => a[0]), ['Foi enviado 1010, não 1049'])
  console.log('pricing-clique-envia: preço enviado diferente do confirmado ok')
})().catch((e) => { console.error(e); process.exit(1) })

// ---------- 5) o caminho do envio é o de sempre
{
  // Só o Enviar da pergunta chama o pushCell; ele continua com a mesma rota,
  // trava de catálogo, chave anti-repetição, aviso e caixa de resultado.
  const chamadas = [...setup.matchAll(/\bpushCell\(/g)].length
  assert.equal(chamadas, 2, 'a declaração + a chamada do confirmarEnvio')
  assert.match(texto('confirmarEnvio'), /if \(!c\) return\s*await pushCell\(c\)\s*avisarSePrecoMudou\(p, info\.preco\)/)
  const push = texto('pushCell')
  assert.match(push, /const bloq = catalogoBloqueado\(c\.pricing_product_id, c\.pricing_account_id\)/)
  assert.match(push, /pushing\.value = true\s*lastPushResults\.value = \[\]/)
  assert.match(push, /api<\{ results: PushResult\[\] \}>\('\/api\/pricing\/push', \{/)
  assert.match(push, /headers: \{ 'Idempotency-Key': `cell:\$\{c\.pricing_product_id\}:\$\{c\.pricing_account_id\}:\$\{Date\.now\(\)\}` \}/)
  assert.match(push, /lastPushResults\.value = r\.results/)
  // Sem o confirm() do navegador na célula; o do envio em lote (Atualizar) fica.
  assert.doesNotMatch(texto('confirmarEnvio') + texto('abrirPerguntaEnvio'), /confirm\(/)
  assert.match(texto('enviarPrecoDasContas'), /if \(!confirm\(`Enviar o preço de \$\{fila\.items\.length\} célula\(s\) para \$\{contas\}\?\$\{aviso\}`\)\) return false/)
  // A permissão da tela é a de sempre (o servidor pede tabela_precos editar).
  assert.match(setup, /const podeEnviarPreco = useCan\('tabela_precos', 'edit'\)/)
  // Troca de departamento fecha a pergunta.
  assert.match(setup.slice(setup.indexOf('watch(department, async')), /fecharPerguntaEnvio\(\)/)
  console.log('pricing-clique-envia: caminho do envio ok')
}

// ---------- 6) template
{
  assert.doesNotMatch(setup, /\bSend\b/, 'o ícone do aviãozinho saiu do import')
  const iTabela = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
  const tabela = tpl.slice(iTabela, tpl.indexOf('</section>', iTabela))
  assert.ok(!tabela.includes('Push esta célula') && !tabela.includes('<Send'), 'sem aviãozinho em nenhuma célula')
  // O número clicável.
  const iNum = tabela.indexOf('data-numero-envia')
  const botao = tabela.slice(tabela.lastIndexOf('<button', iNum), tabela.indexOf('</button>', iNum))
  assert.match(botao, /v-if="numeroEnviavel\(prod, acc\)"/)
  assert.match(botao, /class="tabular-nums cursor-pointer rounded-sm px-0\.5 hover:underline"/, 'mão e sublinhado ao passar o mouse')
  assert.match(botao, /:class="perguntaAbertaEm\(prod\.id, acc\.id\) \? 'ring-2 ring-primary' : ''"/, 'anel azul de 2px (primary = rgb(36,99,235))')
  assert.match(botao, /title="Clique para enviar este preço ao marketplace"/)
  assert.match(botao, /@click\.stop="abrirPerguntaEnvio\(prod, acc, \$event\)"/, 'não seleciona a célula')
  assert.match(botao, />\{\{ liveCellLabel\(prod, acc\) \}\}$/)
  assert.match(tabela, /<\/button>\s*<span v-else class="tabular-nums">\{\{ liveCellLabel\(prod, acc\) \}\}<\/span>/, 'nos outros casos, texto como antes')
  // O resto da célula continua selecionando (setas) e o cartão continua clicável à parte.
  assert.match(tabela, /@click="selectedCell = \{ row: rowIdx, col: accIdx \}"/)
  assert.match(tabela, /@click\.stop="conferirCelula\(prod\.id, acc\)"/)
  // A caixa da pergunta.
  const iCaixa = tabela.indexOf('data-pergunta-envio')
  const raiz = tabela.slice(tabela.lastIndexOf('<PopoverRoot', iCaixa), tabela.indexOf('</PopoverRoot>', iCaixa))
  assert.match(raiz, /<PopoverRoot :open="!!perguntaEnvioInfo" @update:open="aoMudarPerguntaEnvio">\s*<PopoverPortal>/, 'por cima da tabela, fora da rolagem dela')
  const abre = raiz.slice(raiz.indexOf('<PopoverContent'), raiz.indexOf('>', raiz.indexOf('@close-auto-focus')) + 1)
  for (const c of [':reference="perguntaEnvio.ancora"', 'side="bottom"', 'align="center"', ':side-offset="6"', ':collision-padding="8"',
    '@interact-outside="aoInteragirForaDaPergunta"', 'w-[260px]', 'rounded-[8px]', 'border-[0.75px] border-border', 'bg-background', 'px-3 py-2.5', 'shadow-lg']) {
    assert.ok(abre.includes(c), `caixa: ${c}`)
  }
  assert.match(raiz, /<p class="text-xs font-semibold text-foreground" data-pergunta-envio-titulo>\s*Enviar \{\{ perguntaEnvioInfo\.preco \}\} para \{\{ perguntaEnvioInfo\.conta \}\} \(\{\{ perguntaEnvioInfo\.plataforma \}\}\)\?\s*<\/p>/)
  assert.match(raiz, /<p class="mt-0\.5 text-\[11px\] text-muted-foreground" data-pergunta-envio-linha>\s*\{\{ perguntaEnvioInfo\.produto \}\} · \{\{ perguntaEnvioInfo\.grupo \}\}\s*<\/p>/)
  assert.match(raiz, /<div class="mt-2 flex justify-end gap-2">/, 'embaixo, à direita')
  const iCancelar = raiz.indexOf('data-acao="envio-cancelar"')
  const iEnviar = raiz.indexOf('data-acao="envio-confirmar"')
  assert.ok(iCancelar > 0 && iEnviar > iCancelar, 'Cancelar | Enviar')
  const cancelar = raiz.slice(raiz.lastIndexOf('<button', iCancelar), raiz.indexOf('</button>', iCancelar))
  const enviar = raiz.slice(raiz.lastIndexOf('<button', iEnviar), raiz.indexOf('</button>', iEnviar))
  for (const b of [cancelar, enviar]) {
    for (const c of ['h-7', 'rounded-[8px]', 'border-[0.75px]', 'px-2.5', 'text-xs font-medium']) assert.ok(b.includes(c), `botão: ${c}`)
  }
  assert.match(cancelar, /@click="fecharPerguntaEnvio"/)
  assert.match(enviar, /bg-primary/)
  assert.match(enviar, /text-primary-foreground/)
  assert.match(enviar, /:disabled="pushing"/)
  assert.match(enviar, /@click="confirmarEnvio"/)
  // O grupo do catálogo não fala mais do aviãozinho.
  assert.doesNotMatch(tabela, /aviãozinho apagado/)
  // M-335: célula enviada por variação — 300px, título sem o preço, quantas
  // variações e a lista (12px, traço fino, rolagem acima de 240px; só o nome
  // corta; o preço em negrito à direita). Sem ela, a pergunta de antes (260px).
  assert.ok(abre.includes(`:class="perguntaVariacoes ? 'w-[300px]' : 'w-[260px]'"`), 'caixa: 300px por variação')
  assert.ok(abre.includes('max-w-[calc(100vw-16px)]'), 'inteira na tela')
  const iVar = raiz.indexOf('<template v-if="perguntaVariacoes">')
  const iAntes = raiz.indexOf('<template v-else>', iVar)
  assert.ok(iVar > 0 && iAntes > iVar, 'a pergunta por variação e, senão, a de antes')
  const porVar = raiz.slice(iVar, iAntes)
  assert.match(porVar, /<p class="text-xs font-semibold text-foreground" data-pergunta-envio-titulo>\s*Enviar para \{\{ perguntaEnvioInfo\.conta \}\} \(\{\{ perguntaEnvioInfo\.plataforma \}\}\)\?\s*<\/p>/)
  assert.match(porVar, /<p class="mt-0\.5 text-\[11px\] text-muted-foreground" data-pergunta-envio-linha>\s*\{\{ perguntaEnvioInfo\.produto \}\} · \{\{ perguntaVariacoes\.resumo \}\}\s*<\/p>/)
  assert.match(porVar, /<ul class="mt-2 max-h-\[240px\] overflow-y-auto border-t-\[0\.75px\] border-border text-\[12px\]" data-pergunta-envio-variacoes>/)
  assert.match(porVar, /v-for="\(l, i\) in perguntaVariacoes\.linhas"/)
  assert.match(porVar, /class="flex items-center gap-2 border-b-\[0\.75px\] border-border py-1"\s*:title="l\.dica"/)
  assert.match(porVar, /<span class="min-w-0 flex-1 truncate">\{\{ l\.nome \}\}<\/span>\s*<span class="shrink-0 font-bold tabular-nums">\{\{ l\.preco \}\}<\/span>/)
  assert.ok(raiz.indexOf('data-acao="envio-cancelar"') > iAntes, 'os botões de sempre, nas duas')
  console.log('pricing-clique-envia: template ok')
}

// ---------- 6b) M-335 (03/12/2026): a pergunta da célula enviada por variação
{
  const v = (anuncio, variacao, nome, preco, extra = {}) => ({ anuncio, variacao, variacao_nome: nome, preco, preco_promocional: null,
    ativo: true, motivo: null, ...extra })
  const conf = (prod, acc, anuncios, extra = {}) => ({ pricing_product_id: prod.id, pricing_account_id: acc.id, preco_tabela: null,
    situacao: 'conferida', motivo: null, conferido_em: '2026-12-03T12:00:00Z', job_id: null, envio_por_variacao: true, anuncios, ...extra })
  const T8 = [
    v('58270127108', 'V1', 'Preto + Acessorios', 1780),
    v('58270127108', 'V2', 'Preto', 1175, { preco_esperado: 1177, kit: 1 }),
    v('58270127117', null, null, 1769),
  ]
  // Equipe: 3 variações em 2 anúncios; os do preço da célula (o número dela), depois o projetado.
  const t = montar({ conferidas: [conf(C2, KIA, T8)] })
  t.abrirPerguntaEnvio(C2, KIA, clique())
  assert.deepEqual(t.perguntaEnvioInfo.value, {
    preco: '998', conta: 'kia', plataforma: 'Amazon', produto: 'Oukitel C2 4.256 AVULSO', grupo: 'Amazon kit 1',
  }, 'o resto da pergunta não muda')
  const pv = t.perguntaVariacoes.value
  assert.equal(pv.resumo, '3 variações em 2 anúncios')
  assert.deepEqual(pv.linhas.map((l) => [l.nome, l.preco]),
    [['anúncio 58270127117', '998'], ['Preto + Acessorios', '998'], ['Preto — projetado', '1177']])
  assert.equal(pv.linhas[2].dica, 'Preto — projetado · anúncio 58270127108')
  // Administrador: o kit no nome.
  const adm = montar({ conferidas: [conf(C2, KIA, T8)], admin: true })
  adm.abrirPerguntaEnvio(C2, KIA, clique())
  assert.equal(adm.perguntaVariacoes.value.linhas[2].nome, 'Preto (kit 1) — projetado')
  // Um anúncio (dois dg101.pi): "2 variações neste anúncio".
  const um = montar({ conferidas: [conf(C2, KIA, [v('B0X', 'dg101.pi', null, 1780), v('B0X', 'dg101.pi', null, 1100, { preco_esperado: 1177 })])] })
  um.abrirPerguntaEnvio(C2, KIA, clique())
  assert.equal(um.perguntaVariacoes.value.resumo, '2 variações neste anúncio')
  assert.deepEqual(um.perguntaVariacoes.value.linhas.map((l) => l.preco), ['998', '1177'])
  // Sem envio_por_variacao, sem projetada nem sem_projecao, ou sem conferência: a pergunta de antes.
  for (const conferidas of [[conf(C2, KIA, T8, { envio_por_variacao: false })], [conf(C2, KIA, T8, { envio_por_variacao: undefined })],
    [conf(C2, KIA, [v('A', 'V1', 'Preto', 1)])], []]) {
    const x = montar({ conferidas })
    x.abrirPerguntaEnvio(C2, KIA, clique())
    assert.equal(x.perguntaVariacoes.value, null)
    assert.equal(x.perguntaEnvioInfo.value.preco, '998')
  }
  // Pergunta fechada: nada.
  assert.equal(montar({ conferidas: [conf(C2, KIA, T8)] }).perguntaVariacoes.value, null)
  // O envio é o mesmo (a mesma célula, o mesmo pushCell, sem preço no POST).
  t.confirmarEnvio()
  assert.deepEqual(t.enviados, ['c2::kia'])
  console.log('pricing-clique-envia: pergunta por variação (M-335) ok')
}

// ---------- 6c) M-335: o resultado do envio mostra o texto de cada item de
// payload.links (até dos não enviados) na célula enviada por variação; nas
// outras, como antes. O POST é o mesmo (sem preço).
;(async () => {
  const montarPush = (porVariacao, resultados) => {
    const chamadas = []
    const toasts = []
    const guardar = (tipo) => (...a) => toasts.push([tipo, ...a])
    const m = modulo(['pushCell'], {
      catalogoBloqueado: () => null,
      textoBloqueio: () => '',
      toast: { success: guardar('success'), warning: guardar('warning'), error: guardar('error') },
      variacoesDaCelula: () => (porVariacao ? { linhas: [], variacoes: 2, anuncios: 1 } : null),
      pushing: ref(false),
      lastPushResults: ref([]),
      api: async (url, op) => { chamadas.push([url, op.method, op.body]); return { results: resultados } },
      ehCodigoBloqueio: () => false,
      gridErr: ref(null),
    }, ['pushCell'])
    return { ...m, chamadas, toasts }
  }
  const celulaC2 = celula(C2, KIA)
  const parcial = [{ pricing_product_id: 'c2', pricing_account_id: 'kia', ok: true, code: 'partial', detail: 'pulou 58270127117',
    price: '998.00', payload: { links: [
      { success: true, skipped: false, message: 'Preto + Acessorios: 998' },
      { success: false, skipped: true, message: 'não enviado: Sem preço projetado' },
    ] } }]
  const a = montarPush(true, parcial)
  await a.pushCell(celulaC2)
  assert.deepEqual(a.chamadas, [['/api/pricing/push', 'POST', { items: [{ pricing_account_id: 'kia', pricing_product_id: 'c2' }] }]])
  assert.deepEqual(a.toasts, [['warning', 'Preço enviado em parte — R$ 998', ['Preto + Acessorios: 998', 'não enviado: Sem preço projetado']]])
  // A célula de sempre: o texto de antes.
  const b = montarPush(false, parcial)
  await b.pushCell(celulaC2)
  assert.deepEqual(b.chamadas, a.chamadas, 'o POST é o mesmo')
  assert.deepEqual(b.toasts, [['warning', 'Preço enviado em parte — R$ 998', ['pulou 58270127117']]])
  // Tudo enviado: o texto de cada item no lugar do "N anúncio(s) ok".
  const ok = [{ ...parcial[0], code: 'ok', detail: null, payload: { links: [
    { success: true, message: 'Preto + Acessorios: 998' }, { success: true, message: 'Preto: 1177' }] } }]
  const c = montarPush(true, ok)
  await c.pushCell(celulaC2)
  assert.deepEqual(c.toasts, [['success', 'Preço enviado — R$ 998', ['Preto + Acessorios: 998', 'Preto: 1177']]])
  const d = montarPush(false, ok)
  await d.pushCell(celulaC2)
  assert.deepEqual(d.toasts, [['success', 'Preço enviado — R$ 998', '2 anúncio(s) ok']])
  // Sem texto nos itens: como antes.
  const e = montarPush(true, [{ ...ok[0], payload: { links: [{ success: true }] } }])
  await e.pushCell(celulaC2)
  assert.deepEqual(e.toasts, [['success', 'Preço enviado — R$ 998', '1 anúncio(s) ok']])
  console.log('pricing-clique-envia: resultado por variação (M-335) ok')
})().catch((e) => { console.error(e); process.exit(1) })

// ---------- 7) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['numeroEnviavel', 'perguntaEnvio', 'perguntaEnvioInfo', 'perguntaAbertaEm', 'abrirPerguntaEnvio',
    'fecharPerguntaEnvio', 'aoMudarPerguntaEnvio', 'aoInteragirForaDaPergunta', 'aoFecharPerguntaFoco', 'confirmarEnvio']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
}
console.log('pricing-clique-envia: ok')
