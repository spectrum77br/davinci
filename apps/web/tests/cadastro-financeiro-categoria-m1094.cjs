// Run from apps/web: node tests/cadastro-financeiro-categoria-m1094.cjs
// M-1094 (Financeiro fase 2, 17/12/2026, prévia 188 aprovada pelo dono: "Pode enviar"): a aba nova
// Cadastros › Cadastros › Financeiro › Categoria (pages/cadastro-financeiro-categoria.vue), o cadastro
// das categorias financeiras da M-1093 (/api/financeiro/categorias). A página de verdade (script e
// template), por SSR, com a API de mentira e o topo de Cadastros de verdade (as três fileiras). Só
// dados FALSOS; nenhuma rede. O que este teste trava (o texto do pedido):
//   1. a aba "Categoria", a primeira na A–Z (Categoria | Cliente | Cliente modelo | Conta financeira |
//      Fornecedor | Fornecedor modelo), a mesma permissão (só administrador: a aba, a página e o grupo
//      de acesso);
//   2. as colunas Nome (à esquerda) | Grupo | Tipo | Ativa (centralizadas); Grupo = o nome da categoria
//      pai, "—" sem; Tipo "Despesa" / "Receita" / "Fora do resultado"; Ativa "Sim" / "Não";
//   3. as linhas agrupadas "DESPESA · N CATEGORIAS", "FORA DO RESULTADO · N CATEGORIAS", "RECEITA · N
//      CATEGORIA(S)"; em cada uma A–Z e, logo abaixo da que tem filhas, as filhas em A–Z;
//   4. a barra: busca (nome, grupo) | Layout | Atualizar | + Incluir; à direita a peça da M-550 com
//      "N categorias · N selecionadas"; o Excluir que não pode mostra o motivo e oferece desativar;
//   5. o Incluir: Nome *, Grupo (as sem pai, opcional), Tipo *, Ativa (marcada), Salvar e Cancelar;
//      editar na célula da linha; o grupo inativo não é oferecido (só fica, marcado, para quem já
//      está nele);
//   6. o padrão estético (12px/11px do .tabela-padrao, sem linha vertical, "—" no vazio, sem cor fixa
//      nem fundo nas células, sem seta dentro da célula); a tela não cita o Bling.
// M-1116 (Prévia 201, 19/12/2026): a aba virou a subaba Categoria de Cadastros › Financeiro › Contas (a quarta
// fileira: Categoria | Grupo | Tipo), no mesmo endereço. Só muda: a coluna "Nome" vira "Categoria" (também no
// Layout, no campo do Incluir e nos avisos; a chave guardada continua 'nome'); a busca "buscar categoria,
// grupo..."; os menus Grupo e Tipo listam os cadastros da M-1115 (/api/financeiro/categoria-grupos e
// /categoria-tipos), só os ativos, em A–Z; as linhas agrupadas pelos tipos do cadastro em A–Z; a moldura de
// quatro fileiras (390px). A quarta fileira e as subabas Grupo e Tipo: cadastro-financeiro-contas-m1116.cjs.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, nav } = require('./topo-cadastros.cjs')

const ARQUIVO = 'pages/cadastro-financeiro-categoria.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-financeiro-categoria.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'categorias-financeiras' })
const template = compileTemplate({ source: tpl, filename: 'cadastro-financeiro-categoria.vue', id: 'categorias-financeiras', compilerOptions: { isTS: true, bindingMetadata: script.bindings, comments: false } })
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

// Categorias inventadas (os nomes do plano de contas são do cadastro, não de cliente). Fora de ordem
// de propósito: a tela agrupa por tipo (A–Z pelo nome do tipo) e, em cada um, A–Z pelo grupo (a sem grupo pelo
// nome dela) e pela categoria. M-1116: o Grupo e o Tipo são dos cadastros (M-1115).
const GRUPOS = () => [
  { id: 'g-cc', nome: 'Contas Consumo', ativo: true },
  { id: 'g-co', nome: 'Compras', ativo: true },
  { id: 'g-tr', nome: 'Transporte', ativo: true },
  { id: 'g-fo', nome: 'Folha', ativo: false },
  { id: 'g-ma', nome: 'Material', ativo: true },
]
const TIPOS = () => [
  { id: 't-re', nome: 'Receita', aparece_em: 'receber', efeito: 'aumenta', ativo: true },
  { id: 't-de', nome: 'Despesa', aparece_em: 'pagar', efeito: 'diminui', ativo: true },
  { id: 't-fo', nome: 'Fora do resultado', aparece_em: 'ambos', efeito: 'nao_entra', ativo: true },
  { id: 't-an', nome: 'Antigo', aparece_em: 'pagar', efeito: 'diminui', ativo: false },
]
const TIPO_DE = { despesa: 't-de', fora_resultado: 't-fo', receita: 't-re' }
const cat = (id, nome, tipo, grupo_id = null, ativa = true) => ({ id, nome, grupo_id, tipo_id: TIPO_DE[tipo] ?? tipo, ativa })
const CATEGORIAS = () => [
  cat('t1', 'TELEFONE', 'despesa', 'g-cc'),
  cat('vm', 'Vendas em marketplace', 'receita'),
  cat('ag', 'ÁGUA', 'despesa', 'g-cc'),
  cat('fr', 'Frete', 'despesa'),
  cat('cc', 'Contas Consumo', 'despesa'),
  cat('br', 'BRAS', 'fora_resultado', 'g-co'),
  cat('en', 'ENERGIA', 'despesa', 'g-cc', false),
  cat('co', 'Compras', 'fora_resultado'),
  cat('in', 'INTERNET', 'despesa', 'g-cc'),
  cat('tr', 'Transporte', 'despesa'),
  cat('fe', 'FRETE', 'despesa', 'g-tr'),
  cat('re', 'Retirada', 'fora_resultado'),
]
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
// O uso (M-1101): as contas a pagar/receber com a categoria. Aqui, a Contas Consumo (2) segura.
const CONTAS_COM = { cc: 2 }

