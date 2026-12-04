// Run from apps/web: node tests/store-info-layout-m444.cjs
// M-444 (Harry 04/12/2026): Cadastros › Contas sem o menu de plataforma e com o Layout ▾ (as colunas e o
// "Filtrar" de cada uma), como o do Consórcio. A página de verdade (setup + HTML de SSR) com o topo de
// Cadastros de verdade e a API falsa; só dados FALSOS, nenhuma rede. Trava:
//  - a barra: busca | Layout | Atualizar | Arquivadas | Nova conta; Arquivadas/Ativas com a classe do Atualizar;
//  - o menu: as colunas na ordem e com o nome do cabeçalho, sem a dos botões; caixinha marcada mostra;
//    Marcar todas · Limpar;
//  - o "Filtrar": valores como a célula mostra, A–Z, "(em branco)" no fim (vazio, "-" e "—"); Sim/Não nas
//    células de selo; a Senha só pela máscara (nunca lê a senha);
//  - filtro ligado: Layout cheio na cor do tema e "Filtro ligado"; grupo sem conta some; "N contas" das visíveis;
//  - colSpan das linhas inteiras = colunas à vista; a linha da Nova conta (com todos os campos e fora do filtro);
//  - editar uma conta filtrada não a some; Atualizar e Ativas/Arquivadas mantêm busca, filtros e colunas;
//  - só as colunas escondidas ficam no navegador (chave estragada ignorada); recarregar limpa os filtros;
//  - a busca ou o filtro que muda enquanto o Tipo grava vale; título no centro onde a célula é no centro;
//  - o cartão do celular segue o Layout; cores só pelo tema (Amarelo e Azul).
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const CHAVE = 'storeInfo.colunasOcultas'
const { descriptor, errors } = parse(ler(REL), { filename: REL })
assert.deepEqual(errors, [])
const compiled = compileScript(descriptor, { id: 'store-m444' })
const template = compileTemplate({ source: descriptor.template.content, filename: REL, id: 'store-m444', compilerOptions: { bindingMetadata: compiled.bindings, comments: false } })
assert.deepEqual(template.errors, [])

// ═══════════════════════════════════════════════ dados falsos
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular'], has_password: false, has_pricing: true, has_integration: false,
  integration_id: null, nf_faturador_id: null, nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null,
  nf_impressao_id: null, nf_impressao_extra_ids: [], etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null,
  uf_restrictions: [], excecoes: [], commercial_team: 1, flex_tag: null, cpf_name: null, server: null, cnpj: null, email: null, phone: null,
  shipping_address: null, return_address: null, observation: null, bling_store_id: null, upseseller: null, archived_at: null, ...extra,
})
const CNPJ1 = '11.111.111/0001-11', CNPJ2 = '22.222.222/0001-22', CNPJ3 = '33.333.333/0001-33'
// 7 do Mercado Livre ("ml" e "mercadolivre" são a mesma plataforma), 2 da Shopee e 1 da Amazon.
const ATIVAS = [
  conta('ml-a', 'mercadolivre', { cnpj: CNPJ1, has_password: true, upseseller: true }),
  conta('ml-b', 'ml', { cnpj: '-' }),
  conta('ml-c', 'mercadolivre', { cnpj: '—', upseseller: false }),
  conta('ml-d', 'mercadolivre', { cnpj: '  ' }),
  conta('ml-e', 'ml', { cnpj: CNPJ2 }),
  conta('ml-f', 'mercadolivre'),
  conta('ml-g', 'mercadolivre'),
  conta('sh-a', 'shopee', { cnpj: CNPJ1, has_integration: true }),
  conta('sh-b', 'shopee', { has_pricing: false, has_password: true }),
  conta('am-a', 'amazon', { email: 'a@exemplo.test' }),
]
const ARQUIVADAS = [conta('velha', 'temu', { cnpj: CNPJ3, archived_at: '2026-11-01' }), conta('velha-ml', 'ml', { cnpj: CNPJ2, archived_at: '2026-11-01' })]

