// Run from apps/web: node tests/cadastros-topo-m417-sfc.cjs
// M-417 (Harry 03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue) em Integrações,
// Sincronizações, Alertas, Threema › Envios (M-968), Empresas e Contabilidade. O pedaço do topo de cada página é
// compilado e renderizado DE VERDADE (com CadastrosTopo, RouteTabs, IntegracoesTopo e
// NfseSegmentado de verdade; o resto da página não entra). Trava:
//  - "Cadastros" uma vez; abas sem símbolo nem número; "recarregar" não aparece em nenhuma das 6;
//  - Empresas e Contabilidade: antes da senha, só o título e a 1ª fileira (a barra nem é montada);
//    depois, a barra na ordem do pedido; trancou de novo, some; o resto só existe com a senha;
//  - Alertas pelo sino: com a aba Integrações na fileira, o topo; sem ela, título e frase de antes;
//  - Threema › Envios com e sem a fileira Threema | Envios; o menu da célula de Empresas fora da rolagem.
// Só código e HTML de SSR; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const tplDe = (rel) => parse(ler(rel)).descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')
const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const nav = {}
new Function('exports', 'require', transpile(ler('lib/navGroups.ts')))(nav, require)

// ═══════════════════════════════════════════════ componentes de verdade
let usuario = { role: 'admin', status: 'active', historico: true, historico_threema: true }
let rota = '/integrations'
let semIntegracoes = false // o caso "a fileira dela não tem a aba Integrações"
const navDaVez = {
  ...nav,
  allowedTabs: (abas, u) => nav.allowedTabs(abas, u).filter((t) => !(semIntegracoes && abas === nav.TABS_CADASTROS && t.abas === nav.TABS_INTEGRACOES)),
}
const requerer = (n) => {
  if (n === 'vue') return Vue
  if (n === '~/lib/navGroups') return navDaVez
  return new Proxy({ __esModule: true }, { get: (_, k) => ({ name: String(k), render: () => Vue.h('svg') }) }) // lucide e vizinhos
}
const GLOBAIS = { useAuthStore: () => ({ user: usuario }), useRoute: () => ({ path: rota }), useState: () => Vue.ref(0) }
function componente(rel) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: rel, inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(GLOBAIS)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => GLOBAIS[n]))
  return mod.exports.default
}
const DE_VERDADE = Object.fromEntries(['CadastrosTopo', 'RouteTabs', 'IntegracoesTopo', 'NfseSegmentado', 'PageHeader']
  .map((n) => [n, componente(`components/${n}.vue`)]))

