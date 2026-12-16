// node tests/atendimento-garantia-resumo-m905.cjs — M-905 (Prévia 162, 15/12/2026): o resumo do caso
// na Garantia do Atendimento, com as abas Pedido | Produto | Formulário | Laudo.
//  - Pedido: os grupos da ficha com os rótulos da Caixa e o grupo Garantia; lendo, erro e a venda não
//    reconhecida; vinculou a venda, o pedido aparece;
//  - Produto: só leitura (nem botão, nem porquê, nem aviso da nota, nem Alterações) e o Cadastro;
//  - Formulário: sem CPF, e-mail, telefone, CEP e endereço; o Defeito mascarado para quem não vê o
//    dado inteiro; os arquivos; o Custo (o bloco que era do atendimento-garantia-m737.cjs);
//  - Laudo: gerar, editar, salvar, copiar e o PDF, por caso, só com quem pode mexer.
// Os componentes de verdade num DOM (jsdom), com a API e a leitura por caso falsas. Dados inventados.
require('./requerer-til.cjs')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/atendimento', pretendToBeVisual: true, virtualConsole: new VirtualConsole() })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'Blob']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (s) => ts.transpileModule(s, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText
const fonte = (nome) => fs.readFileSync(path.resolve(__dirname, '../components', nome), 'utf8')
const icones = new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
const requerer = (nome) => (nome === 'lucide-vue-next' ? icones : require(nome))

// ─── o mundo falso: a API, os avisos, as janelas e quem está logado ─────────
let M
const novoMundo = (o = {}) => { M = { chamadas: [], avisos: [], perguntas: [], janelas: [], baixados: [], copiado: null, confirma: true, erp: false, rotas: {}, ...o }; return M }
novoMundo()
const aviso = (tipo) => (t) => M.avisos.push([tipo, t])
Object.assign(globalThis, {
  ref: Vue.ref, unref: Vue.unref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  useAuthStore: () => ({ get user() { return { id: 'pessoa-1', erp: M.erp } } }),
  useToasts: () => ({ success: aviso('ok'), error: aviso('erro'), info: aviso('info'), warning: aviso('aviso') }),
  useApi: () => ({ api: async (url, op = {}) => {
    const chave = `${op.method || 'GET'} ${url}`
    M.chamadas.push([chave, op.body === undefined ? undefined : structuredClone(op.body)])
    if (!M.rotas[chave]) throw new Error(`rota inesperada: ${chave}`)
    const r = await M.rotas[chave](op)
    if (r instanceof Error) throw r
    return r
  } }),
})
window.confirm = (t) => { M.perguntas.push(t); return M.confirma }
window.prompt = () => null
window.open = () => {
  if (M.semJanela) return null
  const j = { closed: false, opener: {}, document: { title: '', body: { textContent: '' } }, location: { href: '' }, close() { this.closed = true } }
  M.janelas.push(j)
  return j
}
URL.createObjectURL = (b) => { M.baixados.push(b); return 'blob:laudo' }
URL.revokeObjectURL = () => {}
Object.defineProperty(window.navigator, 'clipboard', { value: { writeText: async (t) => { M.copiado = t } } })
const erroHttp = (status, code, message) => Object.assign(new Error(`HTTP ${status}`), { statusCode: status, status, data: { detail: { code, message } } })
// Uma resposta que só chega quando o teste manda.
const adiada = () => { let soltar; const p = new Promise((r) => { soltar = r }); return { p, soltar } }

const compilados = {}
function componente(nome) {
  if (!compilados[nome]) {
    const { descriptor, errors } = parse(fonte(`${nome}.vue`), { filename: `${nome}.vue` })
    assert.deepEqual(errors, [], nome)
    const mod = { exports: {} }
    new Function('require', 'module', 'exports', transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content))(requerer, mod, mod.exports)
    compilados[nome] = mod.exports
  }
  return compilados[nome]
}
const PECAS = ['AtendimentoGarantiaLaudo', 'AtendimentoFichaGrupo', 'AtendimentoFichaProdutos', 'AtendimentoFichaBusca']
const R = componente('AtendimentoGarantiaResumo')
const L = componente('AtendimentoGarantiaLaudo')

// ─── os dados inventados ────────────────────────────────────────────────────
const HOJE = '2026-12-15'
const CPF_VALIDO = '52998224725' // de exemplo, os dígitos conferem
let proximoId = 100
// Cada teste usa um caso novo: o que se digita no laudo fica guardado por caso.
const caso = (o = {}) => ({
  id: ++proximoId, protocolo: 'US-26-9001', recebido_em: '2026-12-14T17:16:00Z', nome: 'Pessoa Inventada', cpf: '***.111.222-**', email: 'pessoa.inventada@exemplo.com',
  telefone: '(00) 90000-1111', cep: '00000-111', endereco: 'Rua Que Não Existe, 10', reconhecida: true, nota_fiscal: '7001', nf_cliente: '7001x', produto_descricao: 'Celular Inventado',
  produto_modelo: 'MOD-1', centro_custo: 'Celular', produto_cliente: 'celular azul', data_defeito: '2026-12-05', data_defeito_texto: null, defeito: 'Não liga', queda: false, conexao: 'Tomada',
  fotos: [{ id: 'a1', nome: 'x.jpg', tipo: 'image/jpeg', papel: 'Foto do produto', url: '/api/garantias/sac/1/anexos/a1' }],
  video: { id: 'v1', nome: 'v.mp4', tipo: 'video/mp4', papel: null, url: '/api/garantias/sac/1/anexos/v1' },
  custo: null, confirmado: true, finalizado: false, encerrado_em: null, garantia_id: 77, estoque_custo: 987.65, ...o,
})
const GARANTIA = {
  garantia_id: 77, pedido: '399001', pedido_loja: '261214ABC', plataforma: 'tiktok', conta: 'Loja Inventada', nf_numero: '2596', nf_serie: '1', entrega: { data: '2026-10-06', origem: 'plataforma', origem_rotulo: 'Plataforma', em: null }, prazo_meses: 12, fim_garantia: '2027-10-06',
  hardware: { fim: '2027-01-06', dias_total: 92, dias_restantes: 22, coberto_hoje: true }, software: { fim: '2026-11-06', dias_total: 31, dias_restantes: -39, coberto_hoje: false },
  conserto: { situacao: 'tecnico', rotulo: 'No técnico · faltam 4 dias', vencido: false },
}
// Mesmo com tudo liberado (a ficha da Caixa de um admin), aqui nada se altera.
const FICHA = {
  estado: 'ficha', motivo: null, texto: null, status: null, total: null, criado_em: null, itens_resumo: null, numero: '399001', numero_loja: '261214ABC',
  cliente: { nome: 'P***a I***a', documento: '•••.111.222-••', conta: 'Loja Inventada', situacao_na_conta: 'Guardado' },
  produtos: [{ sku: 'CEL-01', nome: 'Celular Inventado', quantidade: 1, valor_total: 1300, componentes: [{ sku: 'PEL-9', nome: 'Película', quantidade: 2 }] }, { sku: 'CAPA-02', nome: 'Capa Inventada', quantidade: 1, valor_total: 10, componentes: [] }],
  totais: { itens: 2, quantidades: 2, produtos: 1310, frete: 0, ve_frete_plataforma: false, frete_plataforma: null, desconto: 0, total: 1310 },
  alteracoes: [{ id: 1, data: '14/12/2026', hora: '20:50', usuario: 'alguem', texto: 'Produto trocado' }],
  detalhes: { numero_pedido: '399001', data_venda: '01/10/2026', numero_loja_virtual: '261214ABC', origem: 'TikTok', situacao: 'Entregue' }, transportador: { logistica: 'Inventada', servico: null },
  endereco: { nome: 'P***a I***a', cep: '00000-•••', uf: 'SP', cidade: 'Cidade Inventada', bairro: 'Centro', endereco: '•••', numero: '•••', complemento: null, telefone: '•••' },
  adicionais: { guardado_em: '2026-12-14T23:50:00Z', falta: 'CPF', corrigido: [] },
  pode_alterar: true, aviso_nota: 'A nota deste pedido já saiu.', pode_incluir: true, pode_tirar: true, pode_tirar_o_unico: true, incluidos: [], estoque: { 'CEL-01': { disponivel: 7, falta: false } }, pode_alterar_cliente: true,
  garantia: GARANTIA,
}
const semFicha = (motivo, texto, garantia = null) => ({ ...FICHA, estado: 'sem_ficha', motivo, texto, numero: null, cliente: null, produtos: [], totais: null, alteracoes: [], detalhes: null, transportador: null, endereco: null, adicionais: null, estoque: null, garantia })
const SEM_VENDA = semFicha('sem_venda', 'Venda não reconhecida.')
const VAZIO = { laudo_diagnostico: null, laudo_tecnico: null, laudo_status: null, laudo_gerado_em: null, laudo_gerado_por: null, laudo_salvo_em: null, laudo_salvo_por: null, linha_do_agente: null, pode_editar: true }
const RASCUNHO = { ...VAZIO, laudo_diagnostico: 'Placa oxidada', laudo_tecnico: 'LAUDO TÉCNICO DE GARANTIA\nAparelho inventado.', laudo_status: 'rascunho', laudo_gerado_em: '2026-12-15T13:05:00Z', linha_do_agente: 'Feito pelo Agente do Atendimento em 15/12/2026 10:05' }
const SALVO = { ...RASCUNHO, laudo_status: 'salvo', laudo_salvo_em: '2026-12-15T13:10:00Z' }

