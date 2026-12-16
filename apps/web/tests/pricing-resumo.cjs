// Run from apps/web: node tests/pricing-resumo.cjs
// Tabela de Preços › Resumo (M-222, 01/12/2026): componente PrecosResumo.vue.
// Uma linha por conta em cada execução das Tarefas; barra Plataforma | Contas |
// Equipes | Data | Layout | Excel | Atualizar … "N linha(s)"; Layout com Resumo,
// Erro (Filtrar: Não / Sim) e Melhoria; a tela SEMPRE abre com Erro = Sim e
// trocar de departamento volta para Erro = Sim (zerar próprio). Executa as
// funções e computeds reais do componente (sem DOM; API de mentira) com o
// exemplo do pedido (Celular: 10 linhas, 4 com erro) e confere o template;
// compila o SFC inteiro no fim.
// 04/12/2026 (pedido do Marco): o Resumo subiu com as Tarefas para a linha dos departamentos
// e mostra o de TODOS (prop `departamentos`: uma leitura por departamento, as mesmas linhas
// juntas), com o filtro Departamento ▾ e a coluna Departamento. Com um departamento só (as
// props de antes) é a tela de antes.
// 04/12/2026 (pedido do Marco, depois): clicar na linha abre, embaixo dela, a Tarefa, o
// Resumo, o detalhe do erro e a Melhoria por inteiro; clicar de novo fecha (caso 7b).
// M-479 (04/12/2026): as colunas do Layout na ordem da tabela, que muda arrastando a linha (o
// arrasto e a ordem guardada em pricing-resumo-ordem-colunas.cjs).
// M-728 (10/12/2026): a área Contas (`ehContas`, `semCentro`) é conferida em
// contas-gerente-resumo-m728.cjs; aqui, só que a Vendas continua a mesma.
// M-828 (13/12/2026): a coluna Erro (Sim/Não) saiu da tela, do Layout e do Excel; o "Resumo" se chama
// "Erro" (chave 'resumo'); a Melhoria é o campo `melhoria_equipe` digitado na linha. A leitura com
// Erro = Sim (erro=true) continua igual, só sem o Filtrar dele no Layout (o botão Layout não acende por
// ele). O resto do M-828 (símbolo, título da Tarefa, Melhoria, excluir em massa) em gerentes-m828.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../components/PrecosResumo.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const setup = descriptor.scriptSetup.content
const tpl = descriptor.template.content
const source = ts.createSourceFile(filename, setup, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)

const js = (t) => {
  const out = ts.transpileModule(t, { compilerOptions: { target: ts.ScriptTarget.ES2022 }, reportDiagnostics: true })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
const declaracao = (nome) => {
  const st = source.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === nome)))
  assert.ok(st, `${nome} existe no componente`)
  return js(st.getText(source))
}
const ref = (v) => ({ value: v })
const computed = (fn) => ({ get value() { return fn() } })
const PV = require('./plataformas-vendas-duble.cjs')
function modulo(nomes, ctx, expor, extra = '') {
  // M-722: a Vendas (e as outras áreas) não são a Marketing, a menos que o caso diga. M-728: nem a
  // Contas (e têm o centro da Vendas).
  // M-769 (11/12/2026): o nome da plataforma vem do cadastro (dublê com as 11 de hoje).
  for (const [nome, valor] of [['ehMkt', false], ['ehContas', false], ['semCentro', false], ['nomeNaVendas', PV.vendas().nomeNaVendas]]) {
    if (!(nome in ctx) && !nomes.includes(nome)) ctx = { ...ctx, [nome]: valor }
  }
  const chaves = ['ref', 'computed', ...Object.keys(ctx)]
  const corpo = nomes.map(declaracao).join('\n')
  return new Function(...chaves, `${corpo}\n${extra}\nreturn { ${expor.join(', ')} }`)(ref, computed, ...Object.values(ctx))
}

const BASE = ['rotuloPlataforma', 'compararAZ', 'FORMATO_DATA_HORA', 'textoDataHora', 'textoEquipe',
  'ordenarLinhas', 'SEM_EQUIPE', 'EQUIPE_EXCLUIDA', 'chaveConta', 'chavesEquipe', 'opcoesPlataforma', 'opcoesContas', 'opcoesEquipe',
  'ITENS_LAYOUT', 'OPCOES_FILTRO', 'filtrosIniciais', 'filtrarLinhas', 'OPCOES_DATA', 'diasAntes', 'periodoInvalidoEm',
  'intervaloDaData', 'linhasExcel', 'slugDepartamento', 'COLUNAS_FIXAS', 'lerColunasOcultas']
const P = modulo(BASE, {}, BASE)
{
  // M-769: os nomes do cadastro (os de hoje); renomeado o ml, o Resumo mostra o nome novo; fora do cadastro, o código.
  assert.deepEqual(['mercadolivre', 'aliexpress', 'tiktok', 'xyz'].map(P.rotuloPlataforma), ['ML', 'AliExpress', 'TikTok', 'xyz'])
  const ren = PV.ONZE.map((p) => (p.codigo === 'ml' ? { ...p, nome: 'Mercado Livre' } : p))
  const R = modulo(['rotuloPlataforma'], { nomeNaVendas: PV.vendas(ren).nomeNaVendas }, ['rotuloPlataforma'])
  assert.equal(R.rotuloPlataforma('mercadolivre'), 'Mercado Livre')
  console.log('pricing-resumo: nomes do cadastro (M-769) ok')
}
// M-721: o Filtrar das 9 colunas (dependências de filtroLinhaLigado, marcarTodasDoFiltro, linhasFiltradas…).
const FILTRAR_M721 = ['COLUNAS_FIXAS', 'fixasNoLayout', 'filtrosColunas', 'buscasTexto', 'buscaDoFiltro', 'FILTROS_DE_TEXTO',
  'OPCOES_TEXTO', 'VAZIO_DO_FILTRO', 'ehFiltroDeTexto', 'semAcento', 'QUEBRA_TAREFA', 'NUMERO_DO_ITEM', 'COMECA_COM_NUMERO', 'separarNumeros', 'espacoDepoisDoNumero', 'itensDaTarefa', 'tituloDaTarefa', 'FORMATO_DATA_HORA', 'textoDataHora',
  'diaDaLinha', 'textoDaMelhoria', 'valoresDaLinha', 'opcoesPlataforma', 'opcoesContas', 'opcoesEquipe', 'plataformasPresentes',
  'contasPresentes', 'equipesPresentes', 'opcoesDasLinhas', 'opcoesDaColuna', 'desmarcadosDa', 'filtrarColuna', 'opcoesNaCaixa',
  'buscarTexto', 'passaNasColunas']

// O exemplo do pedido (Celular, Amazon): tarefa de cobrança dos anúncios às
// 13:24 e de preços às 12:39 (Brasília), 5 contas cada; atlas e vortan com erro.
// M-931: o servidor manda o número gravado e o Nome de hoje do cadastro ('1 / 2' → as duas).
const equipesDe = (texto) => (texto ? texto.split(' / ').map((n) => ({ numero: Number(n), nome: `Equipe ${n}` })) : [])
let n = 0
const linha = (lote, hora, tarefa, conta, equipe, erro, extra = {}) => ({
  id: `r${++n}`, lote_id: lote, tarefa_id: `t-${lote}`, conta_id: `c-${conta}`, plataforma: 'amazon', conta, equipe, equipes: equipesDe(equipe),
  tarefa, executada_em: `2026-12-01T${hora}:00-03:00`, modo: 'equipe',
  resumo: erro ? 'Não cobrada: ninguém da equipe 2 tem Threema' : `Cobrança enviada à equipe ${equipe}`,
  erro, erro_detalhe: erro ? 'sem Threema' : null, melhoria: null, melhoria_por_nome: null, melhoria_em: null, ...extra,
})
const ANUNCIOS = 'Corrigir os anúncios com pendência no DaVinci'
const PRECOS = 'Conferir os preços das contas'
// Fora de ordem de propósito: a tela ordena (mais novas primeiro; no mesmo
// disparo, plataforma e conta A–Z).
const EXEMPLO = [
  linha('L2', '12:39', PRECOS, 'VR', '2', false),
  linha('L2', '12:39', PRECOS, 'vortan', '1', true),
  linha('L1', '13:24', ANUNCIOS, 'nexus', '2', false),
  linha('L1', '13:24', ANUNCIOS, 'VR', '2', false),
  linha('L2', '12:39', PRECOS, 'atlas', '2', true),
  linha('L1', '13:24', ANUNCIOS, 'vortan', '1', true),
  linha('L2', '12:39', PRECOS, 'kia', '1', false),
  linha('L1', '13:24', ANUNCIOS, 'atlas', '2', true),
  linha('L2', '12:39', PRECOS, 'nexus', '2', false),
  linha('L1', '13:24', ANUNCIOS, 'kia', '1', false),
]

// ---------- 1) Data e hora: "01/12/2026 13:24", no horário de Brasília
{
  assert.equal(P.textoDataHora('2026-12-01T16:24:00Z'), '01/12/2026 13:24', 'UTC vira Brasília')
  assert.equal(P.textoDataHora('2026-12-01T13:24:00-03:00'), '01/12/2026 13:24')
  assert.equal(P.textoDataHora('2026-12-01T13:24:59.999-03:00'), '01/12/2026 13:24', 'sem segundos')
  assert.equal(P.textoDataHora('2026-12-02T03:05:00Z'), '02/12/2026 00:05', 'meia-noite é 00, não 24')
  assert.equal(P.textoDataHora('2027-01-01T02:59:00Z'), '31/12/2026 23:59', 'dia de Brasília, não o de UTC')
  assert.equal(P.textoDataHora(null), '—')
  assert.equal(P.textoDataHora('não é data'), '—')
  // O formato é do componente, não do fuso do navegador.
  assert.match(setup, /timeZone: 'America\/Sao_Paulo'/)
  assert.match(setup, /hourCycle: 'h23'/)
  console.log('pricing-resumo: data e hora ok')
}

