// Run from apps/web: node tests/app-uranyx-smart-cooking-sfc.cjs
// App Uranyx › Smart Cooking (09/12/2026): as receitas da máquina Smart
// Cooking JS6008 que o servidor IoT próprio serve, pelas rotas /admin/maquina/*
// da API do app (contrato do Smart Cooking, seção 5). A aba Receitas (o
// Descobrir do app) é outra coisa e tem o seu teste no app-uranyx-catalogo-sfc.cjs.
//
// O que este teste trava:
//  · a página e os componentes da aba compilam; a página tem a trava do
//    módulo (admin + app-uranyx), as abas e a tela de "API do app fora do ar";
//  · a aba "Smart Cooking" está nas abas do módulo, logo depois de Receitas;
//  · os helpers puros: resumo incompleto não quebra (os 4 idiomas sempre),
//    a miniatura pela rota maquina/arquivo/<caminho> (sem ".."), o filtro
//    (busca sem acento, categoria, situação), a dificuldade no vocabulário da
//    receita, os parâmetros de cozimento para ler, o selo e o resumo da
//    sincronização, o rótulo dos campos das porções;
//  · o corpo do PUT: só o que mudou, as porções só com TEXTOS (parâmetros,
//    modo, utensílio e tempos nunca vão), \r\n do fornecedor não conta como
//    mudança, nome curto / texto apagado / quantidade que não é número não saem;
//  · a página carrega resumo, categorias e receitas do idioma (pt-PT de
//    início), filtra, troca de idioma, sincroniza (POST 202 → acompanha o
//    histórico até terminar → aviso e recarrega), segue a sincronização que
//    já estava rodando, 409 no sincronizar acompanha a que está rodando, e
//    para de consultar ao sair da tela;
//  · a gaveta: carrega a receita do idioma, salva só o que mudou (PUT com
//    ?idioma=), "Traduzir para pt-BR" (POST com de/para) abre a cópia, 409
//    abre a que já existe, apaga só tradução (DELETE com ?idioma=), e mostra
//    modo/utensílio/parâmetros só para ler;
//  · as categorias (PUT só do que mudou, com ?idioma=) e o histórico.
// Só dados FALSOS aqui; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { renderToString } = require('vue/server-renderer')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

const ALIAS = {}
const requerer = (m) => (m in ALIAS ? ALIAS[m] : require(m))

function loadLib(rel, globais = {}) {
  const exp = {}
  const nomes = Object.keys(globais)
  new Function('exports', 'require', ...nomes, transpile(fs.readFileSync(path.join(__dirname, rel), 'utf8')))(
    exp, requerer, ...nomes.map((n) => globais[n]),
  )
  return exp
}

function sfc(rel) {
  const filename = path.join(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], `${rel}: parse`)
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: `${path.basename(rel)}-check` })
  assert.deepEqual(compiled.errors, [], `${rel}: template`)
  new Function('exports', 'require', transpile(compiled.code))({}, require)
  return descriptor
}

const tick = () => new Promise((r) => setTimeout(r, 0))

function fakeToasts() {
  const log = []
  const f = (kind) => (title, lines) => log.push({ kind, title, lines })
  return { log, success: f('success'), error: f('error'), warning: f('warning'), info: f('info') }
}

// ---------------------------------------------------------------- SFCs
const COMPONENTES = ['AppUranyxMaquinaResumo.vue', 'AppUranyxMaquinaReceitaGaveta.vue', 'AppUranyxMaquinaCategorias.vue', 'AppUranyxMaquinaSincronizacoes.vue']
const pagina = sfc('../pages/app-uranyx/smart-cooking.vue')
const d = {}
for (const c of COMPONENTES) d[c] = sfc(`../components/${c}`)

{
  const src = pagina.scriptSetup.content
  const chamadas = src.match(/definePageMeta\(([\s\S]*?)\)\s*\n/g) || []
  assert.equal(chamadas.length, 1, 'um definePageMeta só')
  let meta
  new Function('definePageMeta', chamadas[0])((m) => { meta = m })
  assert.deepEqual(meta, { middleware: ['admin', 'app-uranyx'] }, 'middleware admin + app-uranyx')
  const tpl = pagina.template.content
  assert.match(tpl, /<RouteTabs :tabs="TABS_APP_URANYX" legado \/>/)
  assert.match(tpl, /<AppUranyxIndisponivel v-if="indisponivel"/)
  assert.match(tpl, /Sincronizar com o fornecedor/)
  assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(src), 'sem armazenamento do navegador')
  // A aba Receitas (Descobrir) não é usada aqui.
  assert.ok(!/AppUranyxReceitaGaveta|'receitas'/.test(src + tpl), 'nada da aba Receitas do Descobrir')
  // Os 4 idiomas da máquina no filtro; miniatura pela rota do painel.
  assert.match(tpl, /v-for="i in IDIOMAS_MAQUINA"/)
  assert.match(tpl, /urlArquivoMaquina\(r\.imagem\)/)
  // Marcas "editada" e "oculta" na lista.
  assert.match(tpl, />editada</)
  assert.match(tpl, />oculta</)
}
// Gaveta: os parâmetros de cozimento só se leem (nenhum v-model neles).
{
  const tpl = d['AppUranyxMaquinaReceitaGaveta.vue'].template.content
  const modelos = [...tpl.matchAll(/v-model="([^"]+)"/g)].map((m) => m[1])
  assert.deepEqual(modelos.sort(), [
    'form.categoria_id', 'form.descricao', 'form.dica_do_chef', 'form.dificuldade', 'form.nome', 'form.publicada',
    'g.nome', 'p.quantidade', 'p.unidade', 's.descricao', 'x.nome', 'x.quantidade', 'x.unidade',
  ].sort(), 'só os textos têm v-model')
  assert.ok(!/v-model="[^"]*(parametros|modo|utensilio|preparo|cozimento)/.test(tpl))
}

