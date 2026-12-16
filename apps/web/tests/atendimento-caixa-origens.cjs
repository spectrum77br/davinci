// node tests/atendimento-caixa-origens.cjs — a CAIXA POR ORIGEM (M-860, Harry 13/12/2026, Prévia 152)
// e as PASTAS MARCADAS do e-mail debaixo da conta (M-859). Sem rede, com o /resumo no formato do
// contrato da M-855 (contrato_atendimento_1412.md §4):
//  - as funções puras: o Layout guardado (à prova de valor estragado), as opções das caixinhas (A–Z,
//    nome repetido = uma opção, Equipe pelo Nome do cadastro e "—"), os filtros do bloco Contas (Arquivadas: SÓ
//    arquivadas), para onde vai cada loja (conta, rede, site, Zap ou "Sem conta" — nenhuma some), os
//    e-mails da conta, as caixas do site, o clique e a linha acesa;
//  - a coluna renderizada (Vue SSR, setup de verdade): os blocos na ordem do Layout, as contas
//    A–Z por plataforma (A–Z pelo nome, sem título — M-879), as pastas marcadas debaixo da conta com
//    o nome exato (o asterisco) e 0 quando não tem, sem seta sem e-mail, Redes/Sites/WhatsApp com os
//    cinzas e o "—" no fim, e o "Sem conta";
//  - o cabeçalho (Plataforma | Conta | Equipe | Layout | Arquivadas) e o número das arquivadas;
//  - a caixinha de "Suas pastas" (M-859): só administrador, só pasta pessoal da ponte, a dica.
require('./requerer-til.cjs')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(tpl.errors, [], `${rel}: template compila`)
  return { descriptor, fonte, filename }
}
const cache = new Map()
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') {
    const passa = { setup: (_p, { slots }) => () => (slots.default ? slots.default() : null) }
    return { PopoverRoot: passa, PopoverTrigger: passa, PopoverPortal: passa, PopoverContent: { setup: (_p, { slots, attrs }) => () => Vue.h('div', attrs, slots.default ? slots.default() : []) } }
  }
  const m = /^~\/components\/(.+\.vue)$/.exec(nome)
  if (!m) return require(nome)
  if (!cache.has(m[1])) cache.set(m[1], exportsDe(sfc(`../components/${m[1]}`).descriptor))
  return cache.get(m[1])
}
function exportsDe(descriptor) {
  const mod = { exports: {} }
  if (!descriptor.script) return mod.exports
  new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
  return mod.exports
}
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const ICONE = { props: ['plataforma'], render() { return Vue.h('i', { 'data-icone': this.plataforma }) } }
const SIMBOLO = { props: ['plataforma', 'tamanho', 'decorativo', 'simbolo'], render() { return Vue.h('i', { 'data-simbolo-plataforma': this.plataforma }) } }
const CAIXA = { props: ['escolha', 'total', 'motivos', 'tique'], render() { return Vue.h('div', { 'data-stub-caixa': this.escolha?.grupo, 'data-total': this.total, 'data-loja': this.escolha?.integration_id || this.escolha?.store_info_id || this.escolha?.site }) } }

// Renderiza um SFC com setup de verdade dentro de um app SSR (defineModel precisa da instância).
async function renderizar(rel, props, filhos = {}) {
  const { descriptor } = sfc(rel)
  const { content } = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = {}
  const g = { computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, useApi: () => ({ api: async () => [] }) }
  const nomes = Object.keys(g)
  new Function('exports', 'require', ...nomes, transpile(content))(mod, requerer, ...nomes.map((n) => g[n]))
  const app = Vue.createSSRApp(mod.default, props)
  app.config.warnHandler = () => {}
  app.component('AtendimentoIconePlataforma', ICONE)
  app.component('PlataformaSimbolo', SIMBOLO)
  app.component('AtendimentoLojaGrupoEmails', CAIXA)
  for (const [n, c] of Object.entries(filhos)) app.component(n, c)
  return semComentarios(await renderToString(app))
}

const C = requerer('~/components/AtendimentoCaixaOrigens.vue')
const P = requerer('~/components/AtendimentoMailPastasDaCaixa.vue')

