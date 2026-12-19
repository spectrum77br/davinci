// Run from apps/web: node tests/bancos-sfc.cjs
// M-1068 (Financeiro fase 1, 17/12/2026, prévia 187 aprovada): a aba Banco da primeira fileira de
// Cadastros (M-443) virou Cadastros › Cadastros › Financeiro › Conta financeira
// (pages/cadastro-conta-financeira.vue). A página de verdade (script e template), por SSR, com a API de
// mentira e o topo de Cadastros de verdade (as três fileiras). Só dados FALSOS; nenhuma rede.
// O que este teste trava (o texto do pedido):
//   1. a aba nova no grupo Financeiro (A–Z), /bancos leva para ela, a mesma permissão (só administrador);
//   2. as colunas Nome | Tipo | Empresa | Banco / plataforma | Agência | Conta | Saldo inicial | Saca para
//      | Contas de marketplace | Ativa ("—" no vazio; o selo azul-claro "N contas" abre a lista);
//   3. as linhas agrupadas "BANCO · N CONTAS", "CAIXA · N CONTA(S)" (só quando houver) e "CARTEIRA · N
//      CONTAS", cada grupo em A–Z pelo Nome;
//   4. a barra: busca (nome, empresa, banco) | Layout | Atualizar | + Incluir; à direita a peça da M-550
//      com "N contas financeiras · N selecionadas";
//   5. o Incluir: Nome *, Tipo *, Empresa *, Banco *, Agência *, Conta * (esses três só no Banco),
//      Saldo inicial, Ativa (marcada), Salvar e Cancelar; o Nome sugerido "empresa · banco";
//   6. editar na célula (o Saldo inicial pede a senha extra); o padrão estético (12px/11px do
//      .tabela-padrao, sem cor fixa, sem seta dentro da célula).
// O excluir vários (a janela, o uso, as recusas, a seleção que limpa) está em
// tests/bancos-selecao-m554.cjs, com a página no jsdom.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, nav } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-conta-financeira.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-conta-financeira.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'contas-financeiras' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-conta-financeira.vue', id: 'contas-financeiras', compilerOptions: { isTS: true, bindingMetadata: script.bindings, comments: false } })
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
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled, 'data-selo-contas': attrs['data-selo-contas'] }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

const EMPRESAS = [['e1', 'KIA'], ['e2', 'atlas'], ['e3', 'Órion']].map(([id, apelido]) => ({ id, apelido, razao_social: `${apelido} LTDA` }))
const MKT = [
  { id: 's1', nome: 'atlas', plataforma: 'ml', arquivada: false },
  { id: 's2', nome: 'velha', plataforma: 'shopee', arquivada: true },
]
const base = { agencia: null, conta: null, banco: null, saldo_inicial: null, ativa: true, plataforma: null, store_info_id: null, saca_para: null, contas_marketplace: [] }
// Fora de ordem de propósito: a tela agrupa e põe cada grupo em A–Z pelo Nome.
const CONTAS = () => [
  { ...base, id: 'c2', tipo: 'carteira', nome: 'tiktok · solta', company_id: null, empresa: null, plataforma: 'TikTok', store_info_id: 's9' },
  { ...base, id: 'b2', tipo: 'banco', nome: 'kia · bradesco', company_id: 'e1', empresa: 'KIA', banco: 'Bradesco', agencia: '20', conta: '111-1', ativa: false },
  { ...base, id: 'c1', tipo: 'carteira', nome: 'mercado pago · atlas', company_id: 'e2', empresa: 'atlas', plataforma: 'Mercado Pago', store_info_id: 's1', saca_para: 'atlas · itaú' },
  { ...base, id: 'b1', tipo: 'banco', nome: 'atlas · itaú', company_id: 'e2', empresa: 'atlas', banco: 'Itaú', agencia: '1234', conta: '56789-0', saldo_inicial: '1500.50', contas_marketplace: MKT },
]
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