// ---------------------------------------------------------------- lib/appUranyx.ts
const L = loadLib('../lib/appUranyx.ts')
ALIAS['~/lib/appUranyx'] = L
{
  const tabs = L.TABS_APP_URANYX.map((t) => t.to)
  assert.equal(tabs[tabs.indexOf('/app-uranyx/receitas') + 1], '/app-uranyx/smart-cooking', 'Smart Cooking logo depois de Receitas')
  const aba = L.TABS_APP_URANYX.find((t) => t.to === '/app-uranyx/smart-cooking')
  assert.deepEqual(aba, { to: '/app-uranyx/smart-cooking', label: 'Smart Cooking', adminOnly: true })
  assert.deepEqual(L.IDIOMAS_MAQUINA, ['pt-BR', 'pt-PT', 'en-US', 'es-ES'])
  assert.equal(L.IDIOMA_MAQUINA_PADRAO, 'pt-PT')

  // Resumo incompleto: os 4 idiomas, na ordem, com zero; idioma a mais vem no fim.
  const r0 = L.normalizarResumoMaquina({ idiomas: [{ idioma: 'es-ES', receitas: 28, publicadas: 28, editadas: 0 }, { idioma: 'fr-FR', receitas: 1 }] })
  assert.deepEqual(r0.idiomas.map((i) => [i.idioma, i.receitas]), [['pt-BR', 0], ['pt-PT', 0], ['en-US', 0], ['es-ES', 28], ['fr-FR', 1]])
  assert.equal(r0.idiomas[4].publicadas, 0)
  assert.deepEqual([r0.categorias, r0.ultima_sincronizacao, r0.rotas_locais, r0.maquinas_7d, r0.url_publica], [0, null, [], [], null])
  assert.equal(L.normalizarResumoMaquina(null).idiomas.length, 4)
  const r1 = L.normalizarResumoMaquina({
    categorias: [{ id: 1 }, { id: 2 }],
    ultima_sincronizacao: { id: 7, inicio: '2026-12-09T12:00:00Z', fim: null, situacao: 'rodando', resumo: null },
    rotas_locais: ['recipe', '', null],
    maquinas_7d: [{ device_id: 'CCC4B262080D', ultima_chamada: '2026-12-09T11:00:00Z', chamadas: 12 }, { chamadas: 1 }],
    url_publica: 'http://iot.uranyx.com.br',
  })
  assert.equal(r1.categorias, 2, 'lista de categorias conta')
  assert.equal(r1.ultima_sincronizacao.id, 7)
  assert.deepEqual(r1.rotas_locais, ['recipe'])
  assert.deepEqual(r1.maquinas_7d, [{ device_id: 'CCC4B262080D', ultima_chamada: '2026-12-09T11:00:00Z', chamadas: 12 }])
  assert.equal(L.normalizarResumoMaquina({ ultima_sincronizacao: {} }).ultima_sincronizacao, null, 'sem id não é sincronização')

  // Miniatura pela rota do painel; nada de "..".
  assert.equal(L.urlArquivoMaquina('uploads/20260815/e5c9.jpg'), '/api/app-uranyx/maquina/arquivo/uploads/20260815/e5c9.jpg')
  assert.equal(L.urlArquivoMaquina('/uploads/a b.jpg'), '/api/app-uranyx/maquina/arquivo/uploads/a%20b.jpg')
  assert.equal(L.urlArquivoMaquina('http://iot.uranyx.com.br/uploads/a%20b.jpg'), '/api/app-uranyx/maquina/arquivo/uploads/a%20b.jpg', 'URL inteira: só o caminho, sem codificar duas vezes')
  for (const ruim of ['', null, undefined, '../x.jpg', 'uploads/../../perfil', 'uploads/%2e%2e/x', 'http://x/']) {
    assert.equal(L.urlArquivoMaquina(ruim), null, `recusa ${ruim}`)
  }

  // Filtro: busca sem acento (nome, categoria, número), categoria e situação.
  const LISTA = [
    { id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', categoria_id: 1, categoria_nome: 'Aperitivos e Saladas', publicada: true, editada: false },
    { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', categoria_id: 5, categoria_nome: 'Sobremesas e Doces', publicada: false, editada: true },
    { id: 12, idioma: 'pt-PT', nome: 'Caldo verde', categoria_id: null, categoria_nome: null, publicada: true, editada: true },
  ]
  const ids = (f) => L.filtrarReceitasMaquina(LISTA, f).map((r) => r.id)
  assert.deepEqual(ids({}), [3, 9, 12])
  assert.deepEqual(ids({ busca: 'MACA' }), [3], 'sem acento e sem caixa')
  assert.deepEqual(ids({ busca: 'pao de lo' }), [9])
  assert.deepEqual(ids({ busca: 'doces' }), [9], 'acha pela categoria')
  assert.deepEqual(ids({ busca: '12' }), [12], 'acha pelo número')
  assert.deepEqual(ids({ categoria: '1' }), [3])
  assert.deepEqual(ids({ situacao: 'ocultas' }), [9])
  assert.deepEqual(ids({ situacao: 'publicadas' }), [3, 12])
  assert.deepEqual(ids({ situacao: 'editadas' }), [9, 12])
  assert.deepEqual(ids({ situacao: 'editadas', busca: 'caldo' }), [12])
  assert.equal(L.semAcento('Maçã Pão'), 'maca pao')

  // Dificuldade no vocabulário da própria receita.
  assert.deepEqual(L.opcoesDificuldadeMaquina('easy').map((o) => o.valor), ['easy', 'medium', 'hard'])
  assert.deepEqual(L.opcoesDificuldadeMaquina(null).map((o) => o.valor), ['easy', 'medium', 'hard'])
  assert.deepEqual(L.opcoesDificuldadeMaquina('media').map((o) => [o.valor, o.label]), [['facil', 'Fácil'], ['media', 'Média'], ['dificil', 'Difícil']])
  assert.deepEqual(L.opcoesDificuldadeMaquina('extrema').map((o) => o.valor), ['easy', 'medium', 'hard', 'extrema'], 'valor desconhecido continua na lista')
  assert.equal(L.rotulo(L.DIFICULDADE_MAQUINA_LABEL, 'hard'), 'Difícil')

  // Parâmetros de cozimento (os `cooking_params` do fornecedor), para ler.
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 11, seconds: 0, temperature: 100, speed: 0 }]), ['11 min · 100 °C'])
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 0, seconds: 0, temperature: 0, speed: 6 }]), ['velocidade 6'])
  assert.deepEqual(L.parametrosTexto([{ hours: 1, minutes: 5, seconds: 0, temperature: 40, speed: 0 }]), ['1 h 05 min · 40 °C'])
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 0, seconds: 30, temperature: 0, speed: 2 }]), ['30 s · velocidade 2'])
  assert.deepEqual(L.parametrosTexto([{ minutes: 2, sentido: 'reverso' }]), ['2 min · sentido reverso'], 'campo desconhecido aparece cru')
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 0, seconds: 0, temperature: 0, speed: 0 }]), [])
  assert.deepEqual(L.parametrosTexto([]), [])
  assert.deepEqual(L.parametrosTexto(null), [])
  assert.equal(L.rotulo(L.MODO_PASSO_MAQUINA_LABEL, '开放式'), 'Cozinhar (tampa aberta)')
  assert.equal(L.rotulo(L.UTENSILIO_MAQUINA_LABEL, '切菜配件'), 'Acessório de corte')
  assert.equal(L.rotulo(L.MODO_PASSO_MAQUINA_LABEL, '新模式'), '新模式', 'modo novo aparece cru')

  // Selo da sincronização.
  assert.equal(L.seloSincronizacao(null), 'nunca')
  assert.equal(L.seloSincronizacao({ situacao: 'na_fila', fim: null }), 'andamento')
  assert.equal(L.seloSincronizacao({ situacao: 'rodando', fim: null }), 'andamento')
  assert.equal(L.seloSincronizacao({ situacao: 'ok', fim: '2026-12-09T12:05:00Z' }), 'ok')
  assert.equal(L.seloSincronizacao({ situacao: 'falhou', fim: '2026-12-09T12:05:00Z', erro: 'JSON cortado' }), 'falhou')
  assert.equal(L.seloSincronizacao({ situacao: 'algo_novo', fim: null }), 'andamento', 'sem fim: ainda rodando')
  assert.equal(L.seloSincronizacao({ situacao: 'algo_novo', fim: 'x', erro: 'deu ruim' }), 'falhou')
  assert.equal(L.seloSincronizacao({ situacao: 'algo_novo', fim: 'x' }), 'ok')

  // Resumo da sincronização em linhas.
  assert.deepEqual(L.linhasResumoSincronizacao(null), [])
  assert.deepEqual(L.linhasResumoSincronizacao('227 receitas copiadas'), ['227 receitas copiadas'])
  assert.deepEqual(
    L.linhasResumoSincronizacao({ receitas: 227, imagens: 180, mantidas_editadas: 2, 'pt-PT': { receitas: 179, categorias: 9 }, avisos: ['a', 'b'], vazio: null }),
    ['receitas: 227', 'imagens: 180', 'editadas mantidas: 2', 'Português (Portugal): receitas 179, categorias 9', 'avisos: a, b'],
  )

  // Rótulo dos campos das porções (422 da API do app); os antigos continuam.
  assert.equal(L.campoLabel('porcoes.0.grupos.1.ingredientes.2.nome'), 'Porção 1 › Grupo 2 › Ingrediente 3 › Nome')
  assert.equal(L.campoLabel('porcoes.1.passos.0.descricao'), 'Porção 2 › Passo 1 › Descrição')
  assert.equal(L.campoLabel('dica_do_chef'), 'Dica do chef')
  assert.equal(L.campoLabel('ingredientes.2'), 'Ingredientes (item 3)')
  assert.deepEqual(
    L.linhasDoErro({ campos: { 'porcoes.0.passos.2.descricao': 'Muito longo' } }),
    ['Porção 1 › Passo 3 › Descrição: Muito longo'],
  )
}