async function pagina(categorias = CATEGORIAS(), { guardado = {}, admin = true, grupos = GRUPOS(), tipos = TIPOS() } = {}) {
  const chamadas = []
  const montados = []
  const servidor = { categorias, grupos, tipos, recusar: null }
  // Como o servidor (services/financeiro_categorias._saida): o nome do grupo e o do tipo junto.
  const saida = (c) => ({ ...c, grupo: servidor.grupos.find((g) => g.id === c.grupo_id)?.nome ?? null, tipo_nome: servidor.tipos.find((t) => t.id === c.tipo_id)?.nome ?? '' })
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    if (servidor.recusar) throw servidor.recusar
    const lista = servidor.categorias
    if (url === '/api/financeiro/categoria-grupos') return structuredClone(servidor.grupos)
    if (url === '/api/financeiro/categoria-tipos') return structuredClone(servidor.tipos)
    if (url === '/api/financeiro/categorias/excluir-varios') {
      const frase = (n) => `Está em ${n} contas a pagar/receber; desative em vez de excluir.`
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((i) => [i, CONTAS_COM[i] ? `em ${CONTAS_COM[i]} contas a pagar/receber` : 'sem uso'])), recusados: [] }
      const excluidos = []
      const recusados = []
      for (const i of body.ids) {
        const n = CONTAS_COM[i]
        if (n) recusados.push({ id: i, nome: lista.find((c) => c.id === i).nome, motivo: frase(n) })
        else { excluidos.push(i); servidor.categorias = servidor.categorias.filter((c) => c.id !== i) }
      }
      return { excluidos, recusados, notas: [] }
    }
    const id = url.split('/')[4]
    if (method === 'GET') return structuredClone(lista.map(saida))
    if (method === 'POST') {
      const criado = { id: 'novo1', ...body }
      servidor.categorias.push(criado)
      return structuredClone(saida(criado))
    }
    const i = lista.findIndex((c) => c.id === id)
    Object.assign(lista[i], body)
    return structuredClone(saida(lista[i]))
  }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.computed(() => admin),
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
    registrarTopo(app, { user: { role: admin ? 'admin' : 'user', status: 'active' }, rota: '/cadastros/financeiro-categoria' })
    for (const [nome, fonteC] of COMPONENTES_SELECAO) {
      const c = { exports: {} }
      new Function('require', 'module', 'exports', fonteC)(requerer, c, c.exports)
      app.component(nome, c.exports.default)
    }
    // A janela da peça vai para o <body> (Teleport): junta o que foi para lá.
    const ctx = {}
    const corpoDaPagina = await renderToString(app, ctx)
    return (corpoDaPagina + Object.values(ctx.teleports || {}).join('')).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  return {
    p, chamadas, servidor, guardado, html, assentar, ordem,
    row: (id) => p.categorias.find((c) => c.id === id),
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
const TITULOS = ['', 'Categoria', 'Grupo', 'Tipo', 'Ativa']
// A tabela inteira esperada (as do grupo logo abaixo da sem grupo de mesmo nome; vazio = "—").
const LISTA = [
  ['DESPESA · 8 CATEGORIAS'],
  ['', 'Contas Consumo', '—', 'Despesa', 'Sim'],
  ['', 'ÁGUA', 'Contas Consumo', 'Despesa', 'Sim'],
  ['', 'ENERGIA', 'Contas Consumo', 'Despesa', 'Não'],
  ['', 'INTERNET', 'Contas Consumo', 'Despesa', 'Sim'],
  ['', 'TELEFONE', 'Contas Consumo', 'Despesa', 'Sim'],
  ['', 'Frete', '—', 'Despesa', 'Sim'],
  ['', 'Transporte', '—', 'Despesa', 'Sim'],
  ['', 'FRETE', 'Transporte', 'Despesa', 'Sim'],
  ['FORA DO RESULTADO · 3 CATEGORIAS'],
  ['', 'Compras', '—', 'Fora do resultado', 'Sim'],
  ['', 'BRAS', 'Compras', 'Fora do resultado', 'Sim'],
  ['', 'Retirada', '—', 'Fora do resultado', 'Sim'],
  ['RECEITA · 1 CATEGORIA'],
  ['', 'Vendas em marketplace', '—', 'Receita', 'Sim'],
]

;(async () => {
  // ─────────────── 1. a aba, a página e a permissão
  {
    const fin = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
    // M-1117: o Parceiro modelo virou a subaba Categoria do Parceiro (saiu da terceira fileira).
    // M-1116: a aba Categoria virou "Contas" (A–Z: Conta financeira | Contas | Parceiro | Parceiro modelo | Regra
    // de lançamento), com as subabas Categoria | Grupo | Tipo; a Categoria no mesmo endereço, a primeira (abre nela).
    assert.deepEqual(fin.abas.map((t) => t.label), ['Conta financeira', 'Contas', 'Parceiro', 'Regra de lançamento'])
    const contas = fin.abas.find((t) => t.label === 'Contas')
    assert.deepEqual(contas.abas[0], { to: '/cadastros/financeiro-categoria', label: 'Categoria', adminOnly: true }, 'a mesma permissão: só administrador')
    assert.deepEqual(contas.abas.map((t) => t.label), ['Categoria', 'Grupo', 'Tipo'])
    const folhas = fin.abas.flatMap((t) => t.abas ?? [t])
    assert.ok(folhas.every((t) => t.adminOnly === true && !t.resource), 'todas do Financeiro, só administrador')
    // O clique no grupo abre no Parceiro (a de entrada, M-1103); o clique em Contas, na Categoria; quem não é
    // administrador não vê o grupo.
    const doAdmin = nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'admin', status: 'active' }).find((t) => t.label === 'Financeiro')
    assert.equal(doAdmin.to, '/cadastros/financeiro-parceiro')
    assert.equal(nav.allowedTabs(doAdmin.abas, { role: 'admin', status: 'active' }).find((t) => t.label === 'Contas').to, '/cadastros/financeiro-categoria')
    const tudo = { view: true, edit: true, delete: true }
    assert.ok(!nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'user', status: 'active', permissions: { cadastro: tudo, cadastro_produtos: tudo, financeiro_pagar: tudo, financeiro_receber: tudo } }).some((t) => t.label === 'Financeiro'))
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/financeiro-categoria').label, 'Financeiro')
    assert.equal(nav.grupoDaRota(fin.abas, '/cadastros/financeiro-categoria').label, 'Contas')
    // A página: só administrador (middleware), as fileiras no topo.
    assert.match(fonte, /definePageMeta\(\{\s*path: '\/cadastros\/financeiro-categoria',\s*middleware: \['admin'\],\s*\}\)/)
    assert.match(tpl, /<CadastrosTopo>\s*<CadastrosSubAbas \/>/)
    // O grupo de acesso (Usuários › Grupos): a linha Financeiro, só administrador, cita as subabas da Contas.
    assert.match(ler('lib/acessoGrupos.ts'), /\{ nome: 'Financeiro', soAdmin: true, inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, Parceiro › Categoria, Parceiro › Parceiro, Regra de lançamento' \}/)
    // O servidor: as rotas da M-1093 (só administrador) e o nome da tela no Histórico (o de antes vira o de hoje).
    const rota = ler('../api/app/routers/financeiro_categorias.py')
    assert.match(rota, /prefix="\/api\/financeiro\/categorias"/)
    assert.equal((rota.match(/_admin: Admin\b/g) || []).length, 5, 'as cinco rotas, só administrador')
    const hnomes = ler('../api/app/historico/nomes.py')
    assert.ok(hnomes.includes('"/cadastros/financeiro-categoria": "Cadastros › Financeiro › Contas › Categoria"'))
    assert.ok(hnomes.includes('"/api/financeiro/categorias": "Cadastros › Financeiro › Contas › Categoria"'))
    assert.ok(hnomes.includes('"Cadastros › Financeiro › Categoria": "Cadastros › Financeiro › Contas › Categoria"'))
    // A lista fixa de tipos saiu da tela.
    assert.doesNotMatch(fonte, /'despesa'|'receita'|'fora_resultado'|parent_id/)
  }

  // ─────────────── 2 e 3. o topo, a barra, as colunas e os grupos
  {
    const { html, chamadas } = await pagina()
    const h = await html()
    // M-1116: as categorias e, para os menus, os grupos e os tipos dos cadastros.
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/categorias'], ['GET', '/api/financeiro/categoria-grupos'], ['GET', '/api/financeiro/categoria-tipos']])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    const f = fileiras(h)
    assert.equal(f.length, 4, 'as quatro fileiras: Cadastros, os grupos, as abas do Financeiro e as subabas da Contas')
    assert.ok(f[0].includes('*Cadastros'))
    assert.ok(f[1].includes('*Financeiro'))
    assert.deepEqual(f[2], ['Conta financeira', '*Contas', 'Parceiro', 'Regra de lançamento'])
    assert.deepEqual(f[3], ['*Categoria', 'Grupo', 'Tipo'])
    assert.match(h, /<a href="\/cadastros\/financeiro-categoria" class="[^"]*aba-ativa/)
    // A barra: busca | Layout | Atualizar | + Incluir | Selecionar todos | lixeira.
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.match(h, /placeholder="buscar categoria, grupo\.\.\."/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="incluir"><i data-icone="Plus" class="size-4 mr-1"><\/i> Incluir <\/button>/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 12 categorias · 0 selecionadas/)
    assert.deepEqual(titulos(h), TITULOS)
    assert.deepEqual(corpo(h), LISTA, 'agrupadas pelo tipo, A–Z pelo grupo e pela categoria; "Frete" e "FRETE" ficam como estão')
    // A linha de grupo do padrão: uma célula só, 11px negrito, cinza, maiúscula, sem caixinha.
    assert.match(tabela(h), /<tr data-grupo="t-de"><td colspan="5" class="px-3 py-1\.5 text-left text-\[11px\] font-bold tracking-\[0\.55px\] text-muted-foreground border-b border-border">DESPESA · 8 CATEGORIAS<\/td><\/tr>/)
    assert.equal((tabela(h).match(/data-caixa-selecao/g) || []).length, 12, 'a caixinha só nas categorias')
    // Categoria à esquerda; Grupo, Tipo e Ativa no centro.
    const lados = [...tabela(h).matchAll(/<th class="[^"]*\btext-(left|center)\b/g)].map((m) => m[1])
    assert.deepEqual(lados, ['left', 'center', 'center', 'center'])
    // O padrão estético: a tabela do tema, nenhuma cor fixa nem fundo nas células, sem seta nem
    // <select> dentro da célula; a tela não cita o Bling.
    assert.match(h, /<table class="tabela-padrao w-full border-collapse"/)
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
    assert.doesNotMatch(tabela(h).split('<tbody>')[1], /<td\b[^>]*class="[^"]*\bbg-/, 'sem cor de fundo nas células')
    assert.doesNotMatch(tabela(h), /data-icone="ChevronDown"|<select\b/, 'sem seta dentro da célula')
    assert.doesNotMatch(tabela(h), /border-(l|r|x)\b/, 'sem linha vertical')
    assert.doesNotMatch(fonte, /bling/i)
    assert.ok(tpl.includes('lg:max-h-[max(240px,calc(100vh-390px))]'), 'M-1116: moldura de quatro fileiras')
    assert.doesNotMatch(tpl, /calc\(100vh-340px\)/)
  }

  // ─────────────── RECEITA no plural; tipo sem linha à vista some; a do grupo de outro tipo fica na A–Z
  {
    const t = await pagina([...CATEGORIAS(), cat('ou', 'Outras receitas', 'receita'), cat('ju', 'Juros', 'receita', 'g-co')])
    let h = await t.html()
    assert.deepEqual(corpo(h).filter((l) => l.length === 1).map((l) => l[0]), ['DESPESA · 8 CATEGORIAS', 'FORA DO RESULTADO · 3 CATEGORIAS', 'RECEITA · 3 CATEGORIAS'])
    assert.deepEqual(corpo(h).slice(-3).map((l) => l.slice(1, 3)), [['Juros', 'Compras'], ['Outras receitas', '—'], ['Vendas em marketplace', '—']], 'a de um grupo cujas outras são de outro tipo: no tipo dela, na A–Z pelo grupo')
    // Um tipo novo do cadastro entra no lugar dele na A–Z ("Investimento" entre Fora do resultado e Receita).
    const n = await pagina([...CATEGORIAS(), cat('iv', 'Aplicação', 't-iv')], { tipos: [...TIPOS(), { id: 't-iv', nome: 'Investimento', aparece_em: 'ambos', efeito: 'nao_entra', ativo: true }] })
    assert.deepEqual(corpo(await n.html()).filter((l) => l.length === 1).map((l) => l[0]), ['DESPESA · 8 CATEGORIAS', 'FORA DO RESULTADO · 3 CATEGORIAS', 'INVESTIMENTO · 1 CATEGORIA', 'RECEITA · 1 CATEGORIA'])
    t.p.busca = 'marketplace'
    h = await t.html()
    assert.deepEqual(corpo(h), [['RECEITA · 1 CATEGORIA'], ['', 'Vendas em marketplace', '—', 'Receita', 'Sim']])
    // Nenhuma cadastrada.
    const v = await pagina([])
    assert.match(texto(tabela(await v.html())), /Nenhuma categoria cadastrada/)
    assert.match(texto((await v.html()).split('data-selecao')[1]), /^> Selecionar todos 0 categorias · 0 selecionadas/)
  }

  // ─────────────── 4. a busca (categoria, grupo) e o Layout
  {
    const t = await pagina()
    const { p } = t
    const ids = async () => { await t.assentar(); return p.visiveis.map((r) => r.id).sort().join() }
    for (const [busca, esperado] of [['agua', 'ag'], ['contas consumo', 'ag,cc,en,in,t1'], ['frete', 'fe,fr'], ['transporte', 'fe,tr'], ['compras', 'br,co'], ['despesa', ''], ['', 'ag,br,cc,co,en,fe,fr,in,re,t1,tr,vm']]) {
      p.busca = busca
      assert.equal(await ids(), esperado, `busca "${busca}" (olha a categoria e o grupo, não o tipo)`)
    }
    let h = await t.html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['nome', 'grupo', 'tipo', 'ativa'])
    // Filtrar pelo Tipo e pela Ativa.
    p.marcarValor('tipo', p.opcoes.tipo.find((o) => o.rotulo === 'Despesa').valor, false)
    assert.equal(await ids(), 'br,co,re,vm')
    p.marcarValores('tipo', true)
    p.marcarValor('ativa', p.opcoes.ativa.find((o) => o.rotulo === 'Sim').valor, false)
    assert.equal(await ids(), 'en')
    h = await t.html()
    assert.deepEqual(corpo(h), [['DESPESA · 1 CATEGORIA'], ['', 'ENERGIA', 'Contas Consumo', 'Despesa', 'Não']], 'a do grupo sem a de mesmo nome à vista fica na linha do tipo dela')
    // O Layout diz "Categoria" (a chave guardada continua 'nome').
    assert.deepEqual([...h.split('data-menu-layout')[1].matchAll(/<span class="truncate">([^<]*)<\/span>/g)].map((m) => m[1]).slice(0, 4), ['Categoria', 'Grupo', 'Tipo', 'Ativa'])
    assert.match(h, /class="[^"]*\bbg-primary\b[^"]*"[^>]*data-acao="layout"/, 'filtro ligado: o Layout cheio na cor do tema')
    p.marcarValores('ativa', true)
    assert.equal(await ids(), 'ag,br,cc,co,en,fe,fr,in,re,t1,tr,vm')
    // Esconder fica no navegador.
    p.mostrarColuna('grupo', false)
    h = await t.html()
    assert.deepEqual(titulos(h), ['', 'Categoria', 'Tipo', 'Ativa'])
    assert.deepEqual(t.guardado, { 'categoriasFinanceiras.colunasOcultas': 'grupo' })
    assert.match(tabela(h), /<td colspan="4" /, 'a linha de grupo ocupa as colunas à vista')
    // A ordem das colunas (M-471); a caixinha fica na 1ª.
    t.ordem.mover('ativa', 'nome', t.p.COLUNAS.map((c) => c.chave))
    h = await t.html()
    assert.equal(titulos(h)[1], 'Ativa')
    assert.ok(t.guardado['categoriasFinanceiras.colunasOrdem'].startsWith('["ativa","nome"'))
  }

  // ─────────────── 5. o Incluir
  {
    const t = await pagina(CATEGORIAS(), { guardado: { 'categoriasFinanceiras.colunasOcultas': 'grupo' } })
    const { p, gravacoes, servidor } = t
    const grupo = (id) => servidor.grupos.find((g) => g.id === id)
    const tipo = (id) => servidor.tipos.find((x) => x.id === id)
    p.abrirNovo()
    let h = await t.html()
    assert.deepEqual(titulos(h), TITULOS, 'com todas, mesmo as escondidas')
    const novaLinha = (x) => tabela(x).split('data-linha="novo"')[1].split('</tr>')[0]
    assert.deepEqual([...novaLinha(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Categoria *'])
    assert.match(novaLinha(h), /aria-label="Categoria \*"/)
    assert.deepEqual(corpo(h)[0], ['', '', 'Grupo', 'Tipo *', 'Salvar Cancelar'])
    assert.match(novaLinha(h), /data-celula="ativa"><div class="flex items-center justify-center gap-1"><input type="checkbox" class="size-4 shrink-0 accent-primary" aria-label="Ativa" data-novo-ativa checked><button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar">Salvar<\/button><button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar">Cancelar<\/button><\/div>/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" disabled[^>]*data-acao="incluir"/, 'o + Incluir desligado com a linha aberta')
    assert.doesNotMatch(tpl, /\brequired\b/, 'sem borda vermelha')
    // O Grupo: "Sem grupo" e os grupos ATIVOS do cadastro, em A–Z (a Folha, inativa, fora).
    p.abrirMenu('grupo', p.novo, true)
    h = await t.html()
    const menu = h.split('data-menu-grupo')[1].split('</div></div>')[0]
    assert.deepEqual([...menu.matchAll(/<span[^>]*>([^<]*)<\/span>/g)].map((m) => m[1]), ['Sem grupo', 'Compras', 'Contas Consumo', 'Material', 'Transporte'])
    p.escolherGrupo(p.novo, grupo('g-cc'))
    // O Tipo: os tipos ATIVOS do cadastro, em A–Z (o Antigo, inativo, fora).
    p.abrirMenu('tipo', p.novo, true)
    h = await t.html()
    assert.deepEqual([...h.split('data-menu-tipo')[1].matchAll(/<span class="truncate">([^<]*)<\/span>/g)].map((m) => m[1]), ['Despesa', 'Fora do resultado', 'Receita'])
    // Sem o Tipo, não grava.
    p.novo.nome = '  GÁS  '
    p.salvarNovo()
    h = await t.html()
    assert.match(h, /role="alert"[^>]*>.*Preencha a Categoria e o Tipo\./)
    assert.deepEqual(gravacoes(), [])
    p.escolherTipo(p.novo, tipo('t-de'))
    h = await t.html()
    assert.deepEqual(corpo(h)[0].slice(2, 4), ['Contas Consumo', 'Despesa *'])
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/financeiro/categorias', { nome: 'GÁS', grupo_id: 'g-cc', tipo_id: 't-de', ativa: true }]])
    assert.doesNotMatch(h, /data-linha="novo"/)
    assert.deepEqual(corpo(h).slice(1, 4).map((l) => l[1]), ['Contas Consumo', 'ÁGUA', 'ENERGIA'], 'a do Grupo vazio escondida no Layout segue')
    assert.deepEqual(corpo(h)[4][1], 'GÁS', 'a nova, no grupo dela, na A–Z')
    // Sem grupo e inativa; a recusa do servidor (nome repetido no mesmo grupo) aparece com a frase dele.
    const r = await pagina()
    r.p.abrirNovo()
    r.p.novo.nome = 'Frete'
    r.p.escolherTipo(r.p.novo, tipo('t-de'))
    r.p.novo.ativa = false
    r.servidor.recusar = recusa(409, { code: 'categoria_repetida', mensagem: 'Já existe uma categoria com este nome neste grupo.' })
    r.p.salvarNovo()
    h = await r.html()
    assert.deepEqual(r.gravacoes(), [['POST', '/api/financeiro/categorias', { nome: 'Frete', grupo_id: null, tipo_id: 't-de', ativa: false }]])
    assert.match(h, /role="alert"[^>]*>.*Já existe uma categoria com este nome neste grupo\./)
    assert.match(tabela(h).split('data-linha="novo"')[1].split('</tr>')[0], /value="Frete"/, 'o digitado fica')
    r.p.cancelarNovo()
    assert.doesNotMatch(await r.html(), /data-linha="novo"/)
    // Quem não é administrador: + Incluir e lixeira desligados ("Só administrador").
    const u = await pagina(CATEGORIAS(), { admin: false })
    h = await u.html()
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0" disabled title="Só administrador" data-acao="incluir"/)
  }

  // ─────────────── 5b. editar na célula da linha (Categoria digitada; Grupo, Tipo e Ativa pelo menu)
  {
    const t = await pagina()
    const { p, gravacoes, row, servidor } = t
    const grupo = (id) => servidor.grupos.find((g) => g.id === id)
    const tipo = (id) => servidor.tipos.find((x) => x.id === id)
    assert.match(tpl, /@focus="preencher\(row, \$event\)"\s+@blur="aoSair\(row, \$event\)"\s+@keydown\.enter="sair"\s+@keydown\.esc="preencher\(row, \$event\); sair\(\$event\)"/)
    assert.match(tpl, /aria-label="Categoria"\n/)
    await t.editarNome('fr', 'Frete')
    assert.deepEqual(gravacoes(), [], 'sem mudança, nada')
    await t.editarNome('fr', '')
    assert.deepEqual(gravacoes(), [], 'Categoria vazia não grava')
    assert.match(await t.html(), /role="alert"[^>]*>.*A Categoria é obrigatória\./)
    await t.editarNome('fr', ' Fretes ')
    p.escolherTipo(row('re'), tipo('t-de'))
    p.escolherAtiva(row('t1'), false)
    p.escolherGrupo(row('fr'), grupo('g-tr'))
    p.escolherGrupo(row('fe'), null)
    // Escolher o que ela já tem não grava.
    p.escolherGrupo(row('ag'), grupo('g-cc'))
    p.escolherTipo(row('ag'), tipo('t-de'))
    await t.assentar()
    assert.deepEqual(gravacoes(), [
      ['PATCH', '/api/financeiro/categorias/fr', { nome: 'Fretes' }],
      ['PATCH', '/api/financeiro/categorias/re', { tipo_id: 't-de' }],
      ['PATCH', '/api/financeiro/categorias/t1', { ativa: false }],
      ['PATCH', '/api/financeiro/categorias/fr', { grupo_id: 'g-tr' }],
      ['PATCH', '/api/financeiro/categorias/fe', { grupo_id: null }],
    ])
    // O Grupo de qualquer categoria: os grupos ativos do cadastro (não é mais outra categoria; nenhuma é "grupo").
    assert.deepEqual(p.gruposPara(row('co')).map((c) => c.nome), ['Compras', 'Contas Consumo', 'Material', 'Transporte'])
    assert.deepEqual(p.gruposPara(row('cc')).map((c) => c.nome), ['Compras', 'Contas Consumo', 'Material', 'Transporte'])
    const h = await t.html()
    const celula = (id, c) => tabela(h).split(`data-linha="${id}"`)[1].split('</tr>')[0].split(`data-celula="${c}"`)[1].split('</td>')[0]
    assert.doesNotMatch(tpl, /É grupo de/, 'a categoria-grupo de antes saiu')
    assert.match(celula('cc', 'grupo'), /<span class="h-\[33px\] w-full">—<\/span>/, 'sem grupo: "—", com o menu')
    assert.match(celula('ag', 'grupo'), /Contas Consumo/)
    assert.match(celula('fr', 'grupo'), /Transporte/, 'o nome do grupo novo vem do servidor')
    assert.match(celula('re', 'tipo'), /Despesa/)
    assert.match(celula('t1', 'ativa'), /Não/)
    // A tela relê a ordem só no Atualizar ou ao mudar a busca: editar não faz a linha sumir.
    assert.ok(p.visiveis.some((c) => c.id === 'fr'))
    // Recusada pelo servidor (ex.: o tipo novo não aparece onde a categoria já está): a frase dele e o de antes volta.
    servidor.recusar = recusa(409, { code: 'categoria_tipo', mensagem: 'Recusa inventada do servidor.' })
    p.escolherTipo(row('vm'), tipo('t-de'))
    await t.assentar()
    const h2 = await t.html()
    assert.match(h2, /role="alert"[^>]*>.*Recusa inventada do servidor\./)
    assert.match(tabela(h2).split('data-linha="vm"')[1].split('</tr>')[0], /Receita/)
  }

  // ─────────────── 5c. o grupo e o tipo inativos não são oferecidos; quem já está neles os vê marcados
  {
    const t = await pagina([...CATEGORIAS(), cat('an', 'Antiga', 't-an')], { grupos: GRUPOS().map((g) => (g.id === 'g-tr' ? { ...g, ativo: false } : g)) })
    const { p, row, gravacoes, servidor } = t
    const nomesDoMenu = (h) => [...h.split('data-menu-grupo')[1].split('</div></div>')[0].matchAll(/<span[^>]*>([^<]*)<\/span>/g)].map((m) => m[1])
    // A linha nova: Transporte e Folha (inativos) ficam fora.
    p.abrirNovo()
    p.abrirMenu('grupo', p.novo, true)
    assert.deepEqual(nomesDoMenu(await t.html()), ['Sem grupo', 'Compras', 'Contas Consumo', 'Material'])
    p.cancelarNovo()
    // A célula de quem não está nele: também fora.
    assert.deepEqual(p.gruposPara(row('fr')).map((c) => c.nome), ['Compras', 'Contas Consumo', 'Material'])
    // A célula de quem já está nele (FRETE em Transporte): continua no menu, marcado; a coluna segue com o nome.
    p.abrirMenu('grupo', row('fe'), true)
    let h = await t.html()
    assert.deepEqual(nomesDoMenu(h), ['Sem grupo', 'Compras', 'Contas Consumo', 'Material', 'Transporte'])
    assert.match(h.split('data-menu-grupo')[1], /<input type="checkbox" class="size-4 shrink-0 accent-primary" checked><span class="truncate">Transporte<\/span>/)
    assert.match(tabela(h).split('data-linha="fe"')[1].split('</tr>')[0].split('data-celula="grupo"')[1].split('</td>')[0], /Transporte/)
    // O tipo inativo (Antigo): só no menu de quem já está nele, marcado.
    assert.deepEqual(p.tiposPara(row('an')).map((x) => x.nome), ['Antigo', 'Despesa', 'Fora do resultado', 'Receita'])
    assert.deepEqual(p.tiposPara(row('fr')).map((x) => x.nome), ['Despesa', 'Fora do resultado', 'Receita'])
    p.abrirMenu('tipo', row('an'), true)
    h = await t.html()
    assert.match(h.split('data-menu-tipo')[1], /<input type="checkbox" class="size-4 shrink-0 accent-primary" checked><span class="truncate">Antigo<\/span>/)
    assert.ok(corpo(h).some((l) => l[0] === 'ANTIGO · 1 CATEGORIA'), 'a linha de grupo do tipo inativo segue, com quem está nele')
    // Tirar do grupo inativo grava; depois disso ele some do menu dela também.
    p.escolherGrupo(row('fe'), null)
    await t.assentar()
    assert.deepEqual(gravacoes(), [['PATCH', '/api/financeiro/categorias/fe', { grupo_id: null }]])
    assert.ok(!p.gruposPara(row('fe')).some((c) => c.id === 'g-tr'))
    // Reativado (na subaba Grupo), volta a ser oferecido depois do Atualizar.
    servidor.grupos.find((g) => g.id === 'g-tr').ativo = true
    await p.atualizar()
    assert.ok(p.gruposPara(row('fr')).some((c) => c.id === 'g-tr'))
  }

  // ─────────────── 4b. o Excluir: o motivo do que não pode e o Desativar
  {
    const t = await pagina()
    const { p, gravacoes, servidor } = t
    // Marca a Contas Consumo (em 2 contas) e a Retirada (sem uso).
    p.selecao.alternar(t.row('cc'))
    p.selecao.alternar(t.row('re'))
    let h = await t.html()
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 12 categorias · 2 selecionadas/)
    await p.selecao.abrir(p.selecao.excluir)
    h = await t.html()
    assert.deepEqual([...h.split('data-lista-selecao')[1].split('</ul>')[0].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => texto(m[1])), ['Contas Consumo (em 2 contas a pagar/receber)', 'Retirada (sem uso)'])
    assert.match(texto(h.split('data-aviso="em-uso"')[1]), /^>\s*A categoria em uso não sai: continua na lista e pode ser desativada\./)
    await p.selecao.confirmar()
    h = await t.html()
    assert.deepEqual(gravacoes().map(([m, u, b]) => [m, u, b.ids]), [
      ['POST', '/api/financeiro/categorias/excluir-varios', ['cc', 're']],
      ['POST', '/api/financeiro/categorias/excluir-varios', ['cc', 're']],
    ])
    assert.deepEqual(gravacoes()[0][2].so_conferir, true, 'primeiro, só conferir')
    // A Retirada saiu; a Contas Consumo voltou com o motivo e a oferta de desativar.
    assert.ok(!servidor.categorias.some((c) => c.id === 're'))
    assert.match(texto(h), /1 excluída; 1 recusada/)
    assert.match(texto(h), /Está em 2 contas a pagar\/receber; desative em vez de excluir\./)
    assert.match(h, /data-aviso="desativar-recusadas"/)
    assert.match(texto(h.split('data-aviso="desativar-recusadas"')[1]), /^> A categoria que não pôde sair pode ser desativada: fica no cadastro, como inativa\. Desativar/)
    await p.desativarRecusadas()
    await t.assentar()
    assert.deepEqual(gravacoes().slice(2), [['PATCH', '/api/financeiro/categorias/cc', { ativa: false }]])
    h = await t.html()
    assert.doesNotMatch(h, /data-aviso="desativar-recusadas"/)
    assert.deepEqual(corpo(h)[1], ['', 'Contas Consumo', '—', 'Despesa', 'Não'])
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 11 categorias · 0 selecionadas/, 'feito: a seleção limpa')
    // As do grupo Contas Consumo (sem uso): saem todas; a categoria Contas Consumo fica.
    const g = await pagina()
    for (const id of ['ag', 'en', 'in', 't1']) g.p.selecao.alternar(g.row(id))
    await g.p.selecao.abrir(g.p.selecao.excluir)
    await g.p.selecao.confirmar()
    h = await g.html()
    assert.match(texto(h), /4 excluídas/)
    assert.doesNotMatch(h, /data-aviso="desativar-recusadas"/)
    assert.deepEqual(corpo(h).slice(0, 2), [['DESPESA · 4 CATEGORIAS'], ['', 'Contas Consumo', '—', 'Despesa', 'Sim']])
  }

  console.log('cadastro-financeiro-categoria-m1094: ok')
})().catch((e) => { console.error(e); process.exit(1) })
