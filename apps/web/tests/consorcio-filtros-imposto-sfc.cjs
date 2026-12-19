// Run from apps/web: node tests/consorcio-filtros-imposto-sfc.cjs
// Consórcio. 03/11/2026: Imposto 1% (1% do crédito nas cotas com lance, igual ao 7%),
// que desconta do Crédito líquido e aceita um valor digitado (0 zera; em branco volta ao
// automático); o auto-save manda num PATCH só os campos editados da linha.
// 03/12/2026 (M-401 a M-405): enquadramento da Tabela de Preços, busca por extenso, valores
// com R$ e caixinha só no foco, Layout ▾ (colunas e "Filtrar" em 11 delas) e a coluna Banco.
// 04/12/2026 (M-447): o Banco é escolhido no menu da célula, pela lista da aba Banco.
// 04/12/2026 (M-470): a ordem das colunas, arrastando a linha no Layout ▾ (com o composable de
// verdade, composables/useOrdemColunas.ts; as regras dele em tests/ordem-colunas.cjs).
// 06/12/2026 (M-576): sem a coluna Ações; a caixinha de seleção na 1ª coluna e "+ Incluir" no lugar
// do "Nova linha", com a peça de verdade da M-550 (composables/useSelecaoLote.ts; aqui a barra e a
// caixinha são de mentira — o desenho e a exclusão de várias, no DOM, em tests/consorcio-lote-m576.cjs).
// 11/12/2026 (M-805): a tela virou a aba Consórcio de Financeiro › Contas: o arquivo agora é
// components/ContasConsorcio.vue, sem o título (a página e as abas: tests/contas-consorcio-m805.cjs).
// 11/12/2026 (M-806): Imposto 7% e Imposto 1% viraram uma coluna, "Imposto", com o % gravado no servidor
// (GET/PUT /api/financeiro/consorcio/imposto, M-804) no quadro "Imposto [7] %" da barra; o Fundo de
// reserva aparece com vírgula.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../components/ContasConsorcio.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const script = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const transpilar = (fonte, module) => {
  const r = ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module }, reportDiagnostics: true })
  assert.deepEqual(r.diagnostics, [])
  return r.outputText
}

// As regras de filtro que vêm da Importação (lib/importacaoFiltros.ts), as de verdade.
// E a mensagem de erro do servidor (lib/apiError.ts).
const lib = {}
for (const arquivo of ['importacaoFiltros', 'apiError']) {
  new Function('exports', transpilar(fs.readFileSync(path.resolve(__dirname, `../lib/${arquivo}.ts`), 'utf8'), ts.ModuleKind.CommonJS))(lib)
}
// A ordem das colunas (M-470): a peça comum de verdade, uma por página (o onMounted dela é o da página).
const libOrdem = {}
new Function('exports', transpilar(fs.readFileSync(path.resolve(__dirname, '../lib/ordemColunas.ts'), 'utf8'), ts.ModuleKind.CommonJS))(libOrdem)
const fonteDaOrdem = transpilar(fs.readFileSync(path.resolve(__dirname, '../composables/useOrdemColunas.ts'), 'utf8'), ts.ModuleKind.CommonJS)
function pecaDaOrdem(montados, saidas, armazem) {
  const exportados = {}
  const requerer = (n) => {
    if (n === 'vue') return { ...vue, onMounted: (f) => montados.push(f), onBeforeUnmount: (f) => saidas.push(f) }
    if (n === '~/lib/ordemColunas') return libOrdem
    if (n === '~/assets/css/ordemColunas.css') return {}
    throw new Error(`import inesperado: ${n}`)
  }
  new Function('exports', 'require', 'localStorage', fonteDaOrdem)(exportados, requerer, armazem)
  return exportados
}
// A seleção (M-576): a peça comum de verdade.
const pecaDaSelecao = {}
new Function('exports', 'require', transpilar(fs.readFileSync(path.resolve(__dirname, '../composables/useSelecaoLote.ts'), 'utf8'), ts.ModuleKind.CommonJS))(
  pecaDaSelecao, (n) => { if (n === 'vue') return vue; throw new Error(`import inesperado: ${n}`) })

// O template vira função de desenhar; os nomes que ele usa saem do script.
const desenho = compileTemplate({ source: tpl, filename, id: 'consorcio' })
assert.deepEqual(desenho.errors, [])
const modulo = {}
new Function('exports', 'require', transpilar(desenho.code, ts.ModuleKind.CommonJS))(modulo, require)
const NOMES_DO_TEMPLATE = [...desenho.code.matchAll(/_ctx\.(\w+)/g)].map((m) => m[1])

// O script inteiro roda com o Vue de verdade; só saem os imports, o
// definePageMeta, os composables do Nuxt e o await load() do fim.
const semNuxt = script
  .replace(/^import .*$/gm, '')
  .replace(/definePageMeta\(\{[\s\S]*?\n\}\)/, '')
  .replace('const { api } = useApi()', '')
  .replace('const auth = useAuthStore()', '')
  .replace(/^await load\(\)$/m, '')
assert.doesNotMatch(semNuxt, /useApi|useAuthStore|definePageMeta|await load\(\)/)
const EXPORTA = [...new Set([
  ...NOMES_DO_TEMPLATE, 'load', 'rows', 'scheduleSave', 'persist', 'nomeDaLinha', 'fraseExcluir', 'imposto', 'creditoLiquido',
  'devedor', 'finalizado', 'lerNumero', 'empresaDaLinha', 'passaNaBusca', 'gravarAntesDeSair', 'digitando', 'COLUNAS',
  'percentual', 'textoImposto', 'lerPercentual', 'percentualNaTela', 'lerImposto', 'comVirgula',
])]
const DE_FORA = { ...vue, ...lib }
delete DE_FORA.default
const NOMES_DE_FORA = [...new Set([...script.matchAll(/^import \{([^}]*)\} from '(?:vue|~\/lib\/\w+|~\/composables\/\w+)'$/gm)]
  .flatMap((m) => m[1].split(',').map((n) => n.trim()).filter((n) => n && !n.startsWith('type '))))].filter((n) => !/^on[A-Z]/.test(n))
assert.ok(NOMES_DE_FORA.includes('useOrdemColunas'), 'a tela usa a peça comum')
assert.ok(NOMES_DE_FORA.includes('useSelecaoLote') && NOMES_DE_FORA.includes('rotaDeLote'), 'e a peça da seleção (M-576)')
const montar = new Function('api', 'auth', 'confirm', 'localStorage', 'window', 'document', 'onMounted', 'onBeforeUnmount', ...NOMES_DE_FORA,
  `${transpilar(semNuxt, ts.ModuleKind.ESNext)}\nreturn { ${EXPORTA.join(', ')} }`)

const linha = (o) => ({
  id: 'x', banco_id: null, banco_nome: null, banco_empresa: null, credito: null, emp: null, grupo: null, cota: null, alienacao: '', nf: null, parc_a_pagar: null,
  lance: null, valor_parc: null, atualizado: null, fundo_reserva: null, obs: null, imposto1_manual: null, ...o,
})
// Como GET /api/bancos/opcoes?para=consorcio devolve (a ordem é a da rota).
const BANCOS = [{ id: 'b1', banco: 'Bradesco', empresa: 'KIA' }, { id: 'b2', banco: 'Itaú', empresa: 'Empresa B' }, { id: 'b3', banco: 'Itaú', empresa: 'KIA' }]
const ADMIN = { isAdmin: true, user: null }
const documento = { activeElement: null } // o campo em foco
function pagina(dados, { auth = ADMIN, guardado = {} } = {}) {
  const chamadas = []
  const montados = []
  const saidas = []
  const servidor = { dados, aoLer: null, aoGravar: null, aoLerBancos: () => BANCOS, imposto: 7, aoLerImposto: null, aoGravarImposto: null }
  // M-806: o % do imposto (GET e PUT /api/financeiro/consorcio/imposto), anotado à parte.
  const doImposto = []
  let novo = 100
  const api = async (url, opts = {}) => {
    if (url === '/api/financeiro/consorcio/imposto') {
      doImposto.push({ method: opts.method || 'GET', body: opts.body, ...(opts.keepalive ? { keepalive: true } : {}) })
      if (opts.method === 'PUT') {
        await servidor.aoGravarImposto?.(opts.body)
        servidor.imposto = opts.body.percentual
        return { percentual: servidor.imposto }
      }
      await servidor.aoLerImposto?.()
      return { percentual: servidor.imposto }
    }
    chamadas.push({ url, method: opts.method || 'GET', body: opts.body })
    if (opts.method === 'POST' && url === '/api/financeiro/consorcio/excluir-varios') { // M-576
      const ids = opts.body.ids
      servidor.dados = servidor.dados.filter((r) => !ids.includes(r.id))
      return { excluidos: ids, recusados: [], notas: [] }
    }
    if (opts.method === 'POST') return linha({ id: String(novo++), emp: '', alienacao: '' })
    if (opts.method === 'PATCH') return (await servidor.aoGravar?.(opts.body)) ?? {}
    if (opts.method) return {}
    if (url.startsWith('/api/bancos')) return servidor.aoLerBancos()
    const copia = JSON.parse(JSON.stringify(servidor.dados))
    await servidor.aoLer?.()
    return copia
  }
  const armazem = { getItem: (k) => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v }, removeItem: (k) => { delete guardado[k] } }
  const janela = { addEventListener() {}, removeEventListener() {} }
  const fora = { ...DE_FORA, ...pecaDaOrdem(montados, saidas, armazem), ...pecaDaSelecao }
  const p = montar(api, auth, () => { throw new Error('a tela não usa mais o confirm() do navegador') }, armazem, janela, documento, (f) => montados.push(f), (f) => saidas.push(f), ...NOMES_DE_FORA.map((n) => fora[n]))
  return {
    p, chamadas, guardado, servidor, doImposto,
    patches: () => chamadas.filter((c) => c.method === 'PATCH'),
    montar: () => montados.forEach((f) => f()),
    sair: () => saidas.forEach((f) => f()),
  }
}
const dormir = (ms) => new Promise((r) => setTimeout(r, ms))
const centavos = (n) => Math.round(n * 100) / 100
const reais = (t) => t.replace(/ /g, ' ')