// ---------------------------------------------------------------- o corpo do PUT
// Receita no formato do painel (contrato, seção 5), com os textos do fornecedor
// como vêm (\r\n, espaço no fim). FALSA.
const RECEITA = {
  id: 3,
  idioma: 'pt-PT',
  nome: 'Salada de cenouras com aipo',
  categoria_id: 1,
  categoria_nome: 'Aperitivos e Saladas',
  dificuldade: 'easy',
  imagem: 'uploads/20260815/e5c9.jpg',
  publicada: true,
  editada: false,
  origem: 'fornecedor',
  idiomas: ['pt-PT'],
  atualizado_em: '2026-11-20T10:46:43-03:00',
  descricao: 'Esta salada de legumes crus combina muito bem.\t\r\n',
  dica_do_chef: 'Para além disso\r\nFolhas de salsa\r\n',
  porcoes: [{
    quantidade: 4,
    unidade: 'porções',
    preparo_min: 5,
    cozimento_min: 5,
    grupos: [{
      nome: 'Ingrediente principal',
      ingredientes: [
        { nome: 'Cenoura', quantidade: '300', unidade: 'g' },
        { nome: 'Maçã', quantidade: '200', unidade: 'g' },
      ],
    }],
    passos: [
      { numero: 1, modo: '描述', utensilio: '切菜配件', descricao: 'Montar o acessório.\n', parametros: [] },
      { numero: 2, modo: '开放式', utensilio: null, descricao: 'Cozinhar.', parametros: [{ hours: 0, minutes: 11, seconds: 0, temperature: 100, speed: 0 }] },
    ],
  }],
}
const copia = (o) => JSON.parse(JSON.stringify(o))
{
  const f = L.formReceitaMaquina(RECEITA)
  assert.equal(f.categoria_id, '1')
  assert.equal(f.porcoes[0].quantidade, '4')
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, f), { corpo: {}, problemas: [] }, 'nada mudou')
  // O <textarea> devolve \n no lugar do \r\n: não é mudança.
  f.dica_do_chef = 'Para além disso\nFolhas de salsa'
  f.descricao = 'Esta salada de legumes crus combina muito bem.'
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, f).corpo, {})

  f.nome = '  Salada de cenoura  '
  f.publicada = false
  f.categoria_id = '2'
  f.dificuldade = 'medium'
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, f), {
    corpo: { nome: 'Salada de cenoura', publicada: false, categoria_id: 2, dificuldade: 'medium' },
    problemas: [],
  })

  // Um passo mudou: as porções vão inteiras, só com os textos.
  const g = L.formReceitaMaquina(RECEITA)
  g.porcoes[0].passos[1].descricao = 'Cozinhar 11 min a 100 °C.'
  const { corpo, problemas } = L.corpoReceitaMaquina(RECEITA, g)
  assert.deepEqual(problemas, [])
  assert.deepEqual(Object.keys(corpo), ['porcoes'])
  assert.deepEqual(corpo.porcoes, [{
    quantidade: 4,
    unidade: 'porções',
    grupos: [{ nome: 'Ingrediente principal', ingredientes: [{ nome: 'Cenoura', quantidade: '300', unidade: 'g' }, { nome: 'Maçã', quantidade: '200', unidade: 'g' }] }],
    passos: [{ descricao: 'Montar o acessório.' }, { descricao: 'Cozinhar 11 min a 100 °C.' }],
  }])
  assert.ok(!/parametros|modo|utensilio|numero|preparo|cozimento|temperature/.test(JSON.stringify(corpo)), 'parâmetros de cozimento nunca vão')
  assert.equal(typeof corpo.porcoes[0].quantidade, 'number', 'a quantidade que veio número volta número')

  // O que não sai daqui.
  const h = L.formReceitaMaquina(RECEITA)
  h.nome = 'x'
  h.porcoes[0].quantidade = '4,5'
  h.porcoes[0].grupos[0].ingredientes[1].nome = '  '
  h.porcoes[0].passos[0].descricao = ''
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, h).problemas, [
    'Nome: use pelo menos 2 letras.',
    'quantidade: use um número inteiro (ex.: 4).',
    'Ingrediente principal, ingrediente 2: o nome não pode ficar vazio.',
    'passo 1: a descrição não pode ficar vazia.',
  ])
  // Quantidade que já era texto continua texto.
  const comTexto = { ...copia(RECEITA), porcoes: [{ ...copia(RECEITA).porcoes[0], quantidade: '4 a 6' }] }
  const t = L.formReceitaMaquina(comTexto)
  t.porcoes[0].quantidade = '6 a 8'
  const r = L.corpoReceitaMaquina(comTexto, t)
  assert.deepEqual(r.problemas, [])
  assert.equal(r.corpo.porcoes[0].quantidade, '6 a 8')
  assert.equal(L.receitaDoFornecedor(RECEITA), true)
  assert.equal(L.receitaDoFornecedor({ origem: 'traducao' }), false)
}

