// Run from apps/web: node tests/cadastro-financeiro-contas-m1116.cjs
// M-1116 (Prévia 201, 19/12/2026, aprovada pelo dono: "Troque o nome categoria por contas. Crie 3 cadastros em
// subaba no contas. Categoria, grupo e tipo."): Cadastros › Financeiro › Contas. O que este teste trava (o texto
// do pedido):
//   1. a terceira fileira do Financeiro em A–Z (Conta financeira | Contas | Parceiro | Regra de lançamento; o
//      Parceiro modelo virou a subaba Parceiro › Categoria na M-1117) e a QUARTA, no mesmo desenho, com as subabas da aba aberta (Contas: Categoria | Grupo | Tipo,
//      abre na Categoria); nas outras telas nada muda (três fileiras); só administrador;
//   2. o Grupo (/cadastros/financeiro-categoria-grupo): Grupo (à esquerda, digitado) | Ativo; busca, Layout,
//      Atualizar, + Incluir, Selecionar todos, lixeira e "7 grupos · 0 selecionados"; SEM coluna de contagem;
//   3. o Tipo (/cadastros/financeiro-categoria-tipo): Tipo | Aparece em (Pagar, Pagar e Receber, Receber) | Efeito
//      no lucro (Aumenta, Diminui, Não entra) | Ativo; no Incluir, Tipo *, Aparece em * e Efeito no lucro *;
//   4. excluir grupo ou tipo em uso: o motivo e a oferta de desativar, como a Categoria;
//   5. a lista fixa de tipos saiu da tela (Contas › Pagar/Receber e a Regra de lançamento usam o "Aparece em");
//   6. o caminho "Cadastros › Financeiro › Contas › Categoria" (e Grupo, Tipo) no Histórico, na Ajuda e no grupo de
//      acesso; a moldura de quatro fileiras (390px).
// A página de verdade (script e template), por SSR, com a API de mentira e o topo de Cadastros de verdade. Só dados
// FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, nav } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-financeiro-grupo-tipo.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-financeiro-grupo-tipo.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'grupo-tipo' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-financeiro-grupo-tipo.vue', id: 'grupo-tipo', compilerOptions: { isTS: true, bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const lib = {}
new Function('exports', transpile(ler('lib/importacaoFiltros.ts')))(lib)
const libOrdem = {}
new Function('exports', transpile(ler('lib/ordemColunas.ts')))(libOrdem)
const pecaDaOrdem = transpile(ler('composables/useOrdemColunas.ts'))
const fonteSelecao = transpile(ler('composables/useSelecaoLote.ts'))
const COMPONENTES_SELECAO = ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  return [nome, transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content)]
})
// Menus fechados não aparecem (só com `open`); o Layout ▾ (sem `open`), sempre.
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled, ...Object.fromEntries(Object.entries(attrs).filter(([k]) => k.startsWith('data-'))) }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

// Os cadastros (os nomes da carga da M-1115; não são de cliente). Fora de ordem de propósito: a tela põe em A–Z.
const GRUPOS = () => [
  { id: 'g-tx', nome: 'Taxa', ativo: true },
  { id: 'g-co', nome: 'Compras', ativo: true },
  { id: 'g-cc', nome: 'Contas Consumo', ativo: true },
  { id: 'g-fo', nome: 'Folha', ativo: true },
  { id: 'g-ma', nome: 'Material', ativo: true },
  { id: 'g-rc', nome: 'Reembolso Cliente', ativo: true },
  { id: 'g-tr', nome: 'Transporte', ativo: false },
]
const TIPOS = () => [
  { id: 't-re', nome: 'Receita', aparece_em: 'receber', efeito: 'aumenta', ativo: true },
  { id: 't-de', nome: 'Despesa', aparece_em: 'pagar', efeito: 'diminui', ativo: true },
  { id: 't-fo', nome: 'Fora do resultado', aparece_em: 'ambos', efeito: 'nao_entra', ativo: true },
]
// Quantas categorias usam cada um (o que segura o Excluir, como o servidor).
const EM_USO = { 'g-cc': 4, 'g-co': 4, 't-de': 52 }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

