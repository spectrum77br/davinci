// Run from apps/web: node tests/marcas-sites-m857.cjs
// M-857 (Prévia 152, 13/12/2026): Cadastros › Marketing › Marcas vira "Marcas x sites". A página DE VERDADE
// (pages/marcas.vue, setup e template compilados) montada num DOM do jsdom com o topo de Cadastros, a peça
// da seleção (M-550), a peça Símbolo/Logo (components/SimboloTrocarTirar.vue, tests/simbolo-peca.cjs) e a
// janela do e-mail (components/MarcaAssinaturaJanela.vue), todas de verdade; o servidor é de mentira, no
// formato da M-855 (contrato_atendimento_1412.md, seção 2). Só dados FALSOS; nenhuma rede. Trava:
//  - a fileira: Insumos | Marcas x redes sociais | Marcas x sites | Redes sociais | Tipos (mesmo endereço e
//    permissão); o nome no Histórico; Cadastros › Atendimento só com Contas | Zap; /email-padroes leva a
//    /cadastros/marcas;
//  - as colunas: Logo | Marca | Atendimento | Fone / WhatsApp | INPI | Classe | Usuário | Senha | Login |
//    E-mail | Domínio | Dono | Validade domínio | Ativo; Logo e Marca à esquerda; vazio = "—";
//  - Logo: a peça (22px, até 64px, com o fundo do logo); "—" + Trocar sem logo; Tirar só com o próprio; o
//    que a tela faz com o trocou, o tirou e o erro (o PUT e o DELETE são da peça: simbolo-trocar-tirar-m856);
//  - Atendimento: grava na hora; recusado, volta e avisa em vermelho;
//  - Fone / WhatsApp formatado; Login = o `email` de antes; E-mail = a lista, A–Z, sem o Login, cor de link;
//    Domínio = a lista, A–Z;
//  - a caixinha, o Trocar/Tirar e o e-mail não abrem o Editar marca e são só de quem edita marca;
//  - Editar marca: "Login"; a lista E-mail com + Incluir e lixeira (M-874: também na SAC e na Admin, o resto
//    em tests/marcas-sites-m874.cjs); a recusa com a frase do servidor; o campo Domínio (M-874: um só);
//  - a janela do e-mail: título, subtítulo, "De:", a assinatura do servidor, "Sem assinatura: falta …",
//    Copiar assinatura | Copiar HTML | Editar (Empresa, Site, SAC, Admin e + Incluir caixa), Salvar relê a
//    janela e a coluna; Fechar e Esc fecham.
const assert = require('node:assert/strict')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')
const { pecaSimbolo } = require('./simbolo-peca.cjs')

// ---------------------------------------------------------------- módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const slotSo = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() })
const reka = {
  PopoverRoot: slotSo('PopoverRoot'),
  PopoverTrigger: slotSo('PopoverTrigger'),
  PopoverPortal: { name: 'PopoverPortal', setup: () => () => null },
  PopoverContent: slotSo('PopoverContent'),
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
    new Function('exports', 'require', transpile(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
// Componente sem globais do Nuxt (inline).
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: rel, inlineTemplate: true }).content))(requerer, mod, mod.exports)
  return mod.exports.default
}
// Componente com os globais do Nuxt passados à mão: o setup e o desenho compilados à parte.
function compilar(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: rel })
  const tp = compileTemplate({ source: descriptor.template.content, filename: rel, id: rel, compilerOptions: { isTS: true, bindingMetadata: sc.bindings } })
  assert.deepEqual(tp.errors, [])
  const t = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, t, t.exports)
  return { codigo: transpile(sc.content), render: t.exports.render, fonte: ler(rel), tpl: descriptor.template.content }
}
function instanciar(c, globais) {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), c.codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  return { ...mod.exports.default, render: c.render }
}
const PAGINA = compilar('pages/marcas.vue')
const JANELA = compilar('components/MarcaAssinaturaJanela.vue')
const PECAS = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((n) => [n, componente(`components/${n}.vue`)]))
const Button = { name: 'Button', inheritAttrs: false, props: ['size', 'variant', 'disabled'], setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()) }
const Input = {
  name: 'Input',
  inheritAttrs: false,
  props: ['modelValue'],
  emits: ['update:modelValue'],
  setup: (p, { emit, attrs }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }),
}
const Label = { name: 'Label', setup: (_, { slots }) => () => Vue.h('label', slots.default?.()) }