// ---------------------------------------------------------------- rodar o <script setup>
function rodarScript(descriptor, nomesRetorno, extras) {
  const src = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const js = transpile(src, ts.ModuleKind.ESNext) + `\nreturn { ${nomesRetorno.join(', ')} }`
  const params = {
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, reactive: Vue.reactive, nextTick: Vue.nextTick,
    onMounted: (fn) => fn(),
    onBeforeUnmount: () => {},
    definePageMeta: () => {},
    withDefaults: (p, padrao) => ({ ...padrao, ...p }),
    Button: {},
    ...L,
    ...extras,
  }
  const icones = (descriptor.scriptSetup.content.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/) || [])[1] || ''
  for (const n of icones.split(',').map((s) => s.trim()).filter(Boolean)) params[n] = {}
  const nomes = Object.keys(params)
  return new Function(...nomes, js)(...nomes.map((n) => params[n]))
}

// Relógio falso: os setTimeout da tela ficam numa fila que o teste roda.
function relogio() {
  const fila = new Map()
  let n = 0
  return {
    fila,
    setTimeout: (fn, ms) => { fila.set(++n, { fn, ms }); return n },
    clearTimeout: (id) => { fila.delete(id) },
    async rodar() {
      const [[id, { fn }]] = [...fila.entries()]
      fila.delete(id)
      fn()
      await tick()
      await tick()
    },
  }
}

