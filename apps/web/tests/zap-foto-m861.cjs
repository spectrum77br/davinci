// Run from apps/web: node tests/zap-foto-m861.cjs
// M-861 (Harry 13/12/2026): a coluna "Foto no WhatsApp" do Cadastros › Atendimento › Zap — a foto do perfil
// do WhatsApp Business na Meta. A página DE VERDADE (o mesmo molde de zap-36-numeros-m858.cjs); o servidor é
// um dublê no formato do contrato (contrato_atendimento_1412.md, seção 3: `linhas[].foto`). Trava:
//  - a coluna fica entre Envio e Testar conexão, no Layout e no Excel;
//  - "Enviada 13/12 19:40" (o último envio que deu certo); "Erro" em vermelho com a frase da Meta no mouse;
//    "Sem símbolo" e "Desligado" em cinza; "—" no número sem ligação e no ligado nunca enviado;
//  - o "Reenviar" só no ligado (enviada, erro, nunca enviado) e só para quem mexe no Zap; "Enviando…" sem
//    link; o clique chama POST /api/atendimento/zap/numeros/<id>/foto UMA vez (dois cliques = um envio);
//  - a recusa do servidor (ex.: chave desligada) fica em vermelho e nada mais muda.
require('./requerer-til.cjs')
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')
// A peça do Símbolo de verdade (o PUT e o DELETE dela são testados em simbolo-trocar-tirar-m856.cjs).
const { pecaSimbolo } = require('./simbolo-peca.cjs')

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { status, data: { detail } })
const vueSemMontar = { ...Vue, onMounted: () => {}, onBeforeUnmount: () => {}, withAsyncContext: (f) => [f(), () => {}] }

// O reka-ui: o menu SEMPRE aberto no HTML (para conferir o que tem dentro).
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { ...attrs }, slots.default?.()) }
const reka = {
  PopoverRoot: { props: ['open'], emits: ['update:open'], setup: (_, { slots }) => () => Vue.h('span', { 'data-popover': '' }, slots.default?.()) },
  PopoverTrigger: caixa,
  PopoverPortal: caixa,
  PopoverContent: { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('div', { class: attrs.class, 'data-menu-conta': attrs['data-menu-conta'] }, slots.default?.()) },
}

// A peça da M-550 de verdade (o composable e os três componentes).
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
function componente(arq, globais = {}, extra = {}) {
  const { descriptor: d, errors } = parse(ler(arq), { filename: arq })
  assert.deepEqual(errors, [], arq)
  const mod = { exports: {} }
  const requerer = (n) => ({ vue: Vue, 'lucide-vue-next': icones, 'reka-ui': reka, '~/composables/useSelecaoLote': pecaLote, ...extra })[n] ?? require(n)
  new Function('require', 'module', 'exports', ...Object.keys(globais), transpile(compileScript(d, { id: arq, inlineTemplate: true }).content))(requerer, mod, mod.exports, ...Object.values(globais))
  return mod.exports.default
}
const COMPONENTES_LOTE = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => [nome, componente(`components/${nome}.vue`)]))
const MENU = require('~/components/ZapContaMenu.vue')