// ═══════════════════════════════════════════════ a página de verdade
const libs = {}
function lib(nome) {
  if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, require)
  return libs[nome]
}
const tick = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) }

async function mount({ admin = true, guardado, contas = ATIVAS } = {}) {
  const banco = structuredClone(contas), arquivadas = structuredClone(ARQUIVADAS)
  const calls = [], montados = []
  const armazenado = new Map(guardado === undefined ? [] : [[CHAVE, guardado]])
  const localStorage = {
    getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null),
    setItem: (k, v) => { armazenado.set(k, String(v)) },
  }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } } } })
  const globals = {
    ref: Vue.ref, reactive: Vue.reactive, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (f) => montados.push(f), onBeforeUnmount: () => {}, definePageMeta: () => {},
    useIsAdmin: () => Vue.computed(() => auth.user.role === 'admin'), useAuthStore: () => auth, useCan: () => Vue.computed(() => true),
    useApi: () => ({ api: async (url, options = {}) => {
      calls.push([options.method ?? 'GET', url, options.body])
      if (options.method === 'PATCH') {
        const c = banco.find((x) => url.endsWith(`/${x.id}`))
        return structuredClone(Object.assign(c, options.body))
      }
      if (url.endsWith('/department')) return void banco.find((x) => url.includes(`/${x.id}/`)).departments.push(options.body.department)
      if (options.method === 'POST' && url === '/api/pricing/store-info') {
        const nova = conta('nova', options.body.platform, { account_name: options.body.account_name ?? null })
        banco.push(nova)
        return structuredClone(nova)
      }
      if (url.startsWith('/api/pricing/store-info')) return structuredClone(url.includes('archived=true') ? arquivadas : banco)
      if (url === '/api/produto-cadastros/listas') return { tags_envio: ['.sp'] }
      return []
    } }),
    confirm: () => true, navigator: { clipboard: { writeText: async () => {} } },
    document: { addEventListener() {}, removeEventListener() {}, getElementById: () => null },
    window: { innerWidth: 1280, innerHeight: 800, addEventListener() {}, removeEventListener() {} },
    setTimeout: () => 1, localStorage,
  }
  const requireMock = (name) => {
    if (name === 'vue') return { ...Vue, withAsyncContext: (fn) => [fn(), () => {}] }
    if (name === '~/lib/menuCelula') return { vMenuCelula: {} }
    if (name.startsWith('~/lib/')) return lib(name)
    if (name === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': icone }) }) })
    // O menu do Layout ▾ desenhado aberto, no lugar (popover-root, popover-content…).
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
    return require(name)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globals), transpile(compiled.content))(requireMock, mod, mod.exports, ...Object.values(globals))
  const raw = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  for (const f of montados) await f()
  await tick()
  const s = Vue.proxyRefs(raw)
  async function html() {
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => raw, render: t.exports.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { s, html, calls, armazenado, banco }
}

// ═══════════════════════════════════════════════ leitura do HTML
const limpa = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const linhas = (h) => [...h.matchAll(/<tr id="store-row-([^"]+)"/g)].map((m) => m[1])
const cabecalho = (h) => [...h.match(/<thead[\s\S]*?<\/thead>/)[0].matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim())
const grupos = (h) => [...h.matchAll(/<tr class="bg-muted\/60"><td colspan="(\d+)"[^>]*>([\s\S]*?)<\/td><\/tr>/g)].map((m) => [limpa(m[2]), Number(m[1])])
const cartoes = (h) => [...h.matchAll(/<h2 class="text-\[11px\] font-bold leading-4 tracking-\[0\.55px\] text-muted-foreground">([^<]*)<\/h2>/g)].map((m) => m[1].trim())
const barraDe = (t) => { const h = t.replace(/<popover-portal>[\s\S]*?<\/popover-portal>/, ''), i = h.indexOf('data-cadastros-barra'); return h.slice(i, h.indexOf('</div></div>', i)) }
const ordemDe = (h) => [...barraDe(h).matchAll(/data-(?:acao|campo)="([^"]+)"/g)].map((m) => m[1])
const menuDe = (h) => h.slice(h.indexOf('<popover-content>'), h.indexOf('</popover-content>'))
const classeDe = (h, acao) => new RegExp(`<button type="button" class="([^"]*)"[^>]*data-acao="${acao}"`).exec(h)?.[1]
const celulasDaLinha = (h, id) => (h.match(new RegExp(`<tr id="store-row-${id}"[\\s\\S]*?</tr>`))[0].match(/<td[\s>]/g) || []).length
const rotulos = (s, chave) => s.opcoes[chave].map((o) => o.rotulo)