const RESUMO = {
  idiomas: [
    { idioma: 'pt-PT', receitas: 179, publicadas: 179, editadas: 0 },
    { idioma: 'en-US', receitas: 20, publicadas: 20, editadas: 0 },
    { idioma: 'es-ES', receitas: 28, publicadas: 28, editadas: 0 },
  ],
  categorias: 12,
  ultima_sincronizacao: { id: 40, inicio: '2026-12-09T09:00:00Z', fim: '2026-12-09T09:04:00Z', situacao: 'ok', resumo: { receitas: 227 }, erro: null },
  rotas_locais: [],
  maquinas_7d: [{ device_id: 'CCC4B262080D', ultima_chamada: '2026-12-09T11:00:00Z', chamadas: 12 }],
  url_publica: 'http://iot.uranyx.com.br',
}
const CATEGORIAS = {
  'pt-PT': [{ id: 1, idioma: 'pt-PT', nome: 'Aperitivos e Saladas', ordem: 1, ativa: true, editada: false }, { id: 5, idioma: 'pt-PT', nome: 'Sobremesas e Doces', ordem: 5, ativa: true, editada: false }],
  'pt-BR': [{ id: 1, idioma: 'pt-BR', nome: 'Entradas e Saladas', ordem: 1, ativa: true, editada: true }],
}
const LISTA_PT = [
  { id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', categoria_id: 1, categoria_nome: 'Aperitivos e Saladas', dificuldade: 'easy', imagem: 'uploads/20260815/e5c9.jpg', publicada: true, editada: false, origem: 'fornecedor', idiomas: ['pt-PT', 'pt-BR'], atualizado_em: null },
  { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', categoria_id: 5, categoria_nome: 'Sobremesas e Doces', dificuldade: 'medium', imagem: null, publicada: false, editada: true, origem: 'fornecedor', idiomas: ['pt-PT'], atualizado_em: null },
]

function apiFalsa(respostas) {
  const pedidos = []
  return {
    pedidos,
    respostas,
    chamar: async (caminho, opts = {}) => {
      pedidos.push({ caminho, opts })
      const r = respostas[caminho]
      if (!r) throw Object.assign(new Error('x'), { status: 404, data: { detail: 'Not Found' } })
      return r(opts)
    },
  }
}

// ---------------------------------------------------------------- pages/app-uranyx/smart-cooking.vue
async function testarPagina() {
  const sincronizacoes = []
  const api = apiFalsa({
    'maquina/resumo': () => copia(RESUMO),
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    'maquina/receitas': (o) => (o.query.idioma === 'pt-PT' ? copia(LISTA_PT) : []),
    'maquina/sincronizar': () => ({ id: 41 }),
    'maquina/sincronizacoes': () => copia(sincronizacoes),
  })
  const toasts = fakeToasts()
  const r = relogio()
  const desmontar = []
  const nomes = ['resumo', 'receitas', 'categorias', 'filtradas', 'idioma', 'categoria', 'busca', 'situacao', 'erro', 'contagem',
    'carregar', 'sincronizar', 'acompanhando', 'sincronizacaoNaTela', 'erroSync', 'abrir', 'alvo', 'gavetaAberta', 'aoSalvar', 'aoAbrir', 'rotuloIdioma']
  const tela = rodarScript(pagina, nomes, {
    useToasts: () => toasts,
    useAppUranyx: () => ({ indisponivel: Vue.ref(null), chamar: api.chamar }),
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
    onBeforeUnmount: (fn) => desmontar.push(fn),
  })
  await tick()
  await tick()

  // Carga: resumo, categorias e receitas do pt-PT.
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query ?? null]), [
    ['maquina/resumo', null],
    ['maquina/categorias', { idioma: 'pt-PT' }],
    ['maquina/receitas', { idioma: 'pt-PT' }],
  ])
  assert.equal(tela.resumo.value.idiomas.length, 4)
  assert.equal(tela.receitas.value.length, 2)
  assert.deepEqual(tela.contagem.value, { total: 2, ocultas: 1, editadas: 1 })
  assert.equal(tela.rotuloIdioma('pt-PT'), 'pt-PT · Português (Portugal) (179)')
  assert.equal(tela.rotuloIdioma('pt-BR'), 'pt-BR · Português (Brasil) (0)')
  assert.equal(tela.acompanhando.value, false, 'a última sincronização já terminou')

  // Filtros.
  tela.busca.value = 'MACA'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [3])
  tela.busca.value = ''
  tela.situacao.value = 'ocultas'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [9])
  tela.situacao.value = ''
  tela.categoria.value = '5'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [9])

  // Troca de idioma: relê categorias e receitas; a categoria que não existe lá sai do filtro.
  api.pedidos.length = 0
  tela.idioma.value = 'pt-BR'
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query]), [
    ['maquina/categorias', { idioma: 'pt-BR' }],
    ['maquina/receitas', { idioma: 'pt-BR' }],
  ])
  assert.equal(tela.categoria.value, '', 'categoria 5 não existe em pt-BR')
  assert.deepEqual(tela.receitas.value, [])
  tela.idioma.value = 'pt-PT'
  await tick()
  await tick()

  // Gaveta: abre na versão da linha ou na de outro idioma.
  tela.abrir(LISTA_PT[0])
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-PT' })
  assert.equal(tela.gavetaAberta.value, true)
  tela.abrir(LISTA_PT[0], 'pt-BR')
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-BR' })
  tela.aoAbrir({ id: 3, idioma: 'pt-PT' })
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-PT' })
  // O salvo volta para a lista (a categoria nova pelo nome da lista de categorias).
  tela.aoSalvar({ ...LISTA_PT[1], nome: 'Pão de ló de Ovar', categoria_id: 1, categoria_nome: undefined, publicada: true, editada: true })
  const salva = tela.receitas.value.find((x) => x.id === 9)
  assert.deepEqual([salva.nome, salva.categoria_nome, salva.publicada], ['Pão de ló de Ovar', 'Aperitivos e Saladas', true])

  // Sincronizar: POST → 202 {id} → acompanha o histórico até terminar.
  api.pedidos.length = 0
  sincronizacoes.push({ id: 41, inicio: '2026-12-09T12:00:00Z', fim: null, situacao: 'na_fila', resumo: null, erro: null }, { ...RESUMO.ultima_sincronizacao })
  await tela.sincronizar()
  await tick()
  assert.deepEqual(api.pedidos.slice(0, 2).map((p) => [p.caminho, p.opts.method ?? 'GET']), [['maquina/sincronizar', 'POST'], ['maquina/sincronizacoes', 'GET']])
  assert.equal(toasts.log.at(-1).kind, 'info')
  assert.equal(tela.acompanhando.value, true)
  assert.equal(tela.sincronizacaoNaTela.value.id, 41, 'o cartão mostra a que está rodando')
  assert.equal(r.fila.size, 1, 'próxima consulta agendada')
  assert.equal([...r.fila.values()][0].ms, 3000)
  // Clique repetido enquanto acompanha: nada sai.
  const n = api.pedidos.length
  await tela.sincronizar()
  assert.equal(api.pedidos.length, n)

  sincronizacoes[0] = { ...sincronizacoes[0], situacao: 'rodando' }
  await r.rodar()
  assert.equal(tela.acompanhando.value, true)
  assert.equal(r.fila.size, 1)

  sincronizacoes[0] = { ...sincronizacoes[0], situacao: 'ok', fim: '2026-12-09T12:04:00Z', resumo: { receitas: 227, imagens: 180 } }
  RESUMO.ultima_sincronizacao = copia(sincronizacoes[0])
  api.pedidos.length = 0
  await r.rodar()
  assert.equal(tela.acompanhando.value, false)
  assert.equal(r.fila.size, 0, 'parou de consultar')
  assert.equal(toasts.log.at(-1).kind, 'success')
  assert.deepEqual(toasts.log.at(-1).lines, ['receitas: 227', 'imagens: 180'])
  assert.deepEqual(api.pedidos.map((p) => p.caminho).sort(), ['maquina/categorias', 'maquina/receitas', 'maquina/resumo', 'maquina/sincronizacoes'], 'relê a tela')

  // Sincronização que falha: aviso com o erro dela.
  api.respostas['maquina/sincronizar'] = () => ({ id: 42 })
  sincronizacoes.unshift({ id: 42, inicio: '2026-12-09T13:00:00Z', fim: '2026-12-09T13:00:05Z', situacao: 'falhou', resumo: null, erro: 'O fornecedor cortou a resposta (JSON inválido).' })
  await tela.sincronizar()
  await tick()
  await tick()
  assert.equal(toasts.log.at(-1).kind, 'error')
  assert.equal(toasts.log.at(-1).lines, 'O fornecedor cortou a resposta (JSON inválido).')
  assert.equal(tela.acompanhando.value, false)

  // 409 (já tem uma rodando): acompanha a mais recente do histórico.
  api.respostas['maquina/sincronizar'] = () => { throw Object.assign(new Error('409'), { status: 409, data: { erro: 'conflito', mensagem: 'Já há uma sincronização rodando.' } }) }
  sincronizacoes.unshift({ id: 43, inicio: '2026-12-09T14:00:00Z', fim: null, situacao: 'rodando', resumo: null, erro: null })
  await tela.sincronizar()
  await tick()
  assert.equal(toasts.log.at(-1).kind, 'info')
  assert.equal(toasts.log.at(-1).lines, 'Já há uma sincronização rodando.')
  assert.equal(tela.acompanhando.value, true)
  assert.equal(tela.sincronizacaoNaTela.value.id, 43)

  // Saiu da tela: a consulta agendada é cancelada.
  assert.equal(r.fila.size, 1)
  desmontar.forEach((fn) => fn())
  assert.equal(r.fila.size, 0)

  // Erro na lista: a frase em português.
  api.respostas['maquina/receitas'] = () => { throw Object.assign(new Error('x'), { status: 503, data: { erro: 'app_uranyx_indisponivel' } }) }
  await tela.carregar()
  assert.equal(tela.erro.value, 'API do app fora do ar ou não configurada')
}