// ═══════════════════════════════════════════════ o servidor de mentira (contrato da M-855, seção 3)
// Os 36: [final, nome, tem_meta, extra]. Os 13 sem Meta são os do texto.
const SEM_META = ['1532', '1615', '2124', '3420', '0126', '0779', '0941', '1021', '1075', '1131', '7003', '5721', '0970']
const NOMES = [
  ['0710', 'charlots'], ['3440', 'poofy'], ['0342', 'barbosa'], ['0343', 'mini'], ['0361', 'mega'], ['0424', 'jlas2'],
  ['0529', 'marquezini'], ['0634', 'forpaper'], ['0767', 'eron'], ['1238', 'aguiar'], ['1368', 'zorvex'], ['1532', 'counhago'],
  ['1615', 'velasco'], ['1764', 'kia'], ['2124', null], ['2234', 'nexus'], ['2453', 'vita'], ['2511', 'injox'], ['2557', 'kfa2'],
  ['2754', 'jlas'], ['3004', 'inova'], ['3420', 'aguiar2'], ['0126', 'luno'], ['0225', 'eron2'], ['0779', null], ['0941', 'victor mei'],
  ['0972', 'dream2'], ['0990', 'atlas'], ['1021', 'lucas mei'], ['1027', 'alto'], ['1075', 'oliveira'], ['1131', 'fiore'],
  ['7003', 'uranyx'], ['0005', 'locagil'], ['5721', 'agil'], ['0970', '7buyers'],
]
assert.equal(NOMES.length, 36)
const MARCAS = {
  '0710': { id: 'marca-charlots', nome: 'charlots', logo_url: '/api/publico/marca/marca-charlots/logo?v=3', logo_fundo: null, has_logo: true },
  '7003': { id: 'marca-uranyx', nome: 'uranyx', logo_url: '/api/publico/marca/marca-uranyx/logo?v=1', logo_fundo: null, has_logo: true },
  '0005': { id: 'marca-locagil', nome: 'locagil', logo_url: null, logo_fundo: null, has_logo: false },
  '0970': { id: 'marca-7buyers', nome: '7buyers', logo_url: 'https://7buyers.com.br/logo.png', logo_fundo: '#EE1C25', has_logo: false },
}
const OPCOES = {
  '0424': [{ nome: 'atv', usado_no_final: null }, { nome: 'jlas2', usado_no_final: null }, { nome: 'minas', usado_no_final: null }, { nome: 'poofy', usado_no_final: '3440' }],
  '0779': [{ nome: 'eron', usado_no_final: '0767' }],
  '2124': [],
  '1368': [{ nome: 'vortan', usado_no_final: null }, { nome: 'zorvex', usado_no_final: null }],
}
const tel = (final) => `1193000${final}`
const fone = (final) => `+55 11 93000-${final}`
function linhaDe([final, nome]) {
  const temMeta = !SEM_META.includes(final)
  return {
    id: temMeta ? `num-${final}` : `cel-${final}`,
    telefone: tel(final),
    display_phone_number: fone(final),
    final,
    nome,
    opcoes_nome: OPCOES[final] ?? (MARCAS[final] ? [{ nome: MARCAS[final].nome, usado_no_final: null }] : (nome ? [{ nome, usado_no_final: null }] : [])),
    simbolo: final === '0126' ? '/api/publico/zap/cel-0126/simbolo?v=2' : null,
    marca: MARCAS[final] ?? null,
    tem_meta: temMeta,
    numero_ref: temMeta ? `num-${final}` : null,
    foto: { estado: 'desligado', em: null, mensagem: null },
  }
}
function numeroDaMeta([final, nome]) {
  return {
    id: `num-${final}`, conta_ref: 'conta-1', phone_number_id: `pn${final}`, display_phone_number: fone(final),
    verified_name: `Nome Meta ${final}`, nome_status: 'APPROVED', nome_na_barra: nome, marca_id: null, canal_id: `canal-${final}`,
    modo: 'humano', teste: false, etapa: 'ativo', caso_migracao: null, envio_ligado: true, destinos_teste: [],
    teto_dia: null, teto_efetivo: 250, enviados_hoje: 0, respostas_mes: 7, cobradas_mes: 0, saude_status: 'ok', qualidade: 'GREEN', limite: null,
    conexao: { codigo: 'conectado', frase: 'Recebendo' }, ultimo_recebido_em: null, ultimo_enviado_em: null, ultimo_erro: null, ultimo_erro_em: null,
    tem_pin: true, registro: { pode: false, motivo: null, tentativas_72h: 0 }, webhook_outro: [], testado_em: null, observacao: null,
  }
}
function telaFalsa({ comLinhas = true } = {}) {
  const numeros = NOMES.filter(([f]) => !SEM_META.includes(f)).map(numeroDaMeta)
  return {
    chaves: { leitura: true, envio: true, cadastro: true, producao: true, lista_de_teste: false, foto_perfil: false },
    campos_do_webhook: [], apps: [], contas: [], numeros, alertas: [], eventos_parados: { total: 0, por_resultado: {} },
    ...(comLinhas ? { linhas: NOMES.map(linhaDe) } : {}),
  }
}

