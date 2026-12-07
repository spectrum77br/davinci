// node tests/incluir-m578.cjs — M-578 (07/12/2026, regra 18 do dono: "um checkbox na frente do item e um
// botão para incluir"; nestas três telas a foto muda SÓ o botão de incluir): Garantia (Resumo, Garantia
// e Atendimento, nas abas Celular, Eletro e Mala), Cadastros › Imobilizado e Cadastros › Redes sociais
// com o "+ Incluir" branco logo depois do Atualizar no lugar de "Nova garantia", "Novo item" e "Nova
// conta" — a mesma janela, a mesma permissão, os mesmos data-* e (Redes sociais) o mesmo desligado
// sem marca. Nenhuma das três ganha caixinha, Selecionar todos, lixeira na barra ou contador.
// As páginas DE VERDADE (setup + template; a janela da garantia também, e o topo de Cadastros) montadas
// no DOM do jsdom, com cliques de verdade e o servidor como DUBLÊ (nenhuma rede, só dados falsos).
// Os testes do pedido que dá para cobrir sem a produção:
//  (a) Garantia: em Resumo, Garantia e Atendimento a barra termina em "Atualizar | + Incluir" e o botão
//      "Nova garantia" não aparece nela; na Garantia, Vendas de/até continuam;
//  (b) "+ Incluir" abre a janela de hoje ("Nova garantia"); Cancelar não grava;
//  (c) (a) e (b) em Celular, Eletro e Mala;
//  (d) lista vazia: botão e texto com "+ Incluir"; na Mala, sem botão;
//  (e) Imobilizado: sem o botão "Novo item"; "+ Incluir" abre a janela; Cancelar não grava; a contagem
//      segue a do começo (74);
//  (f) Redes sociais: sem o botão "Nova conta"; criar só @teste-incluir pelo "+ Incluir" e apagá-la pelo
//      Excluir da janela dela (o nome no aviso); os @ da marca voltam iguais aos anotados;
//  (g) grade sem marca: "+ Incluir" desligado;
//  (h) nenhuma das 3 mostra caixinha, Selecionar todos, lixeira na barra ou contador;
//  (i) sem permissão de criar, o "+ Incluir" some (como o botão de hoje), em cada tela.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
window.matchMedia = () => ({ matches: true, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} })
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo } = require('./topo-cadastros.cjs')

const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')

// ═══════════════════════════════════════════════ o que o Nuxt dá sozinho (dublês)
// Ícones viram <i data-icone="Nome">; o Popover do reka-ui com os menus FECHADOS (o menu não vai à página).
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const passa = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() })
const reka = { PopoverRoot: passa('PopoverRoot'), PopoverTrigger: passa('PopoverTrigger'), PopoverPortal: passa('PopoverPortal'), PopoverContent: { render: () => null } }
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '@vueuse/core') return { onKeyStroke: () => {}, useMediaQuery: () => Vue.ref(true) }
  const m = /^~\/lib\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', transpile(ler(`lib/${m[1]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}
const G = requerer('~/lib/garantias')
// As permissões pelas regras de verdade (composables/useCan.ts e useGarantiaAcesso.ts).
function composavel(nome, auth) {
  const exp = {}
  new Function('exports', 'require', 'useAuthStore', transpile(ler(`composables/${nome}.ts`)))(exp, requerer, () => auth)
  return exp[nome]
}
function globaisDe({ user, api, query = {}, avisos = [] }) {
  const auth = { user, isAdmin: user?.role === 'admin' }
  return {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, onUnmounted: Vue.onUnmounted,
    definePageMeta: () => {}, navigateTo: async () => {},
    useApi: () => ({ api }),
    useAuthStore: () => auth,
    useRoute: () => ({ path: '/', query }),
    useRouter: () => ({ replace: async () => {}, push: async () => {} }),
    useToasts: () => ({ success() {}, error() {}, info() {}, warning() {} }),
    useCan: composavel('useCan', auth),
    useGarantiaAcesso: composavel('useGarantiaAcesso', auth),
    // O aviso do navegador do Excluir (Redes sociais): guarda o texto e responde "OK".
    confirm: (texto) => { avisos.push(texto); return true },
  }
}

