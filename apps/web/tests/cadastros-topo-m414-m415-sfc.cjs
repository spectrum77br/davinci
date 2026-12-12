// Run from apps/web: node tests/cadastros-topo-m414-m415-sfc.cjs
// M-414 (Marcas e Redes sociais) e M-415 (Contas, E-mails, Imobilizado, Legendas e Segmentos), Harry
// 03/12/2026: as sete telas no topo de Cadastros (seis desde a M-496, que tirou a aba Segmentos).
// Cada página montada DE VERDADE (setup + HTML de SSR) com o CadastrosTopo, o RouteTabs e o
// CadastrosSubAbas de verdade e a API falsa. Trava:
//  - "Cadastros" uma vez só e primeiro; sem PageHeader, sem o título e a frase da tela, sem
//    "recarregar"; as fileiras (duas em Marcas e Redes sociais, uma nas outras) com a aba da vez;
//  - a barra numa linha, da esquerda, na ordem do pedido: busca de 384 × 28px com lupa, menus e botões
//    de 28px, Atualizar e + Novo cheios na cor do tema, os de gravar só para quem pode (M-578,
//    07/12/2026: em Redes sociais e Imobilizado o + Novo virou "+ Incluir" branco, mesmo data-acao);
//  - busca, Inativas, Todas as marcas, Arquivadas, menus e Atualizar fazendo o que faziam (pelo clique);
//  - as medidas (tabela em 268,5 com duas fileiras e 218,5 com uma) e a altura máxima da moldura;
//  - os menus que abrem na célula fora da rolagem, também na última linha; cores só pelo tema;
//  - quem não é administrador no Imobilizado: só os itens dele, sem responsável e sem + Novo item.
// M-692 (10/12/2026): Marcas e Redes sociais estão no grupo Marketing: três fileiras (os 6 grupos e,
// embaixo, Marcas | Redes sociais), tabela em 318,5 e moldura até 100vh − 340px.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

// ═══════════════════════════════════════════════ dados falsos
const marca = (i, extra = {}) => ({
  id: `m${i}`, nome: `Marca ${i}`, slug: `marca${i}`, inpi_status: 'aguardando', usuario: `user${i}`, has_senha: false, email: null,
  dominio_br: `marca${i}.test`, dominio: null, dono_dominio: null, dominio_validade: null, classe: null, classes_inpi: [], funcao: null, tipo: null, obs: null,
  ativo: true, sac_fone: null, sac_email: `sac${i}@marca.test`, has_sac_senha: false, whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null,
  company_id: null, empresa_razao_social: null, site: null, has_logo: false, created_at: '2026-12-01', updated_at: '2026-12-01', ...extra,
})
const rede = (m) => ({ id: `r${m.id}`, marca_id: m.id, marca_nome: m.nome, plataforma: 'instagram', conta: m.slug, verificacao_status: 'nao_solicitado', has_senha_efetiva: false, ativo: true, postagem_auto: false, has_token: false })
const conta = (id, platform, extra = {}) => ({
  id, platform, account_name: id, user_id: null, departments: ['celular', 'eletro'], has_password: false, has_pricing: true, has_integration: false, integration_id: null,
  nf_faturador_id: 'f1', nf_faturador_por_tipo: null, nf_faturador_produto_id: null, nf_etiqueta_id: null, nf_impressao_id: null, nf_impressao_extra_ids: [],
  etiqueta_horarios: null, etiqueta_sabado_horario: null, etiqueta_sabado_tags: null, uf_restrictions: [], excecoes: [], commercial_team: 1, flex_tag: null, ...extra,
})
const item = (id, resp) => ({ id, numero: `IMB-00000${id}`, descricao: `Notebook ${id}`, valor: '10.00', responsavel: resp, status: 'ativo', baixa_data: null, baixa_motivo: null, criado_em: '2026-12-01' })
const legenda = (i, extra = {}) => ({ id: `l${i}`, marca_id: 'm1', marca_nome: 'Marca 1', product_id: null, product_nome: null, product_sku: null, texto: `Texto ${i}`, ativo: true, created_at: '2026-12-01', updated_at: '2026-12-01', ...extra })
const MARCAS = [marca(1), marca(2), marca(3)]
const REDES = ['instagram', 'facebook', 'twitter', 'tiktok', 'youtube', 'shopee']
function respostas(url, q, legendas) {
  const m = {
    '/api/marcas': () => (q.get('ativo') === 'false' ? [marca(9, { nome: 'Marca parada', ativo: false })] : MARCAS),
    '/api/marcas/empresas': () => [],
    // A Marca 3 não tem conta: só aparece com "Todas as marcas".
    '/api/redes-sociais/grid': () => ({ plataformas: REDES, rows: MARCAS.map((x, i) => ({ marca: x, cells: Object.fromEntries(REDES.map((r) => [r, r === 'instagram' && i < 2 ? [rede(x)] : []])) })) }),
    '/api/pricing/store-info': () => (q.get('archived') ? [conta('velha', 'temu', { archived_at: '2026-11-01' })] : [conta('loja-um', 'shopee'), conta('loja-dois', 'temu')]),
    '/api/nf-cadastro/faturadores': () => [{ id: 'f1', nome: 'faturador' }],
    '/api/produto-cadastros/listas': () => ({ categorias: [], tags_envio: ['.sp'] }),
    '/api/marca-emails': () => ({ tipos: ['sac', 'admin'], rows: [{ marca: { ...MARCAS[0], nome_exibicao: 'Marca 1', cor: '#123456', fone_formatado: '' }, emails: { sac: 'sac@marca.test', admin: null } }] }),
    '/api/marca-emails/m1/assinatura': () => ({ html: '<p>a</p>', texto: 'a' }),
    '/api/imobilizado': () => ({ itens: [item(1, { id: 'u1', nome: 'Ana' })], quantidade: 1, soma: '10.00' }),
    '/api/imobilizado/responsaveis': () => [{ id: 'u1', nome: 'Ana', ativo: true }],
    '/api/marketing/legendas': () => legendas,
  }[url]
  return m ? structuredClone(m()) : []
}

