// Run from apps/web: node tests/store-info-padrao-m445.cjs
// M-445 (dono, 04/12/2026): Cadastros › Contas no padrão das tabelas. A página de verdade (setup + HTML de
// SSR) com a API falsa; só dados FALSOS, nenhuma rede. Trava:
//  - a linha de grupo: "NOME" (M-782, 11/12/2026: sem a contagem, com o símbolo da plataforma na frente),
//    com o nome da coluna Plataforma e as medidas do padrão, mesmo com a Plataforma escondida; o número
//    das contas à vista continua no contador da barra;
//  - Horário Etiqueta sem caixinha (o do sábado também); o clique do administrador abre o editor;
//  - "presencial" vira "Presencial"; Equipe e célula de texto vazias (ou "-") mostram "—", só na tela:
//    o campo abre com o valor gravado e sair sem digitar não grava;
//  - igual nas Arquivadas e no cartão do celular; cores só pelo tema (Amarelo e Azul).
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem, plataformasDeVerdade } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m445' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m445', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ dados falsos
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null, email: null, phone: null,
  shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null, archived_at: null, ...extra,
})
const ATIVAS = [
  // 7 do Mercado Livre ("ml" e "mercadolivre" são a mesma plataforma).
  conta('ml-a', 'mercadolivre', { etiqueta_horarios: '10:00, 15:00', etiqueta_sabado_horario: '11:00', etiqueta_sabado_tags: 'ci' }),
  conta('ml-b', 'ml', { commercial_team: null, cnpj: '-', bling_store_id: '-', shipping_address: '-', etiqueta_horarios: '-' }),
  ...['ml-c', 'ml-d', 'ml-e', 'ml-f', 'ml-g'].map((id) => conta(id, 'mercadolivre')),
  conta('ali-a', 'aliexpress'),
  conta('if-a', 'iFood'),
  conta('pr-a', 'presencial', { observation: 'Balcão' }),
  conta('pr-b', 'presencial'),
]
const ARQUIVADAS = [conta('velha', 'presencial', { commercial_team: null, cnpj: '-', archived_at: '2026-11-01' })]

// ═══════════════════════════════════════════════ a página de verdade
const libs = {}
function lib(nome) {
  if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, require)
  return libs[nome]
}
const tick = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) }

async function mount({ admin = true, equipes = null, recusa = null } = {}) {
  const banco = structuredClone(ATIVAS)
  const calls = [], avisos = []
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth, useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      if (options.method) calls.push([options.method, url, options.body])
      if (options.method === 'PATCH' && recusa) throw recusa
      if (options.method === 'PATCH') return structuredClone(Object.assign(banco.find((x) => url.endsWith(`/${x.id}`)), options.body))
      if (url.startsWith('/api/pricing/store-info')) return structuredClone(url.includes('archived=true') ? ARQUIVADAS : banco)
      if (url === '/api/equipes' && equipes) return typeof equipes === 'function' ? equipes() : structuredClone(equipes)
      return url === '/api/produto-cadastros/listas' ? { tags_envio: ['.sp'] } : []
    } }),
    confirm: (texto) => { avisos.push(texto); return true }, navigator: {}, setTimeout: () => 1,
    document: { addEventListener() {}, removeEventListener() {}, getElementById: () => null },
  }
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name === '~/composables/useOrdemColunas') return pecaDaOrdem()
    // M-568: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
    if (name === '~/composables/useSelecaoLote') return lib(name)
    if (name.startsWith('~/lib/')) return lib(name)
    if (name === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': icone }) }) })
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => (nome === 'PopoverPortal' ? { render: () => null } : { setup: (_p, { slots }) => () => slots.default?.() }) })
    // M-757: o campo Plataforma lê o cadastro (composables/usePlataformas.ts, de verdade; sem navegador, as 11).
    if (name === '~/composables/usePlataformas') return plataformasDeVerdade()
    return require(name)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const raw = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  await tick()
  const s = Vue.proxyRefs(raw)
  let arvore
  async function html() {
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => raw, render(...a) { return (arvore = t.exports.render.apply(this, a)) } })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) })
    // M-782/M-783: o símbolo do grupo é o PlataformaSimbolo (auto-importado no Nuxt); aqui um dublê que
    // diz qual plataforma recebeu, se é decorativo e o tamanho.
    app.component('PlataformaSimbolo', {
      props: { plataforma: String, tamanho: Number, decorativo: Boolean },
      setup: (p) => () => Vue.h('i', { 'data-icone-plataforma': p.plataforma, 'data-decorativo': String(!!p.decorativo), 'data-tamanho': String(p.tamanho) }),
    })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  // A célula de uma conta pela coluna (todas à vista) e o clique ou a saída do que está dentro dela.
  async function celula(id, chave) {
    await html()
    const achar = (no, quer, achados = []) => {
      if (!no || typeof no !== 'object') return achados
      if (quer(no)) achados.push(no)
      if (Array.isArray(no.children)) for (const f of no.children) achar(f, quer, achados)
      return achados
    }
    const [linha] = achar(arvore, (n) => n.type === 'tr' && n.props?.id === `store-row-${id}`)
    // M-568: a 1ª célula é a da caixinha de seleção; as colunas vêm depois dela.
    const td = achar(linha, (n) => n.type === 'td')[1 + s.COLUNAS.findIndex((c) => c.chave === chave)]
    return { td, dentro: (evento) => achar(td, (n) => n !== td && n.props?.[evento])[0].props[evento]() }
  }
  return { s, html, celula, calls, avisos }
}

