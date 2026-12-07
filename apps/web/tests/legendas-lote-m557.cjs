// Run from apps/web: node tests/legendas-lote-m557.cjs
// M-557 (Harry 06/12/2026, pedido do dono, regra 18): Cadastros › Legendas inclui e exclui "como no
// Estoque", com a peça comum da M-550 (composables/useSelecaoLote.ts e os SelecaoLote*.vue). A tela
// de VERDADE (pages/legendas.vue) é compilada e montada num DOM do jsdom, com o CadastrosTopo e as
// peças de verdade e um DUBLÊ do servidor (nenhuma rede, nenhuma legenda real: a "12paxion" de
// mentira começa vazia e tudo o que o teste cria começa com "TESTE" e é apagado por ele). Os TESTES
// do pedido:
//  (a) "12paxion | Atualizar | + Incluir ▾"; lixeira desligada, "0 variações · 0 selecionadas"; sem
//      lápis/lixeira; a frase de hoje; Selecionar todos desligado;
//  (b) o menu com 2 opções; cada uma abre a janela de criar de hoje;
//  (c) padrão "TESTE": sem caixinha nem conta; "TESTE 1/2/3": "3 variações · 0 selecionadas";
//  (d) marcar 1: "1 selecionada", lixeira ligada; o × limpa;
//  (e) clicar na variação edita e grava; a caixinha não abre;
//  (f) Selecionar todos: "3 selecionadas"; trocar de marca e voltar: "0 selecionadas";
//  (g) marcar 2 e excluir: Excluir já ligado; a lista "TESTE 1" e "TESTE 2"; "2 excluídas"; fica
//      "1 variação · 0 selecionadas";
//  (h) a rota (o dublê faz o que o servidor faz; o servidor de verdade: test_marketing_legendas_lote
//      _m557.py): a variação de outra marca e o padrão voltam recusados, com o motivo, e seguem
//      marcados;
//  (i) limpeza: "TESTE 3" pela lixeira e o padrão TESTE pela edição; volta a frase de hoje; nada
//      "TESTE" sobra;
//  (j) sem a permissão de hoje (marketing_criativos: edit): + Incluir, caixinhas e lixeira
//      desligados com a dica de hoje; clicar abre só para ler;
//  (k) marca com legendas (2.432 variações e 22 padrões de mentira): caixinhas e contador;
//      Selecionar todos só para ver o número e "×" logo depois; acima de 1.000, a janela avisa e
//      não liga.
// E a exclusão de vários da peça: a rota que recusa tudo (403) deixa todos marcados.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const nome of ['window', 'document', 'Document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// O Popover do reka-ui, no mínimo: o gatilho abre e fecha; o conteúdo só existe aberto.
const POP = Symbol('popover')
const reka = {
  PopoverRoot: {
    props: ['open'],
    emits: ['update:open'],
    setup(p, { slots, emit }) {
      Vue.provide(POP, { aberto: () => !!p.open, mudar: (v) => emit('update:open', v) })
      return () => slots.default?.()
    },
  },
  PopoverTrigger: {
    props: ['asChild'],
    setup(_, { slots }) {
      const c = Vue.inject(POP)
      return () => (slots.default?.() ?? []).map((n) => Vue.cloneVNode(n, { onClick: () => c.mudar(!c.aberto()) }, true))
    },
  },
  PopoverPortal: { setup: (_, { slots }) => () => slots.default?.() },
  PopoverContent: {
    inheritAttrs: false,
    setup(_, { slots, attrs }) {
      const c = Vue.inject(POP)
      return () => (c.aberto() ? Vue.h('div', { ...attrs, side: undefined, align: undefined }, slots.default?.()) : null)
    },
  },
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
// As globais do Nuxt que a tela usa (auto-import), trocadas a cada montagem.
const G = {}
const NOMES_GLOBAIS = ['definePageMeta', 'useApi', 'useToasts', 'useCan']
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...NOMES_GLOBAIS, transpile(s.content))(
    requerer, mod, mod.exports, ...NOMES_GLOBAIS.map((n) => (...a) => G[n](...a)),
  )
  return { comp: mod.exports.default, fonte, descriptor }
}
const PECAS = {
  CadastrosTopo: componente('../components/CadastrosTopo.vue').comp,
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
  RouteTabs: { setup: () => () => Vue.h('nav', { 'data-stub': 'RouteTabs' }) },
  NuxtLink: { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) },
  EmptyState: {
    props: ['icon', 'title', 'description'],
    setup: (p, { slots }) => () => Vue.h('div', { 'data-vazio': '' }, [Vue.h('h3', p.title), Vue.h('p', p.description), slots.default?.()]),
  },
  // Os do shadcn, no mínimo: botão e campo (v-model).
  Button: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { type: 'button', ...attrs }, slots.default?.()) },
  Input: {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { emit, attrs }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }),
  },
}
const { comp: Tela, fonte, descriptor } = componente('../pages/legendas.vue')
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // Nenhum texto novo cita o sistema de hoje.
  const novos = fonte.split('\n').filter((l) => /M-557|Incluir|selecao|excluir-varios|AVISO_EXCLUIR|NOME_MAX/.test(l)).join('\n')
  assert.doesNotMatch(novos, /bling/i)
  // A peça comum (não outra): o composable, a rota de lote nova (não a do M-551) e os três componentes.
  assert.match(script, /import \{ numeroLote, rotaDeLote, useSelecaoLote \} from '~\/composables\/useSelecaoLote'/)
  assert.match(script, /url: '\/api\/marketing\/legendas\/excluir-varios'/)
  assert.doesNotMatch(fonte, /produto-cadastros\/excluir-varios/)
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selecao" \/>/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selecao" \/>/)
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selecao" :item="m" class="mt-0\.5 shrink-0" \/>/)
  assert.equal((tpl.match(/<SelecaoLoteCaixa\b/g) || []).length, 1, 'só as variações têm caixinha (o padrão não)')
  // Feminino, sem detalhe por item, sem extras, sem guardar a seleção; a marca limpa; as
  // permissões de hoje (sem "Só administrador").
  const ini = script.indexOf('const selecao = useSelecaoLote')
  const bloco = script.slice(ini, script.indexOf('\n})\n', ini))
  assert.match(bloco, /singular: 'variação',\s*plural: 'variações',\s*genero: 'a',\s*limparAo: \[marcaSel\],/)
  assert.match(bloco, /pode: canEdit,\s*dica: LEGENDA_ERROS\.forbidden,/)
  assert.doesNotMatch(bloco, /detalhe|guardarEntrePaginas|extras|podeConfirmar|Só administrador/)
  assert.match(script, /const canEdit = useCan\('marketing_criativos', 'edit'\)/, 'a permissão de hoje')
}

