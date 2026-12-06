// Run from apps/web: node tests/pricing-produtos-do-cadastro-m526.cjs
// Tela Vendas › sub-aba Produtos — M-526 item 9 (06/12/2026): depois da carga das linhas pelo
// cadastro (o servidor diz em GET /api/pricing/linhas-do-cadastro), a sub-aba não inclui nem exclui
// linha e o SKU, o Produto, a Tabela e os Kits ficam só leitura, com a dica "vem do cadastro do
// produto" — e na grade da aba Tabela os kits e o custo também (fechamento); Catálogo, EAN e MEGA
// seguem. Antes da carga (ou sem a resposta do servidor), como era. A recusa do servidor (409
// linhas_do_cadastro, também no PATCH da célula) vira a frase — na grade, também no aviso "Não salvou o custo". Executa as funções reais da página (API
// falsa), renderiza os pedaços do template de verdade (Vue SSR), avalia os cliques e compila o SFC.
// Dados falsos.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/pricing/[tab].vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (t, module) => {
  const compilerOptions = module == null ? { target: ts.ScriptTarget.ES2022 } : { target: ts.ScriptTarget.ES2022, module }
  const out = ts.transpileModule(t, { compilerOptions, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const indiceDe = (nome) => source.statements.findIndex((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
  || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
const declaracao = (nome) => {
  const i = indiceDe(nome)
  assert.ok(i >= 0, `${nome} existe na página`)
  return js(source.statements[i].getText(source))
}
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
function modulo(nomes, ctx, expor) {
  const ordem = [...new Set(nomes)].sort((a, b) => indiceDe(a) - indiceDe(b))
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  return new Function(...chaves, `${ordem.map(declaracao).join('\n')}\nreturn { ${expor.join(', ')} }`)(
    ref, computed, ...Object.values(ctx))
}
const semComentarios = (t) => t.replace(/<!--[\s\S]*?-->/g, '')
const FRASE = 'As linhas de Vendas nascem do cadastro do produto (Estoque › Produtos 2).'
const PENDENCIAS = [
  'Número com mais de uma Descrição (acerte o cadastro): dg900 — "Doogee X" / "Doogee Y"',
  'Linha sem produto do cadastro que NÃO desativo sozinho: celular #12 dg901 — anúncio ativo',
]
// A resposta do servidor depois da carga (e antes: ligado falso, sem a última volta).
const LIGADO = { ligado: true, mensagem: FRASE, ultimo: { situacao: 'acertado', feito: { reaproveitada: 1 }, pendencias: PENDENCIAS, em: '2026-12-06T12:00:00+00:00' } }
const DESLIGADO = { ligado: false, mensagem: FRASE, ultimo: null }

const NOMES = ['CODE_LINHAS_DO_CADASTRO', 'LINHAS_DO_CADASTRO', 'DICA_DO_CADASTRO', 'CAMPOS_DO_CADASTRO', 'linhasDoCadastro',
  'linhasDoCadastroLigado', 'pendenciasDoCadastro', 'soLeituraDoCadastro', 'loadLinhasDoCadastro', 'erroDaLinha']
const EXPOR = ['LINHAS_DO_CADASTRO', 'DICA_DO_CADASTRO', 'linhasDoCadastro', 'linhasDoCadastroLigado', 'pendenciasDoCadastro',
  'soLeituraDoCadastro', 'loadLinhasDoCadastro', 'erroDaLinha']
function apiFalsa(respostas) {
  const chamadas = []
  const api = async (url, opts) => {
    chamadas.push([url, opts?.method ?? 'GET'])
    const r = respostas[`${opts?.method ?? 'GET'} ${url.replace(/\/[0-9a-f-]{36}$/, '/:id')}`]
    if (r instanceof Error) throw r
    if (typeof r === 'function') return r(opts)
    return r
  }
  return { api, chamadas }
}
const recusa = () => Object.assign(new Error('409'), { data: { detail: { code: 'linhas_do_cadastro', message: FRASE } } })

// ---------- 1) a marca do servidor: só leitura só depois da carga, e só SKU, Produto, Tabela e Kits
;(async () => {
  const { api, chamadas } = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO })
  const m = modulo(NOMES, { api }, EXPOR)
  assert.equal(m.LINHAS_DO_CADASTRO, FRASE, 'a mesma frase do servidor')
  assert.match(m.DICA_DO_CADASTRO, /^Vem do cadastro do produto \(Estoque › Produtos 2\)/)
  // Antes da resposta: como era.
  assert.equal(m.linhasDoCadastroLigado.value, false)
  assert.equal(m.soLeituraDoCadastro('cost_kit1'), false)
  await m.loadLinhasDoCadastro()
  assert.deepEqual(chamadas, [['/api/pricing/linhas-do-cadastro', 'GET']])
  assert.equal(m.linhasDoCadastroLigado.value, true)
  for (const f of ['sku', 'name', 'product_type', 'department', 'cost_kit1', 'cost_kit2', 'cost_kit4', 'cost_kit8']) {
    assert.equal(m.soLeituraDoCadastro(f), true, f)
  }
  // Catálogo, EAN, MEGA (fotos_path), Garantia, Validade e Descrição/Modelo da mala seguem.
  for (const f of ['ean', 'preco_catalogo', 'fotos_path', 'garantia_meses', 'certificado_fim', 'description', 'model']) {
    assert.equal(m.soLeituraDoCadastro(f), false, f)
  }
  assert.deepEqual(m.pendenciasDoCadastro.value, PENDENCIAS)

  // Antes da carga (ligado falso) e servidor fora: nada fica só leitura.
  const antes = modulo(NOMES, { api: apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': DESLIGADO }).api }, EXPOR)
  await antes.loadLinhasDoCadastro()
  assert.equal(antes.linhasDoCadastroLigado.value, false)
  assert.equal(antes.soLeituraDoCadastro('cost_kit1'), false)
  assert.deepEqual(antes.pendenciasDoCadastro.value, [])
  const fora = modulo(NOMES, { api: apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': new Error('502') }).api }, EXPOR)
  await fora.loadLinhasDoCadastro()
  assert.equal(fora.linhasDoCadastro.value, null, 'sem a resposta: como estava')
  assert.equal(fora.soLeituraDoCadastro('sku'), false)

  // O erro de incluir/excluir: a recusa vira a frase e a marca é relida; o resto, como antes.
  const r = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO })
  const e = modulo(NOMES, { api: r.api }, EXPOR)
  assert.equal(e.erroDaLinha(recusa(), 'delete_failed'), FRASE)
  assert.deepEqual(r.chamadas, [['/api/pricing/linhas-do-cadastro', 'GET']], 'relê a marca')
  assert.equal(e.erroDaLinha({ data: { detail: { code: 'not_found' } } }, 'delete_failed'), 'not_found')
  assert.equal(e.erroDaLinha(new Error('rede'), 'create_failed'), 'create_failed')

  // O erro da célula (PATCH): a recusa vira a frase e a marca é relida; os outros, como antes.
  const NOMES_ERRO = [...NOMES, 'ONDE_ESCOLHE_CERTIFICADO', 'GARANTIA_DO_CERTIFICADO', 'erroDoProduto']
  const r2 = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO })
  const e2 = modulo(NOMES_ERRO, { api: r2.api }, [...EXPOR, 'erroDoProduto', 'GARANTIA_DO_CERTIFICADO'])
  assert.equal(e2.erroDoProduto('linhas_do_cadastro'), FRASE)
  assert.deepEqual(r2.chamadas, [['/api/pricing/linhas-do-cadastro', 'GET']], 'relê a marca')
  assert.equal(e2.erroDoProduto('garantia_do_certificado'), e2.GARANTIA_DO_CERTIFICADO)
  assert.match(e2.erroDoProduto('certificado_pela_certificacoes'), /^Modelo: o certificado é escolhido em /)
  assert.equal(e2.erroDoProduto('sku_exists'), 'sku_exists')
  assert.equal(e2.erroDoProduto(undefined), 'save_failed')
  assert.equal(r2.chamadas.length, 1, 'só a recusa do cadastro relê')

  // startEditProduct (todas as células, sub-aba e grade): com a marca, o que vem do cadastro não
  // abre; o resto abre. Sem a marca, tudo abre como antes.
  for (const resposta of [LIGADO, DESLIGADO]) {
    const editing = ref(null)
    const ctx = {
      api: apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': resposta }).api, canEditProdutos: ref(true), editing,
      editValue: ref(''), commitEditProduct: () => {}, focusEditInput: () => {},
    }
    const s = modulo([...NOMES, 'startEditProduct'], ctx, [...EXPOR, 'startEditProduct'])
    await s.loadLinhasDoCadastro()
    const linha = { id: 'p1', sku: 'dg052', name: 'Doogee', product_type: 1, cost_kit1: 900, cost_kit3: 950, ean: '789' }
    for (const f of ['sku', 'name', 'product_type', 'cost_kit1', 'cost_kit3', 'ean']) {
      editing.value = null
      s.startEditProduct(linha, f)
      const abre = !resposta.ligado || f === 'ean'
      assert.deepEqual(editing.value, abre ? { id: 'p1', field: f } : null, `${f} com ligado=${resposta.ligado}`)
    }
  }
  console.log('pricing-produtos-do-cadastro-m526: marca e erros ok')
})().catch((err) => { console.error(err); process.exit(1) })

// ---------- 2) Incluir: o botão some e openAddProd/submitNewProd não abrem nem ficam com a linha nova
;(async () => {
  const NOMES_ADD = [...NOMES, 'showAddProd', 'newProd', 'addingProd', 'openAddProd', 'submitNewProd', 'parseDec']
  const montar = async (resposta, post) => {
    const r = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': resposta, 'POST /api/pricing/products': post })
    const ctx = {
      api: r.api, reactive: (o) => o, nextTick: () => {}, deptSemLinhas: ref(false), department: ref('celular'),
      products: ref([]), productsErr: ref(null),
    }
    const m = modulo(NOMES_ADD, ctx, [...EXPOR, 'showAddProd', 'newProd', 'openAddProd', 'submitNewProd'])
    await m.loadLinhasDoCadastro()
    return { m, ctx, r }
  }
  // Antes da carga: abre e cria como antes.
  {
    const { m, ctx, r } = await montar(DESLIGADO, (opts) => ({ id: 'n1', ...opts.body }))
    m.openAddProd()
    assert.equal(m.showAddProd.value, true)
    m.newProd.sku = 'zz1'
    m.newProd.name = 'Linha manual'
    await m.submitNewProd()
    assert.equal(m.showAddProd.value, false)
    assert.deepEqual(ctx.products.value.map((p) => p.sku), ['zz1'])
    assert.deepEqual(r.chamadas.map((c) => c.join(' ')), ['/api/pricing/linhas-do-cadastro GET', '/api/pricing/products POST'])
  }
  // Depois da carga: não abre.
  {
    const { m } = await montar(LIGADO, recusa())
    m.openAddProd()
    assert.equal(m.showAddProd.value, false, 'com a carga gravada a linha nova não abre')
  }
  // A carga foi gravada com a tela aberta: o servidor recusa, a frase aparece e a linha nova fecha.
  {
    const { m, ctx } = await montar(DESLIGADO, recusa())
    m.openAddProd()
    m.newProd.sku = 'zz2'
    m.newProd.name = 'Outra'
    await m.submitNewProd()
    assert.equal(ctx.productsErr.value, FRASE)
    assert.equal(m.showAddProd.value, false)
    assert.deepEqual(ctx.products.value, [])
  }
  console.log('pricing-produtos-do-cadastro-m526: incluir ok')
})().catch((err) => { console.error(err); process.exit(1) })

// ---------- 3) Excluir: a recusa do servidor vira a frase e a linha fica na lista
;(async () => {
  const r = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO, 'DELETE /api/pricing/products/:id': recusa() })
  const linha = { id: '11111111-1111-1111-1111-111111111111', sku: 'dg052', fotos_path: '' }
  const ctx = { api: r.api, products: ref([linha]), productsErr: ref(null), confirm: () => true, toast: {} }
  const m = modulo([...NOMES, 'deleteProduct'], ctx, ['deleteProduct'])
  await m.deleteProduct(linha)
  assert.equal(ctx.productsErr.value, FRASE)
  assert.deepEqual(ctx.products.value, [linha], 'nada sai da lista')
  console.log('pricing-produtos-do-cadastro-m526: excluir ok')
})().catch((err) => { console.error(err); process.exit(1) })