// ═══════════════════════════════════════════════ a página de verdade
const PAGINAS = {
  marcas: ['pages/marcas.vue', '/cadastros/marcas'],
  redes: ['pages/redes-sociais.vue', '/cadastros/redes-sociais'],
  contas: ['pages/store-info.vue', '/store-info'],
  emails: ['pages/email-padroes.vue', '/email-padroes'],
  imobilizado: ['pages/imobilizado.vue', '/imobilizado'],
  legendas: ['pages/legendas.vue', '/legendas'],
}
const ADMIN = { id: 'a', role: 'admin', status: 'active', permissions: {} }
const pessoa = (permissions) => ({ id: 'u', role: 'user', status: 'active', permissions })
const libs = {}
function lib(nome) {
  if (!libs[nome]) new Function('exports', 'require', transpile(ler(`${nome.replace('~/', '')}.ts`)))(libs[nome] = {}, (n) => (n.startsWith('~/') || n.startsWith('./') ? lib(n.replace('./', '~/lib/')) : require(n)))
  return libs[nome]
}
const caixa = (tag) => ({ inheritAttrs: false, setup: (_, { slots }) => () => Vue.h(tag, slots.default?.()) })
async function tela(qual, { user = ADMIN, legendas = [legenda(1), legenda(2, { ativo: false })], window = {} } = {}) {
  const [rel, rota] = PAGINAS[qual]
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const script = compileScript(descriptor, { id: qual })
  const template = compileTemplate({ source: descriptor.template.content, filename: rel, id: qual, compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [], rel)
  const chamadas = [], montados = [], espera = []
  const auth = { user }
  const globais = {
    ...Object.fromEntries(['ref', 'reactive', 'computed', 'watch', 'nextTick'].map((n) => [n, Vue[n]])),
    onMounted: (f) => montados.push(f), onUnmounted: () => {}, onBeforeUnmount: () => {}, definePageMeta: () => {},
    useAuthStore: () => auth, useToasts: () => ({ success() {}, error() {}, info() {} }), useRoute: () => ({ path: rota, query: {} }), useRouter: () => ({ replace() {} }),
    useApi: () => ({ api: async (u, opts = {}) => {
      const [url, qs] = u.split('?')
      const q = new URLSearchParams(qs ?? opts.query ?? '')
      chamadas.push([opts.method ?? 'GET', url, q.toString()])
      return respostas(url, q, legendas)
    } }),
    document: { addEventListener() {}, removeEventListener() {}, getElementById: () => null }, window: { addEventListener() {}, removeEventListener() {}, ...window },
    navigator: {}, confirm: () => true, setTimeout: (f) => espera.push(f), clearTimeout: () => { espera.length = 0 },
  }
  // As permissões pelas regras de verdade (useCan e useIsAdmin).
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: globais.onMounted, onUnmounted: () => {}, onBeforeUnmount: () => {} }
    if (n === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': icone }) }) })
    if (n === 'reka-ui') return new Proxy({}, { get: (_, nome) => caixa(nome.replace(/[A-Z]/g, (l, i) => (i ? '-' : '') + l.toLowerCase())) })
    if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
    return n.startsWith('~/') ? lib(n) : require(n)
  }
  for (const nome of ['useCan', 'useIsAdmin']) {
    const exp = {}
    new Function('exports', 'require', 'useAuthStore', 'computed', transpile(ler(`composables/${nome}.ts`)))(exp, requerer, globais.useAuthStore, Vue.computed)
    globais[nome] = exp[nome]
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(script.content))(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  for (const f of montados) await f()
  await assentar()
  // O que a pessoa clica e digita: guarda as propriedades (onClick, onUpdate:modelValue) de cada peça marcada.
  let pecas = {}
  const anota = (f) => (tag, props, ...r) => { const k = props?.['data-acao'] ?? props?.['data-campo']; if (k) pecas[k] = props; return f(tag, props, ...r) }
  const doVue = { ...Vue, createElementVNode: anota(Vue.createElementVNode), createElementBlock: anota(Vue.createElementBlock) }
  async function html() {
    pecas = {}
    const t = { exports: {} }
    new Function('require', 'module', 'exports', transpile(template.code))((n) => (n === 'vue' ? doVue : requerer(n)), t, t.exports)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.exports.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota })
    for (const [n, tag] of [['Button', 'button'], ['Input', 'input'], ['Label', 'label']]) app.component(n, { setup: (_, { slots }) => () => Vue.h(tag, slots.default?.()) })
    app.component('EmptyState', { props: ['title'], setup: (pr, { slots }) => () => Vue.h('div', [pr.title, slots.default?.()]) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const clicar = async (k) => { assert.ok(pecas[k], `${qual}: peça ${k}`); await pecas[k].onClick(); await assentar() }
  const digitar = async (k, v) => { pecas[k]['onUpdate:modelValue'](v); await assentar(); for (const f of espera.splice(0)) f(); await assentar() }
  return { html, clicar, digitar, chamadas, estado: Vue.proxyRefs(cru), cru, template: descriptor.template.content, fonte: ler(rel) }
}
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const topoDe = (h) => h.slice(h.indexOf('data-cadastros-topo'), h.indexOf('data-cadastros-barra'))
// M-444: o menu do Layout ▾ (popover-portal) abre fora da barra.
const semMenu = (h) => h.replace(/<(popover-portal|PopoverPortal)>[\s\S]*?<\/\1>/g, '')
const barraDe = (t) => { const h = semMenu(t), i = h.indexOf('data-cadastros-barra'); return h.slice(i, h.indexOf('</div></div>', i)) }
// As peças da barra, na ordem da tela, pelas marcas.
const ordemDe = (h) => [...barraDe(h).matchAll(/data-(?:acao|campo)="([^"]+)"/g)].map((m) => m[1])

// [barra do administrador, quantos botões do fim saem para quem só vê, permissão de ver, fileiras, o título e a frase que saíram]
const PEDIDO = {
  // M-556 (06/12/2026): "+ Incluir" (branco) no lugar do "+ Nova marca"; a barra da seleção fica à direita.
  // M-692: três fileiras (grupo Marketing aberto).
  marcas: [['busca', 'inativas', 'atualizar', 'incluir'], 1, 'marcas', 3, /Marcas da operação/],
  redes: [['busca', 'todas-marcas', 'como-verificar', 'atualizar', 'nova-conta'], 1, 'redes_sociais', 3, /Como na planilha/],
  // M-444 (04/12/2026): saiu o menu de plataforma; entrou o Layout ▾; Arquivadas depois do Atualizar.
  // M-568 (06/12/2026): "+ Incluir" (branco) no lugar do "+ Nova conta"; a barra da seleção fica à direita.
  // M-755 (11/12/2026): a aba Contas ganhou a fileira dela (Contas | Celular | E-mail | Plataforma |
  // Servidor): duas fileiras. E-mails virou Cadastros › Atendimento › E-mails: três.
  contas: [['busca', 'layout', 'atualizar', 'arquivadas', 'incluir'], 1, 'lojas_info', 2, /Cadastros completos das contas|clique em qualquer célula/],
  emails: [['atualizar'], 0, 'email_padroes', 3, /E-mails das marcas|Os endereços do Tuta/],
  imobilizado: [['busca', 'responsavel', 'status', 'atualizar', 'novo-item'], null, null, 1, /Bens da empresa|Meus itens|sob a sua responsabilidade/],
  // M-557: "+ Incluir ▾" (branco) no lugar do "+ Nova variação"; quem só vê o vê desligado.
  legendas: [['marca', 'atualizar', 'incluir'], 0, 'marketing_criativos', 1, /Biblioteca de legendas|variaç(ão|ões)\(/],
}
const NOVO = /^(nova|novo)-/
// M-578 (07/12/2026): o "+ Nova conta" de Redes sociais e o "+ Novo item" do Imobilizado viraram
// "+ Incluir" branco (btn btn-sm h-7 py-0), com o mesmo data-acao; os outros + Novo seguem cheios.
const INCLUIR = { redes: 'nova-conta', imobilizado: 'novo-item' }
// O texto da busca, como no pedido.
const DICA = { marcas: 'buscar marca, domínio', redes: 'buscar marca, @conta, e-mail ou fone...', contas: 'buscar conta, CPF, e-mail, CNPJ...', imobilizado: 'Buscar por número ou descrição' }

;(async () => {
  // ─────────────── 1) as seis telas: o topo, as fileiras e a barra, para o administrador e para quem só vê
  for (const [qual, [barra, tira, recurso, fileiras, saiu]] of Object.entries(PEDIDO)) {
    const [rel, rota] = PAGINAS[qual]
    const p = await tela(qual)
    const h = await p.html()
    const t = p.template.replace(/<!--[\s\S]*?-->/g, '')

    // "Cadastros" uma vez e primeiro, sem símbolo nem contagem; nada do título e da frase de antes.
    assert.deepEqual([...h.matchAll(/<h1\b[^>]*>([\s\S]*?)<\/h1>/g)].map((m) => m[1]), ['Cadastros'], `${qual}: um título`)
    assert.match(h, /^<div class="[^"]*"><div class="cadastros-topo [^"]*" data-cadastros-topo[^>]*><div [^>]*><h1 /, `${qual}: o topo é a primeira coisa da tela`)
    assert.doesNotMatch(t, /<PageHeader\b|<RouteTabs\b|<h1\b/, `${qual}: sem outro título nem outra fileira`)
    if (saiu) assert.doesNotMatch(texto(h), saiu, `${qual}: sem a frase de antes`)
    assert.doesNotMatch(texto(h), /recarregar/i, `${qual}: "recarregar" virou "Atualizar"`)
    assert.doesNotMatch(p.fonte, /TABS_CADASTROS\b/, `${qual}: as abas vêm do topo`)

    // As fileiras: três em Marcas e Redes sociais (M-692), uma nas outras; a aba da vez marcada; abas
    // sem símbolo nem contagem.
    const navs = [...topoDe(h).matchAll(/<nav\b[\s\S]*?<\/nav>/g)].map((m) => m[0])
    assert.equal(navs.length, fileiras, `${qual}: ${fileiras} fileira(s)`)
    assert.match(navs.at(-1), new RegExp(`href="${rota}" class="[^"]*aba-ativa`), `${qual}: a aba da vez`)
    if (qual === 'emails') {
      // M-755: o grupo Atendimento marcado (o administrador sem a chave `atendimento` vê só E-mails).
      assert.match(navs[1], /href="\/email-padroes" class="[^"]*aba-ativa[^"]*"[^>]*>Atendimento/, `${qual}: o grupo Atendimento marcado`)
      assert.deepEqual([...navs[2].matchAll(/>([^<>]+)<\/a>/g)].map((m) => m[1].trim()), ['E-mails'], `${qual}: as abas do Atendimento que a pessoa vê`)
    } else if (qual === 'contas') {
      assert.deepEqual([...navs[1].matchAll(/>([^<>]+)<\/a>/g)].map((m) => m[1].trim()), ['Contas', 'Celular', 'E-mail', 'Plataforma', 'Servidor'], `${qual}: a fileira de Contas (M-755/M-756)`)
    } else if (fileiras === 3) {
      // M-789: para o administrador, o grupo abre em Insumos (a primeira em A–Z) e ganha Insumos e Tipos.
      assert.match(navs[1], /href="\/cadastros\/marketing-insumos" class="[^"]*aba-ativa[^"]*"[^>]*>Marketing/, `${qual}: o grupo Marketing marcado`)
      assert.deepEqual([...navs[2].matchAll(/>([^<>]+)<\/a>/g)].map((m) => m[1].trim()), ['Insumos', 'Marcas', 'Marcas x redes sociais', 'Redes sociais', 'Tipos'], `${qual}: as abas de Marketing (M-720: + Redes sociais; M-789: + Insumos e Tipos)`)
    }
    assert.doesNotMatch(topoDe(h), /<i |<svg|>[^<]*\d[^<]*</, `${qual}: sem símbolo e sem contagem`)

    // A barra, na ordem; botões e menus de 28px; a busca de 384px com lupa; Atualizar e + Novo cheios.
    assert.deepEqual(ordemDe(h), barra, `${qual}: ${barra.join(' | ')}`)
    const b = p.template.slice(p.template.indexOf('<template #barra>'), p.template.indexOf('</CadastrosTopo>'))
    for (const btn of semMenu(b).match(/<button\b[\s\S]*?>/g)) assert.match(btn, /class="btn btn-sm (btn-primary )?h-7 py-0"/, `${qual}: botão de 28px (12px/500, raio 8px)`)
    for (const s of b.match(/<select\b[^>]*>/g) ?? []) assert.match(s, /class="h-7 rounded border border-input bg-background px-2 py-0 text-xs"/, `${qual}: menu de 28px (12px, raio 4px)`)
    if (barra.includes('busca')) assert.match(h, /<div class="relative flex-1 min-w-\[200px\] max-w-sm" data-campo-busca[^>]*><i data-icone="Search"[^>]*><\/i><input[^>]*class="h-7 w-full rounded [^"]*"/, `${qual}: busca de 384 × 28px com lupa`)
    if (barra.includes('busca')) assert.ok(b.includes(`placeholder="${DICA[qual]}"`), `${qual}: a dica da busca`)
    for (const k of barra.filter((x) => x === 'atualizar' || (NOVO.test(x) && x !== INCLUIR[qual]))) assert.match(b, new RegExp(`class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="${k}"`), `${qual}: ${k} cheio na cor do tema`)
    if (INCLUIR[qual]) {
      assert.match(b, new RegExp(`class="btn btn-sm h-7 py-0"[^>]*data-acao="${INCLUIR[qual]}"`), `${qual}: + Incluir branco (M-578)`)
      assert.match(texto(barraDe(h)), /Atualizar Incluir$/, `${qual}: a barra termina em Atualizar | + Incluir (M-578)`)
    }
    assert.doesNotMatch(b, /ml-auto|justify-end|#[0-9a-fA-F]{6}\b|rgb\(|(bg|text)-(blue|yellow|amber|sky|white)\b/, `${qual}: da esquerda, cores só pelo tema`)
    assert.doesNotMatch(b.replace(/<!--[\s\S]*?-->/g, ''), /bling/i, `${qual}: sem citar o Bling`)

    // Atualizar busca tudo de novo.
    const antes = p.chamadas.length
    await p.clicar('atualizar')
    assert.ok(p.chamadas.slice(antes).length >= 1 && p.chamadas.slice(antes).every(([m]) => m === 'GET'), `${qual}: Atualizar lê de novo`)

    // Quem só vê: a mesma barra sem o + Novo.
    if (recurso) {
      const so = await tela(qual, { user: pessoa({ [recurso]: { view: true } }) })
      assert.deepEqual(ordemDe(await so.html()), tira ? barra.slice(0, -tira) : barra, `${qual}: sem o + Novo para quem só vê`)
    }
  }

  // ─────────────── 2) as medidas: três fileiras → tabela em 318,5 (M-692); duas → 268,5; uma → 218,5
  {
    const linha = 27.5, aba = 34, botao = 28
    const y = (n) => 80 + linha + 20 + n * (aba + 16) + botao + 16 - 3 // topo.-mb-[3px]: 13px até a moldura
    assert.deepEqual([y(3), y(2), y(1)], [318.5, 268.5, 218.5])
    for (const [qual, [,,, fileiras]] of Object.entries(PEDIDO)) {
      const { template: t } = await tela(qual)
      if (['emails', 'legendas'].includes(qual)) { // sem altura máxima: a página rola
        assert.match(t, /^\s*<div class="space-y-4">/)
        assert.doesNotMatch(t, /100vh|lg:overflow-auto/, `${qual}: sem altura máxima`)
        continue
      }
      const alt = `lg:max-h-[max(240px,calc(100vh-${{ 3: 340, 2: 290, 1: 240 }[fileiras]}px))]`
      assert.equal(t.split(alt).length, 2, `${qual}: rola por dentro até ${alt}`)
      assert.match(t, /<div class="rounded border-\[0\.75px\] (overflow-x-auto lg:overflow-auto|overflow-auto max-h-\[65dvh\]) lg:max-h-/, `${qual}: moldura de 0,75px e raio 4px; abaixo de 1024px, como hoje`)
      assert.match(t, /<thead class="[^"]*\bsticky top-0\b/, `${qual}: cabeçalho parado`)
      assert.match(t, /^\s*<div class="[^"]*space-y-4 lg:-mb-\[3px\]">/, qual)
    }
    const e = (await tela('emails')).template
    assert.equal((e.match(/!mt-2\.5/g) || []).length, 1, 'E-mails: as notas 10px abaixo da tabela')
    assert.match(e, /<section v-if="sigRow" class="!mt-5 /, 'E-mails: a Assinatura 20px abaixo')
  }

  // ─────────────── 3) Marcas: busca e Inativas como antes
  {
    const p = await tela('marcas')
    const nomes = async () => [...(await p.html()).matchAll(/data-marca="([^"]+)"/g)].map((m) => m[1])
    assert.deepEqual(await nomes(), ['Marca 1', 'Marca 2', 'Marca 3'])
    await p.digitar('busca', 'marca2.test')
    assert.deepEqual(await nomes(), ['Marca 2'], 'a busca acha pelo domínio')
    await p.digitar('busca', '')
    assert.match(await p.html(), /class="btn btn-sm h-7 py-0"[^>]*data-acao="inativas"[^>]*>[\s\S]*?Inativas/, 'desligado: botão comum')
    await p.clicar('inativas')
    assert.deepEqual(await nomes(), ['Marca parada'])
    assert.match(await p.html(), /class="btn btn-sm h-7 py-0 btn-primary"[^>]*data-acao="inativas"[^>]*>[\s\S]*?Ativas/, 'ligado: cheio na cor do tema')
    await p.clicar('incluir')
    assert.equal(p.estado.showModal, true, '+ Incluir abre a janela do + Nova marca (M-556)')
    // INPI e Classe: o menu de caixinhas fora da moldura (no <body>), em todas as linhas, a última também.
    const linhas = (await p.html()).match(/<tr class="h-8[^"]*"[\s\S]*?<\/tr>/g) // M-556: a linha clicável
    assert.equal(linhas.length, 1, 'a linha das inativas')
    for (const l of linhas) assert.equal((l.match(/<popover-portal><popover-content>/g) || []).length, 2, 'INPI e Classe no <body>: a rolagem não corta')
    assert.doesNotMatch(p.template.slice(p.template.indexOf('<tbody>'), p.template.indexOf('</tbody>')), /class="absolute /, 'nenhum menu preso na célula')
  }

  // ─────────────── 4) Redes sociais: busca, Todas as marcas e Como verificar como antes
  {
    const p = await tela('redes')
    const nomes = async () => { const h = await p.html(); return ['Marca 1', 'Marca 2', 'Marca 3'].filter((n) => h.slice(h.indexOf('<tbody>'), h.indexOf('</tbody>')).includes(n)) }
    assert.deepEqual(await nomes(), ['Marca 1', 'Marca 2'], 'começa só com as que têm conta')
    await p.clicar('todas-marcas')
    assert.deepEqual(await nomes(), ['Marca 1', 'Marca 2', 'Marca 3'])
    assert.match(await p.html(), /class="btn btn-sm h-7 py-0 btn-primary"[^>]*data-acao="todas-marcas"[^>]*>\s*Só com contas/, 'a aparência de hoje, no tamanho novo')
    await p.digitar('busca', 'marca 3')
    assert.deepEqual(await nomes(), ['Marca 3'])
    await p.clicar('como-verificar')
    assert.equal(p.estado.showGuia, true)
  }

  // ─────────────── 5) Contas: busca e Arquivadas como antes (M-444: sem o menu de plataforma; a busca
  // acha a plataforma); os menus da célula soltos da rolagem
  {
    const p = await tela('contas')
    const nomes = async () => [...(await p.html()).matchAll(/<tr id="store-row-([^"]+)"/g)].map((m) => m[1])
    assert.deepEqual((await nomes()).sort(), ['loja-dois', 'loja-um'])
    await p.digitar('busca', 'loja-um')
    assert.deepEqual(await nomes(), ['loja-um'])
    await p.digitar('busca', 'temu')
    assert.deepEqual(await nomes(), ['loja-dois'], 'a busca segue achando a plataforma')
    await p.digitar('busca', '')
    assert.doesNotMatch(p.fonte, /filterPlatform|Todas plataformas|data-campo="plataforma"/, 'saiu o menu de plataforma')
    assert.match(await p.html(), /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="arquivadas"[^>]*>[\s\S]*?Arquivadas/, 'desligado: a cor do Atualizar')
    await p.clicar('arquivadas')
    assert.deepEqual(await nomes(), ['velha'])
    const h = await p.html()
    assert.match(h, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="arquivadas"[^>]*>[\s\S]*?Ativas/, 'ligado: a mesma cor, "Ativas"')
    assert.doesNotMatch(ordemDe(h).join(), /incluir|nova-conta/, 'nas arquivadas, sem + Incluir (como o + Nova conta de antes)')
    assert.match(h, /1 conta arquivada</, 'o telefone segue com o contador')
    assert.match(p.template, /aria-label="Contas por plataforma"/, 'e com os cartões')

    // Faturador por tipo, Impressão e Tipo: presos à janela, não à célula.
    assert.match(ler('pages/store-info.vue'), /import \{ vMenuCelula \} from '~\/lib\/menuCelula'/)
    const menus = p.template.match(/v-menu-celula\s+class="[^"]*"/g)
    assert.equal(menus.length, 3)
    for (const m of menus) assert.match(m, /class="fixed z-50 w-(36|56) max-h-\[calc\(100dvh-16px\)\] overflow-y-auto /)
  }
  {
    // O lugar do menu (lib/menuCelula.ts, também o do balão da loja em Empresas): embaixo da célula; na
    // última linha, em cima dela; dentro da janela; some quando a célula sai da moldura ou fica atrás do
    // cabeçalho ou da coluna parada, e volta com ela; e solta os ouvintes ao fechar.
    const ouvintes = new Map()
    const w = { innerWidth: 1280, innerHeight: 800, addEventListener: (t, f) => ouvintes.set(t, f), removeEventListener: (t, f) => { if (ouvintes.get(t) === f) ouvintes.delete(t) } }
    globalThis.window = w
    const { vMenuCelula } = lib('~/lib/menuCelula')
    const celula = { left: 600, right: 700, top: 300, bottom: 330 }
    let parada = null // a coluna parada da linha (Empresas tem; Contas, não)
    const moldura = { left: 272, right: 1270, top: 218, bottom: 790 }
    const el = { offsetWidth: 224, offsetHeight: 200, style: {}, parentElement: { getBoundingClientRect: () => celula }, closest: (s) => ({ '[role="region"]': { getBoundingClientRect: () => moldura }, table: { tHead: { getBoundingClientRect: () => ({ bottom: 264 }) } }, tr: { querySelector: () => parada } })[s] }
    const lugar = () => [el.style.top, el.style.left, el.style.visibility]
    vMenuCelula.mounted(el)
    assert.deepEqual(lugar(), ['330px', '538px', ''], 'embaixo da célula, no centro dela')
    Object.assign(celula, { top: 750, bottom: 780 })
    ouvintes.get('scroll')()
    assert.deepEqual(lugar(), ['550px', '538px', ''], 'última linha: em cima da célula, inteiro na tela')
    Object.assign(celula, { left: 1200, right: 1268 })
    ouvintes.get('resize')()
    assert.equal(el.style.left, '1048px', 'última coluna: não sai da janela')
    Object.assign(celula, { top: 100, bottom: 130 })
    vMenuCelula.updated(el)
    assert.equal(el.style.visibility, 'hidden', 'a célula saiu da moldura: o menu some com ela')
    Object.assign(celula, { left: 600, right: 700, top: 230, bottom: 260 })
    ouvintes.get('scroll')()
    assert.equal(el.style.visibility, 'hidden', 'a célula está atrás do cabeçalho parado')
    Object.assign(celula, { top: 300, bottom: 330 })
    ouvintes.get('scroll')()
    assert.deepEqual(lugar(), ['330px', '538px', ''], 'voltou à vista: o menu volta')
    parada = { getBoundingClientRect: () => ({ right: 720 }) }
    ouvintes.get('scroll')()
    assert.equal(el.style.visibility, 'hidden', 'a célula está atrás da coluna parada')
    vMenuCelula.beforeUnmount(el)
    assert.equal(ouvintes.size, 0)
    delete globalThis.window
  }

  // ─────────────── 6) Imobilizado: os menus como antes; quem não é administrador vê só os itens dele
  {
    const p = await tela('imobilizado')
    await p.html()
    const ultima = () => p.chamadas.filter(([, u]) => u === '/api/imobilizado').at(-1)[2]
    assert.equal(ultima(), 'status=ativo')
    await p.digitar('busca', 'notebook')
    assert.equal(ultima(), 'status=ativo&busca=notebook')
    await p.digitar('responsavel', 'u1')
    assert.equal(ultima(), 'status=ativo&busca=notebook&responsavel_id=u1')
    await p.digitar('status', 'baixado')
    assert.equal(ultima(), 'status=baixado&busca=notebook&responsavel_id=u1')

    const comum = await tela('imobilizado', { user: pessoa({}) })
    const h = await comum.html()
    assert.deepEqual(ordemDe(h), ['busca', 'status', 'atualizar'], 'sem o menu de responsáveis e sem + Incluir (M-578: era o + Novo item)')
    assert.doesNotMatch(texto(h), /Meus itens|sob a sua responsabilidade|Todos os responsáveis|Novo item|Incluir/)
    assert.deepEqual(comum.chamadas, [['GET', '/api/imobilizado', 'status=ativo']], 'só a lista (os itens dele, quem decide é o servidor); não pede a lista de pessoas')
    assert.match(texto(h), /IMB-000001/)
  }

  // ─────────────── 7) Legendas: sem a linha "N variação(ões)", com e sem legenda; o menu da marca filtra
  {
    const p = await tela('legendas')
    assert.doesNotMatch(texto(await p.html()), /\d+ variaç(ão|ões)( ativa| cadastrada|\()/)
    await p.digitar('marca', 'm2')
    assert.equal(p.chamadas.at(-1)[2], 'marca_id=m2')
    const vazia = await tela('legendas', { legendas: [] })
    assert.match(texto(await vazia.html()), /não tem legenda própria\.\s+Nenhuma legenda cadastrada para esta marca/, 'sem legenda: o quadro logo depois da barra')
    // M-557: o "+ Incluir ▾" (Nova variação, Criar o padrão da marca) é branco; quem só vê o vê desligado.
    assert.match(barraDe(await p.html()), /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="incluir"/)
    const so = await tela('legendas', { user: pessoa({ marketing_criativos: { view: true } }) })
    assert.match(barraDe(await so.html()), /<button type="button" class="btn btn-sm h-7 py-0" disabled title="Sem permissão: [^"]*Marketing › Criativos\."[^>]*data-acao="incluir"/)
  }
  console.log('cadastros-topo-m414-m415-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