// ---------- 2) ordem, equipe e opções dos filtros
{
  const ordem = P.ordenarLinhas(EXEMPLO)
  assert.deepEqual(ordem.map((l) => `${l.executada_em.slice(11, 16)} ${l.conta}`), [
    '13:24 atlas', '13:24 kia', '13:24 nexus', '13:24 vortan', '13:24 VR',
    '12:39 atlas', '12:39 kia', '12:39 nexus', '12:39 vortan', '12:39 VR',
  ])
  assert.notEqual(ordem, EXEMPLO, 'não mexe na lista que veio do servidor')
  // No mesmo disparo, contas com segundos de diferença ficam juntas e em A–Z
  // (plataforma, depois conta); um disparo mais novo vem antes.
  const lote = [
    linha('A', '10:00', 'x', 'zeta', '1', false, { executada_em: '2026-12-01T10:00:09-03:00', plataforma: 'shopee' }),
    linha('A', '10:00', 'x', 'beta', '1', false, { executada_em: '2026-12-01T10:00:01-03:00', plataforma: 'shopee' }),
    linha('A', '10:00', 'x', 'alfa', '1', false, { executada_em: '2026-12-01T10:00:05-03:00', plataforma: 'mercadolivre' }),
    linha('B', '10:05', 'y', 'gama', '1', false),
  ]
  assert.deepEqual(P.ordenarLinhas(lote).map((l) => `${l.lote_id} ${P.rotuloPlataforma(l.plataforma)} ${l.conta}`),
    ['B Amazon gama', 'A ML alfa', 'A Shopee beta', 'A Shopee zeta'])
  // Equipe (M-931): o Nome do cadastro em A–Z, com o número pelo valor; a excluída do cadastro
  // (número sem nome) é um "—" só, no fim; sem equipe (ou sem o campo), "—".
  const com = (...pares) => ({ equipes: pares.map(([numero, nome]) => ({ numero, nome })) })
  assert.equal(P.textoEquipe(com([1, 'Equipe 1'])), 'Equipe 1')
  assert.equal(P.textoEquipe(com([1, 'Equipe 1'], [2, 'Equipe 2'])), 'Equipe 1 / Equipe 2')
  assert.equal(P.textoEquipe(com([2, 'Equipe 10'], [3, 'Londres'], [10, 'Equipe 2'])), 'Equipe 2 / Equipe 10 / Londres')
  assert.equal(P.textoEquipe(com()), '—')
  assert.equal(P.textoEquipe({}), '—')
  assert.equal(P.textoEquipe(com([4, null])), '—')
  assert.equal(P.textoEquipe(com([4, null], [5, null])), '—')
  assert.equal(P.textoEquipe(com([4, null], [2, 'Equipe 2'], [5, null])), 'Equipe 2 / —')
  assert.deepEqual(P.chavesEquipe(com([1, 'Equipe 1'], [2, 'Equipe 2'])), ['1', '2'])
  assert.deepEqual(P.chavesEquipe(com([4, null], [2, 'Equipe 2'], [5, null])), ['2', 'excluida'])
  assert.deepEqual(P.chavesEquipe(com([4, null])), ['excluida'])
  assert.deepEqual(P.chavesEquipe(com()), ['sem'])
  assert.deepEqual(P.chavesEquipe({}), ['sem'])
  // O nome com "/" não é quebrado (antes a tela separava o texto por "/").
  assert.deepEqual(P.chavesEquipe(com([1, 'Sul / Norte'])), ['1'])
  // Opções: A–Z (Plataforma, Contas e Equipes), com "Sem equipe" no fim das Equipes.
  const mistura = [
    ...EXEMPLO,
    linha('L3', '09:00', 'z', 'atlas', null, false, { plataforma: 'shopee' }),
    linha('L3', '09:00', 'z', 'Fiore', '1 / 2', false, { plataforma: 'mercadolivre' }),
    linha('L3', '09:00', 'z', 'eron', '10', false, { plataforma: 'tiktok' }),
  ]
  assert.deepEqual(P.opcoesPlataforma(mistura).map((o) => o.rotulo), ['Amazon', 'ML', 'Shopee', 'TikTok'])
  assert.deepEqual(P.opcoesContas(mistura).map((o) => o.rotulo), ['atlas', 'eron', 'Fiore', 'kia', 'nexus', 'vortan', 'VR'])
  assert.deepEqual(P.opcoesContas(mistura).map((o) => o.valor), ['atlas', 'eron', 'fiore', 'kia', 'nexus', 'vortan', 'vr'])
  assert.deepEqual(P.opcoesEquipe(mistura), [
    { valor: '1', rotulo: 'Equipe 1' }, { valor: '2', rotulo: 'Equipe 2' }, { valor: '10', rotulo: 'Equipe 10' }, { valor: 'sem', rotulo: 'Sem equipe' },
  ])
  // Renomeada entra em A–Z com o mesmo valor; as excluídas são um "—" só, antes do "Sem equipe".
  assert.deepEqual(P.opcoesEquipe([com([4, null]), com(), com([3, 'Equipe 3'], [5, null]), com([1, 'Londres']), com([2, 'Equipe 2'])]), [
    { valor: '2', rotulo: 'Equipe 2' }, { valor: '3', rotulo: 'Equipe 3' }, { valor: '1', rotulo: 'Londres' },
    { valor: 'excluida', rotulo: '—' }, { valor: 'sem', rotulo: 'Sem equipe' },
  ])
  // Filtros da tela: Plataforma, Contas (pelo nome, todas as plataformas), Equipes
  // (conta "1 / 2" passa com qualquer uma marcada) e o Erro do Layout.
  const sem = { plataformas: [], contas: [], equipes: [], erro: new Set() }
  assert.equal(P.filtrarLinhas(mistura, sem).length, 13)
  assert.equal(P.filtrarLinhas(mistura, { ...sem, plataformas: ['amazon'] }).length, 3)
  assert.deepEqual(P.filtrarLinhas(mistura, { ...sem, contas: ['kia', 'nexus', 'vortan', 'vr', 'fiore', 'eron'] }).map((l) => l.plataforma),
    ['amazon', 'amazon', 'shopee'], 'atlas da Amazon e da Shopee')
  assert.deepEqual(P.filtrarLinhas(mistura, { ...sem, equipes: ['2', 'sem', '10'] }).map((l) => l.conta).sort(),
    ['Fiore', 'kia', 'kia', 'vortan', 'vortan'], 'equipe 1 e a "1 / 2"')
  assert.deepEqual(P.filtrarLinhas(mistura, { ...sem, equipes: ['1', '2', '10'] }).map((l) => l.conta), ['atlas'], 'só sem equipe')
  // M-931: "—" (a excluída) e "Sem equipe" são caixas separadas.
  const velhas = [linha('L4', '08:00', 'w', 'antiga', null, false, { equipes: [{ numero: 7, nome: null }] }), linha('L4', '08:00', 'w', 'solta', null, false)]
  assert.deepEqual(P.filtrarLinhas(velhas, { ...sem, equipes: ['sem'] }).map((l) => l.conta), ['antiga'])
  assert.deepEqual(P.filtrarLinhas(velhas, { ...sem, equipes: ['excluida'] }).map((l) => l.conta), ['solta'])
  assert.equal(P.filtrarLinhas(mistura, { ...sem, erro: new Set(['nao']) }).length, 4)
  assert.equal(P.filtrarLinhas(mistura, { ...sem, erro: new Set(['sim']) }).length, 9)
  assert.equal(P.filtrarLinhas(mistura, { ...sem, erro: new Set(['sim', 'nao']) }).length, 0)
  console.log('pricing-resumo: ordem e filtros ok')
}