// A forma do useGarantiaCaso: cada leitura é `reactive` e muda no lugar.
const leituraDe = (o = {}) => {
  const l = Object.fromEntries(['ficha', 'emails', 'laudo'].map((k) => [k, Vue.reactive({ estado: 'lendo', dados: null, erro: null })]))
  for (const [k, dados] of Object.entries(o)) Object.assign(l[k], { estado: 'ok', dados })
  return { ...l, relidos: [], reler(q) { this.relidos.push(q) } }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const esperar = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r, 0)); await Vue.nextTick() } }

async function montar({ c = caso(), leitura = leituraDe({ ficha: FICHA, laudo: VAZIO }), podeMexer = true, aba } = {}) {
  const props = Vue.reactive({ caso: c, podeMexer, hoje: HOJE })
  const emitidos = []
  const raiz = document.createElement('div')
  document.body.appendChild(raiz)
  const app = Vue.createApp({ render: () => Vue.h(R.default, {
    ...props, leitura, onFechar: () => emitidos.push(['fechar']), onAbrirAnexo: (...a) => emitidos.push(['abrir-anexo', ...a]),
    // Como a lista faz: o caso novo volta para a coluna.
    onCustoSalvo: (f) => { emitidos.push(['custo-salvo', JSON.parse(JSON.stringify(f))]); if (f.id === props.caso.id) props.caso = f },
  }) })
  const quebras = []
  app.config.warnHandler = (m) => quebras.push(m)
  app.config.errorHandler = (e) => { throw e }
  for (const n of PECAS) app.component(n, componente(n).default)
  app.mount(raiz)
  const t = {
    props, leitura, emitidos, raiz, quebras,
    um: (s) => raiz.querySelector(s), todos: (s) => [...raiz.querySelectorAll(s)], tudo: () => texto(raiz),
    async clicar(s) { const b = typeof s === 'string' ? raiz.querySelector(s) : s; assert.ok(b, `existe ${s}`); b.click(); await esperar() },
    async aba(v) { await t.clicar(`[data-aba="${v}"]`) },
    async digitar(s, v) { const i = raiz.querySelector(s); i.value = v; i.dispatchEvent(new window.Event('input')); await esperar() },
    // "rótulo valor" dentro do grupo.
    valor(rotulo) { const dt = t.todos('dt').find((x) => texto(x) === rotulo); assert.ok(dt, `a linha ${rotulo}`); return texto(dt.nextElementSibling) },
    grupos: () => t.todos('h3').map(texto),
    desmontar: () => { app.unmount(); raiz.remove() },
  }
  await esperar()
  if (aba) await t.aba(aba)
  return t
}

// ─── as abas ────────────────────────────────────────────────────────────────
async function asAbas() {
  const t = await montar()
  assert.deepEqual(t.todos('[role=tab]').map(texto), ['Pedido', 'Produto', 'Formulário', 'Laudo'])
  const escolhida = () => t.todos('[role=tab]').filter((x) => x.getAttribute('aria-selected') === 'true').map(texto)
  assert.deepEqual(escolhida(), ['Pedido'], 'abre em Pedido')
  await t.aba('formulario')
  assert.deepEqual(escolhida(), ['Formulário'])
  t.props.caso = caso()
  await esperar()
  assert.deepEqual(escolhida(), ['Pedido'], 'outro caso abre em Pedido, como a Caixa')
  assert.equal(t.um('[data-acao="fechar-resumo"]').title, 'esconder o painel')
  await t.clicar('[data-acao="fechar-resumo"]')
  assert.deepEqual(t.emitidos, [['fechar']])
  assert.deepEqual(t.quebras, [], 'sem aviso do Vue')
  assert.deepEqual(M.chamadas, [], 'abrir não chama rota: a leitura é a do caso')
  t.desmontar()
}

