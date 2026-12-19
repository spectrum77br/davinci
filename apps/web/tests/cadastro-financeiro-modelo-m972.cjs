// Run from apps/web: node tests/cadastro-financeiro-modelo-m972.cjs
// M-972 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo. A página
// DE VERDADE (setup + HTML de SSR) com o topo de Cadastros de verdade e a peça da M-550 de verdade; o
// servidor é um dublê (só dados falsos, nenhuma rede). Trava:
//  - as abas: Financeiro em A–Z (Cliente | Cliente modelo | Fornecedor | Fornecedor modelo), todas só
//    administrador; o grupo segue abrindo em Cliente; uma página para as duas, pelo :aba;
//  - a tela: Layout | Excel | Atualizar | + Incluir e, à direita, "3 clientes modelo · 0 selecionados";
//    caixinha + Nome em A–Z; vazio "Nenhum cliente modelo." / "Nenhum fornecedor modelo.";
//  - incluir e renomear (clique na linha); nome repetido mostra a recusa do servidor;
//  - a lixeira: a janela mostra antes o uso ("em uso em 3 clientes") e o aviso; o em uso volta
//    recusado com o motivo do servidor; o sem uso sai de vez;
//  - o Excel: Nome e Em uso, arquivo "cliente-modelo-AAAA-MM-DD";
//  - quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre;
//  - sem Bling, sem símbolo nem contagem no nome das abas; cores só pelo tema.
// M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): os dois viraram UM cadastro, o Parceiro modelo
// (/cadastros/financeiro-parceiro-modelo, /api/financeiro/parceiro-modelos da M-1100): colunas Nome |
// Categoria sugerida ("—" sem); a janela com Nome * e a Categoria sugerida (as ativas A–Z, opcional; a já
// gravada e desativada segue no campo); o Excel Nome | Categoria sugerida | Em uso, arquivo
// "parceiro-modelo-AAAA-MM-DD.csv"; os textos e a ajuda dizem "parceiro modelo". As partes de antes
// ficaram, com o que mudou.
// M-1117 (Prévia 201, 19/12/2026): o Parceiro modelo virou a subaba Categoria de Cadastros › Financeiro ›
// Parceiro (a quarta fileira: Categoria | Parceiro; o clique em Parceiro abre na subaba Parceiro), no mesmo
// endereço. Só os nomes: a coluna "Nome" vira "Categoria" e "Categoria sugerida" vira "Categoria de contas
// sugerida" (janela, Excel e Ajuda); o contador "3 categorias · 0 selecionadas"; o Excel
// "categoria-de-parceiro-AAAA-MM-DD.csv"; os avisos dizem "categoria de parceiro" onde diziam "modelo";
// moldura de quatro fileiras (390px).
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + texto(a[2])))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const semComentario = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const nomes = (h) => [...tabela(h).matchAll(/data-celula="nome"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1]))

const lib = {}
new Function('exports', transpile(ler('lib/financeiroAgentes.ts')))(lib)

// A peça da M-550, de verdade.
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))

const ARQUIVO = 'pages/cadastro-financeiro-modelo.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-financeiro-modelo.vue' })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'mod' })
const template = compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'mod', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const MODELOS = () => [
  { id: 'm-var', nome: 'Varejo', usos: 3, categoria_id: null, categoria_nome: null },
  { id: 'm-ata', nome: 'atacado', usos: 0, categoria_id: 'c-imp', categoria_nome: 'Compras › IMPORTADO' },
  { id: 'm-mkt', nome: 'Marketplace', usos: 1, categoria_id: null, categoria_nome: null },
]
// M-1103: as categorias (GET /api/financeiro/categorias; fora de ordem e com uma desativada).
const CATEGORIAS = () => [
  { id: 'c-sal', nome: 'Salários', grupo: 'Pessoal', ativa: true },
  { id: 'c-imp', nome: 'IMPORTADO', grupo: 'Compras', ativa: true },
  { id: 'c-vel', nome: 'Velha', grupo: 'Compras', ativa: false },
  { id: 'c-out', nome: 'Outros', grupo: null, ativa: true },
]
const NOME_CATEGORIA = (id) => {
  const c = CATEGORIAS().find((x) => x.id === id)
  return c ? (c.grupo ? `${c.grupo} › ${c.nome}` : c.nome) : null
}

