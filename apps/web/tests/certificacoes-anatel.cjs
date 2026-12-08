// Run from apps/web: node tests/certificacoes-anatel.cjs
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { pecaDaOrdem } = require('./topo-cadastros.cjs')
const transpile = source => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const filename = path.join(__dirname, '../components/CertificacoesPainel.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'anatel-check' })
assert.deepEqual(compiled.errors, [])
const rendered = {}
new Function('exports', 'require', transpile(compiled.code))(rendered, require)
const utilitySource = fs.readFileSync(path.join(__dirname, '../utils/certificacoesAutosave.ts'), 'utf8')
// A lib do .xlsx de verdade (o Excel da barra, M-67).
const planilha = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/planilhaXlsx.ts'), 'utf8')))(planilha)
// M-611: as regras dos filtros do Layout (lib/importacaoFiltros.ts, a de verdade). A tela recebe os
// nomes que ela importa (a linha `import { … } from '~/lib/importacaoFiltros'`).
const filtrosLib = {}
new Function('exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/importacaoFiltros.ts'), 'utf8')))(filtrosLib)
const importDosFiltros = descriptor.scriptSetup.content.match(/^import \{([^}]*)\} from '~\/lib\/importacaoFiltros'$/m)
const NOMES_FILTROS = importDosFiltros
  ? importDosFiltros[1].split(',').map((s) => s.trim()).filter((s) => s && !s.startsWith('type '))
  : []
for (const nome of NOMES_FILTROS) assert.ok(nome in filtrosLib, `importacaoFiltros: ${nome}`)
// As caixas do "Filtrar" (components/ImportacaoCaixas.vue, o de verdade).
const CAIXAS = (() => {
  const arquivo = path.join(__dirname, '../components/ImportacaoCaixas.vue')
  const sfc = parse(fs.readFileSync(arquivo, 'utf8'), { filename: arquivo })
  assert.deepEqual(sfc.errors, [])
  const script = compileScript(sfc.descriptor, { id: 'caixas', inlineTemplate: false })
  const tpl = compileTemplate({
    source: sfc.descriptor.template.content, filename: arquivo, id: 'caixas',
    compilerOptions: { isTS: true, bindingMetadata: script.bindings },
  })
  assert.deepEqual(tpl.errors, [])
  const desenho = {}
  new Function('exports', 'require', transpile(tpl.code))(desenho, require)
  const icone = { render: () => Vue.h('i') }
  const requerer = (nome) => {
    if (nome === 'vue') return Vue
    if (nome === 'lucide-vue-next') return new Proxy({}, { get: () => icone })
    if (nome === '~/lib/importacaoFiltros') return filtrosLib
    return require(nome)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return { ...mod.exports.default, render: desenho.render }
})()
// M-612: a peça comum da seleção (composables/useSelecaoLote.ts) e os componentes dela
// (SelecaoLoteBarra/Caixa/Resultado), de verdade. A tela recebe os nomes que ela importa.
const libsDaPeca = new Map()
function requererPeca(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return new Proxy({}, { get: (_, n) => ({ name: String(n), render: () => Vue.h('i', { 'data-icone': String(n) }) }) })
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libsDaPeca.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, `../${m[1]}/${m[2]}.ts`), 'utf8')))(exp, requererPeca)
    libsDaPeca.set(nome, exp)
  }
  return libsDaPeca.get(nome)
}
const pecaLib = requererPeca('~/composables/useSelecaoLote')
const importDaPeca = descriptor.scriptSetup.content.match(/^import \{([^}]*)\} from '~\/composables\/useSelecaoLote'$/m)
const NOMES_PECA = importDaPeca
  ? importDaPeca[1].split(',').map((s) => s.trim()).filter((s) => s && !s.startsWith('type '))
  : []