// ─── Pedido ─────────────────────────────────────────────────────────────────
async function doPedido() {
  const t = await montar()
  assert.deepEqual(t.grupos(), ['Dados do cliente', 'Endereço de entrega', 'Transportador', 'Detalhes da venda', 'Garantia'])
  for (const [r, v] of Object.entries({ 'Cliente': 'P***a I***a', 'CPF/CNPJ': '•••.111.222-••', 'CEP': '00000-•••', 'Complemento': '—', 'Logística': 'Inventada', 'Serviço': '—', 'Número do pedido': '399001', 'Situação': 'Entregue',
    'Prazo': '12 meses, até 06/10/2027', 'Hardware': 'faltam 22 dias (até 06/01/2027)', 'Software': 'vencido (até 06/11/2026)', 'Entregue em': '06/10/2026', 'Nota fiscal': '2596', 'Conserto': 'No técnico · faltam 4 dias' })) assert.equal(t.valor(r), v, r)
  assert.doesNotMatch(t.tudo(), /Alterar cliente|Comprador guardado|O que falta/)
  assert.equal(t.todos('[data-resumo-pedido] button, [data-resumo-pedido] input').length, 0, 'só leitura')
  // Os rótulos são os da Caixa, na mesma ordem.
  const daCaixa = /const grupos = computed[\s\S]*?\n\}\)/.exec(fonte('AtendimentoPedido.vue'))[0].split("titulo: 'Dados adicionais'")[0]
  assert.deepEqual(R.gruposDoPedido(FICHA).flatMap((g) => g.campos.map((c) => c.rotulo)), [...daCaixa.matchAll(/rotulo: '([^']+)'/g)].map((m) => m[1]))
  // As contas do prazo, nas pontas.
  const p = (dias_restantes, coberto_hoje = true) => R.prazoDaPeca({ fim: '2026-12-20', dias_total: 90, dias_restantes, coberto_hoje })
  assert.deepEqual([p(2), p(1), p(0), p(0, false)], ['faltam 2 dias (até 20/12/2026)', 'falta 1 dia (até 20/12/2026)', 'vence hoje (até 20/12/2026)', 'vencido (até 20/12/2026)'])
  assert.deepEqual([R.prazoDaPeca(null), R.prazoDaVenda({ prazo_meses: 1, fim_garantia: null }), R.prazoDaVenda({ prazo_meses: null, fim_garantia: null }), R.prazoDaVenda({ prazo_meses: 0, fim_garantia: null })], ['', '1 mês', '', 'sem garantia'])
  // Lendo, erro, sem acesso; o pedido que o sistema não achou ainda mostra a Garantia.
  Object.assign(t.leitura.ficha, { estado: 'lendo', dados: null, erro: null })
  await esperar()
  assert.equal(texto(t.um('[data-ficha-estado]')), 'Carregando…')
  Object.assign(t.leitura.ficha, { estado: 'erro', dados: null, erro: 'quebrou' })
  await esperar()
  assert.equal(texto(t.um('[data-ficha-estado]')), 'Não foi possível ler agora.')
  Object.assign(t.leitura.ficha, { estado: 'ok', dados: semFicha('fora_do_sistema', 'Pedido ainda não chegou ao sistema.', GARANTIA), erro: null })
  await esperar()
  assert.equal(texto(t.um('[data-ficha-estado]')), 'Pedido ainda não chegou ao sistema.')
  assert.deepEqual(t.grupos(), ['Garantia'])
  t.desmontar()
}

async function semVenda() {
  const c = caso({ reconhecida: false, garantia_id: null, produto_cliente: 'celular azul', produto_modelo: null, centro_custo: null })
  const t = await montar({ c, leitura: leituraDe({ ficha: SEM_VENDA, laudo: VAZIO }) })
  const bloco = t.um('[data-sem-venda]')
  assert.match(bloco.innerHTML, /class="[^"]*text-red-600[^"]*">Venda não reconhecida</)
  assert.match(texto(bloco), /A NF e o CPF do formulário não acharam a venda\. Use Vincular venda, em cima, e o pedido aparece aqui\.$/)
  assert.deepEqual(t.grupos(), [])
  await t.aba('produto')
  assert.deepEqual(t.todos('[data-sem-venda] p').map(texto), ['Venda não reconhecida', 'o cliente escreveu: celular azul'])
  // Vinculou: a leitura por caso relê a ficha e o pedido aparece, sem recarregar a tela.
  t.props.caso = { ...c, reconhecida: true, garantia_id: 77 }
  Object.assign(t.leitura.ficha, { estado: 'ok', dados: FICHA, erro: null })
  await esperar()
  assert.equal(t.um('[data-sem-venda]'), null)
  assert.ok(t.um('[data-ficha-produtos]'), 'fica na aba em que estava')
  await t.aba('pedido')
  assert.equal(t.valor('Número do pedido'), '399001')
  t.desmontar()
}

// ─── Produto ────────────────────────────────────────────────────────────────
async function doProduto() {
  const t = await montar({ aba: 'produto' })
  assert.deepEqual(t.grupos(), ['Itens do pedido de venda', 'Totais', 'Cadastro'])
  assert.equal(t.todos('[data-resumo-produto] button').length, 0, 'sem botões, mesmo com a ficha liberada')
  assert.doesNotMatch(t.tudo(), /Alterar|Incluir|estoque|Alterações|Produto trocado|A nota deste pedido/)
  assert.equal(t.todos('[data-ficha-produto]').length, 2)
  assert.equal(t.valor('Modelo'), 'MOD-1')
  assert.equal(t.valor('Centro de custo'), 'Celular')
  assert.doesNotMatch(t.raiz.innerHTML, /987[.,]65/, 'o custo do Estoque nunca aqui')
  Object.assign(t.leitura.ficha, { estado: 'ok', dados: { ...FICHA, pode_alterar: false, motivo: 'A nota já saiu: não dá para alterar.' }, erro: null })
  await esperar()
  assert.doesNotMatch(t.tudo(), /não dá para alterar/, 'sem a frase do porquê')
  t.desmontar()
}

// ─── Formulário ─────────────────────────────────────────────────────────────
async function doFormulario() {
  let t = await montar({ aba: 'formulario', c: caso({ data_defeito: '2026-11-01' }) })
  assert.deepEqual(t.todos('dt').map(texto), ['Protocolo', 'Recebido em', 'Nota fiscal (cliente)', 'Produto (cliente)', 'Data do defeito', 'Prazo', 'Queda', 'Conexão'])
  for (const [r, v] of Object.entries({ 'Protocolo': 'US-26-9001', 'Recebido em': '14/12/2026 14:16', 'Nota fiscal (cliente)': '7001x', 'Produto (cliente)': 'celular azul', 'Data do defeito': '01/11/2026', 'Prazo': 'vencido há 14 dias', 'Queda': 'Não', 'Conexão': 'Tomada' })) assert.equal(t.valor(r), v, r)
  const prazo = () => t.todos('dt').find((x) => texto(x) === 'Prazo').nextElementSibling.className
  assert.match(prazo(), /text-red-600/)
  assert.deepEqual(t.grupos(), ['Formulário', 'Defeito', 'Arquivos', 'Atendimento'])
  const html = t.raiz.innerHTML
  for (const pessoal of ['***.111.222-**', 'pessoa.inventada@exemplo.com', '(00) 90000-1111', '00000-111', 'Rua Que Não Existe', '987']) assert.ok(!html.includes(pessoal), `não mostra ${pessoal}`)
  assert.equal(texto(t.um('[data-finalizado]')), 'Não')
  assert.deepEqual(t.todos('[data-arquivo]').map(texto), ['Foto do produto', 'v.mp4'])
  for (const b of t.todos('[data-arquivo]')) await t.clicar(b)
  assert.deepEqual(t.emitidos, [['abrir-anexo', '/api/garantias/sac/1/anexos/a1', 'Foto do produto'], ['abrir-anexo', '/api/garantias/sac/1/anexos/v1', 'v.mp4']])
  t.props.caso = { ...t.props.caso, data_defeito: '2026-12-10', finalizado: true, encerrado_em: '2026-12-12T15:00:00Z' }
  await esperar()
  assert.equal(t.valor('Prazo'), 'resolvido em 2 dias')
  assert.doesNotMatch(prazo(), /text-red-600/)
  assert.equal(texto(t.um('[data-finalizado]')), 'Sim')
  t.desmontar()
  // Só o `erp` da pessoa abre o Defeito inteiro.
  const defeito = `Não liga. Meu CPF é ${CPF_VALIDO}, e-mail maria.inventada@exemplo.com`
  for (const [erp, esperado] of [[false, 'Não liga. Meu CPF é •••.•••.•••-••, e-mail mar•••@exemplo.com'], [true, defeito]]) {
    M.erp = erp
    t = await montar({ aba: 'formulario', c: caso({ defeito }) })
    assert.equal(texto(t.um('[data-defeito]')), esperado, `erp ${erp}`)
    t.desmontar()
  }
  // Os outros campos que o cliente escreveu no site seguem a mesma regra; o número da NF fica.
  const livres = { nf_cliente: CPF_VALIDO, produto_cliente: 'A17, meu zap (11) 98888-7777', data_defeito: null, data_defeito_texto: 'ontem, liga 98888-7777', conexao: 'ana@exemplo.com' }
  for (const [erp, esperado] of [[false, ['•••.•••.•••-••', 'A17, meu zap •••', 'ontem, liga •••', 'a•••@exemplo.com']], [true, Object.values(livres).filter(Boolean)]]) {
    M.erp = erp
    t = await montar({ aba: 'formulario', c: caso(livres) })
    assert.deepEqual(['Nota fiscal (cliente)', 'Produto (cliente)', 'Data do defeito', 'Conexão'].map(t.valor), esperado, `erp ${erp}`)
    t.desmontar()
  }
  M.erp = false
  t = await montar({ aba: 'produto', c: caso({ reconhecida: false, produto_cliente: 'A17, zap 98888-7777' }), leitura: leituraDe({ ficha: SEM_VENDA, laudo: VAZIO }) })
  assert.match(t.tudo(), /o cliente escreveu: A17, zap •••$/)
  t.desmontar()
  t = await montar({ aba: 'formulario', c: caso({ nf_cliente: '00002444' }) })
  assert.equal(t.valor('Nota fiscal (cliente)'), '00002444')
  t.desmontar()
  t = await montar({ aba: 'formulario', c: caso({ defeito: null, fotos: [], video: null }) })
  assert.equal(texto(t.um('[data-defeito]')), '—')
  assert.equal(t.todos('[data-arquivo]').length, 0)
  t.desmontar()
}

