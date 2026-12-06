// Run from apps/web: node tests/pricing-produtos-do-cadastro-m526.cjs
// Tela Vendas — M-526 item 9 (06/12/2026): depois da carga das linhas pelo cadastro (o servidor diz
// em GET /api/pricing/linhas-do-cadastro), ninguém inclui nem exclui linha e os kits e o custo da
// grade ficam só leitura, com a dica "vem do cadastro do produto"; o Catálogo segue. Antes da carga
// (ou sem a resposta do servidor), como era. A recusa do servidor (409 linhas_do_cadastro, no PATCH
// da célula) vira a frase no aviso "Não salvou …". M-529 (06/12/2026): a sub-aba Produtos saiu de vez
// (Incluir, Excluir, o aviso dela e as células SKU/Produto/Tabela/EAN saíram junto); as pendências
// do acerto foram para cima da grade (pricing-sem-subaba-produtos-m529.cjs). Executa as funções
// reais da página (API falsa), renderiza os pedaços do template de verdade (Vue SSR), avalia os
// cliques e compila o SFC.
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
  'linhasDoCadastroLigado', 'pendenciasDoCadastro', 'soLeituraDoCadastro', 'loadLinhasDoCadastro']
const EXPOR = ['LINHAS_DO_CADASTRO', 'DICA_DO_CADASTRO', 'linhasDoCadastro', 'linhasDoCadastroLigado', 'pendenciasDoCadastro',
  'soLeituraDoCadastro', 'loadLinhasDoCadastro']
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

  // M-529: os erros de incluir/excluir (erroDaLinha) e da sub-aba (erroDoProduto) saíram com ela; a
  // recusa da célula da grade está no 4c (o _patchProduct real).
  assert.ok(indiceDe('erroDaLinha') < 0 && indiceDe('erroDoProduto') < 0)

  // startEditProduct (todas as células da grade): com a marca, o que vem do cadastro não abre; o
  // resto (o Catálogo) abre. Sem a marca, tudo abre como antes.
  for (const resposta of [LIGADO, DESLIGADO]) {
    const editing = ref(null)
    const ctx = {
      api: apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': resposta }).api, canEditProdutos: ref(true), editing,
      editValue: ref(''), commitEditProduct: () => {}, focusEditInput: () => {},
    }
    const s = modulo([...NOMES, 'startEditProduct'], ctx, [...EXPOR, 'startEditProduct'])
    await s.loadLinhasDoCadastro()
    const linha = { id: 'p1', sku: 'dg052', name: 'Doogee', product_type: 1, cost_kit1: 900, cost_kit3: 950, preco_catalogo: '1200.00' }
    for (const f of ['sku', 'name', 'product_type', 'cost_kit1', 'cost_kit3', 'preco_catalogo']) {
      editing.value = null
      s.startEditProduct(linha, f)
      const abre = !resposta.ligado || f === 'preco_catalogo'
      assert.deepEqual(editing.value, abre ? { id: 'p1', field: f } : null, `${f} com ligado=${resposta.ligado}`)
    }
  }
  console.log('pricing-produtos-do-cadastro-m526: marca e erros ok')
})().catch((err) => { console.error(err); process.exit(1) })

// ---------- 2 e 3) Incluir e Excluir: saíram com a sub-aba Produtos (M-529)
{
  for (const nome of ['showAddProd', 'newProd', 'addingProd', 'openAddProd', 'submitNewProd', 'deleteProduct', 'toggleActive',
    'loadProducts', 'products', 'productsErr']) {
    assert.ok(indiceDe(nome) < 0, `${nome} saiu`)
  }
  assert.doesNotMatch(semComentarios(tpl), /Adicionar Produto|deleteProduct|data-linhas-do-cadastro/)
  console.log('pricing-produtos-do-cadastro-m526: incluir e excluir (saíram) ok')
}

// ---------- 4) o template de verdade (Vue SSR) e os cliques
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

