// node tests/atendimento-garantia-m737.cjs — a aba "Garantia" do Atendimento
// (`components/AtendimentoAbaGarantia.vue`), M-737/M-738 (Prévia 140, 10/12/2026). O que a tela
// tem de garantir:
//  - a aba fica entre Métricas e Gerente (Caixa | E-mail | Métricas | Garantia | Gerente);
//  - as ROTAS existem no backend: GET /sac/formularios, PUT /sac/{id}/custo, as de hoje (confirmar,
//    encerrar, reabrir, vincular, busca) e a do site (GET /site/nf/{numero});
//  - as colunas na ordem do pedido; o Prazo (data do defeito + 30 dias: faltam / vence hoje /
//    vencido há, "resolvido em N dias" ao finalizar, "sem data"); o Custo lido em R$;
//  - a tela (setup + SSR, API falsa): a linha reconhecida (NF, descrição, modelo, centro) e a "não
//    reconhecida" (vermelho, "(cliente)" em cinza, botão Vincular venda); os filtros Centro de custo
//    e Finalizado; a busca por descrição; o Finalizado Sim confirma e encerra; o Não reabre; o
//    Custo salva pelo PUT.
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
  assert.deepEqual(abas, ['Caixa', 'E-mail', 'Métricas', 'Garantia', 'Gerente'])
  assert.match(pagina, /<LazyAtendimentoAbaGarantia v-if="aba === 'garantia'" \/>/)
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

const LAYOUT = { props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], render() { return Vue.h('span', { 'data-layout': this.colunas.map((c) => c.chave).join(',') }) } }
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
    window: { confirm: () => confirma, open: () => null },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const bruto = comp.setup({}, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho) })
    a.config.warnHandler = () => {}
    a.component('LayoutColunasMenu', LAYOUT)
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
const LISTA = { itens: [LIGADO, SOLTO], total: 2, prazo_dias: 30 }
const linhaDe = (html, protocolo) => trecho(html, new RegExp(`<tr[^>]*data-formulario="${protocolo}"[\\s\\S]*?</tr>`))
const celula = (linha, chave) => trecho(linha, new RegExp(`<td[^>]*data-celula="${chave}"[^>]*>[\\s\\S]*?</td>`)).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