function daMascara() {
  const { semDadoPessoal } = require('~/lib/dadoPessoal')
  const casos = {
    'CPF 529.982.247-25.': 'CPF •••.•••.•••-••.', '529 982 247 25': '•••.•••.•••-••', '529982247-25': '•••.•••.•••-••', [CPF_VALIDO]: '•••.•••.•••-••',
    'zap (11) 98888-7777 ou 1134225566': 'zap ••• ou •••', '+55 11 98888 7777': '•••', '5511988887777': '•••', 'fone:11 9 8888-7777': 'fone:•••', '11988887777': '•••', '98888-7777': '•••', '3422-5566': '•••', '(011)98888-7777': '•••',
    'CEP 12345-678': 'CEP 12345-•••', 'cep: 12345678': 'cep: 12345-•••', '12.345-678': '12345-•••', 'moro no 12345 678, casa': 'moro no 12345-•••, casa',
    'maria.silva@exemplo.com.br': 'mar•••@exemplo.com.br', 'ana@exemplo.com': 'a•••@exemplo.com', 'joão.souza@exemplo.com': 'joã•••@exemplo.com',
    // Do jeito que a pessoa digita: barra, vírgula, traço longo, espaço dos dois lados, parêntese.
    '529.982.247/25': '•••.•••.•••-••', '529.982.247–25': '•••.•••.•••-••', '529,982,247-25': '•••.•••.•••-••', '529.982.24725': '•••.•••.•••-••',
    '(11) 98888 - 7777': '•••', '3422 - 5566': '•••', '98888–7777': '•••', '(98888-7777)': '(•••)', '9888-87777': '•••', '11 98888 77 77': '•••', '11 988 887 777': '•••', '(+5511988887777)': '•••', '34225566': '•••',
    '12345–678': '12345-•••', 'CEP 12.345.678': 'CEP 12345-•••', 'maria.silva @exemplo.com': 'mar•••@exemplo.com', 'maria arroba exemplo.com': 'mar•••@exemplo.com',
    // O que não é dado pessoal fica.
    'Não liga desde 05/12/2026, 110-220V, 5000 mAh, IMEI 356789012345678': 'Não liga desde 05/12/2026, 110-220V, 5000 mAh, IMEI 356789012345678',
    ...Object.fromEntries(['A17 Pro Max 12.128 256GB', '12.512 220V', '1500-1700W', '05/12/2026 1430', '2024-2025', '05122026', 'pedido 12345678', 'NF 00002444', 'NF 000.002.444 10/12/2026', 'IMEI 3567 8901 2345 678', 'R$ 1.299,90',
      '2000012345678901', '577261214900123456', '702-1234567-1234567', '114-9876543-1234567', 'US-26-0001'].map((x) => [x, x])),
    'Uranyx A17 Pro Max 12.128, NF 2444, pedido 399001': 'Uranyx A17 Pro Max 12.128, NF 2444, pedido 399001', 'Linha 1\nLinha 2': 'Linha 1\nLinha 2', '': '',
  }
  for (const [entra, sai] of Object.entries(casos)) assert.equal(semDadoPessoal(entra), sai, entra)
  assert.equal(semDadoPessoal(null), '')
}

// ─── o Custo (veio do atendimento-garantia-m737.cjs) ────────────────────────
async function doCusto() {
  const c = caso()
  const rota = `PUT /api/garantias/sac/${c.id}/custo`
  novoMundo({ rotas: { [rota]: (op) => ({ id: c.id, custo: op.body.custo, no_reembolso: true }) } })
  const t = await montar({ c, aba: 'formulario' })
  const campo = () => t.um('[data-campo-custo]')
  const salvar = async (v) => { await t.digitar('[data-campo-custo]', v); campo().dispatchEvent(new window.Event('blur')); await esperar() }
  await salvar('1,555')
  assert.deepEqual(M.chamadas, [], 'custo inválido não vai à API')
  assert.match(texto(t.um('[data-custo-erro]')), /Custo inválido/)
  assert.equal(campo().value, '1,555', 'o digitado fica para corrigir')
  await salvar('150,50')
  assert.deepEqual(M.chamadas, [[rota, { custo: 150.5 }]])
  assert.deepEqual(t.emitidos.map(([e, f]) => [e, f.id, f.custo]), [['custo-salvo', c.id, 150.5]], 'a lista recebe o caso com o custo')
  assert.equal(campo().value, '150,5')
  assert.equal(t.um('[data-custo-erro]'), null)
  await salvar('150,5')
  assert.equal(M.chamadas.length, 1, 'o mesmo valor não grava de novo')
  await salvar('')
  assert.deepEqual(M.chamadas.at(-1), [rota, { custo: null }], 'vazio apaga')
  // Enter sai do campo: grava uma vez só.
  campo().focus()
  await t.digitar('[data-campo-custo]', '90')
  campo().dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
  await esperar()
  assert.deepEqual(M.chamadas.slice(2), [[rota, { custo: 90 }]])
  // A recusa: o erro na tela e o digitado no campo; a resposta atrasada é do caso que pediu.
  M.rotas[rota] = () => erroHttp(409, 'x_teste', 'O reembolso deste pedido já foi pago.')
  await salvar('91')
  assert.equal(texto(t.um('[data-custo-erro]')), 'O reembolso deste pedido já foi pago.')
  const espera = adiada()
  M.rotas[rota] = () => espera.p
  await salvar('92')
  assert.equal(campo().disabled, true, 'salvando')
  const ate = M.chamadas.length
  campo().dispatchEvent(new window.Event('blur'))
  await esperar()
  assert.equal(M.chamadas.length, ate, 'travar o campo tira o foco dele: não grava duas vezes')
  const outro = caso({ custo: 10 })
  t.props.caso = outro
  await esperar()
  await t.aba('formulario')
  assert.equal(campo().value, '10')
  assert.equal(campo().disabled, false)
  espera.soltar({ custo: 92 })
  await esperar()
  assert.deepEqual([t.emitidos.at(-1)[1].id, t.emitidos.at(-1)[1].custo], [c.id, 92])
  assert.equal(campo().value, '10', 'o outro caso não muda')
  // Saiu do campo clicando em outro caso e não salvou: a frase aparece no aviso da tela.
  const falha = adiada()
  M.rotas[`PUT /api/garantias/sac/${outro.id}/custo`] = () => falha.p
  M.avisos = []
  await salvar('11')
  t.props.caso = caso()
  await esperar()
  falha.soltar(erroHttp(409, 'x_teste', 'O reembolso deste pedido já foi pago.'))
  await esperar()
  assert.deepEqual(M.avisos, [['erro', 'US-26-9001: O reembolso deste pedido já foi pago.']])
  t.desmontar()
  // Salvou com o caso já fechado (o voltar do celular): a lista recebe quando ele abre de novo, uma
  // vez só, e só se ela ainda não trouxe outro valor.
  for (const [naLista, recebe] of [[5, [[7]]], [8, []]]) {
    const fechado = caso({ custo: 5 })
    const demora = adiada()
    M.rotas[`PUT /api/garantias/sac/${fechado.id}/custo`] = () => demora.p
    const antes = await montar({ c: fechado, aba: 'formulario' })
    await antes.digitar('[data-campo-custo]', '7')
    antes.um('[data-campo-custo]').dispatchEvent(new window.Event('blur'))
    antes.desmontar()
    demora.soltar({ custo: 7 })
    await esperar()
    for (const esperado of [recebe, []]) {
      const depois = await montar({ c: { ...fechado, custo: naLista }, aba: 'formulario' })
      assert.deepEqual(depois.emitidos.map(([, f]) => [f.custo]), esperado)
      depois.desmontar()
    }
  }
  // Quem não mexe: o campo travado.
  const so = await montar({ aba: 'formulario', podeMexer: false })
  assert.equal(so.um('[data-campo-custo]').disabled, true)
  so.desmontar()
}

