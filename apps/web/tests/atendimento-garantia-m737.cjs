// node tests/atendimento-garantia-m737.cjs — a aba "Garantia" do Atendimento
// (`components/AtendimentoAbaGarantia.vue`), M-737/M-738 (Prévia 140, 10/12/2026). O que a tela
// tem de garantir:
//  - a aba fica depois do E-mail (M-798: Gerente | Caixa | E-mail | Garantia | Métricas);
//  - as ROTAS existem no backend: GET /sac/formularios, PUT /sac/{id}/custo, as de hoje (confirmar,
//    encerrar, reabrir, vincular, busca) e a do site (GET /site/nf/{numero});
//  - as colunas (do Excel) na ordem do pedido; o Prazo (data do defeito + 30 dias: faltam / vence hoje /
//    vencido há, "resolvido em N dias" ao finalizar, "sem data"); o Custo lido em R$;
//  - a tela (setup + SSR, API falsa), em 3 colunas desde a M-903 (15/12/2026, o resto dela em
//    atendimento-garantia-colunas-m903.cjs): a LISTA lê ?situacao= pela aba (Abertas | Fechadas |
//    Todas); a linha reconhecida (nome, protocolo e descrição, centro e prazo) e a "não reconhecida"
//    (vermelho, "(cliente)"), que é Aberta; o filtro Centro de custo e a busca por nome, protocolo, NF
//    ou produto; Finalizar confirma e encerra; Reabrir; o Custo salva pelo PUT.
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
  return { descriptor, fonte, filename }
}
// O armazenamento do navegador (o Layout guarda as colunas escondidas e a ordem).
const guardado = new Map()
globalThis.localStorage = {
  getItem: (k) => (guardado.has(k) ? guardado.get(k) : null),
  setItem: (k, v) => guardado.set(k, String(v)),
  removeItem: (k) => guardado.delete(k),
}
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  // A leitura do caso (M-904) e as medidas da janela: dublês.
  if (nome === '~/composables/useGarantiaCaso') return { useGarantiaCaso: () => ({ ficha: {}, emails: {}, laudo: {}, reler: async () => {} }) }
  if (nome === '@vueuse/core') return { useMediaQuery: () => Vue.ref(true), useResizeObserver: () => {}, useWindowSize: () => ({ width: Vue.ref(1440), height: Vue.ref(900) }) }
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    if (rel.endsWith('.vue')) {
      const { descriptor } = sfc(`../${rel}`)
      new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    } else {
      const fonte = fs.readFileSync(path.resolve(__dirname, `../${rel}.ts`), 'utf8')
      new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    }
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}

const tela = sfc('../components/AtendimentoAbaGarantia.vue')
const G = requerer('~/components/AtendimentoAbaGarantia.vue')

// ------------------------------------------------ a aba no Atendimento
{
  const pagina = fs.readFileSync(path.resolve(__dirname, '../pages/atendimento.vue'), 'utf8')
  const abas = [...(pagina.match(/const ABAS[\s\S]*?\n\]/) || [''])[0].matchAll(/value: '([a-z]+)', label: '([^']+)'/g)].map((m) => m[2])
  assert.deepEqual(abas, ['Gerente', 'Caixa', 'E-mail', 'Garantia', 'Métricas'])
  // M-907: a aba recebe quem responde e as flags do /resumo, para a caixa de resposta.
  assert.match(pagina, /<LazyAtendimentoAbaGarantia v-if="aba === 'garantia'" :can-responder="canResponder" :flags="resumo\?\.flags \|\| null" \/>/)
  // O bloco de garantia da conversa (outro componente) continua.
  assert.ok(fs.existsSync(path.resolve(__dirname, '../components/AtendimentoGarantia.vue')))
}