// A página (ou componente) compilada: o <script setup> com os dublês acima e o template à parte.
function componente(rel, globais) {
  const filename = path.resolve(__dirname, '..', rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], `${rel}: parse`)
  const id = path.basename(rel, '.vue')
  const script = compileScript(descriptor, { id, inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id, compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(tpl.errors, [], `${rel}: template`)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(script.content))(requerer, mod, mod.exports, ...Object.values(globais))
  const r = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, r, r.exports)
  return { ...mod.exports.default, render: r.exports.render }
}
// Os componentes de interface (shadcn) como o HTML que eles desenham.
const STUBS = {
  Button: {
    inheritAttrs: false,
    props: ['disabled', 'size', 'variant', 'type', 'as'],
    setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: p.type || 'button', disabled: p.disabled, 'data-variant': p.variant || 'default' }, slots.default?.()),
  },
  Input: {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', Vue.mergeProps(attrs, { value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) })),
  },
  Label: { setup: (_, { slots }) => () => Vue.h('label', slots.default?.()) },
  EmptyState: {
    props: ['title', 'description', 'icon'],
    setup: (p, { slots }) => () => Vue.h('div', { 'data-empty': '' }, [Vue.h('p', { 'data-empty-titulo': '' }, p.title), Vue.h('p', { 'data-empty-texto': '' }, p.description), slots.default?.()]),
  },
  PageHeader: { props: ['title'], setup: (p, { slots }) => () => Vue.h('header', [Vue.h('h1', p.title), slots.actions?.()]) },
  NuxtLink: { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) },
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
// Monta no DOM do jsdom (Suspense: a página das Redes sociais tem `await load()` no setup).
async function montar(comp, { extras = {}, topo = null } = {}) {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  // O topo de Cadastros traz o NuxtLink dele.
  for (const [n, c] of Object.entries({ ...STUBS, ...extras })) if (!(topo && n === 'NuxtLink')) app.component(n, c)
  if (topo) registrarTopo(app, topo)
  const info = console.info
  console.info = () => {} // o aviso de "experimental" do <Suspense>
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }
  const $ = (sel) => el.querySelector(sel)
  const clicar = async (no) => {
    assert.ok(no, 'achou o que clicar')
    no.click()
    await esperar()
  }
  return { el, $, clicar, fechar: () => { app.unmount(); el.remove() } }
}

// ═══════════════════════════════════════════════ leitura do DOM
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
// Os itens da barra, na ordem: [campo] (aria-label do input), <menu> (aria-label do select), o texto do
// botão ou do rótulo.
const itensDaBarra = (barra) => [...barra.querySelectorAll('input, select, label, button')].map((n) => {
  if (n.tagName === 'INPUT') return `[${n.getAttribute('aria-label')}]`
  if (n.tagName === 'SELECT') return `<${n.getAttribute('aria-label')}>`
  return texto(n)
})
const botaoComTexto = (raiz, t) => [...raiz.querySelectorAll('button')].find((b) => texto(b) === t)
// O "+ Incluir": branco, com o "+", logo depois do Atualizar, com a altura e a letra dele.
function conferirIncluir(barra, incluir, atualizar, onde) {
  assert.ok(incluir, `${onde}: o + Incluir está na barra`)
  assert.equal(texto(incluir), 'Incluir', `${onde}: o texto é "Incluir"`)
  assert.equal(incluir.firstElementChild?.getAttribute('data-icone'), 'Plus', `${onde}: com o "+" na frente`)
  assert.equal(incluir.className, 'btn btn-sm h-7 py-0', `${onde}: branco (sem a cor do tema)`)
  assert.equal(atualizar.className, 'btn btn-sm btn-primary h-7 py-0', `${onde}: o Atualizar segue cheio`)
  assert.equal(incluir.previousElementSibling, atualizar, `${onde}: logo depois do Atualizar`)
  assert.equal(incluir.nextElementSibling, null, `${onde}: o último da barra`)
  assert.ok(!/Nova garantia|Novo item|Nova conta/.test(texto(barra)), `${onde}: sem o botão de antes na barra`)
  assert.ok(!/bling/i.test(texto(barra)), `${onde}: texto sem Bling`)
}
// (h): sem caixinha (na barra e na lista), sem Selecionar todos, sem lixeira na barra, sem contador.
function semSelecao(raiz, barra, onde) {
  assert.equal(barra.querySelectorAll('input[type="checkbox"]').length, 0, `${onde}: sem caixinha na barra`)
  assert.equal(raiz.querySelectorAll('table input[type="checkbox"], ul input[type="checkbox"]').length, 0, `${onde}: sem caixinha na lista`)
  assert.ok(!/Selecionar todos|selecionad/i.test(texto(raiz)), `${onde}: sem Selecionar todos nem "N selecionados"`)
  assert.equal(barra.querySelectorAll('[data-icone="Trash2"], [data-icone="Trash"]').length, 0, `${onde}: sem lixeira na barra`)
  assert.equal(raiz.querySelectorAll('[data-selecao-lote], [data-coluna="selecao"]').length, 0, `${onde}: sem a peça de seleção`)
}