// A sincronização que já estava rodando quando a tela abriu: acompanha sozinha.
async function testarPaginaAcompanhaAoAbrir() {
  const api = apiFalsa({
    'maquina/resumo': () => ({ ...copia(RESUMO), ultima_sincronizacao: { id: 50, inicio: '2026-12-09T15:00:00Z', fim: null, situacao: 'rodando', resumo: null } }),
    'maquina/categorias': () => [],
    'maquina/receitas': () => [],
    'maquina/sincronizacoes': () => [{ id: 50, inicio: '2026-12-09T15:00:00Z', fim: null, situacao: 'rodando', resumo: null }],
  })
  const r = relogio()
  const tela = rodarScript(pagina, ['acompanhando', 'sincronizacaoNaTela'], {
    useToasts: fakeToasts,
    useAppUranyx: () => ({ indisponivel: Vue.ref(null), chamar: api.chamar }),
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
  })
  await tick()
  await tick()
  assert.equal(tela.acompanhando.value, true)
  assert.ok(api.pedidos.some((p) => p.caminho === 'maquina/sincronizacoes'))
  assert.equal(tela.sincronizacaoNaTela.value.id, 50)
  assert.equal(r.fila.size, 1)
}

// ---------------------------------------------------------------- components/AppUranyxMaquinaReceitaGaveta.vue
async function testarGaveta() {
  const dg = d['AppUranyxMaquinaReceitaGaveta.vue']
  const versoes = {
    'pt-PT': copia(RECEITA),
    'pt-BR': { ...copia(RECEITA), idioma: 'pt-BR', origem: 'traducao', publicada: false, idiomas: ['pt-PT', 'pt-BR'], nome: 'Salada de cenoura com aipo' },
  }
  const api = apiFalsa({
    'maquina/receitas/3': (o) => {
      if (o.method === 'PUT') return { ...versoes[o.query.idioma], ...o.body, editada: true }
      if (o.method === 'DELETE') return null
      return copia(versoes[o.query.idioma])
    },
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    'maquina/receitas/3/traduzir': () => copia(versoes['pt-BR']),
  })
  const props = Vue.reactive({ open: true, alvo: { id: 3, idioma: 'pt-PT' } })
  const emitidos = []
  const toasts = fakeToasts()
  const confirmacoes = []
  let confirmar = true
  const g = rodarScript(dg, ['receita', 'form', 'salvar', 'traduzir', 'apagar', 'erros', 'podeTraduzir', 'doFornecedor', 'opcoesCategoria', 'dificuldades', 'mudou'], {
    defineProps: () => props,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useToasts: () => toasts,
    useAppUranyx: () => ({ chamar: api.chamar }),
    window: { confirm: (m) => { confirmacoes.push(m); return confirmar } },
  })
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query]), [
    ['maquina/receitas/3', { idioma: 'pt-PT' }],
    ['maquina/categorias', { idioma: 'pt-PT' }],
  ])
  assert.equal(g.receita.value.nome, RECEITA.nome)
  assert.equal(g.podeTraduzir.value, true)
  assert.equal(g.doFornecedor.value, true)
  assert.deepEqual(g.dificuldades.value.map((x) => x.valor), ['easy', 'medium', 'hard'])
  assert.deepEqual(g.opcoesCategoria.value.map((x) => x.valor), ['1', '5'])

  // Nada mudou: fecha sem PUT.
  api.pedidos.length = 0
  await g.salvar()
  assert.equal(api.pedidos.length, 0)
  assert.deepEqual(emitidos.at(-1), ['update:open', false])

  // Mudou o nome e um passo: PUT com ?idioma= e só os textos.
  g.form.nome = 'Salada de cenouras'
  g.form.porcoes[0].passos[1].descricao = 'Cozinhar até ficar macio.'
  assert.equal(g.mudou.value, true)
  await g.salvar()
  const put = api.pedidos.at(-1)
  assert.equal(put.caminho, 'maquina/receitas/3')
  assert.equal(put.opts.method, 'PUT')
  assert.deepEqual(put.opts.query, { idioma: 'pt-PT' })
  assert.deepEqual(Object.keys(put.opts.body), ['nome', 'porcoes'])
  assert.ok(!/parametros|temperature/.test(JSON.stringify(put.opts.body)))
  assert.equal(emitidos.find(([ev]) => ev === 'salva')[1].nome, 'Salada de cenouras')
  assert.equal(toasts.log.at(-1).kind, 'success')

  // Nome curto não sai; erro da API mostra os campos.
  g.form.nome = 'x'
  const n = api.pedidos.length
  await g.salvar()
  assert.equal(api.pedidos.length, n)
  assert.deepEqual(g.erros.value, ['Nome: use pelo menos 2 letras.'])
  g.form.nome = 'Salada'
  api.respostas['maquina/receitas/3'] = () => { throw Object.assign(new Error('x'), { status: 422, data: { erro: 'validacao', mensagem: 'Confira os dados e tente de novo.', campos: { 'porcoes.0.passos.1.descricao': 'Muito longo' } } }) }
  await g.salvar()
  assert.deepEqual(g.erros.value, ['Confira os dados e tente de novo.', 'Porção 1 › Passo 2 › Descrição: Muito longo'])
  api.respostas['maquina/receitas/3'] = (o) => (o.method === 'DELETE' ? null : copia(versoes[o.query.idioma]))

  // Traduzir para pt-BR: com mudança não salva, pergunta antes; POST com de/para; abre a cópia.
  emitidos.length = 0
  confirmar = false
  await g.traduzir()
  assert.ok(confirmacoes.at(-1).includes('se perdem'))
  assert.ok(!api.pedidos.some((p) => p.caminho.endsWith('/traduzir')), 'quem desistiu não traduz')
  confirmar = true
  await g.traduzir()
  const tr = api.pedidos.at(-1)
  assert.equal(tr.caminho, 'maquina/receitas/3/traduzir')
  assert.equal(tr.opts.method, 'POST')
  assert.deepEqual(tr.opts.query, { de: 'pt-PT', para: 'pt-BR' })
  assert.ok(!tr.opts.body, 'sem corpo')
  assert.equal(emitidos[0][0], 'traduzida')
  assert.deepEqual(emitidos.at(-1), ['abrir', { id: 3, idioma: 'pt-BR' }])
  assert.match(toasts.log.at(-1).lines, /Publicada/, 'cópia oculta: avisa que precisa publicar')

  // 409: a cópia já existe → abre a que existe.
  emitidos.length = 0
  api.respostas['maquina/receitas/3/traduzir'] = () => { throw Object.assign(new Error('409'), { status: 409, data: { erro: 'conflito', mensagem: 'Já existe.' } }) }
  g.form.nome = g.receita.value.nome
  g.form.porcoes[0].passos[1].descricao = g.receita.value.porcoes[0].passos[1].descricao
  await g.traduzir()
  assert.deepEqual(emitidos, [['abrir', { id: 3, idioma: 'pt-BR' }]])
  assert.equal(toasts.log.at(-1).kind, 'info')

  // A do fornecedor não se apaga.
  const antes = api.pedidos.length
  await g.apagar()
  assert.equal(api.pedidos.length, antes)

  // A gaveta na versão pt-BR (tradução): recarrega, não oferece traduzir, apaga com ?idioma=.
  props.alvo = { id: 3, idioma: 'pt-BR' }
  await tick()
  await tick()
  assert.equal(g.receita.value.idioma, 'pt-BR')
  assert.equal(g.podeTraduzir.value, false)
  assert.equal(g.doFornecedor.value, false)
  emitidos.length = 0
  await g.apagar()
  assert.match(confirmacoes.at(-1), /Apagar a tradução pt-BR de "Salada de cenoura com aipo"\? Não dá para desfazer\. A máquina volta a mostrar a versão pt-PT\./)
  const del = api.pedidos.at(-1)
  assert.deepEqual([del.caminho, del.opts.method, del.opts.query], ['maquina/receitas/3', 'DELETE', { idioma: 'pt-BR' }])
  assert.deepEqual(emitidos, [['apagada', { id: 3, idioma: 'pt-BR' }], ['update:open', false]])

  // Na tela (SSR): modo, utensílio e parâmetros para ler; o botão de traduzir no pt-PT.
  const componentes = { AppUranyxGaveta: caixaFalsa(), Button: caixaFalsa('button') }
  ALIAS['~/composables/useAppUranyx'] = { useAppUranyx: () => ({ chamar: api.chamar }) }
  const htmlPt = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-PT' } }, componentes)
  assert.match(htmlPt, /Traduzir para pt-BR/)
  assert.match(htmlPt, /Cozinhar \(tampa aberta\)/)
  assert.match(htmlPt, /Acessório de corte/)
  assert.match(htmlPt, /11 min · 100 °C/)
  assert.match(htmlPt, /preparo 5 min · cozimento 5 min/)
  assert.match(htmlPt, /A do fornecedor não se apaga/)
  assert.ok(!/Apagar tradução/.test(htmlPt))
  const htmlBr = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-BR' } }, componentes)
  assert.ok(!/Traduzir para pt-BR/.test(htmlBr))
  assert.match(htmlBr, /Apagar tradução/)
}

