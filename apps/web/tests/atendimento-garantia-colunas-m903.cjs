// node tests/atendimento-garantia-colunas-m903.cjs — M-903 (Prévia 162, 15/12/2026): a aba Garantia
// do Atendimento em 3 colunas, como a Caixa (`components/AtendimentoAbaGarantia.vue`). O que a casca
// tem de garantir:
//  - `nomeCurto` ("Ivan S."), a altura pela regra da Caixa e a chave própria do resumo escondido;
//  - o contrato com o meio (M-904), o resumo (M-905) e a resposta (M-907): as props e os emits;
//  - sem caso, "Escolha uma garantia"; com caso, a área do meio e o resumo; no celular, lista OU meio;
//    abaixo de 1400 px o resumo é gaveta; acima, coluna recolhível lembrada no navegador;
//  - finalizar tira o caso da lista e o deixa aberto; trocar de aba ou Atualizar solta o que não vier
//    mais; a busca e o centro não fecham o caso;
//  - resposta atrasada, troca rápida de aba e mudança com a leitura a caminho; erro, 403 e vazio;
//  - ↑↓ como na Caixa; o Excel é a lista à vista, com o Protocolo e todas as colunas.
// Nomes, protocolos e notas daqui são inventados. O resto da aba: atendimento-garantia-m737.cjs.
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
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
function sfc(rel) {
  const filename = path.resolve(__dirname, '..', rel)
  const { descriptor, errors } = parse(ler(rel), { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, filename }
}
const guardado = new Map()
globalThis.localStorage = {
  getItem: (k) => (guardado.has(k) ? guardado.get(k) : null),
  setItem: (k, v) => guardado.set(k, String(v)),
  removeItem: (k) => guardado.delete(k),
}
const larga = Vue.ref(true)
const tiques = []
const LEITURA = { ficha: {}, emails: {}, laudo: {}, reler: async () => {} }
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/composables/useGarantiaCaso') return { useGarantiaCaso: (caso, tique) => { tiques.push({ caso, tique }); return LEITURA } }
  if (nome === '@vueuse/core') return { useMediaQuery: (q) => { assert.equal(q, '(min-width: 1400px)'); return larga }, useResizeObserver: () => {}, useWindowSize: () => ({ width: Vue.ref(1440), height: Vue.ref(900) }) }
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    const fonte = rel.endsWith('.vue') ? sfc(rel).descriptor.script.content : ler(`${rel}.ts`)
    new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}
const tela = sfc('components/AtendimentoAbaGarantia.vue')
const G = requerer('~/components/AtendimentoAbaGarantia.vue')

// ------------------------------------------------ as funções puras
{
  assert.equal(G.nomeCurto('Ivan Souza'), 'Ivan S.')
  assert.equal(G.nomeCurto('  Marina de   albuquerque '), 'Marina A.')
  assert.equal(G.nomeCurto('Cleide'), 'Cleide')
  assert.equal(G.nomeCurto('Ana élida'), 'Ana É.')
  assert.equal(G.nomeCurto('Marina de Albuquerque (marina_a)'), 'Marina A.', 'o apelido da plataforma não entra')
  assert.equal(G.nomeCurto('Cleide (cleide9)'), 'Cleide')
  assert.equal(G.nomeCurto('(cleide9)'), '(cleide9)', 'só o apelido: ele mesmo')
  for (const v of ['', '   ', null, undefined]) assert.equal(G.nomeCurto(v), '—')
  assert.deepEqual(G.ABAS.map((a) => [a.valor, a.rotulo]), [['abertas', 'Abertas'], ['fechadas', 'Fechadas'], ['todas', 'Todas']])
  assert.deepEqual(G.ABAS.map((a) => [G.daSituacao({ finalizado: false }, a.valor), G.daSituacao({ finalizado: true }, a.valor)]), [[true, false], [false, true], [true, true]])
  // A altura: até o fim da janela; sem 600 px de folga, a janela inteira abaixo da barra; nunca menos de 420.
  assert.equal(G.alturaDasColunas(1080, 256.5, 24), '799px')
  assert.equal(G.alturaDasColunas(900, 276, 24), '600px')
  assert.equal(G.alturaDasColunas(768, 256, 24), '680px')
  assert.equal(G.alturaDasColunas(480, 256, 24), '420px')
  assert.equal(G.alturaDasColunas(900, 0, 24), 'calc(100dvh - 15rem)', 'antes da primeira medida')
  // A mesma conta da Caixa, com os mesmos números.
  const pagina = ler('pages/atendimento.vue')
  assert.match(pagina, /const TOPO_FIXO = 56 \+ 8\n/)
  assert.match(pagina, /const ALTURA_CONFORTO = 600\nconst ALTURA_MIN = 420\n/)
  assert.equal(G.TOPO_FIXO, 64)
  // O resumo escondido tem a chave dele.
  const daCaixa = /const RECOLHIDO_KEY = '([^']+)'/.exec(ler('components/AtendimentoConversa.vue'))[1]
  assert.notEqual(G.RESUMO_KEY, daCaixa)
}

