// Run from apps/web: node tests/cadastro-venda-equipe.cjs
// M-919, M-946 e M-947 (Prévia 165, 15/12/2026): Cadastros › Venda › Equipe. A página e a janela de
// excluir DE VERDADE num DOM (jsdom), com o topo de Cadastros e a peça da M-550 de verdade; o servidor
// é um dublê no formato de routers/equipes.py. Trava:
//  - o caminho, o middleware `admin` e a aba só de administrador;
//  - Nome | Fornecedor | Comissão | Contas | Usuários: "—", a ordem (Equipe 2 antes de Equipe 10), a
//    dica das Contas, o Layout ▾ e o Excel;
//  - Incluir e Editar: o que vai no POST e no PATCH (só o que mudou), a Comissão inválida e a recusa do
//    servidor na janela;
//  - a lixeira: sem uso; em uso só com o destino ("Passar para"); todas marcadas não sai.
// M-1106 (18/12/2026): a "Empresa pagadora" depois do Parceiro (tabela, Layout, Excel, ajuda) e, na janela,
// embaixo do Parceiro (GET /api/companies, A–Z pelo apelido, com o "—"); o PATCH só a leva se mudar.
// Só dados inventados; nenhuma rede.
const assert = require('node:assert/strict')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/cadastros/venda-equipe', pretendToBeVisual: true, virtualConsole: new VirtualConsole() })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
// O menu do Layout fica sempre aberto (o conteúdo é o que interessa).
const passa = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
const reka = { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) } }
const libs = {}
function requerer(n) {
  if (n === 'vue') return Vue
  if (n === 'lucide-vue-next') return icones
  if (n === 'reka-ui') return reka
  if (n === '~/lib/date') return { isoToday: () => '2026-12-15' }
  if (!n.startsWith('~/')) return require(n)
  if (!libs[n]) new Function('exports', 'require', transpile(ler(`${n.slice(2)}.ts`)))(libs[n] = {}, requerer)
  return libs[n]
}
let mundo
Object.assign(globalThis, {
  definePageMeta: () => {}, useAjuda: (a) => { mundo.ajuda = a }, useIsAdmin: () => Vue.computed(() => mundo.auth.role === 'admin'),
  useApi: () => ({ api: async (url, { method = 'GET', body } = {}) => {
    mundo.chamadas.push([method, url, ...(body === undefined ? [] : [structuredClone(Vue.toRaw(body))])])
    const r = await mundo.servidor(method, url, body)
    return r === undefined ? r : structuredClone(r)
  } }),
})
const PAGINA = 'pages/cadastro-venda-equipe.vue'
const componentes = {}
function componente(arq) {
  if (!componentes[arq]) {
    const { descriptor, errors } = parse(ler(arq), { filename: arq.split('/').pop() })
    assert.deepEqual(errors, [], arq)
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: arq, inlineTemplate: true }).content))(requerer, mod, mod.exports)
    componentes[arq] = mod.exports.default
  }
  return componentes[arq]
}