async function pagina(aba, { guardado = {}, admin = true, lista } = {}) {
  const ehTipo = aba === 'financeiro-categoria-tipo'
  const ROTA = ehTipo ? '/api/financeiro/categoria-tipos' : '/api/financeiro/categoria-grupos'
  const chamadas = []
  const montados = []
  const servidor = { lista: lista ?? (ehTipo ? TIPOS() : GRUPOS()), recusar: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(Vue.toRaw(body))] : [])])
    if (servidor.recusar) { const r = servidor.recusar; servidor.recusar = null; throw r }
    if (url === `${ROTA}/excluir-varios`) {
      const n = (i) => EM_USO[i] ?? 0
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((i) => [i, n(i) ? `em uso em ${n(i)} categorias` : 'sem uso'])), recusados: [] }
      const excluidos = []
      const recusados = []
      for (const i of body.ids) {
        if (n(i)) recusados.push({ id: i, nome: servidor.lista.find((c) => c.id === i).nome, motivo: `Em uso em ${n(i)} categorias.` })
        else { excluidos.push(i); servidor.lista = servidor.lista.filter((c) => c.id !== i) }
      }
      return { excluidos, recusados, notas: [] }
    }
    if (url !== ROTA && !url.startsWith(`${ROTA}/`)) throw new Error(`rota inesperada ${url}`)
    const id = url.split('/')[4]
    if (method === 'GET') return structuredClone(servidor.lista)
    if (method === 'POST') {
      const criado = { id: 'novo1', ...body }
      servidor.lista.push(criado)
      return structuredClone(criado)
    }
    const i = servidor.lista.findIndex((c) => c.id === id)
    Object.assign(servidor.lista[i], body)
    return structuredClone(servidor.lista[i])
  }
  const rota = `/cadastros/${aba}`
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.computed(() => admin),
    useRoute: () => ({ path: rota, params: { aba } }),
    localStorage: { getItem: (k) => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v }, removeItem: (k) => { delete guardado[k] } },
  }
  let ordem
  let selecao
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: (f) => montados.push(f), onBeforeUnmount: () => {} }
    if (n === '~/composables/useOrdemColunas') {
      const peca = {}
      new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, requerer, globais.localStorage)
      return { useOrdemColunas: (...a) => (ordem = peca.useOrdemColunas(...a)) }
    }
    if (n === '~/composables/useSelecaoLote') {
      selecao ??= (() => { const m = {}; new Function('exports', 'require', fonteSelecao)(m, requerer); return m })()
      return selecao
    }
    if (n === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
    return { 'reka-ui': reka, '~/lib/importacaoFiltros': lib, '~/lib/ordemColunas': libOrdem, '~/assets/css/ordemColunas.css': {} }[n] ?? require(n)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  montados.forEach((f) => f())
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    registrarTopo(app, { user: { role: admin ? 'admin' : 'user', status: 'active' }, rota })
    for (const [nome, fonteC] of COMPONENTES_SELECAO) {
      const c = { exports: {} }
      new Function('require', 'module', 'exports', fonteC)(requerer, c, c.exports)
      app.component(nome, c.exports.default)
    }
    const ctx = {}
    const corpoDaPagina = await renderToString(app, ctx)
    return (corpoDaPagina + Object.values(ctx.teleports || {}).join('')).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  return {
    p, chamadas, servidor, guardado, html, assentar, ordem: () => ordem,
    row: (id) => p.linhas.find((c) => c.id === id),
    async editarNome(id, valor) {
      const e = campo()
      p.preencher(this.row(id), e)
      e.target.value = valor
      p.aoSair(this.row(id), e)
      await assentar()
    },
    gravacoes: () => chamadas.filter(([m]) => m !== 'GET'),
  }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const corpo = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)]
  .map((tr) => [...tr[0].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])))
