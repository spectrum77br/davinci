// Run from apps/web: node tests/companies-minusculas-m1123.cjs
// M-1123 (19/12/2026, pedido do dono: "Pode colocar tudo em letra minúscula até no cadastro de
// empresas"). As páginas de VERDADE (pages/companies/index.vue e pages/companies/[id].vue) são
// compiladas e montadas num DOM do jsdom, com um DUBLÊ do servidor (nenhuma rede, nenhuma empresa
// real). O que se garante:
//  (a) a tabela de Empresas e os cartões do celular em minúsculas só na exibição: o corpo da
//      tabela (não o cabeçalho), o campo aberto para editar fica como está gravado;
//  (b) Nova empresa: o apelido vira minúscula ao digitar ("ATLAS" → "atlas") e vai com
//      trim().toLowerCase(); a razão social vai como foi digitada;
//  (c) a célula da conta: abre com o texto gravado, vira minúscula ao digitar e grava em
//      minúsculas; a célula da razão social aberta mostra o texto gravado e grava como está;
//  (d) a ficha: título em minúsculas, o apelido vira minúscula ao digitar, vai com
//      trim().toLowerCase() e, depois de salvar, mostra o nome que o servidor devolveu.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// As globais do Nuxt que as páginas usam (auto-import), trocadas a cada montagem.
const G = {}
const NOMES_GLOBAIS = ['definePageMeta', 'useApi', 'useSenhaExtra', 'useCan', 'useIsAdmin', 'useRoute', 'onMounted', 'onBeforeUnmount']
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
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
}
const { comp: Lista, fonte: fonteLista, descriptor: dLista } = componente('../pages/companies/index.vue')
const { comp: Ficha, descriptor: dFicha } = componente('../pages/companies/[id].vue')
const tplLista = dLista.template.content
const tplFicha = dFicha.template.content
const estiloLista = dLista.styles.map((s) => s.content).join('\n')

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // (a) Minúsculas no CORPO da tabela, não no cabeçalho.
  assert.match(tplLista, /<tbody class="empresas-minusculas">\s*<tr v-for="row in filteredRows"/)
  assert.doesNotMatch(tplLista, /<thead[^>]*(lowercase|minusculas)/)
  assert.match(estiloLista, /\.empresas-minusculas,\s*\.registry-card :is\(h2, p\),\s*\.registry-card-data dd,\s*\.registry-card \[aria-label="Contas da empresa"\] > span \{ text-transform: lowercase; \}/)
  // O campo aberto para editar mostra o texto como está gravado.
  assert.match(estiloLista, /\.empresas-minusculas :is\(input, textarea, select\):not\(\.uppercase\) \{ text-transform: none; \}/)
  // A UF aberta para editar continua em maiúsculas (classe uppercase do campo): a regra acima não a pega.
  // Os rótulos do cartão (dt) e os botões ficam como estão.
  assert.doesNotMatch(estiloLista, /registry-card-data dt \{[^}]*text-transform/)
  // (d) O título da ficha em minúsculas (só na exibição).
  assert.match(tplFicha, /<h1 class="text-2xl font-semibold lowercase" data-titulo-ficha>\{\{ company\.apelido \}\}<\/h1>/)
  // Nenhum texto novo cita o sistema de hoje.
  assert.doesNotMatch(fonteLista.split('\n').filter((l) => /M-1123/.test(l)).join('\n'), /bling/i)
}

// ═══════════════════════════════════════════════ o dublê do servidor
const MKS = ['ml', 'shopee', 'amazon', 'aliexpress', 'temu', 'tiktok', 'shein', 'magalu', 'carrefour', 'netshoes', 'site']
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
function empresa(n, apelido, extra = {}) {
  return {
    id: uuid(n), razao_social: `${apelido.trim().toUpperCase()} COMERCIO LTDA`, apelido, responsavel_id: null, responsavel_nome: null,
    uf: 'SP', cnpj: null, inscricao_estadual: null, site_url: null, operacao: 'Revenda', contabilidade: 'Escritório Central',
    percentual_servico: null, ip: null, ip_adspower: null, ip_adspower_em: null, ip_adspower_erro: null,
    proxy_configurado: false, obs: null, enabled_marketplaces: [...MKS], created_at: '', updated_at: '', ...extra,
  }
}
// O servidor de verdade grava o apelido com strip().lower() (schemas/companies.py).
const comoOServidor = (corpo) => (typeof corpo.apelido === 'string' ? { ...corpo, apelido: corpo.apelido.trim().toLowerCase() } : corpo)
function dubleServidor() {
  let seq = 100
  // "VR " (com espaço no fim) e "ATLAS": gravadas assim antes da migração 0714.
  const banco = { empresas: [empresa(1, 'ATLAS'), empresa(2, 'VR '), empresa(3, 'dream 2'), empresa(4, 'kia')] }
  const calls = []
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined })
    if (url === '/api/companies/grid' && method === 'GET') {
      const rows = [...banco.empresas].sort((a, b) => a.apelido.localeCompare(b.apelido)).map((c) => ({
        company: structuredClone(c), stores: Object.fromEntries(MKS.map((mk) => [mk, null])), certificado: null,
      }))
      return { marketplaces: MKS, rows }
    }
    if (url === '/api/pricing/store-info') return []
    if (url === '/api/integrations') return []
    if (url === '/api/companies' && method === 'POST') {
      const c = empresa(++seq, comoOServidor(opts.body).apelido, { razao_social: opts.body.razao_social })
      banco.empresas.push(c)
      return structuredClone(c)
    }
    const cert = /^\/api\/companies\/([^/]+)\/certificates$/.exec(url)
    if (cert) return []
    const m = /^\/api\/companies\/([^/]+)$/.exec(url)
    if (m && method === 'PATCH') {
      const c = banco.empresas.find((x) => x.id === m[1])
      Object.assign(c, comoOServidor(opts.body))
      return structuredClone(c)
    }
    if (m && method === 'GET') {
      return { ...structuredClone(banco.empresas.find((x) => x.id === m[1])), stores: [] }
    }
    throw new Error(`chamada inesperada: ${method} ${url}`)
  }
  return { api, calls, banco }
}