// ---------------------------------------------------------------- SSR
const iconeFalso = { render: () => null }
ALIAS['lucide-vue-next'] = new Proxy({}, { get: () => iconeFalso })
const caixaFalsa = (tag = 'div') => ({
  props: ['title', 'titulo', 'subtitulo'],
  setup(p, { slots }) {
    return () => Vue.h(tag, [p.title || p.titulo || null, p.subtitulo || null, slots['cabecalho-extra']?.(), slots.default?.(), slots.rodape?.()])
  },
})
ALIAS['~/components/ui/button'] = { Button: caixaFalsa('button') }

async function renderizar(descriptor, props, { globais = {}, componentes = {} } = {}) {
  const { content } = compileScript(descriptor, { id: 'teste', inlineTemplate: true })
  const mod = {}
  const g = {
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, reactive: Vue.reactive, nextTick: Vue.nextTick,
    onMounted: Vue.onMounted, ...globais,
  }
  const nomes = Object.keys(g)
  new Function('exports', 'require', ...nomes, transpile(content))(mod, requerer, ...nomes.map((n) => g[n]))
  const app = Vue.createSSRApp(mod.default, props)
  for (const [n, c] of Object.entries(componentes)) app.component(n, c)
  return renderToString(app)
}

// A gaveta carrega no watch (immediate): no SSR do teste, espera a carga antes de desenhar.
function renderizarCarregado(descriptor, props, componentes) {
  return renderizar(descriptor, props, {
    globais: {
      useToasts: fakeToasts,
      watch: (fonte, cb, opts = {}) => {
        if (opts.immediate) Vue.onServerPrefetch(async () => { cb(); await tick(); await tick() })
        return Vue.watch(fonte, cb, { ...opts, immediate: false })
      },
    },
    componentes,
  })
}