// O topo de uma página: de `<Tag` a `</Tag>`, no template de verdade, com o estado dado.
async function topo(rel, tag, estado) {
  const t = tplDe(rel)
  const fonte = t.slice(t.indexOf(`<${tag}`), t.indexOf(`</${tag}>`) + tag.length + 3)
  assert.equal(t.indexOf(`<${tag}`), t.search(/<(?!div|TooltipProvider)[A-Za-z]/), `${rel}: o topo é o primeiro da página`)
  const c = compileTemplate({ source: fonte, filename: rel, id: 'x', compilerOptions: { prefixIdentifiers: true, expressionPlugins: ['typescript'] } })
  assert.deepEqual(c.errors, [], rel)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(c.code))(requerer, mod, mod.exports)
  const app = Vue.createSSRApp({ setup: () => ({ TABS_INTEGRACOES: nav.TABS_INTEGRACOES, TABS_THREEMA: nav.TABS_THREEMA, ...estado }), render: mod.exports.render })
  app.config.warnHandler = () => {}
  for (const [n, comp] of Object.entries(DE_VERDADE)) app.component(n, comp)
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots: s }) => () => Vue.h('a', { href: p.to }, s.default?.()) })
  for (const n of ['Search', 'RefreshCw', 'Plus', 'Lock', 'SlidersHorizontal', 'UserCheck', 'RotateCcw', 'FilePlus2', 'ChevronDown', 'CheckCircle2', 'ShieldAlert', 'Loader2']) app.component(n, { render: () => Vue.h('svg') })
  for (const n of ['PopoverRoot', 'PopoverTrigger', 'NfseDica']) app.component(n, { setup: (_, { slots: s }) => () => s.default?.() })
  for (const n of ['PopoverPortal']) app.component(n, { render: () => null })
  // M-569: a peça de seleção (Selecionar todos | lixeira | contador) tem teste próprio
  // (selecao-lote.cjs e companies-lote-m569.cjs); aqui só o lugar dela na barra.
  app.component('SelecaoLoteBarra', { props: ['selecao'], render: () => Vue.h('div', { 'data-selecao': '' }, 'Selecionar todos') })
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}
const texto = (h) => h.replace(/<option[\s\S]*?<\/option>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const fileiras = (h) => [...h.matchAll(/<(nav|div)\b[^>]*class="[^"]*abas-padrao[^"]*"[^>]*>([\s\S]*?)<\/\1>/g)].map((m) => {
  assert.doesNotMatch(m[2], /<svg|<span/, 'aba sem símbolo')
  assert.doesNotMatch(texto(m[2]), /\d/, 'aba sem número')
  return [...m[2].matchAll(/<(a|button)\b([^>]*)>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[2]) ? '*' : '') + a[3].trim())
})
const barra = (h) => { const i = h.indexOf('data-cadastros-barra'); return i < 0 ? null : h.slice(i) }
function ordem(h, itens, rel) {
  const i = itens.map((t) => h.indexOf(t))
  assert.ok(i.every((x, k) => x >= 0 && (k === 0 || x > i[k - 1])), `${rel}: ${itens.join(' | ')} (${i})`)
}
function umTitulo(h, rel) {
  assert.deepEqual([...h.matchAll(/<h1\b[^>]*>([^<]*)<\/h1>/g)].map((m) => m[1]), ['Cadastros'], `${rel}: "Cadastros" uma vez`)
}
const nada = () => {}
const INTEG = ['Integrações', 'Sincronizações', 'Alertas']
const marca = (lista, qual) => lista.map((n) => (n === qual ? `*${n}` : n))