// ------------------------------------------------ dados no formato do contrato (M-855)
const conta = (emails, aguardando = 0) => ({ emails, abertas: 0, aguardando, total: 0 })
// As pastas MARCADAS (M-859): a chave é o nome comparável, o rótulo o nome EXATO, na ordem do Tuta.
const PASTAS = [
  { chave: '*problemas', rotulo: '*problemas', pastas: ['*problemas'], status: 'liga', ids: ['f1'] },
  { chave: 'devolucoes', rotulo: 'devoluçoes', pastas: ['devoluçoes'], status: 'liga', ids: ['f2'] },
  { chave: 'envio', rotulo: 'envio', pastas: ['envio'], status: 'liga', ids: ['f3'] },
  { chave: 'informativo', rotulo: 'informativo', pastas: ['informativo'], status: 'liga', ids: ['f4'] },
]
const CONTAS = [
  { id: 'c-mq', account_name: 'marquezini', plataforma: 'ml', sales_team: 101, equipe_nome: 'Equipe 1', arquivada: false, nao_lidas_duoke: 3 },
  { id: 'c-at', account_name: 'atlas', plataforma: 'ml', sales_team: 102, equipe_nome: 'Equipe 2', arquivada: false, nao_lidas_duoke: 0 },
  { id: 'c-am-at', account_name: 'atlas', plataforma: 'amazon', sales_team: 102, equipe_nome: 'Equipe 2', arquivada: false, nao_lidas_duoke: 0 },
  { id: 'c-vr', account_name: 'VR', plataforma: 'amazon', sales_team: null, equipe_nome: null, arquivada: false, nao_lidas_duoke: 0 },
  { id: 'c-jl2', account_name: 'jlas2', plataforma: 'ml', sales_team: 101, equipe_nome: 'Equipe 1', arquivada: true, nao_lidas_duoke: 0 },
  { id: 'c-er', account_name: 'eron', plataforma: 'ml', sales_team: 103, equipe_nome: 'Equipe 3', arquivada: true, nao_lidas_duoke: 4 },
  { id: 'c-sh', account_name: 'jlas', plataforma: 'shopee', sales_team: 101, equipe_nome: 'Equipe 1', arquivada: false, nao_lidas_duoke: 0 },
]
const RESUMO = {
  plataformas: [], flags: {}, canais: [],
  lojas: [
    { integration_id: 'i-mq', store_info_id: 'c-mq', plataforma: 'ml', conta: 'Marquezini', aguardando: 2, vencidas: 0, nao_lidas_duoke: 3, nao_lidas: 97 },
    { integration_id: 'i-er', store_info_id: 'c-er', plataforma: 'ml', conta: 'Eroon', integracao: 'ML Eroon', aguardando: 1, vencidas: 0, nao_lidas_duoke: 4 },
    { integration_id: 'i-sem', store_info_id: null, plataforma: 'shopee', conta: 'Loja sem cadastro', aguardando: 1, vencidas: 0, nao_lidas_duoke: 2 },
    { integration_id: null, rede_social_id: 'r-ig-ch', plataforma: 'instagram', conta: 'charlots', aguardando: 0, vencidas: 0, nao_lidas_duoke: 5 },
    { integration_id: null, rede_social_id: 'r-ig-loc', plataforma: 'instagram', conta: 'locagil', aguardando: 0, vencidas: 0, nao_lidas_duoke: 1 },
    { integration_id: null, externo_ref: 'site:charlots', plataforma: 'site', conta: 'Charlots', aguardando: 0, vencidas: 0, nao_lidas_duoke: 2 },
    { integration_id: null, externo_ref: 'zap:pn3440', plataforma: 'whatsapp', conta: 'poofy', aguardando: 0, vencidas: 0, nao_lidas_duoke: 6 },
  ],
  contas: CONTAS,
  nao_lidas_arquivadas: 4,
  redes: [
    { marca_id: 'm-ch', marca: 'charlots', rede: 'instagram', rede_nome: 'Instagram', simbolo: '/api/publico/rede/ig/simbolo?v=1', rede_social_id: 'r-ig-ch', rede_social_ids: ['r-ig-ch'], ligado: true, nao_lidas_duoke: 5 },
    { marca_id: 'm-ch', marca: 'charlots', rede: 'youtube', rede_nome: 'YouTube', simbolo: null, rede_social_id: 'r-yt-ch', rede_social_ids: ['r-yt-ch'], ligado: false, nao_lidas_duoke: 0 },
    { marca_id: 'm-7b', marca: '7buyers', rede: 'instagram', rede_nome: 'Instagram', simbolo: '/api/publico/rede/ig/simbolo?v=1', rede_social_id: 'r-ig-7b', rede_social_ids: ['r-ig-7b'], ligado: true, nao_lidas_duoke: 0 },
    { marca_id: 'm-ur', marca: 'uranyx', rede: 'facebook', rede_nome: 'Facebook', simbolo: null, rede_social_id: 'r-fb-ur', rede_social_ids: ['r-fb-ur'], ligado: true, nao_lidas_duoke: 0 },
  ],
  sites: [
    { email: 'admin@uranyx.com.br', marca_id: 'm-ur', marca: 'uranyx', caixa: 'admin', ligado: true, externo_ref: 'site:uranyx', nao_lidas_duoke: 0 },
    { email: 'sac@charlots.com.br', marca_id: 'm-ch', marca: 'charlots', caixa: 'sac', ligado: true, externo_ref: 'site:charlots', nao_lidas_duoke: 2 },
    { email: 'sac@poofy.com.br', marca_id: 'm-ch', marca: 'charlots', caixa: null, ligado: false, externo_ref: null, nao_lidas_duoke: 0 },
    { email: 'sac@uranyx.com.br', marca_id: 'm-ur', marca: 'uranyx', caixa: 'sac', ligado: true, externo_ref: 'site:uranyx', nao_lidas_duoke: 0 },
  ],
  whatsapp: [
    { id: 'z1', telefone: '11930003440', final: '3440', nome: 'poofy', simbolo: null, marca_logo_url: null, marca_logo_fundo: null, ligado: true, canal_id: 'cn1', externo_ref: 'zap:pn3440', nao_lidas_duoke: 6 },
    { id: 'z2', telefone: '11900002124', final: '2124', nome: null, simbolo: null, marca_logo_url: null, marca_logo_fundo: null, ligado: false, canal_id: null, externo_ref: null, nao_lidas_duoke: 0 },
    { id: 'z3', telefone: '11900000970', final: '0970', nome: '7buyers', simbolo: null, marca_logo_url: 'https://7buyers/logo.png', marca_logo_fundo: '#EE1C25', ligado: false, canal_id: null, externo_ref: null, nao_lidas_duoke: 0 },
    { id: 'z4', telefone: '19988840005', final: '0005', nome: 'locagil', simbolo: null, marca_logo_url: null, marca_logo_fundo: null, ligado: true, canal_id: 'cn2', externo_ref: 'zap:pn0005', nao_lidas_duoke: 0 },
    { id: 'z5', telefone: '11900000779', final: '0779', nome: null, simbolo: null, marca_logo_url: null, marca_logo_fundo: null, ligado: false, canal_id: null, externo_ref: null, nao_lidas_duoke: 0 },
  ],
}
const POR_LOJA = [
  { integration_id: 'i-mq', store_info_id: null, plataforma: 'ml', loja: 'Marquezini', alias: 'na_ponte', emails_30d: 50, grupos: { '*problemas': conta(9), devolucoes: conta(27, 1), envio: conta(6), informativo: conta(6) } },
  // A ficha da mesma conta (sem integração): soma na conta.
  { integration_id: null, store_info_id: 'c-mq', plataforma: 'ml', loja: 'marquezini', alias: 'na_ponte', emails_30d: 1, grupos: { '*problemas': conta(1) } },
  // Conta sem e-mail nas pastas marcadas: sem seta.
  { integration_id: null, store_info_id: 'c-at', plataforma: 'ml', loja: 'atlas', alias: 'na_ponte', emails_30d: 0, grupos: {} },
  // E-mail de loja sem conta: vai para "Sem conta".
  { integration_id: 'i-orfa', store_info_id: null, plataforma: 'shopee', loja: 'Órfã', alias: 'na_ponte', emails_30d: 3, grupos: { envio: conta(3) } },
]
const SITES_EMAIL = [
  { site: 'charlots', externo_ref: 'site:charlots', nome: 'Charlots', pastas: ['*charlots'], status: 'liga', caixas: [{ chave: 'sac', rotulo: 'SAC' }, { chave: 'admin', rotulo: 'Admin' }, { chave: 'laudo', rotulo: 'Laudo' }], grupos: { sac: { emails: 2, abertas: 0, aguardando: 0, total: 0, nao_lidas: 1 } } },
  { site: '7buyers', externo_ref: 'site:7buyers', nome: '7buyers', pastas: ['*7buyers'], so_email: true, status: 'liga', caixas: [{ chave: 'sac', rotulo: 'SAC' }, { chave: 'admin', rotulo: 'Admin' }], grupos: {} },
]
const filtros = (o = {}) => ({ plataforma: '', integration_id: '', canal: '', filtro: 'todas', q: '', externo_ref: '', rede_social_id: '', plataforma_topo: '', ...o })
const base = (o = {}) => ({
  resumo: RESUMO, layout: C.layoutPadrao(), blocos: ['contas', 'redes', 'sites', 'whatsapp'], emails: POR_LOJA,
  gruposEmail: PASTAS, sitesEmail: SITES_EMAIL, diasEmail: 30, filtros: filtros(), emailsAbertos: [], gruposAbertos: [], ...o,
})
const ordemDe = (html, marcas) => marcas.map((m) => html.indexOf(m))
const crescente = (xs) => xs.every((x, i) => x >= 0 && (i === 0 || x > xs[i - 1]))