// ═══════════════════════════════════════════════ a página
const ARQ = 'pages/cadastro-atendimento-zap.vue'
const pagina = (() => {
  const { descriptor, errors } = parse(ler(ARQ), { filename: 'cadastro-atendimento-zap.vue' })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: 'zap-m858' })
  const template = compileTemplate({ source: descriptor.template.content, filename: 'cadastro-atendimento-zap.vue', id: 'zap-m858', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
  assert.deepEqual(template.errors, [])
  return { fonte: descriptor.scriptSetup.content, tpl: descriptor.template.content, codigo: transpile(script.content), desenho: transpile(template.code) }
})()

async function abrir({ mexe = true, tela = telaFalsa(), api: apiDada } = {}) {
  const chamadas = []
  const baixados = []
  const api = apiDada || (async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body instanceof FormData ? ['<arquivo>'] : body ? [structuredClone(body)] : [])])
    if (url === '/api/atendimento/canais') return []
    throw new Error(`api falsa não conhece ${method} ${url}`)
  })
  const user = { role: 'admin', status: 'active', atendimento_mexe: true, permissions: {} }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: () => {}, useAuthStore: () => ({ user }),
    useIsAdmin: () => Vue.computed(() => true),
    // Os do Vue que o Nuxt importa sozinho (sem montar: a leitura dos canais e do Layout guardado não roda).
    onMounted: () => {}, watch: Vue.watch,
    document: { createElement: () => ({ click() {} }) },
    URL: { createObjectURL: (b) => { baixados.push(b); return 'blob:0' }, revokeObjectURL() {} },
    Blob,
  }
  const requerer = (n) => {
    if (n === 'vue') return vueSemMontar
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
    if (n === '~/lib/date') return { isoToday: () => '2026-12-13' }
    return require(n)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), pagina.codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const recarregou = []
  cru.tela.value = tela
  cru.zap.value = { mexe, ocupado: null, carregando: false, carregar: async () => { recarregou.push(1) }, testar: async () => {} }
  const p = Vue.proxyRefs(cru)
  const g = { useApi: () => ({ api }) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', pagina.desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: '/cadastros/atendimento-zap' })
    for (const [nome, c] of Object.entries(COMPONENTES_LOTE)) app.component(nome, c)
    app.component('SimboloTrocarTirar', pecaSimbolo({ api }))
    app.component('ZapContaMenu', componente('components/ZapContaMenu.vue', g))
    app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo'], setup: (pp) => () => Vue.h('i', { 'data-simbolo-plataforma': pp.plataforma, 'data-tamanho': pp.tamanho }) })
    app.component('LayoutColunasMenu', { render: () => null })
    app.component('AtendimentoZapNumeros', { render: () => null })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, html, chamadas, baixados, recarregou }
}
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const linhasHtml = (h) => [...tabela(h).matchAll(/<tr data-linha="([^"]+)" data-final="(\d+)" data-meta="(sim|nao)">([\s\S]*?)<\/tr>/g)]
  .map((m) => ({ id: m[1], final: m[2], meta: m[3] === 'sim', html: m[4] }))
const celula = (tr, chave) => {
  const m = new RegExp(`data-celula="${chave}"[^>]*>([\\s\\S]*?)</td>`).exec(tr.html)
  assert.ok(m, `célula ${chave} da linha ${tr.final}`)
  return m[1]
}
const contaDe = (tr) => {
  const c = celula(tr, 'conta')
  const b = /data-acao="conta"[^>]*>([^<]*)<\/button>/.exec(c) || /data-conta="texto"[^>]*>([^<]*)</.exec(c)
  return b ? b[1].trim() : texto(c)
}
const linhaDoFinal = (ls, final) => ls.find((l) => l.final === final)


