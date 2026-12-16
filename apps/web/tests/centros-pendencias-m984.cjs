// node tests/centros-pendencias-m984.cjs — M-984 (16/12/2026): no Faturamento da Vendas
// (components/FaturamentoPainel.vue, a peça de verdade), as Pendências leem a grade e a conferência só
// dos departamentos dos centros de custo da pessoa (o /me, `centros_departamentos`; null = os três).
// A grade de outro centro o servidor recusa (M-982): sem isto, a marrocos (só Mala) via "erro" nas
// Pendências. Só dados FALSOS.
const assert = require('node:assert/strict')
const { componente, esperar, Vue, window } = require('./montar-no-dom.cjs')

globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
for (const k of ['NodeFilter', 'getComputedStyle', 'CustomEvent', 'MutationObserver', 'PointerEvent', 'Document', 'ShadowRoot']) globalThis[k] = window[k]

async function abrir(user) {
  const pedidos = []
  const api = async (url) => {
    pedidos.push(url)
    const r = url.split('?')[0]
    if (r === '/api/faturamento') return { itens: [], total_pedidos: 0, total_faturamento: 0, start: '2026-12-01', end: '2026-12-16', teams: [], team: null }
    if (r === '/api/pricing/grid') {
      const dep = new URLSearchParams(url.split('?')[1]).get('department')
      if (user.centros_departamentos && !user.centros_departamentos.includes(dep)) throw Object.assign(new Error('[403]'), { status: 403, data: { detail: { code: 'centro_nao_permitido' } } })
      return { accounts: [], products: [] }
    }
    if (r === '/api/pricing/conferencia') return { contas: {}, itens: [] }
    return []
  }
  const auth = Vue.reactive({ user })
  // O painel tem `await load()` no setup: montado dentro do <Suspense>, como no Nuxt.
  const C = componente('components/FaturamentoPainel.vue', {
    useAjuda: () => {},
    useApi: () => ({ api }),
    useAuthStore: () => auth,
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'),
    useCan: (recurso, acao) => Vue.computed(() => auth.user.role === 'admin' || auth.user.permissions?.[recurso]?.[acao] === true),
    useRoute: () => ({ query: {}, path: '/pricing/faturamento' }),
    useRouter: () => ({ replace: async () => {}, push: async () => {} }),
  })
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(C) }) })
  app.config.warnHandler = () => {}
  const info = console.info
  console.info = () => {} // o aviso de "experimental" do <Suspense>
  app.mount(el)
  await esperar()
  await esperar()
  console.info = info
  const tela = { texto: () => el.textContent.replace(/\s+/g, ' ').trim(), desmontar: () => { app.unmount(); el.remove() } }
  const deps = (rota) => pedidos.filter((u) => u.startsWith(rota)).map((u) => new URLSearchParams(u.split('?')[1]).get('department')).sort()
  return { tela, pedidos, deps }
}

const PERM = { tabela_precos: { view: true }, faturamento: { view: true } }

async function principal() {
  // A marrocos (só Mala): só a Mala é lida, e as Pendências não dão erro.
  {
    const { tela, deps } = await abrir({ id: 'u', role: 'user', permissions: PERM, centros_departamentos: ['mala'] })
    assert.deepEqual([deps('/api/pricing/grid'), deps('/api/pricing/conferencia')], [['mala'], ['mala']])
    assert.doesNotMatch(tela.texto(), /Pendências: erro|não deu para ler as pendências/i)
    tela.desmontar()
  }
  // Celular + Eletro.
  {
    const { tela, deps } = await abrir({ id: 'u', role: 'user', permissions: PERM, centros_departamentos: ['celular', 'eletro'] })
    assert.deepEqual(deps('/api/pricing/grid'), ['celular', 'eletro'])
    tela.desmontar()
  }
  // Nenhum departamento (só Insumos): nada é lido.
  {
    const { tela, deps } = await abrir({ id: 'u', role: 'user', permissions: PERM, centros_departamentos: [] })
    assert.deepEqual(deps('/api/pricing/grid'), [])
    tela.desmontar()
  }
  // Administrador e quem tem todos (null ou sem o campo): os três, como hoje.
  for (const user of [{ id: 'a', role: 'admin', permissions: {} }, { id: 'u', role: 'user', permissions: PERM, centros_departamentos: null }, { id: 'u', role: 'user', permissions: PERM }]) {
    const { tela, deps } = await abrir(user)
    assert.deepEqual([deps('/api/pricing/grid'), deps('/api/pricing/conferencia')], [['celular', 'eletro', 'mala'], ['celular', 'eletro', 'mala']], user.role)
    tela.desmontar()
  }
  console.log('centros-pendencias-m984: ok')
}

principal().catch((e) => { console.error(e); process.exit(1) })
