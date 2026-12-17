// Run from apps/web: node tests/store-info-layout-m444.cjs
// M-444 (Harry 04/12/2026): Cadastros › Contas sem o menu de plataforma e com o Layout ▾ (as colunas e o
// "Filtrar" de cada uma), como o do Consórcio. A página de verdade (setup + HTML de SSR) com o topo de
// Cadastros de verdade e a API falsa; só dados FALSOS, nenhuma rede. Trava:
//  - a barra: busca | Layout | Atualizar | Arquivadas | + Incluir (M-568; antes Nova conta); Arquivadas/Ativas com a
//    classe do Atualizar;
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
// M-472 (04/12/2026): a ordem das colunas, arrastando a linha no Layout ▾ (com a peça comum de verdade,
// composables/useOrdemColunas.ts; as regras dela em tests/ordem-colunas.cjs).
// M-568 (06/12/2026): a 1ª coluna é a da caixinha de seleção (sem título, sempre à vista); saiu a última, a
// dos botões (Arquivar/Desarquivar e lixeira de cada conta). O resto em tests/store-info-selecao-m568.cjs.
// M-980 (16/12/2026): a coluna "Tipo" virou "Centro de custo" (a mesma chave `departments`), com os nomes do
// cadastro ("Celular", não mais "Cel"). O resto em tests/store-info-centro-custo-m980.cjs.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem, plataformasDeVerdade } = require('./topo-cadastros.cjs')

const REL = 'pages/store-info.vue'
const CHAVE = 'storeInfo.colunasOcultas'
const CHAVE_ORDEM = 'storeInfo.colunasOrdem'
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

