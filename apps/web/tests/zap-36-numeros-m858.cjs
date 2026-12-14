// Run from apps/web: node tests/zap-36-numeros-m858.cjs
// M-858 (Prévia 152, 13/12/2026): Cadastros › Atendimento › Zap com os 36 números do Celular, o Símbolo
// (a peça SimboloTrocarTirar, a coluna Símbolo do cadastro Plataforma da M-783) e a Conta por bolinhas
// (components/ZapContaMenu.vue). A página DE VERDADE (setup + HTML de SSR), o topo de Cadastros de verdade,
// a peça da M-550 de verdade, a peça do Símbolo de verdade e o menu de verdade; o servidor é um dublê
// no formato do contrato da M-855 (contrato_atendimento_1412.md, seção 3). Trava:
//  - as linhas são as `linhas` (os 36); sem elas (servidor de antes), os `numeros` de hoje;
//  - A–Z pelo nome (7buyers, agil, aguiar, aguiar2, alto, atlas…), sem nome no fim pelo número;
//    "36 números · 0 selecionados";
//  - os 13 sem Meta: Plataforma WhatsApp, as colunas da Meta "—" e nenhum Testar; os 23: as colunas do
//    número da Meta (numero_ref);
//  - o Símbolo: 22×22 depois da caixinha, à esquerda; número comum = a imagem dele (Trocar + Tirar) ou o
//    WhatsApp (só Trocar); número de marca = o logo da marca + Trocar, sem Tirar, e o Trocar vai para a
//    rota do logo da marca com os formatos do logo; sem ponto entre Trocar e Tirar;
//  - a Conta: minúscula; sem nome "—" cinza (nunca o nome da Meta); o menu de 256 px com o título, o
//    Fechar e BOLINHAS (nunca caixinhas): a de outro número apagada "· já usado no final 3440";
//    "Nenhuma conta usa este número"; clicar grava pela rota do S, a marcada tira o nome, a recusa fica
//    em vermelho e nada muda;
//  - quem não mexe no Zap: sem Trocar, sem Tirar e sem menu;
//  - o Excel: sem Símbolo e sem Testar; a Conta = o nome ("—" sem nome);
//  - a edição do número (Apps da Meta) não aceita digitar o nome: usa o mesmo menu, e o Salvar não manda
//    o nome_na_barra.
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