// ═══════════════════════════════════════════════ o servidor falso (routers/equipes.py)
const recusa = (status, code, mensagem) => Object.assign(new Error(`[API] ${status}`), { data: { detail: { code, mensagem } } })
const FORNECEDORES = [{ id: 'f-z', nome: 'Zeta Inventada', papel: 'fornecedor' }, { id: 'f-a', nome: 'Alfa Inventada', papel: 'fornecedor' }]
// M-1106: as empresas (Cadastros › Empresas), fora de ordem; a tela mostra o apelido.
const EMPRESAS = [{ id: 'c-z', apelido: 'zinco-inventada', razao_social: 'EMPRESA INVENTADA Z' }, { id: 'c-a', apelido: 'alfa-inventada', razao_social: 'EMPRESA INVENTADA A' }]
const EQUIPES = () => [
  { id: 110, numero: 10, nome: 'Equipe 10', fornecedor: null, empresa: null, comissao: null, contas: [], usuarios: [] },
  { id: 102, numero: 2, nome: 'Equipe 2', fornecedor: { id: 'f-a', nome: 'Alfa Inventada' }, empresa: { id: 'c-a', nome: 'alfa-inventada' }, comissao: 0.4, contas: [{ conta: 'loja-b', plataforma: 'Shopee' }], usuarios: ['bia'] },
  { id: 101, numero: 1, nome: 'Equipe 1', fornecedor: null, empresa: null, comissao: 12.5, usuarios: ['zeca', 'Ana'],
    contas: [{ conta: 'loja 10', plataforma: 'ML' }, { conta: 'loja 2', plataforma: 'ML' }, { conta: 'Amora', plataforma: 'Amazon' }] },
  { id: 104, numero: 4, nome: 'Vendas Norte', fornecedor: { id: 'f-x', nome: 'Fora da Lista' }, empresa: { id: 'c-x', nome: 'outra-inventada' }, comissao: 0, contas: [], usuarios: [] },
]
const usoDe = (e) => {
  const partes = [[e.contas.length, 'conta', 'contas'], [e.usuarios.length, 'usuário', 'usuários']].filter(([n]) => n).map(([n, um, varios]) => `${n} ${n === 1 ? um : varios}`)
  return { texto: partes.join(' · ') || 'sem uso', em_uso: partes.length > 0, contas: e.contas.length, usuarios: e.usuarios.length, respostas: 0 }
}
function servidorDe(dados) {
  return (method, url, body) => {
    if (dados.erro?.[`${method} ${url}`]) throw dados.erro[`${method} ${url}`]
    if (url === '/api/equipes/cadastro') return dados.equipes
    if (url === '/api/financeiro/parceiros?ativos=1') return FORNECEDORES
    if (url === '/api/companies') return EMPRESAS
    const fornecedor = () => FORNECEDORES.find((f) => f.id === body.fornecedor_id) ?? null
    const empresa = () => EMPRESAS.filter((c) => c.id === body.company_id).map((c) => ({ id: c.id, nome: c.apelido }))[0] ?? null
    if (method === 'POST' && url === '/api/equipes') {
      if (dados.equipes.some((e) => e.nome.toLowerCase() === body.nome.toLowerCase())) throw recusa(409, 'equipe_repetida', `Já existe a equipe ${body.nome}.`)
      dados.equipes.push({ id: 111, numero: 11, nome: body.nome, fornecedor: fornecedor(), empresa: empresa(), comissao: body.comissao ?? null, contas: [], usuarios: [] })
      return { id: 111, numero: 11, nome: body.nome }
    }
    const m = /^\/api\/equipes\/(\d+)$/.exec(url)
    if (method === 'PATCH' && m) {
      const e = dados.equipes.find((x) => x.id === Number(m[1]))
      if ('nome' in body) e.nome = body.nome
      if ('fornecedor_id' in body) e.fornecedor = fornecedor()
      if ('company_id' in body) e.empresa = empresa()
      if ('comissao' in body) e.comissao = body.comissao
      return { id: e.id, numero: e.numero, nome: e.nome }
    }
    if (method === 'POST' && url === '/api/equipes/excluir-varios') {
      const alvo = body.ids.map((id) => dados.equipes.find((e) => String(e.id) === id))
      if (body.so_conferir) return { detalhes: Object.fromEntries(alvo.map((e) => [e.id, usoDe(e)])), recusados: [] }
      const para = dados.equipes.find((e) => e.id === body.transferir_para)
      dados.equipes = dados.equipes.filter((e) => !alvo.includes(e))
      return { excluidos: alvo.map((e) => e.id), recusados: [], mensagem: para ? `1 conta e 1 usuário foram para ${para.nome}.` : null }
    }
    throw new Error(`o dublê não conhece ${method} ${url}`)
  }
}

