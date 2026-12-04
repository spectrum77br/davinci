// Run from apps/web: node tests/pricing-conferencia-sfc.cjs
// Tabela de Preços › Conferência (04/12/2026, pedido do Marco): a Conferência saiu do Marketing
// e é a sub-aba "Conferência" da Tabela de Preços, por departamento (Celular, Eletro ou Mala).
//  - components/PrecosConferencia.vue: guarda as plataformas marcadas (o ?conf= do endereço) e
//    mostra um relatório por plataforma marcada (components/MarketingConferencia.vue), um
//    embaixo do outro; departamento sem conferência mostra só o aviso;
//  - components/PrecosConferenciaPlataformas.vue: o filtro "Plataforma ▾" de caixinha (no molde
//    dos filtros do Estoque e das Tarefas: "Marcar todas · Limpar"), no lugar da fileira de
//    botões Shopee | Mercado Livre | Amazon; mora na barra do PRIMEIRO relatório, ao lado do
//    Tipo ("semana fechada"), e fica sozinho só quando nenhuma plataforma está marcada.
// Roda os dois <script setup> de verdade (rota e roteador de mentira) e desenha os templates
// no servidor. O relatório em si (números por departamento, Excel ?grupo=, Horários) está no
// marketing-conferencia-sfc.cjs e no marketing-horarios-sfc.cjs; as regras do ?conf=, no
// conferencia-lib.cjs; as fileiras de abas e as permissões, no pricing-tarefas-subaba.cjs e
// no pricing-faturamento.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')
function sfc(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  return descriptor
}
const semComentario = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const semImports = (script) => script.replace(/^import [\s\S]*?from '[^']+'\n/gm, '')

// A lib de verdade (as regras do ?conf= e do departamento).
const L = {}
new Function('exports', 'require', transpile(ler('lib/conferencia.ts')))(L, () => { throw new Error('lib sem import') })

function renderDe(descriptor, rel) {
  const c = compileTemplate({ source: descriptor.template.content, filename: rel, id: path.basename(rel, '.vue') })
  assert.deepEqual(c.errors, [], `${rel}: template compila`)
  const mod = {}
  new Function('exports', 'require', transpile(c.code))(mod, require)
  return mod.render
}