// ═══════════════════════════════════════════════ o dublê do servidor
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, status, data: { detail } })
const LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const SUMIU = 'Essa variação não existe mais.'
const OUTRA_MARCA = 'É de outra marca.'
const PADRAO = 'O padrão não sai por aqui: abra o padrão da marca para excluir.'
const MARCAS = [
  { id: 'm-12p', nome: '12paxion', slug: '12paxion', ativo: true, sac_fone: null, sac_email: null },
  { id: 'm-cha', nome: 'charlots', slug: 'charlots', ativo: true, sac_fone: '11999990000', sac_email: 'sac@charlots.test' },
  { id: 'm-ura', nome: 'uranyx', slug: 'uranyx', ativo: true, sac_fone: null, sac_email: null },
]
const PRODUTOS = [{ id: 'p-teste', sku: 'teste-01', name: 'TESTE Produto' }, { id: 'p-mala', sku: 'b027', name: 'Mala de mentira' }]
const nomeMarca = (id) => MARCAS.find((m) => m.id === id)?.nome ?? ''
const curto = (t) => { const s = t.replace(/\s+/g, ' ').trim(); return s.length > 60 ? `${s.slice(0, 60)}…` : s }

function dubleServidor({ podeEditar = true, charlots = { padrao: 22, variacoes: 2432 }, recusarLote = null } = {}) {
  let seq = 0
  let relogio = 0
  const nova = (marca_id, product_id, texto, ativo = true) => {
    const p = PRODUTOS.find((x) => x.id === product_id)
    return {
      id: `00000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`, marca_id, marca_nome: nomeMarca(marca_id),
      product_id: product_id || null, product_nome: p?.name ?? (product_id ? 'Produto de mentira' : null), product_sku: p?.sku ?? null,
      texto, ativo, created_at: new Date(Date.UTC(2026, 0, 1) + ++relogio * 1000).toISOString(), updated_at: '2026-12-01',
    }
  }
  const banco = []
  for (let i = 0; i < charlots.padrao; i++) banco.push(nova('m-cha', null, `Padrão de mentira ${i + 1} da {{ marca }}`))
  for (let i = 0; i < charlots.variacoes; i++) banco.push(nova('m-cha', `p-${i % 300}`, `Variação de mentira ${i + 1}: {{ produto }}`))
  banco.push(nova('m-ura', 'p-mala', 'Variação de mentira da uranyx'))
  const calls = []
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined })
    if (method === 'GET' && url === '/api/marcas?ativo=true') return structuredClone(MARCAS)
    if (method === 'GET' && url.startsWith('/api/products?')) return { items: structuredClone(PRODUTOS), total: PRODUTOS.length }
    if (method === 'GET' && url.startsWith('/api/marketing/legendas?marca_id=')) {
      const id = decodeURIComponent(url.split('marca_id=')[1])
      // A ordem do servidor: o padrão primeiro, depois as de produto, pela criação.
      return banco.filter((x) => x.marca_id === id)
        .sort((a, b) => (a.product_id === null) === (b.product_id === null) ? a.created_at.localeCompare(b.created_at) : (a.product_id === null ? -1 : 1))
        .map((x) => structuredClone(x))
    }
    if (method === 'POST' && url === '/api/marketing/legendas/preview') {
      const texto = String(opts.body.texto).replace(/\{\{\s*marca\s*\}\}/g, nomeMarca(opts.body.marca_id))
      return { texto, tamanho: texto.length }
    }
    if (method === 'POST' && url === '/api/marketing/legendas') {
      if (!podeEditar) throw erro(403, { code: 'forbidden' })
      const x = nova(opts.body.marca_id, opts.body.product_id, opts.body.texto, opts.body.ativo)
      banco.push(x)
      return structuredClone(x)
    }
    if (method === 'POST' && url === '/api/marketing/legendas/excluir-varios') {
      if (recusarLote) throw recusarLote
      if (!podeEditar) throw erro(403, { code: 'forbidden', resource: 'marketing_criativos', action: 'edit' })
      assert.equal(opts.body.so_conferir, undefined, 'a tela não pede o "só conferir"')
      assert.deepEqual(opts.body.confirmados, [], 'nada vai como confirmado (sem detalhe por item)')
      const ids = [...new Set(opts.body.ids.map(String))]
      if (ids.length > 1000) return { excluidos: [], recusados: ids.map((id) => ({ id, nome: id, motivo: LIMITE })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of ids) {
        const x = banco.find((y) => y.id === id)
        if (!x) recusados.push({ id, nome: id, motivo: SUMIU })
        else if (x.marca_id !== opts.body.marca_id) recusados.push({ id, nome: curto(x.texto), motivo: OUTRA_MARCA })
        else if (!x.product_id) recusados.push({ id, nome: curto(x.texto), motivo: PADRAO })
        else {
          banco.splice(banco.indexOf(x), 1)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const m = /^\/api\/marketing\/legendas\/([^/?]+)$/.exec(url)
    if (m && (method === 'PATCH' || method === 'DELETE')) {
      if (!podeEditar) throw erro(403, { code: 'forbidden' })
      const x = banco.find((y) => y.id === m[1])
      if (!x) throw erro(404, { code: 'legenda_modelo_not_found' })
      if (method === 'DELETE') {
        banco.splice(banco.indexOf(x), 1)
        return { status: 'deleted' }
      }
      Object.assign(x, opts.body)
      return structuredClone(x)
    }
    throw new Error(`chamada inesperada: ${method} ${url}`)
  }
  return { api, calls, banco }
}

// ═══════════════════════════════════════════════ a montagem
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

function montar({ servidor = dubleServidor(), podeEditar = true, confirmar = true } = {}) {
  const avisos = []
  const confirmacoes = []
  window.confirm = (msg) => { confirmacoes.push(msg); return confirmar }
  G.definePageMeta = () => {}
  G.useApi = () => ({ api: servidor.api })
  G.useToasts = () => Object.fromEntries(['success', 'error', 'warning', 'info'].map((k) => [k, (...a) => avisos.push([k, ...a])]))
  G.useCan = (recurso, acao) => Vue.computed(() => recurso === 'marketing_criativos' && (acao === 'view' || podeEditar))

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Tela)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.mount(el)

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor, evento = 'input') => {
    no.value = valor
    no.dispatchEvent(new window.Event(evento, { bubbles: true }))
    await esperar()
  }
  const barra = () => $('[data-cadastros-barra]')
  const marca = () => $('select[data-campo="marca"]')
  const trocarMarca = (nome) => digitar(marca(), MARCAS.find((m) => m.nome === nome).id, 'change')
  const item = (t) => $$('li[data-legenda]').find((li) => texto(li.querySelector('[data-abrir-legenda] p')) === t)
  const caixa = (t) => item(t)?.querySelector('input[data-selecionar]') ?? null
  const variacoes = () => $$('li[data-legenda]:not([data-padrao]) [data-abrir-legenda] p:first-child').map(texto)
  const padroes = () => $$('li[data-padrao] [data-abrir-legenda] p:first-child').map(texto)
  const marcadas = () => $$('li[data-legenda]').filter((li) => li.querySelector('input[data-selecionar]')?.checked).map((li) => texto(li.querySelector('[data-abrir-legenda] p')))
  const contador = () => texto($('[data-contador]')).replace(/\s*×$/, '')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const todos = () => $('[data-acao="selecionar-todos"]')
  const incluirBtn = () => $('[data-acao="incluir"]')
  const menu = () => document.querySelector('[data-menu-incluir]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const nomesNaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') || [])].map(texto)
  const excluir = () => naJanela('[data-acao="confirmar-selecao"]')
  const resultado = () => $('[data-aviso="resultado-selecao"]')
  const recusadas = () => [...(resultado()?.querySelectorAll('[data-lista-recusados] li') ?? [])].map(texto)
  const modal = () => $('section[role="dialog"]')
  const tituloModal = () => texto($('#legenda-title'))
  const botaoModal = (t) => [...(modal()?.querySelectorAll('button') ?? [])].find((b) => texto(b) === t) ?? null
  const posts = () => servidor.calls.filter((c) => c.url === '/api/marketing/legendas/excluir-varios')
  // Cria pela "+ Incluir ▾" (a opção dada) uma legenda com o texto e, se houver, o produto.
  async function criar(opcao, t, produto = null) {
    await clicar(incluirBtn())
    assert.ok(menu(), 'o menu abriu')
    await clicar(menu().querySelector(`[data-acao="${opcao}"]`))
    assert.equal(menu(), null, 'o menu fecha')
    assert.ok(modal(), 'abriu a janela de criar')
    if (produto) await digitar($('#legenda-produto'), produto, 'change')
    await digitar($('#legenda-texto'), t)
    await clicar(botaoModal('Salvar variação'))
    assert.equal(modal(), null, 'gravou e fechou')
  }
  return {
    el, $, $$, clicar, digitar, barra, marca, trocarMarca, item, caixa, variacoes, padroes, marcadas, contador, lixeira, todos,
    incluirBtn, menu, janela, naJanela, nomesNaJanela, excluir, resultado, recusadas, modal, tituloModal, botaoModal, posts, criar,
    servidor, avisos, confirmacoes,
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

;(async () => {
  // ─────────────── (a)–(i) a 12paxion de mentira, vazia
  {
    const t = montar()
    await esperar()
    // (a) "12paxion | Atualizar | + Incluir ▾" à esquerda; à direita a peça.
    const ordem = ['select[data-campo="marca"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...t.barra().querySelectorAll('*')].indexOf(t.barra().querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `marca | Atualizar | + Incluir … Selecionar todos | lixeira | contador (${ordem})`)
    assert.equal(t.marca().selectedOptions[0].textContent, '12paxion')
    assert.equal(texto(t.incluirBtn()), 'Incluir')
    assert.ok(t.incluirBtn().querySelector('[data-icone="Plus"]') && t.incluirBtn().querySelector('[data-icone="ChevronDown"]'), '+ Incluir ▾')
    assert.doesNotMatch(t.incluirBtn().className, /btn-primary/, '+ Incluir branco')
    assert.equal(t.incluirBtn().disabled, false)
    assert.equal(t.$$('[data-acao="nova-variacao"], [data-acao="criar-padrao"]').length, 0, 'os 2 botões de antes saíram da barra (só no menu)')
    assert.equal(t.contador(), '0 variações · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true, 'lixeira desligada')
    assert.equal(t.todos().disabled, true, 'Selecionar todos desligado na marca sem legenda')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    assert.match(texto(t.$('[data-vazio]')), /^Nenhuma legenda cadastrada para esta marca ?Enquanto não existir pelo menos o padrão da marca/, 'a frase de hoje')
    assert.equal(t.$('[data-vazio] button'), null, 'o "Criar o padrão da marca" do quadro foi para o + Incluir')
    assert.equal(t.$$('[aria-label="Apagar variação"], [aria-label="Editar variação"], [data-icone="Pencil"], [data-icone="Eye"]').length, 0, 'sem lápis/lixeira')

    // (b) O menu: 2 opções, cada uma abre a janela de criar de hoje.
    await t.clicar(t.incluirBtn())
    assert.deepEqual([...t.menu().querySelectorAll('button')].map((b) => b.dataset.acao), ['nova-variacao', 'criar-padrao'])
    assert.match(texto(t.menu()), /^Nova variação .+ Criar o padrão da marca .+$/)
    for (const opcao of ['nova-variacao', 'criar-padrao']) {
      if (!t.menu()) await t.clicar(t.incluirBtn())
      await t.clicar(t.menu().querySelector(`[data-acao="${opcao}"]`))
      assert.equal(t.menu(), null, 'escolher fecha o menu')
      assert.equal(t.tituloModal(), 'Nova variação · 12paxion', `${opcao}: a janela de criar de hoje`)
      assert.equal(t.$('#legenda-produto').value, '', 'nasce no padrão da marca, como hoje')
      assert.equal(t.botaoModal('Excluir'), null, 'criando: sem Excluir')
      await t.clicar(t.botaoModal('Cancelar'))
      assert.equal(t.modal(), null)
    }
    assert.equal(t.servidor.calls.filter((c) => c.method !== 'GET' && !c.url.endsWith('/preview')).length, 0, 'nada gravado')

    // (c) O padrão "TESTE": sem caixinha nem conta. Depois "TESTE 1/2/3": 3 variações.
    await t.criar('criar-padrao', 'TESTE')
    assert.deepEqual(t.padroes(), ['TESTE'])
    assert.equal(t.item('TESTE').querySelector('input[data-selecionar]'), null, 'padrão sem caixinha')
    assert.equal(t.contador(), '0 variações · 0 selecionadas', 'padrão fora do contador')
    assert.equal(t.todos().disabled, true)
    for (const n of [1, 2, 3]) await t.criar('nova-variacao', `TESTE ${n}`, 'p-teste')
    assert.deepEqual(t.variacoes(), ['TESTE 1', 'TESTE 2', 'TESTE 3'])
    assert.equal(t.contador(), '3 variações · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true)
    assert.ok(['TESTE 1', 'TESTE 2', 'TESTE 3'].every((x) => t.caixa(x)), 'caixinha em cada variação')
    const criados = t.servidor.calls.filter((c) => c.method === 'POST' && c.url === '/api/marketing/legendas').map((c) => c.body)
    assert.deepEqual(criados, [
      { product_id: null, texto: 'TESTE', ativo: true, marca_id: 'm-12p' },
      ...[1, 2, 3].map((n) => ({ product_id: 'p-teste', texto: `TESTE ${n}`, ativo: true, marca_id: 'm-12p' })),
    ], 'o mesmo corpo de hoje')

    // (d) Marcar 1: "1 selecionada", lixeira ligada; o × limpa.
    await t.clicar(t.caixa('TESTE 1'))
    assert.equal(t.contador(), '3 variações · 1 selecionada')
    assert.equal(t.lixeira().disabled, false)
    assert.equal(t.modal(), null, 'a caixinha não abre a edição')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '3 variações · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.lixeira().disabled, true)

    // (e) Clicar na variação edita e grava; a caixinha não abre.
    await t.clicar(t.caixa('TESTE 3'))
    assert.equal(t.modal(), null)
    await t.clicar(t.item('TESTE 3').querySelector('[data-abrir-legenda] p'))
    assert.equal(t.tituloModal(), 'Editar variação · 12paxion')
    assert.equal(t.$('#legenda-texto').value, 'TESTE 3')
    assert.equal(t.botaoModal('Excluir'), null, 'variação de produto: sem Excluir na edição (sai pela lixeira)')
    await t.digitar(t.$('#legenda-texto'), 'TESTE 3 editada')
    await t.clicar(t.botaoModal('Salvar variação'))
    assert.equal(t.modal(), null)
    const patch = t.servidor.calls.filter((c) => c.method === 'PATCH').at(-1)
    assert.deepEqual(patch.body, { product_id: 'p-teste', texto: 'TESTE 3 editada', ativo: true })
    assert.deepEqual(t.variacoes(), ['TESTE 1', 'TESTE 2', 'TESTE 3 editada'])
    assert.deepEqual(t.marcadas(), ['TESTE 3 editada'], 'editar não perde a marcada')
    await t.clicar('[data-acao="limpar-selecao"]')

    // (f) Selecionar todos: 3; trocar de marca e voltar: 0.
    await t.clicar(t.todos())
    assert.equal(t.contador(), '3 variações · 3 selecionadas')
    await t.trocarMarca('uranyx')
    assert.equal(t.contador(), '1 variação · 0 selecionadas', 'a outra marca')
    await t.trocarMarca('12paxion')
    assert.equal(t.contador(), '3 variações · 0 selecionadas', 'voltar não traz a seleção')
    // O Atualizar também limpa.
    await t.clicar(t.caixa('TESTE 1'))
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '3 variações · 0 selecionadas', 'o Atualizar limpa')
    assert.equal(t.posts().length, 0, 'nada foi à rota de lote')

    // (g) Marcar 2 e excluir: a janela com os 2, Excluir já ligado; "2 excluídas"; fica 1.
    const idDe = (x) => t.servidor.banco.find((y) => y.texto === x).id
    const [id1, id2] = [idDe('TESTE 1'), idDe('TESTE 2')]
    await t.clicar(t.caixa('TESTE 1'))
    await t.clicar(t.caixa('TESTE 2'))
    await t.clicar(t.lixeira())
    assert.ok(t.janela(), 'a janela abriu')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 variações marcadas? Os posts que já saíram não mudam — a legenda publicada fica gravada na postagem. Pra parar de usar sem perder o texto, desmarque "ativa".')
    assert.deepEqual(t.nomesNaJanela(), ['TESTE 1', 'TESTE 2'])
    assert.equal(t.naJanela('[data-detalhe]'), null, 'sem detalhe por item')
    assert.equal(texto(t.excluir()), 'Excluir')
    assert.equal(t.excluir().disabled, false, 'Excluir já ligado')
    await t.clicar(t.excluir())
    assert.equal(t.janela(), null)
    assert.equal(t.posts().length, 1)
    assert.deepEqual(t.posts()[0].body, { marca_id: 'm-12p', ids: [id1, id2], confirmados: [], vistos: {} }, 'só as 2 marcadas e listadas, com a marca')
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '2 excluídas.')
    assert.deepEqual(t.variacoes(), ['TESTE 3 editada'])
    assert.equal(t.contador(), '1 variação · 0 selecionadas')
    assert.ok(!t.servidor.banco.some((x) => x.texto === 'TESTE 1' || x.texto === 'TESTE 2'))
    await t.clicar('[data-acao="fechar-resultado"]')

    // (h) A rota confere cada id: entre a lista e o Excluir, "TESTE 4" virou padrão (outra aba) e
    // "TESTE 5" foi para outra marca; "TESTE 6" passa. As 2 voltam recusadas com o motivo.
    for (const n of [4, 5, 6]) await t.criar('nova-variacao', `TESTE ${n}`, 'p-teste')
    for (const n of [4, 5, 6]) await t.clicar(t.caixa(`TESTE ${n}`))
    assert.equal(t.contador(), '4 variações · 3 selecionadas')
    t.servidor.banco.find((x) => x.texto === 'TESTE 4').product_id = null
    t.servidor.banco.find((x) => x.texto === 'TESTE 5').marca_id = 'm-ura'
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída; 2 recusadas:')
    assert.deepEqual(t.recusadas(), [`TESTE 4: ${PADRAO}`, `TESTE 5: ${OUTRA_MARCA}`])
    assert.deepEqual(t.variacoes(), ['TESTE 3 editada'], 'relida: a que virou padrão e a de outra marca não estão mais aqui')
    assert.deepEqual(t.padroes(), ['TESTE', 'TESTE 4'])
    assert.deepEqual(t.marcadas(), [], 'nada fica marcado fora das variações')
    assert.ok(t.servidor.banco.some((x) => x.texto === 'TESTE 4') && t.servidor.banco.some((x) => x.texto === 'TESTE 5'), 'as recusadas ficam')
    // Volta as duas como estavam (para a limpeza).
    t.servidor.banco.find((x) => x.texto === 'TESTE 4').product_id = 'p-teste'
    t.servidor.banco.find((x) => x.texto === 'TESTE 5').marca_id = 'm-12p'
    await t.clicar('[data-acao="atualizar"]')
    assert.deepEqual(t.variacoes(), ['TESTE 3 editada', 'TESTE 4', 'TESTE 5'])
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.resultado(), null)

    // (i) Limpeza: as variações TESTE pela lixeira; o padrão TESTE pela edição dele.
    await t.clicar(t.todos())
    assert.equal(t.contador(), '3 variações · 3 selecionadas')
    await t.clicar(t.lixeira())
    assert.deepEqual(t.nomesNaJanela(), ['TESTE 3 editada', 'TESTE 4', 'TESTE 5'])
    await t.clicar(t.excluir())
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '3 excluídas.')
    assert.equal(t.contador(), '0 variações · 0 selecionadas')
    await t.clicar(t.item('TESTE').querySelector('[data-abrir-legenda] p'))
    assert.equal(t.tituloModal(), 'Editar variação · 12paxion')
    const ex = t.botaoModal('Excluir')
    assert.ok(ex, 'o padrão: a lixeira de hoje dentro da edição')
    assert.ok(ex.querySelector('[data-icone="Trash2"]'))
    await t.clicar(ex)
    assert.equal(t.confirmacoes.length, 1)
    assert.equal(t.confirmacoes[0], 'Apagar esta variação (padrão da marca)?\n\nOs posts que já saíram não mudam — a legenda publicada fica gravada na postagem. Pra parar de usar sem perder o texto, desmarque "ativa".', 'o aviso de hoje')
    assert.equal(t.servidor.calls.filter((c) => c.method === 'DELETE').length, 1, 'o DELETE de hoje')
    assert.equal(t.modal(), null, 'saiu: a janela fecha')
    assert.match(texto(t.$('[data-vazio]')), /^Nenhuma legenda cadastrada para esta marca/, 'volta a frase de hoje')
    assert.equal(t.contador(), '0 variações · 0 selecionadas')
    assert.equal(t.todos().disabled, true)
    assert.ok(!t.servidor.banco.some((x) => /TESTE/.test(x.texto)), 'nada "TESTE" sobra')
    t.fechar()
  }

  // ─────────────── o padrão recusado na edição (confirm negado): nada sai
  {
    const servidor = dubleServidor({ charlots: { padrao: 1, variacoes: 1 } })
    const t = montar({ servidor, confirmar: false })
    await esperar()
    await t.trocarMarca('charlots')
    await t.clicar(t.item('Padrão de mentira 1 da {{ marca }}').querySelector('[data-abrir-legenda] p'))
    await t.clicar(t.botaoModal('Excluir'))
    assert.equal(t.confirmacoes.length, 1)
    assert.equal(servidor.calls.filter((c) => c.method === 'DELETE').length, 0, 'confirm negado não apaga')
    assert.ok(t.modal(), 'a edição continua aberta')
    t.fechar()
  }

  // ─────────────── (j) sem a permissão de hoje (marketing_criativos: edit)
  {
    const servidor = dubleServidor({ podeEditar: false, charlots: { padrao: 2, variacoes: 3 } })
    const t = montar({ servidor, podeEditar: false })
    await esperar()
    const DICA = 'Sem permissão: a biblioteca de legendas usa a permissão de Marketing › Criativos.'
    assert.equal(t.incluirBtn().disabled, true, '+ Incluir desligado')
    assert.equal(t.incluirBtn().title, DICA)
    await t.trocarMarca('charlots')
    assert.equal(t.contador(), '3 variações · 0 selecionadas', 'o contador continua')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, DICA, 'lixeira desligada com a dica de hoje')
    assert.equal(t.todos().disabled, true)
    assert.ok(t.variacoes().every((v) => t.caixa(v).disabled), 'caixinhas desligadas')
    await t.clicar(t.caixa('Variação de mentira 1: {{ produto }}'))
    assert.equal(t.contador(), '3 variações · 0 selecionadas')
    // Clicar abre só para ler: sem Salvar e sem Excluir (nem no padrão).
    await t.clicar(t.item('Padrão de mentira 1 da {{ marca }}').querySelector('[data-abrir-legenda] p'))
    assert.ok(t.modal())
    assert.equal(t.botaoModal('Salvar variação'), null)
    assert.equal(t.botaoModal('Excluir'), null)
    assert.ok(t.botaoModal('Fechar'))
    await t.clicar(t.botaoModal('Fechar'))
    assert.equal(servidor.calls.filter((c) => c.method !== 'GET' && !c.url.endsWith('/preview')).length, 0, 'nada gravado')
    t.fechar()
  }

  // ─────────────── (k) a marca com legendas: caixinhas e contador; acima de 1.000 a janela avisa
  {
    const t = montar()
    await esperar()
    await t.trocarMarca('charlots')
    assert.equal(t.padroes().length, 22)
    assert.equal(t.variacoes().length, 2432)
    assert.equal(t.$$('li[data-padrao] input[data-selecionar]').length, 0, 'padrões sem caixinha')
    assert.equal(t.$$('li[data-legenda]:not([data-padrao]) input[data-selecionar]').length, 2432, 'caixinha em cada variação')
    assert.equal(t.contador(), '2.432 variações · 0 selecionadas')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '2.432 variações · 2.432 selecionadas')
    // Só para ver: acima de 1.000 a janela avisa e não liga (nada vai ao servidor).
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), LIMITE)
    assert.equal(t.excluir().disabled, true)
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '2.432 variações · 0 selecionadas')
    assert.equal(t.posts().length, 0, 'nada foi ao servidor')
    t.fechar()
  }

  // ─────────────── a rota que recusa tudo (403): todas seguem marcadas, com o motivo
  {
    const servidor = dubleServidor({ charlots: { padrao: 1, variacoes: 3 }, recusarLote: erro(403, { code: 'forbidden' }) })
    const t = montar({ servidor })
    await esperar()
    await t.trocarMarca('charlots')
    await t.clicar(t.caixa('Variação de mentira 1: {{ produto }}'))
    await t.clicar(t.caixa('Variação de mentira 2: {{ produto }}'))
    await t.clicar(t.lixeira())
    assert.deepEqual(t.nomesNaJanela(), ['Variação de mentira 1: {{ produto }}', 'Variação de mentira 2: {{ produto }}'])
    await t.clicar(t.excluir())
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusadas(), ['Variação de mentira 1: {{ produto }}: Sem permissão.', 'Variação de mentira 2: {{ produto }}: Sem permissão.'])
    assert.deepEqual(t.marcadas(), ['Variação de mentira 1: {{ produto }}', 'Variação de mentira 2: {{ produto }}'], 'seguem marcadas')
    assert.equal(t.contador(), '3 variações · 2 selecionadas')
    t.fechar()
  }

  // ─────────────── o nome na janela: o texto da variação numa linha, até 60 letras
  {
    const servidor = dubleServidor({ charlots: { padrao: 0, variacoes: 0 } })
    const longo = `TESTE ${'palavra '.repeat(20)}\n\nfim`
    servidor.banco.push({ id: 'longa', marca_id: 'm-12p', marca_nome: '12paxion', product_id: 'p-teste', product_nome: 'TESTE Produto', product_sku: 'teste-01', texto: longo, ativo: true, created_at: '2026-12-01', updated_at: '2026-12-01' })
    const t = montar({ servidor })
    await esperar()
    await t.clicar(t.$('li[data-legenda] input[data-selecionar]'))
    await t.clicar(t.lixeira())
    const nome = t.nomesNaJanela()[0]
    assert.equal(nome, `${longo.replace(/\s+/g, ' ').trim().slice(0, 60)}…`)
    assert.equal(texto(t.naJanela('[data-texto="frase"]')).split('?')[0], 'Excluir a variação marcada')
    await t.clicar(t.excluir())
    assert.equal(texto(t.resultado().querySelector('[data-texto="resultado"]')), '1 excluída.')
    assert.ok(!servidor.banco.some((x) => x.id === 'longa'), 'saiu')
    t.fechar()
  }

  console.log('legendas-lote-m557: ok')
})().catch((e) => { console.error(e); process.exit(1) })