async function testarResumo() {
  const dr = d['AppUranyxMaquinaResumo.vue']
  const base = L.normalizarResumoMaquina(RESUMO)
  const html = await renderizar(dr, { resumo: base, sincronizacao: null })
  assert.match(html, /Receitas por idioma/)
  for (const i of ['pt-BR', 'pt-PT', 'en-US', 'es-ES']) assert.ok(html.includes(`>${i}<`), `linha ${i}`)
  assert.match(html, /ainda não rodou/)
  assert.match(html, /Nenhuma: tudo vai ao fornecedor\./)
  assert.match(html, /As rotas de receita ainda não estão ligadas/)
  assert.match(html, /http:\/\/iot\.uranyx\.com\.br/)
  assert.match(html, />CCC4B262080D</)
  assert.match(html, /12 chamadas/)

  const ligado = await renderizar(dr, {
    resumo: { ...base, rotas_locais: ['recipe', 'recipes', 'recipe/detail', 'recipe/collect', 'recipe/categories'], maquinas_7d: [] },
    sincronizacao: { id: 41, inicio: '2026-12-09T12:00:00Z', fim: '2026-12-09T12:04:00Z', situacao: 'ok', resumo: { receitas: 227 } },
  })
  assert.match(ligado, />recipe\/detail</)
  assert.ok(!/ainda não estão ligadas/.test(ligado))
  assert.match(ligado, /deu certo/)
  assert.match(ligado, /receitas: 227/)
  assert.match(ligado, /Nenhuma máquina chamou o nosso servidor/)

  const falhou = await renderizar(dr, {
    resumo: base,
    sincronizacao: { id: 42, inicio: '2026-12-09T13:00:00Z', fim: '2026-12-09T13:00:05Z', situacao: 'falhou', resumo: null, erro: 'O fornecedor cortou a resposta.' },
  })
  assert.match(falhou, /pill-danger/)
  assert.match(falhou, /O fornecedor cortou a resposta\./)

  const naFila = await renderizar(dr, { resumo: base, sincronizacao: null, acompanhando: true })
  assert.match(naFila, /na fila/, 'acompanhando sem a linha no histórico ainda: na fila')
  assert.ok(!/ainda não rodou/.test(naFila))

  const semResumo = await renderizar(dr, { resumo: null, sincronizacao: null, carregando: true, erro: 'Não deu para carregar o resumo: sem conexão.' })
  assert.match(semResumo, /carregando…/)
  assert.match(semResumo, /Não deu para carregar o resumo/)
}

async function testarSincronizacoes() {
  const ds = d['AppUranyxMaquinaSincronizacoes.vue']
  const componentes = { AppUranyxGaveta: caixaFalsa(), Button: caixaFalsa('button') }
  const html = await renderizar(ds, {
    open: true,
    lista: [
      { id: 43, inicio: '2026-12-09T14:00:00Z', fim: null, situacao: 'rodando', resumo: null },
      { id: 42, inicio: '2026-12-09T13:00:00Z', fim: '2026-12-09T13:00:05Z', situacao: 'falhou', resumo: null, erro: 'JSON cortado.' },
      { id: 41, inicio: '2026-12-09T12:00:00Z', fim: '2026-12-09T12:04:00Z', situacao: 'ok', resumo: { receitas: 227 } },
    ],
  }, { componentes })
  assert.match(html, /rodando/)
  assert.match(html, /JSON cortado\./)
  assert.match(html, /receitas: 227/)
  assert.match(html, /nº 41/)
  const vazio = await renderizar(ds, { open: true, lista: [] }, { componentes })
  assert.match(vazio, /Nenhuma sincronização ainda\./)
}

// ---------------------------------------------------------------- components/AppUranyxMaquinaCategorias.vue
async function testarCategorias() {
  const dc = d['AppUranyxMaquinaCategorias.vue']
  const api = apiFalsa({
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    'maquina/categorias/1': (o) => ({ ...CATEGORIAS['pt-PT'][0], ...o.body, editada: true }),
  })
  const props = Vue.reactive({ open: false, idioma: 'pt-PT' })
  const emitidos = []
  const c = rodarScript(dc, ['lista', 'forms', 'erros', 'salvar', 'idiomaAtual', 'mudou'], {
    defineProps: () => props,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useToasts: fakeToasts,
    useAppUranyx: () => ({ chamar: api.chamar }),
  })
  await tick()
  assert.equal(api.pedidos.length, 0, 'fechada não carrega')
  props.open = true
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query]), [['maquina/categorias', { idioma: 'pt-PT' }]])
  const cat = c.lista.value[0]
  assert.equal(c.mudou(cat), false)

  // Ordem inválida não sai.
  c.forms['1'].ordem = '-1'
  await c.salvar(cat)
  assert.equal(api.pedidos.length, 1)
  assert.deepEqual(c.erros['1'], ['Ordem: um número de 0 a 10000.'])

  // Só o que mudou, com ?idioma=.
  c.forms['1'].ordem = 1
  c.forms['1'].nome = 'Entradas e Saladas'
  c.forms['1'].ativa = false
  await c.salvar(cat)
  const put = api.pedidos.at(-1)
  assert.deepEqual([put.caminho, put.opts.method, put.opts.query, put.opts.body], ['maquina/categorias/1', 'PUT', { idioma: 'pt-PT' }, { nome: 'Entradas e Saladas', ativa: false }])
  assert.deepEqual(emitidos, [['mudou', undefined]])
  assert.equal(c.lista.value[0].nome, 'Entradas e Saladas')
  assert.equal(c.mudou(c.lista.value[0]), false, 'o formulário volta igual ao salvo')

  // Outro idioma na gaveta.
  c.idiomaAtual.value = 'pt-BR'
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.at(-1).opts.query, { idioma: 'pt-BR' })
  assert.equal(c.lista.value[0].nome, 'Entradas e Saladas')
}

testarPagina()
  .then(testarPaginaAcompanhaAoAbrir)
  .then(testarGaveta)
  .then(testarResumo)
  .then(testarSincronizacoes)
  .then(testarCategorias)
  .then(() => console.log('ok: app-uranyx-smart-cooking-sfc'))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