// ---------------------------------------------------------------- o servidor de mentira (M-855)
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { status, data: { detail } })
const LOGO_FIXO = '/api/publico/assinatura/logo.png'
const marca = (id, nome, extra = {}) => ({
  id, nome, slug: nome.toLowerCase(), inpi_status: 'aguardando', usuario: null, has_senha: false, email: null,
  dominio_br: null, dominio: null, dono_dominio: null, dominio_validade: null, classe: null, classes_inpi: [],
  funcao: null, tipo: null, obs: null, ativo: true, sac_fone: null, sac_email: null, has_sac_senha: false,
  whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null, company_id: null,
  empresa_razao_social: null, site: null, has_logo: false, created_at: '2026-12-01', updated_at: '2026-12-01',
  atendimento_sites: true, emails: [], emails_caixa: [], dominios: [], logo_url: LOGO_FIXO, logo_fundo: null, ...extra,
})
// As caixas SAC e Admin de cada marca (a grade de /api/marca-emails).
const CAIXAS = { 'm-uranyx': { sac: 'sac@uranyx.com.br', admin: 'admin@uranyx.com.br' }, 'm-charlots': { sac: null, admin: null } }
// Como o servidor: `caixa` (o sac_email conta como SAC), `envio` (as caixas de envio naquele endereço) e
// `redes` (é o sac_email) — M-874.
function emailsCaixa(m) {
  const c = CAIXAS[m.id] || {}
  const redes = (m.sac_email || '').toLowerCase()
  return m.emails.map((email) => ({
    email,
    caixa: email === c.sac ? 'sac' : email === c.admin ? 'admin' : email === redes ? 'sac' : null,
    envio: ['admin', 'sac'].filter((t) => c[t] === email),
    redes: email === redes,
  }))
}
function marcasDeHoje() {
  const l = [
    marca('m-uranyx', 'uranyx', {
      email: 'assessoriaempresa@uranyx.test', sac_email: 'sac@uranyx.com.br', sac_fone: '11983517003',
      // Contrato (seção 2): a lista vem SEM o Login.
      emails: ['sac@uranyx.com.br', 'admin@uranyx.com.br'],
      dominio_br: 'uranyx.com.br', dominio: 'uranyx.com', dominios: ['uranyx.com.br', 'uranyx.com'],
      company_id: 'c1', empresa_razao_social: 'Uranyx Comércio LTDA', site: 'https://uranyx.com.br',
    }),
    marca('m-charlots', 'charlots', { sac_fone: '11930000710', emails: ['contato@charlots.test'], dominio: 'charlots.test', dominios: ['charlots.test'] }),
    marca('m-7buyers', '7buyers', { atendimento_sites: false, logo_fundo: '#EE1C25' }),
    marca('m-locagil', 'locagil', { logo_url: null }),
  ]
  for (const m of l) m.emails_caixa = emailsCaixa(m)
  return l
}
const EMPRESAS = [
  { id: 'c1', apelido: 'URANYX', razao_social: 'Uranyx Comércio LTDA', cnpj: null },
  { id: 'c2', apelido: 'LOCAGIL', razao_social: 'Locagil Locações LTDA', cnpj: null },
]
const ASSINATURA = (email) => `<table data-sig="${email}"><tr><td><img src="${LOGO_FIXO}"></td><td>E-mail: ${email}</td></tr></table>`

function servidor() {
  const s = { marcas: marcasDeHoje(), chamadas: [], recusas: {}, atrasos: {}, semFlag: false, faltas: { 'm-locagil': ['logotipo', 'fone'], 'm-7buyers': ['fone'] } }
  const achar = (id) => s.marcas.find((m) => m.id === id)
  s.api = async (url, { method = 'GET', body: cru } = {}) => {
    // Como o $fetch: o corpo vai em JSON (nunca o objeto reativo da tela).
    const body = cru === undefined ? undefined : JSON.parse(JSON.stringify(cru))
    s.chamadas.push([method, url, ...(body !== undefined ? [JSON.parse(JSON.stringify(body))] : [])])
    const [caminho, qs] = url.split('?')
    const q = new URLSearchParams(qs || '')
    const r = s.recusas[`${method} ${caminho}`]
    if (r) { delete s.recusas[`${method} ${caminho}`]; throw r }
    const atraso = s.atrasos[`${method} ${caminho}`]
    if (atraso) { delete s.atrasos[`${method} ${caminho}`]; await atraso }
    if (method === 'GET' && caminho === '/api/marcas') {
      const ativo = q.get('ativo') !== 'false'
      // A lista com a caixa de cada e-mail sai do que está gravado agora (como o servidor).
      for (const x of s.marcas) x.emails_caixa = emailsCaixa(x)
      return s.marcas.filter((m) => m.ativo === ativo).sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR')).map((m) => structuredClone(m))
    }
    if (method === 'GET' && caminho === '/api/marcas/empresas') return structuredClone(EMPRESAS)
    if (method === 'POST' && caminho === '/api/marcas') {
      const x = marca(`m-nova-${s.chamadas.length}`, body.nome, { ...body, emails: [], dominios: body.dominios ?? [] })
      x.emails_caixa = emailsCaixa(x)
      s.marcas.push(x)
      return structuredClone(x)
    }
    let m = /^\/api\/marcas\/([^/]+)$/.exec(caminho)
    if (m && method === 'GET') { const x = achar(m[1]); x.emails_caixa = emailsCaixa(x); return structuredClone(x) }
    if (m && method === 'PATCH') {
      const x = achar(m[1])
      if (body.emails) {
        // M-874: a caixa que saiu da lista sai da marca (a linha de /api/marca-emails e o sac_email).
        const c = CAIXAS[x.id]
        for (const t of ['sac', 'admin']) if (c && c[t] && !body.emails.includes(c[t])) c[t] = null
        if (x.sac_email && !body.emails.includes(x.sac_email)) x.sac_email = null
      }
      Object.assign(x, body)
      if (body.company_id !== undefined) x.empresa_razao_social = EMPRESAS.find((e) => e.id === body.company_id)?.razao_social ?? null
      x.emails_caixa = emailsCaixa(x)
      x.updated_at = `v${s.chamadas.length}`
      // O servidor de antes da M-855 ignora o campo e devolve a marca sem ele.
      if (s.semFlag) { const { atendimento_sites: _f, ...sem } = structuredClone(x); return sem }
      return structuredClone(x)
    }
    m = /^\/api\/marca-emails\/([^/]+)\/assinatura$/.exec(caminho)
    if (m && method === 'GET') {
      const x = achar(m[1])
      const email = q.get('email')
      const caixa = (x.emails_caixa.find((e) => e.email === email) || {}).caixa ?? null
      const falta = s.faltas[x.id] || []
      return falta.length ? { html: '', texto: '', caixa, marca: x.nome, falta } : { html: ASSINATURA(email), texto: `E-mail: ${email}`, caixa, marca: x.nome, falta: [] }
    }
    if (method === 'GET' && caminho === '/api/marca-emails') {
      return { tipos: ['sac', 'admin'], rows: s.marcas.filter((x) => CAIXAS[x.id]).map((x) => ({ marca: { id: x.id, nome: x.nome }, emails: { ...CAIXAS[x.id] } })) }
    }
    m = /^\/api\/marca-emails\/([^/]+)$/.exec(caminho)
    if (m && method === 'PUT') {
      const x = achar(m[1])
      const antes = CAIXAS[x.id]
      CAIXAS[x.id] = { sac: body.sac, admin: body.admin }
      // A caixa nova entra na lista E-mail e a antiga FICA (contrato, seção 2).
      void antes
      x.emails = [...new Set([...x.emails, ...[body.sac, body.admin].filter(Boolean)])]
      x.emails_caixa = emailsCaixa(x)
      return { ok: true }
    }
    throw new Error(`api falsa não conhece ${method} ${url}`)
  }
  return s
}

