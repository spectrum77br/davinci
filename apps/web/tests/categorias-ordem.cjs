// Run from apps/web: node tests/categorias-ordem.cjs
//
// M-23 (23/11/2026, prévia aprovada pelo dono): em TODO lugar onde as
// categorias aparecem — botões, abas, grupos de colunas, seletores, chips,
// filtros — a ordem é a alfabética: Celular, Eletro, Mala. O que não é
// categoria (Faturamento, Geral, Catálogo, Shein, Sem categoria…) fica depois.
// É só ordem de exibição: nada de dado, cálculo, permissão, nem a categoria
// em que cada tela abre (as que abriam em Celular continuam).
//
// Trava:
//  - a lista única (lib/categorias.ts) e o ordenador dela;
//  - a mesma lista no servidor (app/services/categorias_ordem.py) e o Excel
//    da Conferência (saida.py) montado a partir dela;
//  - cada tela que lista as três: Tabela de Preços (botões, inclusive os que
//    vêm de /api/segments, que no banco estão Celular, Mala, Eletro),
//    Marketing › Conferência (colunas),
//    Importação, Produtos, Garantias, Faturamento (chips da coluna Tipo e as
//    Pendências, M-22),
//    Lojas (tipos e faturador por tipo);
//  - varredura: qualquer lista do código com Celular e outra categoria fora
//    da ordem quebra este teste (para não voltar a divergir). As listas de
//    TAGS de estoque (CI, PI, …, Mala, Eletro, Insumos) não têm Celular e não
//    são as categorias: ficam de fora.
// Só dados FALSOS aqui; nenhuma rede.
require('./requerer-til.cjs') // M-762: o ~/composables/usePlataformas da lib da Garantia
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const WEB = path.join(__dirname, '..')
const ler = (rel) => fs.readFileSync(path.join(WEB, rel), 'utf8')
const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
function lib(rel) {
  const exp = {}
  // M-762: a lib da Garantia lê o nome do cadastro (usePlataformas, com a reserva); o resto não importa nada.
  new Function('exports', 'require', transpile(ler(rel)))(exp, (n) => { if (n === '~/composables/usePlataformas') return require(n); throw new Error(`${rel} não pode importar nada`) })
  return exp
}

const ORDEM = ['celular', 'eletro', 'mala']

// ---------------------------------------------------------------- a lista única
const C = lib('lib/categorias.ts')
assert.deepEqual([...C.ORDEM_CATEGORIAS], ORDEM, 'Celular, Eletro, Mala')
assert.deepEqual([...C.ORDEM_CATEGORIAS], [...C.ORDEM_CATEGORIAS].sort(), 'é a ordem alfabética')
assert.deepEqual(C.ORDEM_CATEGORIAS.map((c) => C.ROTULO_CATEGORIA[c]), ['Celular', 'Eletro', 'Mala'])
assert.deepEqual(['mala', 'eletro', 'celular'].map(C.posicaoCategoria), [2, 1, 0])
assert.equal(C.posicaoCategoria(' Mala '), 2, 'maiúscula e espaço não atrapalham')
for (const fora of ['geral', 'catalogo', 'sem', 'faturamento', '', null, undefined]) {
  assert.equal(C.posicaoCategoria(fora), 3, `${fora}: depois das categorias`)
}
{
  const entrada = ['catalogo', 'mala', 'sem', 'celular', 'shein', 'eletro']
  assert.deepEqual(C.ordenarCategorias(entrada), ['celular', 'eletro', 'mala', 'catalogo', 'sem', 'shein'],
    'o resto depois, na ordem em que veio')
  assert.deepEqual(entrada, ['catalogo', 'mala', 'sem', 'celular', 'shein', 'eletro'], 'não mexe na original')
  const objs = [{ s: 'mala', n: 1 }, { s: 'x', n: 2 }, { s: 'celular', n: 3 }, { s: 'y', n: 4 }]
  assert.deepEqual(C.ordenarCategorias(objs, (o) => o.s).map((o) => o.n), [3, 1, 2, 4])
}
assert.ok(!/^import /m.test(ler('lib/categorias.ts')), 'lib sem import (roda solta nos testes)')

