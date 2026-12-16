// Run from apps/web: node tests/quem-fez-nome-m954.cjs
// M-954 (15/12/2026, pedido do dono): "as alterações do sistema, que aparecia o e-mail do usuário,
// agora aparece o nome do usuário". Nenhuma tela mostra o e-mail de um usuário do DaVinci; sem nome
// no cadastro, "—". As regras de acesso que comparam o e-mail (auth.user.email) ficam como estão.
//
// Monta de verdade, com pessoas inventadas: o rodapé do menu, "Aguardando aprovação", Configurações ›
// Conta, Tarefas, Margem (histórico) e Nova integração. E varre o código das telas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' })
for (const n of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame', 'localStorage']) {
  if (window[n] !== undefined) globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (p) => path.resolve(__dirname, '..', p)
const ler = (p) => fs.readFileSync(web(p), 'utf8')
const cjs = (src) => ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText.replaceAll('import.meta.client', 'false').replaceAll('import.meta.server', 'false')

const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
  if (!m) return nome.startsWith('~/') || nome.endsWith('.vue') ? { __esModule: true, default: { render: () => null } } : require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    libs.set(nome, exp)
    new Function('exports', 'require', cjs(ler(`${m[1]}/${m[2]}.ts`)))(exp, requerer)
  }
  return libs.get(nome)
}