// ═══════════════════════════════════════════════ a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

function montar(Pagina, { servidor = dubleServidor(), params = {} } = {}) {
  const token = Vue.ref('chave-de-teste')
  G.definePageMeta = () => {}
  G.useApi = () => ({ api: servidor.api })
  G.useRoute = () => ({ params, query: {} })
  G.useSenhaExtra = () => ({
    token,
    headers: () => (token.value ? { 'X-Empresas-Token': token.value } : {}),
    eTravamento: (e) => e?.statusCode === 401,
    trancar: () => { token.value = null },
    iniciar: () => !!token.value,
  })
  G.useCan = () => Vue.computed(() => true)
  G.useIsAdmin = () => Vue.computed(() => true)
  G.onMounted = Vue.onMounted
  G.onBeforeUnmount = Vue.onBeforeUnmount

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Pagina)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.component('CadastrosTopo', {
    setup: (_, { slots }) => () => Vue.h('div', [slots.default?.(), slots.barra ? Vue.h('div', { 'data-cadastros-barra': '' }, slots.barra()) : null]),
  })
  app.component('SenhaExtraTrava', { render: () => Vue.h('div', { 'data-trava': '' }) })
  app.component('IpCelularPainel', { render: () => null })
  app.component('IntegrationFormModal', { render: () => null })
  app.component('NuxtLink', {
    inheritAttrs: false,
    props: ['to'],
    setup: (p, { slots, attrs }) => () => Vue.h('a', { ...attrs, href: p.to, onClick: (e) => { e.preventDefault(); attrs.onClick?.(e) } }, slots.default?.()),
  })
  app.component('Button', {
    inheritAttrs: false,
    props: ['size', 'variant', 'disabled'],
    setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()),
  })
  // Como o components/ui/input/Input.vue: o v-model de dentro primeiro, depois o @input de quem usa
  // (o atributo cai no <input> de verdade).
  app.component('Input', {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', {
      ...attrs,
      value: p.modelValue ?? '',
      onInput: (e) => { emit('update:modelValue', e.target.value); attrs.onInput?.(e) },
    }),
  })
  app.component('Label', { setup: (_, { slots }) => () => Vue.h('label', slots.default?.()) })
  app.mount(el)

  const $ = (s) => el.querySelector(s)
  const clicar = async (no) => { assert.ok(no); no.click(); await esperar() }
  const digitar = async (no, valor) => {
    no.value = valor
    no.setSelectionRange(valor.length, valor.length)
    no.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
  }
  const enter = async (no) => {
    no.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
  }
  const linhaDe = (apelido) => [...el.querySelectorAll('.companies-table tbody tr')].find((tr) => texto(tr.querySelector('[data-abrir-empresa]')) === apelido)
  return { el, $, clicar, digitar, enter, linhaDe, servidor, fechar: () => { app.unmount(); el.remove() } }
}