// ---------------------------------------------------------------- servidor
{
  const py = ler('../api/app/services/categorias_ordem.py')
  const m = /ORDEM_CATEGORIAS: tuple\[str, \.\.\.\] = \(([^)]*)\)/.exec(py)
  assert.ok(m, 'ORDEM_CATEGORIAS no servidor')
  assert.deepEqual([...m[1].matchAll(/"(\w+)"/g)].map((x) => x[1]), ORDEM, 'a mesma lista no servidor')
  const saida = ler('../api/app/services/conferencia_shopee/saida.py')
  assert.match(saida, /GRUPOS_PLANILHA[^=]*= \(\n\s*\*\(\(chave, ROTULO_GRUPO\[chave\]\) for chave in ORDEM_CATEGORIAS\),\n\s*\("geral", "Geral"\),/,
    'o Excel/HTML da Conferência sai da lista única, com o Geral por último')
}

// DaVinci ERP (admin): o rateio por centro de custo e o "Tipo de produto" da empresa por loja.
{
  const ops = ler('../api/app/erp_local/static/operations.js')
  const cc = [...ops.matchAll(/<label>(Celular|Eletro|Mala)<input name="cc_(\w+)"/g)].map((m) => m[2])
  assert.deepEqual(cc, ORDEM, 'ERP: centro de custo Celular, Eletro, Mala')
  const mc = /PRODUCT_TYPES = \(([^)]*)\)/.exec(ler('../api/app/erp_local/multi_company.py'))
  assert.deepEqual([...mc[1].matchAll(/"(\w+)"/g)].map((x) => x[1]), ORDEM, 'ERP: tipo de produto')
}

// M-23 revisão (23/11/2026): os textos que listam as categorias também: as
// ajudas do DaVinci ERP. O como-usar.vtt é legenda do vídeo gravado: segue o
// áudio, fica de fora.
{
  const pasta = path.join(WEB, '../api/app/erp_local/static')
  const velhos = []
  for (const f of fs.readdirSync(pasta).filter((x) => x.endsWith('.js'))) {
    const s = fs.readFileSync(path.join(pasta, f), 'utf8')
    for (const m of s.matchAll(/(Celular|Mala|Eletro)(?:, | e | ou | · |\/)(Celular|Mala|Eletro)(?:,? e |,? ou |, | · |\/)(Celular|Mala|Eletro)/g)) {
      if (m.slice(1, 4).join() !== 'Celular,Eletro,Mala') velhos.push(`${f}: ${m[0]}`)
    }
  }
  assert.deepEqual(velhos, [], 'ERP: textos com as categorias fora da ordem')
  assert.ok(ler('../api/app/erp_local/static/app.js').includes('rateio entre Celular, Eletro e Mala'))
  assert.ok(ler('../api/app/erp_local/static/fulfillment.js').includes('(Celular, Eletro ou Mala)'))
}

// ---------------------------------------------------------------- libs que não importam nada
{
  const conf = lib('lib/conferencia.ts')
  assert.deepEqual(conf.GRUPOS_PLANILHA.map((g) => g.chave), [...ORDEM, 'geral'], 'Conferência: Celular, Eletro, Mala, Geral')
  assert.deepEqual(conf.GRUPOS_PLANILHA.map((g) => g.rotulo), ['Celular', 'Eletro', 'Mala', 'Geral'])
  const gar = lib('lib/garantias.ts')
  assert.deepEqual(gar.DEPARTAMENTOS.map((d) => d.chave), ORDEM, 'Garantias: as pílulas')
  assert.equal(gar.departamentoDaUrl(undefined), 'celular', 'Garantias continua abrindo em Celular')
}

// ---------------------------------------------------------------- listas fixas das telas
/** As categorias do array que começa em `ancora`, na ordem em que aparecem. */
function categoriasDoBloco(rel, ancora) {
  const fonte = ler(rel)
  const i = fonte.indexOf(ancora)
  assert.ok(i >= 0, `${rel}: ${ancora}`)
  const fim = fonte.indexOf('\n]', i)
  const bloco = fonte.slice(i, fim < 0 ? undefined : fim)
  return [...bloco.matchAll(/(?:value|key|chave|slug)\s*:\s*'(celular|eletro|mala)'/g)].map((m) => m[1])
}
for (const [rel, ancora, esperado] of [
  ['pages/pricing/[tab].vue', 'const DEPARTMENTS_FALLBACK', ORDEM],
  ['pages/importacao.vue', 'const CATEGORIAS =', ORDEM],
  // M-1037 (17/12/2026): pages/produtos.vue virou só o desvio para o Estoque (sem a barra de departamentos).
]) assert.deepEqual(categoriasDoBloco(rel, ancora), esperado, `${rel}: ${ancora}`)