async function pagina(contas = CONTAS(), { guardado = {}, recusar = null } = {}) {
  const chamadas = []
  const montados = []
  const servidor = { contas, recusar, antes: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    await servidor.antes?.(method)
    if (url === '/api/companies') return structuredClone(EMPRESAS)
    if (servidor.recusar) throw servidor.recusar
    if (url === '/api/bancos/excluir-varios') {
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((i) => [i, 'sem uso'])), recusados: [] }
      servidor.contas = servidor.contas.filter((b) => !body.ids.includes(b.id))
      return { excluidos: body.ids, recusados: [], notas: [] }
    }
    const id = url.split('/')[3]
    if (method === 'GET') return structuredClone(servidor.contas)
    if (method === 'POST') {
      const { senha, ...resto } = body
      const criado = { ...base, id: 'novo1', empresa: EMPRESAS.find((e) => e.id === body.company_id)?.apelido ?? null, ...resto }
      servidor.contas.push(criado)
      return structuredClone(criado)
    }
    const i = servidor.contas.findIndex((b) => b.id === id)
    const { senha, ...resto } = body
    Object.assign(servidor.contas[i], resto)
    return structuredClone(servidor.contas[i])
  }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.computed(() => true),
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
    registrarTopo(app, { user: { role: 'admin', status: 'active' }, rota: '/cadastros/financeiro-conta-financeira' })
    for (const [nome, fonteC] of COMPONENTES_SELECAO) {
      const c = { exports: {} }
      new Function('require', 'module', 'exports', fonteC)(requerer, c, c.exports)
      app.component(nome, c.exports.default)
    }
    // A janela da senha vai para o <body> (Teleport): junta o que foi para lá.
    const ctx = {}
    const corpoDaPagina = await renderToString(app, ctx)
    return (corpoDaPagina + Object.values(ctx.teleports || {}).join('')).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  return {
    p, chamadas, servidor, guardado, html, assentar, ordem,
    row: (id) => p.contas.find((b) => b.id === id),
    entrar(id, coluna) { const e = campo(); p.preencher(this.row(id), coluna, e); return e },
    sairDe(id, coluna, e, valor = e.target.value) { e.target.value = valor; p.aoSair(this.row(id), coluna, e) },
    async editar(id, coluna, valor) { this.sairDe(id, coluna, this.entrar(id, coluna), valor); await assentar() },
    gravacoes: () => chamadas.filter(([m]) => m !== 'GET'),
  }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const corpo = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)]
  .map((tr) => [...tr[0].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])))