// ─── Laudo ──────────────────────────────────────────────────────────────────
const GERAR = '[data-acao="gerar-laudo"]'
const SALVAR = '[data-acao="salvar-laudo"]'
const PDF = '[data-acao="pdf-laudo"]'
const COPIAR = '[data-acao="copiar-laudo"]'
const DIAG = '[data-laudo-diagnostico]'
const TEXTO = '[data-laudo-texto]'

async function doLaudo() {
  const c = caso()
  const base = `/api/garantias/sac/${c.id}/laudo`
  const espera = adiada()
  novoMundo({ rotas: { [`POST ${base}/gerar`]: () => espera.p, [`PUT ${base}`]: (op) => ({ ...SALVO, laudo_diagnostico: op.body.laudo_diagnostico, laudo_tecnico: op.body.laudo_tecnico }) } })
  const t = await montar({ c, aba: 'laudo' })
  // Sem laudo: o diagnóstico, a ajuda e a frase.
  assert.equal(texto(t.um('[data-sem-laudo]')), 'Escreva o diagnóstico e clique em Pedir laudo ao Agente, ou escreva o laudo aqui.')
  assert.match(t.tudo(), /O que foi encontrado no aparelho/)
  assert.equal(t.um(TEXTO).value, '')
  assert.deepEqual(t.todos(`${COPIAR}, ${PDF}, ${SALVAR}`).map((b) => [texto(b), b.disabled]), [['Salvar', true]], 'dá para escrever à mão; sem texto, nada a salvar')
  assert.equal(t.um(GERAR).disabled, true, 'sem diagnóstico não pede')
  await t.digitar(DIAG, ' Placa oxidada ')
  // Dois cliques seguidos: um pedido só.
  t.um(GERAR).click()
  t.um(GERAR).click()
  await esperar()
  assert.deepEqual(M.chamadas, [[`POST ${base}/gerar`, { laudo_diagnostico: 'Placa oxidada', substituir: false }]])
  assert.deepEqual(M.perguntas, [], 'sem texto não pergunta')
  assert.equal(texto(t.um(GERAR)), 'gerando…')
  assert.equal(t.um(GERAR).disabled, true)
  assert.equal(t.um(DIAG).disabled, true)
  // Troca de aba, de caso e volta: segue "gerando…"; a resposta cai no caso que pediu.
  const outro = caso()
  t.props.caso = outro
  Object.assign(t.leitura.laudo, { estado: 'ok', dados: { ...VAZIO }, erro: null })
  await esperar()
  await t.aba('laudo')
  assert.equal(texto(t.um(GERAR)), 'Pedir laudo ao Agente')
  assert.equal(t.um(DIAG).value, '', 'o digitado é de cada caso')
  await t.digitar(DIAG, 'Outro defeito')
  espera.soltar(RASCUNHO)
  await esperar()
  assert.equal(t.um(TEXTO).value, '', 'o laudo do outro caso não aparece aqui')
  assert.equal(t.um(DIAG).value, 'Outro defeito')
  t.props.caso = c
  Object.assign(t.leitura.laudo, { estado: 'ok', dados: { ...RASCUNHO }, erro: null })
  await esperar()
  await t.aba('laudo')
  assert.equal(t.um(TEXTO).value, RASCUNHO.laudo_tecnico)
  assert.equal(texto(t.um('[data-laudo-status]')), 'Rascunho')
  assert.equal(texto(t.um('[data-laudo-agente]')), 'Feito pelo Agente do Atendimento em 15/12/2026 10:05')
  assert.deepEqual(t.todos(`${COPIAR}, ${PDF}, ${SALVAR}`).map(texto), ['Copiar', 'PDF', 'Salvar'])
  // Rascunho: o PDF espera o Salvar.
  assert.equal(t.um(PDF).disabled, true)
  assert.equal(t.um(PDF).title, 'Salve o laudo primeiro')
  await t.digitar(TEXTO, 'LAUDO corrigido')
  await t.clicar(COPIAR)
  assert.equal(M.copiado, 'LAUDO corrigido')
  assert.deepEqual(M.avisos, [['ok', 'Laudo copiado']])
  t.um(SALVAR).click()
  t.um(SALVAR).click()
  await esperar()
  assert.deepEqual(M.chamadas.slice(1), [[`PUT ${base}`, { laudo_diagnostico: 'Placa oxidada', laudo_tecnico: 'LAUDO corrigido', salvar: true, visto: { laudo_tecnico: RASCUNHO.laudo_tecnico, laudo_diagnostico: 'Placa oxidada' } }]])
  assert.equal(texto(t.um('[data-laudo-status]')), 'Salvo')
  assert.equal(t.um(SALVAR).disabled, true, 'nada a salvar')
  assert.deepEqual(t.leitura.relidos, ['laudo', 'laudo'], 'gerou e salvou: acende o Laudo do Imprimir')
  // Mudou o texto depois de salvo: volta a Rascunho na tela e o PDF apaga.
  assert.equal(t.um(PDF).disabled, false)
  await t.digitar(TEXTO, 'LAUDO corrigido 2')
  assert.equal(texto(t.um('[data-laudo-status]')), 'Rascunho')
  assert.equal(t.um(PDF).disabled, true)
  await t.digitar(TEXTO, 'LAUDO corrigido')
  assert.equal(t.um(PDF).disabled, false)
  assert.deepEqual(t.quebras, [])
  t.desmontar()
}

