// Run from apps/web: node tests/store-info-banco-m446.cjs
// M-446 (dono, 04/12/2026): Cadastros › Contas com a coluna Banco. A página de verdade (setup + HTML de SSR)
// com uma API falsa que segue a M-439 (lista do CNPJ) e a M-440 (recusas); só dados FALSOS, nenhuma rede.
// Um bloco por item do pedido (1 a 12), a recusa do CNPJ, a soma das colunas, os temas e o servidor de antes.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem, plataformasDeVerdade } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m446' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m446', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ dados falsos
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null, email: null, phone: null,
  shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null, archived_at: null,
  banco_id: null, ...extra,
})
const CNPJ_A = '12.345.678/0001-95', CNPJ_B = '98.765.432/0001-98'
// A empresa A tem duas contas no Itaú; a ordem é a da rota (A–Z, empate pela criação).
const BANCOS = [['bra', 'Bradesco', CNPJ_A], ['ita1', 'Itaú', CNPJ_A], ['ita2', 'Itaú', CNPJ_A], ['nu', 'Nubank', CNPJ_B]]
  .map(([id, banco, cnpj]) => ({ id, banco, cnpj, agencia: '0001', conta: '99999-9' }))
const ATIVAS = [
  conta('loja-a', 'mercadolivre', { cnpj: CNPJ_A }),
  conta('loja-b', 'mercadolivre'),
  conta('loja-c', 'shopee', { cnpj: CNPJ_A, banco_id: 'ita2' }),
  conta('loja-d', 'shopee', { cnpj: CNPJ_A, banco_id: 'nu' }), // o CNPJ da empresa mudou depois
]
const ARQUIVADAS = [conta('velha', 'temu', { cnpj: CNPJ_B, archived_at: '2026-11-01' })]

// ═══════════════════════════════════════════════ a página de verdade
const libs = {}
function lib(nome) {
  if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, require)
  return libs[nome]
}
const tick = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) }
const digitos = (v) => String(v ?? '').replace(/\D/g, '')
const recusa = (detail) => Object.assign(new Error('[API] 400'), { data: { detail } })