// ═══════════════════════════════════════════════ dados falsos
const ADMIN = { id: 'a', role: 'admin', status: 'active', permissions: {} }
const pessoa = (permissions) => ({ id: 'u', role: 'user', status: 'active', permissions })

// Garantia (o molde de garantias-sfc.cjs).
const SAC = { id: 32, protocolo: 'US-26-0032', recebido_em: '2026-10-23T12:00:00Z', confirmado_em: '2026-10-24T14:00:00Z', confirmado_por: { id: 'u', nome: 'Ana' }, encerrado_em: null, encerrado_motivo: null }
const LINHA = {
  id: 7, cliente_nome: 'João Silva', cpf_mascarado: '***.982.247-**', nf_numero: '10234', nf_serie: '1',
  pedido_bling: '55001', pedido_marketplace: '2000012345', plataforma: 'ml', conta: 'Loja X',
  data_inicio: '2026-10-07', fim_hardware: '2027-01-07', fim_software: '2027-10-07',
  status: 'ativa', status_rotulo: 'Ativa', entregue_sem_data: false, atendimentos: 0, criado_em: '2026-10-07T15:00:00Z',
  nome: 'João Silva', produto_nome: 'A17 pro max', produto_na_tabela: true, garantia_meses: 12, fim_garantia: '2027-10-07',
  status_pedido: 'Atendido', sac: null,
}
const INDICADORES = { ativas: 1, vence_30d: 0, sem_prazo: 0, sem_garantia: 0, atendimentos_no_mes: 0, acionadas: 0, aguardando_entrega: 0, entregue_sem_data: 0, expiradas: 0, total: 1, vendidas: 1 }
const LISTA = { itens: [LINHA], total: 1, indicadores: INDICADORES, hoje: '2026-12-07', pedido_sem_garantia: null, sac_sem_pedido: 0 }
const EM_ATENDIMENTO = {
  ...LISTA,
  itens: [{ ...LINHA, id: 9, sac: SAC, atendimento: { motivo: 'pedido_sem_resposta', rotulo: 'Pedido de garantia sem resposta', desde: '2026-12-03T15:00:00Z', vencido: false } }],
}
const VAZIA = { ...LISTA, itens: [], total: 0, indicadores: { ...INDICADORES, ativas: 0, total: 0, vendidas: 0 } }
const LEITURAS_GARANTIA = ['/api/garantias/lista', '/api/garantias/resumo', '/api/garantias/regras']
function servidorGarantia({ vazia = false } = {}) {
  const chamadas = []
  const api = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', corpo: opts.body })
    if (url === '/api/garantias/regras') return { ...G.REGRAS_PADRAO }
    if (url === '/api/garantias/lista' && opts.method === 'POST') {
      // Na Mala não há garantia (a garantia do DaVinci hoje é só da linha Uranyx).
      if (vazia || opts.body.departamento === 'mala') return structuredClone(VAZIA)
      return structuredClone(opts.body.em_atendimento ? EM_ATENDIMENTO : LISTA)
    }
    if (url === '/api/garantias/resumo' && opts.method === 'POST') return { vendidas: 0, pediram: 0, seguiram: 0, hoje: '2026-12-07', ve_valores: true, departamentos: [], produtos: [] }
    throw new Error(`chamada inesperada ${opts.method || 'GET'} ${url}`)
  }
  return { api, chamadas, gravacoes: () => chamadas.filter((c) => !LEITURAS_GARANTIA.includes(c.url)) }
}
async function telaGarantia(user, opcoes = {}) {
  const s = servidorGarantia(opcoes)
  const g = globaisDe({ user, api: s.api })
  const nulo = { render: () => null }
  const extras = {
    GarantiaForm: componente('components/GarantiaForm.vue', g),
    GarantiaResumo: { render: () => Vue.h('div', { 'data-garantia-resumo': '' }) },
    ...Object.fromEntries(['GarantiaDetalhe', 'GarantiaStatus', 'GarantiaAparelho', 'GarantiaHistorico', 'GarantiaSacSemPedido', 'AtendimentoIconePlataforma'].map((n) => [n, nulo])),
  }
  const t = await montar(componente('pages/garantias.vue', g), { extras })
  const barra = () => t.$('[data-barra]')
  const incluir = () => barra().querySelector('[data-nova-garantia]')
  const janela = () => t.$('#garantia-form-titulo')
  return { ...t, s, barra, incluir, janela, atualizar: () => barra().querySelector('[data-atualizar]') }
}