async function pedirDeNovo() {
  const c = caso()
  const rota = `POST /api/garantias/sac/${c.id}/laudo/gerar`
  const ler = `GET /api/garantias/sac/${c.id}/laudo`
  let noServidor = SALVO
  novoMundo({ confirma: false, rotas: { [ler]: () => noServidor, [rota]: () => ({ ...RASCUNHO, laudo_tecnico: 'Laudo novo' }) } })
  const t = await montar({ c, aba: 'laudo', leitura: leituraDe({ ficha: FICHA, laudo: SALVO }) })
  await t.clicar(GERAR)
  assert.equal(M.perguntas.length, 1)
  assert.match(M.perguntas[0], /já está salvo\..*volta a Rascunho/)
  assert.deepEqual(M.chamadas, [], 'sem o sim, não pede')
  M.confirma = true
  await t.clicar(GERAR)
  assert.deepEqual(M.chamadas, [[ler, undefined], [rota, { laudo_diagnostico: 'Placa oxidada', substituir: true }]])
  noServidor = { ...RASCUNHO, laudo_tecnico: 'Laudo novo' }
  assert.equal(t.um(TEXTO).value, 'Laudo novo')
  assert.equal(texto(t.um('[data-laudo-status]')), 'Rascunho')
  // O texto ainda não salvo também pergunta; com o sim, vem outro (sem `substituir`, o servidor devolve o mesmo).
  await t.digitar(TEXTO, 'Mexi no texto')
  M.confirma = false
  await t.clicar(GERAR)
  assert.match(M.perguntas.at(-1), /ainda não foi salvo/)
  assert.doesNotMatch(M.perguntas.at(-1), /volta a Rascunho/)
  assert.equal(t.um(TEXTO).value, 'Mexi no texto')
  assert.equal(M.chamadas.length, 2)
  // As recusas do servidor: a frase dele, o digitado fica e o laudo é relido.
  M.confirma = true
  for (const [status, code, frase] of [[409, 'teto_do_dia', 'O Agente chegou ao teto de hoje.'], [429, 'muitos_pedidos', 'Espere alguns minutos.'], [403, 'outro_codigo', 'Este caso é de outra loja.'], [409, 'laudo_salvo', 'Outra pessoa já salvou o laudo.']]) {
    M.rotas[rota] = () => erroHttp(status, code, frase)
    await t.clicar(GERAR)
    assert.equal(texto(t.um('[data-laudo-erro]')), frase)
    assert.equal(texto(t.um(GERAR)), 'Pedir laudo ao Agente', 'dá para tentar de novo')
    assert.equal(t.um(TEXTO).value, 'Mexi no texto')
  }
  assert.equal(M.chamadas.at(-1)[1].substituir, true)
  // Um colega salvou depois que esta tela leu: não troca o dele; quem viu o dele pode trocar.
  const gerou = () => M.chamadas.filter(([r]) => r === rota).length
  const ate = gerou()
  noServidor = SALVO
  await t.clicar(GERAR)
  assert.equal(gerou(), ate, 'não pede outro por cima do laudo do colega')
  assert.equal(texto(t.um('[data-laudo-erro]')), 'Um colega acabou de salvar o laudo deste caso. Confira o texto antes de pedir outro.')
  assert.equal(t.leitura.relidos.at(-1), 'laudo', 'relê: o do colega aparece')
  Object.assign(t.leitura.laudo, { estado: 'ok', dados: { ...SALVO }, erro: null })
  await esperar()
  await t.clicar(GERAR)
  assert.equal(gerou(), ate + 1, 'depois de saber que está salvo, substitui')
  // Os dois salvos, mas o do servidor é mais novo: o mesmo.
  noServidor = { ...SALVO, laudo_salvo_em: '2026-12-15T13:30:00Z' }
  await t.clicar(GERAR)
  assert.equal(gerou(), ate + 1)
  // O colega só pediu outro e não salvou: é rascunho, pode trocar.
  noServidor = RASCUNHO
  await t.clicar(GERAR)
  assert.equal(gerou(), ate + 2)
  noServidor = SALVO
  M.rotas[rota] = () => new Error('rede')
  await t.clicar(GERAR)
  assert.match(texto(t.um('[data-laudo-erro]')), /^O Agente não conseguiu fazer o laudo: sem conexão/)
  t.desmontar()
}

async function doPdf() {
  const c = caso()
  const rota = `GET /api/garantias/sac/${c.id}/pdf?partes=laudo`
  const pdf = new window.Blob(['%PDF'], { type: 'application/pdf' })
  const abrir = async () => { const t = await montar({ c, aba: 'laudo', leitura: leituraDe({ ficha: FICHA, laudo: SALVO }), podeMexer: false }); await t.clicar(PDF); return t }
  novoMundo({ rotas: { [rota]: (op) => { assert.equal(op.responseType, 'blob'); assert.equal(M.janelas.length, M.semJanela ? 0 : 1, 'a aba abre no clique, antes do PDF'); return pdf } } })
  let t = await abrir()
  assert.equal(M.janelas[0].location.href, 'blob:laudo')
  assert.equal(M.janelas[0].opener, null)
  assert.equal(M.baixados[0], pdf)
  t.desmontar()
  // Fechou a aba antes de chegar: desistiu. Sem aba (bloqueador): baixa com o nome do caso.
  novoMundo({ rotas: { [rota]: () => { M.janelas[0].closed = true; return pdf } } })
  t = await abrir()
  assert.equal(M.janelas[0].location.href, '')
  t.desmontar()
  novoMundo({ semJanela: true, rotas: { [rota]: () => pdf } })
  const baixou = []
  const original = window.HTMLAnchorElement.prototype.click
  window.HTMLAnchorElement.prototype.click = function () { baixou.push(this.download) }
  t = await abrir()
  window.HTMLAnchorElement.prototype.click = original
  assert.deepEqual(baixou, ['garantia_US-26-9001_laudo.pdf'])
  t.desmontar()
  // O erro vem como Blob: fecha a aba e mostra a frase do servidor.
  const corpo = new window.Blob(['x'])
  corpo.text = async () => JSON.stringify({ detail: { code: 'sem_laudo', message: 'Este caso ainda não tem laudo salvo.' } })
  novoMundo({ rotas: { [rota]: () => Object.assign(new Error('409'), { status: 409, data: corpo }) } })
  t = await abrir()
  assert.equal(M.janelas[0].closed, true)
  assert.equal(texto(t.um('[data-laudo-erro]')), 'Este caso ainda não tem laudo salvo.')
  assert.equal(t.um(PDF).disabled, false)
  t.desmontar()
}