;(async () => {
  // ─────────────── 1) os 36, na ordem, com o contador
  {
    const t = await abrir()
    const h = await t.html()
    const ls = linhasHtml(h)
    assert.equal(ls.length, 36, 'os 36 telefones do Celular')
    assert.equal(ls.filter((l) => !l.meta).length, 13, 'os 13 sem ligação com a Meta')
    assert.deepEqual(ls.slice(0, 6).map(contaDe), ['7buyers', 'agil', 'aguiar', 'aguiar2', 'alto', 'atlas'], 'A–Z pelo nome (pt-BR)')
    assert.deepEqual(ls.slice(-2).map((l) => l.final), ['0779', '2124'], 'sem nome no fim, pelo número')
    assert.deepEqual(ls.slice(-2).map(contaDe), ['—', '—'])
    assert.ok(ls.slice(0, -2).every((l) => contaDe(l) !== '—'), 'os outros 34 com nome')
    const nomes = ls.slice(0, -2).map(contaDe)
    assert.deepEqual(nomes, [...nomes].sort(new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' }).compare))
    assert.equal(texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, ''), '36 números · 0 selecionados')
    // O cabeçalho: caixinha | Símbolo (à esquerda) | Plataforma | Conta | Número | …
    const ths = [...tabela(h).matchAll(/<th\b([^>]*)>([^<]*)<\/th>/g)].map((m) => [m[2].trim(), /text-left/.test(m[1]) ? 'esq' : 'centro'])
    assert.deepEqual(ths.map((x) => x[0]), ['', 'Símbolo', 'Plataforma', 'Conta', 'Número', 'Conexão', 'Última leitura', 'Erro', 'Respostas no mês', 'Envio', 'Foto no WhatsApp', 'Testar conexão'])
    assert.equal(ths[1][1], 'esq', 'Símbolo à esquerda')
    assert.ok(ths.slice(2).every((x) => x[1] === 'centro'), 'as outras centralizadas')
    assert.match(tabela(h), /<col class="w-\[130px\]" data-coluna="simbolo">/, 'a coluna do Símbolo com a largura da imagem + Trocar + Tirar')

    // ─────────────── 2) sem Meta × com Meta
    const aguiar2 = linhaDoFinal(ls, '3420')
    assert.equal(aguiar2.meta, false)
    assert.equal(texto(celula(aguiar2, 'plataforma')), 'WhatsApp')
    for (const c of ['conexao', 'ultima_leitura', 'erro', 'respostas', 'envio']) assert.equal(texto(celula(aguiar2, c)), '—', `3420 ${c}`)
    assert.equal(texto(celula(aguiar2, 'testar')), '—')
    assert.doesNotMatch(aguiar2.html, /data-acao="testar"/, 'sem o botão Testar')
    assert.match(celula(aguiar2, 'conexao'), /^$|—/)
    assert.match(aguiar2.html, /title="Sem ligação com a Meta: o número só está no Cadastros › Contas › Celular\."/)
    const jlas2 = linhaDoFinal(ls, '0424')
    assert.equal(jlas2.meta, true)
    assert.equal(texto(celula(jlas2, 'conexao')), 'Ativado')
    assert.equal(texto(celula(jlas2, 'respostas')), '7')
    assert.equal(texto(celula(jlas2, 'envio')), 'Ativado')
    assert.match(jlas2.html, /data-acao="testar"/, 'o ligado à Meta tem o Testar')
    assert.equal(texto(celula(jlas2, 'numero')), '+55 11 93000-0424')
    assert.equal(ls.filter((l) => /data-acao="testar"/.test(l.html)).length, 23, 'Testar só nos 23')

    // ─────────────── 3) o Símbolo
    const simbolo = (tr) => celula(tr, 'simbolo')
    const botoes = (tr) => [...simbolo(tr).matchAll(/data-acao="(trocar|tirar)"/g)].map((m) => m[1])
    // Número de marca com logo (0710 charlots, 7003 uranyx): o logo + Trocar, sem Tirar.
    for (const f of ['0710', '7003']) {
      const s = simbolo(linhaDoFinal(ls, f))
      assert.match(s, new RegExp(`<img src="${MARCAS[f].logo_url.replace(/[?.]/g, '\\$&')}"[^>]*data-simbolo="imagem"`), `${f}: o logo da marca`)
      assert.match(s.replace(/\s/g, ""), /width:22px;height:22px/, "22×22")
      assert.deepEqual(botoes(linhaDoFinal(ls, f)), ['trocar'], `${f}: Trocar, sem Tirar`)
      assert.doesNotMatch(texto(s), /da marca/, 'sem escrever "da marca"')
    }
    // 0970 7buyers: o logo branco com o fundo da marca.
    assert.match(simbolo(linhaDoFinal(ls, '0970')).replace(/\s/g, ''), /background-color:#EE1C25/i, 'o fundo do logo (logo_fundo)')
    // Marca sem logo (0005 locagil): o WhatsApp + Trocar.
    assert.match(simbolo(linhaDoFinal(ls, '0005')), /data-simbolo-plataforma="whatsapp" data-tamanho="22"/)
    assert.deepEqual(botoes(linhaDoFinal(ls, '0005')), ['trocar'])
    // Número com imagem própria (0126 luno): a imagem + Trocar + Tirar.
    assert.match(simbolo(linhaDoFinal(ls, '0126')), /<img src="\/api\/publico\/zap\/cel-0126\/simbolo\?v=2"/)
    assert.deepEqual(botoes(linhaDoFinal(ls, '0126')), ['trocar', 'tirar'])
    // Número comum sem imagem (3440 poofy): o WhatsApp + Trocar.
    assert.match(simbolo(linhaDoFinal(ls, '3440')), /data-simbolo-plataforma="whatsapp"/)
    assert.deepEqual(botoes(linhaDoFinal(ls, '3440')), ['trocar'])
    for (const l of ls) assert.doesNotMatch(texto(simbolo(l)), /·/, 'sem ponto entre Trocar e Tirar')
    assert.match(simbolo(linhaDoFinal(ls, '3440')), /title="Imagem quadrada \(o WhatsApp corta\)\."/, 'a dica do Trocar')
    assert.match(simbolo(linhaDoFinal(ls, '3440')), /class="text-xs text-primary[^"]*"[^>]*data-acao="trocar"/)
    assert.match(simbolo(linhaDoFinal(ls, '0126')), /class="text-xs text-muted-foreground hover:text-destructive[^"]*"[^>]*data-acao="tirar"/)
    // As rotas e os formatos de cada um.
    const linha = (f) => t.p.linhas.find((l) => l.final === f)
    const marca = t.p.simboloDaLinha(linha('0710'))
    assert.equal(marca.rota, '/api/marcas/marca-charlots/logo', 'o Trocar do número de marca grava o LOGO DA MARCA')
    assert.equal(marca.podeTirar, false)
    assert.deepEqual([marca.tipos, marca.maxBytes, marca.formatos], [['image/png', 'image/jpeg', 'image/gif'], 1024 * 1024, 'PNG, JPG ou GIF'], 'os formatos do logo (os do Escolher logo)')
    const comum = t.p.simboloDaLinha(linha('3440'))
    assert.equal(comum.rota, '/api/atendimento/zap/numeros/num-3440/simbolo')
    assert.equal(comum.tipos, undefined, 'número comum: os formatos da peça (os do Plataforma: PNG, JPG ou SVG até 200 KB)')
    assert.equal(t.p.simboloDaLinha(linha('0126')).rota, '/api/atendimento/zap/numeros/cel-0126/simbolo', 'sem Meta: o id da linha')
    // O que a tela faz com a peça: trocou/tirou → relê a lista; erro → a frase em vermelho em cima da
    // tabela (a imagem de antes fica, porque nada foi relido).
    assert.match(pagina.tpl, /@trocou="aoMudarImagem"\n\s+@tirou="aoMudarImagem"\n\s+@erro="\(m: string\) => \(erroLinha = m\)"/)
    t.p.erroLinha = 'Envie uma imagem PNG, JPG ou SVG.'
    let h2 = await t.html()
    assert.match(h2, /role="alert" data-aviso="erro-linha"><i data-icone="AlertCircle"[^>]*><\/i> Envie uma imagem PNG, JPG ou SVG\./)
    assert.match(simbolo(linhasHtml(h2).find((l) => l.final === '0126')), /<img src="\/api\/publico\/zap\/cel-0126\/simbolo\?v=2"/, 'a antiga fica')
    await t.p.aoMudarImagem()
    assert.equal(t.recarregou.length, 1, 'trocou/tirou: relê')
    assert.equal(t.p.erroLinha, null, 'e o aviso some')
    h2 = await t.html()
    assert.doesNotMatch(h2, /data-aviso="erro-linha"/)

    // ─────────────── 4) a Conta e o menu
    const c0424 = celula(jlas2, 'conta')
    assert.match(c0424, /data-acao="conta"[^>]*>jlas2<\/button>/)
    assert.match(c0424, /class="z-\[70\] w-64 /, 'o menu de 256 px')
    assert.match(c0424, /data-titulo-menu>Nomes das contas deste número em Cadastros › Contas › Celular<\/p>/)
    assert.match(c0424, /title="Fechar" aria-label="Fechar" data-acao="fechar"/)
    assert.doesNotMatch(c0424, /type="checkbox"/, 'nunca caixinhas')
    const opcoes = [...c0424.matchAll(/<label class="[^"]*" data-opcao="([^"]+)"><input ([^>]*)>([\s\S]*?)<\/label>/g)].map((m) => ({ nome: m[1], input: m[2], resto: texto(m[3]) }))
    assert.deepEqual(opcoes.map((o) => o.nome), ['atv', 'jlas2', 'minas', 'poofy'], 'A–Z')
    assert.ok(opcoes.every((o) => /type="radio"/.test(o.input)), 'bolinhas')
    assert.deepEqual(opcoes.map((o) => /checked/.test(o.input)), [false, true, false, false], 'a do nome de agora marcada')
    assert.match(opcoes[3].input, /disabled/, 'poofy apagada')
    assert.equal(opcoes[3].resto, 'poofy · já usado no final 3440')
    assert.match(c0424, /data-opcao="poofy"[^>]*class|class="[^"]*cursor-not-allowed opacity-50[^"]*" data-opcao="poofy"/)
    const c0779 = celula(linhaDoFinal(ls, '0779'), 'conta')
    assert.match(c0779, /class="max-w-full truncate hover:underline text-muted-foreground"[^>]*>—<\/button>/, '"—" cinza')
    assert.match(c0779, /data-opcao="eron"[\s\S]*?disabled[\s\S]*?· já usado no final 0767/)
    assert.match(celula(linhaDoFinal(ls, '2124'), 'conta'), /data-aviso="sem-opcao">Nenhuma conta usa este número</)
    assert.doesNotMatch(c0779, /Nome Meta/, 'nunca o nome da Meta')
    // A conta é minúscula mesmo se o servidor mandar maiúscula.
    const tm = telaFalsa()
    tm.linhas.find((l) => l.final === '1368').nome = 'ZORVEX'
    const hm = await (await abrir({ tela: tm })).html()
    assert.equal(contaDe(linhaDoFinal(linhasHtml(hm), '1368')), 'zorvex')

    // ─────────────── 5) o Excel: sem Símbolo e sem Testar; a Conta = o nome
    t.p.baixarExcel()
    const csv = await t.baixados[0].text()
    const linhasCsv = csv.replace(/^﻿/, '').split('\n').map((l) => l.split('","').map((v) => v.replace(/^"|"$/g, '')))
    assert.deepEqual(linhasCsv[0], ['Plataforma', 'Conta', 'Número', 'Conexão', 'Última leitura', 'Erro', 'Respostas no mês', 'Envio', 'Foto no WhatsApp'])
    assert.equal(linhasCsv.length, 37)
    assert.deepEqual(linhasCsv.slice(1, 3).map((l) => l[1]), ['7buyers', 'agil'])
    assert.deepEqual(linhasCsv.slice(-2).map((l) => l[1]), ['—', '—'])
    assert.equal(linhasCsv.find((l) => l[2] === '+55 11 93000-3420')[0], 'WhatsApp')

    // ─────────────── 6) o Filtrar: o Símbolo e o Testar não têm caixinhas
    assert.deepEqual(t.p.opcoes.simbolo, [])
    assert.deepEqual(t.p.opcoes.testar, [])
    assert.ok(t.p.opcoes.conta.length > 30)
  }

  // ─────────────── 7) quem não mexe no Zap: só olha
  {
    const t = await abrir({ mexe: false })
    const h = await t.html()
    assert.doesNotMatch(tabela(h), /data-acao="(trocar|tirar|conta)"/, 'sem Trocar, sem Tirar e sem menu')
    assert.doesNotMatch(tabela(h), /data-menu-conta/)
    const ls = linhasHtml(h)
    assert.match(celula(linhaDoFinal(ls, '0424'), 'conta'), /data-conta="texto">jlas2</)
    assert.match(celula(linhaDoFinal(ls, '2124'), 'conta'), /class="text-muted-foreground" data-conta="texto">—</)
    assert.match(celula(linhaDoFinal(ls, '0710'), 'simbolo'), /data-simbolo="imagem"/, 'a imagem continua')
    assert.match(tabela(h), /<col class="w-\[64px\]" data-coluna="simbolo">/)
  }

  // ─────────────── 8) servidor de antes (sem `linhas`): os `numeros` de hoje, sem perder nada
  {
    const t = await abrir({ tela: telaFalsa({ comLinhas: false }) })
    const ls = linhasHtml(await t.html())
    assert.equal(ls.length, 23)
    assert.ok(ls.every((l) => l.meta))
    assert.equal(contaDe(linhaDoFinal(ls, '0424')), 'jlas2', 'o nome_na_barra')
    // Sem opções do servidor, só o nome de agora (marcado, para poder ser tirado).
    assert.deepEqual([...celula(linhaDoFinal(ls, '0424'), 'conta').matchAll(/data-opcao="([^"]+)"/g)].map((m) => m[1]), ['jlas2'])
    assert.equal(t.p.simboloDaLinha(t.p.linhas[0]).rota.startsWith('/api/atendimento/zap/numeros/num-'), true)
  }

  // ─────────────── 9) gravar o nome: a linha nova entra na hora (e reordena) e a tela relê
  {
    const t = await abrir()
    const nova = { ...linhaDe(['1368', 'vortan']) }
    await t.p.aoGravarLinha(nova)
    assert.equal(t.recarregou.length, 1)
    const ls = linhasHtml(await t.html())
    const nomes = ls.map(contaDe)
    assert.ok(nomes.includes('vortan') && !nomes.includes('zorvex'))
    assert.equal(nomes.indexOf('vortan'), nomes.indexOf('vita') + 1, 'vortan logo depois de vita (A–Z)')
  }

  // ─────────────── 10) o menu: clicar grava, a marcada tira, a apagada não faz nada, a recusa fica
  {
    const { descriptor } = parse(ler('components/ZapContaMenu.vue'), { filename: 'ZapContaMenu.vue' })
    const codigo = transpile(compileScript(descriptor, { id: 'menu' }).content)
    async function menu(linha, resposta) {
      const chamadas = []
      const emitidos = []
      const api = async (url, { method = 'GET', body } = {}) => {
        chamadas.push([method, url, structuredClone(body)])
        if (resposta instanceof Error) throw resposta
        return resposta
      }
      const mod = { exports: {} }
      new Function('require', 'module', 'exports', 'useApi', codigo)((n) => ({ vue: Vue, 'lucide-vue-next': icones, 'reka-ui': reka })[n] ?? require(n), mod, mod.exports, () => ({ api }))
      const props = Vue.reactive({ linha, podeEditar: true, comoCampo: false })
      const b = Vue.proxyRefs(mod.exports.default.setup(props, { expose() {}, emit: (...a) => emitidos.push(a), attrs: {}, slots: {} }))
      b.aberto = true
      return { b, chamadas, emitidos }
    }
    const l1368 = linhaDe(['1368', 'zorvex'])
    // Outra bolinha: grava ela, fecha e avisa a tela.
    const gravada = { ...l1368, nome: 'vortan' }
    let m = await menu(l1368, gravada)
    await m.b.escolher({ nome: 'vortan', usado_no_final: null })
    assert.deepEqual(m.chamadas, [['PATCH', '/api/atendimento/zap/numeros/num-1368/nome', { nome: 'vortan' }]])
    assert.deepEqual(m.emitidos, [['gravou', gravada]])
    assert.equal(m.b.aberto, false)
    // A marcada: tira o nome (null).
    m = await menu(l1368, { ...l1368, nome: null })
    await m.b.escolher({ nome: 'zorvex', usado_no_final: null })
    assert.deepEqual(m.chamadas[0][2], { nome: null })
    // A apagada ("já usado no final"): nada.
    m = await menu(linhaDe(['0424', 'jlas2']), null)
    await m.b.escolher({ nome: 'poofy', usado_no_final: '3440' })
    assert.deepEqual(m.chamadas, [])
    assert.deepEqual(m.emitidos, [])
    // A recusa do servidor: em vermelho, o menu fica aberto, nada muda.
    m = await menu(linhaDe(['0424', 'jlas2']), recusa(409, { code: 'nome_ja_usado', mensagem: 'já usado no final 3440' }))
    await m.b.escolher({ nome: 'atv', usado_no_final: null })
    assert.equal(m.b.erro, 'já usado no final 3440')
    assert.equal(m.b.aberto, true)
    assert.deepEqual(m.emitidos, [])
    // As regras puras.
    assert.equal(MENU.nomeAoClicar('jlas2', { nome: 'jlas2', usado_no_final: null }), null)
    assert.equal(MENU.nomeAoClicar('JLAS2', { nome: 'jlas2', usado_no_final: null }), null, 'a marcada sem olhar maiúscula')
    assert.equal(MENU.nomeAoClicar(null, { nome: 'atv', usado_no_final: null }), 'atv')
    assert.deepEqual(MENU.opcoesDaConta({ nome: 'velho', opcoes_nome: [{ nome: 'b', usado_no_final: null }, { nome: 'a', usado_no_final: '0001' }, { nome: 'b', usado_no_final: null }] }).map((o) => o.nome),
      ['a', 'b', 'velho'], 'A–Z, sem repetir; o nome de agora fora das opções entra para poder ser tirado')
    assert.equal(MENU.nomeDaConta({ nome: '  Poofy ' }), 'poofy')
    assert.equal(MENU.nomeDaConta({ nome: null }), '')
    assert.deepEqual(MENU.linhasDaTela(null), [])
    assert.deepEqual(MENU.linhaDoNumero({ id: 'x', display_phone_number: '+55 11 95109-0424', nome_na_barra: null }),
      { id: 'x', telefone: '5511951090424', display_phone_number: '+55 11 95109-0424', final: '0424', nome: null, opcoes_nome: [], simbolo: null, marca: null, tem_meta: true, numero_ref: 'x' })
    assert.equal(MENU.ROTAS_LINHA.simbolo('cel-0126'), '/api/atendimento/zap/numeros/cel-0126/simbolo')
    assert.equal(MENU.ROTAS_LINHA.logoDaMarca('marca-7buyers'), '/api/marcas/marca-7buyers/logo')
    // A recusa do logo de hoje vem só com o código: a peça traduz pela frase da Marcas.
    assert.match(MENU.LOGO_DA_MARCA.erros.logo_too_large, /Logo muito grande/)
    assert.match(MENU.LOGO_DA_MARCA.erros.logo_tipo_invalido, /PNG, JPG ou GIF/)
    assert.equal(MENU.ROTAS_LINHA.nome('a/b'), '/api/atendimento/zap/numeros/a%2Fb/nome')
  }

  // ─────────────── 11) a fonte: lixeira desligada como antes; nada da Meta; a edição sem digitar o nome
  {
    assert.match(pagina.fonte, /excluir: \{\n\s+pode: false,\n\s+dica: DICA_LIXEIRA,/, 'a lixeira continua desligada')
    // A foto do perfil (M-861) tem o teste dela (zap-foto-m861.cjs): a rota /foto só no Reenviar.
    assert.equal((pagina.fonte.match(/\/foto\b/g) || []).length, 1, 'a rota da foto só no reenviarFoto')
    assert.doesNotMatch(pagina.tpl, /verified_name/, 'a Conta nunca mostra o nome da Meta')
    const zapNum = ler('components/AtendimentoZapNumeros.vue')
    assert.doesNotMatch(zapNum, /v-model="numeroForm\.nome_na_barra"/, 'o nome não se digita mais')
    assert.match(zapNum, /<ZapContaMenu v-if="linhaDoModal" :linha="linhaDoModal" :pode-editar="mexe" como-campo @gravou="aoGravarNome" \/>/)
    const salvar = zapNum.slice(zapNum.indexOf('async function salvarNumero'), zapNum.indexOf('async function', zapNum.indexOf('async function salvarNumero') + 10))
    assert.doesNotMatch(salvar, /nome_na_barra/, 'o Salvar da janela não manda o nome')
    // Os 23 de "Apps da Meta" continuam os `numeros` (a lista nova não entra lá).
    assert.match(zapNum, /const numerosDaConta = \(conta: ContaZap\) => \(tela\.value\?\.numeros \|\| \[\]\)\.filter/)
  }

  console.log('ok — zap-36-numeros-m858')
})().catch((e) => { console.error(e); process.exit(1) })
