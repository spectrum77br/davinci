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
// M-1119 (Prévia 202, 19/12/2026): a subaba Conta financeira de Cadastros › Financeiro › Conta financeira
// (Banco | Categoria | Conta financeira, a quarta fileira; moldura de 390px). "Tipo" virou "Categoria" e
// "Banco / plataforma" virou "Banco" (as chaves ficam); a Categoria é o menu das ativas do cadastro, A–Z;
// o Banco, o menu com busca dos ativos da categoria da linha ("—" no caixa); trocar a categoria grava na
// hora quando não falta nada (o banco que não serve fica vazio) e, se falta, abre os campos com Salvar e
// Cancelar (uma gravação só); a Empresa em minúsculas; os grupos pelas categorias do cadastro, A–Z.
// As subabas Banco e Categoria: tests/cadastro-conta-financeira-m1119.cjs.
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
// M-1119: os cadastros da M-1118. Fora de ordem de propósito (o menu põe em A–Z); "cofre antigo" e "inter"
// inativos (não entram nos menus; quem já tem continua mostrando); "corretora" sem banco nenhum.
const CATEGORIAS = [
  { id: 'k2', nome: 'carteira', funciona_como: 'carteira', ativa: true },
  { id: 'k1', nome: 'banco', funciona_como: 'banco', ativa: true },
  { id: 'k4', nome: 'cofre antigo', funciona_como: 'caixa', ativa: false },
  { id: 'k3', nome: 'caixa', funciona_como: 'caixa', ativa: true },
  { id: 'k5', nome: 'corretora', funciona_como: 'carteira', ativa: true },
]
const BANCOS_CAD = [
  { id: 'n1', nome: 'itaú', categoria_id: 'k1', ativo: true },
  { id: 'n6', nome: 'nubank', categoria_id: 'k1', ativo: true },
  { id: 'n2', nome: 'bradesco', categoria_id: 'k1', ativo: true },
  { id: 'n3', nome: 'inter', categoria_id: 'k1', ativo: false },
  { id: 'n5', nome: 'tiktok', categoria_id: 'k2', ativo: true },
  { id: 'n4', nome: 'mercado pago', categoria_id: 'k2', ativo: true },
]
const ROTA_CATEGORIAS = '/api/financeiro/contas-financeiras/categorias'
const ROTA_BANCOS_CADASTRO = '/api/financeiro/contas-financeiras/bancos'
const MKT = [
  { id: 's1', nome: 'atlas', plataforma: 'ml', arquivada: false },
  { id: 's2', nome: 'velha', plataforma: 'shopee', arquivada: true },
]
const base = { agencia: null, conta: null, banco: null, saldo_inicial: null, ativa: true, plataforma: null, store_info_id: null, saca_para: null, contas_marketplace: [], banco_cadastro_id: null }
// O que o servidor da M-1118 preenche pelos ids: a categoria (nome e o que pede = o tipo) e o banco do
// cadastro (o nome; na carteira, também a plataforma). O banco que não é da categoria sai.
function completar(row) {
  const cat = CATEGORIAS.find((c) => c.id === row.categoria_id)
  Object.assign(row, { categoria: cat.nome, funciona_como: cat.funciona_como, tipo: cat.funciona_como })
  const bc = BANCOS_CAD.find((b) => b.id === row.banco_cadastro_id && b.categoria_id === row.categoria_id && cat.funciona_como !== 'caixa')
  return Object.assign(row, bc ? { banco_cadastro_id: bc.id, banco: bc.nome, plataforma: cat.funciona_como === 'carteira' ? bc.nome : null } : { banco_cadastro_id: null, banco: null, plataforma: null })
}
// Fora de ordem de propósito: a tela agrupa e põe cada grupo em A–Z pelo Nome.
const CONTAS = () => [
  { ...base, id: 'c2', categoria_id: 'k2', banco_cadastro_id: 'n5', nome: 'tiktok · solta', company_id: null, empresa: null, store_info_id: 's9' },
  { ...base, id: 'b2', categoria_id: 'k1', banco_cadastro_id: 'n2', nome: 'kia · bradesco', company_id: 'e1', empresa: 'KIA', agencia: '20', conta: '111-1', ativa: false },
  { ...base, id: 'c1', categoria_id: 'k2', banco_cadastro_id: 'n4', nome: 'mercado pago · atlas', company_id: 'e2', empresa: 'atlas', store_info_id: 's1', saca_para: 'atlas · itaú' },
  { ...base, id: 'b1', categoria_id: 'k1', banco_cadastro_id: 'n1', nome: 'atlas · itaú', company_id: 'e2', empresa: 'atlas', agencia: '1234', conta: '56789-0', saldo_inicial: '1500.50', contas_marketplace: MKT },
].map(completar)
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