// ═══════════════════════════════════════════════ a tela num DOM
// O texto como se lê: um espaço entre os pedaços (o textContent cola o rótulo no valor).
const pedacos = (no) => (no.nodeType === 3 ? [no.textContent] : [...no.childNodes].flatMap(pedacos))
const texto = (no) => (no ? pedacos(no).join(' ').replace(/\s+/g, ' ').trim() : '')
const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
const abertas = []
async function montar({ role = 'admin', erro, equipes = EQUIPES() } = {}) {
  while (abertas.length) abertas.pop()()
  const dados = { equipes, erro }
  mundo = { chamadas: [], auth: Vue.reactive({ role }), dados }
  mundo.servidor = servidorDe(dados)
  const raiz = document.createElement('div')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(componente(PAGINA)) }) })
  const quebras = []
  app.config.warnHandler = (m) => { if (!/<Suspense> is an experimental/.test(m)) quebras.push(m) }
  app.config.errorHandler = (e) => { quebras.push(String(e?.stack || e)) }
  registrarTopo(app, { user: { role: 'admin', status: 'active' }, rota: '/cadastros/venda-equipe' })
  for (const n of ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'EquipeExcluirJanela']) app.component(n, componente(`components/${n}.vue`))
  app.component('Button', { setup: (_, { slots }) => () => Vue.h('button', { type: 'button' }, slots.default?.()) })
  app.mount(raiz)
  abertas.push(() => { app.unmount(); raiz.remove() })
  await esperar()
  const um = (s) => document.querySelector(s)
  const t = {
    dados, quebras, um, todos: (s) => [...document.querySelectorAll(s)],
    chamadas: () => mundo.chamadas.splice(0),
    async clicar(s) { const b = typeof s === 'string' ? um(s) : s; assert.ok(b, `existe ${s}`); b.click(); await esperar() },
    async digitar(s, v) { const i = um(s); assert.ok(i, `existe ${s}`); i.value = v; i.dispatchEvent(new window.Event(i.tagName === 'SELECT' ? 'change' : 'input')); await esperar() },
    linhas: () => t.todos('[data-linha]').map((tr) => [...tr.querySelectorAll('[data-celula]')].map(texto)),
    linha: (nome) => um(`[data-linha="${nome}"]`),
    async marcar(...nomes) { for (const n of nomes) await t.clicar(t.linha(n).querySelector('input[type="checkbox"]')) },
    opcoes: (s) => [...um(s).options].map((o) => texto(o)),
    async filtro(coluna, valor) { await t.clicar(t.todos(`[data-filtro="${coluna}"] input`).find((i) => i.dataset.valor === valor)) },
    valores: (coluna) => t.todos(`[data-filtro="${coluna}"] input`).map((i) => i.dataset.valor),
  }
  return t
}
const ROTA = '/api/equipes'
const LOTE = `${ROTA}/excluir-varios`
const CADASTRO = ['GET', `${ROTA}/cadastro`]
const LER_FORNECEDORES = ['GET', '/api/financeiro/parceiros?ativos=1']
const LER_EMPRESAS = ['GET', '/api/companies']
const JANELA = '[data-janela="cadastro"]'
const EXCLUIR = '[data-janela="selecao-lote"]'
const botaoExcluir = (t) => t.todos(`${EXCLUIR} button`).find((b) => texto(b) === 'Excluir')
const E = (t) => t.linhas().map((l) => l[0])