// As fotos do dublê (o resto fica "desligado", como o telaFalsa do molde).
const EM = '2026-12-13T22:40:00Z'
const FOTOS = {
  '3440': { estado: 'enviada', em: EM, mensagem: null },
  '0424': { estado: 'erro', em: EM, mensagem: 'Erro: sem permissão na Meta' },
  '0005': { estado: 'sem_simbolo', em: null, mensagem: null },
  '0342': { estado: 'nao_enviada', em: null, mensagem: null },
  '0343': { estado: 'enviando', em: EM, mensagem: null },
  '1532': { estado: 'sem_meta', em: null, mensagem: null },
}
function telaComFotos() {
  const t = telaFalsa()
  t.chaves.foto_perfil = true
  t.linhas = t.linhas.map((l) => (FOTOS[l.final] ? { ...l, foto: FOTOS[l.final] } : l))
  return t
}
const fotoDe = (tr) => celula(tr, 'foto')
const linhaObj = (t, final) => t.p.tela.linhas.find((l) => l.final === final)

;(async () => {
  // ─────────────── 1) a coluna no lugar e os textos de cada estado
  {
    const t = await abrir({ tela: telaComFotos() })
    const h = await t.html()
    const ths = [...tabela(h).matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim()).filter(Boolean)
    const i = ths.indexOf('Foto no WhatsApp')
    assert.ok(i > 0, 'a coluna existe')
    assert.equal(ths[i - 1], 'Envio', 'depois do Envio')
    assert.equal(ths[i + 1], 'Testar conexão', 'antes do Testar conexão')
    assert.match(tabela(h), /<col class="w-\[200px\]" data-coluna="foto">/, 'largura própria: "Enviada 13/12 19:40 Reenviar" cabe')
    const ls = linhasHtml(h)
    const f = (final) => fotoDe(linhaDoFinal(ls, final))
    assert.match(texto(f('3440')), /^Enviada \d\d\/\d\d \d\d:\d\d Reenviar$/, 'Enviada com dia e hora, sem vírgula')
    assert.match(f('0424'), /class="text-destructive"[^>]*data-foto="erro"[^>]*>Erro</, 'Erro em vermelho')
    assert.match(linhaDoFinal(ls, '0424').html, /data-celula="foto"[^>]*title="Erro: sem permissão na Meta"/, 'a frase da Meta no mouse')
    assert.match(f('0005'), /class="text-muted-foreground"[^>]*data-foto="sem_simbolo"[^>]*>Sem símbolo</, 'Sem símbolo em cinza')
    assert.match(f('0710'), /class="text-muted-foreground"[^>]*data-foto="desligado"[^>]*>Desligado</, 'Desligado em cinza')
    assert.equal(texto(f('1532')), '—', 'sem ligação: —, sem Reenviar')
    assert.equal(texto(f('0342')), '— Reenviar', 'ligado e nunca enviado: — e o Reenviar')
    assert.equal(texto(f('0343')), 'Enviando…', 'enviando: sem link')
    assert.doesNotMatch(f('0005') + f('0710') + f('1532') + f('0343'), /data-acao="reenviar-foto"/)
    for (const final of ['3440', '0424', '0342']) assert.match(f(final), /data-acao="reenviar-foto"/, `Reenviar no ${final}`)
  }

  // ─────────────── 2) quem não mexe no Zap não vê o Reenviar (o texto continua)
  {
    const t = await abrir({ tela: telaComFotos(), mexe: false })
    const ls = linhasHtml(await t.html())
    assert.doesNotMatch(tabela(await t.html()), /data-acao="reenviar-foto"/)
    assert.match(texto(fotoDe(linhaDoFinal(ls, '3440'))), /^Enviada \d\d\/\d\d \d\d:\d\d$/)
  }

  // ─────────────── 3) o Reenviar: UMA chamada (dois cliques = um envio), "Enviando…" enquanto espera
  {
    const chamadas = []
    let soltar
    const api = async (url, { method = 'GET' } = {}) => {
      chamadas.push([method, url])
      if (url === '/api/atendimento/canais') return []
      if (method === 'POST' && url.endsWith('/foto')) {
        await new Promise((r) => { soltar = r })
        return { ...linhaObj(t, '3440'), foto: { estado: 'enviada', em: '2026-12-13T23:05:00Z', mensagem: null } }
      }
      throw new Error(`api falsa não conhece ${method} ${url}`)
    }
    const t = await abrir({ tela: telaComFotos(), api })
    const l = linhaObj(t, '3440')
    const um = t.p.reenviarFoto(l)
    const dois = t.p.reenviarFoto(l)
    await assentar()
    assert.equal(texto(fotoDe(linhaDoFinal(linhasHtml(await t.html()), '3440'))), 'Enviando…', 'enviando, sem link')
    soltar()
    await Promise.all([um, dois])
    assert.deepEqual(chamadas.filter(([m]) => m === 'POST'), [['POST', '/api/atendimento/zap/numeros/num-3440/foto']], 'um envio só')
    assert.equal(t.recarregou.length, 1, 'a tela relê depois')
    assert.equal(linhaObj(t, '3440').foto.em, '2026-12-13T23:05:00Z', 'a linha nova entra na hora')
  }

  // ─────────────── 4) a recusa do servidor fica em vermelho e nada mais muda
  {
    const api = async (url, { method = 'GET' } = {}) => {
      if (url === '/api/atendimento/canais') return []
      if (method === 'POST') throw recusa(409, { code: 'foto_desligada', mensagem: 'Desligado: a foto no WhatsApp ainda não está ligada.', detail: 'Desligado: a foto no WhatsApp ainda não está ligada.' })
      throw new Error(`api falsa não conhece ${method} ${url}`)
    }
    const t = await abrir({ tela: telaComFotos(), api })
    await t.p.reenviarFoto(linhaObj(t, '0342'))
    assert.match(t.p.erroLinha, /Desligado: a foto no WhatsApp ainda não está ligada/)
    assert.equal(linhaObj(t, '0342').foto.estado, 'nao_enviada')
    assert.equal(t.recarregou.length, 0)
  }

  // ─────────────── 5) o Excel leva a coluna (o texto da célula)
  {
    const t = await abrir({ tela: telaComFotos() })
    t.p.baixarExcel()
    const csv = await t.baixados[0].text()
    const linhasCsv = csv.replace(/^\uFEFF/, '').split('\n').map((l) => l.split('","').map((v) => v.replace(/^"|"$/g, '')))
    const col = linhasCsv[0].indexOf('Foto no WhatsApp')
    assert.ok(col > 0, 'no Excel')
    const porNumero = Object.fromEntries(linhasCsv.slice(1).map((r) => [r[linhasCsv[0].indexOf('Número')].slice(-4), r[col]]))
    assert.match(porNumero['3440'], /^Enviada \d\d\/\d\d \d\d:\d\d$/)
    assert.equal(porNumero['0424'], 'Erro')
    assert.equal(porNumero['0005'], 'Sem símbolo')
    assert.equal(porNumero['1532'], '—')
  }

  // ─────────────── 6) depois do Trocar: relê em 4 s e de novo enquanto houver "Enviando…" (só ligada)
  {
    const relogio = []
    const real = global.setTimeout
    global.setTimeout = (fn, ms) => { relogio.push([fn, ms]); return relogio.length }
    try {
      const t = await abrir({ tela: telaComFotos() })
      const antes = t.recarregou.length
      t.p.aoMudarImagem()
      await assentar()
      const [fn, ms] = relogio.at(-1)
      assert.equal(ms, 4000, 'relê em 4 s')
      const n = relogio.length
      await fn()
      await assentar()
      assert.ok(t.recarregou.length >= antes + 2, 'releu depois do Trocar e de novo em 4 s')
      assert.equal(relogio.length, n + 1, 'ainda há "Enviando…" (o 0343): agenda mais uma')
      // com a chave desligada não agenda nada
      const d = await abrir()
      const m = relogio.length
      d.p.aoMudarImagem()
      await assentar()
      assert.equal(relogio.filter(([, x]) => x === 4000).length, relogio.slice(0, m).filter(([, x]) => x === 4000).length, 'desligada: nenhuma releitura')
    } finally {
      global.setTimeout = real
    }
  }

  console.log('ok — zap-foto-m861')
})().catch((e) => { console.error(e); process.exit(1) })