for (const nome of NOMES_PECA) assert.ok(nome in pecaLib, `useSelecaoLote: ${nome}`)
function componenteDaPeca(arquivo) {
  const caminho = path.join(__dirname, `../components/${arquivo}`)
  const sfc = parse(fs.readFileSync(caminho, 'utf8'), { filename: caminho })
  assert.deepEqual(sfc.errors, [])
  const script = compileScript(sfc.descriptor, { id: arquivo, inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requererPeca, mod, mod.exports)
  return mod.exports.default
}
const PECA = {
  SelecaoLoteBarra: componenteDaPeca('SelecaoLoteBarra.vue'),
  SelecaoLoteCaixa: componenteDaPeca('SelecaoLoteCaixa.vue'),
  SelecaoLoteResultado: componenteDaPeca('SelecaoLoteResultado.vue'),
}
const pageScript = descriptor.scriptSetup.content.replace(/^import .*$/gm, '').replace('await load()', '').replace(/^defineProps.*$/m, '')
const exportsForTest = `return {
  embutido: false, props, selecao, nomeDaCertificacao, detalheDaCertificacao, fraseExcluir, AVISO_EXCLUSAO,
  rows, mobileTableMode, loading, errorText, syncMessage, exporting, adding, synchronizing,
  anatelStatus, selectedRow, detailsDialog, rowBusy, busy, canEdit, canDelete, canAttach,
  inmetroStatus, inmetroSyncMessage, inmetroSyncError, synchronizingInmetro,
  CERT_OPTIONS, ANATEL_SOURCE_URL, INMETRO_SOURCE_URL, scheduleSave, syncAnatel, syncInmetro,
  exportTable, load, loadAnatelStatus, loadInmetroStatus,
  menuAtualizarAberto, atualizarAnatel, atualizarInmetro, atualizandoAlgo, rotuloAtualizar,
  abrirMenuAtualizar, executarAtualizar,
  valorCertificado, rotuloCertificado, menuCertificado, abrirMenuCertificado, escolherCertificado,
  attachPdf, addRow, downloadCertificate, situacaoDaFonte, statusCertificacao,
  menuPdf, abrirMenuPdf, escolherPdf, baixarDoMenu, guardarArquivoPdf,
  officialSituationTitle, isLinked, isOfficialField, hasManualOfficialFields, officialSource, officialData,
  isMissingSource, officialAlerts, fieldSourceTitle, openDetails, formatTimestamp, formatDate, formatCnpj,
  COLUNAS_LAYOUT, CHAVE_COLUNAS_OCULTAS, colunasOcultas, mostraColuna, alternarColuna, lerColunasOcultas,
  totalColunas, linhasExcel, linhaOcupada,
  itensLayout, colunasVisiveis, ordemOriginal, pegarColuna, classeDaColuna, estiloDaColuna, dicaDaAlca, cabecalhoDaColuna,
  editando, valorEditado, estaEditando, podeEditarLinha, classeCelula, abrirEdicao, guardarCampo,
  cancelarEdicao, gravarEdicao, vazio, textoCelula, formatValor, formatValidade,
  COLUNA_FIXA, ehMovel, marcarColunasLayout, CHAVE_FILTROS, COMPARACOES, filtrosCaixas, filtroValor, filtrosAbertos,
  opcoesFiltro, opcoesDoFiltro, desmarcadasDe, definirDesmarcadas, placeholderDe, filtroLigado, layoutLigado,
  filtroAberto, alternarFiltroAberto, definirComparacao, definirValor, chaveValidade, chaveDaLinha,
  linhasFiltradas, lerFiltros
}`

// `opcoes.localStorage`: o armazenamento falso do navegador (Layout, M-67).
// `mounted`: os onMounted do componente (o teste chama quando quiser).
// `planilhas`: cada .xlsx gerado ({ linhas, aba, bytes }); `baixados`: os nomes dos arquivos baixados.
// `ordem` (M-475): o que a peça da ordem das colunas deu à tela (o `mover` é o soltar do arrasto) e o
// `montar`, que lê a guardada.
// `opcoes.confirm`: a resposta da pergunta do navegador (padrão: sim); `perguntas`: o que foi perguntado
// (M-612: a tela não pergunta mais nada pelo navegador).
// `opcoes.props` (M-612): as props da tela (reativas; ex. o `departamento` da Importação).
function page(auth = { isAdmin: true }, opcoes = {}) {
  const calls = []
  const downloads = []
  const mounted = []
  const planilhas = []
  const baixados = []
  const perguntas = []
  const timers = new Map()
  let ordem
  const useOrdemColunas = (...a) => {
    let montar
    const peca = pecaDaOrdem({ onMounted: (fn) => { montar = fn }, localStorage: opcoes.localStorage })
    ordem = { ...peca.useOrdemColunas(...a), montar }
    return ordem
  }
  let nextId = 0
  const fakeTimeout = fn => { timers.set(++nextId, fn); return nextId }
  const util = {}
  new Function('exports', 'setTimeout', 'clearTimeout', transpile(utilitySource))(
    util, fakeTimeout, id => timers.delete(id),
  )
  const api = (url, options) => new Promise((resolve, reject) => calls.push({ url, options, resolve, reject }))
  const state = new Function('ref', 'reactive', 'computed', 'onBeforeUnmount', 'definePageMeta',
    'useApi', 'useAuthStore', 'createCertificacoesAutosave', 'fetch', 'document', 'URL', 'setTimeout', 'confirm',
    'onMounted', 'watch', 'gerarXlsx', 'TIPO_XLSX', 'localStorage', 'useOrdemColunas', ...NOMES_FILTROS,
    'defineProps', ...NOMES_PECA,
    transpile(pageScript) + '\n' + exportsForTest)(
    Vue.ref, Vue.reactive, Vue.computed, () => {}, () => {}, () => ({ api, url: v => v }),
    () => auth, util.createCertificacoesAutosave,
    async url => { downloads.push(url); return { ok: true, blob: async () => new Blob(['pdf']) } },
    {
      createElement: () => {
        const a = { click() { baixados.push(a.download) }, remove() {} }
        return a
      },
      body: { appendChild() {} },
    },
    { createObjectURL: () => 'blob:test', revokeObjectURL() {} }, fakeTimeout,
    (texto) => { perguntas.push(texto); return opcoes.confirm ? opcoes.confirm(texto) : true },
    fn => { mounted.push(fn) }, Vue.watch,
    (linhas, aba) => {
      const bytes = planilha.gerarXlsx(linhas, aba)
      planilhas.push({ linhas, aba, bytes })
      return bytes
    },
    planilha.TIPO_XLSX, opcoes.localStorage, useOrdemColunas, ...NOMES_FILTROS.map((n) => filtrosLib[n]),
    () => opcoes.props ?? Vue.reactive({ embutido: false, departamento: undefined }), ...NOMES_PECA.map((n) => pecaLib[n]),
  )
  return { state, calls, downloads, mounted, planilhas, baixados, perguntas, ordem }
}
const settle = () => new Promise(setImmediate)
const row = (values = {}) => ({
  id: 'one', produto: 'Telefone', modelo: 'USM003', nome_comercial: 'Modelo comercial',
  certificado: 'anatel', numero: '07197-26-18234', valor: 53000,
  inicio: '2026-07-30', fim: '2028-07-30', tem_pdf: true, pdf_nome: 'certificado.pdf', campos_manuais: null,
  anatel_numero: null, anatel_dados: null, anatel_consultado_em: null, anatel_encontrado: null,
  inmetro_chave: null, inmetro_dados: null, inmetro_consultado_em: null, inmetro_encontrado: null,
  garantia_meses: null, skus: [],
  ...values,
})
const source = (values = {}) => ({
  numero: '07197-26-18234', cnpj: '40191104000145', nome_empresa: 'MAKISA TRADING LTDA',
  produto: 'Telefone móvel celular', modelos: ['USM003'], nomes_comerciais: ['F112'],
  tipos_produto: ['Telefone móvel celular'], fabricantes: ['Fabricante'], certificados: ['CERT-001'],
  inicio: '2026-07-30', fim: '2028-07-30', situacao_certificado: 'Emitido',
  situacao_requerimento: 'Homologação Emitida', alertas: [], ...values,
})
const status = (values = {}) => ({
  cnpj: '40191104000145', nome_empresa: 'MAKISA TRADING LTDA', automatico: true,
  periodicidade: 'diaria', ultimo_sucesso_em: '2026-09-14T13:00:00Z',
  ultima_tentativa_em: '2026-09-14T13:00:00Z', proxima_tentativa_em: '2026-09-15T13:00:00Z',
  erro: null, source_updated_at: '2026-09-14T09:00:00Z', fonte_url: 'https://www.anatel.gov.br/', ...values,
})

async function render(state) {
  const app = Vue.createSSRApp({ setup: () => state, render: rendered.render })
  for (const name of ['ChevronDown', 'Download', 'ExternalLink', 'Loader2', 'Paperclip', 'Plus', 'RefreshCw', 'Trash2', 'X']) {
    app.component(name, { render: () => Vue.h('span') })
  }
  // Popovers do Layout e do Atualizar (reka-ui): aqui sempre abertos, para
  // conferir as caixas.
  for (const name of ['PopoverRoot', 'PopoverTrigger', 'PopoverPortal', 'PopoverContent']) {
    app.component(name, { setup: (_, { slots }) => () => Vue.h('div', slots.default?.()) })
  }
  // M-611: as caixas do "Filtrar" do Layout.
  app.component('ImportacaoCaixas', CAIXAS)
  // M-612: a peça da seleção (barra, caixinha e resultado), de verdade.
  for (const [nome, comp] of Object.entries(PECA)) app.component(nome, comp)
  return renderToString(app)
}

async function run() {
  {
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    s.scheduleSave(current, 'produto', 'Nome salvo antes de recarregar')
    const loading = s.load()
    assert.equal(calls.length, 1, 'loading must await pending autosave before reading either endpoint')
    assert.equal(calls[0].options.method, 'PATCH')
    calls[0].resolve()
    await settle()
    assert.equal(calls.length, 4)
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([current])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await loading
    assert.equal(s.rows.value[0].produto, 'Nome salvo antes de recarregar')
    assert.equal(s.errorText.value, null)
    assert.equal(s.loading.value, false)
  }
  {
    const { state: s, calls, downloads } = page()
    const current = row()
    s.rows.value = [current]
    s.scheduleSave(current, 'produto', 'Nome da equipe')
    const syncing = s.syncAnatel()
    assert.equal(calls[0].options.method, 'PATCH')
    assert.deepEqual(calls[0].options.body, { produto: 'Nome da equipe' })
    await s.syncAnatel()
    await s.exportTable()
    await s.addRow()
    assert.equal(calls.length, 1, 'while saving for synchronization, duplicate sync/export/create must be blocked')
    assert.equal(downloads.length, 0)
    calls[0].resolve()
    await settle()
    assert.equal(calls[1].url, '/api/financeiro/suprimentos/anatel/sincronizar')
    assert.equal(calls[1].options.method, 'POST')
    calls[1].resolve({ status: 'ok', criados: 1, atualizados: 2, nao_localizados: 1, conflitos: 1 })
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row({ produto: 'Nome da equipe', anatel_numero: '07197-26-18234' })])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    await syncing
    assert.equal(s.rows.value[0].anatel_numero, '07197-26-18234')
    assert.match(s.syncMessage.value, /1 novos registros e 2 atualizados/)
    assert.match(s.syncMessage.value, /dados anteriores preservados/)
    assert.match(s.syncMessage.value, /conferência/)
    assert.equal(s.synchronizing.value, false)
  }
  {
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    s.scheduleSave(current, 'produto', 'Edição pendente')
    const syncing = s.syncAnatel()
    calls[0].reject(new Error('offline'))
    await syncing
    assert.equal(calls.length, 1, 'failed autosave must block synchronization')
    assert.equal(s.rows.value[0].produto, 'Edição pendente')
    assert.match(s.errorText.value, /não foram salvas/)
    assert.equal(s.synchronizing.value, false)
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [row()]
    s.anatelStatus.value = status()
    const syncing = s.syncAnatel()
    await settle()
    calls[0].reject(new Error('network timeout'))
    await settle()
    calls[1].reject(new Error('offline'))
    await syncing
    assert.equal(s.rows.value.length, 1)
    assert.equal(s.anatelStatus.value.ultimo_sucesso_em, '2026-09-14T13:00:00Z')
    assert.match(s.errorText.value, /dados anteriores foram preservados/)
    // M-144: não ler a situação não põe frase nenhuma na tela.
    assert.doesNotMatch(await render(s), /atualização automática/)
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [row()]
    const syncing = s.syncAnatel()
    await settle()
    calls[0].resolve({ status: 'error', erro: 'private backend detail' })
    await settle()
    calls[1].resolve(status({ erro: 'private backend detail' }))
    await syncing
    assert.equal(calls.length, 2, 'source failure must not replace the table')
    assert.equal(s.rows.value.length, 1)
    const html = await render(s)
    assert.match(html, /tentará novamente automaticamente/)
    assert.doesNotMatch(html, /private backend detail/)
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [row()]
    const loading = s.load()
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').reject(new Error('offline'))
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await loading
    assert.equal(s.rows.value.length, 1, 'failed reload must retain visible data')
    assert.match(s.errorText.value, /dados exibidos foram preservados/)
    assert.equal(s.loading.value, false)
  }
  {
    const { state: s, calls } = page()
    const linked = row({ anatel_numero: '07197-26-18234', anatel_dados: source() })
    s.rows.value = [linked]
    const changes = {
      produto: 'Nome amigável', modelo: 'Novo modelo', nome_comercial: 'Novo nome comercial',
      certificado: 'inmetro', numero: 'NOVO-001', valor: 123,
      inicio: '2026-09-01', fim: '2029-09-01',
    }
    const originalSource = structuredClone(linked.anatel_dados)
    for (const [field, value] of Object.entries(changes)) {
      s.scheduleSave(linked, field, value)
      assert.equal(linked[field], value, `linked ${field} must be editable`)
    }
    // M-612: a lixeira de cada linha saiu; na janela "Excluir selecionadas" a ligada avisa que
    // será recusada (o servidor recusa com o 409 de hoje). Nada vai ao servidor por isso.
    assert.equal(s.detalheDaCertificacao(linked), 'será recusada: atualizada pela Anatel')
    assert.equal(calls.length, 0, 'automatic records still cannot be deleted')
    assert.deepEqual(linked.anatel_dados, originalSource, 'editing the registration must never alter official source data')
    const loading = s.load()
    assert.deepEqual(calls[0].options.body, changes, 'all edited fields must be included in the save')
    assert.equal(calls[0].options.method, 'PATCH')
    calls[0].resolve({ ...linked })
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([{ ...linked, campos_manuais: Object.keys(changes) }])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await loading
    const saved = s.rows.value[0]
    for (const [field, value] of Object.entries(changes)) assert.equal(saved[field], value)
    // M-68: "Cadastro editado · consultar fonte" deu lugar à situação da fonte.
    // M-610: o Status sai dela (Ativo), sem cor.
    assert.equal(s.situacaoDaFonte(saved), 'Homologação Emitida')
    assert.equal(s.statusCertificacao(saved), 'Ativo')
    s.selectedRow.value = saved
    const html = await render(s)
    // M-207: as células são texto (sem caixinha); para quem edita, clicáveis.
    const celulas = html.match(/<td [^>]*data-celula="\w+"[^>]*>/g)
    assert.equal(celulas.length, 6, 'Produto, Modelo, Nome comercial, Número, Valor e Validade (M-144: sem SKU e Garantia)')
    for (const celula of celulas) assert.match(celula, /cursor-pointer/)
    assert.doesNotMatch(html.slice(html.indexOf('<tbody>'), html.indexOf('</tbody>')), /<input(?![^>]*type="(?:checkbox|file)")/, 'nenhum campo aberto sem clicar')
    const certificado = html.match(/<button[^>]*class="cert-cell"[^>]*data-cert-certificado[^>]*>/)
    assert.ok(certificado, 'Certificado é um botão para quem edita')
    assert.doesNotMatch(certificado[0], /disabled/)
    const dialog = html.slice(html.indexOf('<dialog'))
    assert.match(dialog, /Dados da fonte original/)
    assert.match(dialog, /07197-26-18234/)
    assert.match(dialog, /USM003/)
    assert.match(dialog, /Homologação Emitida/)
    assert.doesNotMatch(dialog, /NOVO-001|Novo modelo|Novo nome comercial/, 'official details must not misrepresent edited identity')
  }
  {
    const { state: s, calls } = page({ isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true, delete: true } } } })
    const current = row({ anatel_numero: '07197-26-18234', anatel_dados: source() })
    const previous = structuredClone(current)
    s.rows.value = [current]
    for (const field of ['produto', 'modelo', 'nome_comercial', 'certificado', 'numero', 'valor', 'inicio', 'fim']) {
      s.scheduleSave(current, field, 'unauthorized change')
    }
    await s.syncAnatel()
    assert.equal(calls.length, 0)
    assert.deepEqual(current, previous)
    const html = await render(s)
    assert.doesNotMatch(html, /Atualizar agora|Nova certificação|Anexar PDF/)
    // M-612: sem "editar", o "+ Incluir" fica desligado; com "excluir", as caixinhas ligadas.
    assert.match(html, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" disabled title="Sem permissão para incluir">/)
    assert.equal((html.match(/<input type="checkbox"[^>]*data-selecionar>/g) || []).length, 2, 'caixinha na linha e no cartão')
    assert.doesNotMatch(html, /<input type="checkbox"[^>]*disabled[^>]*data-selecionar>/, 'quem exclui marca')
    assert.match(html, /data-acao="excel-certificacoes"/, 'quem só vê também baixa o Excel (M-67)')
    assert.doesNotMatch(html, /Baixar tabela em PDF/)
    assert.match(html, /Baixar PDF de Telefone/)
    // M-207: quem só vê vê o texto; clicar não abre campo.
    const celulas = html.match(/<td [^>]*data-celula="\w+"[^>]*>/g)
    assert.equal(celulas.length, 6, 'Produto, Modelo, Nome comercial, Número, Valor e Validade (M-144: sem SKU e Garantia)')
    for (const celula of celulas) assert.doesNotMatch(celula, /cursor-pointer/)
    s.abrirEdicao(current, 'produto')
    assert.equal(s.editando.value, null, 'quem só vê não abre o campo')
    // Quem só vê: o Certificado é só texto, sem menu.
    assert.match(html, /<span class="cert-cell" data-cert-certificado><span>Anatel<\/span><\/span>/)
    assert.doesNotMatch(html, /data-menu-certificado/)
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [row()]
    const syncing = s.syncAnatel()
    await settle()
    calls[0].resolve({ status: 'busy' })
    await settle()
    calls[1].resolve(status())
    await syncing
    assert.equal(calls.length, 2)
    assert.match(s.syncMessage.value, /já está em andamento/)
    assert.equal(s.busy.value, false)
    assert.equal(s.rows.value.length, 1)
  }
  {
    const { state: s } = page()
    const emitted = row({ anatel_numero: '07197-26-18234', anatel_dados: source(), anatel_encontrado: true, fim: '2020-01-01' })
    const pending = row({ id: 'two', anatel_numero: 'ANATEL-2', anatel_dados: source({ situacao_requerimento: 'Em Análise - RE' }), anatel_encontrado: true })
    s.rows.value = [emitted, pending, row({ id: 'three', certificado: 'inmetro' })]
    const html = await render(s)
    // M-610: a tabela mostra o Status (Ativo / Inativo), não o texto da fonte.
    assert.equal(s.statusCertificacao(emitted), 'Ativo')
    assert.equal(s.statusCertificacao(pending), 'Inativo', 'Em Análise = Inativo')
    assert.match(html, /data-situacao-oficial[^>]*>Ativo<\/button>/)
    assert.match(html, /data-situacao-oficial[^>]*>Inativo<\/button>/)
    // M-68: linha manual = Status em branco (sem "Manual · …").
    assert.doesNotMatch(html, /Manual · sem confirmação automática/)
    assert.equal(s.statusCertificacao(s.rows.value[2]), '')
    // M-66: os blocos Anatel/Inmetro saíram do topo.
    assert.doesNotMatch(html, /Atualização diária/)
    assert.equal((html.match(/readonly/g) || []).length, 0, 'linked source fields are editable in the table')
    // M-612: a lixeira de cada linha (e o "—" das ligadas) saiu; todas têm a caixinha.
    assert.doesNotMatch(html, /aria-label="Excluir certificação"|Dados atualizados automaticamente por/)
    const corpo = html.slice(html.indexOf('<tbody>'), html.indexOf('</tbody>'))
    assert.equal((corpo.match(/data-coluna="selecao"/g) || []).length, 3, 'a caixinha em cada linha, manual ou ligada')
    // M-610: nenhuma cor na linha (nem a vencida) e nenhuma no texto do Status.
    assert.doesNotMatch(html, /bg-red-|bg-amber-|text-emerald-|text-amber-700/)
    assert.equal(s.statusCertificacao({ ...emitted, anatel_encontrado: false }), 'Ativo', 'não localizado: o selo fica ao lado')
    assert.match(html, /data-acao="excel-certificacoes"/)
    assert.match(html, /<th[^>]*>Certificado<\/th>/)
    assert.doesNotMatch(html, /PDF do certificado/)
    s.selectedRow.value = { ...emitted, anatel_encontrado: false }
    const details = await render(s)
    assert.match(details, /40.191.104\/0001-45/)
    assert.match(details, /Situação do certificado/)
    assert.match(details, /isso não confirma cancelamento ou irregularidade/)
    assert.match(details, /Base oficial da Anatel/)
  }
  {
    const { state: s, calls } = page()
    const current = row({ anatel_numero: '07197-26-18234', anatel_dados: source() })
    const previous = structuredClone(current)
    for (const blockedBy of ['loading', 'rowBusy']) {
      if (blockedBy === 'loading') s.loading.value = true
      else s.rowBusy[current.id] = true
      for (const field of ['produto', 'modelo', 'nome_comercial', 'certificado', 'numero', 'valor', 'inicio', 'fim']) {
        s.scheduleSave(current, field, 'blocked during save')
      }
      s.loading.value = false
      delete s.rowBusy[current.id]
    }
    assert.deepEqual(current, previous, 'source field editing must retain busy guards')
    assert.equal(calls.length, 0)
  }
  {
    // M-144 (28/11/2026): a Garantia (meses) saiu da tabela, do cartão do
    // celular e do Excel. O dado continua na linha (o servidor guarda e passa
    // a garantia aos produtos) e gravar outro campo não manda a garantia nem
    // os códigos ligados.
    const { state: s, calls, planilhas } = page()
    const current = row({ garantia_meses: 18, skus: ['dg115'] })
    s.rows.value = [current]
    const html = (await render(s)).replace(/<!--[\s\S]*?-->/g, '')
    assert.doesNotMatch(html, /Garantia/, 'nem título, nem caixa, nem cartão')
    assert.doesNotMatch(html, /data-col-garantia-meses|data-cert-garantia/)
    assert.doesNotMatch(html, /18 meses/)
    s.scheduleSave(current, 'produto', 'Telefone novo')
    const loading = s.load()
    assert.equal(calls.length, 1)
    assert.deepEqual(calls[0].options.body, { produto: 'Telefone novo' }, 'só o campo mexido')
    calls[0].resolve({ ...current })
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([{ ...current, produto: 'Telefone novo' }])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await loading
    assert.equal(s.rows.value[0].garantia_meses, 18, 'o dado continua na linha')
    await s.exportTable()
    assert.ok(!planilhas[0].linhas[0].includes('Garantia (meses)'), 'nem no Excel')
    assert.ok(!planilhas[0].linhas[1].includes(18))
  }
  // ── M-66: topo limpo e um só "Atualizar ▾" (Anatel, Inmetro) ──────────
  {
    // Topo: título e barra [Layout] [Excel] [Atualizar ▾] [+ Incluir] … [seleção] (M-612);
    // nada de contagem, legenda, blocos, frase e Recarregar / Atualizar agora /
    // Atualizar Inmetro. Sem falha, sem aviso.
    const { state: s } = page()
    s.rows.value = [row(), row({ id: 'two', fim: '2020-01-01' })]
    s.anatelStatus.value = status()
    s.inmetroStatus.value = status()
    // Sem os comentários do template (o build de produção também tira).
    const html = (await render(s)).replace(/<!--[\s\S]*?-->/g, '')
    assert.match(html, /<div class="flex flex-wrap items-center gap-2" data-barra-certificacoes><h1[^>]*>Certificações<\/h1>/, 'título na barra')
    assert.doesNotMatch(html, /\d+ itens?\b/, 'sem a contagem de itens')
    assert.doesNotMatch(html, /&lt; 30 dias|vencido<\/span>/, 'sem a legenda de cores')
    assert.doesNotMatch(html, /Recarregar|Atualizar agora|Atualizar Inmetro|Atualização diária|Última consulta bem-sucedida/)
    assert.doesNotMatch(html, /Todos os campos do cadastro podem ser editados/)
    assert.doesNotMatch(html, /data-aviso-falha-consulta/, 'sem falha, sem aviso')
    // M-240 (02/12/2026): o Atualizar (e o Atualizar do menu) cheio na cor do tema.
    assert.match(html, /class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground" data-acao="atualizar"/, 'Atualizar na cor do tema')
    assert.doesNotMatch(html, /bg-blue-600|hover:bg-blue-700/, 'sem o azul fixo')
    // M-612: "+ Incluir" branco depois do Atualizar (saiu o "+ Nova certificação") e a peça à direita.
    assert.doesNotMatch(html, /nova-certificacao|Nova certificação/)
    assert.match(html, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" title="Incluir uma certificação em branco no topo"><span class="size-4 mr-1"><\/span> Incluir <\/button>/, '+ Incluir branco')
    const ordem = ['data-acao="layout-certificacoes"', 'data-acao="excel-certificacoes"', 'data-acao="atualizar"', 'data-acao="incluir"', 'data-selecao']
      .map((m) => html.indexOf(m))
    assert.ok(ordem.every((p, i) => p > 0 && (i === 0 || p > ordem[i - 1])), 'ordem: Layout, Excel, Atualizar, Incluir, seleção')
    const menu = html.slice(html.indexOf('data-menu-atualizar'), html.indexOf('data-acao="atualizar-executar"'))
    assert.deepEqual([...menu.matchAll(/data-campo="atualizar-(\w+)"/g)].map((m) => m[1]), ['anatel', 'inmetro'])
    assert.doesNotMatch(menu, /Anvisa/, 'Anvisa fica fora do menu: não existe consulta')
    for (const campo of ['atualizar-anatel', 'atualizar-inmetro']) {
      const caixa = html.match(new RegExp(`<input[^>]*data-campo="${campo}"[^>]*>`))
      assert.ok(caixa, campo)
      assert.match(caixa[0], /type="checkbox"/)
      assert.match(caixa[0], /checked/, `${campo} marcado por padrão`)
    }
    assert.match(html, /data-acao="atualizar-executar"/)
    // M-610: as cores das linhas saíram também (a vencida fica sem fundo).
    assert.doesNotMatch(html, /bg-red-|bg-amber-/)
    // Abrir o menu de novo volta com as duas marcadas.
    s.atualizarAnatel.value = false
    s.atualizarInmetro.value = false
    s.abrirMenuAtualizar(true)
    assert.equal(s.menuAtualizarAberto.value, true)
    assert.equal(s.atualizarAnatel.value, true)
    assert.equal(s.atualizarInmetro.value, true)
  }
  {
    // Só Anatel marcada: salva a edição pendente, consulta só a Anatel e relê a lista uma vez.
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    s.abrirMenuAtualizar(true)
    s.atualizarInmetro.value = false
    s.scheduleSave(current, 'produto', 'Edição antes de atualizar')
    const atualizando = s.executarAtualizar()
    assert.equal(s.menuAtualizarAberto.value, false, 'o menu fecha ao confirmar')
    await settle()
    assert.equal(calls[0].options.method, 'PATCH')
    assert.deepEqual(calls[0].options.body, { produto: 'Edição antes de atualizar' })
    calls[0].resolve()
    await settle()
    assert.equal(calls[1].url, '/api/financeiro/suprimentos/anatel/sincronizar')
    assert.equal(s.rotuloAtualizar.value, 'Consultando Anatel...')
    calls[1].resolve({ status: 'ok', criados: 1, atualizados: 2, nao_localizados: 0, conflitos: 1 })
    await settle()
    assert.equal(calls.length, 5, 'relê a lista e a situação das duas consultas, uma vez só')
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row({ produto: 'Edição antes de atualizar', anatel_numero: '07197-26-18234' })])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.ok(!calls.some(c => c.url.endsWith('/inmetro/sincronizar')), 'Inmetro desmarcado não é consultado')
    assert.equal(s.rows.value[0].anatel_numero, '07197-26-18234')
    assert.match(s.syncMessage.value, /1 novos registros e 2 atualizados/)
    assert.match(s.syncMessage.value, /conferência/)
    assert.equal(s.errorText.value, null)
    assert.equal(s.busy.value, false)
    assert.equal(s.rotuloAtualizar.value, 'Atualizar')
  }
  {
    // Só Inmetro marcado: consulta só o Inmetro e relê a lista.
    const { state: s, calls } = page()
    s.rows.value = [row()]
    s.abrirMenuAtualizar(true)
    s.atualizarAnatel.value = false
    const atualizando = s.executarAtualizar()
    await settle()
    assert.equal(calls[0].url, '/api/financeiro/suprimentos/inmetro/sincronizar')
    calls[0].resolve({ status: 'ok', criados: 0, atualizados: 1, nao_localizados: 0, conflitos: 0 })
    await settle()
    assert.equal(calls.length, 4)
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row()])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.ok(!calls.some(c => c.url.endsWith('/anatel/sincronizar')))
    assert.match(s.inmetroSyncMessage.value, /0 novos registros e 1 atualizados/)
  }
  {
    // As duas marcadas; a Anatel falha e o Inmetro funciona: o aviso de erro
    // da Anatel fica, a mensagem do Inmetro aparece e a lista é relida.
    const { state: s, calls } = page()
    s.rows.value = [row()]
    s.abrirMenuAtualizar(true)
    const atualizando = s.executarAtualizar()
    await settle()
    assert.equal(calls[0].url, '/api/financeiro/suprimentos/anatel/sincronizar')
    calls[0].resolve({ status: 'error', erro: 'detalhe interno' })
    await settle()
    assert.ok(calls[1].url.endsWith('/anatel/status'))
    calls[1].resolve(status({ erro: 'detalhe interno' }))
    await settle()
    assert.equal(calls[2].url, '/api/financeiro/suprimentos/inmetro/sincronizar')
    calls[2].resolve({ status: 'ok', criados: 2, atualizados: 0, nao_localizados: 0, conflitos: 3 })
    await settle()
    assert.equal(calls.length, 6)
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row()])
    calls.filter(c => c.url.endsWith('/anatel/status')).at(-1).resolve(status({ erro: 'detalhe interno' }))
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.match(s.errorText.value, /consulta à Anatel/, 'o aviso da Anatel não some ao reler a lista')
    assert.match(s.inmetroSyncMessage.value, /2 novos registros e 0 atualizados/)
    assert.match(s.inmetroSyncMessage.value, /3 registros precisam de conferência/)
    // M-144: a frase laranja de falha da consulta automática saiu (as duas
    // variações). Ficam o erro e o resultado deste Atualizar.
    const semFrase = (html) => {
      assert.doesNotMatch(html, /data-aviso-falha-consulta/)
      assert.doesNotMatch(html, /A última tentativa de consulta/)
      assert.doesNotMatch(html, /atualização automática/)
      assert.doesNotMatch(html, /detalhe interno/)
    }
    let html = await render(s)
    semFrase(html)
    assert.match(html, /role="alert"[^>]*>Não foi possível concluir a consulta à Anatel\./, 'o erro do Atualizar fica')
    assert.match(html, /role="status"[^>]*>Consulta ao Inmetro concluída/, 'o resultado do Atualizar fica')
    // As duas com falha registrada: nada aparece também.
    s.inmetroStatus.value = status({ erro: 'x' })
    semFrase(await render(s))
    // Não deu para ler a situação (rota /status fora): nada aparece.
    const outra = page()
    outra.state.rows.value = [row()]
    const lendo = outra.state.load()
    await settle()
    outra.calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row()])
    outra.calls.find(c => c.url.endsWith('/anatel/status')).reject(new Error('offline'))
    outra.calls.find(c => c.url.endsWith('/inmetro/status')).reject(new Error('offline'))
    await lendo
    assert.equal(outra.state.errorText.value, null)
    semFrase(await render(outra.state))
  }
  {
    // Edição pendente que não salvou: para tudo (não consulta nem relê por cima).
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    s.scheduleSave(current, 'produto', 'Não salvou')
    const atualizando = s.executarAtualizar()
    await settle()
    calls[0].reject(new Error('offline'))
    await atualizando
    assert.equal(calls.length, 1)
    assert.equal(s.rows.value[0].produto, 'Não salvou')
    assert.match(s.errorText.value, /não foram salvas/)
    assert.equal(s.busy.value, false)
  }
  {
    // Admin desmarca as duas: só salva e relê a lista (o que o Recarregar fazia).
    const { state: s, calls } = page()
    s.rows.value = [row()]
    s.abrirMenuAtualizar(true)
    s.atualizarAnatel.value = false
    s.atualizarInmetro.value = false
    const atualizando = s.executarAtualizar()
    await settle()
    assert.equal(calls.length, 3)
    assert.ok(!calls.some(c => c.url.endsWith('/sincronizar')))
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row()])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.equal(s.loading.value, false)
  }
  {
    // Quem só vê: o Atualizar não tem menu nem caixas e só relê a lista.
    const { state: s, calls } = page({ isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } })
    s.rows.value = [row()]
    const html = await render(s)
    assert.match(html, /data-acao="atualizar"/)
    assert.doesNotMatch(html, /data-menu-atualizar|data-campo="atualizar-anatel"|data-campo="atualizar-inmetro"/)
    const atualizando = s.executarAtualizar()
    await settle()
    assert.equal(calls.length, 3)
    assert.ok(!calls.some(c => c.url.endsWith('/sincronizar')))
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([row()])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.equal(s.loading.value, false)
  }
  console.log('PASS: Anatel editing, saved patches, official data isolation, permissions and synchronization scenarios')
}
module.exports = { page, row, source, status, render, settle, PECA, requererPeca }
if (require.main === module) run().catch(error => { console.error(error); process.exitCode = 1 })