// ---------------------------------------------------------------- montar
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()
const TUDO = { view: true, edit: true, delete: true }

async function montar({ perms = { marcas: TUDO, email_padroes: TUDO } } = {}) {
  // As caixas voltam ao de hoje ANTES do dublê nascer (a lista emails_caixa dele é feita com elas).
  for (const k of Object.keys(CAIXAS)) delete CAIXAS[k]
  Object.assign(CAIXAS, { 'm-uranyx': { sac: 'sac@uranyx.com.br', admin: 'admin@uranyx.com.br' }, 'm-charlots': { sac: null, admin: null } })
  const srv = servidor()
  const copiado = []
  const useCan = (r, a) => Vue.computed(() => !!perms[r]?.[a])
  const pagina = instanciar(PAGINA, {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick, onUnmounted: Vue.onUnmounted,
    definePageMeta: () => {}, useApi: () => ({ api: srv.api }), useCan, confirm: () => true,
  })
  class ClipboardItem { constructor(partes) { this.partes = partes } }
  const navegador = { clipboard: { write: async (itens) => { copiado.push(['item', Object.keys(itens[0].partes)]) }, writeText: async (t) => { copiado.push(['texto', t]) } } }
  const janela = instanciar(JANELA, { useApi: () => ({ api: srv.api }), useCan, navigator: navegador, ClipboardItem })
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(pagina) }) })
  app.config.warnHandler = () => {}
  registrarTopo(app, { user: { role: 'admin', status: 'active' }, rota: '/cadastros/marcas' })
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.component('SimboloTrocarTirar', pecaSimbolo({ api: srv.api }))
  app.component('MarcaAssinaturaJanela', janela)
  app.component('Button', Button)
  app.component('Input', Input)
  app.component('Label', Label)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (alvo, valor) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.value = valor
    no.dispatchEvent(new window.Event(no.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
    await esperar()
  }
  const linha = (nome) => $(`tr[data-marca="${nome}"]`)
  const celula = (nome, c) => linha(nome)?.querySelector(`td[data-coluna="${c}"]`)
  const jan = () => $('[data-janela="assinatura"]')
  const modalAberto = () => [...el.querySelectorAll('h2')].some((h) => /marca$/.test(texto(h)))
  const alerta = () => texto([...el.querySelectorAll('.text-destructive')].find((x) => x.closest('[data-janela]') === null && x.tagName === 'DIV'))
  const novas = (n) => srv.chamadas.slice(n)
  return { el, srv, $, clicar, digitar, linha, celula, jan, modalAberto, alerta, novas, copiado, app }
}