// O dublê do servidor (routers/financeiro_agente_modelos.py, router_parceiro).
const servidor = (estado) => (method, url, body) => {
  const rota = '/api/financeiro/parceiro-modelos'
  if (method === 'GET' && url === '/api/financeiro/categorias') {
    if (estado.categoriasFalham) throw recusa(500, 'Fora do ar.')
    return CATEGORIAS()
  }
  if (estado.recusar) throw estado.recusar
  if (method === 'GET' && url === rota) return structuredClone(estado.modelos)
  if (method === 'POST' && url === rota) {
    if (estado.modelos.some((m) => m.nome.toLowerCase() === body.nome.toLowerCase())) throw recusa(409, { code: 'modelo_repetido', mensagem: 'Já existe uma categoria de parceiro com este nome.' })
    const m = { id: `m-${estado.modelos.length}`, nome: body.nome, usos: 0, categoria_id: body.categoria_id ?? null, categoria_nome: NOME_CATEGORIA(body.categoria_id) }
    estado.modelos.push(m)
    return structuredClone(m)
  }
  const um = new RegExp(`^${rota}/(m-[a-z0-9]+)$`).exec(url)
  if (method === 'PATCH' && um) {
    const m = estado.modelos.find((x) => x.id === um[1])
    m.nome = body.nome
    if ('categoria_id' in body) Object.assign(m, { categoria_id: body.categoria_id, categoria_nome: NOME_CATEGORIA(body.categoria_id) })
    return structuredClone(m)
  }
  if (method === 'POST' && url === `${rota}/excluir-varios`) {
    const plural = 'parceiros'
    const singular = 'parceiro'
    const usos = (id) => estado.modelos.find((m) => m.id === id).usos
    const quem = (n) => `${n} ${n === 1 ? singular : plural}`
    if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((id) => [id, usos(id) ? `em uso em ${quem(usos(id))}` : 'sem uso'])), recusados: [] }
    const recusados = body.ids.filter(usos).map((id) => ({ id, nome: estado.modelos.find((m) => m.id === id).nome, motivo: `Em uso em ${quem(usos(id))}.` }))
    const livres = body.ids.filter((id) => !usos(id))
    estado.modelos = estado.modelos.filter((m) => !livres.includes(m.id))
    return { excluidos: livres, recusados, notas: [] }
  }
  throw new Error(`api falsa não conhece ${method} ${url}`)
}

async function montar({ admin = true, estado = { modelos: MODELOS() } } = {}) {
  const aba = 'financeiro-parceiro-modelo'
  const chamadas = []
  const baixados = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(body)] : [])])
    return servidor(estado)(method, url, body)
  }
  const user = admin ? { role: 'admin', status: 'active' } : { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true } } }
  const ajudas = []
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => ajudas.push(a), useIsAdmin: () => Vue.ref(admin),
    useRoute: () => { throw new Error('M-1103: a página não lê mais o endereço') },
    document: { createElement: () => { const a = { click() { baixados.push(a.download) } }; return a } },
    URL: { createObjectURL: () => 'blob:0', revokeObjectURL() {} },
    Blob: class { constructor(partes) { this.partes = partes; baixados.push(partes.join('')) } },
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/financeiroAgentes') return lib
    if (n === '~/lib/date') return { isoToday: () => '2026-12-18' }
    if (n === 'reka-ui') return reka
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: `/cadastros/${aba}` })
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled, type: attrs.type }, slots.default?.()) })
    return semComentario(await renderToString(app))
  }
  return { p, chamadas, html, estado, baixados, ajudas }
}