// ------------------------------------------------ o contrato com o backend
{
  const py = api('routers/garantias.py')
  const rotas = new Set([...py.matchAll(/@router\.(get|post|put)\("([^"]+)"/g)].map((m) => `${m[1]} /api/garantias${m[2]}`))
  for (const r of [
    'get /api/garantias/sac/formularios',
    'put /api/garantias/sac/{sac_id}/custo',
    'post /api/garantias/sac/{sac_id}/confirmar',
    'post /api/garantias/sac/{sac_id}/encerrar',
    'post /api/garantias/sac/{sac_id}/reabrir',
    'post /api/garantias/sac/{sac_id}/vincular',
    'post /api/garantias/busca',
    'get /api/garantias/site/nf/{numero}',
  ]) assert.ok(rotas.has(r), r)
  assert.equal(G.ROTA, '/api/garantias/sac/formularios')
  // As chaves que a tela lê são as do schema.
  const schema = api('schemas/garantia.py')
  const bloco = trecho(schema, /class GarantiaFormularioOut\(BaseModel\):[\s\S]*?\n\n\nclass /)
  for (const chave of ['protocolo', 'nome', 'cpf', 'email', 'telefone', 'cep', 'endereco', 'reconhecida', 'nota_fiscal', 'nf_cliente', 'produto_descricao', 'produto_modelo', 'centro_custo', 'produto_cliente', 'data_defeito', 'defeito', 'queda', 'conexao', 'fotos', 'video', 'custo', 'confirmado', 'finalizado', 'encerrado_em', 'garantia_id']) {
    assert.match(bloco, new RegExp(`\\n    ${chave}: `), chave)
  }
  assert.equal(Number(/^PRAZO_DIAS = (\d+)/m.exec(api('services/garantia_sac.py'))[1]), G.PRAZO_DIAS, 'o prazo é o da API')
  assert.deepEqual(G.COLUNAS.map((c) => c.rotulo), ['Nome', 'CPF', 'E-mail', 'Telefone', 'CEP', 'Endereço', 'Nota fiscal', 'Produto descrição', 'Produto modelo', 'Centro de custo', 'Data do defeito', 'Defeito', 'Queda', 'Conexão', 'Fotos', 'Vídeo', 'Prazo', 'Custo', 'Finalizado'])
}

// ------------------------------------------------ as funções puras
const HOJE = '2026-12-10'
{
  const P = (o) => G.prazo({ data_defeito: null, finalizado: false, encerrado_em: null, ...o }, HOJE)
  assert.deepEqual(P({ data_defeito: '2026-12-05' }), { texto: 'faltam 25 dias', vencido: false, parado: false })
  assert.equal(P({ data_defeito: '2026-11-11' }).texto, 'falta 1 dia')
  assert.equal(P({ data_defeito: '2026-11-10' }).texto, 'vence hoje')
  assert.deepEqual(P({ data_defeito: '2026-11-01' }), { texto: 'vencido há 9 dias', vencido: true, parado: false })
  assert.equal(P({ data_defeito: '2026-11-09' }).texto, 'vencido há 1 dia')
  assert.equal(P({}).texto, 'sem data')
  // Finalizado: para e mostra "resolvido em N dias" (do defeito ao encerramento, dia de São Paulo).
  assert.deepEqual(P({ data_defeito: '2026-11-01', finalizado: true, encerrado_em: '2026-11-08T02:00:00Z' }), { texto: 'resolvido em 6 dias', vencido: false, parado: true })
  assert.equal(P({ data_defeito: '2026-12-10', finalizado: true, encerrado_em: '2026-12-10T15:00:00Z' }).texto, 'resolvido em 0 dias')
  assert.equal(G.lerCusto('150,50'), 150.5)
  assert.equal(G.lerCusto('R$ 1.234,5'), 1234.5)
  assert.equal(G.lerCusto('90'), 90)
  assert.equal(G.lerCusto(''), null)
  assert.equal(G.lerCusto('1,555'), undefined)
  assert.equal(G.lerCusto('-3'), undefined)
  assert.equal(G.lerCusto('abc'), undefined)
  assert.equal(G.custoTexto(150.5).replace(/\s/g, ' '), 'R$ 150,50')
  assert.equal(G.fotosTexto(3), '3 fotos')
  assert.equal(G.fotosTexto(1), '1 foto')
  assert.equal(G.linhasTexto(2), '2 formulários')
  assert.equal(G.dataBR('2026-12-05'), '05/12/2026')
}

// ------------------------------------------------ a tela de verdade (setup + SSR, API falsa)
const script = compileScript(tela.descriptor, { id: 'garantia', inlineTemplate: false })
const tpl = compileTemplate({ source: tela.descriptor.template.content, filename: tela.filename, id: 'garantia', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [], 'o template compila')

const vazio = (nome) => ({ render: () => Vue.h('div', { 'data-filho': nome }) })
const conflito = (code) => Object.assign(new Error('HTTP 409'), { statusCode: 409, data: { detail: { code } } })

function montar({ respostas, pode = true, confirma = true }) {
  const chamadas = []
  const montados = []
  const responder = async (url, op = {}) => {
    chamadas.push([op.method || 'GET', url, op.body === undefined ? undefined : structuredClone(op.body)])
    const chave = Object.keys(respostas).find((k) => k === `${op.method || 'GET'} ${url}`)
    if (!chave) throw new Error(`rota inesperada: ${op.method || 'GET'} ${url}`)
    let valor = respostas[chave]
    if (Array.isArray(valor)) valor = valor.length > 1 ? valor.shift() : valor[0]
    if (typeof valor === 'function') valor = valor(op)
    if (valor instanceof Error) throw valor
    return structuredClone(valor)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    setInterval: () => 0, clearInterval: () => {},
    useApi: () => ({ api: responder }),
    useCan: () => Vue.computed(() => pode),
    useToasts: () => ({ error: () => {} }),
    window: { confirm: () => confirma, open: () => null },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const bruto = comp.setup({ canResponder: false, flags: null }, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho) })
    a.config.warnHandler = () => {}
    for (const n of ['AtendimentoGarantiaCaso', 'AtendimentoGarantiaResumo', 'EmptyState']) a.component(n, vazio(n))
    return semComentarios(await renderToString(a))
  }
  return { estado, chamadas, html, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

const BASE = {
  recebido_em: '2026-12-06T10:00:00Z', cpf: '***.982.247-**', email: 'maria@example.com', telefone: '(19) 98888-7777', cep: '13400-000',
  endereco: 'Rua das Flores, 10', data_defeito_texto: null, defeito: 'Não liga', queda: false, conexao: 'Tomada', fotos: [], video: null,
  custo: null, confirmado: false, finalizado: false, encerrado_em: null, nf_cliente: null, produto_cliente: null,
}
const LIGADO = { ...BASE, id: 1, protocolo: 'US-26-0005', nome: 'Maria da Nota', reconhecida: true, nota_fiscal: '2444', produto_descricao: 'Uranyx A17 Pro Max 12.128', produto_modelo: 'USM003', centro_custo: 'Celular', data_defeito: '2026-12-05', garantia_id: 6144,
  fotos: [{ id: 'a1', nome: 'US-26-0005-01-produto.jpg', tipo: 'image/jpeg', papel: 'Foto do produto', url: '/api/garantias/sac/1/anexos/a1' }, { id: 'a2', nome: 'x.jpg', tipo: 'image/jpeg', papel: 'Foto do defeito 1', url: '/api/garantias/sac/1/anexos/a2' }],
  video: { id: 'v1', nome: 'v.mp4', tipo: 'video/mp4', papel: 'Vídeo', url: '/api/garantias/sac/1/anexos/v1' } }
const SOLTO = { ...BASE, id: 2, protocolo: 'US-26-0006', nome: 'João Teste', reconhecida: false, nota_fiscal: null, nf_cliente: '9999', produto_descricao: null, produto_modelo: null, centro_custo: null, produto_cliente: 'A17 Pro', data_defeito: '2026-11-01', garantia_id: null, queda: true, conexao: 'Extensão' }
const FECHADO = { ...LIGADO, id: 3, protocolo: 'US-26-0007', nome: 'Rita Fechada', finalizado: true, confirmado: true, encerrado_em: '2026-12-08T15:00:00Z' }
const LISTA = { itens: [LIGADO, SOLTO], total: 2, prazo_dias: 30 }
const ABERTAS = 'GET /api/garantias/sac/formularios?situacao=abertas'
const linhaDe = (html, protocolo) => trecho(html, new RegExp(`<button[^>]*data-formulario="${protocolo}"[\\s\\S]*?</button>`))
const texto = (html) => html.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim()
const parte = (linha, dado) => trecho(linha, new RegExp(`<span[^>]*data-${dado}>[\\s\\S]*?(?=<span[^>]*data-(?:nome|produto|situacao-linha)>|</button>)`))

async function principal() {
  {
    const t = montar({ respostas: { [ABERTAS]: LISTA, 'GET /api/garantias/sac/formularios?situacao=fechadas': { ...LISTA, itens: [FECHADO] }, 'GET /api/garantias/sac/formularios?situacao=todas': { ...LISTA, itens: [LIGADO, SOLTO, FECHADO] } } })
    await t.montar()
    t.estado.hoje = HOJE
    assert.deepEqual(t.chamadas, [['GET', '/api/garantias/sac/formularios?situacao=abertas', undefined]], 'abre em Abertas')
    let html = await t.html()
    // A barra: Centro de custo, Excel e Atualizar. Saíram a busca antiga, o Finalizado, o Layout e o contador.
    const barra = trecho(html, /<div[^>]*data-barra-garantia[\s\S]*?(?=<div[^>]*data-garantia-colunas)/)
    assert.match(barra, /data-filtro="centro"[\s\S]*Celular[\s\S]*Eletro[\s\S]*Mala[\s\S]*data-acao="excel"[\s\S]*data-acao="atualizar"/)
    assert.equal((barra.match(/<button/g) || []).length, 2)
    assert.doesNotMatch(html, /<table|type="checkbox"|data-filtro="finalizado"|data-contador|data-layout|Buscar por descrição/)
    // As abas sublinhadas da lista, com Abertas escolhida.
    const abas = [...html.matchAll(/<button[^>]*role="tab"[^>]*>/g)].map((m) => m[0])
    assert.deepEqual(abas.map((b) => /data-situacao="([a-z]+)"/.exec(b)[1]), ['abertas', 'fechadas', 'todas'])
    assert.deepEqual(abas.map((b) => /aria-selected="(true|false)"/.exec(b)[1]), ['true', 'false', 'false'])
    assert.match(abas[0], /border-primary text-primary/)
    // A linha com venda achada.
    const a = linhaDe(html, 'US-26-0005')
    assert.match(texto(a), /^Maria N\./, 'o nome curto')
    assert.equal(texto(parte(a, 'produto')), 'US-26-0005 · Uranyx A17 Pro Max 12.128')
    assert.equal(texto(parte(a, 'situacao-linha')), 'Celular · faltam 25 dias')
    assert.doesNotMatch(a, /text-red-600/)
    // Sem venda: é Aberta; o que o cliente escreveu, centro "—", o vencido e o "não reconhecida" em vermelho.
    const b = linhaDe(html, 'US-26-0006')
    assert.equal(texto(parte(b, 'produto')), 'US-26-0006 · A17 Pro (cliente)')
    assert.equal(texto(parte(b, 'situacao-linha')), '— · vencido há 9 dias · não reconhecida')
    assert.match(b, /<span class="text-red-600[^"]*" data-prazo>vencido há 9 dias</)
    assert.match(b, /<span class="text-red-600[^"]*" data-nao-reconhecida>não reconhecida</)
    // Centro de custo e a busca (nome, protocolo, NF achada ou digitada, descrição ou o que o cliente escreveu).
    const aVista = async () => [...(await t.html()).matchAll(/data-formulario="([^"]+)"/g)].map((m) => m[1])
    t.estado.centro = 'Celular'
    assert.deepEqual(await aVista(), ['US-26-0005'])
    t.estado.centro = ''
    for (const [q, esperado] of [['maria da', ['US-26-0005']], ['26-0006', ['US-26-0006']], ['2444', ['US-26-0005']], ['9999', ['US-26-0006']], ['A17 PRO MAX', ['US-26-0005']], ['a17 pro', ['US-26-0005', 'US-26-0006']], ['joao', ['US-26-0006']], ['USM003', []]]) {
      t.estado.busca = q
      assert.deepEqual(await aVista(), esperado, q)
    }
    t.estado.busca = ''
    // Cada aba lê a sua situação.
    t.estado.situacao = 'fechadas'
    await esperar()
    assert.equal(t.chamadas.at(-1)[1], '/api/garantias/sac/formularios?situacao=fechadas')
    assert.deepEqual(await aVista(), ['US-26-0007'])
    assert.doesNotMatch(linhaDe(await t.html(), 'US-26-0007'), /opacity-60/, 'na aba Fechadas, sem apagar')
    t.estado.situacao = 'todas'
    await esperar()
    assert.equal(t.chamadas.at(-1)[1], '/api/garantias/sac/formularios?situacao=todas')
    html = await t.html()
    assert.deepEqual(await aVista(), ['US-26-0005', 'US-26-0006', 'US-26-0007'])
    assert.match(linhaDe(html, 'US-26-0007'), /opacity-60/, 'a fechada, em Todas, apagada')
    assert.doesNotMatch(linhaDe(html, 'US-26-0005'), /opacity-60/)
    assert.equal(texto(parte(linhaDe(html, 'US-26-0007'), 'situacao-linha')), 'Celular · resolvido em 3 dias')
    assert.equal(t.chamadas.length, 3)
  }
  // ── Finalizado Sim: confirma (o caso sem confirmação) e encerra; o prazo para.
  {
    const t = montar({ respostas: {
      [ABERTAS]: LISTA,
      'POST /api/garantias/sac/1/confirmar': [conflito('garantia_vencida'), {}],
      'POST /api/garantias/sac/1/encerrar': { encerrado_em: '2026-12-10T15:00:00Z' },
      'POST /api/garantias/sac/1/reabrir': {},
    } })
    await t.montar()
    t.estado.hoje = HOJE
    const f = () => t.estado.dados.itens.find((x) => x.id === 1)
    await t.estado.mudarFinalizado(f(), 'sim')
    assert.deepEqual(t.chamadas.slice(1).map((c) => [c[0], c[1], c[2]]), [
      ['POST', '/api/garantias/sac/1/confirmar', { ciente_vencida: false }],
      ['POST', '/api/garantias/sac/1/confirmar', { ciente_vencida: true }],
      ['POST', '/api/garantias/sac/1/encerrar', undefined],
    ])
    assert.equal(f().finalizado, true)
    assert.equal(G.prazo(f(), HOJE).texto, 'resolvido em 5 dias')
    assert.doesNotMatch(await t.html(), /data-formulario="US-26-0005"/, 'finalizado, sai da aba Abertas na hora')
    // Não = reabrir: o prazo volta a contar.
    await t.estado.mudarFinalizado(f(), 'nao')
    assert.deepEqual(t.chamadas.at(-1).slice(0, 2), ['POST', '/api/garantias/sac/1/reabrir'])
    assert.equal(texto(parte(linhaDe(await t.html(), 'US-26-0005'), 'situacao-linha')), 'Celular · faltam 25 dias')
  }
  // ── Custo: salva pelo PUT (vai ao Reembolso na API); inválido não chama.
  {
    const t = montar({ respostas: {
      [ABERTAS]: LISTA,
      'PUT /api/garantias/sac/1/custo': (op) => ({ id: 1, custo: op.body.custo, no_reembolso: true }),
    } })
    await t.montar()
    const f = () => t.estado.dados.itens.find((x) => x.id === 1)
    t.estado.rascunhoCusto = { 1: '1,555' }
    await t.estado.salvarCusto(f())
    assert.equal(t.chamadas.length, 1, 'custo inválido não vai à API')
    assert.match(t.estado.erroDaLinha[1], /Custo inválido/)
    t.estado.rascunhoCusto = { 1: '150,50' }
    await t.estado.salvarCusto(f())
    assert.deepEqual(t.chamadas.at(-1), ['PUT', '/api/garantias/sac/1/custo', { custo: 150.5 }])
    assert.equal(f().custo, 150.5)
    t.estado.rascunhoCusto = { 1: '' }
    await t.estado.salvarCusto(f())
    assert.deepEqual(t.chamadas.at(-1), ['PUT', '/api/garantias/sac/1/custo', { custo: null }])
  }
  console.log('atendimento-garantia-m737: ok')
}
principal().catch((e) => { console.error(e); process.exit(1) })