let G = null // a pessoa logada e o servidor de mentira de cada montagem
const AUTO = {
  ...Object.fromEntries(['ref', 'computed', 'reactive', 'watch', 'watchEffect', 'nextTick', 'onMounted', 'onBeforeUnmount', 'onUnmounted', 'onScopeDispose', 'toRef'].map((n) => [n, Vue[n]])),
  definePageMeta: () => {}, navigateTo: async () => {}, useCan: () => Vue.computed(() => true),
  useRoute: () => ({ path: '/', query: {}, params: {} }), useRouter: () => ({ replace() {}, push() {} }),
  useRuntimeConfig: () => ({ public: { enableMarketing: true } }),
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useAuthStore: () => ({ user: G.user, isAdmin: G.user?.role === 'admin', logout: async () => {} }),
  useToasts: () => ({ error() {}, success() {}, warning() {}, info() {} }),
  useState: (_k, ini) => Vue.ref(ini?.()),
}
function componente(p) {
  const { descriptor, errors } = parse(ler(p), { filename: p })
  assert.deepEqual(errors, [], p)
  const { content, bindings } = compileScript(descriptor, { id: path.basename(p), inlineTemplate: true })
  const nomes = Object.keys(AUTO).filter((n) => !bindings?.[n])
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, cjs(content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return mod.exports.default
}
const caixote = (tag) => ({ setup: (_p, { slots, attrs }) => () => Vue.h(tag, attrs, slots.default?.()) })
const STUBS = {
  ...Object.fromEntries(['Card', 'CardHeader', 'CardTitle', 'CardDescription', 'CardContent', 'CardFooter', 'Label', 'CadastrosTopo', 'Dialog', 'DialogContent', 'DialogHeader', 'DialogTitle', 'DialogDescription', 'DialogFooter', 'DialogScrollContent', 'Teleport', 'Transition'].map((n) => [n, caixote('div')])),
  NuxtLink: caixote('a'),
  Button: caixote('button'),
  // A caixa de verdade: ela só mostra o `model-value`; com `:value` o Nome da Conta saía vazio.
  Input: componente('components/ui/input/Input.vue'),
  ...Object.fromEntries(['RouteTabs', 'EmptyState', 'SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'PlatformIcon', 'Switch', 'Tooltip', 'Skeleton'].map((n) => [n, { render: () => null }])),
}
async function montar(p, user, { api = async () => ({}), props = {}, depois } = {}) {
  G = { user, api }
  const comp = componente(p)
  const el = document.createElement('div')
  document.body.appendChild(el)
  const estado = Vue.reactive({ ...props })
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp, { ...estado }) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  const esperar = async () => { for (let i = 0; i < 8; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }
  await esperar()
  if (depois) { await depois(el, estado); await esperar() }
  const campos = [...el.querySelectorAll('input')].flatMap((i) => [i.value, i.getAttribute('placeholder') || ''])
  const out = { el, texto: el.textContent.replace(/\s+/g, ' ').trim(), campos, html: el.innerHTML, fechar: () => { app.unmount(); el.remove() } }
  assert.ok(!`${out.texto} ${campos.join(' ')} ${out.html}`.includes('@'), `${p}: nenhum e-mail na tela`)
  return out
}

const ANA = { id: 'p-ana', role: 'admin', status: 'active', name: ' Ana Inventada ', email: 'ana@teste.invalid', permissions: {} }
const SEM = { ...ANA, id: 'p-sem', name: null, email: 'sem.nome@teste.invalid' }

;(async () => {
  // 1. O rodapé do menu: só o nome, numa linha.
  for (const [u, nome] of [[ANA, 'Ana Inventada'], [SEM, '—'], [{ ...SEM, name: '  ' }, '—']]) {
    const t = await montar('components/AppSidebar.vue', u, { api: async () => ({ count: 0 }) })
    const conta = t.el.querySelector('.sidebar-account')
    assert.equal(conta.textContent.trim(), nome)
    assert.equal(conta.children.length, 1, 'sem a 2ª linha')
    t.fechar()
  }
  // 3. Aguardando aprovação.
  for (const [u, nome] of [[ANA, 'Ana Inventada'], [SEM, '—']]) {
    const t = await montar('pages/pending-approval.vue', u)
    assert.equal(t.el.querySelector('p').textContent, nome)
    t.fechar()
  }
  // 4. Configurações › Conta: só o campo Nome.
  for (const [u, nome] of [[ANA, 'Ana Inventada'], [SEM, '—']]) {
    const t = await montar('pages/configuracoes.vue', u, {
      depois: (el) => [...el.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Conta').click(),
    })
    const conta = [...t.el.querySelectorAll('section')].find((s) => s.querySelector('h2')?.textContent === 'Conta')
    assert.ok(conta, 'a seção Conta abriu')
    assert.deepEqual([...conta.querySelectorAll('input')].map((i) => i.value), [nome])
    assert.ok(!/e-?mail/i.test(conta.textContent), 'sem o campo E-mail')
    t.fechar()
  }
  // 5. Tarefas: o filtro, a lista, o cartão do celular e os 3 seletores.
  {
    const linha = (id, nome) => ({ id, responsavel_id: id, responsavel_name: nome, data_inicio: '2026-12-01', data_conclusao: null, tarefa: `tarefa ${id}`, observacao: null, created_by: null, created_at: '2026-12-01T12:00:00Z', updated_at: '2026-12-01T12:00:00Z' })
    const t = await montar('pages/tarefas.vue', ANA, {
      api: async (url) => {
        if (url === '/api/tarefas') return [linha('p-ana', 'Ana Inventada'), linha('p-sem', '—')]
        if (url.startsWith('/api/users')) return { items: [ANA, SEM] }
        return []
      },
    })
    const filtro = t.el.querySelector('[data-filtro="responsavel"]')
    assert.deepEqual([...filtro.options].map((o) => o.textContent), ['Todos responsáveis', 'Ana Inventada', '—'])
    assert.match(t.texto, /Ana Inventada/)
    t.fechar()
    const fonte = ler('pages/tarefas.vue')
    assert.equal(fonte.match(/<option v-for="u in users" :key="u\.id" :value="u\.id">\{\{ userLabel\(u\) \}\}<\/option>/g).length, 4, 'filtro, Nova, Editar e Conector: a mesma função')
    assert.doesNotMatch(fonte, /responsavel_email|u\.email/)
  }
  // 6. /margem-audit.
  {
    const item = (id, quem, nome) => ({ id, created_at: '2026-12-01T12:00:00Z', acao: 'situacao', pedido_bling: `9${id}`, bling_id: null, sku: null, valor_antigo: 'a', valor_novo: 'b', origem: 'margens', mudado_por: quem, mudado_por_nome: nome })
    const t = await montar('pages/margem-audit.vue', ANA, {
      api: async () => ({ items: [item('1', 'p-ana', 'Ana Inventada'), item('2', '11111111-2222', null), item('3', null, null)], total: 3, limit: 50, offset: 0 }),
    })
    assert.match(t.texto, /Ana Inventada/)
    assert.match(t.texto, /sistema/)
    assert.doesNotMatch(t.texto, /11111111/, 'sem nome: "—", não o começo do id')
    t.fechar()
  }
  // 7. Nova integração: o campo vem com o nome da pessoa; sem nome, vazio (o "—" não vira nome de loja).
  for (const [u, nome] of [[ANA, 'Ana Inventada'], [SEM, '']]) {
    const t = await montar('components/IntegrationFormModal.vue', u, {
      props: { open: false, stores: [], companies: [] }, api: async () => [],
      depois: (_el, estado) => { estado.open = true },
    })
    const campo = [...t.el.querySelectorAll('input')].find((i) => i.hasAttribute('placeholder') && i.closest('div')?.textContent.includes('Nome'))
    assert.ok(campo, 'o campo Nome da integração')
    assert.deepEqual([campo.value, campo.getAttribute('placeholder') || ''], [nome, nome])
    t.fechar()
  }
  // 8. Nenhuma tela volta a fazer "nome || e-mail". Ficam de fora as de Cadastros › Usuários e a barra
  // do topo, que mudam nas partes delas (M-950 em diante).
  {
    const OUTRA_PARTE = new Set(['components/AppTopbar.vue', 'components/UsuarioEditar.vue', 'pages/cadastro-usuarios.vue', 'pages/cadastro-usuarios-grupos.vue'])
    const RUIM = [/\b\w*(?:name|nome)\w*(?:\?\.trim\(\))?\s*(?:\|\||\?\?)\s*[\w.?!]*email/i, /(?:responsavel|mudado_por|criado_por|autor|user)_email\b/]
    const achados = []
    const varrer = (dir) => {
      for (const f of fs.readdirSync(web(dir), { withFileTypes: true })) {
        const p = `${dir}/${f.name}`
        if (f.isDirectory()) varrer(p)
        else if (/\.(vue|ts)$/.test(f.name) && !OUTRA_PARTE.has(p)) {
          ler(p).split('\n').forEach((l, i) => { if (RUIM.some((r) => r.test(l))) achados.push(`${p}:${i + 1}`) })
        }
      }
    }
    for (const d of ['components', 'pages', 'composables', 'layouts', 'lib', 'stores']) if (fs.existsSync(web(d))) varrer(d)
    assert.deepEqual(achados, [])
  }
  // As regras de acesso pelo e-mail seguem.
  assert.match(ler('middleware/owner.ts'), /u\.email !== OWNER_EMAIL/)
  assert.match(ler('components/AppSidebar.vue'), /const isOwner = computed\(\(\) => auth\.user\?\.email ===/)
  console.log('quem-fez-nome-m954: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