async function principal() {
  {
    const t = montar({ respostas: { 'GET /api/garantias/sac/formularios': LISTA } })
    await t.montar()
    t.estado.hoje = HOJE
    assert.deepEqual(t.chamadas, [['GET', '/api/garantias/sac/formularios', undefined]])
    let html = await t.html()
    const tabela = trecho(html, /<div[^>]*data-tabela-garantia[\s\S]*<\/table>/)
    assert.match(tabela, /class="tabela-padrao/)
    const cab = [...trecho(tabela, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
    assert.deepEqual(cab, G.COLUNAS.map((c) => c.rotulo))
    assert.match(trecho(tabela, /<thead[\s\S]*?<\/thead>/), /data-marcar-todos/, 'caixinha no cabeçalho')
    // A barra: busca, Centro de custo, Finalizado, Layout (todas as colunas), Excel, Atualizar.
    const barra = trecho(html, /<div[^>]*data-barra-garantia[\s\S]*?data-contador[^>]*>[^<]*</)
    assert.match(barra, /placeholder="Buscar por descrição…"/)
    assert.match(barra, /data-filtro="centro"[\s\S]*Celular[\s\S]*Eletro[\s\S]*Mala/)
    assert.match(barra, /data-filtro="finalizado"/)
    assert.match(barra, new RegExp(`data-layout="${G.COLUNAS.map((c) => c.chave).join(',')}"`))
    assert.match(barra, /data-acao="excel"[\s\S]*data-acao="atualizar"/)
    assert.match(barra, /2 formulários/)
    // A linha com venda achada: a NF, o produto do Estoque, o prazo contando.
    const a = linhaDe(html, 'US-26-0005')
    assert.equal(celula(a, 'nota_fiscal'), '2444')
    assert.equal(celula(a, 'produto_descricao'), 'Uranyx A17 Pro Max 12.128')
    assert.equal(celula(a, 'produto_modelo'), 'USM003')
    assert.equal(celula(a, 'centro_custo'), 'Celular')
    assert.equal(celula(a, 'nome'), 'Maria da Nota US-26-0005')
    assert.equal(celula(a, 'data_defeito'), '05/12/2026')
    assert.equal(celula(a, 'queda'), 'Não')
    assert.equal(celula(a, 'conexao'), 'Tomada')
    assert.equal(celula(a, 'fotos'), '2 fotos')
    assert.equal(celula(a, 'video'), 'abrir')
    assert.equal(celula(a, 'prazo'), 'faltam 25 dias')
    assert.doesNotMatch(a, /data-acao="vincular"/)
    // Sem venda: "não reconhecida" em vermelho, o do cliente em cinza, o botão Vincular venda.
    const b = linhaDe(html, 'US-26-0006')
    assert.match(b, /<span class="text-red-600[^"]*"[^>]*data-nao-reconhecida>não reconhecida<\/span>/)
    assert.match(b, /data-acao="vincular"[^>]*>Vincular venda</)
    assert.match(b, /class="[^"]*text-muted-foreground[^"]*"[^>]*data-cliente>A17 Pro \(cliente\)</)
    assert.match(trecho(b, /<td[^>]*data-celula="prazo"[\s\S]*?<\/td>/), /text-red-600[^>]*data-prazo>vencido há 9 dias</)
    assert.equal(celula(b, 'queda'), 'Sim')
    assert.match(trecho(b, /<select[^>]*data-campo-finalizado[^>]*>/), /disabled/, 'sem venda não finaliza')
    // Filtros: Centro de custo e Finalizado; a busca por descrição.
    t.estado.centro = 'Celular'
    html = await t.html()
    assert.match(html, /data-formulario="US-26-0005"/)
    assert.doesNotMatch(html, /data-formulario="US-26-0006"/)
    t.estado.centro = ''
    t.estado.finalizado = 'sim'
    html = await t.html()
    assert.doesNotMatch(html, /data-formulario="US-26/)
    t.estado.finalizado = 'nao'
    t.estado.busca = 'a17 pro max'
    html = await t.html()
    assert.match(html, /data-formulario="US-26-0005"/)
    assert.doesNotMatch(html, /data-formulario="US-26-0006"/)
  }
  // ── Finalizado Sim: confirma (o caso sem confirmação) e encerra; o prazo para.
  {
    const t = montar({ respostas: {
      'GET /api/garantias/sac/formularios': LISTA,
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
    let html = await t.html()
    assert.equal(celula(linhaDe(html, 'US-26-0005'), 'prazo'), 'resolvido em 5 dias')
    // Não = reabrir: o prazo volta a contar.
    await t.estado.mudarFinalizado(f(), 'nao')
    assert.deepEqual(t.chamadas.at(-1).slice(0, 2), ['POST', '/api/garantias/sac/1/reabrir'])
    html = await t.html()
    assert.equal(celula(linhaDe(html, 'US-26-0005'), 'prazo'), 'faltam 25 dias')
  }
  // ── Custo: salva pelo PUT (vai ao Reembolso na API); inválido não chama.
  {
    const t = montar({ respostas: {
      'GET /api/garantias/sac/formularios': LISTA,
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
  // ── Quem não mexe: sem Vincular venda, custo e finalizado travados.
  {
    const t = montar({ pode: false, respostas: { 'GET /api/garantias/sac/formularios': LISTA } })
    await t.montar()
    const html = await t.html()
    assert.doesNotMatch(html, /data-acao="vincular"/)
    assert.match(trecho(linhaDe(html, 'US-26-0005'), /<input[^>]*data-campo-custo[^>]*>/), /disabled/)
  }
  console.log('atendimento-garantia-m737: ok')
}
principal().catch((e) => { console.error(e); process.exit(1) })