// ═══════════════════════════════════════════════ leitura do HTML
const limpa = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const grupos = (h) => [...h.matchAll(/<tr class="bg-muted\/60"><td colspan="\d+"[^>]*>([\s\S]*?)<\/td><\/tr>/g)].map((m) => limpa(m[1]))
const cartoes = (h) => [...h.matchAll(/<h2 [^>]*>([\s\S]*?)<\/h2>/g)].map((m) => limpa(m[1]))
// M-782: a plataforma que cada símbolo de grupo recebeu (tabela e cartões).
const simbolosGrupo = (h) => [...h.matchAll(/<tr class="bg-muted\/60"><td colspan="\d+"[^>]*><span[^>]*><i data-icone-plataforma="([^"]*)" data-decorativo="([^"]*)" data-tamanho="([^"]*)"/g)].map((m) => m.slice(1).join('|'))
const simbolosCartao = (h) => [...h.matchAll(/<h2 [^>]*><i data-icone-plataforma="([^"]*)"/g)].map((m) => m[1])
const celulas = (h, id) => h.match(new RegExp(`<tr id="store-row-${id}"[\\s\\S]*?</tr>`))[0].match(/<td[\s\S]*?<\/td>/g)

;(async () => {
  const p = await mount()
  const { s } = p
  // M-568: + 1, a 1ª célula de cada conta é a da caixinha de seleção.
  const col = (chave) => 1 + s.COLUNAS.findIndex((c) => c.chave === chave)
  const texto = (h, id, chave) => limpa(celulas(h, id)[col(chave)])
  let h = await p.html()

  // ─────────────── 1) a linha de grupo: "NOME" (M-782: sem a contagem), na ordem de hoje
  {
    const TODOS = ['ALIEXPRESS', 'IFOOD', 'ML', 'PRESENCIAL']
    assert.deepEqual(grupos(h), TODOS, 'um texto só, com o nome da coluna Plataforma e sem "· N CONTAS"')
    assert.deepEqual(cartoes(h), TODOS, 'o título do grupo no celular também')
    assert.doesNotMatch(h, /· \d+ CONTAS?</, 'nenhum título de grupo com a contagem')
    // M-782: o símbolo na frente do nome, decorativo (o nome já está escrito), 16 px; o ML vai como "ml"
    // (o código do desenho); iFood e Presencial vão com o código deles (o componente põe a bolinha cinza).
    assert.deepEqual(simbolosGrupo(h), ['aliexpress|true|16', 'ifood|true|16', 'ml|true|16', 'presencial|true|16'])
    assert.deepEqual(simbolosCartao(h), ['aliexpress', 'ifood', 'ml', 'presencial'], 'o cartão do celular também')
    assert.equal(s.iconeGrupo('ML'), 'ml')
    assert.equal(s.iconeGrupo('mercadolivre'), 'ml')
    assert.equal(s.iconeGrupo('Shein'), 'shein')
    assert.equal(s.iconeGrupo(' mercadolivre '), 'ml', 'espaço em volta não tira o logo')
    // O contador da barra continua com o número das contas à vista.
    assert.match(limpa(h), /\b11 contas\b/, 'o contador da barra continua contando')
    // M-676: 26 colunas (a caixinha + 25; saiu a Exceções).
    const classe = /<tr class="bg-muted\/60"><td colspan="26" class="([^"]*)"/.exec(h)[1]
    // Recuo 12px × 6px, à esquerda, 11px, 700, 0,55px, cinza.
    assert.equal(classe, 'px-3 py-1.5 text-left text-[11px] font-bold tracking-[0.55px] text-muted-foreground border-b border-border')

    // M-782: o título não conta; o número das contas à vista (busca e Filtrar) é o do contador da barra.
    s.search = 'ml-a'
    await tick()
    let hh = await p.html()
    assert.deepEqual(grupos(hh), ['ML'])
    assert.match(limpa(hh), /\b1 conta\b/, 'o contador da barra conta só a conta à vista')
    s.search = ''
    s.marcarValores('platform', false)
    s.marcarValor('platform', 'ML', true)
    s.marcarValor('account_name', 'ml-g', false)
    await tick()
    hh = await p.html()
    assert.deepEqual(grupos(hh), ['ML'])
    assert.match(limpa(hh), /\b6 contas\b/, 'com o Filtrar, o contador da barra conta só as 6 à vista')
    s.marcarValor('account_name', 'ml-g', true)
    s.mostrarColuna('platform', false)
    await tick()
    assert.deepEqual(grupos(await p.html()), ['ML'], 'com a Plataforma escondida, o mesmo nome')
    s.mostrarColuna('platform', true)
    s.marcarValores('platform', true)
    await tick()
  }

  // ─────────────── 2) Plataforma: só o nome todo em minúsculas ganha a maiúscula
  {
    assert.deepEqual(['pr-a', 'ml-a', 'ml-b', 'ali-a', 'if-a'].map((id) => texto(h, id, 'platform')), ['Presencial', 'ML', 'ML', 'AliExpress', 'iFood'])
    assert.deepEqual(s.opcoes.platform.map((o) => o.rotulo), ['AliExpress', 'iFood', 'ML', 'Presencial'], 'o Filtrar usa o texto da célula')
    assert.match(limpa(h), /pr-a Presencial · Equipe 1/, 'o cartão do celular também')
  }

  // ─────────────── 3) Horário Etiqueta: texto simples, sem caixinha; o clique do administrador abre o editor
  {
    for (const [id, quer] of [['ml-a', '10:00, 15:00'], ['ml-c', 'contínuo'], ['ml-b', '—']]) {
      const c = celulas(h, id)[col('etiqueta_horarios')]
      assert.equal(limpa(c), quer)
      assert.doesNotMatch(c, /border|rounded|\bbg-|text-\[|font-|truncate/, 'sem caixinha, borda ou fundo, na letra da célula')
    }
    ;(await p.celula('ml-a', 'etiqueta_horarios')).dentro('onClick')
    assert.equal(s.openHorRowId, 'ml-a')
    assert.match(await p.html(), /type="time"/, 'o mesmo editor')
    s.openHorRowId = null

    // Quem não é administrador só vê, com o sábado embaixo, também sem caixinha.
    const leitor = await mount({ admin: false })
    const so = celulas(await leitor.html(), 'ml-a')[col('etiqueta_horarios')]
    assert.equal(limpa(so), '10:00, 15:00 Sábado: 11:00 · ci')
    assert.doesNotMatch(so, /<button|border|rounded|\bbg-|truncate/)
    ;(await leitor.celula('ml-a', 'etiqueta_horarios')).dentro('onClick')
    assert.equal(leitor.s.openHorRowId, null)
  }

  // ─────────────── 4) Equipe e células de texto vazias (ou "-"): "—"
  {
    assert.equal(texto(h, 'ml-b', 'commercial_team'), '—')
    assert.equal(texto(h, 'ml-a', 'commercial_team'), 'Equipe 1')
    for (const chave of ['cnpj', 'bling_store_id', 'observation', 'cpf_name', 'server', 'email', 'phone']) assert.equal(texto(h, 'ml-b', chave), '—', chave)
    assert.equal(texto(h, 'pr-a', 'observation'), 'Balcão')
    assert.deepEqual(s.opcoes.commercial_team.map((o) => o.rotulo), ['Equipe 1', '(em branco)'])
    assert.deepEqual(s.opcoes.cnpj.map((o) => o.rotulo), ['(em branco)'])
    // Células com ícone ou botão próprio: como hoje.
    assert.match(celulas(h, 'ml-b')[col('shipping_address')], />\s*-\s*<\/span><button[^>]*aria-label="Copiar endereço de envio"/)
    assert.match(celulas(h, 'ml-b')[col('upseseller')], /<button[^>]*class="inline-block px-1\.5 py-0\.5 rounded border[^>]*>\s*—/)
    assert.equal(texto(h, 'ml-b', 'has_integration'), '✕ Não')

    // O menu de edição da Equipe e o aviso da troca seguem com "Sem equipe".
    ;(await p.celula('ml-b', 'commercial_team')).td.props.onClick()
    await tick()
    assert.match(celulas(await p.html(), 'ml-b')[col('commercial_team')], /<option value>Sem equipe<\/option>/)
    s.editValue = '2'
    await s.commitEdit()
    assert.match(p.avisos[0], /de Sem equipe para Equipe 2/)
    assert.deepEqual(p.calls.splice(0).map((c) => c[2]), [{ commercial_team: 2 }])
  }

  // ─────────────── M-922 (15/12/2026): a coluna Equipe lê Cadastros › Venda › Equipe (GET /api/equipes)
  {
    const QUATRO = [
      { id: 104, numero: 4, nome: 'Vendas Norte' }, { id: 103, numero: 3, nome: 'Equipe 3' },
      { id: 101, numero: 1, nome: 'Equipe 1' }, { id: 102, numero: 2, nome: 'Equipe 2' },
    ]
    const opcoes = (hh, id) => [...celulas(hh, id)[col('commercial_team')].matchAll(/<option value(?:="(\d+)")?[^>]*>([\s\S]*?)<\/option>/g)].map((m) => [m[1] ?? '', limpa(m[2])])
    const q = await mount({ equipes: QUATRO })
    const abrir = async (m, id) => { (await m.celula(id, 'commercial_team')).td.props.onClick(); await tick(); return m.html() }
    assert.deepEqual(opcoes(await abrir(q, 'ml-b'), 'ml-b'),
      [['', 'Sem equipe'], ['1', 'Equipe 1'], ['2', 'Equipe 2'], ['3', 'Equipe 3'], ['4', 'Vendas Norte']], '"Sem equipe" e as do cadastro, em A–Z')
    q.s.editValue = '4'
    await q.s.commitEdit()
    assert.match(q.avisos[0], /de Sem equipe para Vendas Norte\? Ela passa a aparecer para a Vendas Norte e sai/)
    assert.deepEqual(q.calls.splice(0).map((c) => c[2]), [{ commercial_team: 4 }], 'só o número, sem sales_team')
    let hh = await q.html()
    assert.equal(texto(hh, 'ml-b', 'commercial_team'), 'Vendas Norte', 'a célula, pelo Nome')
    assert.match(limpa(hh), /ml-b ML · Vendas Norte/, 'o cartão do celular também')
    assert.deepEqual(q.s.opcoes.commercial_team.map((o) => o.rotulo), ['Equipe 1', 'Vendas Norte'], 'e o Filtrar')
    // Número que não está na lista não é gravado.
    await q.s.startEdit(q.s.items.find((r) => r.id === 'ml-c'), 'commercial_team')
    q.s.editValue = '5'
    await q.s.commitEdit()
    assert.deepEqual([q.calls, q.avisos.length, q.s.editing], [[], 1, null])
    // Tirar a equipe continua igual.
    await q.s.startEdit(q.s.items.find((r) => r.id === 'ml-c'), 'commercial_team')
    q.s.editValue = ''
    await q.s.commitEdit()
    assert.match(q.avisos[1], /^Tirar a equipe da conta "ml-c" \(Equipe 1\)\?/)
    assert.deepEqual(q.calls.splice(0).map((c) => c[2]), [{ commercial_team: null }])

    // Quem não é administrador vê o Nome e não edita.
    const leitor = await mount({ admin: false, equipes: [{ id: 101, numero: 1, nome: 'Vendas Sul' }] })
    assert.equal(texto(await leitor.html(), 'ml-a', 'commercial_team'), 'Vendas Sul')
    assert.doesNotMatch(await abrir(leitor, 'ml-a'), /<select[^>]*aria-label="Equipe da conta"/)

    // A leitura falhando: a reserva; a conta de equipe fora dela ganha a opção dela, para o campo não
    // ficar em branco, e sair sem mexer não grava. O Atualizar lê de novo.
    let fora = true
    const r = await mount({ equipes: () => { if (fora) throw new Error('fora'); return structuredClone(QUATRO) } })
    r.s.items.find((x) => x.id === 'ml-d').commercial_team = 4
    assert.equal(texto(await r.html(), 'ml-d', 'commercial_team'), 'Equipe 4')
    assert.deepEqual(opcoes(await abrir(r, 'ml-d'), 'ml-d'),
      [['', 'Sem equipe'], ['1', 'Equipe 1'], ['2', 'Equipe 2'], ['3', 'Equipe 3'], ['4', 'Equipe 4']])
    await r.s.commitEdit()
    assert.deepEqual([r.calls, r.s.error], [[], null], 'a lista falhar não dá erro na tela')
    fora = false
    await r.s.load()
    r.s.items.find((x) => x.id === 'ml-d').commercial_team = 4
    assert.equal(texto(await r.html(), 'ml-d', 'commercial_team'), 'Vendas Norte')
    fora = true
    await r.s.load()
    assert.equal(r.s.equipes.length, 4, 'falhou depois: fica a última lida')

    // O servidor recusou a equipe (excluída com a tela aberta): a frase, não o código.
    const x = await mount({ equipes: QUATRO, recusa: { data: { detail: { code: 'equipe_inexistente', message: 'Equipe não existe no cadastro.' } } } })
    await x.s.startEdit(x.s.items.find((c) => c.id === 'ml-a'), 'commercial_team')
    x.s.editValue = '4'
    await x.s.commitEdit()
    assert.equal(x.s.error, 'Essa equipe não existe mais em Cadastros › Venda › Equipe. Clique em Atualizar.')
    assert.equal(texto(await x.html(), 'ml-a', 'commercial_team'), 'Equipe 1')
  }

  // ─────────────── 5) o "—" é só da tela: o campo abre com o valor gravado; sair sem digitar não grava
  {
    for (const [id, chave, gravado] of [['ml-b', 'observation', ''], ['ml-b', 'cnpj', '-'], ['ml-b', 'bling_store_id', '-'], ['ml-c', 'cpf_name', '']]) {
      ;(await p.celula(id, chave)).td.props.onClick({ detail: 1 })
      await tick()
      const { dentro } = await p.celula(id, chave)
      assert.equal(s.editValue, gravado, `${chave}: abre com o valor gravado`)
      await dentro('onBlur')
      assert.equal(s.editing, null)
      assert.deepEqual(p.calls, [], `${chave}: sair sem digitar não manda PATCH`)
    }
    // Nem digitado o "—" é gravado.
    const linha = s.items.find((r) => r.id === 'ml-b')
    await s.startEdit(linha, 'observation')
    s.editValue = '—'
    await s.commitEdit()
    assert.deepEqual(p.calls.splice(0).map((c) => c[2]), [{ observation: null }])
  }

  // ─────────────── 6) nas Arquivadas, igual
  {
    s.toggleArchivedView()
    await tick()
    h = await p.html()
    assert.deepEqual(grupos(h), ['PRESENCIAL'])
    assert.deepEqual(['platform', 'etiqueta_horarios', 'commercial_team', 'cnpj'].map((c) => texto(h, 'velha', c)), ['Presencial', 'contínuo', '—', '—'])
  }

  // ─────────────── 7) temas: o cinza da linha de grupo é o comum, igual no Amarelo e no Azul
  {
    const css = ler('assets/css/globals.css')
    const [, m, sat, l] = /:root[^{]*\{[^}]*--muted-foreground: (\d+) (\d+)% (\d+)%;/.exec(css).map(Number)
    const canal = (n) => {
      const k = (n + m / 30) % 12, a = (sat / 100) * Math.min(l / 100, 1 - l / 100)
      return Math.round(255 * (l / 100 - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))))
    }
    assert.deepEqual([canal(0), canal(8), canal(4)], [107, 114, 128])
    for (const tema of ['amarelo', 'azul']) {
      assert.doesNotMatch(new RegExp(`\\[data-tema="${tema}"\\] \\{([^}]*)\\}`).exec(css)[1], /--muted/, `${tema}: o mesmo cinza`)
    }
  }

  // ─────────────── M-757 (12/12/2026): o campo Plataforma e os títulos seguem o cadastro Cadastros › Contas ›
  // Plataforma (A–Z, com o Nome dele); conta com código fora do cadastro mostra o código
  {
    const plat = plataformasDeVerdade()
    const q = await mount()
    // Sem mudança no cadastro: as mesmas opções de hoje, letra por letra e na mesma ordem.
    const HOJE = [['mercadolivre', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'], ['temu', 'Temu'], ['tiktok', 'TikTok'], ['magalu', 'Magalu'], ['shein', 'Shein'], ['site', 'Site'], ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes']]
      .map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label, 'pt-BR'))
    assert.deepEqual(q.s.PLATFORMS, HOJE)
    assert.deepEqual(q.s.PLATFORMS.map((o) => o.label), ['AliExpress', 'Amazon', 'Carrefour', 'Magalu', 'ML', 'Netshoes', 'Shein', 'Shopee', 'Site', 'Temu', 'TikTok'])
    assert.deepEqual(grupos(await q.html()), ['ALIEXPRESS', 'IFOOD', 'ML', 'PRESENCIAL'])
    // O cadastro muda (a leitura chega com a tela aberta): o AliExpress renomeado e o Mercado Pago incluído.
    const lista = plat.PLATAFORMAS_RESERVA.map((x) => ({ ...x, nome: x.codigo === 'aliexpress' ? 'AliExpress BR' : x.nome }))
    plat.aplicarPlataformas([...lista, { codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 12, simbolo: '' }])
    assert.deepEqual(q.s.PLATFORMS.map((o) => [o.value, o.label]), [
      ['aliexpress', 'AliExpress BR'], ['amazon', 'Amazon'], ['carrefour', 'Carrefour'], ['magalu', 'Magalu'], ['mercadopago', 'Mercado Pago'],
      ['mercadolivre', 'ML'], ['netshoes', 'Netshoes'], ['shein', 'Shein'], ['shopee', 'Shopee'], ['site', 'Site'], ['temu', 'Temu'], ['tiktok', 'TikTok'],
    ], 'A–Z, o ML gravando "mercadolivre" como hoje')
    const hh = await q.html()
    assert.deepEqual(grupos(hh), ['ALIEXPRESS BR', 'IFOOD', 'ML', 'PRESENCIAL'], 'o título com o Nome do cadastro')
    // O campo Plataforma (Incluir e a edição na célula) é o v-for dessa lista.
    assert.equal((descriptor.template.content.match(/<option v-for="p in PLATFORMS" :key="p\.value" :value="p\.value">\{\{ p\.label \}\}<\/option>/g) || []).length, 2)
    // Os nomes de cada conta: ml e mercadolivre = ML; fora do cadastro, o código (M-445: a 1ª maiúscula).
    assert.deepEqual(['ml', 'mercadolivre', 'MercadoLivre', 'aliexpress', 'mercadopago', 'iFood', 'presencial', ''].map(q.s.platformLabel),
      ['ML', 'ML', 'ML', 'AliExpress BR', 'Mercado Pago', 'iFood', 'Presencial', '—'])
    plat.aplicarPlataformas(plat.PLATAFORMAS_RESERVA)
  }
  console.log('store-info-padrao-m445: ok')
})().catch((e) => { console.error(e); process.exit(1) })