async function principal() {
  // ------------------------------------------------ funções puras
  {
    // O Layout guardado: valor estragado = o padrão; bloco desconhecido não entra; Arquivadas só true.
    assert.deepEqual(C.lerLayout('{x'), C.layoutPadrao())
    assert.deepEqual(C.lerLayout(null), C.layoutPadrao())
    assert.deepEqual(C.lerLayout(JSON.stringify({ ocultos: ['redes', 'nada', 3], filtros: { equipe: ['1', 1] }, arquivadas: 'sim' })), { ocultos: ['redes'], filtros: { equipe: ['1'] }, arquivadas: false })
    // POR PESSOA: o id dela na chave (dois usuários, dois Layouts).
    assert.notEqual(C.chaveDoLayout('u1'), C.chaveDoLayout('u2'))
    assert.match(C.chaveDoLayout('u1'), /u1$/)
    assert.match(C.chaveDaOrdem('u2'), /u2$/)
    // Ordem original: Contas, Redes sociais, Sites, WhatsApp; escondido sai.
    assert.deepEqual(C.BLOCOS_DA_CAIXA.map((b) => b.rotulo), ['Contas', 'Redes sociais', 'Sites', 'WhatsApp'])
    assert.deepEqual(C.blocosVisiveis(['redes', 'contas', 'sites', 'whatsapp'], { ocultos: ['sites'] }), ['redes', 'contas', 'whatsapp'])

    // As caixinhas, A–Z: Plataforma pelo nome; Conta com nome repetido = uma opção; Equipe pelo Nome do cadastro e "—" no fim.
    const nome = (c) => ({ ml: 'Mercado Livre', amazon: 'Amazon', shopee: 'Shopee' }[c] || c)
    assert.deepEqual(C.opcoesDePlataforma(CONTAS, nome).map((o) => o.rotulo), ['Amazon', 'Mercado Livre', 'Shopee'])
    assert.deepEqual(C.opcoesDeConta(CONTAS).map((o) => o.rotulo), ['atlas', 'eron', 'jlas', 'jlas2', 'marquezini', 'VR'])
    assert.deepEqual(C.opcoesDeEquipe(CONTAS).map((o) => o.rotulo), ['Equipe 1', 'Equipe 2', 'Equipe 3', '—'])
    // M-927: o valor é o código (o Layout guardado de cada pessoa continua valendo); o rótulo, o Nome do cadastro.
    const eq = (...pares) => C.opcoesDeEquipe(pares.map(([sales_team, equipe_nome]) => ({ sales_team, equipe_nome }))).map((o) => `${o.valor} ${o.rotulo}`)
    assert.deepEqual(C.opcoesDeEquipe(CONTAS).map((o) => o.valor), ['101', '102', '103', '—'])
    assert.deepEqual(eq([101, 'Londres'], [null, null], [102, 'Israel'], [101, 'Londres']), ['102 Israel', '101 Londres', '— —'], 'A–Z pelo nome, não pelo código')
    assert.deepEqual(eq([110, 'Equipe 10'], [102, 'Equipe 2'], [101, 'Londres']), ['102 Equipe 2', '110 Equipe 10', '101 Londres'], 'o número pelo valor')
    assert.deepEqual(eq([104, null], [null, undefined], [101, 'Israel'], [104, undefined]), ['104 104', '101 Israel', '— —'], 'código sem nome: o próprio código, longe do "—"')
    assert.deepEqual(eq([104, ''], [104, 'Marrocos'], [104, 'Outro']), ['104 Marrocos'], 'um item por código, com o primeiro nome que vier')
    assert.deepEqual(C.opcoesDeRede(RESUMO.redes).map((o) => o.rotulo), ['Facebook', 'Instagram', 'YouTube'])
    // Com o cadastro de redes: as 6 ativas A–Z (a desligada não), mais a do /resumo que não está nele.
    const CADASTRO = [['instagram', 'Instagram'], ['facebook', 'Facebook'], ['twitter', 'X (Twitter)'], ['tiktok', 'TikTok'], ['youtube', 'YouTube'], ['shopee', 'Shopee Vídeo'], ['orkut', 'Orkut', false]]
      .map(([codigo, nome, ativo]) => ({ codigo, nome, ativo: ativo !== false }))
    assert.deepEqual(C.opcoesDeRede(RESUMO.redes, CADASTRO).map((o) => o.rotulo), ['Facebook', 'Instagram', 'Shopee Vídeo', 'TikTok', 'X (Twitter)', 'YouTube'])
    assert.deepEqual(C.opcoesDeRede([{ rede: 'kwai', rede_nome: 'Kwai' }], CADASTRO.slice(0, 1)).map((o) => o.valor), ['instagram', 'kwai'])
    assert.deepEqual(C.opcoesDeSite(RESUMO.sites).map((o) => o.rotulo), ['charlots', 'uranyx'])
    assert.deepEqual(C.opcoesDeZap(RESUMO.whatsapp).map((o) => o.rotulo), ['7buyers', 'locagil', 'poofy', '—'])

    // Arquivadas desligado = só ativas; ligado = SÓ arquivadas. Plataforma/Conta/Equipe só aqui.
    const L = (o = {}) => ({ ...C.layoutPadrao(), ...o })
    assert.deepEqual(CONTAS.filter((c) => C.contaPassa(c, L())).map((c) => c.id), ['c-mq', 'c-at', 'c-am-at', 'c-vr', 'c-sh'])
    assert.deepEqual(CONTAS.filter((c) => C.contaPassa(c, L({ arquivadas: true }))).map((c) => c.id), ['c-jl2', 'c-er'])
    assert.deepEqual(CONTAS.filter((c) => C.contaPassa(c, L({ filtros: { equipe: ['102', '103', '—'] } }))).map((c) => c.id), ['c-mq', 'c-sh'])
    assert.deepEqual(CONTAS.filter((c) => C.contaPassa(c, L({ filtros: { contas: ['amazon', 'shopee'] } }))).map((c) => c.id), ['c-mq', 'c-at'])
    assert.deepEqual(CONTAS.filter((c) => C.contaPassa(c, L({ filtros: { conta: ['atlas'] } }))).map((c) => c.id), ['c-mq', 'c-vr', 'c-sh'])
    assert.equal(C.filtroLigado(L({ filtros: { equipe: ['9'] } }), 'equipe', C.opcoesDeEquipe(CONTAS)), false, 'valor que não existe mais não liga o filtro')
    assert.equal(C.filtroLigado(L({ filtros: { equipe: ['101'] } }), 'equipe', C.opcoesDeEquipe(CONTAS)), true)

    // Para onde vai cada loja: nenhuma some (a do Instagram sem a flag e a da Shopee sem conta vão para "Sem conta").
    const lojas = C.lojasDoResumo(RESUMO)
    assert.equal(lojas.length, RESUMO.lojas.length)
    const sep = C.separarLojas(lojas, RESUMO)
    assert.deepEqual([...sep.porConta.keys()].sort(), ['c-er', 'c-mq'])
    assert.deepEqual([...sep.porRede.keys()], ['r-ig-ch'])
    assert.deepEqual([...sep.porExterno.keys()].sort(), ['site:charlots', 'zap:pn3440'])
    assert.deepEqual(sep.semConta.map((l) => l.conta).sort((a, b) => a.localeCompare(b)), ['locagil', 'Loja sem cadastro'])
    const total = sep.semConta.length + [...sep.porConta.values(), ...sep.porRede.values(), ...sep.porExterno.values()].reduce((s, x) => s + x.length, 0)
    assert.equal(total, lojas.length, 'cada loja vai para um lugar só')

    // Achados da revisão (13/12): a Amazon só de e-mail ("amazon:vr": o servidor não liga a loja externa) vai para a
    // conta VR pelo nome; o site sem linha não engole a loja; a conta com 2 lojas clica na de mais não lidas; o Direct lido acende.
    const amz = { chave: 'ext:amazon:vr', integration_id: '', externo_ref: 'amazon:vr', rede_social_id: '', store_info_id: '', plataforma: 'amazon', conta: 'VR', nao_lidas: 2, aguardando: 0, status: 'ok', motivo: null, apagada: false, parcial: false, direct: 0 }
    const sepAmz = C.separarLojas([amz], RESUMO)
    assert.deepEqual([...sepAmz.porConta.keys()], ['c-vr'], 'a Amazon só de e-mail fica debaixo da conta VR')
    assert.equal(sepAmz.semConta.length, 0)
    const porNome = C.contasPeloNome([{ id: 'a', account_name: 'X Y', plataforma: 'ml', arquivada: true }, { id: 'b', account_name: 'xy', plataforma: 'ml', arquivada: false }])
    assert.equal(porNome('ml', 'X  y'), 'b', 'a ativa ganha da arquivada; sem espaços e sem maiúsculas (a régua do servidor)')
    assert.equal(porNome('shopee', 'xy'), null)
    assert.equal(porNome('ml', ''), null)
    const lojaSite = { ...amz, chave: 'ext:site:x', externo_ref: 'site:x', plataforma: 'site', conta: 'x' }
    const sepSite = C.separarLojas([lojaSite], { ...RESUMO, sites: [] })
    assert.equal(sepSite.semConta.length, 1, 'o site sem linha (marca desmarcada): a conversa vai para Sem conta (não some)')
    const soEmail = C.integracoesSoDeEmail([{ integration_id: 'i-ns', store_info_id: null, plataforma: 'shopee', loja: 'JLAS', grupos: { envio: conta(3) } }, POR_LOJA[0]], CONTAS, new Set(['i-mq']))
    assert.deepEqual([...soEmail.entries()].map(([k, v]) => [k, [...v]]), [['c-sh', ['i-ns']]], 'a integração sem chat com e-mail: a conta pelo nome')
    const velha = { ...amz, chave: 'i-old', integration_id: 'i-old', externo_ref: '', plataforma: 'ml', nao_lidas: 1 }
    const nova = { ...velha, chave: 'i-new', integration_id: 'i-new', nao_lidas: 3 }
    assert.equal(C.alvoDasLojas([velha, nova]).integration_id, 'i-new', 'o clique vai à loja de mais mensagens não lidas')
    assert.equal(C.alvoDasLojas([{ ...velha, nao_lidas: 3, apagada: true }, nova]).integration_id, 'i-new', 'empate: a que está sendo lida')
    assert.equal(C.alvoDasLojas([velha]).integration_id, 'i-old')
    const ig = C.lojasDoResumo({ ...RESUMO, canais: [], lojas: [{ integration_id: null, rede_social_id: 'r-ig-ch', plataforma: 'instagram', conta: 'charlots', aguardando: 0, vencidas: 0, nao_lidas_duoke: 0, status_canal: 'sem_escopo', direct_aguardando: 0, direct_total: 5 }] })
    assert.equal(ig[0].apagada, false, 'Direct lido (nenhum esperando): a linha fica acesa, como na barra de hoje')
    assert.equal(ig[0].parcial, true)

    // Os e-mails da conta: a integração e a ficha somam; a pasta abre pela entrada com mais e-mails.
    const ent = C.entradasDeEmail(POR_LOJA, 'c-mq', new Set(['i-mq']))
    assert.equal(ent.length, 2)
    const soma = C.somaDeEmails(ent, PASTAS)
    assert.equal(soma.grupos['*problemas'].emails, 10)
    assert.equal(soma.grupos.devolucoes.emails, 27)
    assert.equal(C.entradaDaPasta(ent, '*problemas').integration_id, 'i-mq')
    assert.equal(C.temEmailNasPastas(soma, PASTAS), true)
    assert.equal(C.temEmailNasPastas(POR_LOJA[2], PASTAS), false, 'sem e-mail nas pastas marcadas: sem seta')
    assert.equal(C.temEmailNasPastas(soma, []), false, 'nenhuma pasta marcada: nenhuma seta')

    // As caixas do site vão na linha sac@ dele; o site sem marca marcada (aqui, a 7buyers) fica de fora
    // (M-873; os casos dela com a marca marcada estão em atendimento-caixa-sites-m873.cjs).
    const cx = C.caixasDosSites(RESUMO.sites, SITES_EMAIL)
    assert.deepEqual([...cx].map(([i, s]) => [RESUMO.sites[i].email, s.site]), [['sac@charlots.com.br', 'charlots']])

    // O clique filtra como hoje (e nunca corta a coluna); a linha acesa.
    const f = C.filtrosDoAlvo(filtros({ plataforma_topo: 'ml' }), { integration_id: 'i-mq', plataforma: 'ml' })
    assert.equal(f.integration_id, 'i-mq')
    assert.equal(f.plataforma_topo, '')
    assert.equal(C.alvoAceso(f, { integration_id: 'i-mq', plataforma: 'ml' }), true)
    const fr = C.filtrosDoAlvo(filtros(), { rede_social_id: 'r-ig-ch', plataforma: 'instagram' })
    assert.deepEqual([fr.plataforma, fr.rede_social_id, fr.externo_ref], ['instagram', 'r-ig-ch', ''])
    const fz = C.filtrosDoAlvo(filtros(), { externo_ref: 'zap:pn3440', plataforma: 'whatsapp' })
    assert.deepEqual([fz.plataforma, fz.externo_ref], ['whatsapp', 'zap:pn3440'])
    assert.equal(C.alvoAceso(filtros(), null), false)
    assert.equal(C.temCaixaPorOrigem(RESUMO), true)
    assert.equal(C.temCaixaPorOrigem({ ...RESUMO, contas: undefined }), false, 'o /resumo antigo: a barra de hoje')
    assert.equal(C.temCaixaPorOrigem({ ...RESUMO, contas: [], redes: [], sites: [], whatsapp: [] }), false, 'a leitura das origens falhou no servidor (contas vazia): a barra de hoje')
    assert.equal(C.temCaixaPorOrigem(null), false)
  }

  // ------------------------------------------------ a coluna renderizada
  {
    let html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base())
    // Os blocos na ordem do Layout, com os títulos.
    assert.ok(crescente(ordemDe(html, ['data-bloco="contas"', 'data-bloco="redes"', 'data-bloco="sites"', 'data-bloco="whatsapp"'])))
    // Plataformas A–Z pelo nome (Amazon, Mercado Livre, Shopee), contas A–Z, sem o título da plataforma (M-879).
    assert.ok(crescente(ordemDe(html, ['conta:c-am-at', 'conta:c-vr', 'conta:c-at', 'conta:c-mq', 'conta:c-sh'].map((c) => `data-linha="${c}"`).concat('data-grupo="sem_conta"'))))
    assert.deepEqual([...html.matchAll(/data-grupo="([^"]*)"/g)].map((m) => m[1]), ['sem_conta'], 'título só o do "Sem conta"')
    // Arquivadas desligado: jlas2 e eron (arquivadas) não aparecem; nada de ML Eroon fora da conta.
    assert.doesNotMatch(html, />jlas2</)
    assert.doesNotMatch(html, />eron</)
    assert.doesNotMatch(html, /Eroon/)
    // A conta com conversa mostra o número; sem conversa, sem número.
    const linhaMq = html.slice(html.indexOf('data-linha="conta:c-mq"'))
    assert.match(linhaMq.slice(0, linhaMq.indexOf('data-linha=', 10)), /data-numero[^>]*>3</)
    const linhaVr = html.slice(html.indexOf('data-linha="conta:c-vr"'))
    assert.doesNotMatch(linhaVr.slice(0, linhaVr.indexOf('data-linha=', 10)), /data-numero/)
    // A seta só na conta com e-mail nas pastas marcadas.
    assert.match(html, /data-ampliar-emails="conta:c-mq"/)
    assert.doesNotMatch(html, /data-ampliar-emails="conta:c-at"/)
    // "Sem conta": a loja sem conta e o e-mail de loja sem conta; nenhuma conversa some.
    const sem = html.slice(html.indexOf('data-grupo="sem_conta"'), html.indexOf('data-bloco="redes"'))
    assert.match(sem, /Loja sem cadastro/)
    assert.match(sem, /locagil/, 'o Instagram da marca sem a flag não some: vai para Sem conta')
    assert.match(sem, /Órfã/)
    // A integração sem chat com e-mail vai para a conta dela (pelo nome), não para "Sem conta".
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ emailsAbertos: ['conta:c-sh'], emails: [...POR_LOJA, { integration_id: 'i-ns', store_info_id: null, plataforma: 'shopee', loja: 'JLAS', alias: 'na_ponte', emails_30d: 3, grupos: { envio: conta(3) } }] }))
    // A setinha DENTRO do botão da linha (antes do 1º </button>), no lugar da seta das outras (M-895).
    const linhaSh = html.slice(html.indexOf('data-linha="conta:c-sh"'))
    assert.match(linhaSh.slice(0, linhaSh.indexOf('</button>')), /<span class="absolute right-0\.5 [^"]*" aria-hidden="true"><i data-icone="ChevronRight"/, 'a conta jlas da Shopee (sem chat) abre os e-mails da integração dela')
    const pastasSh = html.slice(html.indexOf('data-emails-loja="conta:c-sh"'))
    assert.ok(html.includes('data-emails-loja="conta:c-sh"'))
    assert.deepEqual([...pastasSh.matchAll(/data-email-numero[^>]*>([^<]*)</g)].map((m) => m[1]).slice(0, 4), ['0', '0', '3', '0'])
    assert.doesNotMatch(html, /email:i:i-ns/, 'e não aparece de novo em "Sem conta"')

    // As pastas MARCADAS debaixo da conta (aberta): o nome exato, na ordem da API, 0 quando não tem.
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ emailsAbertos: ['conta:c-mq'] }))
    const pastas = html.slice(html.indexOf('data-emails-loja="conta:c-mq"'))
    const nomes = [...pastas.matchAll(/data-email-pasta[^>]*>([^<]*)</g)].map((m) => m[1]).slice(0, 4)
    assert.deepEqual(nomes, ['*problemas', 'devoluçoes', 'envio', 'informativo'])
    const numeros = [...pastas.matchAll(/data-email-numero[^>]*>([^<]*)</g)].map((m) => m[1]).slice(0, 4)
    assert.deepEqual(numeros, ['10', '27', '6', '6'])
    assert.doesNotMatch(pastas.slice(0, 3000), /netshoes|Problemas|Envios|Devolução/)
    // Nenhuma pasta marcada: nenhuma seta (não volta aos 4 grupos).
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ gruposEmail: [] }))
    assert.doesNotMatch(html, /data-ampliar-emails="conta:/)

    // REDES: marca A–Z, cinza sem canal; sem a marca sem flag (locagil só no Sem conta).
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base())
    const redes = html.slice(html.indexOf('data-bloco="redes"'), html.indexOf('data-bloco="sites"'))
    assert.ok(crescente(ordemDe(redes, ['data-linha="rede:m-7b:instagram"', 'data-linha="rede:m-ch:instagram"', 'data-linha="rede:m-ur:facebook"'])))
    assert.match(redes.slice(redes.indexOf('rede:m-ch:youtube')), /^[^]*?data-cinza/)
    assert.doesNotMatch(redes, /locagil/)
    assert.match(redes, /src="\/api\/publico\/rede\/ig\/simbolo\?v=1"/, 'o símbolo do cadastro de redes')
    // SITES (M-873): uma linha por marca marcada, A–Z; abertas, os e-mails dela embaixo. A 7buyers, sem a
    // marca marcada, não aparece. A sac@ da charlots com a seta das caixas do site.
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ emailsAbertos: ['site-marca:m-ch', 'site-marca:m-ur'] }))
    const sites = html.slice(html.indexOf('data-bloco="sites"'), html.indexOf('data-bloco="whatsapp"'))
    assert.ok(crescente(ordemDe(sites, ['>charlots<', '>sac@charlots.com.br<', '>sac@poofy.com.br<', '>uranyx<', '>admin@uranyx.com.br<', '>sac@uranyx.com.br<'])))
    assert.doesNotMatch(sites, /7buyers/)
    assert.match(sites, /data-ampliar-emails="site:sac@charlots.com.br"/)
    assert.match(sites, /data-linha="site:sac@poofy.com.br"[^>]*>[^]*?data-cinza/)
    assert.doesNotMatch(sites, /assessoriaempresa/)
    // WHATSAPP: A–Z pelo nome; sem nome "—" no fim (a dica com o final); sem Meta cinza; logo da marca com o fundo.
    const zap = html.slice(html.indexOf('data-bloco="whatsapp"'))
    assert.ok(crescente(ordemDe(zap, ['data-linha="zap:11900000970"', 'data-linha="zap:19988840005"', 'data-linha="zap:11930003440"', 'data-linha="zap:11900002124"'])))
    assert.ok(zap.indexOf('zap:11900000779') > zap.indexOf('zap:11930003440'))
    assert.match(zap, /final 2124/)
    assert.match(zap.slice(zap.indexOf('zap:11900000970')), /^[^]*?data-cinza/)
    assert.match(zap, /background:#EE1C25/i)
    assert.match(zap.slice(zap.indexOf('zap:19988840005'), zap.indexOf('zap:11930003440')), /data-icone="whatsapp"/, 'locagil sem logo: o desenho do WhatsApp')

    // O Layout: Redes arrastada ao topo; Sites escondido; Filtrar Redes só Instagram.
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ blocos: ['redes', 'contas', 'whatsapp'], layout: { ...C.layoutPadrao(), filtros: { redes: ['facebook', 'youtube'] } } }))
    assert.ok(html.indexOf('data-bloco="redes"') < html.indexOf('data-bloco="contas"'))
    assert.doesNotMatch(html, /data-bloco="sites"/)
    const soIg = html.slice(html.indexOf('data-bloco="redes"'), html.indexOf('data-bloco="contas"'))
    assert.doesNotMatch(soIg, /facebook|youtube/)
    // Arquivadas ligado: SÓ arquivadas (eron com a ML Eroon dentro); Redes, Sites, WhatsApp e Sem conta ficam.
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ layout: { ...C.layoutPadrao(), arquivadas: true } }))
    assert.match(html, />jlas2</)
    assert.match(html, />eron</)
    assert.doesNotMatch(html, />marquezini</)
    for (const b of ['redes', 'sites', 'whatsapp']) assert.match(html, new RegExp(`data-bloco="${b}"`))
    assert.match(html, /Loja sem cadastro/)
    // Equipe 1: só as contas dela; o WhatsApp fica.
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ layout: { ...C.layoutPadrao(), filtros: { equipe: ['102', '103', '—'] } } }))
    assert.match(html, />marquezini</)
    assert.doesNotMatch(html, /data-linha="conta:c-at"/)
    assert.match(html, /data-bloco="whatsapp"/)

    // OS VERMELHOS NUMA COLUNA SÓ (M-895): toda linha guarda o lugar da setinha e o vermelho fica numa vaga fixa.
    const abertos = ['site-marca:m-ch', 'site-marca:m-ur']
    html = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ emailsAbertos: abertos }))
    // A classe do botão da linha (e do "Todas").
    const classes = (h, marca) => {
      const ini = marca === 'todas' ? h.lastIndexOf('<button', h.indexOf('data-lojas-todas')) : h.indexOf('<button', h.indexOf(`data-linha="${marca}"`))
      return h.slice(ini, h.indexOf('>', ini)).match(/class="([^"]*)"/)[1].split(' ')
    }
    const UMA_DE_CADA = ['todas', 'conta:c-vr', 'conta:c-mq', 'rede:m-7b:instagram', 'site-marca:m-ch', 'site:sac@poofy.com.br', 'zap:19988840005', 'sem:i-sem']
    for (const m of UMA_DE_CADA) assert.ok(classes(html, m).includes('pr-7'), `${m}: o lugar da setinha`)
    // O vermelho (a pílula de hoje) dentro da vaga: a tag de antes dela é a vaga.
    const vagaDe = (h, linha, attr) => {
      const l = h.slice(h.indexOf(`data-linha="${linha}"`))
      const ate = l.slice(0, l.indexOf(attr))
      return [...ate.matchAll(/<span class="([^"]*)"/g)].at(-2)[1].split(' ')
    }
    for (const [linha, attr] of [['conta:c-mq', 'data-numero'], ['site:sac@charlots.com.br', 'data-numero'], ['site:sac@charlots.com.br', 'data-site-nao-lidas']]) {
      const vaga = vagaDe(html, linha, attr)
      for (const c of ['w-7', 'justify-center', 'shrink-0']) assert.ok(vaga.includes(c), `${linha} ${attr}: vaga com ${c}`)
    }
    const todas = html.slice(html.indexOf('data-lojas-todas'), html.indexOf('</button>', html.indexOf('data-lojas-todas')))
    assert.match(todas, /<span class="[^"]*\bjustify-center\b[^"]*\bw-7\b[^"]*"><span class="[^"]*bg-red-500/)
    // Com os dois (sac@charlots: 1 e-mail + 2 do chat), a bolinha do site vem antes do número.
    const sacCh = html.slice(html.indexOf('data-linha="site:sac@charlots.com.br"'))
    assert.ok(sacCh.indexOf('data-site-nao-lidas') < sacCh.indexOf('data-numero'))
    assert.match(sacCh, /^[^]*?data-site-nao-lidas[^>]*>1<[^]*?data-numero[^>]*>2</)
    // O aviso vem antes da bolinha e do número; sem vermelho, ele fica na vaga do número.
    const comAviso = (status) => renderizar('../components/AtendimentoCaixaOrigens.vue', base({ emailsAbertos: abertos, resumo: { ...RESUMO, lojas: RESUMO.lojas.map((l) => (['i-mq', 'i-sem'].includes(l.integration_id) || l.externo_ref === 'site:charlots' ? { ...l, status_canal: status, nao_lidas_duoke: l.integration_id === 'i-sem' ? 0 : l.nao_lidas_duoke } : l)) } }))
    const ate = (h, linha) => { const l = h.slice(h.indexOf(`data-linha="${linha}"`)); return l.slice(0, l.indexOf('</button>')) }
    const aviso = (trecho) => /<span class="([^"]*)"><i [^>]*data-icone="(?:Lock|Unplug|TriangleAlert)"/.exec(trecho)
    const parada = await comAviso('parado')
    for (const [linha, naVaga] of [['conta:c-mq', true], ['sem:i-sem', true], ['site:sac@charlots.com.br', false]]) {
      const trecho = ate(parada, linha)
      const a = aviso(trecho)
      assert.ok(a, `${linha}: leitura parada, com o ícone`)
      assert.equal(a[1].split(' ').includes('w-7'), naVaga, `${linha}: o aviso ${naVaga ? 'na vaga do número' : 'ao lado da bolinha do site'}`)
      assert.doesNotMatch(trecho, /data-numero/, 'parada: sem número, como antes')
      if (!naVaga) assert.ok(a.index < trecho.indexOf('data-site-nao-lidas'), 'o aviso antes da bolinha do site')
    }
    // Um canal da conta sem ler (o triângulo): com número, ao lado dele; sem número, na vaga dele.
    for (const n of [3, 0]) {
      const h = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ resumo: { ...RESUMO, canais: ['ok', 'erro'].map((status) => ({ integration_id: 'i-mq', plataforma: 'ml', conta: 'Marquezini', status })), lojas: RESUMO.lojas.map((l) => (l.integration_id === 'i-mq' ? { ...l, nao_lidas_duoke: n } : l)) } }))
      const trecho = ate(h, 'conta:c-mq')
      const a = aviso(trecho)
      assert.ok(a, 'o triângulo')
      assert.equal(a[1].split(' ').includes('w-7'), n === 0)
      if (n) assert.ok(a.index < trecho.indexOf('data-numero'))
    }
    // Recolhida: nada de lugar guardado nem de vaga, como antes.
    const recolhida = await renderizar('../components/AtendimentoCaixaOrigens.vue', base({ recolhida: true }))
    assert.doesNotMatch(recolhida, /\bpr-7\b|\bw-7\b/)
    assert.match(recolhida, /data-numero[^>]*>3</)
  }

  // ------------------------------------------------ o cabeçalho
  {
    const ordem = { lista: Vue.computed(() => C.BLOCOS_DA_CAIXA), original: () => {}, pegar: () => {}, classe: () => ({}), estilo: () => undefined, dica: 'Arraste' }
    const LAYOUT = { props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], render() { return Vue.h('div', { 'data-layout-stub': this.colunas.map((c) => c.rotulo).join('|'), 'data-filtrar': Object.keys(this.opcoes).filter((k) => this.opcoes[k].length).join('|') }) } }
    const BOTAO = { props: ['rotulo', 'opcoes', 'desmarcados', 'acao'], render() { return Vue.h('button', { 'data-botao': this.acao, 'data-opcoes': this.opcoes.map((o) => o.rotulo).join('|') }, this.rotulo) } }
    let html = await renderizar('../components/AtendimentoCaixaFiltros.vue', { resumo: RESUMO, ordem, layout: C.layoutPadrao() }, { LayoutColunasMenu: LAYOUT, AtendimentoCaixaFiltroBotao: BOTAO })
    // Plataforma | Conta | Equipe | Layout | Arquivadas, nessa ordem.
    assert.ok(crescente(ordemDe(html, ['data-botao="caixa-plataforma"', 'data-botao="caixa-conta"', 'data-botao="caixa-equipe"', 'data-layout-stub', 'data-acao="caixa-arquivadas"'])))
    assert.match(html, /data-layout-stub="Contas\|Redes sociais\|Sites\|WhatsApp"/)
    assert.match(html, /data-filtrar="contas\|redes\|sites\|whatsapp"/)
    // O número das arquivadas = a soma do vermelho delas (o /resumo manda); zero, sem número.
    assert.match(html, /data-arquivadas-nao-lidas[^>]*>4</)
    html = await renderizar('../components/AtendimentoCaixaFiltros.vue', { resumo: { ...RESUMO, nao_lidas_arquivadas: 0 }, ordem, layout: C.layoutPadrao() }, { LayoutColunasMenu: LAYOUT, AtendimentoCaixaFiltroBotao: BOTAO })
    assert.doesNotMatch(html, /data-arquivadas-nao-lidas/)
    // A Conta: as do estado do botão (ativas: sem jlas2/eron).
    assert.match(html, /data-botao="caixa-conta" data-opcoes="atlas\|jlas\|marquezini\|VR"/)
    html = await renderizar('../components/AtendimentoCaixaFiltros.vue', { resumo: RESUMO, ordem, layout: { ...C.layoutPadrao(), arquivadas: true } }, { LayoutColunasMenu: LAYOUT, AtendimentoCaixaFiltroBotao: BOTAO })
    assert.match(html, /aria-pressed="true"[^>]*data-acao="caixa-arquivadas"/)
    assert.match(html, /data-botao="caixa-conta" data-opcoes="eron\|jlas2"/)
    // O botão de caixinhas de verdade: A–Z, Marcar todas · Limpar, o desmarcado sem tique.
    html = await renderizar('../components/AtendimentoCaixaFiltroBotao.vue', { rotulo: 'Equipe', acao: 'caixa-equipe', opcoes: C.opcoesDeEquipe(CONTAS), desmarcados: ['103'] })
    assert.match(html, /Marcar todas/)
    assert.match(html, /Limpar/)
    assert.match(html, /data-opcao="103"[^>]*>\s*<input type="checkbox"(?![^>]*checked)/)
    assert.match(html, /data-opcao="101"[^>]*>\s*<input type="checkbox"[^>]*checked/)
    assert.match(html, /border-primary bg-primary/, 'com filtro ligado o botão fica na cor do tema')
  }

  // ------------------------------------------------ a caixinha de "Suas pastas" (M-859)
  {
    const pastas = [
      { id: null, nome: 'Todas', caminho: null, tipo: 'todas', quantidade: 9, total: 9 },
      { id: 's1', nome: 'Entrada', caminho: null, tipo: 'sistema', quantidade: 3, total: 3 },
      { id: 'pA', nome: '*problemas', caminho: '*problemas', tipo: 'pessoal', quantidade: 5665, total: 5665, pasta_id: 'f1', na_caixa: true },
      { id: 'pB', nome: 'contabilidade', caminho: 'contabilidade', tipo: 'pessoal', quantidade: 344, total: 344, pasta_id: 'f9', na_caixa: false },
      { id: 'pC', nome: 'sem ponte', caminho: 'sem ponte', tipo: 'pessoal', quantidade: 1, total: 1, pasta_id: null, na_caixa: false },
    ]
    assert.equal(P.temCaixinhaNaCaixa(pastas[2], true), true)
    assert.equal(P.temCaixinhaNaCaixa(pastas[1], true), false, 'a do sistema nunca')
    assert.equal(P.temCaixinhaNaCaixa(pastas[4], true), false, 'sem a linha da ponte, sem caixinha')
    assert.equal(P.temCaixinhaNaCaixa(pastas[2], false), false, 'quem não é administrador não marca')
    const props = { modo: 'coluna', pastas, lojas: [], pasta: null, loja: null }
    let html = await renderizar('../components/AtendimentoMailPastasDaCaixa.vue', { ...props, podeMarcar: true })
    assert.match(html, /Suas pastas<\/p><p[^>]*data-dica-na-caixa>Marcada = aparece debaixo da conta na Caixa</)
    assert.match(html, /<input type="checkbox"[^>]*checked[^>]*data-na-caixa="f1"/)
    assert.match(html, /<input type="checkbox"(?![^>]*checked)[^>]*data-na-caixa="f9"/)
    assert.doesNotMatch(html, /data-na-caixa="s1"|data-na-caixa=""/)
    // A caixinha vem ANTES do desenho da pasta (fora do botão: o clique não abre a pasta).
    const li = html.slice(html.indexOf('data-na-caixa="f1"'))
    assert.ok(li.indexOf('data-na-caixa') < li.indexOf('data-pasta="pA"'))
    // A recusa aparece; gravando, a caixinha fica desligada.
    html = await renderizar('../components/AtendimentoMailPastasDaCaixa.vue', { ...props, podeMarcar: true, marcando: ['f9'], erroNaCaixa: 'Só administrador que mexe no Atendimento marca as pastas que aparecem na Caixa.' })
    assert.match(html, /data-erro-na-caixa>Só administrador/)
    assert.match(html, /disabled[^>]*data-na-caixa="f9"/)
    // Quem não é administrador: sem caixinha e sem dica.
    html = await renderizar('../components/AtendimentoMailPastasDaCaixa.vue', { ...props, podeMarcar: false })
    assert.doesNotMatch(html, /data-na-caixa|data-dica-na-caixa/)
  }

  // ------------------------------------------------ a página: a Caixa por origem só com o /resumo novo
  {
    const pagina = fs.readFileSync(path.resolve(__dirname, '../pages/atendimento.vue'), 'utf8')
    assert.match(pagina, /caixaPorOrigem = computed\(\(\) => aba\.value === 'caixa' && temCaixaPorOrigem\(resumo\.value\)\)/)
    assert.match(pagina, /useCaixaOrigens\(auth\.user\?\.id\)/, 'o Layout é de cada pessoa')
    assert.match(pagina, /<AtendimentoCaixaOrigens\s+v-if="caixaPorOrigem"/)
    assert.match(pagina, /<\/?AtendimentoCaixaOrigens[\s\S]*?@abrir-email="abrirEmailDaBarra"\s+\/>\s+<!-- os e-mails de cada loja \(27\/10\/2026\): só na Caixa -->\s+<AtendimentoLojas\s[^>]*?@abrir-email="abrirEmailDaBarra"\s+v-else\s*\/>/, 'a barra de hoje só sem o /resumo novo')
    assert.match(pagina, /<AtendimentoFiltroPlataforma v-if="naCaixa" [^>]*:class="caixaPorOrigem \? 'lg:hidden' : ''" \/>/, 'sai o PLATAFORMA [Todas] onde a coluna aparece')
    // M-893: o Atualizar logo depois do Arquivadas (e do menu PLATAFORMA do celular), fora do que só aparece no computador.
    const tpl = parse(pagina, { filename: 'atendimento.vue' }).descriptor.template.content
    const soNoComputador = tpl.slice(tpl.indexOf('<div v-if="caixaPorOrigem" class="hidden lg:block">'))
    assert.ok(crescente(ordemDe(tpl, ['<AtendimentoCaixaFiltros', '<AtendimentoFiltroPlataforma', 'data-acao="caixa-atualizar"'])))
    assert.doesNotMatch(soNoComputador.slice(0, soNoComputador.indexOf('</div>')), /caixa-atualizar/)
    assert.match(tpl, /'lg:hidden' : ''" \/>\s*<!--[^>]*-->\s*<button type="button" class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="caixa-atualizar"/, 'nada entre os dois')
    const filtrosFonte = fs.readFileSync(path.resolve(__dirname, '../components/AtendimentoCaixaFiltros.vue'), 'utf8')
    assert.match(filtrosFonte, /api<unknown>\('\/api\/redes-sociais-cadastro'\)/, 'o Filtrar das Redes lê o cadastro de redes')
    assert.match(filtrosFonte, /if \(pediuCadastro \|\| !\(r\.value\?\.redes \|\| \[\]\)\.length\) return/, 'só quem tem o bloco (administrador) pergunta, uma vez')
    const mail = fs.readFileSync(path.resolve(__dirname, '../components/AtendimentoMail.vue'), 'utf8')
    assert.match(mail, /api<\{ na_caixa\?: boolean \}>\(`\/api\/atendimento\/email\/pastas\/\$\{id\}`, \{ method: 'PATCH', body: \{ na_caixa: valor \} \}\)/)
    assert.match(mail, /trocarNaCaixa\(id, antes\)/, 'recusada, a caixinha volta')
    // A caixinha segue a régua do servidor (o PATCH exige administrador E quem mexe no Atendimento).
    assert.match(mail, /:pode-marcar="canAdminister"/)
    assert.match(mail, /if \(!id \|\| !canAdminister\.value \|\|/)
  }
  console.log('atendimento-caixa-origens: ok')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