// Digitar numa célula como o navegador faz: um evento por tecla (ou colar) e, ao sair, o blur.
function celula(p, id, chave) {
  const c = p.COLUNAS.find((x) => x.chave === chave)
  const row = () => p.rows.value.find((r) => r.id === id)
  const campo = { value: p.textoParaDigitar(row(), c), validity: { badInput: false } }
  return {
    campo,
    texto: () => reais(p.textoDaCelula(row(), c)),
    naTela: () => p.digitandoEm(row(), c)?.texto ?? p.textoParaDigitar(row(), c),
    digitar(valor, badInput = false) {
      campo.value = valor
      campo.validity.badInput = badInput
      documento.activeElement = { blur: this.sair }
      p.aoDigitar(row(), c, { type: 'input', target: campo })
    },
    sair() {
      documento.activeElement = null
      p.aoSair(row(), c, { type: 'blur', target: campo })
    },
  }
}

const passa = (s) => ({ inheritAttrs: false, render() { return this.$slots.default?.() }, name: s })
async function desenhar(p) {
  const app = vue.createSSRApp({ setup: () => Object.fromEntries(NOMES_DO_TEMPLATE.map((n) => [n, p[n]])), render: modulo.render })
  for (const n of ['PopoverRoot', 'PopoverPortal', 'PopoverContent']) app.component(n, passa(n))
  app.component('PopoverTrigger', { inheritAttrs: false, render() { return this.$slots.default?.() ?? vue.h('button', this.$attrs) } })
  for (const n of ['ChevronDown', 'Plus', 'RefreshCw', 'Search']) app.component(n, { render: () => null })
  // M-576: a peça da seleção, só a marca de onde ela fica (o desenho dela: tests/consorcio-lote-m576.cjs).
  app.component('SelecaoLoteBarra', { props: ['selecao'], render() { return vue.h('div', { 'data-selecao': '' }, this.selecao.contador) } })
  app.component('SelecaoLoteCaixa', { props: ['selecao', 'item'], render() { return vue.h('span', { 'data-caixa-selecao': this.item.id }) } })
  app.component('SelecaoLoteResultado', { props: ['selecao'], render: () => null })
  app.component('PageHeader', { props: ['title'], render() { return vue.h('h1', this.title) } })
  return renderToString(app)
}
const entre = (h, a, b) => h.slice(h.indexOf(a), h.indexOf(b, h.indexOf(a)))
const textos = (h, tag) => [...h.matchAll(new RegExp(`<${tag}\\b[^>]*>([\\s\\S]*?)</${tag}>`, 'g'))].map((m) => m[1].replace(/<[^>]+>/g, '').trim())

// M-806: "Imposto" no lugar da Imposto 7% (a mesma largura); saiu a Imposto 1%.
const NOMES = ['Banco', 'Crédito', 'Empresa', 'Grupo', 'Cota', 'Alienação', 'NF', 'Parcela a pagar', 'Lance', 'Imposto',
  'Valor parc.', 'Devedor', 'Atualizado', 'Finalizado', 'Crédito líquido', 'Fundo de reserva', 'Observação']
const LARGURAS = [72, 96, 72, 52, 52, 88, 92, 64, 92, 84, 84, 96, 80, 80, 96, 64, 190]