async function quemSoLe() {
  novoMundo()
  let t = await montar({ aba: 'laudo', podeMexer: false, leitura: leituraDe({ ficha: FICHA, laudo: SALVO }) })
  assert.equal(t.um(GERAR), null)
  assert.equal(t.um(SALVAR), null)
  assert.ok(t.um(DIAG).readOnly && t.um(TEXTO).readOnly)
  assert.deepEqual(t.todos(`${COPIAR}, ${PDF}`).map((b) => [texto(b), b.disabled]), [['Copiar', false], ['PDF', false]], 'Copiar e PDF ficam')
  t.desmontar()
  // O servidor também manda: sem `pode_editar`, o mesmo.
  t = await montar({ aba: 'laudo', leitura: leituraDe({ ficha: FICHA, laudo: { ...VAZIO, pode_editar: false } }) })
  assert.equal(t.um(GERAR), null)
  assert.equal(texto(t.um('[data-sem-laudo]')), 'Este caso ainda não tem laudo.')
  assert.equal(t.um(TEXTO), null, 'quem só lê não ganha o campo')
  assert.equal(t.um(SALVAR), null)
  t.desmontar()
  // Lendo, erro e sem acesso.
  t = await montar({ aba: 'laudo', leitura: leituraDe({ ficha: FICHA }) })
  assert.equal(texto(t.um('[data-resumo-laudo]')), 'Carregando…')
  Object.assign(t.leitura.laudo, { estado: 'erro', dados: null, erro: 'x' })
  await esperar()
  assert.equal(texto(t.um('[data-resumo-laudo]')), 'Não foi possível ler agora.')
  Object.assign(t.leitura.laudo, { estado: 'sem_acesso', dados: null, erro: 'Sem acesso ao laudo.' })
  await esperar()
  assert.equal(texto(t.um('[data-resumo-laudo]')), 'Sem acesso ao laudo.')
  // Perdeu o acesso com o laudo já na tela: ele sai. Um erro de leitura, não.
  Object.assign(t.leitura.laudo, { estado: 'ok', dados: SALVO, erro: null })
  await esperar()
  Object.assign(t.leitura.laudo, { estado: 'erro', dados: null })
  await esperar()
  assert.ok(t.um(TEXTO))
  assert.equal(texto(t.um('[data-laudo-estado]')), 'Não foi possível ler agora.')
  Object.assign(t.leitura.laudo, { estado: 'sem_acesso', dados: null, erro: 'Sem acesso ao laudo.' })
  await esperar()
  assert.equal(texto(t.um('[data-resumo-laudo]')), 'Sem acesso ao laudo.')
  t.desmontar()
}

// Um colega mexe no mesmo laudo: o texto velho nunca grava por cima sem perguntar.
async function oColegaSalvou() {
  const c = caso()
  const rota = `PUT /api/garantias/sac/${c.id}/laudo`
  novoMundo({ confirma: false, rotas: { [rota]: (op) => ({ ...SALVO, laudo_tecnico: op.body.laudo_tecnico }) } })
  const leitura = leituraDe({ ficha: FICHA, laudo: SALVO })
  let t = await montar({ c, aba: 'laudo', leitura })
  const doColega = async (txt, diag = SALVO.laudo_diagnostico) => { Object.assign(leitura.laudo, { estado: 'ok', dados: { ...SALVO, laudo_diagnostico: diag, laudo_tecnico: txt }, erro: null }); await esperar() }
  // Digitou e desfez: não é rascunho, o novo aparece.
  await t.digitar(TEXTO, SALVO.laudo_tecnico + 'x')
  await t.digitar(TEXTO, SALVO.laudo_tecnico)
  await t.digitar(DIAG, 'Placa oxidada e')
  await t.digitar(DIAG, 'Placa oxidada')
  await doColega('Laudo do colega', 'Diagnóstico do colega')
  assert.equal(t.um(DIAG).value, 'Diagnóstico do colega')
  assert.equal(t.um(TEXTO).value, 'Laudo do colega')
  assert.equal(texto(t.um('[data-laudo-status]')), 'Salvo')
  assert.equal(t.um('[data-laudo-mudou]'), null)
  // Digitou, saiu do caso e o colega salvou: avisa, pergunta antes de gravar e deixa ver o novo.
  await t.digitar(TEXTO, 'O meu texto')
  t.desmontar()
  await doColega('Laudo do colega 2')
  t = await montar({ c, aba: 'laudo', leitura })
  assert.equal(t.um(TEXTO).value, 'O meu texto')
  assert.match(texto(t.um('[data-laudo-mudou]')), /^Este laudo mudou depois que você começou a escrever\. ficar com o novo$/)
  assert.equal(t.um('[data-do-colega="texto"]').textContent, 'Laudo do colega 2', 'o do colega ao lado do meu')
  assert.equal(t.um('[data-do-colega="diagnostico"]'), null)
  await t.digitar(TEXTO, 'O meu texto, mais um pouco')
  assert.ok(t.um('[data-laudo-mudou]'), 'continuar digitando não apaga o aviso')
  await t.clicar(SALVAR)
  assert.match(M.perguntas.at(-1), /mudou depois que você começou a escrever\. Salvar o seu por cima\?$/)
  assert.deepEqual(M.chamadas, [])
  await t.clicar('[data-acao="ver-laudo-novo"]')
  assert.equal(t.um(TEXTO).value, 'Laudo do colega 2')
  assert.equal(t.um('[data-laudo-mudou]'), null)
  // O colega salvou o mesmo que a pessoa digitou: não há o que avisar.
  await t.digitar(TEXTO, 'Igual')
  await doColega('Igual')
  assert.equal(t.um('[data-laudo-mudou]'), null)
  assert.equal(texto(t.um('[data-laudo-status]')), 'Salvo')
  // Com o sim, grava o da pessoa; sem ninguém ter mexido, não pergunta.
  await t.digitar(TEXTO, 'O meu texto')
  await doColega('Laudo do colega 3')
  M.confirma = true
  await t.clicar(SALVAR)
  assert.equal(M.chamadas.at(-1)[1].laudo_tecnico, 'O meu texto')
  assert.equal(M.perguntas.length, 2)
  await t.digitar(TEXTO, 'O meu texto 2')
  await t.clicar(SALVAR)
  assert.equal(M.perguntas.length, 2)
  t.desmontar()
}