async function pagina(contas = CONTAS(), { guardado = {}, recusar = null } = {}) {
  const chamadas = []
  const montados = []
  const servidor = { contas, recusar, antes: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    await servidor.antes?.(method)
    if (url === '/api/companies') return structuredClone(EMPRESAS)
    if (url === ROTA_CATEGORIAS) return structuredClone(CATEGORIAS)
    if (url === ROTA_BANCOS_CADASTRO) return structuredClone(BANCOS_CAD)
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
      const criado = completar({ ...base, id: 'novo1', empresa: EMPRESAS.find((e) => e.id === body.company_id)?.apelido ?? null, ...resto })
      servidor.contas.push(criado)
      return structuredClone(criado)
    }
    const i = servidor.contas.findIndex((b) => b.id === id)
    const { senha, ...resto } = body
    Object.assign(servidor.contas[i], resto)
    if ('company_id' in resto) servidor.contas[i].empresa = EMPRESAS.find((e) => e.id === resto.company_id)?.apelido ?? null
    return structuredClone(completar(servidor.contas[i]))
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
const TITULOS = ['', 'Nome', 'Categoria', 'Empresa', 'Banco', 'Agência', 'Conta', 'Saldo inicial', 'Saca para', 'Contas de marketplace', 'Ativa']
const menu = (h, nome) => h.split(`data-menu-${nome}`)[1].split('</div></div>')[0]
const itens = (trecho) => [...trecho.matchAll(/<label\b[^>]*>[\s\S]*?<span class="truncate">([^<]*)<\/span>/g)].map((m) => m[1])
const celulaDe = (h, id, c) => tabela(h).split(`data-linha="${id}"`)[1].split('</tr>')[0].split(`data-celula="${c}"`)[1].split('</td>')[0]

;(async () => {
  // ─────────────── 1. a aba, o endereço antigo e a permissão
  {
    const fin = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
    assert.deepEqual(fin.abas.map((t) => t.label), ['Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'], 'A–Z (M-1094: com a Categoria; M-1103: Parceiro e Parceiro modelo; M-1106: Regra de lançamento; M-1116: a Categoria virou Contas; M-1117: o Parceiro modelo virou a subaba Parceiro › Categoria)')
    // M-1119: a aba Conta financeira tem as subabas Banco | Categoria | Conta financeira (A–Z), todas só
    // administrador; o clique abre na Conta financeira (o endereço de antes).
    const conta = fin.abas.find((t) => t.label === 'Conta financeira')
    assert.equal(conta.to, '/cadastros/financeiro-conta-financeira')
    assert.ok(!conta.adminOnly && !conta.resource, 'sem permissão própria: vale a de cada subaba')
    assert.deepEqual(conta.abas, [
      { to: '/cadastros/financeiro-conta-banco', label: 'Banco', adminOnly: true },
      { to: '/cadastros/financeiro-conta-categoria', label: 'Categoria', adminOnly: true },
      { to: '/cadastros/financeiro-conta-financeira', label: 'Conta financeira', adminOnly: true, entrada: true },
    ], 'a mesma permissão: só administrador')
    assert.equal(nav.allowedTabs(fin.abas, { role: 'admin' }).find((t) => t.label === 'Conta financeira').to, '/cadastros/financeiro-conta-financeira', 'o clique abre na subaba Conta financeira')
    assert.ok(!nav.allowedTabs(fin.abas, { role: 'user', permissions: {} }).length, 'quem não é administrador não vê')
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
    assert.deepEqual(chamadas, [['GET', '/api/companies'], ['GET', ROTA_CATEGORIAS], ['GET', ROTA_BANCOS_CADASTRO], ['GET', '/api/bancos']])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    const f = fileiras(h)
    assert.equal(f.length, 4, 'M-1119: as quatro fileiras: Cadastros, os grupos, as abas do Financeiro e as subabas da Conta financeira')
    assert.ok(!f[0].includes('Banco') && f[0].includes('*Cadastros'), 'sem a Banco; a aba Cadastros acesa')
    assert.ok(f[1].includes('*Financeiro'))
    assert.deepEqual(f[2], ['*Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'])
    assert.deepEqual(f[3], ['Banco', 'Categoria', '*Conta financeira'])
    assert.match(h, /<a href="\/cadastros\/financeiro-conta-financeira" class="[^"]*aba-ativa/)
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(h, /placeholder="buscar nome, empresa, banco\.\.\."/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="incluir"><i data-icone="Plus" class="size-4 mr-1"><\/i> Incluir <\/button>/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 4 contas financeiras · 0 selecionadas/)
    assert.deepEqual(titulos(h), TITULOS, 'M-1119: "Tipo" virou "Categoria" e "Banco / plataforma" virou "Banco"')
    // M-1119: a Categoria e o Banco do cadastro; a Empresa em minúsculas ("KIA" → "kia").
    assert.deepEqual(corpo(h), [
      ['BANCO · 2 CONTAS'],
      ['', 'atlas · itaú', 'banco', 'atlas', 'itaú', '1234', '56789-0', '1.500,50', '—', '2 contas', 'Sim'],
      ['', 'kia · bradesco', 'banco', 'kia', 'bradesco', '20', '111-1', '—', '—', '—', 'Não'],
      ['CARTEIRA · 2 CONTAS'],
      ['', 'mercado pago · atlas', 'carteira', 'atlas', 'mercado pago', '—', '—', '—', 'atlas · itaú', '—', 'Sim'],
      ['', 'tiktok · solta', 'carteira', '—', 'tiktok', '—', '—', '—', '—', '—', 'Sim'],
    ], 'agrupadas pelas categorias do cadastro (A–Z; sem linha, o grupo não aparece), A–Z pelo Nome; vazio = "—"')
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
    assert.ok(tpl.includes('lg:max-h-[max(240px,calc(100vh-390px))]'), 'M-1119: moldura de quatro fileiras (390px)')
    assert.ok(!tpl.includes('calc(100vh-340px)'))
  }

  // ─────────────── os grupos pelas categorias; inativo e em branco mostram o que têm; o selo abre as contas
  {
    const comMais = [...CONTAS(),
      completar({ ...base, id: 'x1', categoria_id: 'k3', nome: 'kia · cofre', company_id: 'e1', empresa: 'KIA' }),
      // Categoria e banco inativos: a linha mostra o que tem, sem erro.
      completar({ ...base, id: 'x2', categoria_id: 'k4', nome: 'cofre velho', company_id: 'e3', empresa: 'Órion' }),
      completar({ ...base, id: 'x3', categoria_id: 'k1', banco_cadastro_id: 'n3', nome: 'órion · inter', company_id: 'e3', empresa: 'Órion', agencia: '9', conta: '8' }),
    ]
    const t = await pagina(comMais)
    let h = await t.html()
    assert.deepEqual(corpo(h).filter((l) => l.length === 1).map((l) => l[0]), ['BANCO · 3 CONTAS', 'CAIXA · 1 CONTA', 'CARTEIRA · 2 CONTAS', 'COFRE ANTIGO · 1 CONTA'], 'as categorias do cadastro em A–Z')
    const linha = (id) => corpo(h)[corpo(h).findIndex((l, i) => tabela(h).split('<tbody>')[1].match(/<tr\b[^>]*>/g)[i].includes(`data-linha="${id}"`))]
    assert.deepEqual(linha('x1'), ['', 'kia · cofre', 'caixa', 'kia', '—', '—', '—', '—', '—', '—', 'Sim'], 'o caixa: "—" no Banco')
    assert.deepEqual(linha('x2'), ['', 'cofre velho', 'cofre antigo', 'órion', '—', '—', '—', '—', '—', '—', 'Sim'], 'a categoria inativa aparece')
    assert.deepEqual(linha('x3'), ['', 'órion · inter', 'banco', 'órion', 'inter', '9', '8', '—', '—', '—', 'Sim'], 'o banco inativo aparece')
    assert.doesNotMatch(h, /role="alert"/, 'sem erro')
    assert.doesNotMatch(celulaDe(h, 'x1', 'banco'), /data-menu-banco|<span/, 'no caixa, o Banco nem abre menu')
    // Grupo sem linha à vista não aparece.
    t.p.busca = 'tiktok'
    h = await t.html()
    assert.deepEqual(corpo(h), [['CARTEIRA · 1 CONTA'], ['', 'tiktok · solta', 'carteira', '—', 'tiktok', '—', '—', '—', '—', '—', 'Sim']])
    t.p.busca = ''
    t.p.abrirMenu('contas', t.row('b1'), true)
    h = await t.html()
    const lista = h.split('data-menu-contas')[1].split('</div>')[0]
    assert.deepEqual([...lista.matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/g)].map((m) => texto(m[1])), ['ml · atlas', 'shopee · velha (arquivada)'])
    // O menu Categoria: só as ativas, A–Z (a inativa da linha não entra, mas a linha continua mostrando).
    t.p.abrirMenu('tipo', t.row('x2'), true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'categoria')), ['banco', 'caixa', 'carteira', 'corretora'])
    assert.doesNotMatch(menu(h, 'categoria'), /checked/, 'a inativa da linha não aparece marcada')
    // O menu Banco: com busca, só os ativos da categoria da linha, A–Z (o inativo não entra).
    t.p.abrirMenu('banco', t.row('x3'), true)
    h = await t.html()
    assert.match(menu(h, 'banco'), /placeholder="buscar banco\.\.\."/)
    assert.deepEqual(itens(menu(h, 'banco')), ['bradesco', 'itaú', 'nubank'])
    t.p.abrirMenu('banco', t.row('c1'), true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'banco')), ['mercado pago', 'tiktok'], 'na carteira, os da categoria carteira')
    assert.match(menu(h, 'banco'), /value="n4"|checked/, 'o da linha marcado')
    // A Empresa em minúsculas também no menu.
    t.p.abrirMenu('empresa', t.row('b1'), true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'empresa')), ['atlas', 'kia', 'órion'])
  }

  // ─────────────── 4. a busca (nome, empresa, banco) e o Layout
  {
    const t = await pagina()
    const { p } = t
    const ids = async () => { await t.assentar(); return p.visiveis.map((r) => r.id).sort().join() }
    for (const [busca, esperado] of [['ITAU', 'b1'], ['atlas', 'b1,c1'], ['KIA', 'b2'], ['mercado pago', 'c1'], ['tiktok', 'c2'], ['1234', ''], ['56789', ''], ['', 'b1,b2,c1,c2']]) {
      p.busca = busca
      assert.equal(await ids(), esperado, `busca "${busca}" (não olha agência nem conta)`)
    }
    let h = await t.html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'tipo', 'empresa', 'banco', 'agencia', 'conta', 'saldo_inicial', 'saca_para', 'contas_marketplace', 'ativa'], 'as chaves de antes ficam')
    assert.deepEqual(p.COLUNAS.filter((c) => ['tipo', 'banco'].includes(c.chave)).map((c) => c.rotulo), ['Categoria', 'Banco'])
    // O Filtrar: a Categoria pelos nomes do cadastro; a Empresa em minúsculas.
    assert.deepEqual(p.opcoes.tipo.map((o) => o.rotulo), ['banco', 'carteira'])
    assert.ok(p.opcoes.empresa.some((o) => o.rotulo === 'kia') && !p.opcoes.empresa.some((o) => o.rotulo === 'KIA'), JSON.stringify(p.opcoes.empresa))
    p.marcarValor('tipo', p.opcoes.tipo.find((o) => o.rotulo === 'carteira').valor, false)
    assert.equal(await ids(), 'b1,b2')
    p.marcarValor('ativa', p.opcoes.ativa.find((o) => o.rotulo === 'Não').valor, false)
    assert.equal(await ids(), 'b1')
    p.marcarValores('tipo', true)
    p.marcarValores('ativa', true)
    assert.equal(await ids(), 'b1,b2,c1,c2')
    p.marcarValor('empresa', p.opcoes.empresa.find((o) => o.rotulo === 'kia').valor, false)
    assert.equal(await ids(), 'b1,c1,c2')
    p.marcarValores('empresa', true)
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
    const cat = (nome) => CATEGORIAS.find((c) => c.nome === nome)
    const bc = (nome) => BANCOS_CAD.find((b) => b.nome === nome)
    p.abrirNovo()
    let h = await t.html()
    assert.deepEqual(titulos(h), TITULOS, 'com todas, mesmo as escondidas')
    const novaLinha = (x) => tabela(x).split('data-linha="novo"')[1].split('</tr>')[0]
    // Já na categoria "banco": Nome *, Categoria *, Empresa *, Banco *, Agência *, Conta *, Saldo inicial, Ativa
    // (marcada), Salvar e Cancelar.
    assert.equal(p.novo.categoria_id, 'k1')
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Agência *', 'Conta *', 'Saldo inicial'])
    assert.deepEqual(corpo(h)[0], ['', '', 'banco *', 'Escolher empresa *', 'Escolher banco *', '', '', '', '—', '—', 'Salvar Cancelar'])
    assert.match(novaLinha(h), /data-celula="ativa"><div class="flex items-center justify-center gap-1"><input type="checkbox" class="size-4 shrink-0 accent-primary" aria-label="Ativa" data-novo-ativa checked><button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar">Salvar<\/button><button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar">Cancelar<\/button><\/div>/)
    assert.doesNotMatch(tpl, /\brequired\b/, 'sem borda vermelha')
    // Os menus da linha nova: Categoria (as ativas A–Z) e Banco (os ativos da categoria, A–Z).
    p.abrirMenu('tipo', p.novo, true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'categoria')), ['banco', 'caixa', 'carteira', 'corretora'])
    p.abrirMenu('banco', p.novo, true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'banco')), ['bradesco', 'itaú', 'nubank'])
    // O Nome sugerido: "empresa · banco" em minúsculas, ao escolher a empresa e o banco.
    p.escolherEmpresa(p.novo, EMPRESAS[0], true)
    assert.equal(p.novo.nome, '', 'sem o banco, nada')
    p.escolherBanco(p.novo, bc('itaú'), true)
    assert.equal(p.novo.nome, 'kia · itaú')
    p.escolherEmpresa(p.novo, EMPRESAS[2], true)
    assert.equal(p.novo.nome, 'órion · itaú', 'trocou a empresa: a sugestão acompanha')
    h = await t.html()
    assert.deepEqual(corpo(h)[0].slice(3, 5), ['órion', 'itaú'], 'a empresa em minúsculas também no Incluir')
    p.novo.nome = 'minha conta'
    p.aoDigitarNovo('nome')
    p.escolherBanco(p.novo, bc('nubank'), true)
    assert.equal(p.novo.nome, 'minha conta', 'digitou o Nome: a sugestão para')
    // Salvar sem saldo: a categoria e o banco pelos ids, só os campos que a categoria pede, sem senha.
    Object.assign(p.novo, { agencia: '1', conta: '2' })
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'minha conta', categoria_id: 'k1', company_id: 'e3', banco_cadastro_id: 'n6', agencia: '1', conta: '2', saldo_inicial: null, ativa: true }]])
    assert.deepEqual(corpo(h), [['BANCO · 1 CONTA'], ['', 'minha conta', 'banco', 'órion', 'nubank', '—', '—', '—', 'Sim']])
    // Trocar a categoria limpa o banco que não serve; carteira: o Banco (opcional) e a empresa opcional.
    chamadas.length = 0
    p.abrirNovo()
    p.escolherBanco(p.novo, bc('itaú'), true)
    p.escolherCategoria(p.novo, cat('carteira'))
    assert.equal(p.novo.banco_cadastro_id, null, 'o itaú não é da carteira: saiu')
    h = await t.html()
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Saldo inicial'])
    assert.deepEqual(corpo(h)[0].slice(2, 7), ['carteira *', 'Escolher empresa', 'Escolher banco', '—', '—'])
    p.abrirMenu('banco', p.novo, true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'banco')), ['mercado pago', 'tiktok'])
    p.escolherBanco(p.novo, bc('tiktok'), true)
    // Voltar para uma categoria em que o banco serve não limpa.
    p.escolherCategoria(p.novo, cat('carteira'))
    assert.equal(p.novo.banco_cadastro_id, 'n5')
    Object.assign(p.novo, { nome: 'temu · loja' })
    p.novo.ativa = false
    p.salvarNovo()
    await t.assentar()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'temu · loja', categoria_id: 'k2', company_id: null, banco_cadastro_id: 'n5', agencia: null, conta: null, saldo_inicial: null, ativa: false }]])
    // Categoria sem banco cadastrado: o aviso no menu.
    p.abrirNovo()
    p.escolherCategoria(p.novo, cat('corretora'))
    p.abrirMenu('banco', p.novo, true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'banco')), [])
    assert.match(menu(h, 'banco'), /data-aviso="sem-banco">Nenhum banco cadastrado nesta categoria</)
    p.cancelarNovo()
    // Caixa: o Banco "—"; nada de banco, agência nem conta.
    chamadas.length = 0
    p.abrirNovo()
    p.escolherBanco(p.novo, bc('itaú'), true)
    p.escolherCategoria(p.novo, cat('caixa'))
    h = await t.html()
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Nome *', 'Saldo inicial'])
    assert.equal(corpo(h)[0][4], '—', 'o caixa: "—" no Banco')
    assert.doesNotMatch(novaLinha(h), /data-novo-banco/)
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
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { nome: 'kia · cofre', categoria_id: 'k3', company_id: 'e1', banco_cadastro_id: null, agencia: null, conta: null, saldo_inicial: '1.000,00', ativa: true, senha: 'segredo' }]])
    assert.equal(p.senhaDigitada, '', 'a senha não fica guardada')
    // A recusa do servidor (a senha errada) aparece com a frase dele.
    const r = await pagina([])
    r.p.abrirNovo()
    Object.assign(r.p.novo, { nome: 'x', company_id: 'e1', empresa: 'KIA', banco_cadastro_id: 'n1', banco: 'itaú', agencia: '1', conta: '2', saldo_inicial: '5' })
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
    assert.deepEqual(gravacoes(), [
      ['PATCH', '/api/bancos/b1', { nome: 'atlas · itaú pj' }],
      ['PATCH', '/api/bancos/b1', { agencia: '99' }],
    ])
    assert.deepEqual([row('b1').nome, row('b1').agencia], ['atlas · itaú pj', '99'])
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
    let h = await t.html()
    const celula = (id, c) => celulaDe(h, id, c)
    assert.doesNotMatch(celula('c1', 'saldo_inicial'), /<input/)
    assert.match(celula('b1', 'saldo_inicial'), /<input/)
    assert.doesNotMatch(celula('c1', 'saca_para'), /<input/, 'Saca para: só leitura')
    // M-1119: o Banco não se digita mais (é o menu).
    assert.doesNotMatch(celula('b1', 'banco'), /<input/)
    assert.doesNotMatch(celula('c1', 'banco'), /<input/)
    // Categoria, Banco, Ativa e Empresa pelo menu (escolha única).
    const cat = (nome) => CATEGORIAS.find((c) => c.nome === nome)
    const bc = (nome) => BANCOS_CAD.find((b) => b.nome === nome)
    chamadas.length = 0
    p.escolherCategoria(row('b2'), cat('banco'))
    p.escolherAtiva(row('b2'), false)
    p.escolherAtiva(row('b2'), true)
    p.escolherEmpresa(row('c2'), EMPRESAS[1], true)
    p.escolherBanco(row('b1'), bc('itaú'), true)
    p.escolherBanco(row('b1'), bc('bradesco'), true)
    p.escolherBanco(row('b1'), bc('bradesco'), false)
    p.escolherBanco(row('c1'), bc('mercado pago'), false)
    await t.assentar()
    assert.deepEqual(gravacoes(), [
      ['PATCH', '/api/bancos/b2', { ativa: true }],
      ['PATCH', '/api/bancos/c2', { company_id: 'e2' }],
      ['PATCH', '/api/bancos/b1', { banco_cadastro_id: 'n2' }],
      ['PATCH', '/api/bancos/c1', { banco_cadastro_id: null }],
    ], 'o mesmo valor não grava; desmarcar o banco só na carteira (no banco ele é obrigatório)')
    h = await t.html()
    assert.equal(texto(`<td ${celula('b1', 'banco')}`), 'bradesco')
    assert.equal(texto(`<td ${celulaDe(h, 'c1', 'banco')}`), '—')
    assert.equal(texto(`<td ${celulaDe(h, 'c2', 'empresa')}`), 'atlas')

    // Trocar a categoria sem faltar nada: grava na hora e o banco que não serve fica vazio.
    chamadas.length = 0
    p.escolherCategoria(row('c2'), cat('corretora'))
    await t.assentar()
    p.escolherCategoria(row('b2'), cat('caixa'))
    await t.assentar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/c2', { categoria_id: 'k5' }], ['PATCH', '/api/bancos/b2', { categoria_id: 'k3' }]])
    h = await t.html()
    assert.deepEqual([celulaDe(h, 'c2', 'tipo'), celulaDe(h, 'c2', 'banco')].map((c) => texto(`<td ${c}`)), ['corretora', '—'], 'o tiktok não é da corretora: ficou vazio')
    assert.deepEqual([celulaDe(h, 'b2', 'tipo'), celulaDe(h, 'b2', 'banco')].map((c) => texto(`<td ${c}`)), ['caixa', '—'], 'o caixa: "—"')
    assert.deepEqual(corpo(h).filter((l) => l.length === 1).map((l) => l[0]), ['BANCO · 1 CONTA', 'CAIXA · 1 CONTA', 'CARTEIRA · 1 CONTA', 'CORRETORA · 1 CONTA'])

    // Trocar para uma categoria que pede o que falta: não grava sozinho; a linha abre os campos dela
    // com Salvar e Cancelar.
    chamadas.length = 0
    p.escolherCategoria(row('c1'), cat('banco'))
    await t.assentar()
    assert.deepEqual(gravacoes(), [], 'nada grava sozinho')
    h = await t.html()
    const aberta = () => tabela(h).split('data-linha="c1"')[1].split('</tr>')[0]
    assert.match(tabela(h), /data-linha="c1" data-editando/)
    assert.deepEqual([...aberta().matchAll(/data-edicao-campo="(\w+)"/g)].map((m) => m[1]), ['agencia', 'conta'])
    assert.deepEqual([...aberta().matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Agência *', 'Conta *'])
    assert.match(aberta(), /data-acao="salvar-edicao">Salvar<\/button><button[^>]*data-acao="cancelar-edicao">Cancelar</)
    assert.deepEqual([celulaDe(h, 'c1', 'tipo'), celulaDe(h, 'c1', 'empresa'), celulaDe(h, 'c1', 'banco')].map((c) => texto(`<td ${c}`)), ['banco', 'atlas', 'Escolher banco *'], 'o mercado pago não é do banco: vazio')
    assert.equal(row('c1').categoria_id, 'k2', 'a linha gravada não muda até o Salvar')
    // O menu Banco da linha aberta: os da categoria nova.
    p.abrirMenu('banco', row('c1'), true)
    h = await t.html()
    assert.deepEqual(itens(menu(h, 'banco')), ['bradesco', 'itaú', 'nubank'])
    // Salvar com falta: o aviso, nada grava.
    p.salvarEdicao()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha banco, agência e conta\./)
    assert.deepEqual(gravacoes(), [])
    // Tudo numa gravação só.
    p.escolherBanco(p.edicao, bc('itaú'), true)
    Object.assign(p.edicao, { agencia: ' 77 ', conta: '88-8' })
    await p.salvarEdicao()
    await t.assentar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/c1', { categoria_id: 'k1', banco_cadastro_id: 'n1', agencia: '77', conta: '88-8' }]])
    assert.equal(p.edicao, null, 'gravou: a linha volta ao normal')
    h = await t.html()
    assert.doesNotMatch(tabela(h), /data-editando/)
    assert.deepEqual(['tipo', 'banco', 'agencia', 'conta'].map((c) => texto(`<td ${celulaDe(h, 'c1', c)}`)), ['banco', 'itaú', '77', '88-8'])

    // Cancelar: nada grava e a linha volta ao que era. A empresa também se pede (caixa sem empresa).
    chamadas.length = 0
    p.escolherCategoria(row('c2'), cat('caixa'))
    h = await t.html()
    assert.deepEqual(texto(`<td ${celulaDe(h, 'c2', 'empresa')}`), 'atlas', 'c2 já tem empresa (escolhida acima): nada falta')
    await t.assentar()
    chamadas.length = 0
    servidor.contas.find((b) => b.id === 'c2').company_id = null
    servidor.contas.find((b) => b.id === 'c2').empresa = null
    await p.carregar()
    p.escolherCategoria(row('c2'), cat('banco'))
    h = await t.html()
    assert.deepEqual(texto(`<td ${celulaDe(h, 'c2', 'empresa')}`), 'Escolher empresa *')
    p.salvarEdicao()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha empresa, banco, agência e conta\./)
    p.cancelarEdicao()
    await t.assentar()
    h = await t.html()
    assert.doesNotMatch(tabela(h), /data-editando/)
    assert.doesNotMatch(h, /role="alert"/)
    assert.deepEqual(gravacoes(), [], 'Cancelar não grava')
    assert.equal(texto(`<td ${celulaDe(h, 'c2', 'tipo')}`), 'caixa')
    // Voltar à categoria gravada no menu da linha aberta também fecha sem gravar.
    p.escolherCategoria(row('b1'), cat('caixa'))
    await t.assentar()
    chamadas.length = 0
    p.escolherCategoria(row('c1'), cat('carteira'))
    await t.assentar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/c1', { categoria_id: 'k2' }]], 'carteira não pede nada: grava na hora')

    // Recusado: a mensagem do servidor e a célula volta; na linha aberta, os campos ficam.
    chamadas.length = 0
    servidor.recusar = recusa(409, 'Conta financeira em uso em 2 contas; a categoria não pode mudar')
    p.escolherCategoria(row('b2'), cat('carteira'))
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Conta financeira em uso em 2 contas; a categoria não pode mudar/)
    assert.equal(row('b2').categoria_id, 'k3')
    assert.equal(texto(`<td ${celulaDe(h, 'b2', 'tipo')}`), 'caixa')
    p.escolherCategoria(row('c1'), cat('banco'))
    p.escolherBanco(p.edicao, bc('nubank'), true)
    Object.assign(p.edicao, { agencia: '1', conta: '2' })
    await p.salvarEdicao()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*a categoria não pode mudar/)
    assert.ok(p.edicao, 'recusado: os campos ficam abertos')
    assert.match(tabela(h), /data-linha="c1" data-editando/)
    servidor.recusar = null
  }

  console.log('bancos-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