;(async () => {
  const { p: f } = pagina([])

  // ── Imposto e Crédito líquido (M-806): Imposto = crédito × % ÷ 100, ao centavo com metade para cima, só
  // com lance > 0; Crédito líquido = crédito − lance − Imposto; o imposto1_manual não entra. ──
  const fixa = (pct, l) => { f.percentual.value = pct; return [f.imposto(l), f.creditoLiquido(l)] }
  const kia = linha({ credito: '125472.00', lance: '62925.00' }) // a API manda texto
  assert.deepEqual(fixa(7, kia), [8783.04, 53763.96]) // o 7% de antes; sem o 1%
  for (const manual of [0, '0.00', '1141.80', null, '']) assert.deepEqual(fixa(7, { ...kia, imposto1_manual: manual }), [8783.04, 53763.96], String(manual))
  // O EXEMPLO do pedido (11/12, com 7 e com 8).
  const c143 = linha({ grupo: 1513, cota: 143, credito: '131042.96', lance: '70763.20', imposto1_manual: '0.00' })
  assert.deepEqual(fixa(7, c143), [9173.01, 51106.75]) // como hoje
  assert.deepEqual(fixa(8, c143), [10483.44, 49796.32])
  const c4926 = linha({ grupo: 1524, cota: 4926, credito: '114163.86', lance: '62824.38', imposto1_manual: '1141.80' })
  assert.deepEqual(fixa(7, c4926), [7991.47, 43348.01]) // hoje: 1% R$ 1.141,80 e líquido R$ 42.206,21
  const c5491 = linha({ grupo: 1654, cota: 5491, credito: '43961.00', lance: null })
  assert.deepEqual(fixa(7, c5491), [null, null]) // hoje 1% R$ 439,61; agora "—"
  f.percentual.value = 7
  assert.deepEqual(['imposto7', 'credito_liquido'].map((chave) => f.textoDaCelula(c5491, f.COLUNAS.find((x) => x.chave === chave))), ['—', '—'])
  // Metade do centavo para cima, sem o erro da vírgula flutuante (1,15 × 50% = 0,575 → 0,58; em
  // número flutuante dava 0,57). Crédito grande não perde centavo.
  assert.deepEqual(fixa(50, linha({ credito: '1.15', lance: '1' })), [0.58, -0.43])
  assert.deepEqual(fixa(7, linha({ credito: '1.50', lance: '1' })), [0.11, 0.39]) // 0,105
  assert.deepEqual(fixa(1, linha({ credito: '0.50', lance: '1' })), [0.01, -0.51]) // 0,005
  assert.deepEqual(fixa(0.01, linha({ credito: '0.49', lance: '1' })), [0, -0.51])
  assert.deepEqual(fixa(12.34, linha({ credito: '999999999999.99', lance: '1' })), [123400000000, 876599999998.99]) // 123.399.999.999,998766
  assert.deepEqual(fixa(0, kia), [0, 62547])
  assert.deepEqual(fixa(100, kia), [125472, -62925])
  // Sem lance: sem Imposto e sem Crédito líquido — como antes. Sem o % (a leitura falhou): também "—".
  for (const lance of [null, 0, -5, '0.00']) assert.deepEqual(fixa(7, linha({ credito: '42092.00', lance })), [null, null], String(lance))
  assert.deepEqual(fixa(null, kia), [null, null])
  // O quadro: o % com vírgula; o que se digita (vírgula ou ponto, de 0 a 100, até 2 casas).
  assert.deepEqual([7, 7.5, 12.34, 0, 100, null].map(f.percentualNaTela), ['7', '7,5', '12,34', '0', '100', ''])
  for (const [texto, valor] of [['7', 7], ['7,5', 7.5], ['7.5', 7.5], [' 8 ', 8], ['0', 0], ['100', 100], ['100,00', 100], ['12,34', 12.34], ['007', 7], ['0,01', 0.01]]) {
    assert.equal(f.lerPercentual(texto), valor, texto)
  }
  for (const texto of ['', ' ', 'abc', '101', '100,01', '-1', '7,555', '7.5.1', '1.000', '7%', '1e2', ',5', '7,', '1000']) {
    assert.equal(f.lerPercentual(texto), undefined, texto)
  }
  // Fundo de reserva com vírgula (só o que se vê).
  assert.deepEqual(['5.3%', '2.5%', '10%', '3', '1.5 + 2.5%', ''].map(f.comVirgula), ['5,3%', '2,5%', '10%', '3', '1,5 + 2,5%', ''])
  // Só texto com "%" (revisão): um valor em reais escrito no campo fica como está.
  assert.deepEqual(['R$ 1.500', '1.500', '2.5'].map(f.comVirgula), ['R$ 1.500', '1.500', '2.5'])

  // ── A leitura do número digitado ou colado (M-403) ──
  for (const [texto, valor] of [
    ['R$ 131.042,96', 131042.96], ['R$ 131.042,96', 131042.96], ['131042,96', 131042.96], ['131042.96', 131042.96], ['131.042', 131042],
    ['R$ 1.234,56', 1234.56], ['1234.56', 1234.56], ['1.234', 1234], ['1.234.567', 1234567], ['1.234.567,8', 1234567.8], ['1.5', 1.5], ['0', 0], ['0,00', 0],
    [',5', 0.5], ['5,', 5], ['-5,10', -5.1], ['1,005', 1.01], ['', null], ['   ', null],
    ['abc', undefined], ['12a', undefined], ['R$', undefined], ['-', undefined], ['1,234.56', undefined], ['1,2,3', undefined], ['9'.repeat(30), undefined],
  ]) assert.equal(f.lerNumero(texto), valor, JSON.stringify(texto))

  // ── Busca (M-401/M-405) ──
  for (const e of ['Kia', 'KIA', 'KIa', 'Kia ', ' kia']) assert.equal(f.empresaDaLinha(e), 'KIA')
  assert.equal(f.empresaDaLinha(null), '')
  const a = linha({ banco_nome: 'Itaú Unibanco', banco: 'texto antigo', emp: 'Kia ', grupo: 1654, cota: 566, alienacao: 'a contemplar', nf: 'NF 123 262', obs: 'Contemplação paga em 27/10/2026' })
  for (const t of ['itau', 'UNIBANCO', 'kia', 'KIA', ' 165 ', '654', '566', 'CONTEMPLAR', '123 26', 'contemplacao', '27/10/2026', '/10/2026', '']) assert.ok(f.passaNaBusca(a, t), t)
  for (const t of ['1655', 'texto antigo', '27/11/2026', '—']) assert.ok(!f.passaNaBusca(a, t), t)
  for (const t of ['1654/566', '1654 / 566', ' 1654/5 ', '1654/', '1654 /']) assert.ok(f.passaNaBusca(a, t), t)
  for (const t of ['165/566', '1654/66', '654/', '1654/5667']) assert.ok(!f.passaNaBusca(a, t), t)
  const semCota = linha({ grupo: 1654 })
  assert.ok(f.passaNaBusca(semCota, '1654/') && !f.passaNaBusca(semCota, '1654/5'))
  // Campo vazio não casa com nada.
  for (const t of ['1', 'null', '—', 'undefined']) assert.ok(!f.passaNaBusca(linha({}), t), t)

  // ── A página: busca, filtros do Layout, linha que não some, linha nova ──
  const dados = [
    linha({ id: '1', emp: 'Kia ', grupo: 1654, cota: 566, alienacao: null, fundo_reserva: '10%', parc_a_pagar: 10, valor_parc: '100.10', atualizado: '2026-01-10' }),
    linha({ id: '2', emp: 'LOCAGIL', grupo: 2122, cota: 261, alienacao: 'pago', fundo_reserva: '2.5%', parc_a_pagar: 20, valor_parc: '100.00', atualizado: '2026-02-10', credito: '10000.00', lance: '1000.00' }),
    linha({ id: '3', emp: 'KIA', grupo: 1524, cota: 4926, alienacao: 'pago', fundo_reserva: '3%', obs: 'ver depois' }),
    linha({ id: '4', emp: 'VELASCO', grupo: 1654, cota: 466, alienacao: 'a contemplar', fundo_reserva: '', parc_a_pagar: 30, valor_parc: '100.00', atualizado: '2026-03-10' }),
  ]
  const { p, chamadas, patches, montar: montarTela, guardado, servidor, doImposto } = pagina(dados)
  const ids = async () => { await vue.nextTick(); return p.linhasVisiveis.value.map((r) => r.id).join(',') }
  const col = (chave) => p.COLUNAS.find((c) => c.chave === chave)
  assert.deepEqual([p.percentual.value, p.textoImposto.value], [null, ''], 'antes de ler, sem o %')
  await p.load()
  assert.deepEqual(chamadas.map((x) => x.url), ['/api/financeiro/consorcio']) // a lista de bancos só é lida no menu
  assert.deepEqual(doImposto, [{ method: 'GET', body: undefined }], 'M-806: o % é lido junto')
  assert.deepEqual([p.percentual.value, p.textoImposto.value, p.errorText.value], [7, '7', null])
  assert.equal(await ids(), '1,2,3,4')
  assert.equal(p.layoutLigado.value, false)
  const valores = (chave) => p.opcoes.value[chave].map((o) => o.rotulo)
  assert.deepEqual(valores('emp'), ['KIA', 'LOCAGIL', 'VELASCO'])
  assert.deepEqual(valores('grupo'), ['1524', '1654', '2122'])
  assert.deepEqual(valores('cota'), ['261', '466', '566', '4926'])
  assert.deepEqual(valores('fundo_reserva'), ['2,5%', '3%', '10%', '(em branco)']) // M-806: com vírgula
  assert.deepEqual(p.opcoes.value.fundo_reserva.map((o) => o.valor), ['2.5%', '3%', '10%', ''], 'o valor do filtro é o gravado')
  assert.deepEqual(valores('alienacao'), ['a contemplar', 'pago', '(em branco)'])
  assert.deepEqual(valores('obs'), ['ver depois', '(em branco)'])

  // Empresa: "Kia " e "KIA" saem juntas; a busca soma; a linha editada não some.
  p.marcarValor('emp', 'LOCAGIL', false)
  p.marcarValor('emp', 'VELASCO', false)
  assert.equal(await ids(), '1,3')
  assert.ok(p.filtroLigado(col('emp')) && p.layoutLigado.value)
  p.busca.value = '1654'
  assert.equal(await ids(), '1')
  p.busca.value = ''
  assert.equal(await ids(), '1,3')
  p.scheduleSave(p.rows.value[0], 'emp', 'LOCAGIL')
  assert.equal(await ids(), '1,3')
  p.busca.value = '  ' // espaço não é busca: não refaz a lista
  assert.equal(await ids(), '1,3')
  await p.addRow() // a linha nova aparece mesmo com filtro, com Banco vazio (o POST não o manda)
  assert.deepEqual(chamadas.at(-1).body, { emp: '', alienacao: '' })
  assert.equal(await ids(), '100,1,3')
  assert.equal(p.textoDaCelula(p.rows.value[0], col('banco')), '—')
  p.mostrarColuna('emp', false) // coluna escondida não desliga o filtro
  assert.equal(await ids(), '100,1,3')
  assert.ok(p.layoutLigado.value)
  p.marcarValor('alienacao', '', false) // mexer num filtro refaz a lista (a 1 virou LOCAGIL)
  assert.equal(await ids(), '3')
  p.marcarValores('emp', true)
  p.marcarValores('alienacao', true)
  assert.equal(await ids(), '100,1,2,3,4')
  assert.equal(p.layoutLigado.value, false) // coluna escondida e busca não acendem o botão
  p.mostrarColuna('emp', true)
  p.marcarValores('fundo_reserva', false) // nenhuma marcada: nenhuma linha
  assert.equal(await ids(), '')
  p.marcarValor('fundo_reserva', '', true) // "(em branco)"
  assert.equal(await ids(), '100,4')
  p.marcarValores('fundo_reserva', true)

  // Números: Igual a, Maior que, Menor que e "Sem preenchimento", pelo valor da tela.
  const filtrar = async (chave, o) => {
    const antes = { ...p.filtros[chave] }
    Object.assign(p.filtros[chave], o)
    const r = await ids()
    Object.assign(p.filtros[chave], antes)
    await vue.nextTick()
    return r
  }
  assert.equal(await filtrar('devedor', { igual: '1.001,00' }), '1')
  assert.equal(await filtrar('devedor', { igual: 'R$ 2.000,00' }), '2')
  assert.equal(await filtrar('devedor', { maior: '1001', menor: '3.000' }), '2') // os dois valem; o igual fica fora
  assert.equal(await filtrar('devedor', { igual: 'abc' }), '100,1,2,3,4')
  assert.equal(await filtrar('parc_a_pagar', { maior: '10' }), '2,4')
  assert.equal(await filtrar('parc_a_pagar', { vazio: true, igual: '10' }), '100,3') // os campos são ignorados
  assert.equal(await filtrar('parc_a_pagar', { menor: '15' }), '1') // linha sem valor não passa
  assert.equal(await filtrar('credito_liquido', { vazio: true }), '100,1,3,4')
  assert.equal(await filtrar('credito_liquido', { igual: '8.300,00' }), '2') // M-806: 10.000 − 1.000 − 700 (sem o 1%)
  assert.equal(await filtrar('credito_liquido', { igual: '8.200,00' }), '')
  // Datas: os dois dias contam; ano pela metade não filtra.
  assert.equal(await filtrar('atualizado', { de: '2026-02-10', ate: '2026-03-10' }), '2,4')
  assert.equal(await filtrar('atualizado', { ate: '2026-01-10' }), '1')
  assert.equal(await filtrar('atualizado', { ate: '0002-01-10' }), '100,1,2,3,4')
  assert.equal(await filtrar('atualizado', { vazio: true, de: '2026-01-01' }), '100,3')
  assert.equal(await filtrar('finalizado', { de: '2026-11-06', ate: '2026-11-06' }), '1') // 10/01 + 300 dias
  assert.equal(p.layoutLigado.value, false)

  // Atualizar relê com a busca e os filtros mantidos.
  p.busca.value = '2122/'
  await p.load()
  assert.equal(await ids(), '2')
  p.busca.value = ''
  await vue.nextTick()

  // ── O quadro "Imposto [7] %" da barra (M-806) ──
  {
    const l2 = p.rows.value.find((r) => r.id === '2')
    const naCelula = (chave) => reais(p.textoDaCelula(l2, col(chave)))
    assert.deepEqual([naCelula('imposto7'), naCelula('credito_liquido')], ['R$ 700,00', 'R$ 8.300,00'])
    const escrever = async (texto) => {
      doImposto.length = 0
      p.editandoImposto.value = true
      p.textoImposto.value = texto
      await p.gravarImposto()
      return doImposto.map((x) => x.body)
    }
    // 8: grava e as duas colunas mudam na hora, sem reler as cotas.
    chamadas.length = 0
    assert.deepEqual(await escrever('8'), [{ percentual: 8 }])
    assert.deepEqual([p.percentual.value, p.textoImposto.value, p.editandoImposto.value, naCelula('imposto7'), naCelula('credito_liquido')], [8, '8', false, 'R$ 800,00', 'R$ 8.200,00'])
    assert.deepEqual(chamadas, [], 'sem reler as cotas')
    // O mesmo número (com vírgula, ponto ou zeros): não grava.
    for (const t of ['8', '8,0', '8.00', ' 8 ', '008']) {
      assert.deepEqual(await escrever(t), [], t)
      assert.equal(p.textoImposto.value, '8', t)
    }
    // Inválido ou vazio: volta ao gravado, sem gravar.
    for (const t of ['', ' ', 'abc', '101', '-1', '7,555', '7%', '1.000']) {
      assert.deepEqual(await escrever(t), [], t)
      assert.equal(p.textoImposto.value, '8', t)
    }
    // Vírgula: vai com ponto (número); o quadro mostra com vírgula.
    assert.deepEqual(await escrever('7,5'), [{ percentual: 7.5 }])
    assert.deepEqual([p.textoImposto.value, naCelula('imposto7'), naCelula('credito_liquido')], ['7,5', 'R$ 750,00', 'R$ 8.250,00'])
    assert.deepEqual(await escrever('0'), [{ percentual: 0 }])
    assert.deepEqual([p.textoImposto.value, naCelula('imposto7'), naCelula('credito_liquido')], ['0', 'R$ 0,00', 'R$ 9.000,00'])
    assert.deepEqual(await escrever('7.5'), [{ percentual: 7.5 }])
    // Erro na gravação: volta ao gravado, com o aviso de sempre.
    servidor.aoGravarImposto = () => { throw { data: { detail: [{ loc: ['body', 'percentual'], msg: 'Value error, o % do imposto vai de 0 a 100' }] } } }
    assert.deepEqual(await escrever('9'), [{ percentual: 9 }])
    assert.deepEqual([p.percentual.value, p.textoImposto.value, naCelula('imposto7')], [7.5, '7,5', 'R$ 750,00'])
    assert.equal(p.errorText.value, 'Falha ao salvar o % do imposto: percentual: o % do imposto vai de 0 a 100')
    servidor.aoGravarImposto = () => { throw new Error('rede') }
    await escrever('9')
    assert.equal(p.errorText.value, 'Falha ao salvar o % do imposto: O servidor não respondeu, tente de novo')
    servidor.aoGravarImposto = null
    // Duas seguidas: uma depois da outra, a última vale.
    doImposto.length = 0
    let soltarPut
    servidor.aoGravarImposto = () => new Promise((r) => { soltarPut = r; servidor.aoGravarImposto = null })
    p.textoImposto.value = '6'
    const primeira = p.gravarImposto()
    await dormir(5)
    p.textoImposto.value = '5'
    const segunda = p.gravarImposto()
    await dormir(5)
    assert.equal(doImposto.length, 1, 'a 2ª espera a 1ª')
    soltarPut()
    await Promise.all([primeira, segunda])
    assert.deepEqual([doImposto.map((x) => x.body), p.percentual.value, p.textoImposto.value], [[{ percentual: 6 }, { percentual: 5 }], 5, '5'])
    assert.deepEqual(await escrever('7,5'), [{ percentual: 7.5 }])
    // Revisão: 7,5 → 8 (ainda gravando) → 7,5 de novo: o "mudou?" compara com o 8 que está indo, então
    // os dois vão e vale o último (antes o 7,5 era comparado com o 7,5 gravado e se perdia).
    doImposto.length = 0
    let soltar8
    servidor.aoGravarImposto = () => new Promise((r) => { soltar8 = r; servidor.aoGravarImposto = null })
    p.textoImposto.value = '8'
    const vai8 = p.gravarImposto()
    await dormir(5)
    p.textoImposto.value = '7,5'
    const volta = p.gravarImposto()
    await dormir(5)
    soltar8()
    await Promise.all([vai8, volta])
    assert.deepEqual([doImposto.map((x) => x.body), p.percentual.value, p.textoImposto.value], [[{ percentual: 8 }, { percentual: 7.5 }], 7.5, '7,5'])
    // E de novo o mesmo, sem gravação indo: não manda nada.
    assert.deepEqual(await escrever('7,5'), [])
    // Revisão: o Atualizar lê o % e, antes da resposta, alguém grava outro: a leitura (mais velha) não
    // troca o que foi gravado.
    doImposto.length = 0
    let soltarGet
    servidor.aoLerImposto = () => new Promise((r) => { soltarGet = r; servidor.aoLerImposto = null })
    const lendo = p.lerImposto()
    await dormir(5)
    servidor.imposto = 7.5 // o GET vai responder 7,5 (o de antes)
    const gravaNoMeio = escrever('9')
    await dormir(5)
    servidor.imposto = 7.5
    soltarGet()
    await Promise.all([lendo, gravaNoMeio])
    assert.deepEqual([p.percentual.value, p.textoImposto.value], [9, '9'], 'a leitura velha não volta o % para 7,5')
    assert.deepEqual(await escrever('7,5'), [{ percentual: 7.5 }])
    // Revisão: F5 ou fechar a aba com o % digitado e ainda no campo: grava (keepalive, como as células).
    doImposto.length = 0
    p.editandoImposto.value = true
    p.textoImposto.value = '6,25'
    p.gravarAntesDeSair()
    await dormir(5)
    assert.deepEqual(doImposto, [{ method: 'PUT', body: { percentual: 6.25 }, keepalive: true }])
    assert.equal(p.percentual.value, 6.25)
    doImposto.length = 0
    p.gravarAntesDeSair() // sem estar digitando no quadro: nada do %
    await dormir(5)
    assert.deepEqual(doImposto, [])
    assert.deepEqual(await escrever('7,5'), [{ percentual: 7.5 }])
    // Enter sai do campo (e a saída grava); Esc volta ao gravado e sai.
    let saiu = 0
    const tecla = { target: { blur: () => { saiu++ } } }
    p.editandoImposto.value = true
    p.textoImposto.value = '6'
    p.soltarImposto(tecla, false)
    assert.deepEqual([saiu, p.textoImposto.value], [1, '6'])
    p.soltarImposto(tecla, true)
    assert.deepEqual([saiu, p.textoImposto.value, p.editandoImposto.value], [2, '7,5', false])
    // Enquanto se digita no quadro, o Atualizar não troca o que está nele.
    p.editandoImposto.value = true
    p.textoImposto.value = '6'
    await p.load()
    assert.equal(p.textoImposto.value, '6')
    p.editandoImposto.value = false
    // Atualizar relê o % (outra pessoa pode ter trocado).
    servidor.imposto = 7
    await p.atualizar()
    assert.deepEqual([p.percentual.value, p.textoImposto.value, naCelula('imposto7')], [7, '7', 'R$ 700,00'])
    // A leitura do % com erro: quadro vazio, "—" nas duas e o aviso de erro (nunca supor 7).
    servidor.aoLerImposto = () => { throw { data: { detail: { code: 'forbidden' } } } }
    await p.atualizar()
    assert.deepEqual([p.percentual.value, p.textoImposto.value, naCelula('imposto7'), naCelula('credito_liquido'), p.errorText.value], [null, '', '—', '—', 'forbidden'])
    servidor.aoLerImposto = async () => ({})
    servidor.imposto = null // resposta sem o número: também erro
    await p.atualizar()
    assert.deepEqual([p.percentual.value, p.textoImposto.value, p.errorText.value], [null, '', 'sem o % do imposto'])
    // Sem o %, não grava (não há com o que comparar).
    assert.deepEqual(await escrever('7'), [])
    assert.equal(p.textoImposto.value, '')
    servidor.aoLerImposto = null
    servidor.imposto = 7
    await p.atualizar()
    assert.deepEqual([p.percentual.value, p.textoImposto.value, p.errorText.value], [7, '7', null])
    // Quem não edita as células: o quadro só mostra (não grava).
    const leitor = pagina(dados, { auth: { isAdmin: false, user: { permissions: { financeiro_consorcio: { view: true } } } } })
    await leitor.p.load()
    leitor.p.textoImposto.value = '9'
    await leitor.p.gravarImposto()
    assert.deepEqual([leitor.doImposto.map((x) => x.method), leitor.p.textoImposto.value], [['GET'], '7'])
  }

  // ── Auto-save: Crédito, Tab, Lance, Valor parc. em menos de 500 ms = um PATCH com os três ──
  await dormir(600)
  chamadas.length = 0
  const l3 = p.rows.value.find((r) => r.id === '3')
  p.scheduleSave(l3, 'credito', 50000)
  await dormir(200)
  p.scheduleSave(l3, 'lance', 1000)
  p.scheduleSave(l3, 'valor_parc', 0)
  await dormir(650)
  assert.deepEqual(patches(), [{ url: '/api/financeiro/consorcio/3', method: 'PATCH', body: { credito: 50000, lance: 1000, valor_parc: 0 } }])
  // A alienação salva na hora e leva junto o que estava pendente; o timer não dispara de novo.
  chamadas.length = 0
  p.scheduleSave(l3, 'obs', '1% pago')
  l3.alienacao = 'ag. repasse'
  await p.persist(l3, 'alienacao')
  await dormir(650)
  assert.deepEqual(patches().map((c) => c.body), [{ obs: '1% pago', alienacao: 'ag. repasse' }])
  // As 4 opções, A–Z; o "—" vai como '' (a trava do banco de dados).
  assert.deepEqual(p.ALIENACAO_OPTIONS, ['', 'a contemplar', 'ag. repasse', 'pago'])

  // ── Digitar na célula (M-403) ──
  const gravou = async (ms = 650) => { await dormir(ms); const r = patches().map((c) => c.body); chamadas.length = 0; return r }
  chamadas.length = 0
  let c = celula(p, '2', 'credito')
  assert.deepEqual([c.texto(), c.campo.value], ['R$ 10.000,00', '10000,00']) // sem foco; na caixinha
  c.sair() // clicar e sair não grava
  assert.deepEqual(await gravou(), [])
  for (const [colado, mostra, valor] of [['R$ 1.234,56', 'R$ 1.234,56', 1234.56], ['1234.57', 'R$ 1.234,57', 1234.57], ['1.234', 'R$ 1.234,00', 1234], ['0', 'R$ 0,00', 0], ['', '—', null], ['131042,96', 'R$ 131.042,96', 131042.96]]) {
    c = celula(p, '2', 'credito')
    c.digitar(colado)
    assert.equal(c.naTela(), colado) // o texto fica como foi digitado até sair
    c.sair() // antes de 0,5 s
    assert.equal(c.texto(), mostra)
    assert.deepEqual(await gravou(), [{ credito: valor }])
  }
  c = celula(p, '2', 'credito')
  c.digitar('abc')
  c.sair()
  assert.deepEqual([c.texto(), c.campo.value, await gravou()], ['R$ 131.042,96', '131042,96', []])
  // "12a" não vira 12: volta o valor de antes, também no servidor.
  c.digitar('12')
  assert.deepEqual(await gravou(), [{ credito: 12 }])
  c.digitar('12a')
  c.sair()
  assert.equal(c.texto(), 'R$ 131.042,96')
  assert.deepEqual(await gravou(), [{ credito: 131042.96 }])
  // M-806: sem a célula do Imposto 1%; o Imposto é só leitura (sem campo). O Fundo de reserva edita o texto
  // gravado ("2.5%"), e a célula mostra com vírgula.
  assert.ok(!p.COLUNAS.some((x) => x.chave === 'imposto1_manual'))
  assert.equal(col('imposto7').tipo, undefined)
  c = celula(p, '2', 'fundo_reserva')
  assert.deepEqual([c.texto(), c.campo.value], ['2,5%', '2.5%'])
  c.digitar('5.3%')
  c.sair()
  assert.deepEqual([c.texto(), c.campo.value, await gravou()], ['5,3%', '5.3%', [{ fundo_reserva: '5.3%' }]])
  c.digitar('2.5%')
  c.sair()
  assert.deepEqual(await gravou(), [{ fundo_reserva: '2.5%' }])
  // Número e data incompletos (o navegador dá valor vazio) não apagam a célula.
  c = celula(p, '2', 'grupo')
  c.digitar('', true)
  c.sair()
  assert.deepEqual([c.texto(), await gravou()], ['2122', []])
  c = celula(p, '2', 'atualizado')
  assert.deepEqual([c.texto(), c.campo.value], ['10/02/2026', '2026-02-10'])
  c.digitar('', true)
  c.digitar('0002-02-10')
  c.sair()
  assert.deepEqual([c.texto(), c.campo.value, await gravou()], ['10/02/2026', '2026-02-10', []])
  c.digitar('2026-04-13')
  c.sair()
  assert.deepEqual([c.texto(), await gravou()], ['13/04/2026', [{ atualizado: '2026-04-13' }]])
  // Apagar a data parte por parte: o navegador só avisa na primeira (incompleta); grava ao sair.
  c.digitar('', true)
  c.campo.validity.badInput = false
  c.sair()
  assert.deepEqual([c.texto(), await gravou()], ['—', [{ atualizado: null }]])

  // ── Banco (M-447): escolhido no menu da célula, gravado na hora num PATCH só com o banco_id ──
  const textoBanco = (id) => p.textoDaCelula(p.rows.value.find((r) => r.id === id), col('banco'))
  const abrir = (id, sim = true) => p.abrirBanco(p.rows.value.find((r) => r.id === id), sim)
  const escolher = async (id, banco) => { await abrir(id); chamadas.length = 0; await p.escolherBanco(p.rows.value.find((r) => r.id === id), banco) }
  // Como o M-441 responde; `banco` (o texto antigo) nunca é mostrado.
  const gravarBanco = ({ banco_id }) => {
    const b = BANCOS.find((x) => x.id === banco_id)
    return { banco_id, banco_nome: b?.banco ?? null, banco_empresa: b?.empresa ?? null, banco: 'texto antigo' }
  }
  servidor.aoGravar = gravarBanco
  // Abrir lê a lista, a cada vez; Esc e clique fora (o menu avisa que fechou) não gravam.
  for (let vez = 0; vez < 2; vez++) {
    chamadas.length = 0
    const lendo = abrir('2')
    // Lendo, nenhuma caixinha: o 2º Espaço do teclado marcava o "—" e apagava o banco.
    assert.deepEqual([p.menuBanco.value.opcoes, p.menuBanco.value.aviso], [[], 'Carregando...'])
    await lendo
    assert.deepEqual(chamadas.map((x) => x.url), ['/api/bancos/opcoes?para=consorcio'])
    assert.equal(p.menuBanco.value.linha, '2')
    assert.deepEqual(p.menuBanco.value.opcoes.map((o) => o.rotulo), ['—', 'Bradesco · KIA', 'Itaú · Empresa B', 'Itaú · KIA'])
    assert.equal(p.menuBanco.value.aviso, '')
    await abrir('2', false)
    assert.deepEqual([p.menuBanco.value, await gravou()], [null, []])
  }
  // Marcar: a célula mostra só o nome que veio na resposta, e a busca acha por ele.
  await escolher('2', 'b3')
  assert.deepEqual(patches(), [{ url: '/api/financeiro/consorcio/2', method: 'PATCH', body: { banco_id: 'b3' } }])
  assert.deepEqual([p.menuBanco.value, textoBanco('2'), p.rows.value.find((r) => r.id === '2').banco_empresa], [null, 'Itaú', 'KIA'])
  p.busca.value = 'ITAU'
  assert.equal(await ids(), '2')
  await escolher('2', null) // o "—" tira o banco; a linha não some da tela
  assert.deepEqual([textoBanco('2'), await ids(), await gravou()], ['—', '2', [{ banco_id: null }]])
  p.busca.value = ''
  await escolher('2', null) // desmarcar o "—" só fecha
  assert.deepEqual([p.menuBanco.value, await gravou()], [null, []])
  await escolher('2', 'b1')
  await escolher('2', 'b1') // desmarcar o banco grava sem banco
  assert.deepEqual([textoBanco('2'), await gravou()], ['—', [{ banco_id: null }]])
  // Vai sozinho: o que se digitou ao lado segue no PATCH dele.
  celula(p, '2', 'nf').digitar('NF 9')
  await escolher('2', 'b3')
  assert.deepEqual(await gravou(), [{ banco_id: 'b3' }, { nf: 'NF 9' }])
  // Recusa: a mensagem do servidor, e a célula fica como estava.
  servidor.aoGravar = () => { throw { data: { detail: 'Esse banco não está cadastrado em Conta financeira' } } }
  await escolher('2', 'b2')
  assert.deepEqual([textoBanco('2'), p.errorText.value], ['Itaú', 'Falha ao salvar banco: Esse banco não está cadastrado em Conta financeira'])
  // Queda ou erro 500 (sem mensagem do servidor): nada do texto técnico do $fetch.
  const queda = () => { throw Object.assign(new Error('[PATCH] "/api/financeiro/consorcio/2": 500 Internal Server Error'), { data: 'Internal Server Error' }) }
  servidor.aoGravar = queda
  await escolher('2', 'b2')
  assert.deepEqual([textoBanco('2'), p.errorText.value], ['Itaú', 'Falha ao salvar banco: O servidor não respondeu, tente de novo'])
  // Enquanto grava, a célula fica mais clara e o menu da linha não abre; a leitura do Atualizar (a de antes) não troca o banco.
  let responder
  servidor.aoGravar = (corpo) => new Promise((r) => { responder = () => r(gravarBanco(corpo)) })
  let gravando = escolher('2', 'b1')
  await dormir(10)
  await abrir('2')
  assert.equal(p.menuBanco.value, null)
  assert.ok(vue.isReactive(p.bancosGravando)) // senão a célula não muda de cor sozinha
  const claras = async () => (await desenhar(p)).match(/<span class="block truncate opacity-50">[^<]*/g)
  assert.deepEqual(await claras(), ['<span class="block truncate opacity-50">Itaú'])
  servidor.aoLer = async () => { responder(); await gravando }
  await p.load()
  assert.deepEqual([textoBanco('2'), await claras()], ['Bradesco', null])
  servidor.aoLer = null
  gravando = escolher('2', 'b3')
  await dormir(10)
  await p.load() // a resposta chega depois de as linhas serem trocadas
  responder()
  await gravando
  assert.equal(textoBanco('2'), 'Itaú')
  servidor.aoGravar = null
  // Lista vazia e erro na leitura: o aviso no menu, com o "—" no alto.
  for (const [ler, aviso] of [
    [() => [], 'Nenhum banco cadastrado em Conta financeira'],
    [() => { throw { data: { detail: 'Sem permissão' } } }, 'Sem permissão'],
    [queda, 'O servidor não respondeu, tente de novo'],
  ]) {
    servidor.aoLerBancos = ler
    await abrir('2')
    assert.deepEqual([p.menuBanco.value.opcoes.map((o) => o.rotulo), p.menuBanco.value.aviso], [['—'], aviso])
  }
  // Rolar a tabela fecha o menu; antes, o foco volta à célula sem rolar até ela.
  const focos = []
  const achar = (seletor) => ({ focus: (o) => focos.push([seletor, o, p.menuBanco.value?.linha]) })
  p.fecharAoRolar({ target: { querySelector: achar } })
  assert.deepEqual([focos, p.menuBanco.value], [[['[data-acao="banco"][data-state="open"]', { preventScroll: true }, '2']], null])
  p.focarMenuBanco({ target: { querySelector: achar } }) // ao abrir, o foco entra no menu
  assert.equal(focos[1][0], '[data-menu-banco]')
  // Duplo clique na caixinha: o 2º clique não entra no campo de outra cota; no campo em foco, vale.
  const clique = (detail, emFoco) => {
    let barrado = false
    p.ignorarSegundoClique({ detail, target: { matches: (s) => s === '.cell-input:not(:focus)' && !emFoco }, preventDefault: () => { barrado = true } })
    return barrado
  }
  assert.deepEqual([clique(1, false), clique(2, false), clique(2, true)], [false, true, false])
  chamadas.length = 0

  // ── A resposta do servidor não troca o que se digita, e nada se perde no Atualizar ──
  servidor.aoLer = () => { c = celula(p, '4', 'credito'); c.digitar('777') } // digitado com a leitura no caminho
  const obs = celula(p, '4', 'obs')
  obs.digitar('nota nova')
  obs.sair()
  await p.load() // antes dos 0,5 s: grava a nota e só então lê
  assert.deepEqual(chamadas.map((x) => x.body ?? x.method), [{ obs: 'nota nova' }, 'GET'])
  assert.equal(c.naTela(), '777')
  c.sair()
  assert.equal(c.texto(), 'R$ 777,00')
  assert.deepEqual((await gravou()).at(-1), { credito: 777 })
  // Digitado enquanto o Atualizar ainda espera uma gravação: também fica.
  let soltar
  const segurar = () => { servidor.aoGravar = () => new Promise((r) => { soltar = r; servidor.aoGravar = null }) }
  segurar()
  servidor.aoLer = null
  celula(p, '1', 'nf').digitar('NF 1')
  const leitura = p.load()
  await dormir(10)
  celula(p, '2', 'obs').digitar('BBB')
  celula(p, '2', 'obs').sair()
  soltar()
  await leitura
  assert.equal(celula(p, '2', 'obs').texto(), 'BBB')
  celula(p, '2', 'nf').digitar('CCC')
  celula(p, '2', 'nf').sair()
  assert.deepEqual((await gravou()).at(-1), { obs: 'BBB', nf: 'CCC' })
  // Digitando na linha que deixa de passar na busca: o Atualizar não a tira da tela.
  p.busca.value = 'velasco'
  assert.equal(await ids(), '4')
  servidor.aoLer = () => { c = celula(p, '4', 'emp'); c.digitar('FI') }
  await p.load()
  assert.equal(await ids(), '4')
  c.sair()
  servidor.aoLer = null
  await p.load()
  assert.equal(await ids(), '4') // o servidor falso não guarda: volta VELASCO
  p.busca.value = ''
  await vue.nextTick()
  servidor.aoLer = () => { throw new Error('fora do ar') }
  await p.load() // a leitura falhou: as linhas ficam, com o aviso
  assert.equal(p.errorText.value, 'fora do ar')
  assert.equal(p.rows.value.length, 4)
  servidor.aoLer = null
  // Uma gravação por vez na linha: a mais velha nunca chega depois da mais nova.
  chamadas.length = 0
  segurar()
  void p.persist(p.rows.value[0], 'obs')
  await dormir(10)
  void p.persist(p.rows.value[0], 'nf')
  await dormir(10)
  assert.equal(patches().length, 1)
  soltar()
  await dormir(10)
  assert.equal(patches().length, 2)
  // Na fila, o valor que vai é o da tela na hora de enviar, mesmo se o Atualizar trocou as linhas.
  chamadas.length = 0
  segurar()
  const velha = p.rows.value[0]
  void p.persist(velha, 'obs')
  await dormir(10)
  p.scheduleSave(velha, 'nf', 'NF 7')
  void p.persist(velha)
  p.rows.value = p.rows.value.map((r) => ({ ...r }))
  p.scheduleSave(p.rows.value[0], 'nf', 'NF 8')
  soltar()
  assert.deepEqual((await gravou()).slice(1), [{ nf: 'NF 8' }])
  // Fechar a aba ou trocar de tela antes dos 0,5 s grava na hora, uma vez só: também o que
  // espera na fila da linha e a data apagada com o campo ainda aberto.
  celula(p, '4', 'nf').digitar('NF 10')
  p.gravarAntesDeSair()
  assert.deepEqual(patches().map((x) => x.body), [{ nf: 'NF 10' }])
  assert.equal((await gravou()).length, 1)
  segurar()
  void p.persist(p.rows.value[0], 'obs')
  await dormir(10)
  p.scheduleSave(p.rows.value[0], 'lance', 66)
  await dormir(550)
  assert.equal(patches().length, 1)
  p.gravarAntesDeSair()
  assert.deepEqual(patches().slice(1).map((x) => x.body), [{ lance: 66 }])
  soltar()
  assert.equal((await gravou()).length, 2)
  c = celula(p, '4', 'atualizado')
  c.digitar('', true)
  c.campo.validity.badInput = false
  p.gravarAntesDeSair()
  assert.deepEqual(patches().map((x) => x.body), [{ atualizado: null }])
  // Excluir a linha com edição pendente (M-576: pela lixeira da barra) não manda PATCH depois.
  chamadas.length = 0
  const sai = p.rows.value[2]
  p.scheduleSave(sai, 'obs', 'x')
  p.selecao.alternar(sai)
  await p.selecao.abrir(p.selecao.excluir)
  await p.selecao.confirmar()
  await dormir(650)
  assert.deepEqual(chamadas.map((x) => [x.method, x.url]), [['POST', '/api/financeiro/consorcio/excluir-varios'], ['GET', '/api/financeiro/consorcio']])
  assert.deepEqual(chamadas[0].body, { ids: [sai.id], confirmados: [], vistos: {} })
  assert.deepEqual(p.rows.value.map((r) => r.id), ['1', '2', '4'])
  // Os de antes (grafias, contas) seguem: a falha de gravar avisa.
  servidor.aoGravar = () => { throw new Error('x') }
  celula(p, '4', 'nf').digitar('NF 11')
  await dormir(650)
  assert.match(p.errorText.value, /^Falha ao salvar nf/)
  // Com o servidor de volta, digitar o mesmo valor grava.
  servidor.aoGravar = null
  chamadas.length = 0
  celula(p, '4', 'nf').digitar('NF 11')
  assert.deepEqual(await gravou(), [{ nf: 'NF 11' }])

  // ── Colunas escondidas, neste navegador ──
  montarTela()
  p.mostrarColuna('banco', false)
  p.mostrarColuna('credito', false)
  await vue.nextTick()
  assert.equal(guardado['consorcio.colunasOcultas'], 'banco,credito')
  for (const [texto, ocultas] of [['nf,coluna_velha,,x', ['nf']], ['{{{', []], ['', []]]) {
    const q = pagina(dados, { guardado: { 'consorcio.colunasOcultas': texto } })
    q.montar()
    assert.deepEqual(q.p.colunasOcultas.value, ocultas, texto)
    assert.ok(q.p.colunasVisiveis.value[0].chave === 'banco') // quem já tinha escolha guardada vê a Banco
  }

  // ── Ordem das colunas (M-470): arrastando a linha no Layout ▾, guardada neste navegador ──
  {
    const CHAVES = p.COLUNAS.map((x) => x.chave)
    const nomeDe = (chave) => NOMES[CHAVES.indexOf(chave)]
    const naOrdem = (q) => q.p.colunasOrdenadas.value.map((x) => x.chave)
    const doMenu = (html) => html.split('data-layout-item="').slice(1).map((x) => x.slice(0, x.indexOf('"')))
    // Sem ordem guardada: a de fábrica. Abrir a tela (e o menu, que aqui sempre se desenha) não grava nada.
    const q = pagina(dados)
    q.montar()
    await q.p.load()
    const h0 = await desenhar(q.p)
    assert.deepEqual([naOrdem(q), doMenu(h0)], [CHAVES, CHAVES])
    assert.deepEqual(Object.keys(q.guardado), [])
    // Guardada estragada (ou não lista): a de fábrica.
    for (const texto of ['{{{', '', '"obs"', 'null', '{"obs":1}']) {
      const e = pagina(dados, { guardado: { 'consorcio.colunasOrdem': texto } })
      e.montar()
      assert.deepEqual(naOrdem(e), CHAVES, texto)
    }

    // O exemplo do pedido: Observação solta antes de Banco (com a NF escondida).
    const guardada = ['obs', ...CHAVES.filter((x) => x !== 'obs')]
    const o = pagina(dados, { guardado: { 'consorcio.colunasOrdem': JSON.stringify(guardada), 'consorcio.colunasOcultas': 'nf' } })
    assert.deepEqual(naOrdem(o), CHAVES) // antes de montar (no servidor): a de fábrica
    o.montar()
    await o.p.load()
    const h1 = await desenhar(o.p)
    const visiveis = guardada.filter((x) => x !== 'nf')
    // Menu: a lista inteira (a escondida também); cabeçalho e células: as visíveis, nessa ordem.
    assert.deepEqual(doMenu(h1), guardada)
    const cabecalho = entre(h1, '<thead', '</thead>')
    assert.deepEqual(textos(cabecalho, 'th'), ['', ...visiveis.map(nomeDe)]) // M-576: a caixinha em 1º, sem a lixeira
    assert.deepEqual([...cabecalho.matchAll(/style="width:(\d+)px;[^"]*"[^>]*data-coluna="(\w+)"/g)].map((m) => [m[2], Number(m[1])]),
      visiveis.map((x) => [x, LARGURAS[CHAVES.indexOf(x)]]))
    const linhasTabela = entre(h1, '<tbody', '</tbody>').split('<tr').slice(1)
    assert.equal(linhasTabela.length, 4)
    for (const tr of linhasTabela) {
      assert.deepEqual([...tr.matchAll(/data-celula="(\w+)"/g)].map((m) => m[1]), visiveis)
      assert.ok(tr.indexOf('data-coluna="selecao"') < tr.indexOf('data-celula='), 'a caixinha em 1º')
      assert.ok(!tr.includes('Excluir linha'), 'sem a lixeira')
    }
    // Cada uma com o alinhamento de hoje (só a Observação à esquerda), agora em 1º.
    const alinhadas1 = [...h1.matchAll(/<(th|td) class="[^"]*\btext-(left|center)\b[^"]*"[^>]*data-(?:coluna|celula)="(\w+)"/g)].filter((m) => m[3] !== 'selecao')
    assert.equal(alinhadas1.length, 16 * 5)
    for (const m of alinhadas1) assert.equal(m[2], m[3] === 'obs' ? 'left' : 'center', m[3])
    // A ordem não acende o Layout.
    assert.equal(o.p.layoutLigado.value, false)
    assert.doesNotMatch(h1, /bg-primary text-primary-foreground[^"]*"[^>]*data-acao="layout"/)
    // No alto: Marcar todas · Limpar · Ordem original, numa linha, 6px entre eles.
    assert.match(h1, /<div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap px-1 text-xs"><button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas">Marcar todas<\/button><span class="text-muted-foreground">·<\/span><button type="button" class="text-primary hover:underline" data-acao="layout-limpar">Limpar<\/button><span class="text-muted-foreground">·<\/span><button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original">Ordem original<\/button><\/div>/)
    assert.equal((h1.match(/<span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span>/g) || []).length, 17)
    // Recarregar a página mantém.
    const recarregada = pagina(dados, { guardado: { ...o.guardado } })
    recarregada.montar()
    assert.deepEqual(naOrdem(recarregada), guardada)

    // Ordem original: a de fábrica e só a chave nova sai; caixinhas e filtros ficam.
    o.p.marcarValor('emp', 'KIA', false)
    await vue.nextTick()
    o.p.ordemOriginal()
    await vue.nextTick()
    assert.deepEqual(naOrdem(o), CHAVES)
    assert.deepEqual(o.guardado, { 'consorcio.colunasOcultas': 'nf' })
    assert.deepEqual([o.p.colunasOcultas.value, o.p.filtros.emp.desmarcadas, o.p.layoutLigado.value], [['nf'], ['KIA'], true])
    const h2 = await desenhar(o.p)
    assert.deepEqual(textos(entre(h2, '<thead', '</thead>'), 'th'), ['', ...NOMES.filter((n) => n !== 'NF')])
    assert.deepEqual(doMenu(h2), CHAVES)

    // Marcar, desmarcar, Marcar todas e Limpar não mexem na ordem (nem na guardada).
    const r = pagina(dados, { guardado: { 'consorcio.colunasOrdem': JSON.stringify(guardada) } })
    r.montar()
    for (const passo of [
      () => r.p.mostrarColuna('obs', false), () => r.p.marcarColunas(false), () => r.p.marcarColunas(true),
      () => r.p.mostrarColuna('banco', false), () => r.p.mostrarColuna('banco', true),
    ]) {
      passo()
      await vue.nextTick()
      assert.deepEqual(naOrdem(r), guardada)
    }
    assert.equal(r.guardado['consorcio.colunasOrdem'], JSON.stringify(guardada))
    assert.deepEqual(r.p.colunasVisiveis.value.map((x) => x.chave), guardada)
    // O desenho do arrasto mora na peça comum (assets/css/ordemColunas.css), não aqui; sem o draggable do molde.
    assert.doesNotMatch(descriptor.styles.map((s) => s.content).join('\n'), /ordem-/)
    assert.doesNotMatch(tpl, /draggable|@drag/)
    assert.match(tpl, /@pointerdown="pegarColuna\(c\.chave, \$event\)"/)
  }

  // ── A tela desenhada ──
  const t = pagina(dados)
  await t.p.load()
  let h = await desenhar(t.p)
  assert.deepEqual(textos(entre(h, '<thead', '</thead>'), 'th'), ['', ...NOMES])
  assert.deepEqual([...entre(h, '<thead', '</thead>').matchAll(/style="width:(\d+)px;min-width:(\d+)px;?"/g)].map((m) => [Number(m[1]), Number(m[2])]), LARGURAS.map((l) => [l, l]))
  // A coluna cresce com o valor (R$ 10.024,00 saía "R$ 10.024,…"); só Banco e Observação cortam.
  assert.doesNotMatch(tpl, /table-fixed/)
  for (const m of h.matchAll(/<td class="([^"]*)"[^>]*data-celula="(\w+)"/g)) {
    const corta = ['banco', 'obs'].includes(m[2])
    assert.deepEqual([m[1].includes('max-w-0'), m[1].includes('whitespace-nowrap')], [corta, !corta], m[2])
  }
  // M-806: uma coluna "Imposto", sem a Imposto 1% (nem a dica dela).
  assert.doesNotMatch(h.replace(/<!--[\s\S]*?-->/g, ''), /Imposto 1%|Imposto 7%|Em branco calcula sozinho|1% do crédito/)
  assert.match(h, /<th class="h-\[34px\] px-1\.5 py-\[5px\] text-center" style="width:84px;min-width:84px;" data-coluna="imposto7"[^>]*>Imposto<\/th>/)
  // Tudo no centro por classe, menos a Observação (título e células).
  const alinhadas = (tag) => [...h.matchAll(new RegExp(`<${tag} class="[^"]*\\btext-(left|center)\\b[^"]*"[^>]*data-(?:coluna|celula)="(\\w+)"`, 'g'))].filter((m) => m[2] !== 'selecao')
  for (const tag of ['th', 'td']) {
    assert.equal(alinhadas(tag).length, 17 * (tag === 'th' ? 1 : 4))
    for (const m of alinhadas(tag)) assert.equal(m[1], m[2] === 'obs' ? 'left' : 'center', m[2])
  }
  // Linha 2: o texto de cada célula; o campo editável está sempre lá, com o valor puro.
  const linhaDe = (n) => h.split('<tr').slice(1).filter((x) => x.includes('data-celula'))[n]
  assert.deepEqual([...linhaDe(1).matchAll(/<span class="block truncate[^"]*">([^<]*)</g)].map((m) => reais(m[1])),
    ['—', 'R$ 10.000,00', 'LOCAGIL', '2122', '261', 'pago', '—', '20', 'R$ 1.000,00', 'R$ 700,00', 'R$ 100,00', 'R$ 2.000,00', '10/02/2026', '03/10/2027', 'R$ 8.300,00', '2,5%', '—'])
  assert.doesNotMatch(h, /block truncate text-muted-foreground/, 'sem o cinza do 1% automático')
  assert.match(linhaDe(1), /value="10000,00"/)
  assert.match(linhaDe(1), /value="2\.5%"/, 'o Fundo de reserva edita o texto gravado')
  assert.equal((linhaDe(1).match(/<(input|select)\b/g) || []).length, 12) // e o Banco, que abre o menu
  assert.match(h, /placeholder="Buscar por grupo, cota, empresa, NF ou observação\.\.\."/)
  assert.deepEqual(textos(entre(h, 'data-barra-consorcio', '<table'), 'button').filter((x) => ['Layout', 'Atualizar', 'Incluir', 'Nova linha'].includes(x)), ['Layout', 'Atualizar', 'Incluir'])
  // M-806: o quadro "Imposto [7] %" depois do Incluir (antes da peça da seleção), da altura dos botões
  // (28px) e com borda; "Imposto" e "%" em 12px; a caixinha de 36×20px, número em 14px no centro.
  const barra = entre(h, 'data-barra-consorcio', 'data-moldura').replace(/<!--[\s\S]*?-->/g, '')
  assert.ok(barra.indexOf('data-acao="incluir"') < barra.indexOf('data-imposto') && barra.indexOf('data-imposto') < barra.indexOf('data-selecao'))
  const quadro = entre(barra, '<label class="flex h-7', '</label>')
  assert.match(quadro, /^<label class="flex h-7 shrink-0 items-center gap-1 rounded-md border border-input bg-background px-2" data-imposto title="O % do imposto de todas as cotas com lance\. Enter ou sair do campo grava\.">/)
  assert.match(quadro, /<span class="text-xs">Imposto<\/span><input type="text" inputmode="decimal" autocomplete="off" aria-label="% do imposto" class="h-5 min-h-0 w-9 rounded border border-input bg-background px-0\.5 text-center text-sm read-only:border-transparent" data-imposto-campo value="7"><span class="text-xs">%<\/span>$/)
  assert.match(tpl, /@blur="gravarImposto"\s+@keydown\.enter\.prevent="soltarImposto\(\$event, false\)"\s+@keydown\.esc\.prevent="soltarImposto\(\$event, true\)"/)
  for (const fora of ['Recarregar', 'Limpar filtros', 'Todas<', 'Bling', '4 linhas<']) assert.ok(!h.includes(fora), fora)
  for (const fora of ['Nova linha', 'Excluir linha']) assert.ok(!h.replace(/<!--[\s\S]*?-->/g, '').includes(fora), fora) // M-576
  // M-576: o contador da peça, à direita da barra; a caixinha na frente de cada linha.
  assert.match(entre(h, 'data-barra-consorcio', '<table'), /<div data-selecao>4 linhas · 0 selecionadas<\/div>/)
  assert.equal((entre(h, '<tbody', '</tbody>').match(/<td class="h-\[34px\] px-2 py-0 text-center" data-coluna="selecao"><span data-caixa-selecao="\w+"><\/span><\/td>/g) || []).length, 4)
  // Layout: 18 caixinhas na ordem da tabela; "Filtrar" em 11. Sem ordem guardada, a de fábrica;
  // cada linha com a alça (M-470) antes do label, fora dele.
  const itens = h.split('data-layout-item="').slice(1)
  assert.deepEqual(itens.map((x) => textos(x.slice(x.indexOf('<label'), x.indexOf('</label>')), 'span')[0]), NOMES)
  for (const x of itens) assert.match(x, /^\w+"><span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span><label /)
  assert.deepEqual(itens.map((x, i) => [NOMES[i], />\s*Filtrar\s*</.test(x)]).filter((x) => x[1]).map((x) => x[0]),
    ['Empresa', 'Grupo', 'Cota', 'Alienação', 'Parcela a pagar', 'Devedor', 'Atualizado', 'Finalizado', 'Crédito líquido', 'Fundo de reserva', 'Observação'])
  // Quadro com mais de 12 valores ganha a busca.
  t.p.alternarQuadro('cota')
  assert.doesNotMatch(await desenhar(t.p), /placeholder="Buscar\.\.\."/)
  t.p.rows.value = Array.from({ length: 13 }, (_, i) => linha({ id: `c${i}`, cota: i + 1 }))
  assert.match(await desenhar(t.p), /placeholder="Buscar\.\.\."/)
  // "Nenhuma linha": o colspan conta as colunas à vista.
  t.p.busca.value = 'xyz'
  await vue.nextTick()
  assert.match(await desenhar(t.p), /<td colspan="18"[^>]*>\s*Nenhuma linha\s*<\/td>/)
  t.p.mostrarColuna('banco', false)
  t.p.mostrarColuna('credito', false)
  h = await desenhar(t.p)
  assert.match(h, /<td colspan="16"/)
  assert.deepEqual(textos(entre(h, '<thead', '</thead>'), 'th').slice(0, 3), ['', 'Empresa', 'Grupo'])
  // Sem excluir: sem a lixeira (M-576: a da barra fica desligada, tests/consorcio-lote-m576.cjs).
  // Sem editar: só texto, sem campo e sem + Incluir.
  const perm = (edit) => ({ isAdmin: false, user: { permissions: { financeiro_consorcio: { view: true, edit } } } })
  for (const [edit, campos] of [[true, 12 * 4], [false, 0]]) {
    const q = pagina(dados, { auth: perm(edit) })
    await q.p.load()
    h = await desenhar(q.p)
    const tabela = entre(h, '<table', '</table>')
    assert.equal((tabela.match(/<(input|select)\b/g) || []).length, campos)
    assert.equal((tabela.match(/data-acao="banco"/g) || []).length, edit ? 4 : 0)
    assert.ok(!tabela.includes('Excluir linha'))
    assert.equal(h.includes('data-acao="incluir"'), edit)
    assert.equal(textos(entre(h, '<thead', '</thead>'), 'th').length, 18) // a caixinha (desligada) e as 17
    assert.ok(reais(tabela).includes('R$ 10.000,00'))
    // M-806: o quadro do % aparece para os dois; quem não edita só vê (somente leitura, sem a dica de gravar).
    const quadroDe = entre(h, '<label class="flex h-7', '</label>')
    const campoDe = quadroDe.match(/<input [^>]*data-imposto-campo[^>]*>/)[0]
    assert.ok(campoDe.includes('value="7"'))
    assert.equal(/ readonly[ >]/.test(campoDe), !edit)
    assert.equal(quadroDe.includes('Enter ou sair do campo grava'), edit)
  }

  // O menu do Banco desenhado: o gravado marcado, escolha única; a célula, só o nome do banco.
  const m = pagina([linha({ id: '1', banco_id: 'b3', banco_nome: 'Itaú', banco_empresa: 'KIA', banco: 'texto antigo' })])
  await m.p.load()
  await m.p.abrirBanco(m.p.rows.value[0], true)
  h = entre(await desenhar(m.p), 'data-celula="banco"', '</td>')
  assert.deepEqual(textos(h, 'label'), ['—', 'Bradesco · KIA', 'Itaú · Empresa B', 'Itaú · KIA'])
  assert.deepEqual(h.match(/<input[^>]*>/g).map((x) => / checked/.test(x)), [false, false, false, true])
  assert.equal(textos(h, 'span')[0], 'Itaú')
  assert.ok(!h.includes('texto antigo'))

  // ── No código da tela ──
  assert.match(tpl, /:open="menuBanco\?\.linha === row\.id" @update:open="abrirBanco\(row, \$event\)"/) // Esc e clique fora
  assert.match(tpl, /data-acao="banco"\s+@click\.capture="\$event\.detail > 1 && \$event\.stopPropagation\(\)"/) // duplo clique
  assert.match(tpl, /data-moldura @scroll\.passive="fecharAoRolar" @mousedown="ignorarSegundoClique"/)
  assert.match(tpl, /@open-auto-focus="focarMenuBanco"/)
  assert.match(tpl, /@wheel\.passive="soltarNaRodinha\(c, \$event\)"/) // a rodinha trocava o número
  assert.deepEqual(compileStyle({ source: descriptor.styles[0].content, filename, id: 'data-v-x', scoped: true }).errors, [])
  // O load() roda no fim do setup, depois de declarados os filtros.
  assert.match(script, /\nawait load\(\)\n$/)
  console.log('consorcio-filtros-imposto: ok')
})().catch((e) => { console.error(e); process.exit(1) })