// A montagem serve também ao teste da M-874 (tests/marcas-sites-m874.cjs).
module.exports = { montar, CAIXAS, texto, recusa, esperar, TUDO, PAGINA, JANELA }
if (require.main === module) (async () => {
  // ═══════════════════════════════════════════ 1) a fileira, o endereço, o Histórico
  {
    const mkt = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Marketing')
    assert.deepEqual(mkt.abas.map((t) => t.label), ['Insumos', 'Marcas x redes sociais', 'Marcas x sites', 'Redes sociais', 'Tipos'], 'A–Z')
    const aba = mkt.abas.find((t) => t.label === 'Marcas x sites')
    assert.deepEqual([aba.to, aba.resource, !!aba.adminOnly], ['/cadastros/marcas', 'marcas', false], 'mesmo endereço e permissão')
    assert.ok(!mkt.abas.some((t) => t.label === 'Marcas'), 'sem o nome de antes')
    const atend = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Atendimento')
    assert.deepEqual(atend.abas.map((t) => t.label), ['Contas', 'Zap'], 'Cadastros › Atendimento: só Contas | Zap')
    assert.ok(!nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas).some((t) => t.to === '/email-padroes'), 'a E-mails saiu')
    assert.ok(ler('nuxt.config.ts').includes("    '/email-padroes': { redirect: '/cadastros/marcas' },"), '/email-padroes leva à Marcas x sites')
    assert.throws(() => ler('pages/email-padroes.vue'), /ENOENT/, 'a página E-mails saiu')
    const nomes = ler('../api/app/historico/nomes.py')
    for (const [to, nome] of [['/cadastros/marcas', 'Cadastros › Marketing › Marcas x sites'], ['/marcas', 'Cadastros › Marketing › Marcas x sites'], ['/api/marcas', 'Cadastros › Marketing › Marcas x sites']]) {
      assert.ok(nomes.includes(`    "${to}": "${nome}",`), `nomes.py: ${to}`)
    }
    assert.ok(nomes.includes('    "Cadastros › Marcas": "Cadastros › Marketing › Marcas x sites",'), 'o nome de antes, no filtro do Histórico')
    assert.match(ler('composables/useCan.ts'), /marcas: 'Marcas x sites',/, 'o nome no cadastro de grupos')
    assert.match(PAGINA.fonte, /permission: \{ resource: 'marcas', action: 'view' \}/, 'a permissão de sempre')
  }

  // ═══════════════════════════════════════════ 2) as colunas e as células
  {
    const t = await montar()
    const ths = [...t.el.querySelectorAll('thead th')]
    assert.deepEqual(ths.map(texto), ['', 'Logo', 'Marca', 'Atendimento', 'Fone / WhatsApp', 'INPI', 'Classe', 'Usuário', 'Senha', 'Login', 'E-mail', 'Domínio', 'Dono', 'Validade domínio', 'Ativo'])
    // Logo e Marca à esquerda; o resto no centro (o da .tabela-padrao: 11px negrito no cabeçalho, 12px no corpo).
    assert.deepEqual(ths.filter((th) => th.classList.contains('text-left')).map(texto), ['Logo', 'Marca'])
    assert.ok(!ths.some((th) => th.dataset.coluna === 'dominio_br'), 'sem a coluna Domínio .br')
    assert.ok(t.$('table.tabela-padrao'), 'o cabeçalho de 11px negrito e o corpo de 12px vêm da .tabela-padrao')
    for (const td of t.linha('uranyx').querySelectorAll('td')) {
      if (!['logo', 'nome'].includes(td.dataset.coluna)) assert.ok(!td.classList.contains('text-left'), `${td.dataset.coluna}: no centro`)
    }
    assert.deepEqual([...t.el.querySelectorAll('tr[data-marca]')].map((tr) => tr.dataset.marca), ['7buyers', 'charlots', 'locagil', 'uranyx'])

    // uranyx: Login, E-mail (A–Z, sem o Login, cor de link), Domínio (A–Z), Fone.
    assert.equal(texto(t.celula('uranyx', 'email')), 'assessoriaempresa@uranyx.test', 'Login')
    const botoes = [...t.celula('uranyx', 'emails').querySelectorAll('button[data-acao="email"]')]
    assert.deepEqual(botoes.map(texto), ['admin@uranyx.com.br', 'sac@uranyx.com.br'], 'E-mail: um por linha, A–Z, sem o Login')
    for (const b of botoes) assert.ok(b.classList.contains('text-primary'), 'na cor de link')
    assert.deepEqual([...t.celula('uranyx', 'dominios').querySelectorAll('div')].map(texto), ['uranyx.com', 'uranyx.com.br'], 'Domínio: um por linha, A–Z')
    assert.equal(texto(t.celula('uranyx', 'fone')), '(11) 98351-7003')
    // charlots: o fone formatado; sem Login, "—".
    assert.equal(texto(t.celula('charlots', 'fone')), '(11) 93000-0710')
    assert.equal(texto(t.celula('charlots', 'email')), '—', 'Login vazio')
    // Vazios: "—".
    assert.equal(texto(t.celula('locagil', 'fone')), '—')
    assert.equal(texto(t.celula('locagil', 'emails')), '—')
    assert.equal(texto(t.celula('locagil', 'dominios')), '—')
    // Atendimento: 7buyers desmarcada, as outras marcadas.
    const caixinha = (n) => t.celula(n, 'atendimento').querySelector('input[data-acao="atendimento"]')
    assert.equal(caixinha('7buyers').checked, false, '7buyers desmarcada')
    for (const n of ['charlots', 'locagil', 'uranyx']) assert.equal(caixinha(n).checked, true, n)

    // Logo: a peça. Com o logo da assinatura: imagem + Trocar (sem Tirar: não é o próprio); 22px, até 64px.
    const img = t.celula('uranyx', 'logo').querySelector('img[data-simbolo="imagem"]')
    assert.equal(img.getAttribute('src'), LOGO_FIXO)
    assert.match(img.getAttribute('style'), /height: 22px;.*max-width: 64px;/)
    assert.ok(img.classList.contains('object-contain'))
    assert.equal(texto(t.celula('uranyx', 'logo')), 'Trocar', 'sem logo próprio, sem Tirar')
    // 7buyers: o logo branco no fundo da marca (logo_fundo).
    assert.match(t.celula('7buyers', 'logo').querySelector('img').getAttribute('style'), /background-color: (#EE1C25|rgb\(238, 28, 37\))/i)
    // locagil: sem logo, "—" + Trocar.
    assert.equal(texto(t.celula('locagil', 'logo')), '— Trocar')
    // A peça manda para a rota da M-855, PNG/JPG/GIF até 1 MB.
    const arq = t.celula('locagil', 'logo').querySelector('input[type="file"]')
    assert.equal(arq.getAttribute('accept'), 'image/png,image/jpeg,image/gif,.png,.jpg,.jpeg,.gif')
    assert.match(PAGINA.fonte, /const rotaLogo = \(m: Pick<MarcaOut, 'id'>\) => `\/api\/marcas\/\$\{m\.id\}\/logo`/)
    assert.match(PAGINA.fonte, /maxBytes: 1_048_576,/)

    // ─── Logo: o que a tela faz com o trocou, o tirou e o erro da peça.
    // A peça de verdade emite como emitiria depois do PUT/DELETE (o elemento raiz guarda a instância dela).
    const peca = (n) => t.celula(n, 'logo').querySelector('[data-peca="simbolo-trocar-tirar"]').__vueParentComponent
    // trocou: a MarcaOut nova (has_logo, logo_url com ?v=) muda a linha na hora; Tirar aparece.
    const pecaLocagil = peca('locagil')
    pecaLocagil.emit('trocou', { ...t.srv.marcas.find((m) => m.id === 'm-locagil'), has_logo: true, logo_url: '/api/marcas/m-locagil/logo?v=2' })
    await esperar()
    assert.equal(t.celula('locagil', 'logo').querySelector('img').getAttribute('src'), '/api/marcas/m-locagil/logo?v=2')
    assert.equal(texto(t.celula('locagil', 'logo')), 'Trocar Tirar', 'com logo próprio: Trocar e Tirar')
    // tirou: volta ao que o servidor manda (aqui, sem logo: "—" + Trocar).
    peca('locagil').emit('tirou', { ...t.srv.marcas.find((m) => m.id === 'm-locagil'), has_logo: false, logo_url: null })
    await esperar()
    assert.equal(texto(t.celula('locagil', 'logo')), '— Trocar')
    // erro: em vermelho no alto, com o nome da marca; a linha fica como estava.
    peca('uranyx').emit('erro', 'O logo passa de 1 MB. Envie uma imagem menor.')
    await esperar()
    assert.match(t.alerta(), /^uranyx: O logo passa de 1 MB\. Envie uma imagem menor\.$/)
    assert.equal(t.celula('uranyx', 'logo').querySelector('img').getAttribute('src'), LOGO_FIXO)
    assert.equal(t.modalAberto(), false, 'nada disso abre o Editar marca')

    // ─── Atendimento: grava na hora (só a flag) e não abre o Editar marca.
    let n = t.srv.chamadas.length
    await t.clicar(caixinha('7buyers'))
    assert.deepEqual(t.novas(n), [['PATCH', '/api/marcas/m-7buyers', { atendimento_sites: true }]])
    assert.equal(caixinha('7buyers').checked, true)
    assert.equal(t.modalAberto(), false, 'a caixinha não abre o Editar marca')
    // Recusado: volta ao que era e avisa em vermelho (a frase do servidor).
    t.srv.recusas['PATCH /api/marcas/m-uranyx'] = recusa(403, { code: 'forbidden', mensagem: 'Sem permissão para mudar o Atendimento.' })
    n = t.srv.chamadas.length
    await t.clicar(caixinha('uranyx'))
    assert.deepEqual(t.novas(n), [['PATCH', '/api/marcas/m-uranyx', { atendimento_sites: false }]])
    assert.equal(caixinha('uranyx').checked, true, 'voltou')
    assert.equal(t.alerta(), 'uranyx: Sem permissão para mudar o Atendimento.')
    // Servidor de antes da M-855 (200 sem a flag): não finge que gravou — volta e avisa.
    t.srv.semFlag = true
    await t.clicar(caixinha('locagil'))
    assert.equal(caixinha('locagil').checked, true, 'voltou ao que era (a locagil nasce marcada no dublê)')
    assert.equal(t.alerta(), 'locagil: O servidor ainda não grava o Atendimento da marca; nada mudou.')
    t.srv.semFlag = false

    // ─── O e-mail abre a janela lateral (não o Editar marca).
    n = t.srv.chamadas.length
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="sac@uranyx.com.br"]'))
    assert.equal(t.modalAberto(), false, 'o e-mail não abre o Editar marca')
    const j = t.jan()
    assert.ok(j, 'a janela abriu')
    assert.match(j.className, /fixed inset-y-0 right-0 .*w-\[480px\]/, 'à direita, de cima a baixo, 480px')
    assert.equal(texto(j.querySelector('[data-janela-titulo]')), 'sac@uranyx.com.br')
    assert.equal(texto(j.querySelector('[data-janela-sub]')), 'uranyx · caixa SAC')
    assert.equal(texto(j.querySelector('[data-de]')), 'sac@uranyx.com.br', 'De: <e-mail>')
    assert.deepEqual(t.novas(n), [['GET', '/api/marca-emails/m-uranyx/assinatura?email=sac%40uranyx.com.br']])
    assert.equal(j.querySelector('[data-assinatura] table').dataset.sig, 'sac@uranyx.com.br', 'a assinatura do servidor')
    assert.deepEqual([...j.querySelectorAll('button[data-acao]')].map((b) => b.dataset.acao), ['fechar', 'copiar-assinatura', 'copiar-html', 'editar'])
    // Copiar assinatura (HTML + texto) e Copiar HTML.
    await t.clicar(j.querySelector('[data-acao="copiar-assinatura"]'))
    assert.deepEqual(t.copiado.at(-1), ['item', ['text/html', 'text/plain']])
    await t.clicar(j.querySelector('[data-acao="copiar-html"]'))
    assert.deepEqual(t.copiado.at(-1), ['texto', ASSINATURA('sac@uranyx.com.br')])
    assert.match(texto(j.querySelector('[role="status"]')), /HTML copiado/)
    // Admin: o subtítulo diz a caixa.
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="admin@uranyx.com.br"]'))
    assert.equal(texto(t.jan().querySelector('[data-janela-titulo]')), 'admin@uranyx.com.br')
    assert.equal(texto(t.jan().querySelector('[data-janela-sub]')), 'uranyx · caixa Admin')
    // Fechar.
    await t.clicar(t.jan().querySelector('[data-acao="fechar"]'))
    assert.equal(t.jan(), null)
    // E-mail que não é caixa: só a marca.
    await t.clicar(t.celula('charlots', 'emails').querySelector('[data-email="contato@charlots.test"]'))
    assert.equal(texto(t.jan().querySelector('[data-janela-sub]')), 'charlots')
    // Esc fecha.
    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape' }))
    await esperar()
    assert.equal(t.jan(), null, 'Esc fecha')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 3) "Sem assinatura: falta …" (só o que falta)
  {
    const t = await montar()
    // locagil não tem e-mail na lista: abre pela tela (como o clique faria) para ver a frase.
    t.srv.marcas.find((m) => m.id === 'm-7buyers').emails = ['sac@7buyers.test']
    t.srv.marcas.find((m) => m.id === 'm-locagil').emails = ['sac@locagil.test']
    for (const m of t.srv.marcas) m.emails_caixa = emailsCaixa(m)
    await t.clicar('[data-acao="atualizar"]')
    await t.clicar(t.celula('locagil', 'emails').querySelector('[data-email="sac@locagil.test"]'))
    assert.equal(texto(t.jan().querySelector('[data-aviso="sem-assinatura"]')), 'Sem assinatura: falta o logotipo e o fone no cadastro.')
    assert.ok(t.jan().querySelector('[data-acao="copiar-assinatura"]').disabled, 'sem assinatura, nada a copiar')
    assert.ok(t.jan().querySelector('[data-acao="copiar-html"]').disabled)
    await t.clicar(t.celula('7buyers', 'emails').querySelector('[data-email="sac@7buyers.test"]'))
    assert.equal(texto(t.jan().querySelector('[data-aviso="sem-assinatura"]')), 'Sem assinatura: falta o fone no cadastro.', 'só o que falta')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 4) Editar da janela: Empresa, Site, SAC, Admin, + Incluir caixa
  {
    const t = await montar()
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="sac@uranyx.com.br"]'))
    let n = t.srv.chamadas.length
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    assert.deepEqual(t.novas(n).map(([m, u]) => `${m} ${u}`), ['GET /api/marca-emails', 'GET /api/marcas/empresas'])
    const ed = () => t.jan().querySelector('[data-editar]')
    assert.deepEqual([...ed().querySelectorAll('[data-campo]')].map((x) => x.dataset.campo), ['empresa', 'site', 'sac', 'admin'])
    assert.equal(ed().querySelector('[data-campo="empresa"]').value, 'c1')
    assert.equal(ed().querySelector('[data-campo="site"]').value, 'https://uranyx.com.br')
    assert.equal(ed().querySelector('[data-campo="sac"]').value, 'sac@uranyx.com.br')
    assert.equal(ed().querySelector('[data-campo="admin"]').value, 'admin@uranyx.com.br')
    // Site inválido: avisa e não grava.
    await t.digitar(ed().querySelector('[data-campo="site"]'), 'uranyx.com.br')
    n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    assert.deepEqual(t.novas(n), [], 'site inválido: nada vai')
    assert.match(texto(ed().querySelector('[data-aviso="erro-editar"]')), /http:\/\/ ou https:\/\//)
    // Empresa + Site + SAC + caixa nova: cada gravação no seu dono, só o que mudou.
    await t.digitar(ed().querySelector('[data-campo="site"]'), 'https://www.uranyx.com.br')
    await t.digitar(ed().querySelector('[data-campo="empresa"]'), 'c2')
    await t.digitar(ed().querySelector('[data-campo="sac"]'), 'Atendimento@Uranyx.com.br')
    await t.clicar(ed().querySelector('[data-acao="incluir-caixa"]'))
    await t.digitar(ed().querySelector('[data-campo="caixa-nova"]'), 'vendas@uranyx.com.br')
    n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    const feitas = t.novas(n)
    // A lista E-mail vai ANTES da troca da caixa; M-874: a lista é a do servidor DE AGORA (relida) + a nova.
    assert.deepEqual(feitas.slice(0, 3), [
      ['GET', '/api/marcas/m-uranyx'],
      ['PATCH', '/api/marcas/m-uranyx', { company_id: 'c2', site: 'https://www.uranyx.com.br', emails: ['sac@uranyx.com.br', 'admin@uranyx.com.br', 'vendas@uranyx.com.br'] }],
      ['PUT', '/api/marca-emails/m-uranyx', { sac: 'atendimento@uranyx.com.br', admin: 'admin@uranyx.com.br' }],
    ])
    // Salvou: relê a janela (a assinatura) e a coluna (a lista), uma vez cada.
    assert.deepEqual(feitas.slice(3).map(([m, u]) => `${m} ${u}`).sort(), ['GET /api/marca-emails/m-uranyx/assinatura?email=sac%40uranyx.com.br', 'GET /api/marcas?ativo=true'].sort())
    assert.equal(ed(), null, 'o Editar fecha')
    assert.deepEqual([...t.celula('uranyx', 'emails').querySelectorAll('[data-email]')].map(texto), ['admin@uranyx.com.br', 'atendimento@uranyx.com.br', 'sac@uranyx.com.br', 'vendas@uranyx.com.br'], 'a coluna com a caixa nova (a antiga fica, contrato)')
    // Recusa do servidor: a frase dele, o Editar fica aberto.
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    await t.digitar(ed().querySelector('[data-campo="admin"]'), 'outro@uranyx.com.br')
    t.srv.recusas['PUT /api/marca-emails/m-uranyx'] = recusa(409, { code: 'marca_sem_redes_sociais', mensagem: 'Essa marca não tem conta em Cadastros › Marketing › Marcas x redes sociais' })
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    assert.equal(texto(ed().querySelector('[data-aviso="erro-editar"]')), 'Essa marca não tem conta em Cadastros › Marketing › Marcas x redes sociais')
    // Cancelar fecha sem gravar.
    n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="cancelar"]'))
    assert.equal(ed(), null)
    assert.deepEqual(t.novas(n), [])
    t.app.unmount()
  }
  {
    // Marca sem conta nas redes: sem SAC e Admin, com a frase; Empresa e Site continuam.
    const t = await montar()
    await t.clicar(t.celula('charlots', 'emails').querySelector('[data-email="contato@charlots.test"]'))
    delete CAIXAS['m-charlots']
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    const ed = t.jan().querySelector('[data-editar]')
    assert.deepEqual([...ed.querySelectorAll('[data-campo]')].map((x) => x.dataset.campo), ['empresa', 'site'])
    assert.equal(texto(ed.querySelector('[data-aviso="sem-caixas"]')), 'As caixas SAC e Admin só existem para marca com conta em Cadastros › Marketing › Marcas x redes sociais.')
    t.app.unmount()
  }
  {
    // Quem edita marca mas não as caixas: SAC e Admin desligados (o PUT é do email_padroes:edit).
    const t = await montar({ perms: { marcas: TUDO, email_padroes: { view: true } } })
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="sac@uranyx.com.br"]'))
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    const ed = t.jan().querySelector('[data-editar]')
    assert.ok(ed.querySelector('[data-campo="sac"]').disabled && ed.querySelector('[data-campo="admin"]').disabled)
    t.app.unmount()
  }
  {
    // Só marcas (sem nenhuma do email_padroes): a grade das caixas (que pede email_padroes:view) nem é lida;
    // SAC e Admin vêm da lista da marca, só para ver, sem aviso de "Sem permissão".
    const t = await montar({ perms: { marcas: TUDO } })
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="sac@uranyx.com.br"]'))
    const n = t.srv.chamadas.length
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    assert.ok(!t.novas(n).some(([m, u]) => m === 'GET' && u === '/api/marca-emails'), 'não lê a grade das caixas')
    const ed = t.jan().querySelector('[data-editar]')
    assert.equal(ed.querySelector('[data-campo="sac"]').value, 'sac@uranyx.com.br')
    assert.equal(ed.querySelector('[data-campo="admin"]').value, 'admin@uranyx.com.br')
    assert.ok(ed.querySelector('[data-campo="sac"]').disabled && ed.querySelector('[data-campo="admin"]').disabled)
    assert.equal(ed.querySelector('[data-aviso="sem-caixas"]'), null)
    t.app.unmount()
  }
  {
    // A revisão: (a) clicar noutro e-mail durante o Salvar não muda o destino; (b) o PATCH grava e só o PUT
    // falha → diz o que ficou; (c) o "+ Incluir caixa" não aceita o Login.
    const t = await montar()
    const ed = () => t.jan().querySelector('[data-editar]')
    await t.clicar(t.celula('uranyx', 'emails').querySelector('[data-email="sac@uranyx.com.br"]'))
    await t.clicar(t.jan().querySelector('[data-acao="editar"]'))
    await t.clicar(ed().querySelector('[data-acao="incluir-caixa"]'))
    await t.digitar(ed().querySelector('[data-campo="caixa-nova"]'), 'AssessoriaEmpresa@uranyx.test')
    let n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    assert.deepEqual(t.novas(n), [], '(c) o Login: nada vai')
    assert.equal(texto(ed().querySelector('[data-aviso="erro-editar"]')), 'Esse é o Login: ele não entra na lista E-mail.')
    // (b)
    await t.digitar(ed().querySelector('[data-campo="caixa-nova"]'), 'compras@uranyx.com.br')
    await t.digitar(ed().querySelector('[data-campo="admin"]'), 'diretoria@uranyx.com.br')
    t.srv.recusas['PUT /api/marca-emails/m-uranyx'] = recusa(422, { code: 'email_invalido', mensagem: 'E-mail inválido.' })
    n = t.srv.chamadas.length
    await t.clicar(ed().querySelector('[data-acao="salvar"]'))
    assert.deepEqual(t.novas(n).slice(0, 3).map(([m, u]) => `${m} ${u}`), ['GET /api/marcas/m-uranyx', 'PATCH /api/marcas/m-uranyx', 'PUT /api/marca-emails/m-uranyx'])
    assert.equal(texto(ed().querySelector('[data-aviso="erro-editar"]')), 'A marca foi salva, mas as caixas SAC e Admin não: E-mail inválido.')
    // (a) o PATCH demora; no meio, a pessoa clica num e-mail da charlots: o PUT continua sendo da uranyx.
    let soltar
    t.srv.atrasos['PATCH /api/marcas/m-uranyx'] = new Promise((r) => { soltar = r })
    await t.digitar(ed().querySelector('[data-campo="caixa-nova"]'), 'loja@uranyx.com.br')
    n = t.srv.chamadas.length
    ed().querySelector('[data-acao="salvar"]').click()
    await t.clicar(t.celula('charlots', 'emails').querySelector('[data-email="contato@charlots.test"]'))
    soltar()
    await esperar()
    const puts = t.novas(n).filter(([m]) => m === 'PUT')
    assert.deepEqual(puts.map(([, u]) => u), ['/api/marca-emails/m-uranyx'], 'o PUT foi para a marca do Salvar, nunca para a charlots')
    assert.equal(CAIXAS['m-charlots'].admin, null, 'a charlots não ganhou as caixas da uranyx')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 5) Editar marca: Login, a lista E-mail, os domínios
  {
    const t = await montar()
    await t.clicar(t.linha('uranyx').querySelector('td[data-coluna="nome"]'))
    assert.equal(t.modalAberto(), true, 'a linha abre o Editar marca')
    const login = t.$('[data-campo="login"]')
    assert.equal(login.value, 'assessoriaempresa@uranyx.test')
    assert.equal(texto(login.parentElement.querySelector('label')), 'Login', '"E-mail" virou "Login"')
    const lista = () => [...t.$('[data-campo="emails"]').querySelectorAll('[data-email]')]
    assert.deepEqual(lista().map((x) => x.dataset.email), ['admin@uranyx.com.br', 'sac@uranyx.com.br'], 'A–Z, sem o Login')
    assert.deepEqual(lista().map((x) => !!x.querySelector('[data-acao="tirar-email"]')), [true, true], 'M-874: SAC e Admin com lixeira')
    // + Incluir: valida, não aceita o Login nem repetido.
    const novo = () => t.$('[data-campo="novo-email"]')
    const incluir = async (v) => { await t.digitar(novo(), v); await t.clicar('[data-acao="incluir-email"]') }
    const erroLista = () => texto(t.$('[data-campo="emails"] p.text-red-500'))
    await incluir('nao-e-email')
    assert.equal(erroLista(), 'E-mail inválido.')
    await incluir('assessoriaempresa@uranyx.test')
    assert.equal(erroLista(), 'Esse é o Login: ele não entra na lista E-mail.')
    await incluir('SAC@uranyx.com.br')
    assert.equal(erroLista(), 'Esse e-mail já está na lista.')
    await incluir('Compras@Uranyx.com.br')
    assert.deepEqual(lista().map((x) => x.dataset.email), ['admin@uranyx.com.br', 'compras@uranyx.com.br', 'sac@uranyx.com.br'])
    assert.ok(lista()[1].querySelector('[data-acao="tirar-email"]'), 'o incluído tem lixeira')
    // M-874: um campo Domínio só, com a lista inteira (A–Z, "; "); o Salvar grava a lista do campo.
    const rotulos = [...t.$('[data-campo="dominios"]').closest('.grid').querySelectorAll('label')].map(texto)
    assert.deepEqual(rotulos.filter((r) => r.startsWith('Domínio')), ['Domínio'], 'sem o "Domínio .br"')
    const dom = t.$('[data-campo="dominios"]')
    assert.equal(dom.value, 'uranyx.com; uranyx.com.br')
    await t.digitar(dom, 'uranyx.com.br; Uranyx.net')
    let n = t.srv.chamadas.length
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    const patch = t.novas(n).find(([m]) => m === 'PATCH')
    assert.deepEqual(patch[2].emails, ['admin@uranyx.com.br', 'compras@uranyx.com.br', 'sac@uranyx.com.br'], 'a lista inteira')
    assert.deepEqual(patch[2].dominios, ['uranyx.com.br', 'uranyx.net'], 'a lista do campo')
    assert.ok(!('dominio' in patch[2]) && !('dominio_br' in patch[2]), 'as colunas antigas não vão')
    assert.equal(t.modalAberto(), false)
    assert.deepEqual([...t.celula('uranyx', 'dominios').querySelectorAll('div')].map(texto), ['uranyx.com.br', 'uranyx.net'])
    assert.deepEqual([...t.celula('uranyx', 'emails').querySelectorAll('[data-email]')].map(texto), ['admin@uranyx.com.br', 'compras@uranyx.com.br', 'sac@uranyx.com.br'])
    // Sem mudar nada: nem a lista nem os domínios vão.
    await t.clicar(t.linha('charlots').querySelector('td[data-coluna="nome"]'))
    n = t.srv.chamadas.length
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    const [p2] = t.novas(n)
    assert.equal(p2[0], 'PATCH', 'sem mudança na lista, nem relê')
    assert.ok(!('emails' in p2[2]) && !('dominios' in p2[2]), 'sem mudança, a lista não vai')
    // Tirar o e-mail que não é caixa: vai a lista sem ele.
    await t.clicar(t.linha('charlots').querySelector('td[data-coluna="nome"]'))
    assert.ok(lista()[0].querySelector('[data-acao="tirar-email"]'), 'e-mail comum com lixeira')
    await t.clicar(lista()[0].querySelector('[data-acao="tirar-email"]'))
    assert.equal(texto(t.$('[data-campo="emails"] p')), 'nenhum e-mail')
    n = t.srv.chamadas.length
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    assert.deepEqual(t.novas(n).find(([m]) => m === 'PATCH')[2].emails, [])
    // A recusa do servidor: a frase dele no Editar marca.
    await t.clicar(t.linha('uranyx').querySelector('td[data-coluna="nome"]'))
    t.srv.recusas['PATCH /api/marcas/m-uranyx'] = recusa(409, { code: 'marca_slug_conflict', mensagem: 'Já existe uma marca com esse nome.' })
    await incluir('outro@uranyx.com.br')
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'Salvar'))
    assert.match(t.el.textContent, /erro: Já existe uma marca com esse nome\./)
    assert.equal(t.modalAberto(), true, 'o Editar fica aberto')
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 6) quem só vê
  {
    const t = await montar({ perms: { marcas: { view: true }, email_padroes: { view: true } } })
    assert.equal(t.el.querySelectorAll('[data-acao="email"]').length, 0, 'e-mail sem clique')
    assert.deepEqual([...t.celula('uranyx', 'emails').querySelectorAll('[data-email]')].map(texto), ['admin@uranyx.com.br', 'sac@uranyx.com.br'], 'mas aparece')
    assert.ok([...t.el.querySelectorAll('input[data-acao="atendimento"]')].every((c) => c.disabled), 'a caixinha desligada')
    assert.equal(t.el.querySelectorAll('[data-acao="trocar"], [data-acao="tirar"]').length, 0, 'sem Trocar e Tirar')
    assert.equal(t.celula('uranyx', 'logo').querySelector('img').getAttribute('src'), LOGO_FIXO, 'o logo aparece')
    const n = t.srv.chamadas.length
    await t.clicar(t.celula('uranyx', 'atendimento').querySelector('input'))
    assert.deepEqual(t.novas(n), [], 'nada grava')
    assert.equal(t.jan(), null)
    t.app.unmount()
  }

  // ═══════════════════════════════════════════ 7) o código: nenhuma das três abre o Editar marca
  {
    const tpl = PAGINA.tpl
    for (const c of ['logo', 'atendimento', 'emails']) assert.match(tpl, new RegExp(`data-coluna="${c}" @click\\.stop`), `${c}: o clique não sobe para a linha`)
    assert.match(PAGINA.fonte, /function abrirEmail\(row: MarcaOut, e: EmailDaMarca\) \{\s*if \(!canEdit\.value\) return/)
    assert.match(PAGINA.fonte, /async function alternarAtendimento\(row: MarcaOut\) \{\s*if \(!canEdit\.value/)
    assert.match(JANELA.fonte, /const podeMarca = useCan\('marcas', 'edit'\)\nconst podeCaixas = useCan\('email_padroes', 'edit'\)/)
  }

  console.log('marcas-sites-m857: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