;(async () => {
  const TITULOS = ['Plataforma', 'Conta', 'Faturador', 'Faturador produto', 'Etiqueta', 'Horário Etiqueta', 'Impressão', 'Responsável', 'Equipe',
    'Servidor', 'CNPJ', 'Banco', 'E-mail', 'Fone', 'Senha', 'End. Envio', 'End. Devolução', 'Flex', 'Obs', 'Tipo', 'Tab. Preço', 'Integração', 'Bling ID',
    'Upseller', 'Restrição', 'Exceções']

  // ─────────────── 1) a barra e o menu
  {
    const { s, html } = await mount()
    const h = await html()
    assert.deepEqual(ordemDe(h), ['busca', 'layout', 'atualizar', 'arquivadas', 'nova-conta'], 'busca | Layout | Atualizar | Arquivadas | Nova conta')
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0', 'Layout sem filtro: botão comum')
    assert.equal(classeDe(h, 'arquivadas'), classeDe(h, 'atualizar'), 'Arquivadas com a classe do Atualizar')
    assert.equal(classeDe(h, 'atualizar'), 'btn btn-sm btn-primary h-7 py-0')
    assert.match(barraDe(h), /data-acao="arquivadas"[^>]*><i data-icone="Archive"[^>]*><\/i> Arquivadas/, 'o ícone de hoje')
    assert.doesNotMatch(h, /Todas plataformas|data-campo="plataforma"/, 'saiu o menu de plataforma')

    // O cabeçalho de hoje (26 colunas, com o Banco da M-446, + a dos botões) e o menu com as mesmas, na ordem, sem a dos botões.
    assert.deepEqual(cabecalho(h), [...TITULOS, ''])
    const menu = menuDe(h)
    const itens = [...menu.matchAll(/data-layout-item="([^"]+)"[\s\S]*?<span class="truncate">([^<]*)<\/span>/g)]
    assert.deepEqual(itens.map((m) => m[2]), TITULOS, 'as colunas na ordem e com o nome do cabeçalho')
    assert.deepEqual(itens.map((m) => m[1]), s.COLUNAS.map((c) => c.chave))
    assert.equal(s.COLUNAS.length, 26, 'a coluna dos botões não entra')
    assert.equal((menu.match(/<input type="checkbox" class="size-4 shrink-0 accent-primary" checked>/g) || []).length, 26, 'tudo marcado')
    assert.match(menu, /^<popover-content><div class="flex h-6 items-center gap-2 px-1 text-xs"><button[^>]*>Marcar todas<\/button><span[^>]*>·<\/span><button[^>]*>Limpar<\/button>/, 'no alto: Marcar todas · Limpar')
    assert.equal((menu.match(/data-layout-filtrar="[^"]+">\s*Filtrar\s*</g) || []).length, 26, '"Filtrar" em cada coluna')

    // Quem só vê: a mesma barra sem a Nova conta, com o Layout.
    const leitor = await mount({ admin: false })
    assert.deepEqual(ordemDe(await leitor.html()), ['busca', 'layout', 'atualizar', 'arquivadas'])
  }

  // ─────────────── 2) os valores do "Filtrar": como a célula mostra, A–Z, "(em branco)" no fim
  {
    const { s, html, calls } = await mount()
    assert.deepEqual(rotulos(s, 'platform'), ['Amazon', 'ML', 'Shopee'])
    assert.deepEqual(rotulos(s, 'cnpj'), [CNPJ1, CNPJ2, '(em branco)'], 'vazio, "-" e "—" são o "(em branco)", no fim')
    assert.deepEqual(rotulos(s, 'has_pricing'), ['Não', 'Sim'], 'Tab. Preço: Sim ou Não')
    assert.deepEqual(rotulos(s, 'has_integration'), ['Não', 'Sim'], 'Integração: Sim ou Não')
    assert.deepEqual(rotulos(s, 'upseseller'), ['Não', 'Sim', '(em branco)'])
    assert.deepEqual(rotulos(s, 'commercial_team'), ['Equipe 1'])
    assert.deepEqual(rotulos(s, 'etiqueta_horarios'), ['contínuo'])
    assert.deepEqual(rotulos(s, 'departments'), ['Cel'])
    assert.deepEqual(rotulos(s, 'email'), ['a@exemplo.test', '(em branco)'])
    // Quem só vê tem também o sábado na célula do Horário.
    const sabado = { contas: ATIVAS.map((c) => (c.id === 'ml-a' ? { ...c, etiqueta_sabado_horario: '11:00', etiqueta_sabado_tags: 'ci' } : c)) }
    const soVe = await mount({ admin: false, ...sabado })
    assert.deepEqual(rotulos(soVe.s, 'etiqueta_horarios'), ['contínuo', 'contínuo, Sábado: 11:00 · ci'])
    assert.match(await soVe.html(), /contínuo\s*<\/span><p class="mt-1 select-text">Sábado: 11:00 · ci<\/p>/, 'a célula')
    assert.deepEqual(rotulos((await mount(sabado)).s, 'etiqueta_horarios'), ['contínuo'], 'o administrador vê só o horário')
    // Senha: só a máscara; nunca lê a senha.
    assert.deepEqual(rotulos(s, 'password'), ['••••••••', '(em branco)'])
    s.alternarQuadro('password')
    s.alternarQuadro('platform')
    const h = await html()
    assert.ok(calls.every(([, u]) => !u.endsWith('/password')), 'o Filtrar não lê a senha')
    // O quadro vai até o item seguinte do menu (Conta).
    const quadro = h.slice(h.indexOf('data-quadro="platform"'), h.indexOf('data-layout-item="account_name"'))
    assert.ok(quadro.length > 0)
    assert.deepEqual([...quadro.matchAll(/<label[^>]*title="([^"]+)"/g)].map((m) => m[1]), ['Amazon', 'ML', 'Shopee'], 'o quadro, A–Z')
    assert.match(quadro, /Marcar todas<\/button><span[^>]*>·<\/span><button[^>]*>Limpar</)
    assert.match(h, /data-quadro="password"/)
  }

  // ─────────────── 3) Plataforma › Filtrar só ML; esconder o CNPJ; recarregar (o exemplo da foto 3)
  {
    const p = await mount()
    const { s } = p
    s.marcarValores('platform', false)
    s.marcarValor('platform', 'ML', true)
    await tick()
    let h = await p.html()
    assert.equal(s.layoutLigado, true)
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground', 'Layout cheio na cor do tema')
    assert.match(menuDe(h), /data-layout-filtrar="platform">\s*Filtro ligado\s*</, '"Filtro ligado"')
    assert.match(menuDe(h), /data-layout-filtrar="cnpj">\s*Filtrar\s*</)
    assert.deepEqual(grupos(h), [['ML · 7 CONTAS', 27]], 'só o grupo do Mercado Livre, 7 contas')
    assert.deepEqual(linhas(h).sort(), ['ml-a', 'ml-b', 'ml-c', 'ml-d', 'ml-e', 'ml-f', 'ml-g'])
    assert.deepEqual(cartoes(h), ['ML · 7 CONTAS'], 'o cartão do celular também')
    assert.match(limpa(h), /7 contas/)

    // Esconder o CNPJ: some do cabeçalho, das linhas e do cartão; o grupo fica com 26.
    s.mostrarColuna('cnpj', false)
    await tick()
    h = await p.html()
    assert.deepEqual(cabecalho(h), [...TITULOS.filter((t) => t !== 'CNPJ'), ''])
    assert.deepEqual(grupos(h), [['ML · 7 CONTAS', 26]])
    assert.equal(celulasDaLinha(h, 'ml-a'), 26)
    assert.doesNotMatch(h, /<dt>CNPJ<\/dt>/, 'sem o CNPJ no cartão')
    assert.match(h, /<dt>E-mail<\/dt>/)
    assert.match(menuDe(h), /data-layout-item="cnpj"[^>]*><label[^>]*><input type="checkbox" class="size-4 shrink-0 accent-primary"><span/, 'caixinha desmarcada')
    assert.equal(p.armazenado.get(CHAVE), 'cnpj', 'no navegador, só as escondidas')
    assert.deepEqual([...p.armazenado.keys()], [CHAVE], 'os filtros não ficam')

    // Recarregar: o CNPJ segue escondido e o filtro volta a "Filtrar".
    const de_novo = await mount({ guardado: p.armazenado.get(CHAVE) })
    h = await de_novo.html()
    assert.deepEqual(de_novo.s.colunasOcultas, ['cnpj'])
    assert.equal(de_novo.s.layoutLigado, false)
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0')
    assert.match(menuDe(h), /data-layout-filtrar="platform">\s*Filtrar\s*</)
    assert.deepEqual(grupos(h).map(([t]) => t), ['AMAZON · 1 CONTA', 'ML · 7 CONTAS', 'SHOPEE · 2 CONTAS'], 'A–Z, como hoje')

    // Título e células no mesmo lugar com a Plataforma escondida: a 1ª coluna à vista vai para a
    // esquerda (globals.css), menos as de célula sempre no centro.
    s.mostrarColuna('platform', false)
    await tick()
    const titulos = (await p.html()).match(/<thead[\s\S]*?<\/thead>/)[0]
    for (const titulo of ['Conta', 'Senha', 'Tipo']) {
      assert.match(titulos, new RegExp(`<th class="[^"]*\\btext-center\\b[^"]*">${titulo}</th>`), `${titulo}: título no centro`)
    }

    // Marcar todas · Limpar das colunas.
    s.marcarColunas(false)
    await tick()
    assert.equal(s.totalColunas, 1, 'só a dos botões')
    assert.equal(s.larguraNovaConta, 1, 'a célula larga da Nova conta: no mínimo 1')
    s.marcarColunas(true)
    await tick()
    assert.deepEqual(s.colunasOcultas, [])
    assert.equal(p.armazenado.get(CHAVE), '')
  }

  // ─────────────── 4) chave estragada ou com código desconhecido: ignorada
  for (const [guardado, esperado] of [['{lixo', []], ['cnpj,,desconhecida,CNPJ, email ,cnpj', ['cnpj', 'email']], ['', []], ['banco', ['banco']]]) {
    const { s, html } = await mount({ guardado })
    assert.deepEqual(s.colunasOcultas, esperado, `guardado: ${JSON.stringify(guardado)}`)
    assert.equal(cabecalho(await html()).length, 27 - esperado.length)
  }

  // ─────────────── 5) Busca e filtros juntos; o filtro que esconde tudo; a linha da Nova conta
  {
    const p = await mount()
    const { s } = p
    s.search = 'ml-'
    s.marcarValor('cnpj', CNPJ1, false)
    await tick()
    let h = await p.html()
    assert.deepEqual(linhas(h).sort(), ['ml-b', 'ml-c', 'ml-d', 'ml-e', 'ml-f', 'ml-g'], 'busca e filtro valem juntos')
    assert.deepEqual(grupos(h), [['ML · 6 CONTAS', 27]], '"N contas" = só as visíveis')

    // Esconder tudo: o vazio de hoje, com o colSpan das colunas à vista.
    s.mostrarColuna('cnpj', false)
    s.mostrarColuna('platform', false)
    s.marcarValores('account_name', false)
    await tick()
    h = await p.html()
    assert.deepEqual(linhas(h), [])
    assert.deepEqual(grupos(h), [], 'grupo sem conta visível some')
    assert.match(h, /<td colspan="25" class="text-center py-8 text-muted-foreground">Nenhuma conta cadastrada\.<\/td>/)
    assert.match(h, /Nenhuma conta encontrada\./, 'o cartão do celular também')

    // A linha da Nova conta não passa pelo filtro e tem a plataforma e o nome (a Plataforma está escondida).
    s.openAdd()
    h = await p.html()
    const nova = h.match(/<tr class="bg-blue-50\/40[\s\S]*?<\/tr>/)[0]
    assert.match(nova, /<select[^>]*>[\s\S]*<\/select>/, 'o campo da plataforma fica')
    assert.match(nova, /id="new-store-account"/, 'o campo do nome fica')
    assert.match(nova, /<td colspan="22" [^>]*data-nova-conta-larga/, 'célula larga = 25 à vista − 3')
    const largura = [...nova.matchAll(/<td(?: colspan="(\d+)")?/g)].reduce((t, m) => t + Number(m[1] || 1), 0)
    assert.equal(largura, s.totalColunas)
    assert.doesNotMatch(h, /Nenhuma conta cadastrada/)
    // Gravada, a conta nova aparece mesmo com o filtro.
    s.newRow.account_name = 'nova'
    await s.submitNew()
    assert.ok(linhas(await p.html()).includes('nova'))
  }

  // ─────────────── 6) "carregando…" com o colSpan das colunas à vista
  {
    const { s, html } = await mount({ guardado: 'cnpj,email' })
    s.items = []
    s.loading = true
    assert.match(await html(), /<td colspan="25" class="text-center py-6 text-muted-foreground"><i[^>]*><\/i>\s*carregando…\s*<\/td>/)
  }

  // ─────────────── 7) editar uma conta filtrada não a some; Atualizar e Ativas/Arquivadas mantêm tudo
  {
    const p = await mount()
    const { s } = p
    s.marcarValores('cnpj', false)
    s.marcarValor('cnpj', CNPJ1, true)
    s.mostrarColuna('email', false)
    await tick()
    assert.deepEqual(linhas(await p.html()).sort(), ['ml-a', 'sh-a'])

    // ml-a passa para um CNPJ desmarcado e sh-a para um CNPJ novo: as duas ficam na tela.
    const linha = (id) => s.items.find((r) => r.id === id)
    for (const [id, cnpj] of [['ml-a', CNPJ2], ['sh-a', CNPJ3]]) {
      await s.startEdit(linha(id), 'cnpj')
      s.editValue = cnpj
      await s.commitEdit()
    }
    await tick()
    assert.equal(linha('ml-a').cnpj, CNPJ2)
    assert.deepEqual(linhas(await p.html()).sort(), ['ml-a', 'sh-a'], 'editar não some com a conta')
    assert.ok(rotulos(s, 'cnpj').includes(CNPJ3) && !s.filtros.cnpj.includes(CNPJ3), 'valor novo entra marcado')

    // Gravar o Tipo relê a lista: também é edição e ninguém some.
    await s.toggleDepartment(linha('sh-a'), 'mala', { checked: true })
    await tick()
    assert.deepEqual(linha('sh-a').departments, ['celular', 'mala'])
    assert.deepEqual(linhas(await p.html()).sort(), ['ml-a', 'sh-a'], 'o Tipo de uma não some com a outra')

    // A busca ou o filtro que muda enquanto o Tipo relê a lista vale quando ela chega.
    const naLeitura = async (mudar) => {
      const gravando = s.toggleDepartment(linha('sh-a'), 'eletro', { checked: true })
      while (!s.loading) await null
      mudar()
      await gravando
      await tick()
      return linhas(await p.html()).sort()
    }
    assert.deepEqual(await naLeitura(() => { s.search = 'shopee' }), ['sh-a'], 'a busca digitada no meio vale')
    s.search = ''
    await tick()
    assert.deepEqual(await naLeitura(() => s.marcarValor('platform', 'Shopee', false)), [], 'o filtro marcado no meio vale')
    s.marcarValor('platform', 'Shopee', true)
    await tick()

    // Atualizar: a lista se refaz com os filtros, a busca e as colunas de antes.
    await s.load()
    await tick()
    assert.deepEqual(linhas(await p.html()), ['sh-a'], 'ml-a sai (CNPJ desmarcado); sh-a fica (CNPJ novo, marcado)')
    assert.equal(s.layoutLigado, true)
    assert.deepEqual(s.colunasOcultas, ['email'])

    // Arquivadas e de volta: busca, filtros e colunas ficam.
    s.search = 'velha'
    await tick()
    s.toggleArchivedView()
    await tick()
    let h = await p.html()
    assert.equal(s.archivedView, true)
    assert.deepEqual(linhas(h), ['velha'], 'nas Arquivadas, o mesmo filtro do CNPJ (o da velha-ml está desmarcado) e a mesma busca')
    assert.equal(classeDe(h, 'arquivadas'), classeDe(h, 'atualizar'), 'Ativas: a mesma cor do Atualizar')
    assert.match(barraDe(h), /data-acao="arquivadas"[^>]*>[\s\S]*?Ativas/)
    assert.ok(!ordemDe(h).includes('nova-conta'), 'nas Arquivadas, sem Nova conta (como hoje)')
    assert.deepEqual(rotulos(s, 'platform'), ['ML', 'Temu'], 'os valores vêm da lista aberta')
    assert.equal(s.search, 'velha')
    s.toggleArchivedView()
    await tick()
    s.search = ''
    await tick()
    h = await p.html()
    assert.deepEqual(linhas(h), ['sh-a'], 'de volta às Ativas, o mesmo filtro')
    assert.deepEqual(s.colunasOcultas, ['email'])
    assert.ok(p.calls.some(([m, u]) => m === 'GET' && u === '/api/pricing/store-info?archived=true'), '?archived=true como hoje')
  }

  // ─────────────── 8) temas: cores só pelo tema (Amarelo e Azul)
  {
    const t = descriptor.template.content
    const b = t.slice(t.indexOf('<template #barra>'), t.indexOf('</CadastrosTopo>'))
    assert.doesNotMatch(b, /#[0-9a-fA-F]{3,6}\b|rgb\(|(bg|text|border)-(blue|yellow|amber|sky|white|gray|emerald)\b/, 'a barra e o menu só com as cores do tema')
    assert.doesNotMatch(b.replace(/<!--[\s\S]*?-->/g, ''), /bling/i, 'texto novo não cita o Bling')
    const css = ler('assets/css/globals.css')
    assert.match(css, /\.btn-primary\s+\{ @apply bg-primary text-primary-foreground border-primary/)
    for (const tema of ['amarelo', 'azul']) {
      assert.match(css, new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*--primary: [^;]+;[^}]*--primary-foreground: [^;]+;`), `${tema}: a cor do tema`)
    }
  }
  console.log('store-info-layout-m444: ok')
})().catch((e) => { console.error(e); process.exit(1) })