// ---------- 4) o template de verdade (Vue SSR) e os cliques
const iProdutos = tpl.indexOf(`<section v-else-if="tab === 'produtos'"`)
const produtos = tpl.slice(iProdutos, tpl.indexOf(`<section v-else-if="tab === 'tabela'"`))
// A tabela dos produtos (a seção tem outras tabelas antes: auditoria e prévia do MEGA).
const iLinhas = produtos.indexOf('<tr v-for="p in productsCurrent"')
const corpo = semComentarios(produtos.slice(produtos.lastIndexOf('<tbody', iLinhas), produtos.indexOf('</tbody>', iLinhas)))
const tdDe = (marca) => {
  const i = corpo.indexOf(marca)
  assert.ok(i >= 0, marca)
  const ini = corpo.lastIndexOf('<td', i)
  return corpo.slice(ini, corpo.indexOf('</td>', i) + 5)
}
const blocoDe = (texto, marca, tag) => {
  const i = texto.indexOf(marca)
  assert.ok(i >= 0, marca)
  const ini = texto.lastIndexOf(`<${tag}`, i)
  // O bloco inteiro: conta as aberturas e os fechamentos da mesma tag.
  let n = 0
  const re = new RegExp(`<${tag}[\\s>]|</${tag}>`, 'g')
  re.lastIndex = ini
  for (let m = re.exec(texto); m; m = re.exec(texto)) {
    n += m[0].startsWith('</') ? -1 : 1
    if (n === 0) return texto.slice(ini, m.index + m[0].length)
  }
  throw new Error(`${marca}: sem fim`)
}
function compilar(fonte, nome) {
  const { code, errors: errs } = compileTemplate({ source: fonte, filename: nome, id: nome, compilerOptions: { isTS: true } })
  assert.deepEqual(errs, [], `${nome}: compila`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', js(code, ts.ModuleKind.CommonJS))(require, mod, mod.exports)
  return mod.exports.render
}
async function renderizar(render, ctx) {
  const app = Vue.createSSRApp({ setup: () => ctx, render })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  for (const nome of ['Plus', 'Trash2']) app.component(nome, { render: () => Vue.h('i', { 'data-icone': nome }) })
  return semComentarios(await renderToString(app))
}
const escapar = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
// O @click da célula, avaliado com o contexto (como o Vue faz).
const clique = (td) => {
  const m = /@click="([^"]+)"/.exec(td)
  assert.ok(m, td.slice(0, 80))
  return (ctx) => new Function('ctx', `with (ctx) { return (${m[1]}) }`)(ctx)
}