// Imobilizado: 74 itens, como na foto.
const itemImob = (i) => ({
  id: i, numero: `IMB-${String(i).padStart(6, '0')}`, descricao: `Bem ${i}`, valor: '100.00', responsavel: { id: 'u1', nome: 'Ana' },
  status: 'ativo', baixa_data: null, baixa_motivo: null, criado_em: '2026-12-01T12:00:00Z', criado_por: null, atualizado_em: null, atualizado_por: null,
})
function servidorImob() {
  const chamadas = []
  const itens = Array.from({ length: 74 }, (_, i) => itemImob(i + 1))
  const api = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET' })
    if (url === '/api/imobilizado' && !opts.method) return { itens: structuredClone(itens), quantidade: itens.length, soma: (itens.length * 100).toFixed(2) }
    if (url === '/api/imobilizado/responsaveis') return [{ id: 'u1', nome: 'Ana', ativo: true }]
    if (url === '/api/imobilizado/proximo-numero') return { numero: 'IMB-000075' }
    throw new Error(`chamada inesperada ${opts.method || 'GET'} ${url}`)
  }
  return { api, chamadas, gravacoes: () => chamadas.filter((c) => c.metodo !== 'GET') }
}
async function telaImob(user) {
  const s = servidorImob()
  const t = await montar(componente('pages/imobilizado.vue', globaisDe({ user, api: s.api })), { topo: { user, rota: '/imobilizado' } })
  const barra = () => t.$('[data-cadastros-barra]')
  return {
    ...t, s, barra,
    incluir: () => barra().querySelector('[data-acao="novo-item"]'),
    atualizar: () => barra().querySelector('[data-acao="atualizar"]'),
    contagem: () => texto(t.$('tfoot td')),
    janela: () => [...t.el.querySelectorAll('h2')].find((h) => /item do imobilizado/.test(texto(h))),
  }
}