// ---------- 3) Layout: Resumo, Erro (Filtrar: Não / Sim), Melhoria; abre com Erro = Sim
{
  // M-828: só duas (a chave 'resumo' com o nome "Erro", e a Melhoria).
  assert.deepEqual(P.ITENS_LAYOUT.map((i) => [i.chave, i.rotulo]), [['resumo', 'Erro'], ['melhoria', 'Melhoria']], 'na ordem da tabela (M-479)')
  // M-721: "Filtrar" nas duas (e nas 6 primeiras, fora da ordem: COLUNAS_FIXAS).
  assert.deepEqual(P.ITENS_LAYOUT.filter((i) => i.filtro).map((i) => i.rotulo), ['Erro', 'Melhoria'], '"Filtrar" em todas')
  assert.deepEqual(P.COLUNAS_FIXAS.map((c) => c.rotulo), ['Centro de custo', 'Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora'])
  assert.deepEqual(P.OPCOES_FILTRO.erro.map((o) => o.label), ['Não', 'Sim'])
  assert.deepEqual([...P.filtrosIniciais().erro], ['nao'], 'começa com o "Não" desmarcado (Erro = Sim)')
  assert.notEqual(P.filtrosIniciais().erro, P.filtrosIniciais().erro, 'cada zerar ganha um conjunto novo')
  // Lembradas no navegador: só as colunas (chaves que existem).
  // M-828: a chave 'erro' guardada antes (a coluna Sim/Não) é ignorada.
  assert.deepEqual(P.lerColunasOcultas('erro, melhoria,kit,,resumo'), ['melhoria', 'resumo'])
  assert.deepEqual(P.lerColunasOcultas('conta,data,x'), ['conta', 'data'], 'M-721: as 6 primeiras também')
  assert.deepEqual(P.lerColunasOcultas(null), [])

  const nomes = ['ITENS_LAYOUT', 'OPCOES_FILTRO', 'filtrosIniciais', 'colunasOcultas', 'mostraColuna', 'mostrarColuna',
    'marcarColunasLayout', 'filtrosLinhas', 'filtroLayoutAberto', 'opcaoFiltroMarcada', 'marcarOpcaoFiltro',
    'marcarTodasDoFiltro', 'erroDaBusca', 'filtroLinhaLigado', 'filtroLayoutLigado', 'alternarFiltroLayoutAberto',
    'aoAbrirFecharLayout', 'zerarFiltrosResumo',
    'rotuloPlataforma', 'compararAZ', 'ordenarLinhas', 'SEM_EQUIPE', 'EQUIPE_EXCLUIDA', 'chaveConta', 'chavesEquipe',
    'filtrarLinhas', 'linhas', 'linhasOrdenadas', 'plataformasDesmarcadas', 'contasDesmarcadas', 'equipesDesmarcadas',
    'deptosDesmarcados', 'linhasDosDeptos', 'linhasFiltradas', ...FILTRAR_M721.filter((x) => !['textoDataHora', 'FORMATO_DATA_HORA'].includes(x))]
  let buscas = 0
  const m = modulo(['FORMATO_DATA_HORA', 'textoDataHora', ...nomes],
    { carregar: async () => { buscas++ }, deptos: ref([]), variosDeptos: ref(false) },
    nomes.filter((x) => !['ITENS_LAYOUT', 'OPCOES_FILTRO', 'COLUNAS_FIXAS'].includes(x)))
  m.linhas.value = EXEMPLO
  // Ao abrir: 4 linhas (atlas e vortan, 13:24 e 12:39), todas com erro;
  // "Filtro ligado" e a borda azul no Layout.
  assert.deepEqual(m.linhasFiltradas.value.map((l) => `${l.executada_em.slice(11, 16)} ${l.conta}`),
    ['13:24 atlas', '13:24 vortan', '12:39 atlas', '12:39 vortan'])
  assert.ok(m.linhasFiltradas.value.every((l) => l.erro && !l.melhoria))
  assert.equal(m.filtroLinhaLigado('erro'), true)
  // M-828: o Erro (Sim/Não) não está mais no Layout: não acende o botão (a leitura continua com erro=true).
  assert.equal(m.filtroLayoutLigado.value, false)
  assert.equal(m.opcaoFiltroMarcada('erro', 'sim'), true)
  assert.equal(m.opcaoFiltroMarcada('erro', 'nao'), false)
  // O Erro vai ao servidor (antes do teto de linhas): só "Sim" → erro=true.
  assert.equal(m.erroDaBusca(m.filtrosLinhas.value.erro), 'true')
  // Sem o filtro: 10 linhas, e busca de novo (sem o erro).
  m.marcarOpcaoFiltro('erro', 'nao', true)
  assert.equal(m.linhasFiltradas.value.length, 10)
  assert.equal(m.filtroLinhaLigado('erro'), false)
  assert.equal(m.filtroLayoutLigado.value, false)
  assert.equal(m.erroDaBusca(m.filtrosLinhas.value.erro), null)
  assert.equal(buscas, 1)
  // M-721 (revisão): o título da tarefa é o da sub-aba Tarefas, letra por letra (as funções copiadas
  // do PrecosTarefas.vue são iguais às de lá).
  {
    const fTarefas = path.resolve(__dirname, '../components/PrecosTarefas.vue')
    const setupTarefas = parse(fs.readFileSync(fTarefas, 'utf8'), { filename: fTarefas }).descriptor.scriptSetup.content
    const srcTarefas = ts.createSourceFile(fTarefas, setupTarefas, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
    const texto = (src, nome) => src.statements.find((st) => (ts.isFunctionDeclaration(st) && st.name?.text === nome)
      || (ts.isVariableStatement(st) && st.declarationList.declarations.some((d) => d.name.getText(src) === nome)))?.getText(src)
    for (const n of ['QUEBRA_TAREFA', 'NUMERO_DO_ITEM', 'COMECA_COM_NUMERO', 'separarNumeros', 'espacoDepoisDoNumero', 'itensDaTarefa']) {
      assert.ok(texto(srcTarefas, n), `${n} nas Tarefas`)
      assert.equal(texto(source, n), texto(srcTarefas, n), `${n} igual no Resumo e nas Tarefas`)
    }
    for (const [t, titulo] of [
      ['Conferir preços\n1. Amazon\n2. Shopee', 'Conferir preços'],
      ['Corrigir anúncios 1. Amazon 2. Shopee', 'Corrigir anúncios'],
      ['1. Abrir 2. Salvar', '1. Abrir'],
      ['1.Abrir', '1. Abrir'],
      ['Subir 2.5% no preço', 'Subir 2.5% no preço'],
      ['  \n  ', ''],
      [null, ''],
    ]) assert.equal(m.tituloDaTarefa(t), titulo, JSON.stringify(t))
  }
  m.marcarTodasDoFiltro('erro', false)
  assert.equal(m.linhasFiltradas.value.length, 0, 'Limpar desmarca as duas')
  assert.equal(buscas, 1, 'nenhuma marcada: o servidor não filtra, a tela esconde tudo')
  m.marcarTodasDoFiltro('erro', true)
  assert.equal(m.linhasFiltradas.value.length, 10, 'Marcar todas')
  assert.equal(buscas, 1)
  // Só os acertos: erro=false.
  m.marcarOpcaoFiltro('erro', 'sim', false)
  assert.equal(m.linhasFiltradas.value.length, 6)
  assert.equal(m.erroDaBusca(m.filtrosLinhas.value.erro), 'false')
  assert.equal(buscas, 2)
  // O filtro vale com uma coluna escondida (M-828: a Melhoria; a coluna Erro Sim/Não saiu).
  m.mostrarColuna('melhoria', false)
  assert.equal(m.mostraColuna('melhoria'), false)
  assert.equal(m.linhasFiltradas.value.length, 6)
  // O zerar próprio: volta para Erro = Sim e fecha a caixa aberta; colunas ficam.
  m.alternarFiltroLayoutAberto('erro')
  assert.equal(m.filtroLayoutAberto.value, 'erro')
  m.zerarFiltrosResumo()
  assert.deepEqual([...m.filtrosLinhas.value.erro], ['nao'])
  assert.equal(m.filtroLayoutAberto.value, null)
  assert.equal(m.linhasFiltradas.value.length, 4)
  assert.deepEqual(m.colunasOcultas.value, ['melhoria'], 'as colunas não voltam no zerar')
  // Colunas: uma caixa cada; "Marcar todas · Limpar" do alto só nas colunas.
  m.mostrarColuna('melhoria', true)
  m.mostrarColuna('resumo', false)
  assert.deepEqual(m.colunasOcultas.value, ['resumo'])
  m.marcarColunasLayout(false)
  // M-721: as 9 (o Centro de custo só com mais de um na tela). M-828: sem a Erro (Sim/Não).
  assert.deepEqual(m.colunasOcultas.value, ['plataforma', 'conta', 'equipe', 'tarefa', 'data', 'resumo', 'melhoria'])
  assert.deepEqual([...m.filtrosLinhas.value.erro], ['nao'], 'Limpar das colunas não mexe no filtro')
  m.marcarColunasLayout(true)
  assert.deepEqual(m.colunasOcultas.value, [])
  // Fechar o menu fecha a caixa do filtro.
  m.alternarFiltroLayoutAberto('erro')
  m.aoAbrirFecharLayout(false)
  assert.equal(m.filtroLayoutAberto.value, null)
  // O filtro não é lembrado no navegador: só as colunas vão ao localStorage.
  assert.doesNotMatch(setup, /gravarPreferencia\([^)]*filtrosLinhas/)
  assert.match(setup, /const filtrosLinhas = ref<Record<'erro', Set<string>>>\(filtrosIniciais\(\)\)/)
  assert.doesNotMatch(setup, /gravarPreferencia\([^)]*(filtrosColunas|buscasTexto)/, 'M-721: os Filtrar novos também não')
  assert.match(setup, /watch\(colunasOcultas, \(v\) => gravarPreferencia\(CHAVE_COLUNAS_OCULTAS, v\.join\(','\)\)\)/)
  // M-718: a chave da Vendas continua 'precos.resumo.colunasOcultas' (a das outras áreas, à parte).
  assert.match(setup, /const PREFIXO_GUARDADO = areaDaTela \? `gerente\.\$\{areaDaTela\}\.resumo` : 'precos\.resumo'/)
  assert.match(setup, /const CHAVE_COLUNAS_OCULTAS = `\$\{PREFIXO_GUARDADO\}\.colunasOcultas`/)
  console.log('pricing-resumo: layout ok')
}

// ---------- 4) trocar de departamento: Erro = Sim de novo (zerar próprio)
{
  const st = source.statements.find((s) => ts.isExpressionStatement(s) && ts.isCallExpression(s.expression)
    && s.expression.expression.getText(source) === 'watch'
    && s.expression.arguments[0].getText(source) === "() => deptos.value.map((d) => d.chave).join('|')")
  assert.ok(st, 'watch nos departamentos da tela (o slug; o id da raiz chega depois e não relê)')
  const texto = st.getText(source)
  assert.match(texto, /zerarFiltrosResumo\(\)/)
  assert.doesNotMatch(texto, /zerarFiltrosLinhas/, 'não usa o zerar da Tabela')
  let cb = null
  let carregou = 0
  const props = { segmentId: 'seg-celular', departamentoNome: 'Celular' }
  const nomes = ['OPCOES_FILTRO', 'filtrosIniciais', 'filtrosLinhas', 'filtroLayoutAberto', 'marcarOpcaoFiltro',
    'erroDaBusca', 'zerarFiltrosResumo', 'plataformasDesmarcadas', 'contasDesmarcadas', 'equipesDesmarcadas', 'buscaContas',
    // M-828: sem o campo da Melhoria que abria (editandoId, textoMelhoria, desistirMelhoria): ele fica na linha.
    'linhas', 'cortado', 'deptos', 'deptosDesmarcados', 'abertas',
    // M-721
    'filtrosColunas', 'buscasTexto', 'buscaDoFiltro', 'desmarcadosDa', 'filtrarColuna']
  const m = modulo(nomes, {
    props,
    watch: (fonte, fn) => { assert.equal(fonte(), 'seg-celular'); cb = fn },
    carregar: async () => { carregou++ },
  }, nomes.filter((x) => x !== 'OPCOES_FILTRO'), js(texto))
  m.marcarOpcaoFiltro('erro', 'nao', true)
  m.filtroLayoutAberto.value = 'erro'
  m.plataformasDesmarcadas.value = ['amazon']
  m.contasDesmarcadas.value = ['kia']
  m.equipesDesmarcadas.value = ['sem']
  m.deptosDesmarcados.value = ['seg-celular']
  m.buscaContas.value = 'ki'
  m.abertas.value = new Set(['r1', 'r2'])
  m.linhas.value = EXEMPLO
  m.cortado.value = true
  m.filtrosColunas.value = { tarefa: ['x'], data: ['2026-12-01'] }
  m.buscasTexto.value = { resumo: 'frete' }
  carregou = 0
  cb()
  assert.deepEqual([m.filtrosColunas.value, m.buscasTexto.value], [{}, {}], 'M-721: os Filtrar das colunas zeram')
  assert.deepEqual([...m.filtrosLinhas.value.erro], ['nao'], 'volta para Erro = Sim')
  assert.equal(m.filtroLayoutAberto.value, null)
  assert.deepEqual([m.plataformasDesmarcadas.value, m.contasDesmarcadas.value, m.equipesDesmarcadas.value, m.deptosDesmarcados.value], [[], [], [], []])
  assert.equal(m.buscaContas.value, '')
  assert.equal(m.abertas.value.size, 0, 'as linhas abertas fecham (04/12/2026)')
  assert.deepEqual(m.linhas.value, [], 'nada do departamento anterior fica na tela')
  assert.equal(m.cortado.value, false)
  assert.equal(carregou, 1, 'busca o departamento novo')
  console.log('pricing-resumo: troca de departamento ok')
}

async function main() {
// ---------- 5) Data: as 6 opções, "Escolha uma." e de/ate ao servidor
{
  assert.deepEqual(P.OPCOES_DATA.map((o) => o.rotulo),
    ['Todas as datas', 'Hoje', 'Ontem', 'Últimos 7 dias', 'Últimos 30 dias', 'Período'])
  assert.equal(P.diasAntes('2026-12-01', 1), '2026-11-30')
  assert.equal(P.diasAntes('2026-01-01', 1), '2025-12-31')
  assert.equal(P.diasAntes('2026-03-01', 1), '2026-02-28')
  const hoje = '2026-12-01'
  assert.deepEqual(P.intervaloDaData('todas', hoje, '2026-11-01', hoje), {})
  assert.deepEqual(P.intervaloDaData('hoje', hoje, '', ''), { de: hoje, ate: hoje })
  assert.deepEqual(P.intervaloDaData('ontem', hoje, '', ''), { de: '2026-11-30', ate: '2026-11-30' })
  assert.deepEqual(P.intervaloDaData('dias7', hoje, '', ''), { de: '2026-11-25', ate: hoje }, 'hoje e os 6 de antes')
  assert.deepEqual(P.intervaloDaData('dias30', hoje, '', ''), { de: '2026-11-02', ate: hoje })
  assert.deepEqual(P.intervaloDaData('periodo', hoje, '2026-11-10', '2026-11-20'), { de: '2026-11-10', ate: '2026-11-20' })
  assert.equal(P.periodoInvalidoEm('2026-11-20', '2026-11-10'), true)
  assert.equal(P.periodoInvalidoEm('', '2026-11-10'), true)
  assert.equal(P.periodoInvalidoEm('2026-11-10', '2026-11-10'), false, 'um dia só vale')

  // A busca: o departamento sempre (o id da raiz, ou o slug quando vem); de/ate só com
  // data escolhida; o Erro do Layout (abre em Sim: erro=true).
  const urls = []
  let resposta = { linhas: EXEMPLO, cortado: false }
  const nomes = ['diasAntes', 'intervaloDaData', 'escolhaData', 'periodoDe', 'periodoAte', 'linhas', 'cortado',
    'carregando', 'erroCarga', 'lido', 'seqCarga', 'textoDoErro', 'filtrosIniciais', 'filtrosLinhas', 'erroDaBusca', 'carregar', 'deptos', 'areaDaTela']
  const ctx = {
    props: { segmentId: 'seg-celular' },
    isoToday: () => hoje,
    api: async (url) => { urls.push(url); if (resposta instanceof Error) throw resposta; return resposta },
  }
  const m = modulo(nomes, ctx, nomes)
  const qs = (u) => Object.fromEntries(new URL(u, 'http://x').searchParams)
  {
    // M-718: o Gerente de outra área (o Estoque) lê só a área dele; a frase da tabela vazia espera a
    // primeira leitura (`lido`).
    const urlsEstoque = []
    const e = modulo(nomes, { ...ctx, props: { segmentId: 'seg-celular', area: 'estoque' }, api: async (url) => { urlsEstoque.push(url); return { linhas: [], cortado: false } } }, nomes)
    assert.equal(e.lido.value, false)
    await e.carregar()
    assert.deepEqual(qs(urlsEstoque[0]), { segment_id: 'seg-celular', erro: 'true', area: 'estoque' })
    assert.equal(e.lido.value, true)
    assert.equal(e.linhas.value.length, 0)
  }
  {
    assert.equal(m.periodoDe.value, '2026-12-01', 'Período começa no dia 1 do mês (molde do Faturamento)')
    assert.equal(m.periodoAte.value, hoje)
    await m.carregar()
    assert.ok(urls[0].startsWith('/api/pricing/resumo?'))
    assert.deepEqual(qs(urls[0]), { segment_id: 'seg-celular', erro: 'true' }, 'Todas as datas: sem de/ate')
    assert.equal(m.linhas.value.length, 10)
    assert.equal(m.carregando.value, false)
    m.escolhaData.value = 'dias7'
    await m.carregar()
    assert.deepEqual(qs(urls[1]), { segment_id: 'seg-celular', de: '2026-11-25', ate: hoje, erro: 'true' })
    m.escolhaData.value = 'periodo'
    m.periodoDe.value = '2026-11-10'
    m.periodoAte.value = '2026-11-12'
    await m.carregar()
    assert.deepEqual(qs(urls[2]), { segment_id: 'seg-celular', de: '2026-11-10', ate: '2026-11-12', erro: 'true' })
    // Erro com as duas opções: sem o erro; só "Não": erro=false.
    m.escolhaData.value = 'todas'
    m.filtrosLinhas.value = { erro: new Set() }
    await m.carregar()
    assert.deepEqual(qs(urls[3]), { segment_id: 'seg-celular' })
    m.filtrosLinhas.value = { erro: new Set(['sim']) }
    await m.carregar()
    assert.deepEqual(qs(urls[4]), { segment_id: 'seg-celular', erro: 'false' })
    m.filtrosLinhas.value = m.filtrosIniciais()
    // Com o slug do ?dept= (quem vê a Tabela sem a permissão segmentos não tem o id).
    ctx.props.departamento = 'celular'
    await m.carregar()
    assert.deepEqual(qs(urls[5]), { dept: 'celular', erro: 'true' })
    delete ctx.props.departamento
    resposta = { linhas: EXEMPLO.slice(0, 3), cortado: true }
    await m.carregar()
    assert.equal(m.cortado.value, true)
    // Erro: a mensagem do servidor, e nada da busca anterior na tela.
    resposta = Object.assign(new Error('x'), { data: { detail: 'Sem permissão para ver a Tabela de Preços.' } })
    await m.carregar()
    assert.equal(m.erroCarga.value, 'Sem permissão para ver a Tabela de Preços.')
    assert.deepEqual(m.linhas.value, [])
    // Sem departamento: não busca.
    ctx.props.segmentId = ''
    const antes = urls.length
    await m.carregar()
    assert.equal(urls.length, antes)
    console.log('pricing-resumo: data ok')
  }

  // 04/12/2026: todos os departamentos — a mesma rota, uma leitura por departamento, com a
  // mesma Data e o mesmo Erro; as linhas entram juntas (nenhuma some), cada uma com o dela.
  {
    const DEPTOS = [
      { slug: 'celular', nome: 'Celular', segmentId: 'seg-celular' },
      { slug: 'eletro', nome: 'Eletro', segmentId: 'seg-eletro' },
      { slug: 'mala', nome: 'Mala', segmentId: '' },
    ]
    const pedidos = []
    const porDepto = {
      celular: { linhas: EXEMPLO, cortado: false },
      eletro: { linhas: [linha('E', '09:00', 'Ads do Eletro', 'aguiar', '1', true)], cortado: false },
      mala: { linhas: [linha('M', '08:00', 'Cupom da Mala', 'Poofy', '3', false)], cortado: true },
    }
    const ctxT = {
      props: { departamentos: DEPTOS },
      isoToday: () => hoje,
      api: async (url) => { pedidos.push(url); return porDepto[qs(url).dept] },
    }
    const nomesT = [...nomes, 'variosDeptos', 'nomeDoDepto', 'deptosDesmarcados', 'rotuloFiltroDeptos', 'linhasOrdenadas', 'linhasDosDeptos',
      'linhasFiltradas', 'plataformasDesmarcadas', 'contasDesmarcadas', 'equipesDesmarcadas', 'rotuloPlataforma',
      'compararAZ', 'ordenarLinhas', 'SEM_EQUIPE', 'EQUIPE_EXCLUIDA', 'chaveConta', 'chavesEquipe', 'filtrarLinhas', 'OPCOES_FILTRO',
      // M-721: o Filtrar das colunas que não estão na barra
      'filtrosColunas', 'buscasTexto', 'FILTROS_DE_TEXTO', 'VAZIO_DO_FILTRO', 'semAcento', 'QUEBRA_TAREFA', 'NUMERO_DO_ITEM', 'COMECA_COM_NUMERO', 'separarNumeros', 'espacoDepoisDoNumero', 'itensDaTarefa', 'tituloDaTarefa', 'FORMATO_DATA_HORA',
      'textoDataHora', 'diaDaLinha', 'textoDaMelhoria', 'valoresDaLinha', 'passaNasColunas']
    const t = modulo(nomesT, ctxT, nomesT.filter((x) => x !== 'OPCOES_FILTRO'))
    assert.equal(t.variosDeptos.value, true)
    t.escolhaData.value = 'dias7'
    await t.carregar()
    assert.deepEqual(pedidos.map(qs), [
      { dept: 'celular', de: '2026-11-25', ate: hoje, erro: 'true' },
      { dept: 'eletro', de: '2026-11-25', ate: hoje, erro: 'true' },
      { dept: 'mala', de: '2026-11-25', ate: hoje, erro: 'true' },
    ])
    assert.equal(t.linhas.value.length, 12, 'as 10 do Celular + a do Eletro + a da Mala')
    assert.deepEqual(t.linhas.value.map((l) => l.depto), [...EXEMPLO.map(() => 'celular'), 'eletro', 'mala'])
    assert.deepEqual(t.linhas.value.map(({ depto, ...l }) => l), [...EXEMPLO, ...porDepto.eletro.linhas, ...porDepto.mala.linhas],
      'as mesmas linhas de antes, só juntas')
    assert.equal(t.cortado.value, true, 'o teto do servidor é por departamento: basta um cortar para avisar')
    assert.equal(t.nomeDoDepto('eletro'), 'Eletro')
    // Departamento ▾ (guarda os desmarcados): tira só as linhas daquele departamento.
    t.filtrosLinhas.value = { erro: new Set() }
    assert.equal(t.linhasFiltradas.value.length, 12)
    assert.equal(t.rotuloFiltroDeptos.value, 'Centro de custo')
    t.deptosDesmarcados.value = ['celular']
    assert.deepEqual(t.linhasFiltradas.value.map((l) => [l.depto, l.conta]), [['eletro', 'aguiar'], ['mala', 'Poofy']])
    assert.equal(t.rotuloFiltroDeptos.value, 'Centro de custo (2)')
    t.deptosDesmarcados.value = ['celular', 'eletro', 'mala']
    assert.equal(t.linhasFiltradas.value.length, 0)
    t.deptosDesmarcados.value = []
    // O Excel com a coluna Departamento na frente (a tela com vários).
    const comDepto = P.linhasExcel(t.linhasFiltradas.value.slice(-2), () => true, (l) => t.nomeDoDepto(l.depto))
    assert.deepEqual(comDepto[0].slice(0, 3), ['Centro de custo', 'Plataforma', 'Conta'])
    assert.deepEqual(comDepto.slice(1).map((l) => l.slice(0, 3)).sort(), [['Eletro', 'Amazon', 'aguiar'], ['Mala', 'Amazon', 'Poofy']])
    console.log('pricing-resumo: todos os departamentos ok')
  }
}

// ---------- 6) Data ▾: uma escolha por vez; Período inválido não busca
{
  let carregou = 0
  const nomes = ['periodoInvalidoEm', 'escolhaData', 'periodoDe', 'periodoAte', 'periodoInvalido', 'escolherData', 'aplicarPeriodo']
  const m = modulo(nomes, { isoToday: () => '2026-12-01', carregar: async () => { carregou++ } }, nomes)
  assert.equal(m.escolhaData.value, 'todas', 'padrão: Todas as datas')
  // A caixa marcada não desmarca sozinha.
  const alvo = { checked: false }
  m.escolherData('todas', { target: alvo })
  assert.equal(alvo.checked, true)
  assert.equal(carregou, 0, 'a mesma escolha não busca de novo')
  m.escolherData('hoje')
  assert.equal(m.escolhaData.value, 'hoje')
  assert.equal(carregou, 1)
  m.periodoDe.value = '2026-11-20'
  m.periodoAte.value = '2026-11-10'
  m.escolherData('periodo')
  assert.equal(m.periodoInvalido.value, true)
  assert.equal(carregou, 1, 'Período inválido não busca')
  m.periodoAte.value = '2026-11-30'
  m.aplicarPeriodo()
  assert.equal(m.periodoInvalido.value, false)
  assert.equal(carregou, 2)
  console.log('pricing-resumo: menu Data ok')
}

// ---------- 7) Melhoria (M-828): o campo na linha; sair (ou Enter) grava a `melhoria_equipe` (PATCH
// /melhoria-equipe), vazio = limpa; Esc volta ao gravado; o erro do servidor avisa e o texto fica.
{
  const chamadas = []
  const avisos = []
  const piscou = []
  let falhar = null
  const nomes = ['linhas', 'rascunhosMelhoria', 'errosMelhoria', 'pedidosMelhoria', 'textoDoErro', 'valorMelhoria',
    'digitarMelhoria', 'semErroMelhoria', 'avisoMelhoria', 'gravarMelhoria', 'desfazerMelhoria']
  const admin = ref(true)
  const m = modulo(nomes, {
    podeEditar: admin,
    api: async (url, opts) => {
      chamadas.push({ url, opts })
      if (falhar) throw falhar
      return { ...m.linhas.value.find((l) => url.includes(l.id)), melhoria_equipe: opts.body.melhoria_equipe || null, melhoria_equipe_por_nome: 'israel', melhoria_equipe_em: '2026-12-01T17:00:00Z' }
    },
    toast: { error: (titulo, texto) => avisos.push([titulo, texto]) },
    piscarGravada: (id) => piscou.push(id),
  }, nomes)
  m.linhas.value = P.ordenarLinhas(EXEMPLO).map((l) => ({ ...l }))
  const campo = (valor) => ({ value: valor, blur() { this.saiu = true } })
  const atlas = () => m.linhas.value[0]
  const kia = () => m.linhas.value[1]
  assert.equal(atlas().conta, 'atlas')
  assert.equal(kia().erro, false)
  // Em branco ao chegar (o placeholder); qualquer linha (com ou sem erro) tem o campo.
  assert.equal(m.valorMelhoria(atlas()), '')
  // Digitar guarda o rascunho (o redesenho não apaga); Esc volta ao gravado e não grava.
  const c1 = campo('qualquer')
  m.digitarMelhoria(atlas(), { target: c1 })
  assert.equal(m.valorMelhoria(atlas()), 'qualquer')
  m.desfazerMelhoria(atlas(), { target: c1 })
  assert.equal(c1.value, '')
  assert.equal(c1.saiu, true)
  assert.equal(m.valorMelhoria(atlas()), '')
  await m.gravarMelhoria(atlas(), { target: c1 }) // o blur depois do Esc
  assert.equal(chamadas.length, 0)
  // Sair grava (sem os espaços das pontas), na linha SEM erro também.
  await m.gravarMelhoria(kia(), { target: campo('  Cadastrar o Threema do israel  ') })
  assert.equal(chamadas.length, 1)
  assert.equal(chamadas[0].url, `/api/pricing/resumo/${kia().id}/melhoria-equipe`)
  assert.deepEqual(chamadas[0].opts, { method: 'PATCH', body: { melhoria_equipe: 'Cadastrar o Threema do israel' } })
  assert.equal(kia().melhoria_equipe, 'Cadastrar o Threema do israel')
  assert.equal(kia().melhoria_equipe_por_nome, 'israel', 'a linha vem da resposta')
  assert.deepEqual(piscou, [kia().id], 'o verde de gravado')
  // Igual ao gravado: não chama o servidor.
  await m.gravarMelhoria(kia(), { target: campo('Cadastrar o Threema do israel ') })
  assert.equal(chamadas.length, 1)
  // Vazio (só espaços) = limpa: manda o texto vazio.
  await m.gravarMelhoria(kia(), { target: campo('   ') })
  assert.deepEqual(chamadas.at(-1).opts, { method: 'PATCH', body: { melhoria_equipe: '' } })
  assert.equal(kia().melhoria_equipe, null)
  // Erro do servidor: o aviso (o código em português), a borda (errosMelhoria) e o texto digitado fica.
  falhar = Object.assign(new Error('x'), { data: { detail: { code: 'resumo_not_found' } } })
  const c2 = campo('Conferir o token')
  m.digitarMelhoria(atlas(), { target: c2 })
  await m.gravarMelhoria(atlas(), { target: c2 })
  assert.equal(atlas().melhoria_equipe ?? null, null)
  assert.deepEqual(avisos, [['Não salvou a melhoria', 'Esta linha não existe mais. Clique em Atualizar.']])
  assert.equal(m.errosMelhoria.value[atlas().id], 'Esta linha não existe mais. Clique em Atualizar.')
  assert.equal(m.valorMelhoria(atlas()), 'Conferir o token', 'o texto digitado não se perde')
  falhar = Object.assign(new Error('x'), { data: { detail: { code: 'admin_only' } } })
  await m.gravarMelhoria(atlas(), { target: c2 })
  assert.deepEqual(avisos.at(-1), ['Não salvou a melhoria', 'Só administrador.'])
  // Gravou depois: o aviso e o rascunho saem.
  falhar = null
  await m.gravarMelhoria(atlas(), { target: c2 })
  assert.equal(atlas().melhoria_equipe, 'Conferir o token')
  assert.equal(m.errosMelhoria.value[atlas().id], undefined)
  assert.equal(m.valorMelhoria(atlas()), 'Conferir o token')
  // Quem não é administrador: o campo é só leitura e nada vai ao servidor.
  admin.value = false
  const n = chamadas.length
  await m.gravarMelhoria(atlas(), { target: campo('outra') })
  assert.equal(chamadas.length, n)
  console.log('pricing-resumo: melhoria ok')
}

// ---------- 7b) abrir a linha: o clique abre e fecha (M-828: o campo da Melhoria não abre nem fecha)
{
  let selecionado = ''
  const nomes = ['abertas', 'temTextoSelecionado', 'alternarLinha', 'nColunas', 'quemEscreveuMelhoria', 'COLUNAS_FIXAS', 'fixasNoLayout']
  const variosDeptos = ref(false)
  const ocultas = ref([])
  const m = modulo(nomes, {
    variosDeptos,
    ITENS_LAYOUT: [{ chave: 'resumo' }, { chave: 'melhoria' }],
    mostraColuna: (c) => !ocultas.value.includes(c),
    textoDataHora: P.textoDataHora,
    window: { getSelection: () => selecionado },
  }, nomes)
  const [atlas, kia] = P.ordenarLinhas(EXEMPLO).map((l) => ({ ...l }))
  // Nada aberto ao chegar; o clique abre, outro clique fecha; várias de uma vez.
  assert.deepEqual([...m.abertas.value], [])
  m.alternarLinha(atlas.id)
  assert.deepEqual([...m.abertas.value], [atlas.id])
  m.alternarLinha(kia.id)
  assert.deepEqual([...m.abertas.value], [atlas.id, kia.id], 'as duas abertas')
  m.alternarLinha(atlas.id)
  assert.deepEqual([...m.abertas.value], [kia.id])
  // Selecionou um texto da linha (para copiar): o soltar do mouse não abre nem fecha.
  selecionado = '41 pendências'
  m.alternarLinha(kia.id)
  m.alternarLinha(atlas.id)
  assert.deepEqual([...m.abertas.value], [kia.id])
  selecionado = ''
  m.alternarLinha(kia.id)
  assert.deepEqual([...m.abertas.value], [])
  // A célula da Melhoria e a da caixinha param o clique (não abrem a linha).
  assert.match(tpl, /data-coluna="melhoria"\s*@click\.stop/)
  assert.match(tpl, /data-coluna="selecao" @click\.stop/)
  // A linha aberta ocupa a tabela inteira: a caixinha + 5 fixas + as do Layout à mostra + o Departamento.
  assert.equal(m.nColunas.value, 8)
  ocultas.value = ['resumo', 'melhoria']
  assert.equal(m.nColunas.value, 6)
  variosDeptos.value = true
  assert.equal(m.nColunas.value, 7)
  ocultas.value = []
  assert.equal(m.nColunas.value, 9)
  // M-721: as 6 primeiras também saem pelo Layout.
  ocultas.value = ['conta', 'data', 'departamento']
  assert.equal(m.nColunas.value, 6)
  ocultas.value = []
  // Quem escreveu a melhoria (M-828: a da equipe) e quando (Brasília), embaixo do texto inteiro.
  assert.equal(m.quemEscreveuMelhoria({ melhoria_equipe_por_nome: 'israel', melhoria_equipe_em: '2026-12-01T17:00:00Z' }), 'por israel em 01/12/2026 14:00')
  assert.equal(m.quemEscreveuMelhoria({ melhoria_equipe_por_nome: null, melhoria_equipe_em: '2026-12-01T17:00:00Z' }), 'em 01/12/2026 14:00')
  assert.equal(m.quemEscreveuMelhoria({ melhoria_equipe_por_nome: 'israel', melhoria_equipe_em: null }), 'por israel')
  assert.equal(m.quemEscreveuMelhoria({ melhoria_por_nome: 'velho', melhoria_em: null }), '', 'a melhoria antiga não aparece')
  console.log('pricing-resumo: abrir a linha ok')
}

// ---------- 8) Excel: linhas da tela e colunas à vista
{
  const rows = P.filtrarLinhas(P.ordenarLinhas(EXEMPLO), { plataformas: [], contas: [], equipes: [], erro: new Set(['nao']) })
  // M-828: sem a coluna Erro (Sim/Não); o "Resumo" sai como "Erro"; a Melhoria é a `melhoria_equipe`
  // (a antiga, `melhoria`, não sai); a Plataforma, o nome em texto; a Tarefa, o texto inteiro.
  rows[0] = { ...rows[0], melhoria: 'a antiga', melhoria_equipe: 'Cadastrar o Threema' }
  const tudo = P.linhasExcel(rows, () => true)
  assert.deepEqual(tudo[0], ['Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
  assert.equal(tudo.length, 5, 'cabeçalho + as 4 linhas da tela')
  assert.deepEqual(tudo[1], ['Amazon', 'atlas', 'Equipe 2', ANUNCIOS, '01/12/2026 13:24', 'Não cobrada: ninguém da equipe 2 tem Threema', 'Cadastrar o Threema'])
  assert.equal(tudo[2][6], '', 'sem melhoria fica em branco')
  const semResumo = P.linhasExcel(rows, (c) => c !== 'resumo' && c !== 'melhoria')
  assert.deepEqual(semResumo[0], ['Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora'])
  assert.deepEqual(semResumo[1], ['Amazon', 'atlas', 'Equipe 2', ANUNCIOS, '01/12/2026 13:24'])
  const acerto = P.linhasExcel([linha('X', '10:00', 'x', 'kia', null, false, { melhoria_equipe: 'Orientar' })], () => true)[1]
  assert.equal(acerto[2], '', 'sem equipe em branco (não "—")')
  assert.equal(acerto.length, 7)
  assert.equal(acerto[6], 'Orientar', 'linha sem erro: a Melhoria da equipe também sai')
  assert.equal(P.slugDepartamento('Celular'), 'celular')
  assert.equal(P.slugDepartamento('Eletrônicos Casa'), 'eletronicos-casa')
  const exportar = declaracao('exportarExcel')
  // 04/12/2026: com vários departamentos na tela, a coluna Departamento na frente; o nome do
  // departamento no arquivo só quando ele é de um (o único da tela ou o do filtro).
  assert.match(exportar, /gerarXlsx\(\s*linhasExcel\(linhasFiltradas\.value, mostraColuna, variosDeptos\.value \? \(l\) => nomeDoDepto\(l\.depto\) : null\),\s*'Resumo',?\s*\)/)
  assert.match(exportar, /const marcados = deptos\.value\.filter\(\(d\) => !deptosDesmarcados\.value\.includes\(d\.chave\)\)/)
  assert.match(exportar, /a\.download = marcados\.length === 1\s*\? `resumo-\$\{slugDepartamento\(marcados\[0\]\.nome\)\}-\$\{isoToday\(\)\}\.xlsx`\s*: `resumo-\$\{isoToday\(\)\}\.xlsx`/)
  // Sem a função do departamento (um só na tela), o Excel de antes.
  assert.deepEqual(P.linhasExcel(rows, () => true, null)[0], tudo[0])
  console.log('pricing-resumo: excel ok')
}

// ---------- 9) template: barra, textos exatos, colunas, visual
{
  const barra = tpl.slice(tpl.indexOf('data-barra-resumo'), tpl.indexOf('data-tabela-resumo'))
  // Ordem: (Departamento, só com vários) | Plataforma | Contas | Equipes | Data | Layout | Excel |
  // Atualizar … "N linha(s)".
  // M-828 (13/12/2026): no lugar do "N linha(s)", a peça do excluir em massa (SelecaoLoteBarra: "Selecionar
  // todos", a lixeira e "N linhas · N selecionadas"), com o `data-cortado` de antes.
  const ordem = ['data-filtro-departamento', 'data-filtro-plataforma', 'data-filtro-contas', 'data-filtro-equipe', 'data-filtro-data',
    'data-acao="layout-resumo"', 'data-acao="excel-resumo"', 'data-acao="atualizar-resumo"', '<SelecaoLoteBarra']
  const pos = ordem.map((o) => barra.indexOf(o))
  assert.ok(pos.every((p) => p > 0), 'todos os botões na barra')
  assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'na ordem do pedido')
  assert.match(barra, /<SelecaoLoteBarra :selecao="selecao" :data-cortado="cortado \? '1' : undefined">/)
  assert.doesNotMatch(barra.replace(/<!--[\s\S]*?-->/g, ''), /linha\(s\)/)
  // Sem busca na barra (o "Buscar conta…" fica dentro do Contas ▾) e sem botões à direita.
  const semMenus = barra.replace(/<PopoverContent[\s\S]*?<\/PopoverContent>/g, '')
  assert.doesNotMatch(semMenus, /<input/, 'sem campo de busca na barra')
  assert.doesNotMatch(barra.slice(barra.indexOf('</SelecaoLoteBarra>')), /<button/, 'nada depois da peça')
  assert.doesNotMatch(tpl, /Adicionar|Vincular/)
  // Plataforma, Contas e Equipes como na aba Contas: "Marcar todas · Limpar" e borda azul com filtro.
  for (const menu of ['data-menu-plataforma', 'data-menu-contas', 'data-menu-equipe']) {
    const i = barra.indexOf(menu)
    const bloco = barra.slice(i, barra.indexOf('</PopoverContent>', i))
    assert.match(bloco, />Marcar todas<\/button>\s*<span class="text-muted-foreground">·<\/span>\s*<button [\s\S]*?">Limpar<\/button>/, menu)
  }
  // M-237 (02/12/2026): filtro ligado cheio na cor do tema (antes só a borda azul).
  // M-722: + Marcas ▾ / Redes sociais ▾ da Marketing (um laço só). M-728: o mesmo laço faz o Centro de
  // custo ▾ e o Agente ▾ da Contas (`v-if="semCentro"`).
  assert.equal(barra.split("'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground'").length - 1, 6, 'Departamento (04/12/2026), Plataforma, Contas, Equipes, Data e os da Marketing')
  {
    // Departamento ▾ no molde dos outros: "Marcar todos · Limpar" e as caixas.
    const i = barra.indexOf('data-menu-departamento')
    const bloco = barra.slice(i, barra.indexOf('</PopoverContent>', i))
    assert.match(bloco, />Marcar todos<\/button>\s*<span class="text-muted-foreground">·<\/span>\s*<button [\s\S]*?">Limpar<\/button>/)
    assert.match(bloco, /v-for="d in deptos"[\s\S]*?type="checkbox"\s+class="size-4 accent-primary"\s+:checked="!deptosDesmarcados\.includes\(d\.chave\)"/)
  }
  assert.doesNotMatch(barra, /border-blue-400|text-blue-700/)
  // Data: "Escolha uma." no alto, as caixinhas das 6 opções, Período com de … até ….
  const iData = barra.indexOf('data-menu-data')
  const data = barra.slice(iData, barra.indexOf('</PopoverContent>', iData))
  assert.ok(data.indexOf('Escolha uma.') < data.indexOf('v-for="o in OPCOES_DATA"'), '"Escolha uma." no alto')
  assert.match(data, /type="checkbox"[\s\S]*?:checked="escolhaData === o\.valor"[\s\S]*?@change="escolherData\(o\.valor, \$event\)"/)
  assert.match(data, /<span class="text-muted-foreground">de<\/span>\s*<input v-model="periodoDe" type="date"[\s\S]*?<span class="text-muted-foreground">até<\/span>\s*<input v-model="periodoAte" type="date"/)
  // Layout: borda azul com filtro ligado; "Filtro ligado"/"Filtrar"; Marcar todas · Limpar das colunas.
  const iLay = barra.indexOf('data-acao="layout-resumo"')
  const botaoLayout = barra.slice(barra.lastIndexOf('<button', iLay), barra.indexOf('</button>', iLay))
  assert.match(botaoLayout, /:class="filtroLayoutLigado \? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"/)
  const iMenu = barra.indexOf('data-menu-layout-resumo')
  const menu = barra.slice(iMenu, barra.indexOf('</PopoverContent>', iMenu))
  assert.ok(menu.indexOf('marcarColunasLayout(true)') < menu.indexOf('v-for="item in colunasOrdenadas"'))
  assert.match(menu, /\{\{ filtroLinhaLigado\(item\.filtro\) \? 'Filtro ligado' : 'Filtrar' \}\}/)
  assert.match(menu, /:class="filtroLinhaLigado\(item\.filtro\) \? 'font-bold' : 'font-medium'"/)
  assert.match(menu, /class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted\/50" :data-layout-item="item\.chave"/)
  assert.ok((menu.match(/class="size-4 shrink-0 accent-primary"/g) || []).length >= 2, 'caixinha azul de 16px')
  assert.match(menu, /class="z-\[70\] w-64 /, 'menu de 256px')
  // Atualizar: o ícone gira enquanto carrega (Cadastros › Lojas).
  assert.match(barra, /<RefreshCw class="h-4 w-4 mr-1" :class="\{ 'animate-spin': carregando \}" \/> Atualizar/)

  // Tabela: colunas, larguras e alinhamentos.
  const tabela = tpl.slice(tpl.indexOf('data-tabela-resumo'))
  const cab = tabela.slice(tabela.indexOf('<thead'), tabela.indexOf('</thead>'))
  // M-722: as colunas Marcas e Redes sociais são só da Marketing (`ehMkt && …`), antes da Plataforma;
  // a Vendas confere as de sempre. M-728: Centro de custo e Agente só da Contas (`ehContas && …`).
  const thsComMkt = [...cab.matchAll(/<th([^>]*)>([^<]*)<\/th>/g)].map((m) => ({ attrs: m[1], texto: m[2] }))
  assert.deepEqual(thsComMkt.filter((t) => /ehMkt/.test(t.attrs)).map((t) => [/^ v-if="ehMkt && mostraColuna\('(\w+)'\)"/.exec(t.attrs)?.[1], t.texto]),
    [['marcas', 'Marcas'], ['redes', 'Redes sociais']])
  assert.deepEqual(thsComMkt.filter((t) => /ehContas/.test(t.attrs)).map((t) => [/^ v-if="ehContas && mostraColuna\('(\w+)'\)"/.exec(t.attrs)?.[1], t.texto]),
    [['centro', 'Centro de custo'], ['agente', 'Agente']])
  assert.ok(cab.indexOf('data-coluna="redes"') < cab.indexOf('data-coluna="plataforma"'))
  assert.ok(cab.indexOf('data-coluna="agente"') < cab.indexOf('data-coluna="plataforma"'))
  const thsTodos = thsComMkt.filter((t) => !/ehMkt|ehContas/.test(t.attrs))
  // 04/12/2026: a coluna Departamento na frente, só com mais de um departamento na tela
  // (100px, à esquerda, o mesmo cabeçalho); as outras são as de antes.
  assert.equal(thsTodos[0].texto, 'Centro de custo')
  // M-721: as 6 primeiras também saem pelo Layout (mostraColuna).
  assert.deepEqual(thsTodos.slice(1, 6).map((t) => /^ v-if="mostraColuna\('(\w+)'\)"/.exec(t.attrs)?.[1]), ['plataforma', 'conta', 'equipe', 'tarefa', 'data'])
  assert.match(thsTodos[0].attrs, /^ v-if="variosDeptos && mostraColuna\('departamento'\)" class="h-6 w-\[100px\] px-2 py-0 align-middle text-left text-\[11px\] font-semibold leading-\[14px\]" data-coluna="departamento"$/)
  const ths = thsTodos.slice(1)
  // M-828: o "Resumo" se chama "Erro" (chave 'resumo') e a coluna Erro (Sim/Não) saiu; Plataforma (só o
  // símbolo) e Tarefa (só o título) mais estreitas. A caixinha de seleção (1ª, com o input) fica fora desta lista.
  assert.deepEqual(ths.map((t) => t.texto), ['Plataforma', 'Conta', 'Equipe', 'Tarefa', 'Data e hora', 'Erro', 'Melhoria'])
  const largura = (t) => (/ w-\[(\d+)px\]/.exec(t.attrs) || [])[1] ?? null
  assert.deepEqual(ths.map(largura), ['80', '110', '110', '130', '130', null, '230'])
  const lado = (t) => (/text-(left|center)/.exec(t.attrs) || [])[1]
  assert.deepEqual(ths.map(lado), ['left', 'center', 'center', 'left', 'center', 'left', 'left'])
  assert.match(cab, /<th class="h-6 w-8 px-2 py-0 align-middle text-center" data-coluna="selecao">\s*<input[\s\S]*?:checked="selecao\.todosMarcados"[\s\S]*?@change="selecao\.alternarTodos\(\)"/)
  assert.doesNotMatch(cab, /data-coluna="erro"/)
  // Cabeçalho branco de 24px, 11px/600; Resumo, Erro e Melhoria saem pelo Layout.
  assert.match(cab, /<thead class="sticky top-0 bg-background z-10">/)
  assert.ok(ths.every((t) => /class="h-6 [^"]*text-\[11px\] font-semibold leading-\[14px\]"/.test(t.attrs)))
  // M-479: um laço só sobre as que estão à vista, na ordem da pessoa; as outras, fixas antes dele.
  const LACO = '<template v-for="col in colunasNaTela" :key="col.chave">'
  assert.deepEqual(ths.map((t) => /^ v-(?:else-)?if="col\.chave === '(\w+)'"/.exec(t.attrs)?.[1] ?? null),
    [null, null, null, null, null, 'resumo', 'melhoria'])
  assert.match(cab, /data-coluna="data">Data e hora<\/th>\s*(?:<!--[^>]*-->\s*)?<template v-for="col in colunasNaTela" :key="col\.chave">\s*<th v-if="col\.chave === 'resumo'"/)
  assert.match(cab, />Melhoria<\/th>\s*<\/template>\s*<\/tr>/)
  assert.equal(tabela.split(LACO).length - 1, 2, 'o cabeçalho e as linhas')
  // Linhas de 34px só com o traço de cima; 12px; sem linhas verticais nem de grupo.
  // M-237 (02/12/2026): .tabela-padrao; a linha com o mouse vem dela (saiu o hover próprio).
  assert.match(tabela, /<table class="tabela-padrao w-full min-w-\[1000px\] table-fixed text-xs border-collapse">/)
  // 04/12/2026: a linha é clicável (abre o texto inteiro embaixo) e entra no Tab (Enter abre).
  assert.match(tabela, /<template v-for="l in linhasFiltradas" :key="l\.id">\s*<tr\s+class="h-\[34px\] border-t cursor-pointer"\s+tabindex="0"\s+:aria-expanded="abertas\.has\(l\.id\)"\s+data-linha-resumo\s+@click="alternarLinha\(l\.id\)"\s+@keydown\.enter\.self\.prevent="alternarLinha\(l\.id\)"\s*>/)
  assert.doesNotMatch(tabela, /hover:bg-/)
  assert.match(tpl, /<div class="border rounded overflow-auto [^"]*"[^>]*data-tabela-resumo>/)
  assert.doesNotMatch(tabela, /border-border|border-r|border-l|border-x|divide-/, 'sem linhas verticais')
  // M-718: + a linha da tabela vazia do Gerente de outra área (só com `vazio`; a Vendas não manda).
  assert.equal((tabela.match(/<tr/g) || []).length, 4, 'cabeçalho, linha de dado, a linha aberta e a vazia (M-718); sem linha de grupo')
  assert.match(tabela, /<tr v-if="vazio && lido && !linhas\.length && !carregando && !erroCarga" class="border-t" data-resumo-vazio>/)
  // A linha aberta (04/12/2026): só para a linha clicada, uma célula da largura da tabela
  // (colspan), com a Tarefa, o Resumo, o detalhe do erro e a Melhoria inteiros, quebrando linha.
  const iDet = tabela.indexOf('<tr v-if="abertas.has(l.id)" data-detalhe-resumo>')
  assert.ok(iDet > 0, 'a linha aberta existe')
  const det = tabela.slice(iDet, tabela.indexOf('</tr>', iDet))
  assert.equal((det.match(/<td\b/g) || []).length, 1, 'uma célula só')
  assert.match(det, /<td :colspan="nColunas" class="px-2 pt-1 pb-3 text-left text-xs font-normal bg-muted\/40">/)
  assert.doesNotMatch(det, /truncate|@click/, 'nada cortado; clicar no texto aberto não fecha')
  // M-828: o texto do resumo com o nome novo ("Erro"); o detalhe técnico, "Detalhe"; a Melhoria da equipe.
  assert.deepEqual([...det.matchAll(/<dt [^>]*>([^<]*)<\/dt>/g)].map((x) => x[1]), ['Tarefa', 'Erro', 'Detalhe', 'Melhoria'])
  assert.match(det, /<dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="tarefa">\{\{ l\.tarefa \}\}<\/dd>/)
  assert.match(det, /<dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="resumo">\{\{ l\.resumo \|\| '—' \}\}<\/dd>/)
  assert.match(det, /<template v-if="l\.erro && l\.erro_detalhe">\s*<dt[^>]*>Detalhe<\/dt>\s*<dd[^>]*data-detalhe="erro">\{\{ l\.erro_detalhe \}\}<\/dd>/)
  assert.match(det, /<template v-if="l\.melhoria_equipe">\s*<dt[^>]*>Melhoria<\/dt>\s*<dd[^>]*data-detalhe="melhoria">\{\{ l\.melhoria_equipe \}\}<span v-if="quemEscreveuMelhoria\(l\)" class="block text-\[11px\] text-muted-foreground">\{\{ quemEscreveuMelhoria\(l\) \}\}<\/span><\/dd>/)
  assert.doesNotMatch(det, /l\.melhoria\b(?!_)/, 'a melhoria antiga sai da tela')
  // (o corpo conferido daqui para baixo é a linha de dado, sem a aberta.)
  const corpo = tabela.slice(tabela.indexOf('<tbody>'), iDet)
  const tdsComMkt = [...corpo.matchAll(/<td\b([^>]*)>/g)].map((m) => m[1])
  assert.deepEqual(tdsComMkt.filter((a) => /ehMkt/.test(a)).map((a) => /^ v-if="ehMkt && mostraColuna\('(\w+)'\)"/.exec(a)?.[1]), ['marcas', 'redes'])
  assert.deepEqual(tdsComMkt.filter((a) => /ehContas/.test(a)).map((a) => /^ v-if="ehContas && mostraColuna\('(\w+)'\)"/.exec(a)?.[1]), ['centro', 'agente'])
  // M-828: a caixinha de seleção (1ª célula) fica fora desta lista.
  assert.match(tdsComMkt[0], /^ class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop$/)
  assert.match(corpo, /<SelecaoLoteCaixa :selecao="selecao" :item="l" \/>/)
  const tds = tdsComMkt.filter((a) => !/ehMkt|ehContas|data-coluna="selecao"/.test(a))
  // (a 1ª é a do Departamento, só com vários na tela.)
  assert.match(tds[0], /^ v-if="variosDeptos && mostraColuna\('departamento'\)" class="px-2 py-1 text-left" data-coluna="departamento"$/)
  assert.deepEqual(tds.slice(1, 6).map((a) => /^ v-if="mostraColuna\('(\w+)'\)"/.exec(a)?.[1]), ['plataforma', 'conta', 'equipe', 'tarefa', 'data'])
  assert.deepEqual(tds.slice(1).map((a) => (/text-(left|center)/.exec(a) || [])[1]), ['left', 'center', 'center', 'left', 'center', 'left', 'left'])
  // Tarefa e Resumo numa linha, cortados com "…", inteiros ao passar o mouse. M-828: a Tarefa só com o título.
  assert.match(corpo, /<div class="truncate" :title="l\.tarefa">\{\{ tituloDaTarefa\(l\.tarefa\) \|\| '—' \}\}<\/div>/)
  // M-828: a Plataforma só com o símbolo (o nome no title e no sr-only).
  assert.match(corpo, /<span class="inline-flex align-middle" :title="rotuloPlataforma\(l\.plataforma\)" :data-simbolo-plataforma="l\.plataforma">\s*<PlataformaSimbolo :plataforma="l\.plataforma" :tamanho="16" decorativo \/>\s*<span class="sr-only">\{\{ rotuloPlataforma\(l\.plataforma\) \}\}<\/span>/)
  assert.match(corpo, /<div class="truncate" :title="l\.resumo \|\| undefined">/)
  assert.match(corpo, /\{\{ textoDataHora\(l\.executada_em\) \}\}/)
  assert.match(corpo, /<div class="truncate" :title="textoEquipe\(l\)">\{\{ textoEquipe\(l\) \}\}<\/div>/)
  // M-828: a coluna Erro (Sim/Não) saiu.
  assert.doesNotMatch(corpo, /col\.chave === 'erro'/)
  assert.doesNotMatch(tpl, /l\.erro \? 'Sim' : 'Não'/)
  // M-828: a Melhoria é o campo da linha (qualquer linha), sempre à mostra, com a `melhoria_equipe`.
  const iMel = corpo.indexOf("v-else-if=\"col.chave === 'melhoria'\"")
  const mel = corpo.slice(iMel, corpo.indexOf('</td>', iMel))
  assert.doesNotMatch(mel, /l\.erro\b|Escreva a melhoria/)
  assert.match(mel, /data-coluna="melhoria"\s*@click\.stop/)
  assert.match(mel, /:value="valorMelhoria\(l\)"/)
  assert.match(mel, /placeholder="orientação ao gerente…"/)
  assert.match(mel, /:readonly="!podeEditar"/)
  assert.match(mel, /@input="digitarMelhoria\(l, \$event\)"\s*@blur="gravarMelhoria\(l, \$event\)"\s*@keydown\.enter\.prevent="\(\$event\.target as HTMLInputElement\)\.blur\(\)"\s*@keydown\.escape\.prevent="desfazerMelhoria\(l, \$event\)"/)
  // Sem Ajuda nova.
  assert.doesNotMatch(setup, /useAjuda/)
  console.log('pricing-resumo: template ok')
}

// ---------- 10) o SFC inteiro compila
{
  const script = compileScript(descriptor, { id: 'precos-resumo', inlineTemplate: false })
  const out = compileTemplate({ source: tpl, filename, id: 'precos-resumo', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  assert.deepEqual(out.errors, [], 'template compila')
  for (const b of ['linhasFiltradas', 'OPCOES_DATA', 'ITENS_LAYOUT', 'OPCOES_FILTRO', 'filtroLayoutLigado', 'filtroLinhaLigado',
    'escolherData', 'aplicarPeriodo', 'gravarMelhoria', 'desfazerMelhoria', 'valorMelhoria', 'digitarMelhoria', 'exportarExcel', 'atualizar',
    'textoDataHora', 'textoEquipe', 'rotuloPlataforma', 'mostraColuna', 'mostrarColuna', 'marcarColunasLayout',
    'abertas', 'alternarLinha', 'nColunas', 'quemEscreveuMelhoria', 'selecao', 'tituloDaTarefa']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
  // Props do contrato: segmentId e departamentoNome, mais o slug do ?dept= (departamento);
  // ou `departamentos`, a lista de todos (04/12/2026).
  assert.match(setup, /type DepartamentoDoResumo = \{ slug: string; nome: string; segmentId: string \}/)
  assert.match(setup, /defineProps<\{\s*segmentId\?: string\s*departamentoNome\?: string\s*departamento\?: string\s*departamentos\?: DepartamentoDoResumo\[\]\s*(?:\/\/[^\n]*\s*)?area\?: string\s*(?:\/\/[^\n]*\s*)?vazio\?: string\s*\}>\(\)/)
  for (const b of ['deptos', 'variosDeptos', 'nomeDoDepto', 'deptosDesmarcados', 'rotuloFiltroDeptos']) {
    assert.ok(script.bindings[b], `${b} exposto ao template`)
  }
  // A coluna e o filtro só com mais de um departamento na tela.
  assert.match(tpl, /<PopoverRoot v-if="variosDeptos">[\s\S]*?data-filtro-departamento/)
  assert.match(tpl, /<th v-if="variosDeptos && mostraColuna\('departamento'\)"[^>]*data-coluna="departamento">Centro de custo<\/th>/)
  // M-500: nenhum "Departamento" visível no template do Resumo (só nos comentários e nas chaves).
  assert.doesNotMatch(tpl.replace(/<!--[\s\S]*?-->/g, ''), />[^<]*Departamento|"Departamento/)
  assert.match(tpl, /<td v-if="variosDeptos && mostraColuna\('departamento'\)"[^>]*data-coluna="departamento">\s*<div class="truncate">\{\{ nomeDoDepto\(l\.depto\) \|\| '—' \}\}<\/div>/)
}
console.log('pricing-resumo: ok')
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