const fileiras = (h) => [...h.matchAll(/<nav\b[\s\S]*?<\/nav>/g)].map((m) => [...m[0].matchAll(/<a href="[^"]*" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (a[1].includes('aba-ativa') ? '*' : '') + texto(a[2])))
const TITULOS = ['', 'Nome', 'Tipo', 'Empresa', 'Banco / plataforma', 'Agência', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa']

;(async () => {
  // ─────────────── 1. a aba, o endereço antigo e a permissão
  {
    const fin = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
    assert.deepEqual(fin.abas.map((t) => t.label), ['Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'], 'A–Z (M-1094: com a Categoria; M-1103: Parceiro e Parceiro modelo; M-1106: Regra de lançamento; M-1116: a Categoria virou Contas; M-1117: o Parceiro modelo virou a subaba Parceiro › Categoria)')
    assert.deepEqual(fin.abas.find((t) => t.label === 'Conta financeira'), { to: '/cadastros/financeiro-conta-financeira', label: 'Conta financeira', adminOnly: true }, 'a mesma permissão: só administrador')
    assert.ok(!nav.TABS_CADASTROS.some((t) => t.to === '/bancos' || t.label === 'Banco'), 'a aba Banco saiu da primeira fileira')
    assert.match(fonte, /definePageMeta\(\{\s*path: '\/cadastros\/financeiro-conta-financeira',\s*middleware: \['admin'\],\s*\}\)/)
    // /bancos leva para a aba nova (favorito, link), com ou sem maiúsculas e barra no fim.
    const mw = transpile(ler('middleware/bancos-conta-financeira.global.ts'))
    const m = { exports: {} }
    const navigateTo = (para, opcoes) => ({ para, opcoes })
    new Function('module', 'exports', 'defineNuxtRouteMiddleware', 'navigateTo', mw)(m, m.exports, (f) => f, navigateTo)
    const ir = m.exports.default
    for (const de of ['/bancos', '/Bancos/', '/bancos//']) assert.deepEqual(ir({ path: de }), { para: '/cadastros/financeiro-conta-financeira', opcoes: { replace: true } }, de)
    for (const fica of ['/bancos-x', '/cadastros/financeiro-conta-financeira', '/api/bancos']) assert.equal(ir({ path: fica }), undefined, fica)
  }

  // ─────────────── 2 e 3. o topo, a barra, as colunas e os grupos
  {
    const { html, chamadas } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/companies'], ['GET', '/api/bancos']])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    const f = fileiras(h)
    assert.equal(f.length, 3, 'as três fileiras: Cadastros, os grupos e as abas do Financeiro')
    assert.ok(!f[0].includes('Banco') && f[0].includes('*Cadastros'), 'sem a Banco; a aba Cadastros acesa')
    assert.ok(f[1].includes('*Financeiro'))
    assert.deepEqual(f[2], ['*Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'])
    assert.match(h, /<a href="\/cadastros\/financeiro-conta-financeira" class="[^"]*aba-ativa/)
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(h, /placeholder="buscar nome, empresa, banco\.\.\."/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="incluir"><i data-icone="Plus" class="size-4 mr-1"><\/i> Incluir <\/button>/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 4 contas financeiras · 0 selecionadas/)
    assert.deepEqual(titulos(h), TITULOS)
    assert.deepEqual(corpo(h), [
      ['BANCO · 2 CONTAS'],
      ['', 'atlas · itaú', 'Banco', 'atlas', 'Itaú', '1234', '56789-0', '1.500,50', '—', '2 contas', 'Sim'],
      ['', 'kia · bradesco', 'Banco', 'KIA', 'Bradesco', '20', '111-1', '—', '—', '—', 'Não'],
      ['CARTEIRA · 2 CONTAS'],
      ['', 'mercado pago · atlas', 'Carteira', 'atlas', 'Mercado Pago', '—', '—', '—', 'atlas · itaú', '—', 'Sim'],
      ['', 'tiktok · solta', 'Carteira', '—', 'TikTok', '—', '—', '—', '—', '—', 'Sim'],
    ], 'agrupadas (sem Caixa: não há), A–Z pelo Nome; vazio = "—"')
    // A linha de grupo do padrão: uma célula só, 11px negrito, sem caixinha.
    assert.match(tabela(h), /<tr data-grupo="banco"><td colspan="11" class="px-3 py-1\.5 text-left text-\[11px\] font-bold tracking-\[0\.55px\] text-muted-foreground border-b border-border">BANCO · 2 CONTAS<\/td><\/tr>/)
    assert.equal((tabela(h).match(/data-caixa-selecao/g) || []).length, 4, 'a caixinha só nas contas')
    // O selo azul-claro do padrão (o mesmo do PDF) só no banco com contas; abre a lista (abaixo).
    assert.match(tabela(h), /<span class="selo-pdf" data-selo-contas>2 contas<\/span>/)
    assert.equal((tabela(h).match(/data-selo-contas/g) || []).length, 1)
    // Nome, Empresa e Saca para à esquerda; o resto no centro.
    const lados = [...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1])
    assert.deepEqual(lados, ['left', 'center', 'left', 'center', 'center', 'center', 'center', 'left', 'center', 'center'])
    // O padrão estético: a tabela do tema (12px/11px negrito, sem linha vertical), nenhuma cor fixa,
    // sem seta dentro da célula; a tela não cita o Bling.
    assert.match(h, /<table class="tabela-padrao w-full border-collapse"/)
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
    assert.doesNotMatch(tabela(h), /data-icone="ChevronDown"|<select\b/, 'sem seta dentro da célula')
    assert.doesNotMatch(fonte, /bling/i)
    assert.ok(tpl.includes('lg:max-h-[max(240px,calc(100vh-340px))]'), 'moldura de três fileiras')
  }

  // ─────────────── o grupo Caixa só quando houver; o selo abre as contas
  {
    const comCaixa = [...CONTAS(), { ...base, id: 'x1', tipo: 'caixa', nome: 'kia · cofre', company_id: 'e1', empresa: 'KIA' }]
    const t = await pagina(comCaixa)
    let h = await t.html()
    assert.deepEqual(corpo(h).filter((l) => l.length === 1).map((l) => l[0]), ['BANCO · 2 CONTAS', 'CAIXA · 1 CONTA', 'CARTEIRA · 2 CONTAS'])
    assert.deepEqual(corpo(h)[4], ['', 'kia · cofre', 'Caixa', 'KIA', '—', '—', '—', '—', '—', '—', 'Sim'])
    // Grupo sem linha à vista não aparece.
    t.p.busca = 'tiktok'
    h = await t.html()
    assert.deepEqual(corpo(h), [['CARTEIRA · 1 CONTA'], ['', 'tiktok · solta', 'Carteira', '—', 'TikTok', '—', '—', '—', '—', '—', 'Sim']])
    t.p.busca = ''
    t.p.abrirMenu('contas', t.row('b1'), true)
    h = await t.html()
    const menu = h.split('data-menu-contas')[1].split('</div>')[0]
    assert.deepEqual([...menu.matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/g)].map((m) => texto(m[1])), ['ml · atlas', 'shopee · velha (arquivada)'])
  }

  // ─────────────── 4. a busca (nome, empresa, banco) e o Layout
  {
    const t = await pagina()
    const { p } = t
    const ids = async () => { await t.assentar(); return p.visiveis.map((r) => r.id).sort().join() }
    for (const [busca, esperado] of [['ITAU', 'b1'], ['atlas', 'b1,c1'], ['mercado pago', 'c1'], ['tiktok', 'c2'], ['1234', ''], ['56789', ''], ['', 'b1,b2,c1,c2']]) {
      p.busca = busca
      assert.equal(await ids(), esperado, `busca "${busca}" (não olha agência nem conta)`)
    }
    let h = await t.html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'tipo', 'empresa', 'banco', 'agencia', 'conta', 'saldo_inicial', 'saca_para', 'contas_marketplace', 'ativa'])
    // Filtrar pelo Tipo e pela Ativa.
    p.marcarValor('tipo', p.opcoes.tipo.find((o) => o.rotulo === 'Carteira').valor, false)
    assert.equal(await ids(), 'b1,b2')
    p.marcarValor('ativa', p.opcoes.ativa.find((o) => o.rotulo === 'Não').valor, false)
    assert.equal(await ids(), 'b1')
    p.marcarValores('tipo', true)
    p.marcarValores('ativa', true)
    assert.equal(await ids(), 'b1,b2,c1,c2')
    // Esconder fica no navegador (chave nova: as colunas mudaram).
    p.mostrarColuna('agencia', false)
    p.mostrarColuna('conta', false)
    h = await t.html()
    assert.deepEqual(titulos(h), TITULOS.filter((c) => !['Agência', 'Conta'].includes(c)))
    assert.deepEqual(t.guardado, { 'contasFinanceiras.colunasOcultas': 'agencia,conta' })
    assert.equal(corpo(h)[0][0], 'BANCO · 2 CONTAS')
    assert.match(tabela(h), /<td colspan="9" /, 'a linha de grupo ocupa as colunas à vista')
    // A ordem das colunas (M-471) também na chave nova; a caixinha fica na 1ª.
    t.ordem.mover('ativa', 'nome', t.p.COLUNAS.map((c) => c.chave))
    h = await t.html()
    assert.equal(titulos(h)[1], 'Ativa')
    assert.ok(t.guardado['contasFinanceiras.colunasOrdem'].startsWith('["ativa","nome"'))
  }

  // ─────────────── 5. o Incluir
  {
    const t = await pagina([], { guardado: { 'contasFinanceiras.colunasOcultas': 'agencia,conta' } })
    const { p, chamadas, gravacoes } = t
    p.abrirNovo()
    let h = await t.html()
    assert.deepEqual(titulos(h), TITULOS, 'com todas, mesmo as escondidas')
    const novaLinha = (x) => tabela(x).split('data-linha="novo"')[1].split('</tr>')[0]
    // Tipo Banco: Nome *, Tipo *, Empresa *, Banco *, Agência *, Conta *, Saldo inicial, Ativa (marcada), Salvar e Cancelar.
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Banco *', 'Agência *', 'Conta *', 'Saldo inicial'])
    assert.deepEqual(corpo(h)[0], ['', '', 'Banco *', 'Escolher empresa *', '', '', '', '', '—', '—', 'Salvar Cancelar'])
    assert.match(novaLinha(h), /data-celula="ativa"><div class="flex items-center justify-center gap-1"><input type="checkbox" class="size-4 shrink-0 accent-primary" aria-label="Ativa" data-novo-ativa checked><button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar">Salvar<\/button><button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar">Cancelar<\/button><\/div>/)
    assert.doesNotMatch(tpl, /\brequired\b/, 'sem borda vermelha')
    // O Nome sugerido: "empresa · banco" em minúsculas, ao escolher a empresa e o banco.
    p.escolherEmpresa(p.novo, EMPRESAS[0], true)
    assert.equal(p.novo.nome, '', 'sem o banco, nada')
    p.novo.banco = 'Itaú'
    p.aoDigitarNovo('banco')
    assert.equal(p.novo.nome, 'kia · itaú')
    p.escolherEmpresa(p.novo, EMPRESAS[2], true)
    assert.equal(p.novo.nome, 'órion · itaú', 'trocou a empresa: a sugestão acompanha')
    p.novo.nome = 'minha conta'
    p.aoDigitarNovo('nome')
    p.novo.banco = 'Inter'
    p.aoDigitarNovo('banco')
    assert.equal(p.novo.nome, 'minha conta', 'digitou o Nome: a sugestão para')
    // Salvar sem saldo: só os campos do tipo, sem senha.
    Object.assign(p.novo, { agencia: '1', conta: '2' })
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'minha conta', tipo: 'banco', company_id: 'e3', banco: 'Inter', agencia: '1', conta: '2', plataforma: null, saldo_inicial: null, ativa: true }]])
    assert.deepEqual(corpo(h), [['BANCO · 1 CONTA'], ['', 'minha conta', 'Banco', 'Órion', 'Inter', '—', '—', '—', 'Sim']])
    // Carteira: sem banco, agência e conta; a Plataforma; a empresa não é obrigatória.
    chamadas.length = 0
    p.abrirNovo()
    p.escolherTipo(p.novo, 'carteira')
    h = await t.html()
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Plataforma', 'Saldo inicial'])
    assert.deepEqual(corpo(h)[0].slice(2, 7), ['Carteira *', 'Escolher empresa', '', '—', '—'])
    Object.assign(p.novo, { nome: 'temu · loja', plataforma: 'Temu', banco: 'ignorado' })
    p.novo.ativa = false
    p.salvarNovo()
    await t.assentar()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'temu · loja', tipo: 'carteira', company_id: null, banco: null, agencia: null, conta: null, plataforma: 'Temu', saldo_inicial: null, ativa: false }]])
    // Caixa: nada de banco nem plataforma.
    chamadas.length = 0
    p.abrirNovo()
    p.escolherTipo(p.novo, 'caixa')
    h = await t.html()
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Saldo inicial'])
    // Com saldo inicial: a senha extra antes; Cancelar não grava.
    Object.assign(p.novo, { nome: 'kia · cofre', company_id: 'e1', empresa: 'KIA', saldo_inicial: '1.000,00' })
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /data-janela="senha-saldo"/)
    assert.match(h, /type="password"[^>]*aria-label="Senha extra"/)
    assert.match(tpl, /<Teleport to="body">\s*<div v-if="senhaAberta" class="fixed inset-0/, 'no <body>: o fundo cobre a tela toda')
    assert.deepEqual(gravacoes(), [], 'só depois da senha')
    p.fecharSenha()
    assert.doesNotMatch(await t.html(), /data-janela="senha-saldo"/)
    assert.deepEqual(gravacoes(), [])
    p.salvarNovo()
    p.senhaDigitada = 'segredo'
    p.confirmarSenha()
    await t.assentar()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'kia · cofre', tipo: 'caixa', company_id: 'e1', banco: null, agencia: null, conta: null, plataforma: null, saldo_inicial: '1.000,00', ativa: true, senha: 'segredo' }]])
    assert.equal(p.senhaDigitada, '', 'a senha não fica guardada')
    // A recusa do servidor (a senha errada) aparece com a frase dele.
    const r = await pagina([])
    r.p.abrirNovo()
    Object.assign(r.p.novo, { nome: 'x', company_id: 'e1', empresa: 'KIA', banco: 'B', agencia: '1', conta: '2', saldo_inicial: '5' })
    r.servidor.recusar = recusa(403, { code: 'senha_errada', mensagem: 'Senha extra errada' })
    r.p.salvarNovo()
    r.p.senhaDigitada = 'errada'
    r.p.confirmarSenha()
    h = await r.html()
    assert.match(h, /role="alert"[^>]*>.*Senha extra errada/)
    assert.match(novaLinha(h), /value="x"/, 'o digitado fica')
    // Cancelar fecha a linha; o + Incluir desligado com ela aberta.
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" disabled[^>]*data-acao="incluir"/)
    r.p.cancelarNovo()
    assert.doesNotMatch(await r.html(), /data-linha="novo"/)
  }

  // ─────────────── 6. editar na célula
  {
    const t = await pagina()
    const { p, gravacoes, servidor, row, chamadas } = t
    assert.match(tpl, /@blur="aoSair\(row, c\.chave, \$event\)"\s+@keydown\.enter="sair"\s+@keydown\.esc="preencher\(row, c\.chave, \$event\); sair\(\$event\)"/)
    await t.editar('b1', 'nome', 'atlas · itaú')
    assert.deepEqual(gravacoes(), [], 'sem mudança, nada')
    await t.editar('b1', 'nome', ' atlas · itaú pj ')
    await t.editar('b1', 'agencia', '99')
    // Na carteira, a coluna Banco / plataforma é a plataforma.
    await t.editar('c1', 'banco', 'MP')
    assert.deepEqual(gravacoes(), [
      ['PATCH', '/api/bancos/b1', { nome: 'atlas · itaú pj' }],
      ['PATCH', '/api/bancos/b1', { agencia: '99' }],
      ['PATCH', '/api/bancos/c1', { plataforma: 'MP' }],
    ])
    assert.deepEqual([row('b1').nome, row('b1').agencia, row('c1').plataforma], ['atlas · itaú pj', '99', 'MP'])
    // O Saldo inicial: entra em "1.500,50"; mudar pede a senha extra; sem senha, nada.
    chamadas.length = 0
    const e = t.entrar('b1', 'saldo_inicial')
    assert.equal(e.target.value, '1.500,50')
    t.sairDe('b1', 'saldo_inicial', e, '2.000,00')
    await t.assentar()
    assert.equal(p.senhaAberta, true)
    p.fecharSenha()
    await t.assentar()
    assert.deepEqual(gravacoes(), [])
    t.sairDe('b1', 'saldo_inicial', t.entrar('b1', 'saldo_inicial'), '2.000,00')
    p.senhaDigitada = 's'
    p.confirmarSenha()
    await t.assentar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/b1', { saldo_inicial: '2.000,00', senha: 's' }]])
    const celulaDe = (h, id, c) => tabela(h).split(`data-linha="${id}"`)[1].split('</tr>')[0].split(`data-celula="${c}"`)[1].split('</td>')[0]
    // Só com ponto de milhar (revisão da M-1067): "1.500" é mil e quinhentos, não 1,50. Até o
    // servidor responder, a célula já mostra 1.500,00; vai o texto digitado (o servidor lê igual).
    for (const [digitado, naCelula] of [['1.500', '1.500,00'], ['10.000', '10.000,00'], ['1.500.000', '1.500.000,00'], ['1500.50', '1.500,50'], ['1.500,5', '1.500,50']]) {
      let soltar
      servidor.antes = (m) => (m === 'PATCH' ? new Promise((r) => { soltar = r }) : null)
      chamadas.length = 0
      t.sairDe('b1', 'saldo_inicial', t.entrar('b1', 'saldo_inicial'), digitado)
      p.senhaDigitada = 's'
      p.confirmarSenha()
      assert.equal(texto(`<td ${celulaDe(await t.html(), 'b1', 'saldo_inicial')}`), naCelula, digitado)
      assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/b1', { saldo_inicial: digitado, senha: 's' }]])
      servidor.antes = null
      soltar()
      await t.assentar()
    }
    // A carteira lida pela Conciliação não tem saldo inicial digitado: a célula não abre campo.
    const h = await t.html()
    const celula = (id, c) => celulaDe(h, id, c)
    assert.doesNotMatch(celula('c1', 'saldo_inicial'), /<input/)
    assert.match(celula('b1', 'saldo_inicial'), /<input/)
    assert.doesNotMatch(celula('c1', 'saca_para'), /<input/, 'Saca para: só leitura')
    // Tipo, Ativa e Empresa pelo menu (escolha única).
    chamadas.length = 0
    p.escolherTipo(row('b2'), 'banco')
    p.escolherTipo(row('b2'), 'caixa')
    p.escolherAtiva(row('b2'), false)
    p.escolherAtiva(row('b2'), true)
    p.escolherEmpresa(row('c2'), EMPRESAS[1], true)
    await t.assentar()
    assert.deepEqual(gravacoes(), [
      ['PATCH', '/api/bancos/b2', { tipo: 'caixa' }],
      ['PATCH', '/api/bancos/b2', { ativa: true }],
      ['PATCH', '/api/bancos/c2', { company_id: 'e2' }],
    ], 'o mesmo valor não grava')
    // Recusado: a mensagem do servidor e a célula volta.
    servidor.recusar = recusa(409, 'Conta financeira em uso em 2 contas; o tipo não pode mudar')
    p.escolherTipo(row('b1'), 'carteira')
    const r = await t.html()
    assert.match(r, /role="alert"[^>]*>.*Conta financeira em uso em 2 contas; o tipo não pode mudar/)
    assert.equal(row('b1').tipo, 'banco')
  }

  console.log('bancos-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