async function mount({ admin = true, guardado = '', semServidor = false, erroLista = null } = {}) {
  const banco = structuredClone([...ATIVAS, ...ARQUIVADAS])
  const calls = []
  const montados = []
  const trava = { patch: null } // promessa que segura a gravação
  const antes = new Set() // quem ouve o clique no documento antes da célula
  let conteudo // o que a página liga no menu do Banco
  const sai = ({ banco_id, ...c }) => structuredClone(semServidor ? c : { ...c, banco_id, banco_nome: BANCOS.find((b) => b.id === banco_id)?.banco ?? null })
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (f) => montados.push(f), onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth, useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, { method = 'GET', body } = {}) => {
      calls.push([method, url, body])
      if (method === 'PATCH') {
        await trava.patch
        const c = banco.find((x) => url.endsWith(`/${x.id}`))
        const depois = { ...c, ...body }
        const doCnpj = !depois.banco_id || BANCOS.some((b) => b.id === depois.banco_id && digitos(b.cnpj) === digitos(depois.cnpj))
        if (!doCnpj && depois.banco_id !== c.banco_id) throw recusa('Esse banco não é da empresa do CNPJ desta conta')
        if (!doCnpj && 'cnpj' in body) throw recusa('Tire o banco desta conta antes de trocar o CNPJ')
        return sai(Object.assign(c, body))
      }
      if (url.startsWith('/api/bancos')) {
        if (erroLista) throw erroLista
        const cnpj = digitos(banco.find((c) => url === `/api/bancos/opcoes?conta=${c.id}`).cnpj)
        return BANCOS.filter((b) => cnpj && digitos(b.cnpj) === cnpj).map((b) => ({ id: b.id, banco: b.banco }))
      }
      if (url.startsWith('/api/pricing/store-info')) return banco.filter((c) => !!c.archived_at === url.includes('archived=true')).map(sai)
      return url === '/api/produto-cadastros/listas' ? { tags_envio: ['.sp'] } : []
    } }),
    confirm: () => true, navigator: {}, setTimeout: () => 1,
    document: {
      addEventListener: (tipo, f, captura) => { if (tipo === 'click' && captura) antes.add(f) },
      removeEventListener: (_tipo, f) => { antes.delete(f) }, getElementById: () => null,
    },
    localStorage: { getItem: () => guardado, setItem() {} },
  }
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name === '~/composables/useOrdemColunas') return pecaDaOrdem()
    // M-568: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
    if (name === '~/composables/useSelecaoLote') return lib(name)
    // M-772: o cadastro de Plataformas (composables/usePlataformas.ts, o de verdade; sem servidor, a reserva).
    if (name === '~/composables/usePlataformas') return lib(name)
    if (name.startsWith('~/lib/')) return lib(name)
    if (name === 'lucide-vue-next') return new Proxy({}, { get: () => ({ render: () => Vue.h('i') }) })
    // Os menus desenhados no lugar; só o do Banco leva a marca dele.
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots, attrs }) => () => {
      const doBanco = 'data-banco-menu' in attrs
      if (doBanco) conteudo = attrs
      return Vue.h(nome, { 'data-menu': doBanco ? 'banco' : undefined }, slots.default?.())
    } }) })
    // M-757: o campo Plataforma lê o cadastro (composables/usePlataformas.ts, de verdade; sem navegador, as 11).
    if (name === '~/composables/usePlataformas') return plataformasDeVerdade()
    return require(name)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const raw = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  for (const f of montados) await f()
  await tick()
  const s = Vue.proxyRefs(raw)
  let arvore
  async function html() {
    await tick()
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => raw, render(...a) { return (arvore = t.exports.render.apply(this, a)) } })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const achar = (no, quer) => {
    if (!no || typeof no !== 'object') return null
    if (quer(no)) return no
    for (const f of Array.isArray(no.children) ? no.children : []) { const a = achar(f, quer); if (a) return a }
    return null
  }
  // O clique de verdade na célula do Banco da conta (ou na do campo de texto); detail = 2: o 2º do duplo clique.
  const celula = { contains: (n) => n === celula }
  async function clicar(id, detail = 1, campo = null) {
    await html()
    const tr = achar(arvore, (n) => n.props?.id === `store-row-${id}`)
    const td = campo ? achar(achar(tr, (n) => n.key === campo), (n) => n.type === 'td') : achar(tr, (n) => n.props && 'data-banco-celula' in n.props)
    let barrado = false
    for (const f of [...antes]) f({ detail, stopPropagation: () => { barrado = true } })
    if (!barrado) td.props.onClick({ currentTarget: celula, detail, stopPropagation() {} })
    await tick()
  }
  const rolar = () => achar(arvore, (n) => n.props?.role === 'region').props.onScrollPassive()
  // O menu como está na tela: as caixinhas ("*" = marcada), o aviso e o que o reka avisa (fora e Esc).
  async function menu() {
    const m = /<PopoverContent data-menu="banco">([\s\S]*?)<\/PopoverContent>/.exec(await html())[1]
    return {
      itens: [...m.matchAll(/<input type="checkbox"[^>]*?( checked)?>\s*<span[^>]*>([^<]*)<\/span>/g)].map((x) => x[2] + (x[1] ? '*' : '')),
      aviso: limpa(/<p [^>]*>[\s\S]*?<\/p>/.exec(m)?.[0] ?? ''),
      html: m,
    }
  }
  const raiz = () => achar(arvore, (n) => n.props && 'onUpdate:open' in n.props).props
  const patches = () => calls.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u.split('/').pop(), b])
  return { s, html, clicar, rolar, menu, raiz, conteudo: () => conteudo, calls, patches, trava, celula, linha: (id) => s.items.find((r) => r.id === id) }
}