;(async () => {
  // ─────────────── 1) as 6 páginas: nada de título, fileira ou frase próprios; "recarregar" não aparece
  const PAGINAS = {
    'pages/integrations.vue': null, // a página rola
    'pages/sincronizacoes.vue': 290,
    'pages/alertas.vue': 290,
    'components/HistoricoEnviosThreema.vue': 290,
    'pages/companies/index.vue': 240,
    'pages/emissao-servico.vue': null,
  }
  for (const [rel, px] of Object.entries(PAGINAS)) {
    const t = tplDe(rel)
    assert.doesNotMatch(t, /<h1\b|<PageHeader\b|TABS_CADASTROS/, `${rel}: o título e a 1ª fileira são os do topo`)
    const visivel = t.replace(/\s[@:]?[\w:.-]+="[^"]*"/g, (a) => (/^\s(title|placeholder|aria-label)=/.test(a) ? a : '')).replace(/<\/?[A-Za-z][\w-]*/g, '')
    assert.doesNotMatch(visivel, /recarregar/i, `${rel}: "recarregar" virou "Atualizar"`)
    // Empresas, abaixo de 1024px, segue com os 65% da tela de antes (como Contas): os nomes das colunas não somem.
    const baixo = rel === 'pages/companies/index.vue' ? 'overflow-auto overscroll-x-contain max-h-[65dvh]' : 'overflow-x-auto lg:overflow-auto'
    if (px) assert.ok(t.includes(`${baixo} lg:max-h-[max(240px,calc(100vh-${px}px))]`), `${rel}: rola por dentro a partir de 1024px, nunca menor que 240px`)
  }
  for (const rel of ['components/AutomacoesPanel.vue', 'components/HistoricoEnviosThreema.vue']) assert.doesNotMatch(tplDe(rel), />\s*recarregar/i, rel)

  // ─────────────── 2) Integrações: três fileiras e a barra; em Automações a barra é a do painel
  {
    rota = '/integrations'
    const base = { filter: '', loading: false, refresh: nada, canEdit: true, showNew: false }
    const h = await topo('pages/integrations.vue', 'CadastrosTopo', { ...base, tab: 'integracoes' })
    umTitulo(h, 'Integrações')
    const f = fileiras(h)
    assert.deepEqual(f.slice(1), [marca(INTEG, 'Integrações'), ['*Integrações', 'Automações']])
    assert.ok(f[0].includes('*Integrações'))
    // M-570: "+ Incluir" (branco) no lugar do "Nova (manual)" e, à direita, a peça de seleção
    // (teste próprio: integrations-selecao-m570.cjs). Sem integracoes/edit, desligado com a dica.
    ordem(barra(h), ['filtrar integrações...', '> Atualizar', 'data-acao="incluir"', '> Incluir'], 'Integrações')
    assert.match(barra(h).slice(barra(h).indexOf('> Incluir')), /SelecaoLoteBarra|data-selecao/, 'a peça de seleção depois do + Incluir')
    assert.doesNotMatch(h, /Nova \(manual\)/)
    const semEditar = await topo('pages/integrations.vue', 'CadastrosTopo', { ...base, tab: 'integracoes', canEdit: false })
    assert.match(semEditar, /<button[^>]*disabled[^>]*title="Sem permissão para incluir integrações"[^>]*data-acao="incluir"/, 'só quem pode: desligado com a dica')
    const a = await topo('pages/integrations.vue', 'CadastrosTopo', { ...base, tab: 'automacoes' })
    assert.equal(barra(a), null)
    assert.deepEqual(fileiras(a)[2], ['Integrações', '*Automações'])
    ordem(tplDe('components/AutomacoesPanel.vue'), ['Atualizar', 'Nova automação'], 'Automações')
  }

  // ─────────────── 3) Sincronizações e Alertas; Alertas pelo sino, com e sem a aba Integrações
  {
    rota = '/sincronizacoes'
    const h = await topo('pages/sincronizacoes.vue', 'IntegracoesTopo', { filterType: '', filterStatus: '', TYPE_OPTIONS: [], STATUS_OPTIONS: [], page: 1, items: [], total: 0, totalPages: 1, loading: false, refresh: nada })
    umTitulo(h, 'Sincronizações')
    assert.deepEqual(fileiras(h).slice(1), [marca(INTEG, 'Sincronizações')])
    ordem(barra(h), ['todos os tipos', 'todos os status', '> Atualizar', '0 de 0 jobs'], 'Sincronizações')

    rota = '/alertas'
    const alertas = { busca: '', rotuloEquipeBotao: 'Equipe', rotuloPlataformaBotao: 'Plataforma', rotuloContasBotao: 'Contas', naoLidos: 2, total: 5, loading: false, onMarkAllRead: nada }
    const com = await topo('pages/alertas.vue', 'IntegracoesTopo', alertas)
    umTitulo(com, 'Alertas')
    assert.deepEqual(fileiras(com).slice(1), [marca(INTEG, 'Alertas')])
    assert.doesNotMatch(com, /Eventos que pedem atenção/)
    const itens = ['Buscar por SKU, conta ou aviso…', 'data-filtro="equipe"', 'data-filtro="plataforma"', 'data-filtro="contas"', 'data-acao="layout"', 'marcar todos lidos', '2 não lidos · 5 total']
    ordem(barra(com), itens, 'Alertas')

    semIntegracoes = true
    const sem = await topo('pages/alertas.vue', 'IntegracoesTopo', alertas)
    semIntegracoes = false
    assert.deepEqual([...sem.matchAll(/<h1\b[^>]*>\s*([^<]*?)\s*<\/h1>/g)].map((m) => m[1]), ['Alertas'], 'sem a aba: o título de antes')
    assert.match(sem, /Eventos que pedem atenção — anúncio com falha/, 'e a frase de antes')
    assert.doesNotMatch(sem, /data-cadastros-topo/)
    for (const t of itens) assert.ok(sem.includes(t), `sem a aba: ${t}`)
  }

  // ─────────────── 4) Threema › Envios (M-968): a fileira Threema | Envios e, embaixo, a barra da lista
  {
    rota = '/threema-envios'
    const h = await topo('pages/threema-envios.vue', 'CadastrosTopo', {})
    umTitulo(h, 'Threema › Envios')
    assert.ok(fileiras(h)[0].includes('*Threema'))
    assert.deepEqual(fileiras(h).slice(1), [['Threema', '*Envios']])
    assert.equal(barra(h), null, 'a barra é a da lista dos envios')
    ordem(tplDe('components/HistoricoEnviosThreema.vue'), ['data-barra', 'pessoa, assunto da mensagem…', 'Período: hoje', 'Envio: todos', 'Resultado: todos', 'Origem: todas', 'Atualizar', 'data-contador'], 'Envios')

    rota = '/envios-threema'
    const gestos = { ABAS: [['envios', 'Envios'], ['grupos', 'Grupos'], ['contatos', 'Contatos externos']], aba: 'envios', trocarAba: nada, busca: '', painel: '', ondeRoda: '', situacao: '', lista: null, ONDE_RODA: {}, SITUACAO: {}, contagem: {}, pessoa: '', temFiltro: false, carregando: false, carregar: nada, selecaoDaAba: null }
    assert.deepEqual(fileiras(await topo('pages/envios-threema.vue', 'CadastrosTopo', gestos)).slice(1), [['*Threema', 'Envios'], ['*Envios', 'Grupos', 'Contatos externos']])
    usuario = { ...usuario, historico_threema: undefined }
    assert.deepEqual(fileiras(await topo('pages/envios-threema.vue', 'CadastrosTopo', gestos)).slice(1), [['*Envios', 'Grupos', 'Contatos externos']], 'quem não vê os envios: a tela de antes')
    usuario = { ...usuario, historico_threema: true }
  }

  // ─────────────── 5) Empresas: antes da senha, depois dela e trancada de novo
  {
    rota = '/companies'
    const token = Vue.ref(null)
    const est = { trava: { token }, canEdit: true, search: '', filterUf: '', filterMk: '', filterResponsavel: '', filterContabilidade: '', showMobileFilters: false, marketplaceOptions: ['ml'], MARKETPLACE_SHORT: { ml: 'ML' }, responsaveisOpts: [], contabilidadeOpts: [], SEM_CONTABILIDADE: '-', loading: false, bloquear: nada, refresh: nada, showNew: false }
    const ver = () => topo('pages/companies/index.vue', 'CadastrosTopo', est)
    const trancada = (h) => {
      umTitulo(h, 'Empresas')
      assert.equal(fileiras(h).length, 1)
      assert.equal(barra(h), null, 'a barra nem é montada')
      assert.doesNotMatch(h, /<input|<select|<button/)
    }
    trancada(await ver())
    token.value = 'x'
    const h = await ver()
    umTitulo(h, 'Empresas')
    assert.equal(fileiras(h).length, 1, 'uma fileira: barra em 177,5 e tabela em 218,5')
    // M-569: "+ Incluir" (branco) no lugar do "Nova empresa" e, à direita, a peça de seleção.
    ordem(barra(h), ['Buscar empresa, conta ou CNPJ', 'placeholder="UF"', 'todos marketplaces', 'todos responsáveis', 'todas contabilidades', '> Bloquear', '> Atualizar', '> Incluir', 'data-selecao'], 'Empresas')
    assert.doesNotMatch(h, /Nova empresa/)
    est.canEdit = false
    assert.doesNotMatch(await ver(), /> Incluir/, '+ Incluir só de quem pode')
    token.value = null
    trancada(await ver())

    const t = tplDe('pages/companies/index.vue')
    assert.match(t, /<\/CadastrosTopo>\s*<SenhaExtraTrava v-if="!trava\.token\.value" titulo="Empresas" :trava="trava" \/>\s*<template v-else>/, 'o cartão da senha não muda; o resto só depois dela')
    assert.match(ler('pages/companies/index.vue'), /function bloquear\(\) \{[\s\S]{0,400}?trava\.trancar\(\)/, 'Bloquear tranca')
    // O balão da loja: preso à janela (a última linha e a última coluna não cortam) e some com a célula ao
    // rolar, em vez de ficar solto por cima da barra e das abas (o comportamento de lib/menuCelula.ts está
    // em cadastros-topo-m414-m415-sfc.cjs).
    assert.match(t, /<div\s+v-if="cellPopoverFor === `\$\{row\.company\.id\}:\$\{mk\}`"\s+v-menu-celula\s+data-cell-popover\s+class="fixed z-\[45\] w-56 max-h-\[calc\(100dvh-16px\)\] overflow-y-auto /)
    assert.match(ler('pages/companies/index.vue'), /import \{ vMenuCelula \} from '~\/lib\/menuCelula'/)
    assert.equal((t.match(/data-cell-popover/g) || []).length, 1)
    assert.match(t, /<thead class="sticky top-0 z-20">[\s\S]*?class="px-3 py-2 sticky left-0 z-10 bg-background"/, 'o cabeçalho passa por cima da coluna parada')
  }

  // ─────────────── 6) Contabilidade: antes da senha, depois dela e em Compra
  {
    rota = '/emissao-servico'
    const token = Vue.ref(null)
    const est = {
      trava: { token }, canEdit: true, area: 'servico', areaModel: 'servico', mes: '2026-12', carregando: false, relendoNfeio: false,
      opcoesArea: [{ id: 'servico', rotulo: 'Emissão de Serviço' }, { id: 'compra', rotulo: 'Compra' }],
      seloServidor: { texto: 'NFE.io ligada', dica: '', classe: 'pill-success', icone: 'i', girar: false }, abrirAvulsa: nada, abrirModelo: nada, bloquear: nada, atualizarTudo: nada,
    }
    const ver = () => topo('pages/emissao-servico.vue', 'CadastrosTopo', est)
    const a = await ver()
    umTitulo(a, 'Contabilidade')
    assert.equal(fileiras(a).length, 1, 'antes da senha: nem a fileira de dentro')
    assert.equal(barra(a), null)
    assert.doesNotMatch(a, /<button/)
    token.value = 'x'
    const h = await ver()
    umTitulo(h, 'Contabilidade')
    assert.deepEqual(fileiras(h)[1], ['*Emissão de Serviço', 'Compra'])
    ordem(barra(h), ['> nota avulsa', '> bloquear', '> Atualizar', '> nova nota fixa', 'NFE.io ligada'], 'Contabilidade')
    est.relendoNfeio = true
    assert.match(texto(await ver()), /relendo a NFE\.io…/)
    est.relendoNfeio = false
    est.area = est.areaModel = 'compra'
    const c = await ver()
    assert.deepEqual(fileiras(c)[1], ['Emissão de Serviço', '*Compra'])
    ordem(barra(c), ['> bloquear', '> Atualizar'], 'Compra')
    assert.doesNotMatch(c, /nota avulsa|nova nota fixa|NFE\.io ligada/, 'em Compra, só o que já aparecia')
    const t = tplDe('pages/emissao-servico.vue')
    assert.match(t, /<\/CadastrosTopo>\s*<SenhaExtraTrava v-if="!trava\.token\.value" titulo="Contabilidade" :trava="trava" :minutos="30" \/>\s*<template v-else>\s*<SenhaExtraRenovar :trava="trava" \/>/)
    // Na ordem nova da barra há dois botões entre "nota avulsa" e "nova nota fixa".
    assert.match(tplDe('components/NfseEmitir.vue'), /Use <span class="font-medium text-foreground">\+ nova nota fixa<\/span> lá em cima\.\s*<\/p>/)
    assert.match(ler('pages/emissao-servico.vue'), /const opcoesArea = \[\s*\{ id: 'servico', rotulo: 'Emissão de Serviço' \},\s*\{ id: 'compra', rotulo: 'Compra' \},\s*\]/, 'sem símbolo')
  }
  console.log('cadastros-topo-m417-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