// ═══════════════════════════════════════════════ 1) as abas, a página e o servidor
{
  const g = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
  // M-1103: Categoria | Conta financeira | Parceiro | Parceiro modelo, todas só administrador. M-1116: a Categoria
  // virou a aba Contas (as subabas Categoria | Grupo | Tipo, só administrador). M-1117: o Parceiro modelo saiu da
  // terceira fileira e virou a subaba Categoria do Parceiro (Categoria | Parceiro, só administrador).
  assert.deepEqual(g.abas.map((t) => [t.label, t.to, t.adminOnly, t.resource]), [
    ['Conta financeira', '/cadastros/financeiro-conta-financeira', undefined, undefined], // M-1068; M-1119: com as subabas
    ['Contas', '/cadastros/financeiro-categoria', undefined, undefined], // M-1094, M-1116
    ['Parceiro', '/cadastros/financeiro-parceiro', undefined, undefined], // M-1117: com as subabas
    ['Regra de lançamento', '/cadastros/financeiro-regra-lancamento', true, undefined], // M-1106
  ], 'A–Z')
  const parceiro = g.abas.find((t) => t.label === 'Parceiro')
  assert.deepEqual(parceiro.abas.map((t) => [t.label, t.to, t.adminOnly, t.resource, t.entrada]), [
    ['Categoria', '/cadastros/financeiro-parceiro-modelo', true, undefined, undefined],
    ['Parceiro', '/cadastros/financeiro-parceiro', true, undefined, true],
  ], 'A–Z, só administrador; o endereço de antes')
  assert.equal(nav.destinoDoGrupo(g.abas, { role: 'admin' }), '/cadastros/financeiro-parceiro', 'M-1103: o grupo abre no Parceiro')
  assert.equal(nav.allowedTabs(g.abas, { role: 'admin' }).find((t) => t.label === 'Parceiro').to, '/cadastros/financeiro-parceiro', 'M-1117: o clique em Parceiro abre na subaba Parceiro')
  assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/financeiro-parceiro-modelo').label, 'Financeiro')
  assert.equal(nav.grupoDaRota(g.abas, '/cadastros/financeiro-parceiro-modelo').label, 'Parceiro')
  assert.equal(nav.grupoDaRota(g.abas, '/cadastros/financeiro-parceiro').label, 'Parceiro')
  // Sem símbolo nem contagem no nome das abas.
  for (const t of [...g.abas, ...parceiro.abas]) assert.match(t.label, /^[A-Za-zÀ-ú ]+$/, t.label)
  const tudo = { view: true, edit: true, delete: true }
  const veModelo = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).flatMap((x) => nav.allowedTabs(x.abas, u)).flatMap((t) => (t.abas ? nav.allowedTabs(t.abas, u) : [t])).some((t) => t.to === '/cadastros/financeiro-parceiro-modelo')
  assert.ok(veModelo({ role: 'admin' }))
  assert.ok(!veModelo({ role: 'user', permissions: { cadastro_produtos: tudo, cadastro: tudo, financeiro_pagar: tudo, financeiro_receber: tudo } }))

  assert.match(fonte, /definePageMeta\(\{\n  path: '\/cadastros\/financeiro-parceiro-modelo',\n  middleware: \['admin'\],\n\}\)/, 'um endereço só; só administrador')
  assert.doesNotMatch(fonte, /Bling/, 'não cita Bling')
  assert.doesNotMatch(semComentario(descriptor.template.content), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')

  // O servidor e o Histórico (os nomes que a tela usa).
  const rotas = ler('../api/app/routers/financeiro_agente_modelos.py')
  assert.ok(rotas.includes('router_parceiro = APIRouter(prefix="/api/financeiro/parceiro-modelos"'))
  assert.doesNotMatch(rotas, /require_permission/, 'só administrador')
  assert.ok(ler('../api/app/main.py').includes('financeiro_agente_modelos_router.router_parceiro'))
  const hnomes = ler('../api/app/historico/nomes.py')
  assert.ok(hnomes.includes('"/cadastros/financeiro-parceiro-modelo": "Cadastros › Financeiro › Parceiro › Categoria"'))
  assert.ok(hnomes.includes('"/api/financeiro/parceiro-modelos": "Cadastros › Financeiro › Parceiro › Categoria"'))
  assert.ok(hnomes.includes('"Cadastros › Financeiro › Parceiro modelo": "Cadastros › Financeiro › Parceiro › Categoria"'), 'os registros antigos saem com o nome de hoje')
  assert.ok(hnomes.includes('"financeiro_agente_modelos": "Categoria de parceiro (Cadastros › Financeiro)"'))
  assert.ok(hnomes.includes('("financeiro_agente_modelos", "categoria_id"): "Categoria de contas sugerida"'))
  assert.ok(hnomes.includes('("financeiro_agentes", "modelo_id"): "Categoria"'))
  // O grupo de acesso (Usuários › Grupos): a linha Financeiro com as subabas do Parceiro.
  assert.match(ler('lib/acessoGrupos.ts'), /inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, Parceiro › Categoria, Parceiro › Parceiro, Regra de lançamento'/)
  // As recusas do servidor dizem "categoria de parceiro" (M-1117; só as frases mudam, os códigos ficam).
  const regras = ler('../api/app/services/financeiro_agentes.py')
  assert.ok(regras.includes('MSG_MODELO_NAO_ENCONTRADO = "Categoria de parceiro não encontrada."'))
  assert.ok(regras.includes('MSG_MODELO_REPETIDO = "Já existe uma categoria de parceiro com este nome."'))
}

// ═══════════════════════════════════════════════ 2) a lib
{
  assert.deepEqual(lib.PALAVRAS_MODELO, { singular: 'categoria', plural: 'categorias', titulo: 'Categoria' })
  assert.equal(lib.ROTULO_MODELO, 'Categoria')
  assert.equal(lib.ROTULO_SUGERIDA, 'Categoria de contas sugerida')
  assert.equal(lib.SUBABA_MODELO, 'financeiro-parceiro-modelo')
  assert.equal(lib.SUBABA, 'financeiro-parceiro')
  assert.equal(lib.textoUsos(1), '1 parceiro')
  assert.equal(lib.textoUsos(3), '3 parceiros')
  assert.equal(lib.textoUsos(null), '0 parceiros')
  assert.equal(lib.AVISO_LIXEIRA_MODELO, 'Categoria usada por algum parceiro não sai: troque a categoria deles antes.')
  assert.deepEqual(lib.ordenarModelos(MODELOS()).map((m) => m.nome), ['atacado', 'Marketplace', 'Varejo'], 'A–Z sem diferenciar maiúscula')
  assert.equal(lib.csvModelos([{ nome: 'Varejo', usos: 3, categoria_nome: 'Compras › IMPORTADO' }, { nome: 'Do "x"' }]),
    '"Categoria","Categoria de contas sugerida","Em uso"\n"Varejo","Compras › IMPORTADO","3"\n"Do ""x""","","0"')
  assert.equal(lib.arquivoExcelModelo('2026-12-19'), 'categoria-de-parceiro-2026-12-19.csv')
  assert.equal(lib.NOME_MODELO_MAX, 60)
  assert.equal(lib.msgErroModelo(recusa(409, { code: 'modelo_repetido', mensagem: 'Já existe uma categoria de parceiro com este nome.' })), 'Já existe uma categoria de parceiro com este nome.')
  assert.equal(lib.msgErroModelo(recusa(403, { code: 'admin_only' })), 'Só administrador.')
  assert.equal(lib.msgErroModelo(recusa(422, [{ msg: 'String should have at most 60 characters' }])), 'String should have at most 60 characters')
  // A Categoria sugerida: "Grupo › Nome"; a lista só com as ativas, A–Z; a gravada e desativada entra.
  assert.equal(lib.nomeDaCategoria({ nome: 'IMPORTADO', grupo: 'Compras' }), 'Compras › IMPORTADO')
  assert.equal(lib.nomeDaCategoria({ nome: 'Outros', grupo: null }), 'Outros')
  assert.deepEqual(lib.opcoesDeCategoria(CATEGORIAS()).map((c) => [c.id, c.nome]), [['c-imp', 'Compras › IMPORTADO'], ['c-out', 'Outros'], ['c-sal', 'Pessoal › Salários']])
  assert.deepEqual(lib.opcoesDeCategoria(CATEGORIAS(), { id: 'c-vel', nome: 'Compras › Velha' }).map((c) => c.id), ['c-imp', 'c-vel', 'c-out', 'c-sal'])
  assert.deepEqual(lib.opcoesDeCategoria(CATEGORIAS(), { id: 'c-imp', nome: 'Compras › IMPORTADO' }).length, 3, 'a ativa não repete')
  assert.deepEqual(lib.opcoesDeCategoria([], { id: null, nome: null }), [])
}

;(async () => {
  // ═══════════════════════════════════════════════ 3) a tela do Parceiro modelo (M-1117: Parceiro › Categoria)
  {
    const t = await montar()
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/financeiro/parceiro-modelos'], ['GET', '/api/financeiro/categorias']])
    const f = fileiras(h)
    assert.equal(f.length, 4, 'quatro fileiras')
    assert.ok(f[1].includes('*Financeiro'), f[1].join())
    assert.deepEqual(f[2], ['Conta financeira', 'Contas', '*Parceiro', 'Regra de lançamento'])
    assert.deepEqual(f[3], ['*Categoria', 'Parceiro'])
    assert.ok(descriptor.template.content.includes('lg:max-h-[max(240px,calc(100vh-390px))]'), 'moldura de quatro fileiras')
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)),
      ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.equal(contagem(h), '3 categorias · 0 selecionadas')
    assert.deepEqual([...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1])), ['', 'Categoria', 'Categoria de contas sugerida'])
    assert.deepEqual(nomes(h), ['atacado', 'Marketplace', 'Varejo'], 'A–Z')
    assert.deepEqual([...tabela(h).matchAll(/data-celula="categoria"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])), ['Compras › IMPORTADO', '—', '—'])
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/)
    assert.equal(t.ajudas.length, 1, 'a ajuda (useAjuda) como a dos Tipos')
    const ajuda = JSON.stringify(t.ajudas[0])
    assert.doesNotMatch(ajuda, /Parceiro modelo|[Mm]odelo|Categoria sugerida/, 'M-1117: a ajuda diz categoria de parceiro')
    assert.match(ajuda, /categoria de parceiro/)
    assert.match(ajuda, /Categoria de contas sugerida/)
    assert.deepEqual(t.ajudas[0].conteudo[0].itens.map((i) => i.termo), ['Categoria', 'Categoria de contas sugerida', 'Editar'])
    assert.doesNotMatch(ajuda, /[Ff]ornecedor|[Cc]liente/, 'a ajuda diz parceiro')

    // Layout: o filtro pelo Nome.
    t.p.alternarNome('Varejo', false)
    h = await t.html()
    assert.deepEqual(nomes(h), ['atacado', 'Marketplace'])
    assert.equal(t.p.filtroLigado, true)
    t.p.marcarNomes(false)
    h = await t.html()
    assert.match(texto(tabela(h)), /Nenhuma categoria com este filtro\./)
    assert.ok(descriptor.template.content.includes('<div class="px-1 pb-1 text-[11px] font-semibold">Categoria</div>'), 'o filtro do Layout diz Categoria')
    assert.ok(descriptor.template.content.includes("'Filtrar as linhas pela Categoria'"))
    t.p.marcarNomes(true)

    // + Incluir: abre vazia, com a Categoria sugerida ("—" e as ativas A–Z); grava e entra em A–Z.
    t.p.abrirCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"[\s\S]*Incluir categoria[\s\S]*Categoria \*[\s\S]*maxlength="60"/)
    const janela = h.slice(h.indexOf('data-janela="cadastro"'))
    const iCat = janela.indexOf('data-campo="cadastro-categoria"')
    assert.ok(janela.indexOf('data-campo="cadastro-nome"') < iCat, 'abaixo do Nome')
    const campo = janela.slice(janela.lastIndexOf('<label', iCat), janela.indexOf('</label>', iCat))
    assert.equal(texto(campo), 'Categoria de contas sugerida — Compras › IMPORTADO Outros Pessoal › Salários')
    assert.deepEqual([...campo.matchAll(/<option value(?:="([^"]*)")?[ >]/g)].map((m) => m[1] ?? ''), ['', 'c-imp', 'c-out', 'c-sal'])
    assert.equal(t.p.cadNome, '')
    assert.equal(t.p.cadCategoria, '')
    t.p.cadNome = ' Assinatura '
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(2), [['POST', '/api/financeiro/parceiro-modelos', { nome: 'Assinatura', categoria_id: null }], ['GET', '/api/financeiro/parceiro-modelos']])
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.deepEqual(nomes(h), ['Assinatura', 'atacado', 'Marketplace', 'Varejo'])
    assert.equal(contagem(h), '4 categorias · 0 selecionadas')
    // Incluir com a categoria: vai no POST.
    t.p.abrirCadastro()
    t.p.cadNome = 'Frete'
    t.p.cadCategoria = 'c-sal'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['POST', '/api/financeiro/parceiro-modelos', { nome: 'Frete', categoria_id: 'c-sal' }])
    assert.match(texto(tabela(await t.html())), /Frete Pessoal › Salários/)
    // Repetido: a frase do servidor na janela, que fica aberta.
    t.p.abrirCadastro()
    t.p.cadNome = 'varejo'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-aviso="erro"[^>]*>[\s\S]*Já existe uma categoria de parceiro com este nome\./)
    // Vazio: nem chama o servidor.
    const n = t.chamadas.length
    t.p.cadNome = '  '
    await t.p.salvarCadastro()
    assert.equal(t.chamadas.length, n)
    assert.equal(t.p.cadErro, 'Digite a Categoria.')
    t.p.fecharCadastro()
    // Renomear (clicar na linha): a janela abre com o nome e diz quantos usam; PATCH só com o nome.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'Varejo'))
    assert.equal(t.p.cadNome, 'Varejo')
    h = await t.html()
    assert.match(texto(h), /Editar categoria .* 3 parceiros usam esta categoria: o nome novo aparece neles\./)
    t.p.cadNome = 'Varejo online'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/financeiro/parceiro-modelos/m-var', { nome: 'Varejo online' }])
    // Trocar só a categoria: o PATCH leva o nome e a categoria; "—" manda null.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'atacado'))
    assert.equal(t.p.cadCategoria, 'c-imp', 'abre na categoria dele')
    t.p.cadCategoria = 'c-out'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/financeiro/parceiro-modelos/m-ata', { nome: 'atacado', categoria_id: 'c-out' }])
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'atacado'))
    t.p.cadCategoria = ''
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/financeiro/parceiro-modelos/m-ata', { nome: 'atacado', categoria_id: null }])
    // Sem mudar nada, nem chama.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'atacado'))
    const m = t.chamadas.length
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.slice(m), [['GET', '/api/financeiro/parceiro-modelos']])

    // Excel: Categoria, Categoria de contas sugerida e Em uso, todas as linhas, "categoria-de-parceiro-AAAA-MM-DD.csv".
    t.p.alternarNome('Varejo online', false)
    t.p.baixarExcel()
    assert.equal(t.baixados.at(-1), 'categoria-de-parceiro-2026-12-18.csv')
    assert.equal(t.baixados.at(-2), '\uFEFF"Categoria","Categoria de contas sugerida","Em uso"\n"Assinatura","","0"\n"atacado","","0"\n"Frete","Pessoal › Salários","0"\n"Marketplace","","1"\n"Varejo online","","3"', 'com ou sem filtro, todas')
  }
  {
    // A categoria gravada que foi desativada segue no campo (selecionada) e não vai no PATCH sem mudar.
    const modelos = [{ id: 'm-v', nome: 'velho', usos: 0, categoria_id: 'c-vel', categoria_nome: 'Compras › Velha' }]
    const t = await montar({ estado: { modelos } })
    t.p.abrirCadastro(t.p.visiveis[0])
    const h = await t.html()
    const janela = h.slice(h.indexOf('data-janela="cadastro"'))
    const i = janela.indexOf('data-campo="cadastro-categoria"')
    const campo = janela.slice(janela.lastIndexOf('<label', i), janela.indexOf('</label>', i))
    assert.equal(texto(campo), 'Categoria de contas sugerida — Compras › IMPORTADO Compras › Velha Outros Pessoal › Salários')
    assert.equal(t.p.cadCategoria, 'c-vel')
    t.p.cadNome = 'velho 2'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/financeiro/parceiro-modelos/m-v', { nome: 'velho 2' }])
  }
  {
    // As categorias não vieram: a tabela continua; a janela mostra "—" e a do modelo aberto.
    const t = await montar({ estado: { modelos: MODELOS(), categoriasFalham: true } })
    let h = await t.html()
    assert.doesNotMatch(h, /role="alert"/)
    assert.deepEqual(nomes(h), ['atacado', 'Marketplace', 'Varejo'])
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'atacado'))
    h = await t.html()
    const janela = h.slice(h.indexOf('data-janela="cadastro"'))
    const i = janela.indexOf('data-campo="cadastro-categoria"')
    assert.equal(texto(janela.slice(janela.lastIndexOf('<label', i), janela.indexOf('</label>', i))), 'Categoria de contas sugerida — Compras › IMPORTADO')
  }
  {
    // A lixeira: a janela mostra antes o uso e o aviso; o em uso volta recusado com o motivo; o sem
    // uso sai de vez (POST …/excluir-varios, nunca DELETE de um em um).
    const t = await montar()
    const varejo = t.p.visiveis.find((x) => x.nome === 'Varejo')
    const atacado = t.p.visiveis.find((x) => x.nome === 'atacado')
    t.p.selecao.alternar(varejo)
    t.p.selecao.alternar(atacado)
    assert.equal(contagem(await t.html()), '3 categorias · 2 selecionadas')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir], ['POST', '/api/financeiro/parceiro-modelos/excluir-varios', true], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir as 2 categorias marcadas?')
    assert.equal(t.p.selecao.detalheTexto(varejo), 'em uso em 3 parceiros', 'o uso aparece na janela, antes')
    assert.equal(t.p.selecao.detalheTexto(atacado), 'sem uso')
    // O aviso vai no espaço da janela da peça (#janela).
    assert.match(descriptor.template.content, /<template #janela>\s*<p[^>]*data-aviso="de-vez"[^>]*>\s*\{\{ AVISO_LIXEIRA \}\}/)
    assert.equal(t.p.AVISO_LIXEIRA, 'Categoria usada por algum parceiro não sai: troque a categoria deles antes.')
    await t.p.selecao.confirmar()
    await assentar()
    const h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^1 excluída; 1 recusada:/)
    assert.match(texto(h), /Varejo[^]*Em uso em 3 parceiros\./, 'a recusa com o motivo do servidor')
    assert.deepEqual(nomes(h), ['Marketplace', 'Varejo'], 'o sem uso saiu de vez')
    assert.ok(!t.chamadas.some(([mt]) => mt === 'DELETE'))
    // Um só: a frase com o nome.
    t.p.selecao.limpar()
    t.p.selecao.alternar(t.p.visiveis.find((x) => x.nome === 'Marketplace'))
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    assert.equal(t.p.selecao.frase, 'Excluir a categoria “Marketplace”?')
  }
  {
    // Vazio: "Nenhuma categoria." e o Excel desligado.
    const t = await montar({ estado: { modelos: [] } })
    const h = await t.html()
    assert.match(texto(tabela(h)), /Nenhuma categoria\./)
    assert.equal(contagem(h), '0 categorias · 0 selecionadas')
    assert.match(h, /<button[^>]*disabled[^>]*data-acao="excel"/, 'Excel desligado sem linha')
  }
  {
    // Quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre.
    const t = await montar({ admin: false })
    const h = await t.html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(tabela(h), /cursor-pointer/)
    t.p.abrirCadastro(t.p.visiveis[0])
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/)
    const e = await montar({ estado: { modelos: [], recusar: recusa(403, { code: 'admin_only' }) } })
    assert.match(await e.html(), /role="alert"[^>]*>[\s\S]*Só administrador\./)
  }
  console.log('cadastro-financeiro-modelo-m972: ok')
})().catch((e) => { console.error(e); process.exit(1) })