const tdSku = tdDe('data-celula-sku')
const tdProduto = tdDe('data-celula-produto')
const tdEan = tdDe(`startEditProduct(p, 'ean')`)
const tdKit = tdDe('data-celula-kit')
const tdTabela = tdDe('data-celula-tabela')
const tdCatalogo = tdDe(`startEditProduct(p, 'preco_catalogo')`)
const tdLixeira = tdDe('deleteProduct(p)')
const cabecalho = semComentarios(produtos.slice(0, produtos.indexOf('<!-- barra de filtros')))
const botaoAdicionar = blocoDe(cabecalho, 'Adicionar Produto', 'button')
const aviso = blocoDe(cabecalho, 'data-linhas-do-cadastro', 'div')

const celulas = (async () => {
  const render = compilar(`<div>${botaoAdicionar}${aviso}<table><tbody><tr v-for="p in linhas" :key="p.id">${tdSku}${tdProduto}${tdEan}${tdKit}${tdCatalogo}${tdTabela}${tdLixeira}</tr></tbody></table></div>`, 'sub-aba')
  const LINHA = { id: 'p1', sku: 'dg052,dg053', name: 'Doogee S118 Pro 8.256', ean: '789', cost_kit1: 900, cost_kit2: 1800, preco_catalogo: 1200, department: 'celular', product_type: 1 }
  for (const resposta of [DESLIGADO, LIGADO]) {
    const { api } = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': resposta })
    const m = modulo(NOMES, { api }, EXPOR)
    await m.loadLinhasDoCadastro()
    const editados = []
    const ctx = {
      ...m,
      linhasDoCadastro: m.linhasDoCadastro.value,
      linhasDoCadastroLigado: m.linhasDoCadastroLigado.value,
      pendenciasDoCadastro: m.pendenciasDoCadastro.value,
      linhas: [LINHA], kitCount: 2, canEditProdutos: true, canDeleteProdutos: true, deptSemLinhas: false, showAddProd: false,
      openAddProd: () => {}, deleteProduct: () => {}, isEditing: () => false, isFlashed: () => false, setEditInputRef: () => {},
      editValue: '', commitEditProduct: () => {}, cancelEdit: () => {}, fmtBRL: (v) => `R$ ${v}`,
      startEditProduct: (p, f) => { editados.push(f); return true },
      TYPE_HEADERS: { celular: ['Regular', 'Robusto'] }, tabelaBadgeClass: () => '', tabelaName: () => 'Regular',
    }
    const html = await renderizar(render, ctx)
    const tabela = html.match(/<td[^>]*data-celula-tabela[^>]*>/)[0]
    const ligado = resposta.ligado
    const [kit1, kit2] = html.match(/<td[^>]*data-celula-kit[^>]*>/g)
    if (!ligado) {
      // Antes da carga: tudo como era.
      assert.match(html, /Adicionar Produto/)
      assert.match(html, /title="Excluir dg052,dg053"/)
      assert.doesNotMatch(html, /data-linhas-do-cadastro/)
      assert.match(kit1, /cursor-pointer/)
      assert.doesNotMatch(kit1, /cursor-default|title=/)
      assert.doesNotMatch(tabela, /cursor-default|title=/)
    } else {
      // Depois: sem Incluir/Excluir; o aviso com o que saiu, o que ficou e as pendências.
      assert.doesNotMatch(html, /Adicionar Produto/)
      assert.doesNotMatch(html, /Excluir dg052/)
      assert.match(html, /data-linhas-do-cadastro/)
      assert.ok(html.includes(`<strong>${FRASE}</strong>`))
      assert.match(html, /Aqui não se inclui nem se exclui linha, e o SKU, o Produto, a Tabela e os Kits só mudam lá/)
      assert.match(html, /Catálogo, EAN, fotos do MEGA e Garantia continuam aqui/)
      assert.match(html, /2 pendência\(s\) do último acerto — o que ficou como está/)
      for (const p of PENDENCIAS) assert.ok(html.includes(`<li>${escapar(p)}</li>`), p)
      // Kits: só leitura, com a dica, sem a mãozinha (!cursor-default vence o cursor-pointer).
      for (const k of [kit1, kit2]) {
        assert.match(k, /!cursor-default/)
        assert.ok(k.includes(`title="${m.DICA_DO_CADASTRO}"`), k)
      }
      assert.ok(html.includes(`title="dg052,dg053 — ${m.DICA_DO_CADASTRO}"`), 'SKU com a dica')
      const produto = html.match(/<td[^>]*data-celula-produto[^>]*>/)[0]
      assert.match(produto, /!cursor-default/)
      assert.ok(produto.includes(`title="${m.DICA_DO_CADASTRO}"`), 'Produto com a dica')
      assert.ok(html.includes('title="Doogee S118 Pro 8.256">Doogee S118 Pro 8.256</span>'), 'o nome inteiro no balão do texto')
      // Tabela (categoria de venda): só leitura, com a dica; o nome dela continua à vista.
      assert.match(tabela, /!cursor-default/)
      assert.ok(tabela.includes(`title="${m.DICA_DO_CADASTRO}"`), 'Tabela com a dica')
    }
    // Os valores continuam à vista nos dois casos.
    assert.match(html, /R\$ 900/)
    assert.match(html, /R\$ 1800/)
    assert.match(html, /R\$ 1200/)
    assert.match(html, /Regular<\/span>/)
    // Os cliques: com a carga, SKU, Produto, Kits e Tabela não editam; EAN e Catálogo editam sempre.
    const c = { ...ctx, p: LINHA, k: 1 }
    for (const td of [tdSku, tdProduto, tdKit, tdEan, tdCatalogo, tdTabela]) clique(td)(c)
    assert.deepEqual(editados, ligado ? ['ean', 'preco_catalogo'] : ['sku', 'name', 'cost_kit1', 'ean', 'preco_catalogo', 'product_type'])
  }
  console.log('pricing-produtos-do-cadastro-m526: células renderizadas ok')
})()