// Quem recebe a lista de fora ordena pela lista única.
{
  // M-153 (28/11/2026): a barra da Tabela de Preços é em A–Z pelo nome (o centro de custo novo
  // entra no lugar dele); para Celular, Eletro e Mala dá a mesma ordem da lista única.
  const pricing = ler('pages/pricing/[tab].vue')
  assert.match(pricing, /\.sort\(\(a, b\) => a\.name\.localeCompare\(b\.name, 'pt-BR'\)\)/)
  const lojas = ler('pages/store-info.vue')
  assert.match(lojas, /const DEPT_ORDER = \[\.\.\.ORDEM_CATEGORIAS, 'catalogo', 'shein'\]/, 'Lojas: faturador por tipo')
  // M-980 (16/12/2026): a coluna Tipo virou "Centro de custo": a ordem é a da lista do cadastro (GET
  // /api/pricing/store-info-centros: Celular, Eletro, Mala e os novos de A a Z, como o servidor ordena
  // pela lista única); sem ela, a reserva é a lista única. O que não está na lista vem depois, pela DEPT_ORDER.
  assert.match(lojas, /const CENTROS_RESERVA: CentroDaConta\[\] = ORDEM_CATEGORIAS\.map\(/, 'Lojas: a reserva pela lista única')
  assert.match(lojas, /v-for="c in centrosDaConta\(row\)"/, 'Lojas: os centros do cartão')
  assert.match(lojas, /const posicao = \(d: string\) => \(DEPT_ORDER\.includes\(d\)/, 'Lojas: o resto pela DEPT_ORDER')
  // Faturamento (M-22, 24/11/2026): o select Tipo saiu; os chips da coluna Tipo
  // e as Pendências (as três categorias) vêm da lista única.
  const fat = ler('components/FaturamentoPainel.vue')
  assert.match(fat, /import \{ ORDEM_CATEGORIAS, ROTULO_CATEGORIA, ordenarCategorias \} from '~\/lib\/categorias'/)
  assert.match(fat, /return ordenarCategorias\(r\.departments \?\? \[\]\)/, 'Faturamento: os chips de Tipo')
  // M-984 (16/12/2026): as Pendências só das categorias dos centros de custo da pessoa, na ordem da lista única.
  assert.match(fat, /meus == null \? \[\.\.\.ORDEM_CATEGORIAS\] : ORDEM_CATEGORIAS\.filter\(\(c\) => meus\.includes\(c\)\)/, 'Faturamento: as Pendências de Celular, Eletro e Mala')
  assert.match(fat, /Promise\.all\(categoriasDaPessoa\.value\.map\(/, 'Faturamento: as Pendências pela lista da pessoa')
  const imp = ler('pages/importacao.vue')
  assert.match(imp, /const CATEGORIAS = ordenarCategorias\(\[/, 'Importação pela lista única')
  // M-280 (02/12/2026): a aba "Lote" (resumo de todos os lotes) não é categoria: fica fora da
  // lista, na mesma fileira das abas. M-803 (11/12/2026): a fileira é ABAS_DE_CIMA — o Gerente na
  // frente e os departamentos (CATEGORIAS) + Lote em A–Z (Celular, Eletro, Lote, Mala).
  {
    const tpl = imp.slice(imp.indexOf('<template>'))
    const fileira = tpl.slice(tpl.indexOf('<div class="abas-padrao">'), tpl.indexOf('</div>', tpl.indexOf('<div class="abas-padrao">')))
    assert.match(fileira, /v-for="a in ABAS_DE_CIMA"/, 'Importação: a fileira de cima pela lista própria')
    assert.match(fileira, />\s*\{\{ a\.label \}\}\s*<\/button>\s*$/, 'M-409 (03/12/2026): só o nome, sem símbolo')
    const bloco = imp.slice(imp.indexOf('const ABAS_DE_CIMA'), imp.indexOf("'pt-BR')),", imp.indexOf('const ABAS_DE_CIMA')) + 11)
    // M-984 (16/12/2026): os departamentos são os dos centros de custo da pessoa (CATEGORIAS_DA_PESSOA, na mesma ordem).
    assert.ok(bloco.indexOf("key: 'gerente'") < bloco.indexOf('...CATEGORIAS_DA_PESSOA.value.map('), 'o Gerente na frente')
    assert.match(imp, /return meus == null \? CATEGORIAS : CATEGORIAS\.filter\(\(c\) => meus\.includes\(c\.key\)\)/, 'a lista da pessoa sai da lista única')
    assert.match(bloco, /\.\.\.CATEGORIAS_DA_PESSOA\.value\.map\([\s\S]*\{ key: 'lote', label: 'Lote'[\s\S]*\]\.sort\(\(a, b\) => a\.label\.localeCompare\(b\.label, 'pt-BR'\)\)/,
      'Importação: os departamentos e o Lote em A–Z')
  }
}

// ---------------------------------------------------------------- Tabela de Preços: os botões vindos de /api/segments
// O banco guarda as raízes em sort_order Celular 0, Mala 1, Eletro 2, Catálogo 3
// (produção, 23/11/2026). A barra mostra Celular, Eletro, Mala; os tipos de
// cada categoria (as colunas/slots) continuam no sort_order.
;(async () => {
  const fonte = ler('pages/pricing/[tab].vue')
  const ini = fonte.indexOf('async function loadSegments()')
  const fim = fonte.indexOf('\n}\n', ini)
  const codigo = transpile(fonte.slice(ini, fim + 2)).replace(/^"use strict";?/, '') + '\nreturn loadSegments'
  const rows = [
    { id: 'r-cel', parent_id: null, name: 'Celular', slug: 'celular', sort_order: 0, active: true },
    { id: 'r-mala', parent_id: null, name: 'Mala', slug: 'mala', sort_order: 1, active: true },
    { id: 'r-ele', parent_id: null, name: 'Eletro', slug: 'eletro', sort_order: 2, active: true },
    { id: 'r-cat', parent_id: null, name: 'Catálogo', slug: 'catalogo', sort_order: 3, active: true },
    { id: 'r-nova', parent_id: null, name: 'Nova', slug: 'nova', sort_order: 4, active: true },
    // M-153: centro de custo novo marcado na Tabela de Preços (raiz criada por último).
    { id: 'r-brinq', parent_id: null, name: 'Brinquedos', slug: 'brinquedos', sort_order: 5, active: true, fora_do_produto: true },
    { id: 'm2', parent_id: 'r-mala', name: '12"', slug: 'm12', sort_order: 1, active: true },
    { id: 'm1', parent_id: 'r-mala', name: 'Acessórios', slug: 'ma', sort_order: 0, active: true },
    { id: 'e1', parent_id: 'r-ele', name: '1', slug: 'e1', sort_order: 0, active: true },
  ]
  const ref = (v) => ({ value: v })
  // M-984 (16/12/2026): o loadSegments grava a lista de todos (DEPARTMENTS_TODOS); os botões são ela
  // filtrada pelos centros de custo da pessoa (centros-abas-vendas-m984.cjs).
  const DEPARTMENTS = ref([])
  const TYPE_HEADERS = ref({})
  const allSegments = ref([])
  const load = new Function(
    'api', 'allSegments', 'DEPTS_FORA_DA_BARRA', 'DEPARTMENTS_TODOS', 'TYPE_HEADERS',
    'TYPE_HEADERS_FALLBACK', 'ordenarCategorias', codigo,
  )(
    async (url) => { assert.equal(url, '/api/segments'); return rows },
    allSegments, new Set(['catalogo']), DEPARTMENTS, TYPE_HEADERS, {}, C.ordenarCategorias,
  )
  await load()
  assert.deepEqual(DEPARTMENTS.value.map((d) => d.label), ['Brinquedos', 'Celular', 'Eletro', 'Mala', 'Nova'],
    'Tabela de Preços: A–Z — o centro novo no lugar dele, Celular, Eletro, Mala (e o Faturamento é um botão depois deles)')
  assert.deepEqual(DEPARTMENTS.value.map((d) => !!d.semLinhas), [true, false, false, false, false], 'M-153: o do centro novo abre sem linhas')
  // M-395 (03/12/2026): o centro novo entra só com o nome, sem o símbolo Tags.
  assert.deepEqual(DEPARTMENTS.value[0], { value: 'brinquedos', label: 'Brinquedos', semLinhas: true }, 'só o nome, sem ícone')
  assert.ok(DEPARTMENTS.value.every((d) => !('icon' in d)), 'nenhum botão com ícone')
  assert.deepEqual(TYPE_HEADERS.value.mala, ['Acessórios', '12"'], 'os tipos da Mala continuam no sort_order')
  assert.deepEqual(rows.map((r) => r.id).slice(0, 3), ['r-cel', 'r-mala', 'r-ele'], 'a resposta da API não é mexida')
  const pricing = fonte
  // M-984: quem não tem o Celular entre os centros de custo abre no 1º departamento dela.
  assert.match(pricing, /const padrao = DEPARTMENTS\.value\.some\(\(d\) => d\.value === 'celular'\) \? 'celular' : \(DEPARTMENTS\.value\[0\]\?\.value \?\? 'celular'\)/, 'continua abrindo em Celular')
  assert.match(pricing, /return DEPARTMENTS\.value\.some\(\(d\) => d\.value === v\) \? v : padrao/, 'continua abrindo em Celular')
  // M-797 (11/12/2026): o Gerente primeiro; os departamentos e o Faturamento juntos, em A–Z pelo nome
  // (Celular | Eletro | Faturamento | Mala) — a conta em pricing-faturamento.cjs.
  const botoes = pricing.indexOf('<template v-for="a in abasDeCimaAZ"')
  assert.ok(botoes > 0 && pricing.indexOf('data-botao-faturamento') > botoes, 'Faturamento junto das categorias')
  assert.ok(pricing.indexOf('data-botao-tarefas') < botoes, 'Gerente antes das categorias')
  assert.match(pricing, /return abas\.sort\(\(a, b\) => a\.rotulo\.localeCompare\(b\.rotulo, 'pt-BR'\)\)/, 'em A–Z')

  // ---------------------------------------------------------------- varredura
  // Qualquer lista com Celular e outra categoria precisa estar na ordem. (Os
  // tipos `'mala' | 'eletro' | 'celular'` e os mapas `{ mala: … }` não são
  // listas de tela e não entram.)
  const PASTAS = ['pages', 'components', 'lib', 'composables', 'utils', 'layouts', 'stores']
  const arquivos = []
  const andar = (d) => {
    for (const f of fs.readdirSync(d)) {
      const p = path.join(d, f)
      if (fs.statSync(p).isDirectory()) andar(p)
      else if (/\.(vue|ts)$/.test(f)) arquivos.push(p)
    }
  }
  for (const d of PASTAS) if (fs.existsSync(path.join(WEB, d))) andar(path.join(WEB, d))
  const fora = []
  for (const arq of arquivos) {
    const s = fs.readFileSync(arq, 'utf8')
    const rel = path.relative(WEB, arq)
    const grupos = []
    let grupo = []
    let ultimo = -1e9
    for (const m of s.matchAll(/(?:(?:value|key|chave|slug)\s*:\s*'(celular|eletro|mala)'|<option value="(celular|eletro|mala)")/g)) {
      if (m.index - ultimo > 400 && grupo.length) { grupos.push(grupo); grupo = [] }
      grupo.push({ k: m[1] || m[2], i: m.index })
      ultimo = m.index
    }
    if (grupo.length) grupos.push(grupo)
    for (const m of s.matchAll(/\[\s*'(celular|eletro|mala)'\s*,\s*'(celular|eletro|mala)'(?:\s*,\s*'(celular|eletro|mala)')?/g)) {
      grupos.push([m[1], m[2], m[3]].filter(Boolean).map((k) => ({ k, i: m.index })))
    }
    for (const g of grupos) {
      const ks = g.map((x) => x.k)
      if (!ks.includes('celular') || ks.length < 2) continue // tags de estoque (Mala, Eletro) não são as categorias
      const pos = ks.map((k) => ORDEM.indexOf(k))
      if (!pos.every((p, i) => i === 0 || p >= pos[i - 1])) {
        fora.push(`${rel}:${s.slice(0, g[0].i).split('\n').length} ${ks.join(', ')}`)
      }
    }
  }
  assert.deepEqual(fora, [], 'listas com as categorias fora da ordem Celular, Eletro, Mala')
  assert.ok(arquivos.length > 100, 'varreu as telas')

  console.log('categorias-ordem: ok')
})().catch((e) => { console.error(e); process.exit(1) })