// O colega salvou e esta tela não releu: o servidor recusa (laudo_mudou), o dele aparece, e gravar por
// cima pergunta. O que a pessoa escreveu fica.
async function oBancoMudou() {
  const c = caso()
  const base = `/api/garantias/sac/${c.id}/laudo`
  let banco = { ...SALVO }
  // O contrato do PUT: com o `visto` diferente do banco, 409 e nada gravado.
  const gravar = (op) => {
    const { visto, laudo_tecnico: texto, laudo_diagnostico: diagnostico } = op.body
    if (visto.laudo_tecnico !== banco.laudo_tecnico || visto.laudo_diagnostico !== banco.laudo_diagnostico) return erroHttp(409, 'laudo_mudou', 'Este laudo mudou enquanto você escrevia.')
    return (banco = { ...banco, laudo_tecnico: texto, laudo_diagnostico: diagnostico })
  }
  novoMundo({ confirma: false, rotas: { [`PUT ${base}`]: gravar, [`GET ${base}`]: () => banco } })
  const t = await montar({ c, aba: 'laudo', leitura: leituraDe({ ficha: FICHA, laudo: SALVO }) })
  const puts = () => M.chamadas.filter(([k]) => k.startsWith('PUT')).map(([, b]) => b)
  await t.digitar(TEXTO, 'O meu texto')
  banco = { ...SALVO, laudo_tecnico: 'Laudo do colega', laudo_diagnostico: 'Diagnóstico do colega' }
  await t.clicar(SALVAR)
  assert.deepEqual(puts()[0].visto, { laudo_tecnico: SALVO.laudo_tecnico, laudo_diagnostico: 'Placa oxidada' })
  assert.equal(banco.laudo_tecnico, 'Laudo do colega', 'nada gravado')
  assert.equal(texto(t.um('[data-laudo-erro]')), 'Este laudo mudou enquanto você escrevia. O que você escreveu continua aqui. Confira o do colega e salve de novo.')
  assert.equal(t.um(TEXTO).value, 'O meu texto')
  assert.equal(t.um('[data-do-colega="texto"]').textContent, 'Laudo do colega')
  assert.equal(t.um(DIAG).value, 'Diagnóstico do colega', 'o diagnóstico que a pessoa não mexeu é o dele')
  assert.deepEqual(M.perguntas, [])
  // Salvar de novo pergunta; com o não, nada sai; com o sim, vai por cima do que ela viu.
  await t.clicar(SALVAR)
  assert.equal(puts().length, 1)
  assert.match(M.perguntas.at(-1), /Salvar o seu por cima\?$/)
  M.confirma = true
  await t.clicar(SALVAR)
  assert.deepEqual(puts()[1], { laudo_tecnico: 'O meu texto', laudo_diagnostico: 'Diagnóstico do colega', salvar: true, visto: { laudo_tecnico: 'Laudo do colega', laudo_diagnostico: 'Diagnóstico do colega' } })
  assert.equal(banco.laudo_tecnico, 'O meu texto')
  assert.equal(t.um('[data-laudo-mudou]'), null)
  assert.equal(t.um('[data-laudo-erro]'), null)
  // Só o diagnóstico: o texto velho da tela não apaga o do colega, e o diagnóstico dele também aparece.
  await t.digitar(DIAG, 'O meu diagnóstico')
  banco = { ...banco, laudo_tecnico: 'Laudo do colega 2', laudo_diagnostico: 'Diagnóstico do colega 2' }
  await t.clicar(SALVAR)
  assert.equal(t.um(TEXTO).value, 'Laudo do colega 2')
  assert.equal(t.um(DIAG).value, 'O meu diagnóstico')
  assert.equal(t.um('[data-do-colega="diagnostico"]').textContent, 'Diagnóstico do colega 2')
  assert.equal(t.um('[data-do-colega="texto"]'), null)
  await t.clicar('[data-acao="ver-laudo-novo"]')
  assert.equal(t.um(DIAG).value, 'Diagnóstico do colega 2')
  assert.equal(t.um('[data-laudo-do-colega]'), null)
  t.desmontar()
}

// Sem laudo e com o Agente parado: dá para escrever à mão, e pedir ao Agente não apaga sem perguntar.
async function escreveAMao() {
  const c = caso()
  const base = `/api/garantias/sac/${c.id}/laudo`
  novoMundo({ confirma: false, rotas: { [`POST ${base}/gerar`]: () => erroHttp(409, 'teto_do_dia', 'O Agente chegou ao teto de gasto de hoje. Peça o laudo amanhã ou escreva-o.'), [`PUT ${base}`]: (op) => ({ ...SALVO, laudo_tecnico: op.body.laudo_tecnico, laudo_diagnostico: op.body.laudo_diagnostico, linha_do_agente: null }) } })
  const t = await montar({ c, aba: 'laudo' })
  await t.digitar(DIAG, 'Placa oxidada')
  await t.clicar(GERAR)
  assert.match(texto(t.um('[data-laudo-erro]')), /ou escreva-o\.$/)
  await t.digitar(TEXTO, 'Laudo escrito à mão')
  const ate = M.chamadas.length
  await t.clicar(GERAR)
  assert.match(M.perguntas.at(-1), /ainda não foi salvo\. Pedir ao Agente troca o texto\. Pedir mesmo assim\?$/)
  assert.equal(M.chamadas.length, ate)
  assert.equal(t.um(TEXTO).value, 'Laudo escrito à mão')
  await t.clicar(SALVAR)
  assert.deepEqual(M.chamadas.at(-1), [`PUT ${base}`, { laudo_diagnostico: 'Placa oxidada', laudo_tecnico: 'Laudo escrito à mão', salvar: true, visto: { laudo_tecnico: null, laudo_diagnostico: null } }])
  assert.equal(texto(t.um('[data-laudo-status]')), 'Salvo')
  assert.equal(t.um('[data-sem-laudo]'), null)
  assert.deepEqual(t.todos(`${COPIAR}, ${PDF}`).map((b) => b.disabled), [false, false])
  t.desmontar()
}

// A recusa já lida não espera quem volta ao caso; a que chegou com ele fechado, sim.
async function erroJaLido() {
  const c = caso()
  const rota = `POST /api/garantias/sac/${c.id}/laudo/gerar`
  novoMundo({ rotas: { [rota]: () => erroHttp(429, 'muitos_pedidos', 'Espere alguns minutos.') } })
  const t = await montar({ c, aba: 'laudo', leitura: leituraDe({ ficha: FICHA, laudo: VAZIO }) })
  const erro = () => texto(t.um('[data-laudo-erro]'))
  const irEVoltar = async (meio = async () => {}) => { t.props.caso = caso(); await esperar(); await t.aba('laudo'); await meio(); t.props.caso = c; await esperar(); await t.aba('laudo') }
  await t.digitar(DIAG, 'Placa')
  await t.clicar(GERAR)
  assert.equal(erro(), 'Espere alguns minutos.')
  await t.aba('pedido')
  await t.aba('laudo')
  assert.equal(erro(), '')
  assert.equal(t.um(DIAG).value, 'Placa', 'o digitado fica')
  const espera = adiada()
  M.rotas[rota] = () => espera.p
  await t.clicar(GERAR)
  await irEVoltar(async () => { espera.soltar(erroHttp(429, 'muitos_pedidos', 'Espere alguns minutos.')); await esperar(); assert.equal(erro(), '', 'não aparece no outro caso') })
  assert.equal(erro(), 'Espere alguns minutos.')
  await irEVoltar()
  assert.equal(erro(), '')
  t.desmontar()
}

// O painel some e volta (gaveta no celular) no meio do trabalho: nada se perde.
async function escondeEVolta() {
  const c = caso()
  const espera = adiada()
  const rota = `POST /api/garantias/sac/${c.id}/laudo/gerar`
  novoMundo({ rotas: { [rota]: () => espera.p } })
  const leitura = leituraDe({ ficha: FICHA, laudo: VAZIO })
  let t = await montar({ c, aba: 'laudo', leitura })
  await t.digitar(DIAG, 'Escrevendo')
  t.desmontar()
  t = await montar({ c, aba: 'laudo', leitura })
  assert.equal(t.um(DIAG).value, 'Escrevendo')
  await t.clicar(GERAR)
  t.desmontar()
  t = await montar({ c, aba: 'laudo', leitura })
  assert.equal(texto(t.um(GERAR)), 'gerando…')
  espera.soltar(RASCUNHO)
  await esperar()
  assert.equal(t.um(TEXTO).value, RASCUNHO.laudo_tecnico)
  assert.equal(M.chamadas.length, 1)
  t.desmontar()
}

async function principal() {
  daMascara()
  for (const f of [asAbas, doPedido, semVenda, doProduto, doFormulario, doCusto, doLaudo, pedirDeNovo, oColegaSalvou, oBancoMudou, escreveAMao, erroJaLido, doPdf, quemSoLe, escondeEVolta]) {
    novoMundo()
    try { await f() } catch (e) { e.message = `${f.name}: ${e.message}`; throw e }
  }
  console.log('atendimento-garantia-resumo-m905: ok')
}
principal().then(() => process.exit(0), (e) => { console.error(e); process.exit(1) })