// ---------- 4b) a grade da aba Tabela (fechamento): kits e custo só leitura com a marca, com a dica
const iGrade = tpl.indexOf(`<section v-else-if="tab === 'tabela'"`)
assert.ok(iGrade >= 0, 'a aba Tabela existe')
const grade = semComentarios(tpl.slice(iGrade))
const tdGradeKit = blocoDe(grade, 'data-grade-kit', 'td')
const tdGradeCusto = blocoDe(grade, 'data-grade-custo', 'td')
assert.match(tdGradeKit, /v-else-if="ehColunaKit\(col\.chave\)"/)
assert.match(tdGradeCusto, /v-else-if="col\.chave === 'custo'"/)
const gradeCelulas = (async () => {
  const fonte = `<table><tbody><tr v-for="prod in linhas" :key="prod.id"><template v-for="col in colunas" :key="col.chave">${
    tdGradeKit.replace('v-else-if="ehColunaKit(col.chave)"', 'v-if="ehColunaKit(col.chave)"')}${tdGradeCusto}</template></tr></tbody></table>`
  const render = compilar(fonte, 'grade')
  const LINHA = { id: 'g1', sku: 'dg052', name: 'Doogee', cost_kit1: 900, cost_kit2: 1800 }
  const colunas = [{ chave: 'kit1' }, { chave: 'kit2' }, { chave: 'custo' }]
  // O @click da célula, sem o "as any" do TypeScript, avaliado com o contexto.
  const cliqueGrade = (td) => {
    const m = /@click="([^"]+)"/.exec(td)
    assert.ok(m, td.slice(0, 80))
    const expr = m[1].replace(/ as any/g, '')
    return (ctx) => new Function('ctx', `with (ctx) { return (${expr}) }`)(ctx)
  }
  for (const resposta of [DESLIGADO, LIGADO]) {
    const { api } = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': resposta })
    const m = modulo(NOMES, { api }, EXPOR)
    await m.loadLinhasDoCadastro()
    const editados = []
    const ctx = {
      ...m, linhas: [LINHA], colunas, ehColunaKit: (c) => /^kit\d$/.test(c), canEditProdutos: true,
      isEditing: () => false, isFlashed: () => false, estiloFixa: () => ({}), setEditInputRef: () => {}, editValue: '',
      commitEditProduct: () => {}, cancelEdit: () => {}, startEditProduct: (p, f) => { editados.push(f); return true },
    }
    const html = await renderizar(render, ctx)
    const kits = html.match(/<td[^>]*data-grade-kit[^>]*>/g)
    const [custo] = html.match(/<td[^>]*data-grade-custo[^>]*>/g)
    assert.equal(kits.length, 2)
    for (const td of [...kits, custo]) {
      if (resposta.ligado) {
        assert.match(td, /!cursor-default/)
        assert.ok(td.includes(`title="${m.DICA_DO_CADASTRO}"`), td)
      } else {
        assert.match(td, /cursor-pointer/)
        assert.doesNotMatch(td, /cursor-default|title=/)
      }
    }
    // Os valores continuam à vista.
    assert.match(html, />900<\/span>/)
    assert.match(html, />1800<\/span>/)
    for (const col of colunas) {
      cliqueGrade(col.chave === 'custo' ? tdGradeCusto : tdGradeKit)({ ...ctx, prod: LINHA, col })
    }
    assert.deepEqual(editados, resposta.ligado ? [] : ['cost_kit1', 'cost_kit2', 'cost_kit1'])
  }
  console.log('pricing-produtos-do-cadastro-m526: grade da aba Tabela ok')
})()