// ---------- 4c) a recusa da célula na grade (fechamento): a frase sai no aviso "Não salvou …", como as
// outras células da grade que gravam (Ads, margem, prazo). O _patchProduct real, com a API falsa.
// M-529: só a grade (a sub-aba saiu); o Catálogo também grava por aqui e é livre depois da carga.
const recusaNaGrade = (async () => {
  const NOMES_PATCH = [...NOMES, 'parseDec', 'nomeDaCelula', '_patchProduct']
  const ID = '11111111-1111-1111-1111-111111111111'
  const montar = (patch) => {
    const r = apiFalsa({ 'GET /api/pricing/linhas-do-cadastro': LIGADO, 'PATCH /api/pricing/products/:id': patch })
    const avisos = []
    const recargas = []
    const linha = { id: ID, sku: 'dg052', name: 'Doogee', cost_kit1: 900, cost_kit3: 950, preco_catalogo: null }
    const ctx = {
      api: r.api, grid: ref({ products: [linha] }), recomputeCellsForProduct: () => {}, flash: () => {}, isAdmin: ref(true),
      loadGrid: async () => { recargas.push('grid') }, toast: { error: (...a) => avisos.push(a) },
    }
    const m = modulo(NOMES_PATCH, ctx, [...EXPOR, '_patchProduct'])
    return { m, ctx, avisos, recargas, r, linha }
  }
  // A recusa do cadastro (409): a frase no aviso; a marca é relida; a célula volta ao salvo.
  {
    const { m, avisos, recargas, r } = montar(recusa())
    await m._patchProduct(ID, 'cost_kit3', '999')
    assert.deepEqual(avisos, [['Não salvou o custo', FRASE]])
    assert.deepEqual(recargas, ['grid'], 'volta ao salvo, como antes')
    assert.deepEqual(r.chamadas, [[`/api/pricing/products/${ID}`, 'PATCH'], ['/api/pricing/linhas-do-cadastro', 'GET']], 'relê a marca')
  }
  // Outra recusa também aparece — em português, nunca o código (revisão: "save_failed" no aviso do dono).
  for (const [erro, texto] of [
    [Object.assign(new Error('500'), { status: 500, data: { detail: { code: 'save_failed' } } }), 'Tente de novo; voltou ao que está salvo.'],
    [Object.assign(new Error('rede'), {}), 'Tente de novo; voltou ao que está salvo.'],
    [Object.assign(new Error('403'), { status: 403, data: { detail: { code: 'forbidden' } } }), 'Sem permissão para alterar o custo.'],
    [Object.assign(new Error('404'), { response: { status: 404 }, data: { detail: { code: 'product_not_found' } } }),
      'Produto não encontrado — recarregue a página.'],
  ]) {
    const { m, avisos } = montar(erro)
    await m._patchProduct(ID, 'cost_kit1', '901')
    assert.deepEqual(avisos, [['Não salvou o custo', texto]], erro.message)
    assert.ok(!/[a-z]+_[a-z]+/.test(avisos[0][1]), `${erro.message}: sem código no aviso`)
  }
  // O Catálogo: o mesmo aviso, com o nome dele.
  {
    const { m, avisos } = montar(Object.assign(new Error('403'), { status: 403 }))
    await m._patchProduct(ID, 'preco_catalogo', '1200')
    assert.deepEqual(avisos, [['Não salvou o Catálogo', 'Sem permissão para alterar o Catálogo.']])
  }
  // Gravado: não avisa.
  {
    const { m, avisos, linha } = montar((opts) => ({ id: ID, sku: 'dg052', ...opts.body }))
    await m._patchProduct(ID, 'cost_kit1', '901')
    await m._patchProduct(ID, 'preco_catalogo', '1200')
    assert.deepEqual(avisos, [])
    assert.equal(linha.preco_catalogo, '1200.00')
  }
  console.log('pricing-produtos-do-cadastro-m526: recusa na grade ok')
})()

// ---------- 5) o template: o Catálogo da grade sem a trava; a marca lida com a grade
{
  // M-529: o Catálogo é digitado na grade e não vem do cadastro: o clique não olha a marca.
  const tdGradeCatalogo = blocoDe(grade, 'data-grade-catalogo', 'td')
  assert.doesNotMatch(tdGradeCatalogo, /soLeituraDoCadastro|linhasDoCadastroLigado/)
  assert.match(tdGradeCatalogo, /startEditProduct\(prod as any, 'preco_catalogo'\)/)
  // A tela não tem botão de importar linhas (a rota recusa do lado do servidor).
  assert.doesNotMatch(setup, /\/api\/pricing\/products\/import/)
  // A marca é lida junto com a grade (antes, com a lista da sub-aba Produtos).
  assert.match(setup, /function carregarExtrasDaTabela\(\) \{[\s\S]*?void loadLinhasDoCadastro\(\)\n\}/)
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
    for (const nome of ['computePrice', 'pushItemsBatch']) {
      const a = de(fonteAntes, nome)
      assert.ok(a, `${nome} existia antes`)
      assert.equal(de(source, nome), a, `${nome} não mudou`)
    }
    // M-529: o toggleActive (sub-aba) saiu; startEditProduct e commitEditProduct só ganharam o trecho da
    // marca (M-526) e perderam o da Validade (a sub-aba saiu) — o resto igual.
    assert.equal(de(source, 'toggleActive'), undefined)
    const semMarca = (t) => t.replace(/\n {2}\/\/ M-526 item 9:[^\n]*\n {2}if \(soLeituraDoCadastro\(field\)\) return/, '')
    const semValidade = (t) => t
      .replace(/\n {2}\/\/ Validade: só produto com certificado[^\n]*\n {2}if \(field === 'certificado_fim' && !p\.certificacao\) return/, '')
      .replace("field === 'certificado_fim' ? p.certificacao?.fim : (p as any)[field]", '(p as any)[field]')
      .replace(/\n {2}\/\/ Validade: o <input type="date">[\s\S]*?\n {2}if \(field === 'certificado_fim' && dataIncompleta\(editInputRef\.value\)\) \{\n {4}productsErr\.value = VALIDADE_INCOMPLETA\n {4}return\n {2}\}/, '')
    for (const nome of ['startEditProduct', 'commitEditProduct']) {
      const antesDe = de(fonteAntes, nome)
      assert.notEqual(semValidade(antesDe), antesDe, `${nome} tinha o trecho da Validade`)
      assert.equal(semMarca(de(source, nome)), semValidade(antesDe), `${nome}: fora a marca e a Validade, não mudou`)
    }
  }
  console.log('pricing-produtos-do-cadastro-m526: SFC compila ok')
}

gradeCelulas.catch((err) => { console.error(err); process.exit(1) })
recusaNaGrade.catch((err) => { console.error(err); process.exit(1) })