const fileiras = (h) => [...h.matchAll(/<nav\b[\s\S]*?<\/nav>/g)].map((m) => [...m[0].matchAll(/<a href="[^"]*" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (a[1].includes('aba-ativa') ? '*' : '') + texto(a[2])))
const ADMIN = { role: 'admin', status: 'active' }

// O topo sozinho (CadastrosTopo + CadastrosSubAbas de verdade) numa rota: as fileiras.
async function topo(rota, user = ADMIN) {
  const app = Vue.createSSRApp({ render: () => Vue.h(Vue.resolveComponent('CadastrosTopo'), null, { default: () => Vue.h(Vue.resolveComponent('CadastrosSubAbas')) }) })
  registrarTopo(app, { user, rota })
  return fileiras(await renderToString(app))
}

;(async () => {
  // ─────────────── 1. as fileiras: a terceira em A–Z e a quarta (só a da aba com abas dentro)
  {
    const fin = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
    assert.deepEqual(fin.abas.map((t) => t.label), ['Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'])
    const contas = fin.abas.find((t) => t.label === 'Contas')
    assert.deepEqual(contas.abas, [
      { to: '/cadastros/financeiro-categoria', label: 'Categoria', adminOnly: true },
      { to: '/cadastros/financeiro-categoria-grupo', label: 'Grupo', adminOnly: true },
      { to: '/cadastros/financeiro-categoria-tipo', label: 'Tipo', adminOnly: true },
    ], 'Categoria | Grupo | Tipo, em A–Z, só administrador; a Categoria no endereço de antes')
    assert.equal(contas.resource, undefined)
    assert.deepEqual(nav.tabRoutes(contas), ['/cadastros/financeiro-categoria', '/cadastros/financeiro-categoria-grupo', '/cadastros/financeiro-categoria-tipo'])
    // O clique em Contas abre na Categoria; o Financeiro continua abrindo no Parceiro.
    const vistas = nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN).find((t) => t.label === 'Financeiro')
    assert.equal(vistas.to, '/cadastros/financeiro-parceiro')
    assert.equal(nav.allowedTabs(vistas.abas, ADMIN).find((t) => t.label === 'Contas').to, '/cadastros/financeiro-categoria')
    // Quem não é administrador não vê nada do Financeiro.
    const tudo = { view: true, edit: true, delete: true }
    assert.ok(!nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'user', status: 'active', permissions: { cadastro_produtos: tudo, financeiro_pagar: tudo } }).some((t) => t.label === 'Financeiro'))
    // O clique em Cadastros (menu lateral e /cadastros) não muda: Centro de custo.
    assert.equal(nav.destinoDoGrupo(nav.TABS_CADASTROS, ADMIN), '/cadastros/centro-custo')
    // A aba Contas da PRIMEIRA fileira (contas das plataformas) é outra e não muda.
    assert.deepEqual(nav.TABS_CADASTROS_CONTAS.map((t) => t.label), ['Contas', 'Celular', 'E-mail', 'Plataforma', 'Servidor'])

    // As quatro fileiras em cada subaba da Contas, com a da tela marcada.
    for (const [rota, quarta] of [
      ['/cadastros/financeiro-categoria', ['*Categoria', 'Grupo', 'Tipo']],
      ['/cadastros/financeiro-categoria-grupo', ['Categoria', '*Grupo', 'Tipo']],
      ['/cadastros/financeiro-categoria-tipo', ['Categoria', 'Grupo', '*Tipo']],
    ]) {
      const f = await topo(rota)
      assert.equal(f.length, 4, rota)
      assert.ok(f[0].includes('*Cadastros'), rota)
      assert.ok(f[1].includes('*Financeiro'), rota)
      assert.deepEqual(f[2], ['Conta financeira', '*Contas', 'Parceiro', 'Regra de lançamento'], rota)
      assert.deepEqual(f[3], quarta, rota)
    }
    // Nas outras telas nada muda: três fileiras (as do Parceiro têm a quarta desde a M-1117:
    // cadastro-financeiro-m726.cjs e cadastro-financeiro-modelo-m972.cjs; as da Conta financeira, desde a M-1119:
    // cadastro-conta-financeira-m1119.cjs).
    for (const rota of ['/cadastros/financeiro-regra-lancamento', '/cadastros/produtos-cor', '/cadastros/centro-custo']) {
      assert.equal((await topo(rota)).length, 3, rota)
    }
    // A quarta fileira no componente: o mesmo RouteTabs (mesmo desenho), só com a aba que tem abas dentro.
    const sub = ler('components/CadastrosSubAbas.vue')
    assert.match(sub, /<RouteTabs\s+v-if="aba\?\.abas"\s+:tabs="aba\.abas"\s+mesmo-com-uma/)
    // A moldura: quatro fileiras = mais 50px (390).
    assert.match(ler('components/CadastrosTopo.vue'), /moldura desconta mais 50px: 390/)
    assert.ok(tpl.includes('lg:max-h-[max(240px,calc(100vh-390px))]'))
  }

  // ─────────────── 1b. a página: um endereço por subaba, só administrador
  {
    assert.match(fonte, /definePageMeta\(\{\n  path: '\/cadastros\/:aba\(financeiro-categoria-grupo\|financeiro-categoria-tipo\)',\n  \/\/ [^\n]*\n  key: \(r\) => r\.path,\n  middleware: \['admin'\],\n\}\)/)
    assert.match(tpl, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*<CadastrosTopo>\s*<CadastrosSubAbas \/>/)
    const { createRouter, createMemoryHistory } = require('vue-router')
    const caminho = /path: '([^']+)'/.exec(fonte)[1]
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: caminho, name: 'gt', component: {} }, { path: '/cadastros/financeiro-categoria', name: 'cat', component: {} }] })
    assert.deepEqual(router.resolve('/cadastros/financeiro-categoria-grupo').matched.map((m) => m.name), ['gt'])
    assert.equal(router.resolve('/cadastros/financeiro-categoria-grupo').params.aba, 'financeiro-categoria-grupo')
    assert.deepEqual(router.resolve('/cadastros/financeiro-categoria-tipo').matched.map((m) => m.name), ['gt'])
    assert.deepEqual(router.resolve('/cadastros/financeiro-categoria').matched.map((m) => m.name), ['cat'])
    const aviso = console.warn
    console.warn = () => {}
    assert.deepEqual(router.resolve('/cadastros/financeiro-categoria-outra').matched, [])
    console.warn = aviso
    assert.doesNotMatch(fonte, /bling/i)
  }

  // ─────────────── 2. o Grupo: colunas, barra, A–Z, sem contagem
  {
    const t = await pagina('financeiro-categoria-grupo')
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/financeiro/categoria-grupos']])
    const f = fileiras(h)
    assert.equal(f.length, 4)
    assert.deepEqual(f[3], ['Categoria', '*Grupo', 'Tipo'])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.deepEqual(titulos(h), ['', 'Grupo', 'Ativo'], 'Grupo | Ativo, sem coluna de contagem')
    assert.deepEqual(corpo(h), [
      ['', 'Compras', 'Sim'], ['', 'Contas Consumo', 'Sim'], ['', 'Folha', 'Sim'], ['', 'Material', 'Sim'],
      ['', 'Reembolso Cliente', 'Sim'], ['', 'Taxa', 'Sim'], ['', 'Transporte', 'Não'],
    ], 'A–Z')
    const lados = [...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1])
    assert.deepEqual(lados, ['left', 'center'])
    assert.doesNotMatch(texto(tabela(h)), /categoria|\d/i, 'nada de contagem de categorias na tabela')
    // A barra: busca | Layout | Atualizar | + Incluir | Selecionar todos | lixeira | "7 grupos · 0 selecionados".
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(h, /placeholder="buscar grupo\.\.\."/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 7 grupos · 0 selecionados/)
    // O padrão estético da Categoria: a tabela do tema, sem cor fixa, sem fundo nas células, sem <select>.
    assert.match(h, /<table class="tabela-padrao w-full border-collapse" data-tabela-financeiro="financeiro-categoria-grupo"/)
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
    assert.doesNotMatch(tabela(h).split('<tbody>')[1], /<td\b[^>]*class="[^"]*\bbg-/)
    assert.doesNotMatch(tabela(h), /data-icone="ChevronDown"|<select\b|border-(l|r|x)\b/)
    // A busca olha o nome.
    t.p.busca = 'consumo'
    h = await t.html()
    assert.deepEqual(corpo(h), [['', 'Contas Consumo', 'Sim']])
    t.p.busca = ''
    // O Layout: as colunas e o Filtrar; esconder fica neste navegador, numa chave só do Grupo.
    h = await t.html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'ativo'])
    t.p.marcarValor('ativo', t.p.opcoes.ativo.find((o) => o.rotulo === 'Sim').valor, false)
    await t.assentar()
    assert.deepEqual(t.p.visiveis.map((r) => r.nome), ['Transporte'])
    t.p.marcarValores('ativo', true)
    t.p.mostrarColuna('ativo', false)
    h = await t.html()
    assert.deepEqual(titulos(h), ['', 'Grupo'])
    assert.deepEqual(t.guardado, { 'categoriaGrupos.colunasOcultas': 'ativo' })
    // Nenhum cadastrado.
    const v = await pagina('financeiro-categoria-grupo', { lista: [] })
    assert.match(texto(tabela(await v.html())), /Nenhum grupo cadastrado/)
  }

  // ─────────────── 2b. o Grupo: incluir, editar e a recusa do nome repetido
  {
    const t = await pagina('financeiro-categoria-grupo')
    const { p, gravacoes, servidor } = t
    p.abrirNovo()
    let h = await t.html()
    const novaLinha = (x) => tabela(x).split('data-linha="novo"')[1].split('</tr>')[0]
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Grupo *'])
    assert.match(novaLinha(h), /data-celula="ativo"><div class="flex items-center justify-center gap-1"><input type="checkbox" class="size-4 shrink-0 accent-primary" aria-label="Ativo" data-novo-ativo checked><button[^>]*data-acao="salvar">Salvar<\/button><button[^>]*data-acao="cancelar">Cancelar<\/button><\/div>/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" disabled[^>]*data-acao="incluir"/)
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha o Grupo\./)
    assert.deepEqual(gravacoes(), [])
    p.novo.nome = '  Impostos  '
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/financeiro/categoria-grupos', { nome: 'Impostos', ativo: true }]])
    assert.doesNotMatch(h, /data-linha="novo"/)
    assert.deepEqual(corpo(h).map((l) => l[1]), ['Compras', 'Contas Consumo', 'Folha', 'Impostos', 'Material', 'Reembolso Cliente', 'Taxa', 'Transporte'], 'o novo no lugar da A–Z')
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 8 grupos · 0 selecionados/)
    // Editar: o nome digitado na célula e o Ativo pelo menu.
    await t.editarNome('g-tx', 'Taxa')
    assert.equal(gravacoes().length, 1, 'sem mudança, nada')
    await t.editarNome('g-tx', '')
    assert.match(await t.html(), /role="alert"[^>]*>.*O Grupo é obrigatório\./)
    await t.editarNome('g-tx', ' Taxas ')
    p.escolher(t.row('g-tr'), 'ativo', true)
    p.escolher(t.row('g-co'), 'ativo', true)
    await t.assentar()
    assert.deepEqual(gravacoes().slice(1), [
      ['PATCH', '/api/financeiro/categoria-grupos/g-tx', { nome: 'Taxas' }],
      ['PATCH', '/api/financeiro/categoria-grupos/g-tr', { ativo: true }],
    ])
    p.abrirMenu('ativo', t.row('g-fo'), true)
    h = await t.html()
    assert.deepEqual([...h.split('data-menu="ativo"')[1].split('</div>')[0].matchAll(/<span>([^<]*)<\/span>/g)].map((m) => m[1]), ['Sim', 'Não'])
    // A recusa do servidor (nome repetido) aparece com a frase dele e a célula volta.
    servidor.recusar = recusa(409, { code: 'grupo_repetido', mensagem: 'Já existe um grupo com este nome.' })
    await t.editarNome('g-ma', 'Compras')
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Já existe um grupo com este nome\./)
    assert.match(tabela(h).split('data-linha="g-ma"')[1].split('</tr>')[0], /Material/)
    // Quem não é administrador: + Incluir desligado.
    const u = await pagina('financeiro-categoria-grupo', { admin: false })
    assert.match(await u.html(), /<button type="button" class="btn btn-sm h-7 py-0" disabled title="Só administrador" data-acao="incluir"/)
  }

  // ─────────────── 4. excluir em uso: o motivo e a oferta de desativar
  {
    const t = await pagina('financeiro-categoria-grupo')
    const { p, gravacoes, servidor } = t
    for (const id of ['g-cc', 'g-co', 'g-tx']) p.selecao.alternar(t.row(id))
    let h = await t.html()
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 7 grupos · 3 selecionados/)
    await p.selecao.abrir(p.selecao.excluir)
    h = await t.html()
    assert.deepEqual([...h.split('data-lista-selecao')[1].split('</ul>')[0].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => texto(m[1])), ['Compras (em uso em 4 categorias)', 'Contas Consumo (em uso em 4 categorias)', 'Taxa (sem uso)'])
    assert.match(texto(h.split('data-aviso="em-uso"')[1]), /^>\s*O grupo em uso não sai: continua na lista e pode ser desativado\./)
    await p.selecao.confirmar()
    h = await t.html()
    assert.deepEqual(gravacoes().map(([m, u, b]) => [m, u, b.so_conferir === true]), [
      ['POST', '/api/financeiro/categoria-grupos/excluir-varios', true],
      ['POST', '/api/financeiro/categoria-grupos/excluir-varios', false],
    ])
    assert.ok(!servidor.lista.some((g) => g.id === 'g-tx'), 'o sem uso saiu')
    assert.match(texto(h), /1 excluído; 2 recusados/)
    assert.match(texto(h), /Em uso em 4 categorias\./)
    assert.match(texto(h.split('data-aviso="desativar-recusados"')[1]), /^> Os 2 grupos que não puderam sair podem ser desativados: ficam no cadastro, como inativos\. Desativar/)
    await p.desativarRecusados()
    await t.assentar()
    assert.deepEqual(gravacoes().slice(2), [
      ['PATCH', '/api/financeiro/categoria-grupos/g-co', { ativo: false }],
      ['PATCH', '/api/financeiro/categoria-grupos/g-cc', { ativo: false }],
    ])
    h = await t.html()
    assert.doesNotMatch(h, /data-aviso="desativar-recusados"/)
    assert.deepEqual(corpo(h).slice(0, 2), [['', 'Compras', 'Não'], ['', 'Contas Consumo', 'Não']])
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 6 grupos · 0 selecionados/)
    // Um só: no singular.
    const um = await pagina('financeiro-categoria-tipo')
    um.p.selecao.alternar(um.row('t-de'))
    await um.p.selecao.abrir(um.p.selecao.excluir)
    await um.p.selecao.confirmar()
    const h1 = await um.html()
    assert.match(texto(h1), /Em uso em 52 categorias\./)
    assert.match(texto(h1.split('data-aviso="desativar-recusados"')[1]), /^> O tipo que não pôde sair pode ser desativado: fica no cadastro, como inativo\. Desativar/)
  }

  // ─────────────── 3. o Tipo: colunas, Incluir com os três obrigatórios, Aparece em recusado
  {
    const t = await pagina('financeiro-categoria-tipo')
    const { p, gravacoes, servidor } = t
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/financeiro/categoria-tipos']])
    assert.deepEqual(fileiras(h)[3], ['Categoria', 'Grupo', '*Tipo'])
    assert.deepEqual(titulos(h), ['', 'Tipo', 'Aparece em', 'Efeito no lucro', 'Ativo'], 'sem coluna de contagem')
    assert.deepEqual(corpo(h), [
      ['', 'Despesa', 'Pagar', 'Diminui', 'Sim'],
      ['', 'Fora do resultado', 'Pagar e Receber', 'Não entra', 'Sim'],
      ['', 'Receita', 'Receber', 'Aumenta', 'Sim'],
    ])
    assert.deepEqual([...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1]), ['left', 'center', 'center', 'center'])
    assert.match(h, /placeholder="buscar tipo\.\.\."/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 3 tipos · 0 selecionados/)
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'aparece_em', 'efeito', 'ativo'])
    // Os menus: Aparece em (Pagar, Pagar e Receber, Receber) e Efeito no lucro (Aumenta, Diminui, Não entra).
    p.abrirMenu('aparece_em', t.row('t-re'), true)
    h = await t.html()
    assert.deepEqual([...h.split('data-menu="aparece_em"')[1].split('</div>')[0].matchAll(/<span>([^<]*)<\/span>/g)].map((m) => m[1]), ['Pagar', 'Pagar e Receber', 'Receber'])
    p.abrirMenu('efeito', t.row('t-re'), true)
    h = await t.html()
    assert.deepEqual([...h.split('data-menu="efeito"')[1].split('</div>')[0].matchAll(/<span>([^<]*)<\/span>/g)].map((m) => m[1]), ['Aumenta', 'Diminui', 'Não entra'])
    p.abrirMenu('efeito', t.row('t-re'), false)
    // Incluir: Tipo *, Aparece em * e Efeito no lucro * obrigatórios.
    p.abrirNovo()
    h = await t.html()
    assert.deepEqual(corpo(h)[0], ['', '', 'Aparece em *', 'Efeito no lucro *', 'Salvar Cancelar'])
    assert.deepEqual([...tabela(h).split('data-linha="novo"')[1].split('</tr>')[0].matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Tipo *'])
    p.novo.nome = 'Investimento'
    p.escolher(p.novo, 'aparece_em', 'ambos')
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha o Tipo, o Aparece em e o Efeito no lucro\./)
    assert.deepEqual(gravacoes(), [])
    p.escolher(p.novo, 'efeito', 'nao_entra')
    h = await t.html()
    assert.deepEqual(corpo(h)[0].slice(2, 4), ['Pagar e Receber *', 'Não entra *'])
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/financeiro/categoria-tipos', { nome: 'Investimento', aparece_em: 'ambos', efeito: 'nao_entra', ativo: true }]])
    assert.deepEqual(corpo(h).map((l) => l[1]), ['Despesa', 'Fora do resultado', 'Investimento', 'Receita'])
    // Editar o "Aparece em": o servidor recusa tirar o lado em uso; a frase dele aparece e a célula volta.
    servidor.recusar = recusa(409, { code: 'tipo_em_uso_no_lado', mensagem: 'Não dá para tirar Pagar: 3 contas a pagar usam categoria deste tipo.' })
    p.escolher(t.row('t-de'), 'aparece_em', 'receber')
    await t.assentar()
    h = await t.html()
    assert.deepEqual(gravacoes().slice(1), [['PATCH', '/api/financeiro/categoria-tipos/t-de', { aparece_em: 'receber' }]])
    assert.match(h, /role="alert"[^>]*>.*Não dá para tirar Pagar: 3 contas a pagar usam categoria deste tipo\./)
    assert.deepEqual(corpo(h)[0], ['', 'Despesa', 'Pagar', 'Diminui', 'Sim'])
    // Aceito: grava só o que mudou.
    p.escolher(t.row('t-re'), 'aparece_em', 'ambos')
    p.escolher(t.row('t-re'), 'efeito', 'aumenta')
    await t.assentar()
    assert.deepEqual(gravacoes().slice(2), [['PATCH', '/api/financeiro/categoria-tipos/t-re', { aparece_em: 'ambos' }]])
    assert.deepEqual(corpo(await t.html()).at(-1), ['', 'Receita', 'Pagar e Receber', 'Aumenta', 'Sim'])
    // A chave do Layout é só do Tipo.
    p.mostrarColuna('efeito', false)
    await t.html()
    assert.deepEqual(t.guardado, { 'categoriaTipos.colunasOcultas': 'efeito' })
  }

  // ─────────────── 5. a lista fixa de tipos saiu da tela
  {
    const fc = {}
    new Function('exports', 'require', transpile(ler('lib/financeiroContas.ts')))(fc, (n) => (n.startsWith('~/lib/') ? (() => { const m = {}; new Function('exports', 'require', transpile(ler(`${n.slice(2)}.ts`)))(m, require); return m })() : require(n)))
    assert.equal(fc.ABAS.pagar.tiposCategoria, undefined)
    assert.equal(fc.ABAS.receber.tiposCategoria, undefined)
    assert.deepEqual(['pagar', 'receber', 'ambos', '', null].map((a) => [fc.apareceNa(a, 'pagar'), fc.apareceNa(a, 'receber')]), [[true, false], [false, true], [true, true], [false, false], [false, false]])
    for (const arq of ['lib/financeiroContas.ts', 'components/ContasTabela.vue', 'pages/cadastro-financeiro-regra-lancamento.vue', 'pages/cadastro-financeiro-categoria.vue', ARQUIVO]) {
      assert.doesNotMatch(ler(arq), /'fora_resultado'|TIPOS_PAGAR|TIPOS_RECEBER|tiposCategoria\b(?!.*M-1116)/, arq)
    }
    assert.match(ler('components/ContasTabela.vue'), /categorias\.value = \(v\.categorias \?\? \[\]\)\.filter\(\(x\) => apareceNa\(x\.aparece_em, tipo\)\)/)
    assert.match(ler('pages/cadastro-financeiro-regra-lancamento.vue'), /\.filter\(\(c\) => c\.ativa && apareceNa\(c\.aparece_em, lado\)\)/)
  }

  // ─────────────── 6. o caminho no Histórico, na Ajuda e no grupo de acesso
  {
    const hnomes = ler('../api/app/historico/nomes.py')
    for (const [pag, nome] of [
      ['/cadastros/financeiro-categoria', 'Cadastros › Financeiro › Contas › Categoria'],
      ['/cadastros/financeiro-categoria-grupo', 'Cadastros › Financeiro › Contas › Grupo'],
      ['/cadastros/financeiro-categoria-tipo', 'Cadastros › Financeiro › Contas › Tipo'],
      ['/api/financeiro/categorias', 'Cadastros › Financeiro › Contas › Categoria'],
      ['/api/financeiro/categoria-grupos', 'Cadastros › Financeiro › Contas › Grupo'],
      ['/api/financeiro/categoria-tipos', 'Cadastros › Financeiro › Contas › Tipo'],
    ]) assert.ok(hnomes.includes(`"${pag}": "${nome}"`), pag)
    assert.ok(hnomes.includes('"Cadastros › Financeiro › Categoria": "Cadastros › Financeiro › Contas › Categoria"'), 'o nome de antes sai com o de hoje')
    assert.match(ler('../api/app/historico/locais.py'), /"Cadastros › Financeiro": \{"Contas": \(\)\}/)
    assert.match(ler('pages/cadastro-financeiro-regra-lancamento.vue'), /texto: 'de Cadastros › Financeiro › Contas › Categoria\./)
    assert.match(ler('pages/cadastro-financeiro-modelo.vue'), /Cadastros › Financeiro › Contas › Categoria que a conta/)
    assert.match(ler('lib/acessoGrupos.ts'), /inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, /)
  }

  console.log('cadastro-financeiro-contas-m1116: ok')
})().catch((e) => { console.error(e); process.exit(1) })