// ═══════════════════════════════════════════════ leitura do HTML
const limpa = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const celBanco = (h, id) => new RegExp(`<tr id="store-row-${id}"[\\s\\S]*?(<td[^>]*data-banco-celula[^>]*>[\\s\\S]*?</td>)`).exec(h)?.[1]
const titulos = (h) => [...h.match(/<thead[\s\S]*?<\/thead>/)[0].matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
// Quantas colunas cada linha do corpo ocupa.
const somas = (h) => [...new Set([...h.match(/<tbody>[\s\S]*<\/tbody>/)[0].matchAll(/<tr[\s\S]*?<\/tr>/g)]
  .map(([tr]) => [...tr.matchAll(/<td(?: colspan="(\d+)")?/g)].reduce((t, m) => t + Number(m[1] || 1), 0)))]
const VAZIO = 'Nenhum banco cadastrado para a empresa deste CNPJ'

;(async () => {
  // ─────────────── 1 e 2) a coluna logo depois do CNPJ, só com o nome do banco; sem banco, "—"
  {
    const { html, calls } = await mount()
    const h = await html()
    const t = titulos(h)
    assert.equal(t[t.indexOf('CNPJ') + 1], 'Banco')
    assert.deepEqual(['loja-a', 'loja-c', 'loja-d'].map((id) => limpa(celBanco(h, id))), ['—', 'Itaú', 'Nubank'])
    assert.doesNotMatch(celBanco(h, 'loja-c'), /border|rounded|\bbg-|text-left|<(i|svg|select|button)\b/, 'no centro, texto simples, sem caixinha nem seta')
    assert.doesNotMatch(h, /0001<|99999-9/, 'nunca agência nem conta')
    // 3) nada de bancos ao abrir a tela.
    assert.ok(calls.every(([, u]) => !u.startsWith('/api/bancos')), 'a lista só é lida ao abrir o menu')
  }

  // ─────────────── 3, 4 e 5) o menu do administrador: só os bancos do CNPJ, escolha única, pelo id
  {
    const p = await mount()
    await p.clicar('loja-a')
    assert.deepEqual((await p.menu()).itens, ['—*', 'Bradesco', 'Itaú', 'Itaú'], '"—" marcado e os da empresa, o repetido aparece repetido')
    assert.match(await p.html(), /<td class="[^"]*ring-2 ring-primary ring-inset[^"]*" data-banco-celula>/, 'o contorno na cor do tema')
    await p.s.escolherBanco(p.s.bancoRow, 'ita1')
    assert.deepEqual(p.patches(), [['loja-a', { banco_id: 'ita1' }]], 'PATCH só com o banco_id')
    assert.equal(p.s.bancoMenu, null, 'o menu fecha')
    assert.equal(limpa(celBanco(await p.html(), 'loja-a')), 'Itaú', 'o banco_nome da resposta')
    // Marcado pelo id: só um dos dois "Itaú".
    await p.clicar('loja-c')
    assert.deepEqual((await p.menu()).itens, ['—', 'Bradesco', 'Itaú', 'Itaú*'])
    // Desmarcar o atual e marcar o "—": os dois tiram o banco. O "—" já marcado não grava.
    await p.s.escolherBanco(p.s.bancoRow, 'ita2')
    await p.clicar('loja-a')
    await p.s.escolherBanco(p.s.bancoRow, null)
    await p.clicar('loja-a')
    await p.s.escolherBanco(p.s.bancoRow, null)
    assert.deepEqual(p.patches().slice(1), [['loja-c', { banco_id: null }], ['loja-a', { banco_id: null }]])
    assert.equal(p.s.bancoMenu, null)
    assert.equal(limpa(celBanco(await p.html(), 'loja-a')), '—')

    // 4) banco atual fora da lista (o CNPJ mudou): a célula segue com o nome e nada fica marcado.
    await p.clicar('loja-d')
    assert.deepEqual((await p.menu()).itens, ['—', 'Bradesco', 'Itaú', 'Itaú'])
    assert.equal(limpa(celBanco(await p.html(), 'loja-d')), 'Nubank')

    // 5) fora, Esc e o segundo clique na célula fecham sem gravar.
    const gravados = p.patches().length
    p.raiz()['onUpdate:open'](false)
    assert.equal(p.s.bancoMenu, null, 'fora e Esc')
    await p.clicar('loja-d')
    await p.clicar('loja-d')
    assert.equal(p.s.bancoMenu, null, 'o segundo clique na célula')
    // Rolar a tabela também: a célula some atrás da moldura e o menu ficaria solto na tela.
    await p.clicar('loja-d')
    p.rolar()
    assert.equal(p.s.bancoMenu, null, 'rolar a tabela')
    assert.equal(p.patches().length, gravados)
    // A lista é lida a cada abertura.
    assert.equal(p.calls.filter(([, u]) => u === '/api/bancos/opcoes?conta=loja-d').length, 3)

    // O 2º clique do duplo clique: na célula não fecha; na opção (a que fechou o menu) não age na conta de
    // baixo, seja qual for a coluna (M-472: o Banco pode ficar ao lado de qualquer uma).
    await p.clicar('loja-d')
    await p.clicar('loja-d', 2)
    assert.equal(p.s.bancoMenu.id, 'loja-d')
    p.s.bancoMenu = null
    for (const campo of ['platform', 'nf_faturador_id', 'nf_faturador_produto_id', 'cpf_name', 'email', 'observation']) {
      await p.clicar('loja-a')
      await p.s.escolherBanco(p.s.bancoRow, null) // o "—" já marcado: só fecha
      await p.clicar('loja-c', 2)
      assert.equal(p.s.bancoMenu, null)
      await p.clicar('loja-c', 2, campo)
      assert.equal(p.s.editing, null, campo)
      await p.clicar('loja-c', 1, campo)
      assert.deepEqual({ ...p.s.editing }, { id: 'loja-c', field: campo }, 'o clique simples seguinte vale')
      p.s.cancelEdit()
      await p.clicar('loja-c', 2, campo)
      assert.deepEqual({ ...p.s.editing }, { id: 'loja-c', field: campo }, 'sem menu que fechou, nada é barrado')
      p.s.cancelEdit()
    }
    assert.equal(p.patches().length, gravados)
    // O foco que sai do menu (clicou no texto dele e depois na célula) não fecha: quem fecha é o clique.
    let segurou = false
    p.conteudo().onFocusOutside({ preventDefault: () => { segurou = true } })
    assert.ok(segurou)
  }

  // ─────────────── 3) o CNPJ digitado logo antes do clique: a lista espera ele gravar
  {
    const p = await mount()
    let soltar
    p.trava.patch = new Promise((r) => { soltar = r })
    await p.s.startEdit(p.linha('loja-b'), 'cnpj')
    p.s.editValue = CNPJ_B
    const gravando = p.s.commitEdit()
    await p.clicar('loja-b')
    assert.deepEqual([(await p.menu()).itens, (await p.menu()).aviso], [[], 'Carregando…'])
    assert.ok(p.calls.every(([, u]) => !u.startsWith('/api/bancos')))
    soltar()
    await gravando
    assert.deepEqual((await p.menu()).itens, ['—*', 'Nubank'])
    // Enquanto a escolha grava, o menu da conta não abre de novo.
    p.trava.patch = new Promise((r) => { soltar = r })
    const escolhendo = p.s.escolherBanco(p.s.bancoRow, 'nu')
    await p.clicar('loja-b')
    assert.equal(p.s.bancoMenu, null)
    soltar()
    await escolhendo
    assert.equal(p.linha('loja-b').banco_nome, 'Nubank')
  }

  // ─────────────── 6) lista vazia e erro ao ler
  {
    const p = await mount()
    await p.clicar('loja-b')
    let m = await p.menu()
    assert.deepEqual([m.itens, m.aviso], [['—*'], VAZIO])
    assert.match(m.html, new RegExp(`<p class="[^"]*text-muted-foreground[^"]*">${VAZIO}</p>`), 'em cinza')
    const ruim = await mount({ erroLista: recusa('Sem permissão para ver os bancos') })
    await ruim.clicar('loja-c')
    m = await ruim.menu()
    assert.deepEqual([m.itens, m.aviso], [[], 'Sem permissão para ver os bancos'], 'a mensagem do servidor, sem nada para marcar')
    assert.deepEqual(ruim.patches(), [])
  }

  // ─────────────── 7) recusa do servidor: a mensagem na tela e a célula como estava (e a do CNPJ)
  {
    const p = await mount()
    await p.clicar('loja-c')
    await p.s.escolherBanco(p.s.bancoRow, 'nu')
    let h = await p.html()
    assert.match(limpa(h), /Esse banco não é da empresa do CNPJ desta conta/)
    assert.equal(limpa(celBanco(h, 'loja-c')), 'Itaú')
    await p.s.startEdit(p.linha('loja-c'), 'cnpj')
    p.s.editValue = CNPJ_B
    await p.s.commitEdit()
    h = await p.html()
    assert.match(limpa(h), /Tire o banco desta conta antes de trocar o CNPJ/)
    assert.equal(p.linha('loja-c').cnpj, CNPJ_A)
    assert.equal(p.s.editing, null, 'o CNPJ volta')
    // Feito o que a faixa pede, ela some; e a recusa que veio da edição de texto também.
    await p.clicar('loja-c')
    await p.s.escolherBanco(p.s.bancoRow, null)
    assert.equal(p.s.error, null, 'tirou o banco')
    p.s.error = 'Tire o banco desta conta antes de trocar o CNPJ'
    await p.s.startEdit(p.linha('loja-c'), 'cnpj')
    p.s.editValue = CNPJ_B
    const gravando = p.s.commitEdit()
    assert.ok(p.s.error, 'só some depois de gravar')
    await gravando
    assert.deepEqual([p.linha('loja-c').cnpj, p.s.error], [CNPJ_B, null])
  }

  // ─────────────── 8) quem não é administrador só vê
  {
    const p = await mount({ admin: false })
    await p.clicar('loja-c')
    const h = await p.html()
    assert.equal(p.s.bancoMenu, null)
    assert.equal(limpa(celBanco(h, 'loja-c')), 'Itaú')
    assert.doesNotMatch(celBanco(h, 'loja-c'), /cursor-pointer/)
    assert.ok(p.calls.every(([m, u]) => m === 'GET' && !u.startsWith('/api/bancos')))
  }

  // ─────────────── 9) toda linha soma as colunas do cabeçalho (26 com todas — M-676: sem a Exceções), com a Nova conta
  for (const [guardado, colunas] of [['', 26], ['banco', 25], ['banco,cnpj,email', 23]]) {
    const p = await mount({ guardado })
    p.s.openAdd()
    const h = await p.html()
    assert.equal(titulos(h).length, colunas)
    assert.deepEqual(somas(h), [colunas], `escondidas: ${guardado || 'nenhuma'}`)
    assert.match(h, /data-nova-conta-larga>—</)
  }

  // ─────────────── 10) o cartão do celular: depois do CNPJ, só mostra, e segue o Layout
  {
    const h = await (await mount()).html()
    assert.deepEqual([...h.matchAll(/<dt>CNPJ<\/dt><dd>[^<]*<\/dd><\/div><div><dt>Banco<\/dt><dd>([^<]*)<\/dd>/g)].map((m) => m[1]).sort(), ['Itaú', 'Nubank', '—', '—'])
    assert.doesNotMatch(await (await mount({ guardado: 'banco' })).html(), /<dt>Banco<\/dt>/)
  }

  // ─────────────── 11) o Layout: depois do CNPJ, com caixinha e Filtrar; Layout guardado sem o Banco: à vista
  {
    const p = await mount({ guardado: 'email' })
    const chaves = p.s.COLUNAS.map((c) => c.chave)
    assert.equal(chaves[chaves.indexOf('cnpj') + 1], 'banco')
    assert.equal(p.s.vis('banco'), true)
    assert.match(await p.html(), /data-layout-item="banco"><span class="ordem-alca"[^>]*><\/span><label[^>]*><input type="checkbox"[^>]* checked><span[^>]*>Banco<\/span><\/label><button[^>]*data-layout-filtrar="banco">/)
    assert.deepEqual(p.s.opcoes.banco.map((o) => o.rotulo), ['Itaú', 'Nubank', '(em branco)'])
    p.s.marcarValor('banco', '', false)
    await tick()
    assert.deepEqual([...(await p.html()).matchAll(/<tr id="store-row-([^"]+)"/g)].map((m) => m[1]), ['loja-c', 'loja-d'])
  }

  // ─────────────── 12) nas Arquivadas, igual
  {
    const p = await mount()
    p.s.toggleArchivedView()
    await p.clicar('velha')
    assert.deepEqual((await p.menu()).itens, ['—*', 'Nubank'])
    await p.s.escolherBanco(p.s.bancoRow, 'nu')
    assert.equal(limpa(celBanco(await p.html(), 'velha')), 'Nubank')
  }

  // ─────────────── o servidor de antes (sem os campos do banco): "—" e sem menu
  {
    const p = await mount({ semServidor: true })
    await p.clicar('loja-c')
    assert.equal(limpa(celBanco(await p.html(), 'loja-c')), '—')
    assert.equal(p.s.bancoMenu, null)
    assert.equal(p.s.error, null)
  }

  // ─────────────── temas Amarelo e Azul: o menu e a célula só com as cores do tema; não cita o Bling
  {
    const t = descriptor.template.content
    const menu = /<PopoverRoot :open="!!bancoMenu"[\s\S]*?<\/PopoverRoot>/.exec(t)[0]
    assert.doesNotMatch(menu, /#[0-9a-fA-F]{3,6}\b|rgb\(|(bg|text|border|ring)-(blue|yellow|amber|sky|white|gray|emerald)\b|bling/i)
    assert.match(menu, /class="z-50 w-64 [^"]*bg-popover/, '256px')
    assert.match(menu, /type="checkbox"\s+class="size-4 shrink-0 accent-primary"/)
    for (const tema of ['amarelo', 'azul']) assert.match(ler('assets/css/globals.css'), new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*--primary: `))
  }
  console.log('store-info-banco-m446: ok')
})().catch((e) => { console.error(e); process.exit(1) })