;(async () => {
  // ─────────────── 1) o endereço e a aba: só administrador
  {
    const fonte = ler(PAGINA)
    assert.ok(fonte.includes("definePageMeta({\n  path: '/cadastros/venda-equipe',\n  middleware: ['admin'],\n})"))
    const venda = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Venda')
    assert.deepEqual(venda.abas.map((a) => [a.label, a.to, !!a.adminOnly]), [['Categoria', '/cadastros/categoria-venda', false], ['Equipe', '/cadastros/venda-equipe', true]])
    const grupo = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).find((g) => g.label === 'Venda')
    assert.equal(grupo({ role: 'admin' }).to, '/cadastros/categoria-venda', 'o grupo segue abrindo em Categoria')
    const pessoa = { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true, edit: true, delete: true } } }
    assert.deepEqual(nav.allowedTabs(venda.abas, pessoa).map((a) => a.label), ['Categoria'], 'quem não é administrador não vê a Equipe')
    assert.doesNotMatch(parse(fonte).descriptor.template.content, /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white|Bling/, 'cores só pelo tema')
    assert.doesNotMatch(fonte + ler('components/EquipeExcluirJanela.vue'), /Londres|Israel|Marrocos/)
  }

  // ─────────────── 2) a tabela
  {
    const t = await montar()
    assert.deepEqual(t.chamadas(), [CADASTRO], 'lê só o cadastro (os fornecedores, só ao abrir a janela)')
    // M-1103: a coluna, o campo e o Excel dizem "Parceiro"; a lista, os parceiros ATIVOS (?ativos=1).
    // M-1106: "Empresa pagadora" depois do Parceiro.
    assert.deepEqual(t.todos('thead th').map(texto), ['', 'Nome', 'Parceiro', 'Empresa pagadora', 'Comissão', 'Contas', 'Usuários'])
    assert.deepEqual(t.linhas(), [
      ['Equipe 1', '—', '—', '12,50%', '3', 'Ana, zeca'],
      ['Equipe 2', 'Alfa Inventada', 'alfa-inventada', '0,40%', '1', 'bia'],
      ['Equipe 10', '—', '—', '—', '—', '—'],
      ['Vendas Norte', 'Fora da Lista', 'outra-inventada', '0,00%', '—', '—'],
    ], 'A–Z com o número pelo valor; o 0% não é vazio')
    const contas = t.linha('Equipe 1').querySelector('[data-celula="contas"] span')
    assert.equal(contas.title, 'Amora (Amazon) · loja 2 (ML) · loja 10 (ML)')
    assert.match(contas.className, /underline decoration-dotted/)
    assert.equal(t.linha('Equipe 10').querySelector('[data-celula="contas"] span'), null, 'sem conta, sem dica')
    assert.match(t.linha('Equipe 1').querySelector('[data-celula="nome"]').className, /text-left/)
    assert.equal(texto(t.um('[data-contador]')), '4 equipes · 0 selecionadas')
    const abas = t.todos('nav').map((n) => [...n.querySelectorAll('a')].map((a) => (/aba-ativa/.test(a.className) ? '*' : '') + texto(a)))
    assert.equal(abas.length, 3)
    assert.ok(abas[1].includes('*Venda'))
    assert.deepEqual(abas[2], ['Categoria', '*Equipe'])
    assert.equal(mundo.ajuda.titulo, 'Cadastros')
    // A ajuda: a Empresa pagadora logo depois do Parceiro.
    const termos = mundo.ajuda.conteudo[0].itens.map((i) => i.termo)
    assert.deepEqual(termos.slice(0, 3), ['Nome', 'Parceiro', 'Empresa pagadora'])
    assert.match(mundo.ajuda.conteudo[0].itens[2].texto, /Cadastros › Empresas\)\. Opcional\./)
    assert.deepEqual(t.quebras, [])
  }

  // ─────────────── 3) Layout ▾: um filtro por coluna, pelo texto da célula
  {
    const t = await montar()
    assert.deepEqual(t.todos('[data-filtro]').map((f) => f.dataset.filtro), ['nome', 'fornecedor', 'empresa', 'comissao', 'contas', 'usuarios'])
    assert.equal(texto(t.um('[data-filtro="empresa"] div')), 'Empresa pagadora')
    assert.deepEqual(t.valores('empresa'), ['alfa-inventada', 'outra-inventada', '—'])
    assert.deepEqual(t.valores('nome'), ['Equipe 1', 'Equipe 2', 'Equipe 10', 'Vendas Norte'])
    assert.deepEqual(t.valores('fornecedor'), ['Alfa Inventada', 'Fora da Lista', '—'])
    assert.deepEqual(t.valores('comissao'), ['0,00%', '0,40%', '12,50%', '—'], 'na ordem do número, "—" no fim')
    assert.deepEqual(t.valores('contas'), ['1', '3', '—'])
    assert.deepEqual(t.valores('usuarios'), ['Ana, zeca', 'bia', '—'])
    const cheio = () => /bg-primary/.test(t.um('[data-acao="layout"]').className)
    assert.equal(cheio(), false)
    await t.marcar('Equipe 2')
    assert.equal(texto(t.um('[data-contador]')).replace(/ ×$/, ''), '4 equipes · 1 selecionada')
    await t.filtro('contas', '—')
    assert.deepEqual(E(t), ['Equipe 1', 'Equipe 2'])
    assert.equal(cheio(), true)
    assert.equal(texto(t.um('[data-contador]')), '2 equipes · 0 selecionadas', 'mexer no filtro limpa a seleção')
    await t.filtro('comissao', '0,40%')
    assert.deepEqual(E(t), ['Equipe 1'])
    await t.clicar('[data-acao="contas-marcar-todas"]')
    assert.deepEqual(E(t), ['Equipe 1', 'Equipe 10', 'Vendas Norte'])
    await t.clicar('[data-acao="nome-limpar"]')
    assert.equal(texto(t.um('[data-vazio]')), 'Nenhuma equipe com esses filtros.')
    await t.clicar('[data-acao="nome-marcar-todas"]')
    await t.clicar('[data-acao="comissao-marcar-todas"]')
    assert.equal(E(t).length, 4)
    assert.deepEqual(t.chamadas(), [CADASTRO], 'o Layout não vai ao servidor')
  }

  // ─────────────── 4) Excel: todas as linhas, com ou sem filtro; Atualizar
  {
    const t = await montar()
    const baixados = []
    globalThis.URL.createObjectURL = (b) => { baixados.push(b); return 'blob:0' }
    globalThis.URL.revokeObjectURL = () => {}
    const clique = window.HTMLAnchorElement.prototype.click
    let arquivo
    window.HTMLAnchorElement.prototype.click = function () { arquivo = this.download }
    await t.filtro('nome', 'Equipe 1')
    await t.clicar('[data-acao="excel"]')
    window.HTMLAnchorElement.prototype.click = clique
    assert.equal(arquivo, 'cadastros-venda-equipe-2026-12-15.csv')
    const bytes = Buffer.from(await baixados[0].arrayBuffer())
    assert.deepEqual([...bytes.subarray(0, 3)], [0xef, 0xbb, 0xbf], 'o BOM')
    assert.deepEqual(bytes.subarray(3).toString('utf8').split('\n'), [
      '"Nome","Parceiro","Empresa pagadora","Comissão (%)","Contas","Usuários"',
      '"Equipe 1","—","—","12,50","Amora (Amazon) · loja 2 (ML) · loja 10 (ML)","Ana, zeca"',
      '"Equipe 2","Alfa Inventada","alfa-inventada","0,40","loja-b (Shopee)","bia"',
      '"Equipe 10","—","—","","—","—"',
      '"Vendas Norte","Fora da Lista","outra-inventada","0,00","—","—"',
    ])
    await t.marcar('Equipe 2')
    t.chamadas()
    t.dados.equipes.push({ ...EQUIPES()[0], id: 103, numero: 3, nome: 'equipe 3' })
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.chamadas(), [CADASTRO])
    assert.deepEqual(E(t), ['Equipe 2', 'equipe 3', 'Equipe 10', 'Vendas Norte'], 'o filtro fica; a nova entra marcada, no lugar dela')
    assert.equal(texto(t.um('[data-contador]')), '4 equipes · 0 selecionadas')
  }

  // ─────────────── 5) + Incluir
  {
    const t = await montar()
    t.chamadas()
    await t.clicar('[data-acao="incluir"]')
    assert.deepEqual(t.chamadas(), [LER_FORNECEDORES, LER_EMPRESAS], 'as listas dos fornecedores e das empresas a cada abertura')
    assert.match(texto(t.um(JANELA)), /^Incluir equipe Nome \* Parceiro — Alfa Inventada Zeta Inventada Da lista de Cadastros › Financeiro › Parceiro\. Opcional\. Empresa pagadora — alfa-inventada zinco-inventada A empresa que paga a comissão da equipe\. Opcional\. Comissão % Porcentagem, de 0 a 100, com até 2 casas\. Opcional\. Cancelar Salvar$/)
    assert.deepEqual(t.opcoes('[data-campo="cadastro-fornecedor"]'), ['—', 'Alfa Inventada', 'Zeta Inventada'])
    // M-1106: a Empresa pagadora embaixo do Parceiro, A–Z pelo apelido, com o "—".
    assert.deepEqual(t.opcoes('[data-campo="cadastro-empresa"]'), ['—', 'alfa-inventada', 'zinco-inventada'])
    assert.equal(t.um('[data-campo="cadastro-empresa"]').value, '')
    const campos = t.todos(`${JANELA} [data-campo]`).map((c) => c.dataset.campo)
    assert.equal(campos.indexOf('cadastro-empresa'), campos.indexOf('cadastro-fornecedor') + 1, 'logo abaixo do Parceiro')
    assert.equal(t.um('[data-campo="cadastro-nome"]').maxLength, 120)
    assert.equal(t.um('[data-campo="cadastro-comissao"]').getAttribute('inputmode'), 'decimal')
    assert.equal(t.um('[data-so-leitura]'), null, 'sem Contas nem Usuários no Incluir')
    const salvar = '[data-acao="salvar-cadastro"]'
    await t.clicar(salvar)
    assert.equal(texto(t.um('[data-aviso="erro"]')), 'Digite o nome da equipe.')
    await t.digitar('[data-campo="cadastro-nome"]', ' Equipe 11 ')
    for (const ruim of ['100,01', '0,401', '-1', 'abc', '1e3', '1.000,00', '101']) {
      await t.digitar('[data-campo="cadastro-comissao"]', ruim)
      await t.clicar(salvar)
      assert.equal(texto(t.um('[data-aviso="erro"]')), 'Comissão inválida: use de 0 a 100, com até 2 casas.', ruim)
    }
    assert.deepEqual(t.chamadas(), [], 'nada inválido vai ao servidor')
    await t.digitar('[data-campo="cadastro-comissao"]', ' ')
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['POST', ROTA, { nome: 'Equipe 11' }], CADASTRO], 'só o preenchido')
    assert.equal(t.um(JANELA), null)
    assert.deepEqual(E(t), ['Equipe 1', 'Equipe 2', 'Equipe 10', 'Equipe 11', 'Vendas Norte'])

    // Com tudo, e o Enter no campo; o 0 também vai.
    t.dados.equipes = t.dados.equipes.filter((e) => e.id !== 111)
    await t.clicar('[data-acao="incluir"]')
    assert.equal(t.um('[data-campo="cadastro-nome"]').value, '', 'a janela abre limpa')
    await t.digitar('[data-campo="cadastro-nome"]', 'Sul')
    await t.digitar('[data-campo="cadastro-fornecedor"]', 'f-z')
    await t.digitar('[data-campo="cadastro-empresa"]', 'c-z')
    await t.digitar('[data-campo="cadastro-comissao"]', '0')
    t.chamadas()
    const campo = t.um('[data-campo="cadastro-comissao"]')
    const enter = () => campo.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    enter(); enter()
    await esperar()
    assert.deepEqual(t.chamadas(), [['POST', ROTA, { nome: 'Sul', fornecedor_id: 'f-z', company_id: 'c-z', comissao: 0 }], CADASTRO], 'Enter duas vezes manda uma')
    assert.deepEqual(t.linhas().find((l) => l[0] === 'Sul').slice(1, 3), ['Zeta Inventada', 'zinco-inventada'])

    // A recusa do servidor: na janela, que continua aberta com o que foi digitado.
    await t.clicar('[data-acao="incluir"]')
    await t.digitar('[data-campo="cadastro-nome"]', 'equipe 2')
    await t.clicar(salvar)
    assert.equal(texto(t.um('[data-aviso="erro"]')), 'Já existe a equipe equipe 2.')
    assert.equal(t.um('[data-campo="cadastro-nome"]').value, 'equipe 2')
    assert.deepEqual(t.quebras, [])
  }

  // ─────────────── 6) editar (o clique na linha ou o Enter): só o que mudou
  {
    const t = await montar()
    t.chamadas()
    const salvar = '[data-acao="salvar-cadastro"]'
    const abrir = (nome) => t.clicar(t.linha(nome))
    await abrir('Equipe 1')
    assert.match(texto(t.um(JANELA)), /^Editar equipe/)
    assert.equal(t.um('[data-campo="cadastro-comissao"]').value, '12,50')
    assert.equal(texto(t.um('[data-so-leitura]')), 'Contas: Amora (Amazon) · loja 2 (ML) · loja 10 (ML) Usuários: Ana, zeca A equipe da conta se troca em Cadastros › Contas; a da pessoa, na janela do usuário.')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [CADASTRO], 'sem mudar nada, nenhum PATCH')
    await abrir('Equipe 1')
    await t.digitar('[data-campo="cadastro-nome"]', 'Equipe Um')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/101`, { nome: 'Equipe Um' }], CADASTRO])
    // A mesma comissão escrita de outro jeito não é mudança; o fornecedor escolhido vai sozinho.
    await abrir('Equipe Um')
    await t.digitar('[data-campo="cadastro-comissao"]', '12.5')
    await t.digitar('[data-campo="cadastro-fornecedor"]', 'f-z')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/101`, { fornecedor_id: 'f-z' }], CADASTRO])
    // Tirar os dois: null.
    await abrir('Equipe 2')
    assert.equal(t.um('[data-campo="cadastro-empresa"]').value, 'c-a', 'a Empresa pagadora da linha')
    await t.digitar('[data-campo="cadastro-fornecedor"]', '')
    await t.digitar('[data-campo="cadastro-comissao"]', '')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/102`, { fornecedor_id: null, comissao: null }], CADASTRO], 'a empresa, sem mudar, não vai')
    assert.deepEqual(t.linhas().find((l) => l[0] === 'Equipe 2').slice(1, 5), ['—', 'alfa-inventada', '—', '1'])
    // M-1106: só a Empresa pagadora (trocar e tirar).
    await abrir('Equipe 2')
    await t.digitar('[data-campo="cadastro-empresa"]', 'c-z')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/102`, { company_id: 'c-z' }], CADASTRO])
    await abrir('Equipe 2')
    await t.digitar('[data-campo="cadastro-empresa"]', '')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/102`, { company_id: null }], CADASTRO])
    assert.equal(t.linhas().find((l) => l[0] === 'Equipe 2')[2], '—')
    // O 0,00 é um valor: tirar manda null; vazio → 1 manda o número.
    await abrir('Vendas Norte')
    assert.equal(t.um('[data-campo="cadastro-comissao"]').value, '0,00')
    assert.deepEqual(t.opcoes('[data-campo="cadastro-fornecedor"]'), ['—', 'Alfa Inventada', 'Fora da Lista', 'Zeta Inventada'], 'o da linha aparece mesmo fora da lista (M-1103: o inativo)')
    assert.equal(t.um('[data-campo="cadastro-fornecedor"]').value, 'f-x')
    assert.deepEqual(t.opcoes('[data-campo="cadastro-empresa"]'), ['—', 'alfa-inventada', 'outra-inventada', 'zinco-inventada'], 'a empresa da linha aparece mesmo fora da lista')
    assert.equal(t.um('[data-campo="cadastro-empresa"]').value, 'c-x')
    await t.digitar('[data-campo="cadastro-comissao"]', '1')
    t.chamadas()
    await t.clicar(salvar)
    assert.deepEqual(t.chamadas(), [['PATCH', `${ROTA}/104`, { comissao: 1 }], CADASTRO])
    // O Enter com a linha em foco abre; a caixinha não abre.
    t.linha('Equipe 10').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
    assert.equal(t.um('[data-campo="cadastro-nome"]').value, 'Equipe 10')
    await t.clicar(t.todos(`${JANELA} button`).find((b) => texto(b) === 'Cancelar'))
    await t.marcar('Equipe 10')
    await t.clicar(t.linha('Equipe 10').querySelector('[data-coluna="selecao"]'))
    assert.equal(t.um(JANELA), null, 'nem a caixinha nem a célula dela abrem')
    assert.deepEqual(t.quebras, [])

    // Os fornecedores não vieram: a janela diz, e o Nome ainda se troca, sem mexer no fornecedor.
    const f = await montar({ erro: { 'GET /api/financeiro/parceiros?ativos=1': recusa(500, 'x', 'Fora do ar.') } })
    await f.clicar(f.linha('Equipe 2'))
    assert.equal(texto(f.um('[data-aviso="fornecedores-erro"]')), 'Não foi possível ler os parceiros: Fora do ar.')
    assert.equal(f.um('[data-campo="cadastro-fornecedor"]').value, 'f-a')
    await f.digitar('[data-campo="cadastro-nome"]', 'Dois')
    f.chamadas()
    await f.clicar(salvar)
    assert.deepEqual(f.chamadas()[0], ['PATCH', `${ROTA}/102`, { nome: 'Dois' }])

    // M-1106: as empresas não vieram: a janela diz, e a da linha continua no campo (nada muda nela).
    const g = await montar({ erro: { 'GET /api/companies': recusa(500, 'x', 'Fora do ar.') } })
    await g.clicar(g.linha('Equipe 2'))
    assert.equal(texto(g.um('[data-aviso="empresas-erro"]')), 'Não foi possível ler as empresas: Fora do ar.')
    assert.deepEqual(g.opcoes('[data-campo="cadastro-empresa"]'), ['—', 'alfa-inventada'])
    await g.digitar('[data-campo="cadastro-nome"]', 'Dois')
    g.chamadas()
    await g.clicar(salvar)
    assert.deepEqual(g.chamadas()[0], ['PATCH', `${ROTA}/102`, { nome: 'Dois' }])
    // O vazio da tabela ocupa as 7 colunas.
    const v = await montar({ equipes: [] })
    assert.equal(v.um('[data-vazio]').getAttribute('colspan'), '7')
  }

  // ─────────────── 7) a lixeira: sem uso
  {
    const t = await montar()
    await t.marcar('Equipe 10')
    t.chamadas()
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.chamadas(), [['POST', LOTE, { transferir_para: null, ids: ['110'], so_conferir: true }]], 'pergunta antes')
    assert.match(texto(t.um(EXCLUIR)), /Excluir 1 equipe\b(?!s).*Equipe 10.*sem uso/)
    assert.equal(t.um('[data-janela-equipe]'), null, 'sem uso, sem destino')
    assert.equal(botaoExcluir(t).disabled, false)
    await t.clicar(botaoExcluir(t))
    const [excluir, reler] = t.chamadas()
    assert.deepEqual([excluir[1], excluir[2].transferir_para, excluir[2].ids, reler], [LOTE, null, ['110'], CADASTRO])
    assert.deepEqual(E(t), ['Equipe 1', 'Equipe 2', 'Vendas Norte'])
    assert.match(texto(t.um('[data-aviso="resultado-selecao"]')), /^1 excluída\./)
  }

  // ─────────────── 8) em uso: só com o destino, entre as não marcadas
  {
    const t = await montar()
    // A escondida pelo Layout continua podendo receber.
    await t.filtro('nome', 'Vendas Norte')
    await t.marcar('Equipe 2', 'Equipe 10')
    t.chamadas()
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.match(texto(t.um(EXCLUIR)), /Excluir 2 equipes.*Equipe 2.*1 conta · 1 usuário.*Equipe 10.*sem uso/)
    const campo = '[data-campo="passar-para"]'
    assert.deepEqual(t.opcoes(campo), ['—', 'Equipe 1', 'Vendas Norte'], 'sem as marcadas e sem "Sem equipe"')
    assert.equal(t.um(campo).value, '')
    assert.match(texto(t.um('[data-janela-equipe]')), /^Passar para.*As contas, as pessoas e as respostas prontas da equipe excluída passam para a equipe escolhida\. No Atendimento também\.$/)
    assert.equal(botaoExcluir(t).disabled, true, 'sem destino, desligado')
    await t.digitar(campo, '104')
    assert.equal(botaoExcluir(t).disabled, false)
    // Fechar e abrir de novo: o destino zera.
    await t.clicar(t.todos(`${EXCLUIR} button`).find((b) => texto(b) === 'Cancelar'))
    t.chamadas()
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(t.chamadas()[0][2].transferir_para, null)
    assert.equal(t.um(campo).value, '')
    assert.equal(botaoExcluir(t).disabled, true)
    await t.digitar(campo, '104')
    await t.clicar(botaoExcluir(t))
    const [excluir] = t.chamadas()
    assert.deepEqual([excluir[2].transferir_para, excluir[2].ids.sort(), excluir[2].vistos], [104, ['102', '110'], { 102: '1 conta · 1 usuário', 110: 'sem uso' }])
    assert.match(texto(t.um('[data-aviso="resultado-selecao"]')), /^2 excluídas\. 1 conta e 1 usuário foram para Vendas Norte\./)
    assert.deepEqual(t.quebras, [])
  }

  // ─────────────── 9) todas marcadas, com alguma em uso: não sai
  {
    const t = await montar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.um('[data-janela-equipe]')), 'Não há outra equipe para receber as contas. Deixe pelo menos uma equipe sem marcar.')
    assert.equal(t.um('[data-campo="passar-para"]'), null)
    assert.equal(botaoExcluir(t).disabled, true)
  }

  // ─────────────── 10) quem deixa de ser administrador com a tela aberta; a leitura que falha
  {
    const t = await montar()
    mundo.auth.role = 'user'
    await esperar()
    for (const acao of ['incluir', 'excluir-selecionados']) {
      const b = t.um(`[data-acao="${acao}"]`)
      assert.deepEqual([b.disabled, b.title], [true, 'Só administrador'], acao)
    }
    await t.clicar(t.linha('Equipe 1'))
    assert.equal(t.um(JANELA), null, 'a linha não abre')
    assert.equal(t.linha('Equipe 1').getAttribute('tabindex'), null)

    const f = await montar({ erro: { [`GET ${ROTA}/cadastro`]: recusa(403, 'admin_only') } })
    assert.equal(texto(f.um('[role="alert"]')), 'Só administrador.')
    assert.deepEqual(E(f), [])
    f.dados.erro = null
    await f.clicar('[data-acao="atualizar"]')
    assert.equal(E(f).length, 4)
    assert.equal(f.um('[role="alert"]'), null)
    const vazio = await montar({ equipes: [] })
    assert.equal(texto(vazio.um('[data-vazio]')), 'Nenhuma equipe.')
    assert.equal(vazio.um('[data-acao="excel"]').disabled, true)
  }
  console.log('cadastro-venda-equipe: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