// ------------------------------------------------ o contrato com o meio, o resumo e a resposta
const kebab = (s) => s.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)
const temProp = (fonte, p) => new RegExp(`\\n  ${p}\\??: `).test(fonte)
const temEmit = (fonte, e) => fonte.includes(`(e: '${e}'`)
const contrato = {
  AtendimentoGarantiaCaso: { props: ['caso', 'leitura', 'podeMexer', 'hoje', 'resumoAberto', 'canResponder', 'flags', 'ocupado', 'erro'], emits: ['voltar', 'abrir-resumo', 'finalizar', 'abrir-anexo', 'vinculado'] },
  AtendimentoGarantiaResumo: { props: ['caso', 'leitura', 'podeMexer', 'hoje'], emits: ['fechar', 'custo-salvo', 'abrir-anexo'] },
}
for (const [nome, c] of Object.entries(contrato)) {
  const fonte = ler(`components/${nome}.vue`)
  const uso = trecho(tela.descriptor.template.content, new RegExp(`<${nome}\\n[\\s\\S]*?/>`))
  for (const p of c.props) {
    assert.ok(temProp(fonte, p), `${nome} tem a prop ${p}`)
    assert.ok(uso.includes(` :${kebab(p)}="`), `a aba passa ${p} a ${nome}`)
  }
  for (const e of c.emits) {
    assert.ok(temEmit(fonte, e), `${nome} emite ${e}`)
    assert.ok(uso.includes(` @${e}="`), `a aba ouve ${e} de ${nome}`)
  }
}
{
  const fonte = ler('components/AtendimentoGarantiaResposta.vue')
  for (const p of ['conversaId', 'versao', 'flags', 'canResponder', 'garantiaId']) assert.ok(temProp(fonte, p), p)
  assert.ok(temEmit(fonte, 'enviado'))
  assert.match(ler('components/AtendimentoGarantiaCaso.vue'), /<AtendimentoGarantiaResposta\s/, 'o meio monta a resposta')
  // No celular o meio tem o voltar; com o resumo escondido, o botão dele.
  assert.match(ler('components/AtendimentoGarantiaCaso.vue'), /lg:hidden" title="voltar para a lista"[^>]*@click="emit\('voltar'\)"/)
  assert.match(ler('components/AtendimentoGarantiaCaso.vue'), /<Button v-if="!resumoAberto"[^>]*variant="outline" class="h-7[^>]*@click="emit\('abrir-resumo'\)">Resumo<\/Button>/)
}

// ------------------------------------------------ a tela de verdade (setup + SSR, API falsa)
const script = compileScript(tela.descriptor, { id: 'garantia', inlineTemplate: false })
const tpl = compileTemplate({ source: tela.descriptor.template.content, filename: tela.filename, id: 'garantia', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [], 'o template compila')

const FLAGS = { transcricao_disponivel: true }
function montar({ respostas, pode = true, canResponder = true }) {
  const chamadas = []
  const montados = []
  const avisos = []
  const baixados = []
  const links = []
  const filhos = {}
  const responder = async (url, op = {}) => {
    const chave = `${op.method || 'GET'} ${url}`
    chamadas.push(chave)
    let valor = respostas[chave]
    if (valor === undefined) throw new Error(`rota inesperada: ${chave}`)
    if (Array.isArray(valor)) valor = valor.length > 1 ? valor.shift() : valor[0]
    if (typeof valor === 'function') valor = await valor()
    if (valor instanceof Error) throw valor
    return structuredClone(valor)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    setInterval: () => 0, clearInterval: () => {},
    useApi: () => ({ api: responder }),
    useCan: () => Vue.computed(() => pode),
    useToasts: () => ({ error: (...a) => avisos.push(a) }),
    useAuthStore: () => ({ user: { id: 'pessoa-1' } }),
    window: { confirm: () => true, open: () => null },
    URL: { createObjectURL: (b) => { baixados.push(b); return 'blob:x' }, revokeObjectURL: () => {} },
    document: { createElement: () => { const a = { click() {} }; links.push(a); return a } },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const props = { canResponder, flags: FLAGS }
  const bruto = comp.setup(props, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    for (const k of Object.keys(filhos)) delete filhos[k]
    const a = Vue.createSSRApp({ render: () => Vue.h(filho, props) })
    a.config.warnHandler = () => {}
    // Os filhos: guardam o que receberam (props e ouvintes).
    for (const n of ['AtendimentoGarantiaCaso', 'AtendimentoGarantiaResumo', 'EmptyState']) {
      a.component(n, { inheritAttrs: false, setup: (_p, { attrs }) => { filhos[n] = { ...attrs }; return () => Vue.h('div', { 'data-filho': n }, attrs.title) } })
    }
    return semComentarios(await renderToString(a))
  }
  return { estado, chamadas, avisos, baixados, links, filhos, html, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

const BASE = {
  recebido_em: '2026-12-10T09:07:00Z', cpf: null, email: 'cliente@example.com', telefone: null, cep: null, endereco: null,
  data_defeito_texto: null, defeito: 'Não liga', queda: null, conexao: null, fotos: [], video: null, custo: null, confirmado: true,
  finalizado: false, encerrado_em: null, nf_cliente: null, produto_cliente: null, reconhecida: true, nota_fiscal: '1234',
  produto_descricao: 'Produto Inventado', produto_modelo: 'XX1', centro_custo: 'Celular', data_defeito: '2026-12-05', garantia_id: 1, conversa_id: 'c-1',
}
const UM = { ...BASE, id: 10, protocolo: 'US-26-0901', nome: 'Ivan Souza' }
const DOIS = { ...BASE, id: 11, protocolo: 'US-26-0902', nome: 'Marina Prado', centro_custo: 'Eletro', garantia_id: 2 }
const SOLTO = { ...BASE, id: 12, protocolo: 'US-26-0903', nome: 'Bento Lins', reconhecida: false, nota_fiscal: null, produto_descricao: null, produto_modelo: null, centro_custo: null, produto_cliente: 'Aparelho escrito', garantia_id: null }
const FECHADO = { ...BASE, id: 13, protocolo: 'US-26-0904', nome: 'Rosa Teles', finalizado: true, encerrado_em: '2026-12-08T15:00:00Z' }
const lista = (...itens) => ({ itens, total: itens.length, prazo_dias: 30 })
const rota = (s) => `GET /api/garantias/sac/formularios?situacao=${s}`
const ABERTAS = rota('abertas')
const aVista = (html) => [...html.matchAll(/data-formulario="([^"]+)"/g)].map((m) => m[1])
const pendente = () => { let soltar; const p = new Promise((r) => { soltar = r }); return { p, soltar } }
const erroHttp = (status, detail) => Object.assign(new Error(`HTTP ${status}`), { statusCode: status, data: { detail } })
// O 500 do FastAPI vem em texto puro, sem `detail`.
const CAIU = Object.assign(new Error('HTTP 500'), { statusCode: 500, data: 'Internal Server Error' })
const classe = (html, dado) => /class="([^"]*)"/.exec(trecho(html, new RegExp(`<(?:aside|section|div)[^>]*${dado}[^>]*>`)))[1].split(' ')
const secao = (html) => /class="([^"]*)"/.exec(trecho(html, /<section[^>]*>/))[1].split(' ')

async function principal() {
  // ── Sem caso e com caso: as áreas, e no celular lista OU meio.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS, SOLTO) } })
    await t.montar()
    t.estado.hoje = '2026-12-10'
    let html = await t.html()
    assert.equal(t.filhos.EmptyState.title, 'Escolha uma garantia')
    assert.doesNotMatch(html, /data-garantia-meio|data-garantia-resumo|aria-selected="true"[^>]*data-formulario/)
    assert.ok(classe(html, 'data-garantia-lista').includes('flex'), 'celular: a lista')
    assert.ok(secao(html).includes('hidden'), 'celular: sem o meio')
    for (const c of ['w-full', 'lg:w-[300px]', '2xl:w-[330px]', 'lg:flex']) assert.ok(classe(html, 'data-garantia-lista').includes(c), c)
    assert.ok(classe(html, 'data-garantia-colunas').join(' ').includes('flex min-h-[420px] overflow-hidden rounded-lg border bg-card'), 'a casca da Caixa')
    t.estado.escolher(t.estado.dados.itens[0])
    html = await t.html()
    assert.ok(classe(html, 'data-garantia-lista').includes('hidden'), 'celular: some a lista')
    assert.ok(secao(html).includes('flex'))
    assert.match(html, /data-garantia-meio[\s\S]*data-filho="AtendimentoGarantiaCaso"[\s\S]*data-garantia-resumo[\s\S]*data-filho="AtendimentoGarantiaResumo"/)
    assert.ok(!('EmptyState' in t.filhos))
    assert.match(trecho(html, /<button[^>]*data-formulario="US-26-0901"[^>]*>/), /aria-selected="true"[\s\S]*bg-primary text-primary-foreground/)
    assert.match(html, /aria-activedescendant="garantia-caso-10"/)
    const meio = t.filhos.AtendimentoGarantiaCaso
    assert.equal(meio.caso.id, 10)
    assert.equal(meio.leitura, LEITURA)
    assert.equal(t.filhos.AtendimentoGarantiaResumo.leitura, LEITURA, 'a mesma leitura no meio e no resumo')
    assert.deepEqual([meio['pode-mexer'], meio['can-responder'], meio.ocupado, meio.erro, meio['resumo-aberto'], meio.hoje], [true, true, false, null, true, '2026-12-10'])
    assert.deepEqual({ ...meio.flags }, FLAGS)
    assert.equal(tiques.at(-1).caso.value.id, 10, 'a leitura acompanha o caso escolhido')
    // Voltar para a lista limpa a escolha.
    meio.onVoltar()
    html = await t.html()
    assert.doesNotMatch(html, /data-garantia-meio|data-garantia-resumo/)
    assert.ok(classe(html, 'data-garantia-lista').includes('flex'))
  }
  // ── Quem não mexe: o meio e o resumo recebem a trava.
  {
    const t = montar({ pode: false, canResponder: false, respostas: { [ABERTAS]: lista(UM) } })
    await t.montar()
    t.estado.escolher(UM)
    await t.html()
    assert.equal(t.filhos.AtendimentoGarantiaCaso['pode-mexer'], false)
    assert.equal(t.filhos.AtendimentoGarantiaCaso['can-responder'], false)
    assert.equal(t.filhos.AtendimentoGarantiaResumo['pode-mexer'], false)
  }
  // ── O resumo: na tela larga, coluna recolhível e lembrada; abaixo de 1400 px, gaveta com o fundo escuro.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS) } })
    await t.montar()
    t.estado.escolher(UM)
    let html = await t.html()
    const resumo = () => trecho(html, /<aside[^>]*data-garantia-resumo[^>]*>/)
    assert.match(resumo(), /w-\[340px\] shrink-0/)
    assert.doesNotMatch(resumo(), /display:none/)
    t.filhos.AtendimentoGarantiaResumo.onFechar()
    html = await t.html()
    assert.match(resumo(), /display:none/, 'escondido, mas montado')
    assert.equal(t.filhos.AtendimentoGarantiaCaso['resumo-aberto'], false, 'o meio mostra o botão Resumo')
    assert.equal(guardado.get(G.RESUMO_KEY), '1')
    const outro = montar({ respostas: { [ABERTAS]: lista(UM) } })
    await outro.montar()
    outro.estado.escolher(UM)
    await outro.html()
    assert.equal(outro.filhos.AtendimentoGarantiaCaso['resumo-aberto'], false, 'lembrado no navegador')
    t.filhos.AtendimentoGarantiaCaso['onAbrir-resumo']?.() ?? t.filhos.AtendimentoGarantiaCaso.onAbrirResumo()
    html = await t.html()
    assert.doesNotMatch(resumo(), /display:none/)
    assert.equal(guardado.get(G.RESUMO_KEY), '0')

    larga.value = false
    html = await t.html()
    assert.match(resumo(), /fixed inset-y-0 right-0 z-50 w-\[min\(380px,92vw\)\] shadow-2xl/)
    assert.match(resumo(), /display:none/, 'a gaveta começa fechada')
    assert.doesNotMatch(html, /data-fundo-resumo/)
    t.estado.alternarResumo()
    html = await t.html()
    assert.doesNotMatch(resumo(), /display:none/)
    assert.match(html, /class="fixed inset-0 z-40 bg-black\/40" data-fundo-resumo/)
    assert.equal(guardado.get(G.RESUMO_KEY), '0', 'a gaveta não mexe no lembrado')
    t.estado.escolher(DOIS)
    await esperar()
    html = await t.html()
    assert.match(resumo(), /display:none/, 'outro caso: a gaveta fecha')
    larga.value = true
    guardado.clear()
  }
  // ── Finalizar e reabrir: o caso sai da lista da aba e fica aberto no meio; o Atualizar solta.
  {
    const t = montar({ respostas: {
      [ABERTAS]: [lista(UM, DOIS), lista(DOIS)],
      'POST /api/garantias/sac/10/encerrar': { encerrado_em: '2026-12-10T15:00:00Z' },
      'POST /api/garantias/sac/10/reabrir': {},
    } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    await t.html()
    t.filhos.AtendimentoGarantiaCaso.onFinalizar(true)
    assert.equal(t.estado.salvando.has(10), true)
    t.filhos.AtendimentoGarantiaCaso.onFinalizar(true) // clique duplo
    await t.html()
    assert.equal(t.filhos.AtendimentoGarantiaCaso.ocupado, true)
    await esperar()
    assert.equal(t.chamadas.filter((c) => c.endsWith('/encerrar')).length, 1, 'o clique duplo não finaliza duas vezes')
    let html = await t.html()
    assert.deepEqual(aVista(html), ['US-26-0902'], 'saiu de Abertas')
    assert.equal(t.filhos.AtendimentoGarantiaCaso.caso.id, 10, 'e continua no meio')
    assert.equal(t.filhos.AtendimentoGarantiaCaso.caso.finalizado, true)
    assert.equal(t.filhos.AtendimentoGarantiaResumo.caso.finalizado, true)
    assert.doesNotMatch(html, /aria-activedescendant/)
    await t.filhos.AtendimentoGarantiaCaso.onFinalizar(false)
    html = await t.html()
    assert.deepEqual(aVista(html), ['US-26-0901', 'US-26-0902'])
    await t.estado.mudarFinalizado(t.estado.escolhido, 'sim')
    // A busca e o centro não fecham o caso.
    t.estado.busca = 'nada disto'
    t.estado.centro = 'Mala'
    html = await t.html()
    assert.deepEqual(aVista(html), [])
    assert.match(html, /data-lista-vazia[\s\S]*Nenhuma garantia aberta com este filtro/)
    assert.equal(t.filhos.AtendimentoGarantiaCaso.caso.id, 10)
    t.estado.busca = ''
    t.estado.centro = ''
    // Atualizar: relê a lista, sobe o tique da leitura do caso e solta o que não veio.
    const { tique } = tiques.at(-1)
    const antes = tique.value
    await t.estado.atualizar()
    assert.equal(tique.value, antes + 1)
    assert.equal(t.estado.escolhido, null)
    html = await t.html()
    assert.equal(t.filhos.EmptyState.title, 'Escolha uma garantia')
  }
  // ── Trocar de aba: o caso que vem junto fica (com os dados novos); o que não vem é solto.
  {
    const lenta = pendente()
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS), [rota('todas')]: lista({ ...UM, custo: 90 }, DOIS, FECHADO), [rota('fechadas')]: () => lenta.p.then(() => lista(FECHADO)) } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    t.estado.situacao = 'todas'
    await esperar()
    assert.equal(t.estado.escolhido.id, 10)
    assert.equal(t.estado.escolhido.custo, 90)
    t.estado.situacao = 'fechadas'
    await esperar()
    assert.equal(t.estado.escolhido.id, 10, 'até a resposta, o caso fica')
    lenta.soltar()
    await esperar()
    assert.equal(t.estado.escolhido, null)
    assert.deepEqual(aVista(await t.html()), ['US-26-0904'])
  }
  // ── A lista antiga do servidor (sem ?situacao=) também filtra na tela, e o finalizado é solto ao reler.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, FECHADO), 'POST /api/garantias/sac/10/encerrar': {} } })
    await t.montar()
    assert.deepEqual(aVista(await t.html()), ['US-26-0901'])
    t.estado.escolher(FECHADO)
    await t.estado.atualizar()
    assert.equal(t.estado.escolhido, null)
  }
  // ── Vinculou a venda: a lista relê e o caso aberto volta com a venda.
  {
    const t = montar({ respostas: { [ABERTAS]: [lista(SOLTO), lista({ ...SOLTO, reconhecida: true, garantia_id: 77, nota_fiscal: '5555' })] } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    await t.html()
    t.filhos.AtendimentoGarantiaCaso.onVinculado()
    await esperar()
    assert.equal(t.estado.escolhido.garantia_id, 77)
    assert.equal(tiques.at(-1).caso.value.garantia_id, 77, 'a leitura do caso vê a venda nova')
  }
  // ── Troca rápida de aba: só a última vale, mesmo se a primeira chegar depois.
  {
    const lenta = pendente()
    const t = montar({ respostas: { [ABERTAS]: lista(UM), [rota('fechadas')]: () => lenta.p.then(() => lista(FECHADO)), [rota('todas')]: lista(UM, FECHADO) } })
    await t.montar()
    t.estado.situacao = 'fechadas'
    await Vue.nextTick()
    let html = await t.html()
    assert.match(html, /data-carregando/, 'a aba nova ainda vazia mostra os cartões cinza')
    assert.doesNotMatch(html, /Nenhuma garantia/)
    t.estado.situacao = 'todas'
    await esperar()
    lenta.soltar()
    await esperar()
    html = await t.html()
    assert.deepEqual(aVista(html), ['US-26-0901', 'US-26-0904'])
    assert.equal(t.estado.carregando, false)
  }
  // ── Finalizou com a leitura a caminho: a resposta de antes não desfaz, e o caso segue aberto.
  {
    const lenta = pendente()
    const t = montar({ respostas: { [ABERTAS]: [lista(UM, DOIS), () => lenta.p.then(() => lista(UM, DOIS))], 'POST /api/garantias/sac/10/encerrar': { encerrado_em: '2026-12-10T15:00:00Z' } } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    const releitura = t.estado.atualizar()
    await t.estado.mudarFinalizado(t.estado.escolhido, 'sim')
    lenta.soltar()
    await releitura
    assert.equal(t.estado.escolhido.finalizado, true)
    assert.deepEqual(aVista(await t.html()), ['US-26-0902'])
  }
  // ── Erro na outra aba: a lista velha não fica no lugar; o caso aberto, sim. 403 com a frase de hoje.
  {
    const t = montar({ respostas: { [ABERTAS]: [lista(UM), CAIU, lista(UM)], [rota('todas')]: [CAIU, erroHttp(403, { code: 'forbidden' })] } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    await t.estado.atualizar()
    let html = await t.html()
    assert.match(html, /data-erro-lista[\s\S]*Não consegui carregar os formulários do SAC[\s\S]*tentar de novo/)
    assert.deepEqual(aVista(html), ['US-26-0901'], 'na mesma aba, a lista que já estava fica')
    t.estado.situacao = 'todas'
    await esperar()
    html = await t.html()
    assert.deepEqual(aVista(html), [])
    assert.doesNotMatch(html, /Nenhuma garantia/)
    assert.equal(t.estado.escolhido.id, 10)
    await t.estado.carregar()
    assert.match(await t.html(), /Você não tem acesso aos formulários do SAC\./)
  }
  // ── Vazia: a frase de cada aba.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(), [rota('fechadas')]: lista(), [rota('todas')]: lista() } })
    await t.montar()
    for (const [s, frase] of [['abertas', 'Nenhuma garantia aberta'], ['fechadas', 'Nenhuma garantia fechada'], ['todas', 'Nenhuma garantia']]) {
      t.estado.situacao = s
      await esperar()
      assert.equal(trecho(await t.html(), /data-lista-vazia[\s\S]*?<\/div>/).replace(/^[^>]*>|<[^>]+>/g, '').trim(), frase)
    }
    assert.match(trecho(await t.html(), /<button[^>]*data-acao="excel"[^>]*>/), /disabled/)
  }
  // ── ↑↓ como na Caixa: sem escolhido, o primeiro; para nas pontas; segue a lista à vista.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS, SOLTO) } })
    await t.montar()
    const anda = (d) => { t.estado.mover(d); return t.estado.escolhido?.protocolo }
    assert.deepEqual([anda(1), anda(1), anda(1), anda(1), anda(-1)], ['US-26-0901', 'US-26-0902', 'US-26-0903', 'US-26-0903', 'US-26-0902'])
    t.estado.centro = 'Celular'
    assert.equal(anda(1), 'US-26-0901', 'o escolhido fora da lista à vista: volta ao primeiro')
    assert.match(tela.descriptor.template.content, /@keydown\.down\.prevent="mover\(1\)"\s+@keydown\.up\.prevent="mover\(-1\)"/)
  }
  // ── Custo salvo no resumo: só o custo muda, na lista e no meio. Anexo que não abre: aviso solto.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS), 'GET /api/garantias/sac/10/anexos/a1': erroHttp(404, { code: 'anexo_nao_encontrado' }) } })
    await t.montar()
    t.estado.escolher(t.estado.dados.itens[0])
    await t.html()
    const resumo = t.filhos.AtendimentoGarantiaResumo
    ;(resumo['onCusto-salvo'] || resumo.onCustoSalvo)({ ...UM, custo: 120.5, nome: 'de antes' })
    assert.equal(t.estado.dados.itens[0].custo, 120.5)
    assert.equal(t.estado.escolhido.custo, 120.5)
    assert.equal(t.estado.escolhido.nome, 'Ivan Souza')
    await (resumo['onAbrir-anexo'] || resumo.onAbrirAnexo)('/api/garantias/sac/10/anexos/a1', 'foto.jpg')
    assert.match(t.avisos[0][0], /Não consegui abrir foto\.jpg/)
    assert.equal(t.estado.erro, null, 'o erro do anexo não é o da lista')
  }
  // ── Excel: a lista à vista (a aba, a busca e o centro), Protocolo + todas as colunas, o mesmo arquivo.
  {
    const t = montar({ respostas: { [ABERTAS]: lista(UM, DOIS, SOLTO, FECHADO) } })
    await t.montar()
    t.estado.hoje = '2026-12-10'
    const csv = async () => (await t.baixados.at(-1).text()).replace(/^﻿/, '').trim().split(/\r?\n/)
    t.estado.baixarExcel()
    let linhas = await csv()
    const sep = linhas[0].includes(';') ? ';' : ','
    assert.deepEqual(linhas[0].replace(/"/g, '').split(sep), ['Protocolo', ...G.COLUNAS.map((c) => c.rotulo)])
    assert.deepEqual(linhas.slice(1).map((l) => /US-26-\d+/.exec(l)[0]), ['US-26-0901', 'US-26-0902', 'US-26-0903'], 'sem a fechada')
    assert.match(linhas[3], /não reconhecida[\s\S]*Aparelho escrito \(cliente\)/)
    t.estado.centro = 'Eletro'
    t.estado.baixarExcel()
    linhas = await csv()
    assert.equal(linhas.length, 2)
    t.estado.centro = ''
    t.estado.busca = 'ivan'
    t.estado.baixarExcel()
    linhas = await csv()
    assert.deepEqual(linhas.slice(1).map((l) => /US-26-\d+/.exec(l)[0]), ['US-26-0901'])
    assert.match(linhas[1], /Ivan Souza/, 'o nome inteiro')
    assert.equal(t.links.at(-1).download, 'atendimento-garantia-2026-12-10.csv')
    t.estado.busca = 'nada disto'
    t.estado.baixarExcel()
    assert.equal(t.baixados.length, 3, 'lista vazia não baixa')
  }
  console.log('atendimento-garantia-colunas-m903: ok')
}
principal().catch((e) => { console.error(e); process.exit(1) })