// Redes sociais: a grade marca × plataforma (o molde de cadastros-topo-m414-m415-sfc.cjs).
const R = requerer('~/lib/redesSociais')
const marca = (i) => ({
  id: `m${i}`, nome: `Marca ${i}`, slug: `marca${i}`, ativo: true, classe: null, funcao: null, tipo: null, obs: null, usuario: null, fone: null,
  has_sac_senha: false, sac_fone: null, sac_email: null, whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null, has_logo: false,
})
const rede = (id, m, plataforma, conta) => ({
  id, marca_id: m.id, marca_nome: m.nome, plataforma, conta, usuario: null, url: null, email: null, fone: null,
  verificacao_status: 'nao_solicitado', verificacao_obs: null, ativo: true, obs: null, has_senha_efetiva: false, postagem_auto: false, has_token: false,
})
function servidorRedes({ semMarca = false } = {}) {
  const chamadas = []
  const marcas = semMarca ? [] : [marca(1), marca(2)]
  const contas = semMarca ? [] : [
    rede('r1', marcas[0], 'instagram', 'marca1'), rede('r2', marcas[0], 'facebook', 'marca1.oficial'), rede('r3', marcas[0], 'instagram', 'marca1.loja'),
    rede('r4', marcas[1], 'tiktok', 'marca2'),
  ]
  let n = 0
  const grade = () => ({
    plataformas: [...R.PLATAFORMAS],
    rows: marcas.map((m) => ({ marca: m, cells: Object.fromEntries(R.PLATAFORMAS.map((p) => [p, contas.filter((c) => c.marca_id === m.id && c.plataforma === p)])) })),
  })
  const api = async (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', corpo: opts.body })
    if (url === '/api/redes-sociais/grid') return structuredClone(grade())
    if (url === '/api/redes-sociais' && opts.method === 'POST') {
      const m = marcas.find((x) => x.id === opts.body.marca_id)
      const nova = rede(`novo${++n}`, m, opts.body.plataforma, opts.body.conta)
      contas.push(nova)
      return structuredClone(nova)
    }
    const del = /^\/api\/redes-sociais\/([^/]+)$/.exec(url)
    if (del && opts.method === 'DELETE') {
      const i = contas.findIndex((c) => c.id === del[1])
      assert.ok(i >= 0, `apagar ${del[1]}`)
      contas.splice(i, 1)
      return null
    }
    throw new Error(`chamada inesperada ${opts.method || 'GET'} ${url}`)
  }
  return { api, chamadas, gravacoes: () => chamadas.filter((c) => c.metodo !== 'GET') }
}
async function telaRedes(user, opcoes = {}) {
  const s = servidorRedes(opcoes)
  const avisos = []
  const t = await montar(componente('pages/redes-sociais.vue', globaisDe({ user, api: s.api, avisos })), { topo: { user, rota: '/cadastros/redes-sociais' } })
  const barra = () => t.$('[data-cadastros-barra]')
  // Os @ de cada célula da marca, na ordem das plataformas.
  const arrobas = (nome) => {
    const tr = [...t.el.querySelectorAll('tbody tr')].find((x) => texto(x.querySelector('td')).startsWith(nome))
    assert.ok(tr, `a linha da ${nome}`)
    return Object.fromEntries([...tr.querySelectorAll('td[data-celula-rede]')].map((td, i) => [R.PLATAFORMAS[i], [...td.querySelectorAll('[data-conta-rede]')].map(texto)]))
  }
  return {
    ...t, s, avisos, barra, arrobas,
    incluir: () => barra().querySelector('[data-acao="nova-conta"]'),
    atualizar: () => barra().querySelector('[data-acao="atualizar"]'),
    janela: () => [...t.el.querySelectorAll('h2')].find((h) => /conta$/i.test(texto(h))),
  }
}
// Muda um campo (input ou select) como a pessoa: valor + o evento do v-model.
async function preencher(no, valor) {
  assert.ok(no, 'achou o campo')
  no.value = valor
  no.dispatchEvent(new window.Event(no.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  await esperar()
}

;(async () => {
  // ─────────────── 0) as três telas, pelo código: nada da peça de seleção (só o botão muda)
  for (const rel of ['pages/garantias.vue', 'pages/imobilizado.vue', 'pages/redes-sociais.vue']) {
    const fonte = ler(rel)
    assert.doesNotMatch(fonte, /useSelecaoLote|SelecaoLote(Barra|Caixa|Resultado)|excluir-varios/, `${rel}: sem a peça de seleção (M-578 é só o botão)`)
  }

  // ─────────────── (a) (b) (c) (h) Garantia: as três abas × os três departamentos (o administrador vê o Resumo)
  const BARRA_GARANTIA = {
    resumo: ['[Buscar SKU ou produto]', 'Vendas de', '[Vendas de]', 'até', '[Até]', 'Como funciona', 'Atualizar', 'Incluir'],
    garantia: ['[Buscar]', 'Status', 'Mostrar', 'Vendas de', '[Vendas de]', 'até', '[Até]', 'Como funciona', 'Atualizar', 'Incluir'],
    atendimento: ['Como funciona', 'Atualizar', 'Incluir'],
  }
  {
    const t = await telaGarantia(ADMIN)
    assert.equal(t.$('[data-aba].aba-ativa')?.dataset.aba, 'resumo', 'o administrador abre no Resumo')
    for (const dept of ['celular', 'eletro', 'mala']) {
      await t.clicar(t.$(`[data-departamento="${dept}"]`))
      for (const aba of ['resumo', 'garantia', 'atendimento']) {
        await t.clicar(t.$(`[data-aba="${aba}"]`))
        const onde = `Garantia › ${dept} › ${aba}`
        assert.equal(t.$('[data-departamento].aba-ativa')?.dataset.departamento, dept, `${onde}: o departamento`)
        assert.equal(t.$('[data-aba].aba-ativa')?.dataset.aba, aba, `${onde}: a aba`)
        // (a) a barra de hoje, com "Atualizar | + Incluir" no fim; na Garantia, Vendas de/até continuam.
        assert.deepEqual(itensDaBarra(t.barra()), BARRA_GARANTIA[aba], `${onde}: a barra`)
        conferirIncluir(t.barra(), t.incluir(), t.atualizar(), onde)
        if (aba === 'garantia') assert.ok(t.$('#gar-de') && t.$('#gar-ate'), `${onde}: Vendas de/até continuam`)
        // (h)
        semSelecao(t.el, t.barra(), onde)
        // (b) "+ Incluir" abre a janela de hoje; Cancelar não grava.
        const antes = t.s.chamadas.length
        assert.equal(t.janela(), null, `${onde}: a janela começa fechada`)
        await t.clicar(t.incluir())
        assert.equal(texto(t.janela()), 'Nova garantia', `${onde}: + Incluir abre a janela de hoje ("Nova garantia")`)
        const form = t.janela().closest('[data-garantia-form]')
        assert.equal(form.querySelector('#gar-pedido')?.value, '', `${onde}: a janela de cadastro vazia, com o pedido primeiro (como hoje)`)
        await t.clicar(botaoComTexto(t.el, 'Cancelar'))
        assert.equal(t.janela(), null, `${onde}: Cancelar fecha`)
        assert.deepEqual(t.s.chamadas.slice(antes).filter((c) => !LEITURAS_GARANTIA.includes(c.url)), [], `${onde}: Cancelar não grava nada`)
      }
    }
    assert.deepEqual(t.s.gravacoes(), [], 'Garantia: nada gravado no teste inteiro')
    t.fechar()
  }
  // Quem cadastra sem ser administrador: Garantia e Atendimento (sem o Resumo), com o + Incluir.
  {
    const t = await telaGarantia(pessoa({ garantias: { view: true, edit: true } }))
    assert.equal(t.$('[data-aba="resumo"]'), null, 'sem o Resumo')
    for (const aba of ['garantia', 'atendimento']) {
      await t.clicar(t.$(`[data-aba="${aba}"]`))
      assert.deepEqual(itensDaBarra(t.barra()), BARRA_GARANTIA[aba], `quem cadastra › ${aba}: a barra`)
      conferirIncluir(t.barra(), t.incluir(), t.atualizar(), `quem cadastra › ${aba}`)
    }
    t.fechar()
  }

  // ─────────────── (d) Garantia, lista vazia: botão e texto com "+ Incluir"; na Mala, sem botão
  {
    const t = await telaGarantia(pessoa({ garantias: { view: true, edit: true } }), { vazia: true })
    for (const dept of ['celular', 'eletro', 'mala']) {
      await t.clicar(t.$(`[data-departamento="${dept}"]`))
      await t.clicar(t.$('[data-aba="garantia"]'))
      const onde = `Garantia › ${dept} › lista vazia`
      const vazio = t.$('[data-empty]')
      assert.ok(vazio, `${onde}: o aviso de lista vazia`)
      assert.ok(!/Nova garantia/.test(texto(vazio)), `${onde}: sem "Nova garantia" no aviso`)
      const botao = botaoComTexto(vazio, 'Incluir')
      if (dept === 'mala') {
        assert.equal(texto(t.$('[data-empty-texto]')), 'A garantia do DaVinci hoje é só da linha Uranyx (celular e eletro).', `${onde}: o texto de hoje (não manda cadastrar)`)
        assert.equal(vazio.querySelectorAll('button').length, 0, `${onde}: sem botão`)
        continue
      }
      assert.equal(texto(t.$('[data-empty-texto]')), 'Cadastre a primeira pelo + Incluir: informe o pedido e a data de entrega vira o início da garantia.', `${onde}: o texto`)
      assert.ok(botao, `${onde}: o botão "+ Incluir"`)
      assert.equal(botao.firstElementChild?.getAttribute('data-icone'), 'Plus', `${onde}: com o "+"`)
      assert.equal(botao.dataset.variant, 'outline', `${onde}: branco, como o da barra`)
      assert.ok(!/bling/i.test(texto(vazio)), `${onde}: texto sem Bling`)
      await t.clicar(botao)
      assert.equal(texto(t.janela()), 'Nova garantia', `${onde}: abre a mesma janela`)
      await t.clicar(botaoComTexto(t.el, 'Cancelar'))
      assert.equal(t.janela(), null)
    }
    assert.deepEqual(t.s.gravacoes(), [], 'lista vazia: nada gravado')
    t.fechar()
  }
  // Com filtro, a lista vazia segue oferecendo o "limpar filtros" (e não o + Incluir), como hoje.
  {
    const t = await telaGarantia(pessoa({ garantias: { view: true, edit: true } }), { vazia: true })
    await preencher(t.$('#gar-de'), '2026-11-01')
    await t.clicar(t.atualizar())
    const vazio = t.$('[data-empty]')
    assert.ok(botaoComTexto(vazio, 'limpar filtros'), 'com filtro: limpar filtros')
    assert.equal(botaoComTexto(vazio, 'Incluir'), undefined, 'com filtro: sem o + Incluir no aviso')
    t.fechar()
  }

  // ─────────────── (i) Garantia sem Cadastrar: o + Incluir some (na barra e no aviso), como o de hoje
  for (const vazia of [false, true]) {
    const t = await telaGarantia(pessoa({ garantias: { view: true } }), { vazia })
    for (const dept of ['celular', 'eletro', 'mala']) {
      await t.clicar(t.$(`[data-departamento="${dept}"]`))
      for (const aba of ['garantia', 'atendimento']) {
        await t.clicar(t.$(`[data-aba="${aba}"]`))
        const onde = `Garantia só consulta › ${dept} › ${aba}${vazia ? ' (vazia)' : ''}`
        assert.equal(t.incluir(), null, `${onde}: sem o + Incluir`)
        assert.deepEqual(itensDaBarra(t.barra()), BARRA_GARANTIA[aba].slice(0, -1), `${onde}: a barra termina no Atualizar`)
        if (vazia && aba === 'garantia') assert.equal(botaoComTexto(t.$('[data-empty]'), 'Incluir'), undefined, `${onde}: nem no aviso`)
        semSelecao(t.el, t.barra(), onde)
      }
    }
    t.fechar()
  }

  // ─────────────── (e) (h) Imobilizado
  {
    const t = await telaImob(ADMIN)
    const onde = 'Imobilizado'
    assert.deepEqual(itensDaBarra(t.barra()), ['[Buscar por número ou descrição]', '<Responsável>', '<Status>', 'Atualizar', 'Incluir'], `${onde}: busca | Todos os responsáveis | Ativos | Atualizar | + Incluir`)
    assert.equal(t.$('[data-campo="responsavel"]').selectedOptions[0].textContent, 'Todos os responsáveis')
    assert.equal(t.$('[data-campo="status"]').selectedOptions[0].textContent, 'Ativos')
    conferirIncluir(t.barra(), t.incluir(), t.atualizar(), onde)
    semSelecao(t.el, t.barra(), onde)
    // As colunas de hoje.
    assert.deepEqual([...t.el.querySelectorAll('thead th')].map(texto), ['Número', 'Descrição', 'Valor', 'Responsável', 'Status'])
    const contagem = t.contagem()
    assert.equal(contagem, '74 itens', 'a contagem do começo do teste (74, como na foto)')
    await t.clicar(t.incluir())
    assert.equal(texto(t.janela()), 'Novo item do imobilizado', `${onde}: + Incluir abre a janela de hoje`)
    assert.equal(t.$('#imob-numero').value, 'IMB-000075', `${onde}: com o número sugerido, como hoje`)
    await t.clicar(botaoComTexto(t.el, 'Cancelar'))
    assert.equal(t.janela(), undefined, `${onde}: Cancelar fecha`)
    assert.deepEqual(t.s.gravacoes(), [], `${onde}: Cancelar não grava (não cria item)`)
    assert.equal(t.contagem(), contagem, `${onde}: a contagem segue igual à do começo`)
    t.fechar()
  }
  // (i) Imobilizado: só quem edita vê o + Incluir; quem só vê (ou só tem os itens dele), não.
  for (const [quem, user, barra] of [
    ['quem só vê', pessoa({ imobilizado: { view: true } }), ['[Buscar por número ou descrição]', '<Responsável>', '<Status>', 'Atualizar']],
    ['quem não tem a permissão', pessoa({}), ['[Buscar por número ou descrição]', '<Status>', 'Atualizar']],
  ]) {
    const t = await telaImob(user)
    assert.equal(t.incluir(), null, `Imobilizado, ${quem}: sem o + Incluir`)
    assert.deepEqual(itensDaBarra(t.barra()), barra, `Imobilizado, ${quem}: a barra`)
    semSelecao(t.el, t.barra(), `Imobilizado, ${quem}`)
    t.fechar()
  }
  // Quem edita sem ser administrador: o + Incluir, como hoje.
  {
    const t = await telaImob(pessoa({ imobilizado: { view: true, edit: true } }))
    conferirIncluir(t.barra(), t.incluir(), t.atualizar(), 'Imobilizado, quem edita')
    t.fechar()
  }

  // ─────────────── (f) (h) Redes sociais: criar só @teste-incluir pelo + Incluir e apagar pelo Excluir da janela
  {
    const t = await telaRedes(ADMIN)
    const onde = 'Redes sociais'
    assert.deepEqual(itensDaBarra(t.barra()), ['[buscar marca, @conta, e-mail ou fone]', 'Todas as marcas', 'Como verificar', 'Atualizar', 'Incluir'], `${onde}: busca | Todas as marcas | Como verificar | Atualizar | + Incluir`)
    conferirIncluir(t.barra(), t.incluir(), t.atualizar(), onde)
    assert.equal(t.incluir().disabled, false, `${onde}: ligado com marca na grade`)
    semSelecao(t.el, t.barra(), onde)
    // O "+" da célula continua lá (não muda).
    assert.ok(t.el.querySelectorAll('[data-acao="nova-conta-celula"]').length > 0, `${onde}: o "+" da célula continua`)
    // (b) Cancelar não grava.
    await t.clicar(t.incluir())
    assert.equal(texto(t.janela()), 'Nova conta', `${onde}: + Incluir abre a janela de hoje ("Nova conta")`)
    await t.clicar(botaoComTexto(t.el, 'cancelar'))
    assert.equal(t.janela(), undefined, `${onde}: cancelar fecha`)
    assert.deepEqual(t.s.gravacoes(), [], `${onde}: cancelar não grava`)
    // Anotar os @ de cada célula da marca usada.
    const anotados = t.arrobas('Marca 1')
    assert.deepEqual(anotados.instagram, ['@marca1', '@marca1.loja'])
    // Criar só @teste-incluir pela janela do + Incluir.
    await t.clicar(t.incluir())
    const janela = t.janela().closest('.bg-background')
    await preencher(janela.querySelector('select'), 'm1')
    await preencher(janela.querySelector('input[placeholder="sem @"]'), 'teste-incluir')
    await t.clicar(botaoComTexto(janela, 'Salvar'))
    assert.deepEqual(t.s.gravacoes().map((c) => [c.metodo, c.url, c.corpo.marca_id, c.corpo.plataforma, c.corpo.conta]), [['POST', '/api/redes-sociais', 'm1', 'instagram', 'teste-incluir']], `${onde}: criou só a @teste-incluir`)
    assert.equal(t.janela(), undefined, `${onde}: a janela fecha depois de salvar`)
    assert.deepEqual(t.arrobas('Marca 1').instagram, ['@marca1', '@marca1.loja', '@teste-incluir'], `${onde}: a @teste-incluir na célula`)
    // Apagar pelo Excluir da janela dela, conferindo o nome no aviso.
    const nova = [...t.el.querySelectorAll('[data-conta-rede]')].find((b) => texto(b) === '@teste-incluir')
    await t.clicar(nova)
    assert.equal(texto(t.janela()), 'Editar conta')
    await t.clicar(botaoComTexto(t.el, 'Excluir'))
    assert.equal(t.avisos.length, 1, `${onde}: o aviso antes de excluir`)
    assert.match(t.avisos[0], /^Excluir @teste-incluir \(Instagram\) de Marca 1\?$/, `${onde}: o nome no aviso`)
    assert.deepEqual(t.s.gravacoes().slice(1).map((c) => [c.metodo, c.url]), [['DELETE', '/api/redes-sociais/novo1']], `${onde}: apagou só a @teste-incluir`)
    // Os @ voltam iguais aos anotados.
    assert.deepEqual(t.arrobas('Marca 1'), anotados, `${onde}: os @ da marca voltaram iguais aos anotados`)
    assert.deepEqual(t.arrobas('Marca 2'), { instagram: [], facebook: [], twitter: [], tiktok: ['@marca2'], youtube: [], shopee: [] }, `${onde}: a outra marca não mudou`)
    t.fechar()
  }
  // (g) grade sem marca: "+ Incluir" desligado (como o "Nova conta" de hoje).
  {
    const t = await telaRedes(ADMIN, { semMarca: true })
    assert.match(texto(t.$('tbody')), /nenhuma marca cadastrada/, 'grade sem marca')
    conferirIncluir(t.barra(), t.incluir(), t.atualizar(), 'Redes sociais sem marca')
    assert.equal(t.incluir().disabled, true, 'Redes sociais sem marca: + Incluir desligado')
    await t.clicar(t.incluir())
    assert.equal(t.janela(), undefined, 'desligado: não abre a janela')
    t.fechar()
  }
  // (i) Redes sociais sem a permissão de editar: o + Incluir some (como o de hoje).
  {
    const t = await telaRedes(pessoa({ redes_sociais: { view: true } }))
    assert.equal(t.incluir(), null, 'Redes sociais, quem só vê: sem o + Incluir')
    assert.deepEqual(itensDaBarra(t.barra()), ['[buscar marca, @conta, e-mail ou fone]', 'Todas as marcas', 'Como verificar', 'Atualizar'])
    semSelecao(t.el, t.barra(), 'Redes sociais, quem só vê')
    t.fechar()
  }
  // Quem edita sem poder excluir: o + Incluir aparece; a janela da conta segue sem o Excluir (como hoje).
  {
    const t = await telaRedes(pessoa({ redes_sociais: { view: true, edit: true } }))
    conferirIncluir(t.barra(), t.incluir(), t.atualizar(), 'Redes sociais, quem edita')
    await t.clicar([...t.el.querySelectorAll('[data-conta-rede]')].find((b) => texto(b) === '@marca1'))
    assert.equal(texto(t.janela()), 'Editar conta')
    assert.equal(botaoComTexto(t.el, 'Excluir'), undefined, 'sem a permissão de excluir, a janela sem o Excluir')
    t.fechar()
  }

  console.log('incluir-m578: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