// ------------------------------------------------------------------ os dois SFCs compilam
const REL = 'components/PrecosConferencia.vue'
const REL_FILTRO = 'components/PrecosConferenciaPlataformas.vue'
const conf = sfc(REL)
const filtro = sfc(REL_FILTRO)
for (const [d, rel, nomes] of [
  [conf, REL, ['marcadas', 'variasMarcadas', 'filtroAberto', 'semConferencia', 'aplicar', 'adotar']],
  [filtro, REL_FILTRO, ['aberto', 'rotulo', 'alternar', 'PLATAFORMAS']],
]) {
  const script = compileScript(d, { id: path.basename(rel, '.vue'), inlineTemplate: false })
  for (const b of nomes) assert.ok(script.bindings[b], `${rel}: ${b} exposto ao template`)
  const t = compileTemplate({ source: d.template.content, filename: rel, id: 'x', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(t.errors, [], `${rel}: template compila`)
}
const renderConf = renderDe(conf, REL)
const renderFiltro = renderDe(filtro, REL_FILTRO)

// ------------------------------------------------------------------ PrecosConferencia: o script de verdade
const setupConf = conf.scriptSetup.content
assert.match(setupConf, /defineProps<\{ departamento\?: string; departamentoNome\?: string \}>\(\)/)

function montar({ query = {}, departamento = 'celular', departamentoNome = 'Celular' } = {}) {
  const route = { query: { ...query } }
  const trocas = []
  const router = { replace: (r) => { trocas.push(r); route.query = r.query } }
  const props = Vue.reactive({ departamento, departamentoNome })
  const NOMES = ['marcadas', 'variasMarcadas', 'filtroAberto', 'semConferencia', 'aplicar', 'adotar']
  const s = new Function(
    'ref', 'computed', 'defineProps', 'useRoute', 'useRouter',
    'grupoDoDepartamento', 'linkDasPlataformas', 'plataformasDoLink', 'plataformasEmOrdem',
    `${transpile(semImports(setupConf))}\nreturn { ${NOMES.join(', ')} }`,
  )(Vue.ref, Vue.computed, () => props, () => route, () => router,
    L.grupoDoDepartamento, L.linkDasPlataformas, L.plataformasDoLink, L.plataformasEmOrdem)
  return { s, route, trocas, props }
}

// O que abre marcado: sem ?conf= só a Shopee (a de sempre); o ?conf= do link manda.
assert.deepEqual(montar().s.marcadas.value, ['shopee'])
assert.deepEqual(montar({ query: { conf: 'ml' } }).s.marcadas.value, ['ml'], 'o link do Threema (?conf=ml) abre o Mercado Livre')
assert.deepEqual(montar({ query: { conf: 'amazon,shopee' } }).s.marcadas.value, ['shopee', 'amazon'], 'na ordem de sempre')
assert.deepEqual(montar({ query: { conf: 'nenhuma' } }).s.marcadas.value, [])
assert.deepEqual(montar({ query: { conf: 'coisa' } }).s.marcadas.value, ['shopee'])
assert.equal(montar().s.filtroAberto.value, false, 'o menu do filtro abre fechado')

// Escolher no filtro: o ?conf= muda e o que era da plataforma que estava sozinha na tela (o
// relatório, a conta dos Horários e o segmento antigo) sai do endereço; o resto fica.
{
  const { s, trocas } = montar({ query: { dept: 'mala', execucao: 'e1', horario: 'h1', seg: 'mala', outra: 'x' } })
  s.aplicar(['ml'])
  assert.deepEqual(s.marcadas.value, ['ml'])
  assert.deepEqual(trocas.at(-1), { query: { dept: 'mala', outra: 'x', conf: 'ml' } })
  s.aplicar(['amazon', 'ml', 'shopee'])
  assert.deepEqual(s.marcadas.value, ['shopee', 'ml', 'amazon'], 'sempre Shopee, Mercado Livre, Amazon')
  assert.deepEqual(trocas.at(-1), { query: { dept: 'mala', outra: 'x', conf: 'shopee,ml,amazon' } })
  assert.equal(s.variasMarcadas.value, true)
  s.aplicar(['shopee'])
  assert.deepEqual(trocas.at(-1), { query: { dept: 'mala', outra: 'x' } }, 'só a Shopee não escreve nada no endereço')
  assert.equal(s.variasMarcadas.value, false)
  s.aplicar([])
  assert.deepEqual(s.marcadas.value, [])
  assert.deepEqual(trocas.at(-1), { query: { dept: 'mala', outra: 'x', conf: 'nenhuma' } }, '"Limpar" fica no endereço (F5 não volta para a Shopee)')
  assert.equal(trocas.length, 4, 'uma troca de endereço por escolha (replace, sem encher o histórico)')
}
// Link (do Threema) de um relatório de outra plataforma: o filtro passa a marcar a dele e o
// relatório do link continua aberto.
{
  const { s, trocas } = montar({ query: { dept: 'celular', execucao: 'e-ml', horario: 'h1' } })
  s.adotar('ml')
  assert.deepEqual(s.marcadas.value, ['ml'])
  assert.deepEqual(trocas, [{ query: { dept: 'celular', execucao: 'e-ml', horario: 'h1', conf: 'ml' } }])
  s.adotar('shopee')
  assert.deepEqual(trocas.at(-1), { query: { dept: 'celular', execucao: 'e-ml', horario: 'h1' } })
}
// Departamento que não é Celular, Eletro nem Mala (centro de custo novo): sem conferência.
for (const [dep, sem] of [['celular', false], ['eletro', false], ['mala', false], ['brinquedos', true], [undefined, false], ['', false]]) {
  assert.equal(montar({ departamento: dep }).s.semConferencia.value, sem, `departamento ${dep}`)
}
{
  const { s, props } = montar({ departamento: 'mala' })
  props.departamento = 'brinquedos'
  assert.equal(s.semConferencia.value, true, 'acompanha a troca de departamento')
}

// ------------------------------------------------------------------ PrecosConferencia: o desenho
const tplConf = semComentario(conf.template.content)
// Uma só chamada do relatório, por plataforma marcada, com o departamento aberto; o filtro vai
// pelo slot da barra do PRIMEIRO; com mais de uma na tela, sem link e com o nome da plataforma.
assert.match(tplConf, /<div\s+v-for="\(p, i\) in marcadas"\s+:key="p"\s+:class="i > 0 && 'border-t pt-5'"\s+:data-conferencia-da="p"\s*>\s*<MarketingConferencia\s+:plataforma-fixa="p"\s+:departamento="departamento"\s+:sem-link="variasMarcadas"\s+:com-titulo="variasMarcadas"\s+@outra-plataforma="adotar"\s*>\s*<template v-if="i === 0" #filtro>\s*<PrecosConferenciaPlataformas v-model:aberto="filtroAberto" :marcadas="marcadas" @mudar="aplicar" \/>\s*<\/template>\s*<\/MarketingConferencia>/)
assert.equal((tplConf.match(/<MarketingConferencia\b/g) || []).length, 1)
assert.equal((tplConf.match(/<PrecosConferenciaPlataformas\b/g) || []).length, 2, 'na barra do primeiro relatório ou, sem nenhuma marcada, sozinho')
assert.ok(!/role="tablist"|aba-padrao/.test(tplConf), 'sem a fileira de botões Shopee | Mercado Livre | Amazon')
// A raiz sem folga em cima (o primeiro bloco da aba fica na altura dos das outras).
assert.match(tplConf, /^\s*<div class="min-w-0 space-y-5" data-conferencia-precos>/)

async function desenhar(estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render: renderConf })
  app.config.warnHandler = (msg) => { throw new Error(msg) }
  app.component('MarketingConferencia', {
    inheritAttrs: false,
    props: ['plataformaFixa', 'departamento', 'semLink', 'comTitulo'],
    setup: (p, { slots }) => () => Vue.h('section', {
      'data-relatorio': p.plataformaFixa, 'data-departamento': p.departamento ?? '',
      'data-sem-link': String(p.semLink === true), 'data-com-titulo': String(p.comTitulo === true),
    }, slots.filtro ? slots.filtro() : []),
  })
  app.component('PrecosConferenciaPlataformas', {
    inheritAttrs: false,
    props: ['marcadas', 'aberto'],
    setup: (p) => () => Vue.h('button', { 'data-filtro': p.marcadas.join(',') || 'nenhuma', 'data-aberto': String(p.aberto) }),
  })
  return semComentario(await renderToString(app))
}
const blocos = (html) => [...html.matchAll(/<div class="([^"]*)" data-conferencia-da="(\w+)">(<section[^>]*>)([\s\S]*?)<\/section><\/div>/g)]
  .map((m) => ({ classe: m[1], plataforma: m[2], attrs: m[3], dentro: m[4] }))
const estadoDe = ({ s, props }) => ({ ...s, departamento: props.departamento, departamentoNome: props.departamentoNome })

;(async () => {
  // Uma plataforma (a Shopee de sempre): um relatório, do departamento aberto, com o filtro na barra dele.
  {
    const html = await desenhar(estadoDe(montar({ departamento: 'eletro', departamentoNome: 'Eletro' })))
    const b = blocos(html)
    assert.deepEqual(b.map((x) => x.plataforma), ['shopee'])
    assert.equal(b[0].classe, '', 'o primeiro sem a linha de cima')
    assert.match(b[0].attrs, /data-relatorio="shopee" data-departamento="eletro" data-sem-link="false" data-com-titulo="false"/)
    assert.match(b[0].dentro, /^<button data-filtro="shopee" data-aberto="false"><\/button>$/, 'o filtro dentro da barra do relatório')
    assert.equal((html.match(/data-filtro=/g) || []).length, 1)
    assert.doesNotMatch(html, /data-sem-plataforma|data-sem-conferencia/)
  }
  // Cada departamento só o dele, nas três plataformas.
  for (const dep of ['celular', 'eletro', 'mala']) {
    const html = await desenhar(estadoDe(montar({ departamento: dep, query: { conf: 'shopee,ml,amazon' } })))
    const b = blocos(html)
    assert.deepEqual(b.map((x) => x.plataforma), ['shopee', 'ml', 'amazon'], `${dep}: um relatório por plataforma, na ordem`)
    assert.deepEqual(b.map((x) => x.classe), ['', 'border-t pt-5', 'border-t pt-5'], 'do segundo em diante, uma linha separa')
    for (const x of b) {
      assert.match(x.attrs, new RegExp(`data-departamento="${dep}" data-sem-link="true" data-com-titulo="true"`), `${dep}/${x.plataforma}`)
    }
    // O filtro só na barra do primeiro.
    assert.deepEqual(b.map((x) => /data-filtro=/.test(x.dentro)), [true, false, false])
    assert.match(b[0].dentro, /data-filtro="shopee,ml,amazon"/)
  }
  // Tirar a primeira: o filtro passa para a barra da que virou a primeira (e continua aberto).
  {
    const m = montar({ query: { conf: 'shopee,ml' } })
    m.s.filtroAberto.value = true
    m.s.aplicar(['ml'])
    const b = blocos(await desenhar(estadoDe(m)))
    assert.deepEqual(b.map((x) => x.plataforma), ['ml'])
    assert.match(b[0].dentro, /data-filtro="ml" data-aberto="true"/)
    assert.match(b[0].attrs, /data-sem-link="false" data-com-titulo="false"/, 'sozinha de novo: com link e sem o título')
  }
  // Nenhuma marcada ("Limpar"): o filtro sozinho e o aviso; nenhum relatório.
  {
    const html = await desenhar(estadoDe(montar({ query: { conf: 'nenhuma' } })))
    assert.deepEqual(blocos(html), [])
    assert.doesNotMatch(html, /data-relatorio=/)
    assert.match(html, /<div class="flex flex-wrap items-center gap-2"><button data-filtro="nenhuma" data-aberto="false"><\/button><\/div><div class="[^"]*" data-sem-plataforma> ?Marque uma plataforma para ver a conferência\. ?<\/div>/)
  }
  // Departamento sem conferência: só o aviso, com o nome do botão dele.
  {
    const html = await desenhar(estadoDe(montar({ departamento: 'brinquedos', departamentoNome: 'Brinquedos', query: { conf: 'shopee,ml' } })))
    assert.doesNotMatch(html, /data-relatorio=|data-filtro=|data-sem-plataforma/)
    assert.match(html, /data-sem-conferencia> ?A Conferência é de Celular, Eletro e Mala: Brinquedos não tem conferência\. ?<\/div>/)
  }

  // ---------------------------------------------------------------- o filtro "Plataforma ▾"
  const setupFiltro = filtro.scriptSetup.content
  assert.match(setupFiltro, /const props = defineProps<\{ marcadas: Plataforma\[\] \}>\(\)/)
  assert.match(setupFiltro, /const emit = defineEmits<\{ mudar: \[novas: Plataforma\[\]\] \}>\(\)/)
  assert.match(setupFiltro, /const aberto = defineModel<boolean>\('aberto', \{ default: false \}\)/)
  function montarFiltro(marcadas) {
    const props = Vue.reactive({ marcadas })
    const emitidos = []
    const s = new Function(
      'computed', 'defineProps', 'defineEmits', 'defineModel', 'PLATAFORMAS', 'rotuloFiltroPlataformas',
      `${transpile(semImports(setupFiltro))}\nreturn { aberto, rotulo, alternar, PLATAFORMAS, emit, marcadas: props.marcadas }`,
    )(Vue.computed, () => props, () => (...a) => emitidos.push(a), () => Vue.ref(true), L.PLATAFORMAS, L.rotuloFiltroPlataformas)
    return { s, props, emitidos }
  }
  // Marcar e desmarcar uma caixinha: pede a lista nova (quem guarda é o PrecosConferencia).
  {
    const { s, emitidos } = montarFiltro(['shopee'])
    s.alternar('ml')
    s.alternar('shopee')
    assert.deepEqual(emitidos, [['mudar', ['shopee', 'ml']], ['mudar', []]])
    assert.equal(s.rotulo.value, 'Plataforma: Shopee')
  }
  assert.equal(montarFiltro(['shopee', 'amazon']).s.rotulo.value, 'Plataforma (2)')
  assert.equal(montarFiltro(['shopee', 'ml', 'amazon']).s.rotulo.value, 'Plataforma')

  const tplFiltro = semComentario(filtro.template.content)
  assert.match(tplFiltro, /^\s*<PopoverRoot v-model:open="aberto">/)
  assert.match(tplFiltro, /data-acao="plataforma-conferencia-marcar-todas"\s+@click="emit\('mudar', PLATAFORMAS\.map\(\(p\) => p\.chave\)\)"/)
  assert.match(tplFiltro, /data-acao="plataforma-conferencia-limpar"\s+@click="emit\('mudar', \[\]\)"/)
  assert.match(tplFiltro, /@change="alternar\(p\.chave\)"/)
  async function desenharFiltro(marcadas) {
    const { s } = montarFiltro(marcadas)
    const app = Vue.createSSRApp({ setup: () => ({ ...s, marcadas }), render: renderFiltro })
    app.component('ChevronDown', { render: () => Vue.h('i', { 'data-icone': 'ChevronDown' }) })
    // Popover do reka-ui: aqui sempre aberto, para conferir o menu.
    for (const nome of ['PopoverRoot', 'PopoverTrigger', 'PopoverPortal', 'PopoverContent']) {
      app.component(nome, { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', nome === 'PopoverContent' ? attrs : {}, slots.default?.()) })
    }
    return semComentario(await renderToString(app))
  }
  const texto = (html) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
  {
    const html = await desenharFiltro(['shopee', 'amazon'])
    // O botão: da altura dos outros da barra (32px), com o nome e a setinha.
    assert.match(html, /<button type="button" class="btn btn-sm h-8 py-0" data-filtro-plataforma-conferencia> ?Plataforma \(2\) ?<i data-icone="ChevronDown"[^>]*><\/i><\/button>/)
    // O menu: "Marcar todas · Limpar" no alto e uma caixinha por plataforma, na ordem de sempre.
    const menu = html.slice(html.indexOf('data-menu-plataforma-conferencia'))
    assert.equal(texto(`<${menu}`), 'Marcar todas · Limpar Shopee Mercado Livre Amazon')
    const caixas = [...menu.matchAll(/<input[^>]*>/g)].map((m) => [
      /data-campo="([^"]*)"/.exec(m[0])[1], /\schecked(\s|>|=)/.test(m[0]), /type="checkbox"/.test(m[0]), /class="size-4 accent-primary"/.test(m[0]),
    ])
    assert.deepEqual(caixas, [
      ['plataforma-conferencia-shopee', true, true, true],
      ['plataforma-conferencia-ml', false, true, true],
      ['plataforma-conferencia-amazon', true, true, true],
    ], 'caixinhas na cor do tema, marcadas as que estão na tela')
    assert.ok(!/role="tab"|aba-padrao/.test(html), 'caixinha, não botão de aba')
  }
  assert.match(await desenharFiltro(['ml']), /> ?Plataforma: Mercado Livre ?</)
  assert.match(await desenharFiltro([]), /> ?Plataforma \(0\) ?</)

  // ---------------------------------------------------------------- o relatório recebe o filtro na barra
  // (o resto do MarketingConferencia está no marketing-conferencia-sfc.cjs)
  const rel = semComentario(sfc('components/MarketingConferencia.vue').template.content)
  const iSlot = rel.indexOf('<slot name="filtro" />')
  assert.ok(iSlot > 0, 'o slot do filtro')
  assert.ok(iSlot < rel.indexOf('v-model="tipoNovo"'), 'antes do Tipo ("semana fechada"), na mesma barra')
  assert.match(rel.slice(rel.lastIndexOf('<div', iSlot), iSlot), /^<div class="ml-auto flex flex-wrap items-center gap-2">\s*$/, 'no grupo da direita da barra do relatório')

  // ---------------------------------------------------------------- o Marketing leva para cá
  // (o middleware inteiro é executado no marketing-conferencia-sfc.cjs)
  const mkt = sfc('pages/marketing.vue').scriptSetup.content
  assert.match(mkt, /navigateTo\(\{ path: '\/pricing\/conferencia', query, hash: to\.hash \}, \{ replace: true \}\)/)

  console.log('pricing-conferencia-sfc: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