async function mount({ admin = true, guardado, ordemGuardada, contas = ATIVAS, colunasDoGrupo } = {}) {
  const banco = structuredClone(contas), arquivadas = structuredClone(ARQUIVADAS)
  const calls = [], montados = []
  const armazenado = new Map([[CHAVE, guardado], [CHAVE_ORDEM, ordemGuardada]].filter(([, v]) => v !== undefined))
  let ordem // o que a peça da ordem deu à tela (o `mover` é o soltar do arrasto)
  const localStorage = {
    getItem: (k) => (armazenado.has(k) ? armazenado.get(k) : null),
    setItem: (k, v) => { armazenado.set(k, String(v)) },
    removeItem: (k) => { armazenado.delete(k) },
  }
  const auth = Vue.reactive({ user: { role: admin ? 'admin' : 'user', status: 'active', permissions: { lojas_info: { view: true } }, colunas: colunasDoGrupo ?? {} } })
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
      if (url === '/api/nf-cadastro/faturadores') return [{ id: 'f1', nome: 'Faturador Um' }]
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
    if (name === '~/composables/useOrdemColunas') {
      const peca = pecaDaOrdem({ onMounted: globals.onMounted, localStorage })
      return { useOrdemColunas: (...a) => (ordem = peca.useOrdemColunas(...a)) }
    }
    // M-568: a peça de seleção da M-550 (composables/useSelecaoLote.ts), a de verdade.
    if (name === '~/composables/useSelecaoLote') return lib(name)
    if (name.startsWith('~/lib/')) return lib(name)
    if (name === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': icone }) }) })
    // O menu do Layout ▾ desenhado aberto, no lugar (popover-root, popover-content…).
    if (name === 'reka-ui') return new Proxy({}, { get: (_, nome) => ({ inheritAttrs: false, setup: (_p, { slots }) => () => Vue.h(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase()), slots.default?.()) }) })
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
  async function html() {
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))(requireMock, t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => raw, render: t.exports.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user: auth.user, rota: '/store-info' })
    app.component('Button', { setup: (_p, { slots }) => () => Vue.h('button', slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { s, html, calls, armazenado, banco, ordem }
}

// ═══════════════════════════════════════════════ leitura do HTML
const limpa = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const linhas = (h) => [...h.matchAll(/<tr id="store-row-([^"]+)"/g)].map((m) => m[1])
const cabecalho = (h) => [...h.match(/<thead[\s\S]*?<\/thead>/)[0].matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim())
const grupos = (h) => [...h.matchAll(/<tr class="bg-muted\/60"><td colspan="(\d+)"[^>]*>([\s\S]*?)<\/td><\/tr>/g)].map((m) => [limpa(m[2]), Number(m[1])])
// M-782: o título do cartão ganhou o símbolo na frente (flex), o texto é o mesmo da linha de grupo.
const cartoes = (h) => [...h.matchAll(/<h2 class="flex items-center gap-1\.5 text-\[11px\] font-bold leading-4 tracking-\[0\.55px\] text-muted-foreground">([\s\S]*?)<\/h2>/g)].map((m) => limpa(m[1]))
const barraDe = (t) => { const h = t.replace(/<popover-portal>[\s\S]*?<\/popover-portal>/, ''), i = h.indexOf('data-cadastros-barra'); return h.slice(i, h.indexOf('</div></div>', i)) }
const ordemDe = (h) => [...barraDe(h).matchAll(/data-(?:acao|campo)="([^"]+)"/g)].map((m) => m[1])
const menuDe = (h) => h.slice(h.indexOf('<popover-content>'), h.indexOf('</popover-content>'))
const classeDe = (h, acao) => new RegExp(`<button type="button" class="([^"]*)"[^>]*data-acao="${acao}"`).exec(h)?.[1]
const celulasDaLinha = (h, id) => (h.match(new RegExp(`<tr id="store-row-${id}"[\\s\\S]*?</tr>`))[0].match(/<td[\s>]/g) || []).length
const itensDe = (h) => [...menuDe(h).matchAll(/data-layout-item="([^"]+)"[\s\S]*?<span class="truncate">([^<]*)<\/span>/g)]
const rotulos = (s, chave) => s.opcoes[chave].map((o) => o.rotulo)

;(async () => {
  const TITULOS = ['Plataforma', 'Conta', 'Faturador', 'Faturador produto', 'Etiqueta', 'Horário Etiqueta', 'Impressão', 'Responsável', 'Equipe',
    'Servidor', 'CNPJ', 'Banco', 'E-mail', 'Fone', 'Senha', 'End. Envio', 'End. Devolução', 'Flex', 'Obs', 'Centro de custo', 'Vendas', 'Integração',
    'Upseller', 'Restrição'] // M-676: a Exceções saiu (as regras ficam na janela da Restrição); M-996: o Bling ID também

  // ─────────────── 1) a barra e o menu
  {
    const { s, html } = await mount()
    const h = await html()
    assert.deepEqual(ordemDe(h), ['busca', 'layout', 'atualizar', 'arquivadas', 'incluir'], 'busca | Layout | Atualizar | Arquivadas | + Incluir')
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0', 'Layout sem filtro: botão comum')
    assert.equal(classeDe(h, 'arquivadas'), classeDe(h, 'atualizar'), 'Arquivadas com a classe do Atualizar')
    assert.equal(classeDe(h, 'atualizar'), 'btn btn-sm btn-primary h-7 py-0')
    assert.match(barraDe(h), /data-acao="arquivadas"[^>]*><i data-icone="Archive"[^>]*><\/i> Arquivadas/, 'o ícone de hoje')
    assert.doesNotMatch(h, /Todas plataformas|data-campo="plataforma"/, 'saiu o menu de plataforma')

    // O cabeçalho de hoje (a da caixinha, M-568, + 24 colunas, com o Banco da M-446, sem a Exceções da M-676 e sem o Bling ID da M-996) e o menu com as 24, na ordem, sem a da caixinha.
    assert.deepEqual(cabecalho(h), ['', ...TITULOS])
    const menu = menuDe(h)
    const itens = itensDe(h)
    assert.deepEqual(itens.map((m) => m[2]), TITULOS, 'as colunas na ordem e com o nome do cabeçalho')
    assert.deepEqual(itens.map((m) => m[1]), s.COLUNAS.map((c) => c.chave))
    assert.equal(s.COLUNAS.length, 24, 'a coluna da caixinha não entra')
    assert.equal((menu.match(/<input type="checkbox" class="size-4 shrink-0 accent-primary" checked>/g) || []).length, 24, 'tudo marcado')
    assert.match(menu, /^<popover-content><div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap px-1 text-xs"><button[^>]*>Marcar todas<\/button><span[^>]*>·<\/span><button[^>]*>Limpar<\/button><span[^>]*>·<\/span><button type="button" class="text-primary hover:underline" data-layout-colunas="ordem-original">Ordem original<\/button><\/div>/, 'no alto, numa linha, 6px entre eles: Marcar todas · Limpar · Ordem original')
    assert.equal((menu.match(/data-layout-filtrar="[^"]+">\s*Filtrar\s*</g) || []).length, 24, '"Filtrar" em cada coluna')

    // Quem só vê: a mesma barra sem o + Incluir, com o Layout.
    const leitor = await mount({ admin: false })
    assert.deepEqual(ordemDe(await leitor.html()), ['busca', 'layout', 'atualizar', 'arquivadas'])
  }

  // ─────────────── 2) os valores do "Filtrar": como a célula mostra, A–Z, "(em branco)" no fim
  {
    const { s, html, calls } = await mount()
    assert.deepEqual(rotulos(s, 'platform'), ['Amazon', 'ML', 'Shopee'])
    assert.deepEqual(rotulos(s, 'cnpj'), [CNPJ1, CNPJ2, '(em branco)'], 'vazio, "-" e "—" são o "(em branco)", no fim')
    assert.deepEqual(rotulos(s, 'has_pricing'), ['Não', 'Sim'], 'Vendas: Sim ou Não')
    assert.deepEqual(rotulos(s, 'has_integration'), ['Não', 'Sim'], 'Integração: Sim ou Não')
    assert.deepEqual(rotulos(s, 'upseseller'), ['Não', 'Sim', '(em branco)'])
    assert.deepEqual(rotulos(s, 'commercial_team'), ['Equipe 1'])
    assert.deepEqual(rotulos(s, 'etiqueta_horarios'), ['contínuo'])
    assert.deepEqual(rotulos(s, 'departments'), ['Celular'], 'M-980: o nome do centro de custo')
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
    assert.deepEqual(grupos(h), [['ML', 25]], 'só o grupo do Mercado Livre (M-782: sem a contagem)')
    assert.deepEqual(linhas(h).sort(), ['ml-a', 'ml-b', 'ml-c', 'ml-d', 'ml-e', 'ml-f', 'ml-g'])
    assert.deepEqual(cartoes(h), ['ML'], 'o cartão do celular também')
    assert.match(limpa(h), /7 contas/)

    // Esconder o CNPJ: some do cabeçalho, das linhas e do cartão; o grupo fica com 24.
    s.mostrarColuna('cnpj', false)
    await tick()
    h = await p.html()
    assert.deepEqual(cabecalho(h), ['', ...TITULOS.filter((t) => t !== 'CNPJ')])
    assert.deepEqual(grupos(h), [['ML', 24]])
    assert.equal(celulasDaLinha(h, 'ml-a'), 24)
    assert.doesNotMatch(h, /<dt>CNPJ<\/dt>/, 'sem o CNPJ no cartão')
    assert.match(h, /<dt>E-mail<\/dt>/)
    assert.match(menuDe(h), /data-layout-item="cnpj"[^>]*><span class="ordem-alca"[^>]*><\/span><label[^>]*><input type="checkbox" class="size-4 shrink-0 accent-primary"><span/, 'caixinha desmarcada')
    assert.equal(p.armazenado.get(CHAVE), 'cnpj', 'no navegador, só as escondidas')
    assert.deepEqual([...p.armazenado.keys()], [CHAVE], 'os filtros não ficam')

    // Recarregar: o CNPJ segue escondido e o filtro volta a "Filtrar".
    const de_novo = await mount({ guardado: p.armazenado.get(CHAVE) })
    h = await de_novo.html()
    assert.deepEqual(de_novo.s.colunasOcultas, ['cnpj'])
    assert.equal(de_novo.s.layoutLigado, false)
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0')
    assert.match(menuDe(h), /data-layout-filtrar="platform">\s*Filtrar\s*</)
    assert.deepEqual(grupos(h).map(([t]) => t), ['AMAZON', 'ML', 'SHOPEE'], 'A–Z, como hoje')

    // Título e células no mesmo lugar com a Plataforma escondida: a 1ª coluna à vista vai para a
    // esquerda (globals.css), menos as de célula sempre no centro.
    s.mostrarColuna('platform', false)
    await tick()
    const titulos = (await p.html()).match(/<thead[\s\S]*?<\/thead>/)[0]
    for (const titulo of ['Conta', 'Senha', 'Centro de custo']) {
      assert.match(titulos, new RegExp(`<th class="[^"]*\\btext-center\\b[^"]*"[^>]*>${titulo}</th>`), `${titulo}: título no centro`)
    }

    // Marcar todas · Limpar das colunas.
    s.marcarColunas(false)
    await tick()
    assert.equal(s.totalColunas, 1, 'só a da caixinha')
    assert.equal(s.larguraNovaConta, 1, 'a célula larga da conta nova: no mínimo 1')
    s.marcarColunas(true)
    await tick()
    assert.deepEqual(s.colunasOcultas, [])
    assert.equal(p.armazenado.get(CHAVE), '')
  }

  // ─────────────── 4) chave estragada ou com código desconhecido: ignorada
  for (const [guardado, esperado] of [['{lixo', []], ['cnpj,,desconhecida,CNPJ, email ,cnpj', ['cnpj', 'email']], ['', []], ['banco', ['banco']]]) {
    const { s, html } = await mount({ guardado })
    assert.deepEqual(s.colunasOcultas, esperado, `guardado: ${JSON.stringify(guardado)}`)
    assert.equal(cabecalho(await html()).length, 25 - esperado.length)
  }

  // ─────────────── M-996 (17/12/2026): a coluna Bling ID saiu da tela (o dado segue na API e na conta).
  // O Layout guardado com 'bling_store_id' (nas escondidas e na ordem) abre sem erro e sem ela.
  {
    const contas = ATIVAS.map((c, i) => ({ ...c, bling_store_id: `99${i}1` }))
    const p = await mount({ contas, guardado: 'bling_store_id,cnpj', ordemGuardada: JSON.stringify(['bling_store_id', 'cnpj', 'platform', 'account_name']) })
    const h = await p.html()
    assert.ok(!p.s.COLUNAS.some((c) => c.chave === 'bling_store_id'), 'fora da lista de colunas')
    assert.deepEqual(p.s.colunasOcultas, ['cnpj'], 'a escondida que saiu é ignorada')
    assert.doesNotMatch(h, /Bling|bling_store_id|99\d1/, 'nem título, nem célula, nem cartão do celular, nem menu Layout')
    const semEla = await mount({ contas, guardado: 'cnpj', ordemGuardada: JSON.stringify(['cnpj', 'platform', 'account_name']) })
    assert.deepEqual(itensDe(h).map((m) => m[1]), itensDe(await semEla.html()).map((m) => m[1]), 'a ordem guardada vale, como se ela nunca tivesse estado lá')
    assert.equal(itensDe(h)[0][1], 'cnpj')
    assert.equal(itensDe(h).length, 24)
    assert.equal(cabecalho(h).length, 24, 'a caixinha + 23 (o CNPJ escondido)')
    assert.equal(celulasDaLinha(h, 'ml-a'), 24)
    assert.ok(p.s.items.every((r) => /^99\d1$/.test(r.bling_store_id)), 'o dado continua na conta')
    // As Arquivadas e quem só vê: também sem ela.
    p.s.toggleArchivedView()
    await tick()
    assert.deepEqual(linhas(await p.html()).sort(), ['velha', 'velha-ml'])
    assert.doesNotMatch(await p.html(), /Bling/)
    const leitor = await mount({ admin: false, contas, guardado: 'bling_store_id' })
    assert.doesNotMatch(await leitor.html(), /Bling|99\d1/)
    assert.deepEqual(leitor.s.colunasOcultas, [])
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
    assert.deepEqual(grupos(h), [['ML', 25]], 'M-782: o grupo não conta; o contador da barra é que conta as visíveis')
    assert.match(limpa(h), /\b6 contas\b/, 'o contador da barra conta só as 6 à vista')

    // Esconder tudo: o vazio de hoje, com o colSpan das colunas à vista.
    s.mostrarColuna('cnpj', false)
    s.mostrarColuna('platform', false)
    s.marcarValores('account_name', false)
    await tick()
    h = await p.html()
    assert.deepEqual(linhas(h), [])
    assert.deepEqual(grupos(h), [], 'grupo sem conta visível some')
    assert.match(h, /<td colspan="23" class="text-center py-8 text-muted-foreground">Nenhuma conta cadastrada\.<\/td>/)
    assert.match(h, /Nenhuma conta encontrada\./, 'o cartão do celular também')

    // A linha da Nova conta não passa pelo filtro e tem a plataforma e o nome (a Plataforma está escondida).
    s.openAdd()
    h = await p.html()
    const nova = h.match(/<tr class="bg-blue-50\/40[\s\S]*?<\/tr>/)[0]
    assert.match(nova, /<select[^>]*>[\s\S]*<\/select>/, 'o campo da plataforma fica')
    assert.match(nova, /id="new-store-account"/, 'o campo do nome fica')
    assert.match(nova, /<td colspan="19" [^>]*data-nova-conta-larga/, 'célula larga = 23 à vista (M-996) − 4 (caixinha, Plataforma, Conta e os botões)')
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
    assert.match(await html(), /<td colspan="23" class="text-center py-6 text-muted-foreground"><i[^>]*><\/i>\s*carregando…\s*<\/td>/)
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
    assert.ok(!ordemDe(h).includes('incluir'), 'nas Arquivadas, sem + Incluir (como o Nova conta de hoje)')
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

  // ─────────────── 9) a ordem das colunas (M-472)
  {
    const trs = (h) => [...h.matchAll(/<tr id="store-row-[\s\S]*?<\/tr>/g)].map((m) => m[0])
    const partes = (h, tag) => h.match(new RegExp(`<${tag}[\\s>][\\s\\S]*?</${tag}>`, 'g'))
    const ths = (h) => partes(h.match(/<thead[\s\S]*?<\/thead>/)[0], 'th')
    const cartao = (h) => h.slice(h.indexOf('<section'), h.indexOf('</section>'))
    const linhaNova = (h) => h.match(/<tr class="bg-blue-50\/40[\s\S]*?<\/tr>/)[0]
    const lado = (celula) => /^<t[hd] class="[^"]*\btext-(left|center)\b/.exec(celula)?.[1]
    // Uma conta com um valor em cada coluna, para nenhuma célula se confundir com outra.
    const CHEIA = conta('cheia', 'shopee', {
      commercial_team: 2, server: 'srv-1', cnpj: CNPJ1, banco_id: 'b1', banco_nome: 'Itaú', email: 'cheia@exemplo.test', phone: '1199', cpf_name: 'Ana',
      has_password: true, shipping_address: 'Rua A', return_address: 'Rua B', flex_tag: '.sp', observation: 'obs', bling_store_id: '77', upseseller: true,
      uf_restrictions: ['AC'], excecoes: [{ tipo: 'sku', termos: ['x'] }], etiqueta_horarios: '10:00', nf_faturador_produto_id: 'f1',
    })
    const contas = [...ATIVAS, CHEIA]

    // De fábrica: a célula e o título de cada coluna, o mesmo lado nos dois (só 4 à esquerda).
    const f = await mount({ contas })
    const FABRICA = f.s.COLUNAS.map((c) => c.chave)
    f.s.openAdd()
    const hf = await f.html()
    assert.deepEqual([...f.armazenado.keys()], [], 'abrir a tela não grava')
    // M-568: a 1ª é a da caixinha de seleção; as colunas vêm depois dela.
    const titulo = Object.fromEntries(ths(hf).map((th, i) => [i ? FABRICA[i - 1] : 'selecao', th]))
    const celulas = Object.fromEntries(trs(hf).map((tr) => [/store-row-([^"]+)/.exec(tr)[1], partes(tr, 'td')]))
    for (const tds of Object.values(celulas)) {
      assert.equal(tds.length, 25)
      assert.match(tds[0], /^<td [^>]*data-coluna="selecao"/, 'a caixinha em 1º')
      assert.deepEqual(tds.slice(1).map(lado), FABRICA.map((c) => lado(titulo[c])))
    }
    assert.deepEqual(FABRICA.filter((c) => lado(titulo[c]) === 'left'), ['platform', 'shipping_address', 'return_address', 'observation'])
    assert.equal(new Set(celulas.cheia).size, 25, 'nenhuma célula igual a outra')

    // Confere a tela inteira numa ordem: menu, cabeçalho e células, 1 para 1; o resto, como de fábrica.
    const confere = (h, ordem, visiveis = ordem) => {
      assert.deepEqual(itensDe(h).map((m) => m[1]), ordem)
      assert.deepEqual(ths(h), ['selecao', ...visiveis].map((c) => titulo[c]), 'cada título com o nome, a dica, a largura e o lado')
      for (const tr of trs(h)) {
        const id = /store-row-([^"]+)/.exec(tr)[1]
        assert.deepEqual(partes(tr, 'td'), [celulas[id][0], ...visiveis.map((c) => celulas[id][1 + FABRICA.indexOf(c)])], `${id}: 1 para 1, a caixinha em 1º`)
      }
    }
    confere(hf, FABRICA)

    // O exemplo do pedido: Banco solto depois de Conta. Na hora, sem reler o servidor; grava só ao soltar.
    const p = await mount({ contas })
    const { s, armazenado, ordem, html } = p
    s.openAdd()
    s.search = 'a'
    s.alternarQuadro('banco')
    await tick()
    const lidas = p.calls.length
    const BANCO_2 = ['platform', 'account_name', 'banco', ...FABRICA.filter((c) => !['platform', 'account_name', 'banco'].includes(c))]
    ordem.mover('banco', 'nf_faturador_id', FABRICA)
    let h = await html()
    confere(h, BANCO_2)
    assert.deepEqual(cabecalho(h).slice(0, 5), ['', 'Plataforma', 'Conta', 'Banco', 'Faturador'])
    assert.equal(cabecalho(h)[cabecalho(h).indexOf('CNPJ') + 1], 'E-mail')
    for (const tr of trs(h)) assert.match(partes(tr, 'td')[3], /^<td [^>]*data-banco-celula/, 'o Banco é uma célula própria')
    assert.deepEqual([p.calls.length, s.search, [...armazenado]], [lidas, 'a', [[CHAVE_ORDEM, JSON.stringify(BANCO_2)]]])
    // A caixa aberta do Filtrar anda com a linha (o mesmo bloco); a alça fora do label; só a linha arrasta.
    const blocos = menuDe(h).split('data-ordem-item="').slice(1)
    assert.deepEqual(blocos.filter((b) => b.includes('data-quadro=')).map((b) => b.match(/^\w+/)[0]), ['banco'])
    for (const b of blocos) assert.match(b, /^\w+"><div class="ordem-linha flex h-6 [^"]*" data-layout-item="\w+"><span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span><label /)
    assert.equal((descriptor.template.content.match(/@pointerdown=/g) || []).length, 1)
    // Ordem própria não acende o Layout.
    assert.equal(s.layoutLigado, false)
    assert.equal(classeDe(h, 'layout'), 'btn btn-sm h-7 py-0')
    // Nova conta, grupos e cartões: como de fábrica.
    s.search = ''
    await tick()
    const igualAFabrica = (h) => {
      assert.equal(linhaNova(h), linhaNova(hf), 'Nova conta: Plataforma e Conta nas 2 primeiras células, a larga e os botões')
      assert.deepEqual(grupos(h), grupos(hf), 'grupos em A–Z, na largura toda')
      assert.equal(cartao(h), cartao(hf), 'os cartões do celular')
      assert.deepEqual(linhas(h), linhas(hf))
    }
    igualAFabrica(await html())

    // Esconder, mostrar, Limpar e Marcar todas não mudam a ordem: a escondida guarda o lugar.
    s.mostrarColuna('banco', false)
    await tick()
    confere(await html(), BANCO_2, BANCO_2.filter((c) => c !== 'banco'))
    s.mostrarColuna('banco', true)
    await tick()
    confere(await html(), BANCO_2)
    s.marcarColunas(false)
    await tick()
    h = await html()
    assert.deepEqual([cabecalho(h), itensDe(h).map((m) => m[1])], [[''], BANCO_2])
    s.marcarColunas(true)
    await tick()
    confere(await html(), BANCO_2)
    assert.equal(armazenado.get(CHAVE_ORDEM), JSON.stringify(BANCO_2))

    // Plataforma no fim (a última coluna); a conta nova segue com ela na 1ª célula depois da caixinha.
    ordem.mover('platform', null, BANCO_2)
    const GUARDADA = [...BANCO_2.slice(1), 'platform']
    h = await html()
    confere(h, GUARDADA)
    igualAFabrica(h)
    assert.deepEqual([cabecalho(h)[0], cabecalho(h).at(-1)], ['', 'Plataforma'])

    // Recarregar: igual (com as escondidas de antes); quem só vê também. No celular, o modo Tabela segue a ordem.
    const r = await mount({ contas, ordemGuardada: JSON.stringify(GUARDADA), guardado: 'cnpj' })
    r.s.mobileTableView = true
    confere(await r.html(), GUARDADA, GUARDADA.filter((c) => c !== 'cnpj'))
    const leitor = await mount({ admin: false, ordemGuardada: JSON.stringify(GUARDADA) })
    assert.deepEqual(cabecalho(await leitor.html()), ['', ...GUARDADA.map((c) => TITULOS[FABRICA.indexOf(c)])])
    // Arquivadas: a mesma tabela e a mesma ordem.
    r.s.toggleArchivedView()
    await tick()
    h = await r.html()
    assert.deepEqual(linhas(h).sort(), ['velha', 'velha-ml'])
    assert.deepEqual(ths(h), ['selecao', ...GUARDADA.filter((c) => c !== 'cnpj')].map((c) => titulo[c]))
    assert.ok(trs(h).every((tr) => partes(tr, 'td').length === 24 && limpa(partes(tr, 'td')[1]).startsWith('velha')), 'a Conta em 1º, depois da caixinha')

    // Ordem original: a de fábrica, sem a chave nova; caixinhas e filtros ficam.
    r.s.toggleArchivedView()
    r.s.marcarValor('platform', 'Amazon', false)
    await tick()
    r.s.ordemOriginal()
    h = await r.html()
    confere(h, FABRICA, FABRICA.filter((c) => c !== 'cnpj'))
    assert.deepEqual([[...r.armazenado], r.s.colunasOcultas, r.s.filtros.platform], [[[CHAVE, 'cnpj']], ['cnpj'], ['Amazon']])

    // Guardada sem o "banco": ele entra depois do CNPJ. Estragada: a de fábrica. Desconhecida e repetida saem. Ler não grava.
    const semBanco = [...FABRICA].reverse().filter((c) => c !== 'banco')
    const comBanco = semBanco.flatMap((c) => (c === 'cnpj' ? ['cnpj', 'banco'] : [c]))
    for (const [texto, esperada] of [
      [JSON.stringify(semBanco), comBanco], ['{{{', FABRICA], ['cnpj,email', FABRICA],
      [JSON.stringify(['coluna_velha', ...GUARDADA, 'banco']), GUARDADA],
    ]) {
      const e = await mount({ contas, ordemGuardada: texto })
      confere(await e.html(), esperada)
      assert.deepEqual([...e.armazenado], [[CHAVE_ORDEM, texto]])
    }

    // A peça é a comum: nada dela copiado na tela. As cores dela são do tema (Amarelo e Azul têm as suas).
    assert.doesNotMatch(ler(REL), /draggable|@drag|pointermove|pointerup|Arraste para|ordem-alca \{/)
    const temas = ler('assets/css/globals.css')
    for (const cor of ['--primary', '--tema-cabecalho']) {
      assert.ok(ler('assets/css/ordemColunas.css').includes(`hsl(var(${cor}))`), cor)
      for (const tema of ['amarelo', 'azul']) assert.match(temas, new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*${cor}: `), `${tema}: ${cor}`)
    }
  }
  // ─────────────── 09/12/2026: as colunas que os grupos da pessoa fecham (Cadastros › Usuários grupos)
  {
    const nomes = (h) => [...h.match(/<thead[\s\S]*?<\/thead>/)[0].matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim()).filter(Boolean)
    const todas = nomes(await (await mount({ admin: false })).html())
    assert.equal(todas.length, 24)
    // Coluna fechada pelo grupo: some da tabela e do menu Layout; o resto fica com o Layout da pessoa.
    const fechadas = { contas: { ocultas: ['password', 'email'], sem_layout: false } }
    const p = await mount({ admin: false, colunasDoGrupo: fechadas, guardado: 'cnpj' })
    let h = await p.html()
    assert.deepEqual(nomes(h), todas.filter((n) => !['Senha', 'E-mail', 'CNPJ'].includes(n)), 'as do grupo e a que a pessoa escondeu')
    assert.deepEqual(ordemDe(h), ['busca', 'layout', 'atualizar', 'arquivadas'])
    assert.match(h.match(/<thead[\s\S]*?<\/thead>/)[0], /data-ordem-th="platform"/, 'com o Layout, o título arrasta')
    assert.deepEqual(itensDe(h).map((m) => m[2]), todas.filter((n) => !['Senha', 'E-mail'].includes(n)), 'o menu só lista as liberadas')
    assert.ok(!p.s.vis('password') && !p.s.vis('email') && !p.s.vis('cnpj') && p.s.vis('phone'))
    // "Marcar todas" não traz de volta a que o grupo fechou.
    p.s.marcarColunas(true)
    await tick()
    assert.deepEqual(nomes(await p.html()), todas.filter((n) => !['Senha', 'E-mail'].includes(n)))
    // Sem o Layout (tirado pelo grupo): sem o botão, as liberadas na ordem de fábrica, e o que a
    // pessoa tinha escondido ou reordenado neste navegador não conta; o título não arrasta.
    const semLayout = { contas: { ocultas: ['password'], sem_layout: true } }
    const FAB = p.s.COLUNAS.map((c) => c.chave)
    const q = await mount({ admin: false, colunasDoGrupo: semLayout, guardado: 'cnpj,email', ordemGuardada: JSON.stringify([...FAB].reverse()) })
    h = await q.html()
    assert.deepEqual(ordemDe(h), ['busca', 'atualizar', 'arquivadas'], 'sem o Layout')
    assert.doesNotMatch(h, /data-layout-item=/)
    assert.deepEqual(nomes(h), todas.filter((n) => n !== 'Senha'), 'na ordem de fábrica, com o que a pessoa escondia')
    assert.doesNotMatch(h.match(/<thead[\s\S]*?<\/thead>/)[0], /data-ordem-th|ordem-th/, 'o título não arrasta')
    // Administrador: tudo, com Layout, mesmo que o /me viesse com algo.
    const adm = await mount({ admin: true, colunasDoGrupo: semLayout })
    h = await adm.html()
    assert.equal(nomes(h).length, 24)
    assert.ok(ordemDe(h).includes('layout'))
  }
  console.log('store-info-layout-m444: ok')
})().catch((e) => { console.error(e); process.exit(1) })