;(async () => {
  // ─────────────── (a) a tabela: corpo em minúsculas, cabeçalho como está; (b) Nova empresa
  {
    const t = montar(Lista)
    await esperar()
    const tabela = t.$('.companies-table table')
    assert.equal(tabela.querySelector('tbody').className, 'empresas-minusculas')
    assert.equal(tabela.querySelector('thead').className.includes('minusculas'), false)
    assert.deepEqual([...tabela.querySelectorAll('thead th')].slice(1, 3).map(texto), ['Empresa', 'UF'], 'o cabeçalho fica como está')
    // O texto continua como veio do servidor (a troca é só na exibição, pelo CSS).
    assert.ok(t.linhaDe('ATLAS'))
    // Os cartões do celular: a mesma regra (as classes que o CSS pega).
    const cartao = t.$('.company-cards article.registry-card')
    assert.ok(cartao.querySelector('h2') && cartao.querySelector('.registry-card-data dd'))

    // (b) Nova empresa: "ATLAS" vira "atlas" ao digitar; vai sem espaço nas pontas.
    await t.clicar(t.$('[data-acao="incluir"]'))
    const dlg = t.$('[aria-labelledby="new-company-title"]')
    assert.ok(dlg, 'a janela Nova empresa')
    const [razao, apelido] = dlg.querySelectorAll('input')
    assert.ok(apelido.hasAttribute('data-novo-apelido'))
    await t.digitar(razao, 'ATLAS NOVA COMERCIO LTDA')
    await t.digitar(apelido, 'ATLAS')
    assert.equal(apelido.value, 'atlas', 'minúscula ao digitar')
    assert.equal(apelido.selectionStart, 5, 'o cursor fica no mesmo lugar')
    await t.digitar(apelido, ' Atlas 3 ')
    assert.equal(apelido.value, ' atlas 3 ')
    await t.clicar([...dlg.querySelectorAll('button')].find((b) => texto(b) === 'Criar'))
    const criada = t.servidor.calls.find((c) => c.url === '/api/companies' && c.method === 'POST')
    assert.deepEqual(criada.body, { razao_social: 'ATLAS NOVA COMERCIO LTDA', apelido: 'atlas 3' }, 'a razão social vai como foi digitada')
    assert.ok(t.linhaDe('atlas 3'), 'a linha nova com o nome gravado')
    t.fechar()
  }

  // ─────────────── (c) a célula da conta e a da razão social
  {
    const t = montar(Lista)
    await esperar()
    // A conta "VR " (gravada com espaço e maiúscula antes da 0714): o campo aberto mostra o gravado.
    const tdConta = t.linhaDe('VR').querySelector('[data-abrir-empresa]').closest('td')
    await t.clicar(tdConta)
    let campo = tdConta.querySelector('input[data-campo-apelido]')
    assert.ok(campo, 'a célula da conta abriu')
    assert.equal(campo.value, 'VR ', 'o campo aberto mostra o texto como está gravado')
    await t.digitar(campo, 'VR')
    assert.equal(campo.value, 'vr', 'minúscula ao digitar')
    await t.enter(campo)
    const patches = () => t.servidor.calls.filter((c) => c.method === 'PATCH').map((c) => [c.url, c.body])
    assert.deepEqual(patches(), [[`/api/companies/${uuid(2)}`, { apelido: 'vr' }]])
    assert.ok(t.linhaDe('vr'), 'a linha mostra o nome que o servidor gravou')

    // A conta "ATLAS" editada para "ATLAS" de novo: vai "atlas" (diferente do gravado, grava).
    const tdAtlas = t.linhaDe('ATLAS').querySelector('[data-abrir-empresa]').closest('td')
    await t.clicar(tdAtlas)
    campo = tdAtlas.querySelector('input[data-campo-apelido]')
    await t.digitar(campo, 'ATLAS')
    await t.enter(campo)
    assert.deepEqual(patches().at(-1), [`/api/companies/${uuid(1)}`, { apelido: 'atlas' }])

    // A razão social: o campo aberto mostra o texto gravado (com maiúsculas) e grava como está.
    const tdRazao = t.linhaDe('dream 2').querySelector('.company-name').closest('td')
    await t.clicar(tdRazao)
    const razao = tdRazao.querySelector('input')
    assert.equal(razao.value, 'DREAM 2 COMERCIO LTDA', 'a razão social aberta mostra o texto gravado')
    assert.equal(razao.hasAttribute('data-campo-apelido'), false)
    await t.digitar(razao, 'DREAM 2 COMERCIO EIRELI')
    assert.equal(razao.value, 'DREAM 2 COMERCIO EIRELI', 'a razão social não vira minúscula')
    await t.enter(razao)
    assert.deepEqual(patches().at(-1), [`/api/companies/${uuid(3)}`, { razao_social: 'DREAM 2 COMERCIO EIRELI' }])
    t.fechar()
  }

  // ─────────────── (d) a ficha
  {
    const t = montar(Ficha, { params: { id: uuid(4) } })
    await esperar()
    const titulo = t.$('[data-titulo-ficha]')
    assert.equal(texto(titulo), 'kia')
    assert.match(titulo.className, /\blowercase\b/, 'o título da ficha em minúsculas')
    const campo = t.$('input[data-campo-apelido]')
    assert.equal(campo.value, 'kia')
    await t.digitar(campo, 'KIA Fiore ')
    assert.equal(campo.value, 'kia fiore ', 'minúscula ao digitar')
    assert.equal(texto(t.$('[data-titulo-ficha]')), 'kia fiore')
    await t.clicar([...t.el.querySelectorAll('button')].find((b) => texto(b) === 'salvar'))
    const patch = t.servidor.calls.find((c) => c.method === 'PATCH')
    assert.equal(patch.body.apelido, 'kia fiore', 'vai com trim().toLowerCase()')
    assert.equal(patch.body.razao_social, 'KIA COMERCIO LTDA', 'a razão social vai como está')
    assert.equal(t.$('input[data-campo-apelido]').value, 'kia fiore', 'depois de salvar, o nome que o servidor devolveu')
    t.fechar()
  }

  console.log('companies-minusculas-m1123: ok')
})().catch((e) => { console.error(e); process.exit(1) })