// ---------- 4c) a recusa da célula na grade (fechamento): o aviso de productsErr só aparece na sub-aba
// Produtos; na aba Vendas (a grade), a frase sai também no aviso "Não salvou …", como as outras células
// da grade que gravam (Ads, margem, prazo). O _patchProduct real, com a API falsa.
const recusaNaGrade = (async () => {
  const NOMES_PATCH = [...NOMES, 'ONDE_ESCOLHE_CERTIFICADO', 'GARANTIA_DO_CERTIFICADO', 'erroDoProduto',
    'GARANTIA_MESES_MAX', 'lerGarantiaMeses', 'parseDec', '_patchProduct']
  const ID = '11111111-1111-1111-1111-111111111111'
  const montar = (aba, patch) => {
    const r = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO, 'PATCH /api/pricing/products/:id': patch })
    const avisos = []
    const recargas = []
    const linha = { id: ID, sku: 'dg052', name: 'Doogee', cost_kit1: 900, cost_kit3: 950 }
    const ctx = {
      api: r.api, products: ref([]), grid: ref({ products: [linha] }), productsErr: ref(null),
      garantiaDoCertificado: () => false, lerDataValidade: () => undefined, recomputeCellsForProduct: () => {},
      espelharCertificado: () => {}, flash: () => {}, isAdmin: ref(true),
      loadGrid: async () => { recargas.push('grid') }, loadProducts: async () => { recargas.push('produtos') },
      tab: ref(aba), toast: { error: (...a) => avisos.push(a) },
    }
    const m = modulo(NOMES_PATCH, ctx, [...EXPOR, '_patchProduct'])
    return { m, ctx, avisos, recargas, r }
  }
  // A recusa do cadastro (409): a frase na grade e no aviso da sub-aba; a célula volta ao salvo.
  for (const aba of ['tabela', 'produtos']) {
    const { m, ctx, avisos, recargas, r } = montar(aba, recusa())
    await m._patchProduct(ID, 'cost_kit3', '999')
    assert.equal(ctx.productsErr.value, FRASE, aba)
    assert.deepEqual(avisos, aba === 'tabela' ? [['Não salvou o custo', FRASE]] : [], aba)
    assert.deepEqual(recargas, ['grid'], `${aba}: volta ao salvo, como antes`)
    assert.ok(r.chamadas.some(([url, metodo]) => metodo === 'PATCH' && url === `/api/pricing/products/${ID}`))
  }
  // Outra recusa na grade também aparece — em português, nunca o código (revisão: "save_failed" no aviso
  // do dono); a sub-aba Produtos continua como era. O custo gravado não avisa.
  for (const [erro, texto] of [
    [Object.assign(new Error('500'), { status: 500, data: { detail: { code: 'save_failed' } } }), 'Tente de novo; voltou ao que está salvo.'],
    [Object.assign(new Error('rede'), {}), 'Tente de novo; voltou ao que está salvo.'],
    [Object.assign(new Error('403'), { status: 403, data: { detail: { code: 'forbidden' } } }), 'Sem permissão para alterar o custo.'],
    [Object.assign(new Error('404'), { response: { status: 404 }, data: { detail: { code: 'product_not_found' } } }),
      'Produto não encontrado — recarregue a página.'],
  ]) {
    const { m, ctx, avisos } = montar('tabela', erro)
    await m._patchProduct(ID, 'cost_kit1', '901')
    assert.deepEqual(avisos, [['Não salvou o custo', texto]], erro.message)
    assert.ok(!/[a-z]+_[a-z]+/.test(avisos[0][1]), `${erro.message}: sem código no aviso`)
    assert.equal(ctx.productsErr.value, erro.data?.detail?.code ?? 'save_failed', 'a sub-aba como era')
  }
  {
    const { m, ctx, avisos } = montar('tabela', (opts) => ({ id: ID, sku: 'dg052', ...opts.body }))
    await m._patchProduct(ID, 'cost_kit1', '901')
    assert.deepEqual(avisos, [])
    assert.equal(ctx.productsErr.value, null)
  }
  console.log('pricing-produtos-do-cadastro-m526: recusa na grade ok')
})()

// ---------- 5) o template: a linha nova e a lixeira; Catálogo, EAN e MEGA sem a trava
{
  assert.match(produtos, /<tr v-if="showAddProd && !linhasDoCadastroLigado"/)
  assert.match(produtos, /v-if="canEditProdutos && !deptSemLinhas && !linhasDoCadastroLigado"[^>]*@click="openAddProd"/)
  assert.match(produtos, /v-if="canDeleteProdutos && !linhasDoCadastroLigado"/)
  // Fotos/Embalagens (MEGA), EAN e Catálogo: o clique não olha a marca.
  for (const marca of [`@click="abrirMidias(p, 'fotos')"`, `@click="abrirMidias(p, 'embalagens')"`]) assert.ok(produtos.includes(marca), marca)
  for (const td of [tdEan, tdCatalogo]) assert.doesNotMatch(td, /soLeituraDoCadastro|linhasDoCadastroLigado/)
  // A tela não tem botão de importar linhas (a rota recusa do lado do servidor).
  assert.doesNotMatch(setup, /\/api\/pricing\/products\/import/)
  // A marca é lida junto com os produtos.
  assert.match(setup, /async function loadProducts\(\) \{[\s\S]*?void loadLinhasDoCadastro\(\)[\s\S]*?\/api\/pricing\/products'/)
  // Fechamento: startEditProduct olha a marca logo depois da permissão (vale para toda célula).
  const ini = indiceDe('startEditProduct')
  assert.match(source.statements[ini].getText(source),
    /\{\n {2}if \(!canEditProdutos\.value\) return\n(?: {2}\/\/[^\n]*\n)* {2}if \(soLeituraDoCadastro\(field\)\) return\n/)
  console.log('pricing-produtos-do-cadastro-m526: template ok')
}

// ---------- 6) o SFC inteiro compila; o que não pode mudar não mudou
{
  const script = compileScript(descriptor, { id: 'pricing-tab', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'pricing-tab', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['linhasDoCadastro', 'linhasDoCadastroLigado', 'pendenciasDoCadastro', 'soLeituraDoCadastro', 'DICA_DO_CADASTRO',
    'LINHAS_DO_CADASTRO']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
  const { execFileSync } = require('node:child_process')
  let antes = null
  try {
    antes = execFileSync('git', ['show', '5bea3c4a:apps/web/pages/pricing/[tab].vue'], { cwd: path.join(__dirname, '..'), encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] })
  } catch { /* sem o histórico (cópia sem git): pula a comparação */ }
  if (antes) {
    const fonteAntes = ts.createSourceFile('antes.ts', parse(antes, { filename }).descriptor.scriptSetup.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const de = (s, nome) => s.statements.find((x) => (ts.isFunctionDeclaration(x) && x.name?.text === nome)
      || (ts.isVariableStatement(x) && x.declarationList.declarations.some((d) => d.name.getText(s) === nome)))?.getText(s)
    for (const nome of ['commitEditProduct', 'toggleActive', 'computePrice', 'pushItemsBatch']) {
      const a = de(fonteAntes, nome)
      assert.ok(a, `${nome} existia antes`)
      assert.equal(de(source, nome), a, `${nome} não mudou`)
    }
    // Fechamento: startEditProduct e erroDoProduto só ganharam o trecho da marca (o resto igual).
    const semMarca = (t) => t.replace(/\n {2}\/\/ M-526 item 9:[^\n]*\n {2}if \(soLeituraDoCadastro\(field\)\) return/, '')
      .replace(/\n {2}\/\/ M-526 item 9:[^\n]*\n(?: {2}\/\/[^\n]*\n)? {2}if \(code === CODE_LINHAS_DO_CADASTRO\) \{\n {4}void loadLinhasDoCadastro\(\)\n {4}return LINHAS_DO_CADASTRO\n {2}\}/, '')
    for (const nome of ['startEditProduct', 'erroDoProduto']) {
      const agora = de(source, nome)
      assert.notEqual(semMarca(agora), agora, `${nome} tem o trecho da marca`)
      assert.equal(semMarca(agora), de(fonteAntes, nome), `${nome}: fora a marca, não mudou`)
    }
  }
  console.log('pricing-produtos-do-cadastro-m526: SFC compila ok')
}

celulas.catch((err) => { console.error(err); process.exit(1) })
gradeCelulas.catch((err) => { console.error(err); process.exit(1) })
recusaNaGrade.catch((err) => { console.error(err); process.exit(1) })
