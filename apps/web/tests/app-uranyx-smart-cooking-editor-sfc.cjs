// Run from apps/web: node tests/app-uranyx-smart-cooking-editor-sfc.cjs
// App Uranyx › Smart Cooking › receitas nossas (contrato 2, 09/12/2026): o
// editor da receita da máquina (/app-uranyx/maquina-receita/<id>?idioma=) e os
// componentes dele, pelas rotas /admin/maquina/* novas da API do app (modos,
// utensilios, ingredientes, fotos, receitas/{id}/completa, validar, previa,
// situacao, versoes, foto, maquinas-teste, forcar-atualizacao). A lista e a
// gaveta da aba têm o seu teste: app-uranyx-smart-cooking-sfc.cjs.
//
// O que este teste trava (seção 9.2 do contrato):
//  · a página e os componentes novos compilam; a página tem a trava do módulo
//    (admin + app-uranyx), as abas com a "Smart Cooking" marcada e a tela de
//    "API do app fora do ar";
//  · os helpers: tempo h:min:s e o inverso, os degraus de temperatura na faixa
//    do modo (com o 0 quando vale), os campos do modo, a troca de modo que põe
//    o padrão, o corpo do PUT SEM os campos só de leitura (senão "Campo não
//    permitido"), os problemas por campo (índice 0 = "Passo 1"), a cadeia de
//    idiomas com a preferência (e sem ela igual a antes), o resumo com e sem os
//    campos novos, o filtro "nossas"/"em teste"/"rascunho", os dois 409 (revisão
//    × números esgotados), MAC, molduras da foto, frações, confirmação de apagar;
//  · o editor: carrega a receita e os catálogos; 1,5 s depois de mexer, confere
//    (POST validar sem a revisão); salva (PUT completa com a revisão; o que o
//    servidor normalizou volta); 409 de revisão = faixa de recarregar/copiar, e
//    o que se digitou fica; 409 de números = a frase como veio; 422
//    receita_incompleta na situação = o erro embaixo do campo certo; a situação
//    com mudança não salva salva antes; versão em outro idioma; apagar (texto
//    da confirmação, volta para a outra versão); sair com mudança pergunta;
//    receita do fornecedor só para ler;
//  · os componentes: passo (modos liberados, padrão do modo, utensílio pela
//    regra, tempo), ingredientes (catálogo × novo, ½), busca no catálogo,
//    nova receita (em branco × duplicar, 409), máquinas de teste (MAC, tornar de
//    teste, tirar, forçar), prévia (os parâmetros), foto (HEIC, envio, erro da
//    API), o composable (foto sem reduzir abaixo de 15 MB; PUT foto).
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
const ticks = async (n = 4) => { for (let i = 0; i < n; i++) await tick() }
const copia = (o) => JSON.parse(JSON.stringify(o))

function fakeToasts() {
  const log = []
  const f = (kind) => (title, lines) => log.push({ kind, title, lines })
  return { log, success: f('success'), error: f('error'), warning: f('warning'), info: f('info') }
}

// ---------------------------------------------------------------- SFCs
const COMPONENTES = [
  'AppUranyxMaquinaNovaReceita.vue', 'AppUranyxMaquinaEditorGeral.vue', 'AppUranyxMaquinaFotoMaquina.vue',
  'AppUranyxMaquinaEditorPorcao.vue', 'AppUranyxMaquinaEditorIngredientes.vue', 'AppUranyxMaquinaBuscaIngrediente.vue',
  'AppUranyxMaquinaEditorPassos.vue', 'AppUranyxMaquinaEditorPasso.vue', 'AppUranyxMaquinaProblemas.vue',
  'AppUranyxMaquinaPrevia.vue', 'AppUranyxMaquinaSituacao.vue', 'AppUranyxMaquinasTeste.vue',
]
const editor = sfc('../pages/app-uranyx/maquina-receita/[id].vue')
const d = {}
for (const c of COMPONENTES) d[c] = sfc(`../components/${c}`)

{
  const src = editor.scriptSetup.content
  const chamadas = src.match(/definePageMeta\(([\s\S]*?)\)\s*\n/g) || []
  assert.equal(chamadas.length, 1, 'um definePageMeta só')
  let meta
  new Function('definePageMeta', chamadas[0])((m) => { meta = m })
  assert.deepEqual(meta, { middleware: ['admin', 'app-uranyx'] }, 'middleware admin + app-uranyx')
  const tpl = editor.template.content
  assert.match(tpl, /<RouteTabs :tabs="TABS_APP_URANYX_RECEITA_MAQUINA" legado \/>/)
  assert.match(tpl, /<AppUranyxIndisponivel v-if="indisponivel"/)
  assert.ok(!/localStorage|sessionStorage|document\.cookie/.test(src), 'sem armazenamento do navegador')
  assert.ok(!/AppUranyxReceitaGaveta/.test(src + tpl), 'nada da aba Receitas do Descobrir')
  // Os parâmetros dos passos só pelo catálogo da API do app: nada de faixa escrita na tela.
  const passo = d['AppUranyxMaquinaEditorPasso.vue']
  assert.ok(!/\b(200|43200|18)\b/.test(passo.scriptSetup.content + passo.template.content), 'sem limite de modo fixo no passo')
}

// Nenhum MAC de máquina real (de fora) como exemplo ou placeholder na tela
// (chat apps, 09/12): o exemplo neutro é AABBCCDDEEFF. A de bancada é a
// DC8403AEC213: "Bancada" só junto dela. Nos dados falsos deste teste os MACs
// reais podem ficar, sem rótulo de bancada.
{
  const raiz = path.join(__dirname, '..')
  const arquivos = [
    ...fs.readdirSync(path.join(raiz, 'components')).filter((f) => /^AppUranyx.*\.vue$/.test(f)).map((f) => `components/${f}`),
    'pages/app-uranyx/smart-cooking.vue', 'pages/app-uranyx/maquina-receita/[id].vue', 'lib/appUranyx.ts',
  ]
  const DE_FORA = ['CCC4B262080D', 'CCC4B26207B6', '304A260F68C5', 'CCC4B2620855', 'CCC4B27BB331']
  for (const f of arquivos) {
    const src = fs.readFileSync(path.join(raiz, f), 'utf8')
    for (const mac of DE_FORA) assert.ok(!src.includes(mac), `${f}: MAC de máquina real (${mac}) na tela`)
    assert.ok(!/bancada/i.test(src) || src.includes('DC8403AEC213'), `${f}: "bancada" sem a DC8403AEC213`)
  }
  assert.match(d['AppUranyxMaquinasTeste.vue'].template.content, /placeholder="AABBCCDDEEFF"/)
  assert.match(d['AppUranyxMaquinaPrevia.vue'].template.content, /placeholder="AABBCCDDEEFF"/)
}

// ---------------------------------------------------------------- dados
const L = loadLib('../lib/appUranyx.ts')
ALIAS['~/lib/appUranyx'] = L

// O catálogo de modos como o GET maquina/modos da API do app manda de verdade
// (maquina_modos.catalogo() do backend em c8c384c): os 39 degraus e as faixas
// reais. Para atualizar, no backend: python -c "from app.servicos import
// maquina_modos as m, json; print(json.dumps(m.catalogo(), ensure_ascii=False))".
const MODOS = require('./app-uranyx-maquina-modos.json')
const DEGRAUS = MODOS.degraus_temperatura
const UTENSILIOS = [
  { id: 16, nome: '刮刀', nome_idioma: '刮刀', rotulo: 'Espátula', ordem: 1, usos_receita: 221, usos_passo: 0 },
  { id: 12, nome: '揉面刀', nome_idioma: '揉面刀', rotulo: 'Lâmina de amassar', ordem: 3, usos_receita: 40, usos_passo: 60 },
  { id: 13, nome: '切菜配件', nome_idioma: '切菜配件', rotulo: 'Acessório de corte', ordem: 2, usos_receita: 50, usos_passo: 90 },
]
const CATEGORIAS_ING = [
  { id: 0, nome: '', rotulo: 'Sem categoria', icone: '', ingredientes: 3 },
  { id: 8, nome: 'Vegetable', rotulo: 'Legumes e verduras', icone: 'uploads/heybez/veg.png', ingredientes: 440 },
]
const CATEGORIAS = {
  'pt-BR': [{ id: 1, idioma: 'pt-BR', nome: 'Entradas e Saladas', ordem: 1, ativa: true, editada: true }],
  'pt-PT': [{ id: 1, idioma: 'pt-PT', nome: 'Aperitivos e Saladas', ordem: 1, ativa: true, editada: false }, { id: 3, idioma: 'pt-PT', nome: 'Vegetarianos', ordem: 3, ativa: true, editada: false }],
}
const RESUMO = {
  idiomas: [{ idioma: 'pt-BR', receitas: 1, publicadas: 0, editadas: 0, em_teste: 0, locais: 1 }],
  categorias: 14,
  rotas_locais: [],
  maquinas_7d: [],
  idiomas_preferencia: { 'pt-PT': ['pt-BR'] },
  idiomas_receita_local: ['pt-BR', 'pt-PT', 'en-US', 'es-ES'],
  maquinas_teste: 1,
  rotas_receitas_locais: false,
}
// Uma receita nossa como o GET completa (seção 6.7) devolve.
const RECEITA = {
  id: 20000, idioma: 'pt-BR', origem: 'local', editavel: true, situacao: 'rascunho', sumiu: false, revisao: 7, versao: 9,
  criado_em: '2026-12-09T15:02:11-03:00', editada_em: '2026-12-09T16:40:02-03:00', copiada_de: { id: 3, idioma: 'pt-PT' },
  idiomas: [{ idioma: 'pt-BR', situacao: 'rascunho' }, { idioma: 'en-US', situacao: 'rascunho' }],
  nome: 'Salada de cenoura', categoria_id: 1, categoria_nome: 'Entradas e Saladas', categorias_extras: [3], dificuldade: 'easy',
  descricao: 'Uma salada.', dica_do_chef: 'Sirva fria.', foto: 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg', foto_trocada: false, foto_original: null,
  utensilios: [13, 16],
  porcao: {
    quantidade: 4, unidade: 'porções', instrucao: '', preparo_min: 5, cozimento_min: 5, calorias: 261, proteinas: 2, carboidratos: 18, gorduras: 19,
    grupos: [{ nome: 'Ingredientes', ingredientes: [{ ingrediente_id: 97, nome: 'Cenoura', quantidade: '300', unidade: 'g', categoria_id: 8, categoria_nome: 'Vegetable', icone: 'uploads/heybez/veg.png' }] }],
    passos: [{ numero: 1, modo: 'manual', modo_rotulo: 'Manual', device_mode: '自定义', utensilio_id: 13, utensilio_nome: '切菜配件', descricao: 'Picar.', foto: null, tempo_s: 0, temperatura: 0, velocidade: 6 }],
  },
  problemas: [{ campo: 'porcao.passos.0.velocidade', nivel: 'aviso', codigo: 'quente_e_rapido', mensagem: 'Velocidade alta.' }],
}

function apiFalsa(respostas) {
  const pedidos = []
  return {
    pedidos,
    respostas,
    chamar: async (caminho, opts = {}) => {
      pedidos.push({ caminho, opts: copia({ ...opts, body: opts.body instanceof FormData ? '[FormData]' : opts.body }) })
      const r = respostas[caminho]
      if (!r) throw Object.assign(new Error('x'), { status: 404, data: { erro: 'nao_encontrado', mensagem: 'Não encontrado.' } })
      return r(opts)
    },
  }
}
const erro = (status, data) => Object.assign(new Error(String(status)), { status, data })

// ---------------------------------------------------------------- lib/appUranyx.ts (contrato 2)
{
  // Tempo h:min:s.
  assert.deepEqual(L.segundosParaHms(3725), { h: 1, m: 2, s: 5 })
  assert.deepEqual(L.segundosParaHms(null), { h: 0, m: 0, s: 0 })
  assert.deepEqual(L.segundosParaHms(-5), { h: 0, m: 0, s: 0 })
  assert.equal(L.hmsParaSegundos({ h: 1, m: 2, s: 5 }), 3725)
  assert.equal(L.hmsParaSegundos({ h: '', m: '10', s: 'x' }), 600, 'texto vazio ou não número = 0')
  for (const t of [0, 1, 59, 60, 3599, 3600, 43200]) assert.equal(L.hmsParaSegundos(L.segundosParaHms(t)), t)
  assert.equal(L.tempoTexto(0), 'sem tempo')
  assert.equal(L.tempoTexto(90), '1 min 30 s')
  assert.equal(L.tempoTexto(3900), '1 h 05 min')

  // Degraus: os da máquina dentro da faixa do modo, mais o 0 quando vale.
  const manual = L.modoDoCatalogo(MODOS, 'manual')
  const aberta = L.modoDoCatalogo(MODOS, 'cozinha_aberta')
  const alta = L.modoDoCatalogo(MODOS, 'alta_temperatura')
  assert.equal(DEGRAUS.length, 39, 'os 39 degraus da máquina')
  assert.deepEqual(L.degrausNaFaixa(MODOS, manual), DEGRAUS, 'manual: 37 a 200 e o 0 (sem aquecer)')
  assert.deepEqual(L.degrausNaFaixa(MODOS, manual).filter((t) => t >= 90 && t <= 105), [90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 105], 'de 1 em 1 entre 90 e 100')
  assert.ok(!L.degrausNaFaixa(MODOS, manual).includes(165), 'acima de 160, de 10 em 10')
  assert.deepEqual(L.degrausNaFaixa(MODOS, aberta), DEGRAUS.slice(1), 'sem `zero`: nada de 0')
  assert.deepEqual(L.degrausNaFaixa(MODOS, L.modoDoCatalogo(MODOS, 'fermentar')), [37, 40, 45, 50, 55, 60, 65, 70])
  assert.deepEqual(L.degrausNaFaixa(MODOS, alta), [110, 115, 120, 125, 130, 135, 140, 145, 150, 155, 160, 170, 180, 190, 200])
  assert.deepEqual(L.degrausNaFaixa(MODOS, L.modoDoCatalogo(MODOS, 'descricao')), [])
  assert.deepEqual(L.degrausNaFaixa(null, manual), [0], 'sem os degraus: só o 0')
  assert.deepEqual(L.camposDoModo(manual), ['tempo_s', 'temperatura', 'velocidade'])
  assert.deepEqual(L.camposDoModo(aberta), ['tempo_s', 'temperatura'])
  assert.deepEqual(L.camposDoModo(alta), ['tempo_s', 'temperatura', 'velocidade'])
  assert.deepEqual(L.camposDoModo(L.modoDoCatalogo(MODOS, 'vapor')), ['tempo_s'])
  assert.deepEqual(L.camposDoModo(null), [])
  assert.deepEqual(
    L.modosLiberados(MODOS).map((m) => m.codigo),
    ['descricao', 'balanca', 'manual', 'cozinha_aberta', 'fermentar', 'vapor', 'temporizador', 'manter_quente', 'alta_temperatura'],
    'Turbo fora',
  )
  assert.equal(L.rotuloModoMaquina(alta), 'Alta temperatura (dourar) (nunca testado) · nenhuma receita do fornecedor usa')
  assert.equal(L.rotuloModoMaquina(manual), 'Manual · usado em 211 receitas')
  assert.equal(L.rotuloTemperaturaMaquina(0, manual.campos.temperatura), '0 – sem aquecer')

  // Troca de modo: os parâmetros vão para o padrão do novo (o que ele não tem, 0) e o utensílio também.
  const passo = { modo: 'manual', utensilio_id: 13, descricao: 'Picar.', foto: 'uploads/local/20261209/a.jpg', tempo_s: 30, temperatura: 60, velocidade: 6 }
  L.aplicarPadraoDoModo(passo, aberta)
  assert.deepEqual(passo, { modo: 'cozinha_aberta', modo_rotulo: 'Cozinha aberta', device_mode: '开放式', utensilio_id: 0, descricao: 'Picar.', foto: 'uploads/local/20261209/a.jpg', tempo_s: 600, temperatura: 100, velocidade: 0 })
  L.aplicarPadraoDoModo(passo, manual)
  assert.deepEqual([passo.tempo_s, passo.temperatura, passo.velocidade, passo.utensilio_id], [60, 0, 2, 12])
  L.aplicarPadraoDoModo(passo, alta)
  assert.deepEqual([passo.tempo_s, passo.temperatura, passo.velocidade, passo.utensilio_id], [600, 160, 2, 0])
  L.aplicarPadraoDoModo(passo, L.modoDoCatalogo(MODOS, 'fermentar'))
  assert.deepEqual([passo.tempo_s, passo.temperatura, passo.velocidade], [28800, 40, 0])
  assert.deepEqual(L.novoPassoMaquina(MODOS), { modo: 'descricao', modo_rotulo: 'Descrição', device_mode: '描述', utensilio_id: 0, descricao: '', foto: null, tempo_s: 0, temperatura: 0, velocidade: 0 })

  // O corpo do PUT: só os campos de entrada (o GET traz os só de leitura, que a API do app recusaria).
  const entrada = L.entradaDaReceita(RECEITA)
  assert.deepEqual(Object.keys(entrada), ['revisao', 'nome', 'categoria_id', 'categorias_extras', 'dificuldade', 'descricao', 'dica_do_chef', 'foto', 'utensilios', 'porcao'])
  assert.deepEqual(Object.keys(entrada.porcao), ['quantidade', 'unidade', 'instrucao', 'preparo_min', 'cozimento_min', 'calorias', 'proteinas', 'carboidratos', 'gorduras', 'grupos', 'passos'])
  assert.deepEqual(Object.keys(entrada.porcao.grupos[0].ingredientes[0]), ['ingrediente_id', 'nome', 'quantidade', 'unidade', 'categoria_id'])
  assert.deepEqual(Object.keys(entrada.porcao.passos[0]), ['modo', 'utensilio_id', 'descricao', 'foto', 'tempo_s', 'temperatura', 'velocidade'])
  const json = JSON.stringify(entrada)
  for (const so of ['"id"', 'origem', 'editavel', 'situacao', 'sumiu', 'versao', 'criado_em', 'editada_em', 'copiada_de', 'idiomas', 'categoria_nome', 'foto_trocada', 'foto_original', 'problemas', 'icone', 'numero', 'modo_rotulo', 'device_mode', 'utensilio_nome']) {
    assert.ok(!json.includes(so), `${so} não vai no PUT`)
  }
  assert.equal(entrada.revisao, 7)
  assert.ok(!('revisao' in L.entradaDaReceita({ ...RECEITA, revisao: undefined })), 'sem revisão (validar): não vai')
  assert.equal(L.entradaDaReceita({ ...RECEITA, porcao: { ...RECEITA.porcao, passos: [{ ...RECEITA.porcao.passos[0], utensilio_id: null }] } }).porcao.passos[0].utensilio_id, 0, 'utensílio null = 0')

  // Problemas por campo; índice 0 = "Passo 1".
  const lista = [
    { campo: 'porcao.passos.0.temperatura', nivel: 'erro', codigo: 'temperatura_fora', mensagem: 'Manual: temperatura 0 (sem aquecer) ou de 37 a 200 °C. Veio 30.' },
    { campo: 'porcao.passos.0.temperatura', nivel: 'aviso', codigo: 'x', mensagem: 'Outro.' },
    { campo: 'nome', nivel: 'aviso', codigo: 'curto', mensagem: 'Nome curto.' },
    { campo: 'utensilios.1', nivel: 'erro', codigo: 'utensilio', mensagem: 'Utensílio desconhecido.' },
  ]
  const pc = L.problemasPorCampo(lista)
  assert.deepEqual(Object.keys(pc), ['porcao.passos.0.temperatura', 'nome', 'utensilios.1'])
  assert.equal(pc['porcao.passos.0.temperatura'].length, 2)
  assert.equal(L.temErro(lista), true)
  assert.equal(L.temErro(lista.filter((p) => p.nivel === 'aviso')), false)
  assert.equal(L.temErro(null), false)
  assert.deepEqual(L.problemasDoCampo(pc, 'utensilios'), [])
  assert.equal(L.problemasDoCampo(pc, 'utensilios', true).length, 1, 'com os de dentro')
  assert.equal(L.problemasDoCampo(pc, 'porcao.passos', true).length, 2)
  assert.equal(L.campoLabel('porcao.passos.0.temperatura'), 'Passo 1 › Temperatura')
  assert.equal(L.campoLabel('porcao.grupos.1.ingredientes.2.quantidade'), 'Grupo 2 › Ingrediente 3 › Quantidade')
  assert.equal(L.campoLabel('porcao.calorias'), 'Porção › Calorias')
  assert.equal(L.campoLabel('porcao.passos.4'), 'Passo 5')
  assert.equal(L.campoLabel('foto'), 'Foto principal')
  assert.equal(L.campoLabel('categorias_extras'), 'Outras categorias')
  // Os `campos` do 422 entram na frente; a mesma frase no mesmo campo não se repete.
  const juntos = L.juntarProblemasMaquina(lista.slice(0, 1), { 'porcao.passos.0.temperatura': lista[0].mensagem, 'porcao.quantidade': 'Use um número inteiro' }, 'receita_incompleta')
  assert.deepEqual(juntos.map((p) => [p.campo, p.nivel, p.codigo]), [['porcao.quantidade', 'erro', 'receita_incompleta'], ['porcao.passos.0.temperatura', 'erro', 'temperatura_fora']])
  assert.deepEqual(L.idCampoMaquina('porcao.passos.0.temperatura'), 'campo-porcao-passos-0-temperatura')
  assert.deepEqual(L.prefixosCampoMaquina('porcao.passos.0.temperatura'), ['porcao.passos.0.temperatura', 'porcao.passos.0', 'porcao.passos', 'porcao'])

  // Os dois 409.
  assert.equal(L.conflitoMaquina({ status: 409, texto: 'Acabaram os números de receita nossa (20000 a 32767).' }), 'sequencia')
  assert.equal(L.conflitoMaquina({ status: 409, texto: 'Outra pessoa salvou esta receita.' }), 'revisao')
  assert.equal(L.conflitoMaquina({ status: 422, texto: 'x' }), null)

  // Cadeia de idiomas: sem a preferência igual a antes; com ela, a preferida na frente.
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-BR'), ['pt-BR', 'pt-PT'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-PT'), ['pt-PT'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-PT', null, { 'pt-PT': ['pt-BR'] }), ['pt-BR', 'pt-PT'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-BR', null, { 'pt-PT': ['pt-BR'] }), ['pt-BR', 'pt-PT'], 'a preferência do pt-PT não mexe no pt-BR')
  assert.equal(L.rotuloIdiomaServido('pt-PT', 'pt-BR', { 'pt-PT': ['pt-BR'] }), 'pt-PT', 'servida pela preferência: a máquina vê o idioma que pediu')
  assert.equal(L.rotuloIdiomaServido('pt-PT', 'pt-PT', {}), 'pt-PT')

  // Resumo com e sem os campos novos.
  const antigo = L.normalizarResumoMaquina({ idiomas: [{ idioma: 'pt-PT', receitas: 179, publicadas: 179, editadas: 0 }], rotas_locais: ['recipe', 'recipes', 'recipe/detail', 'recipe/collect', 'recipe/categories'] })
  assert.deepEqual([antigo.idiomas_preferencia, antigo.idiomas_receita_local, antigo.maquinas_teste], [{}, [], 0])
  assert.equal(antigo.rotas_receitas_locais, true, 'sem o campo: pelas rotas_locais')
  assert.equal(L.normalizarResumoMaquina({ rotas_locais: ['recipe', 'recipes'] }).rotas_receitas_locais, false, 'sem recipe/categories: desligada')
  assert.deepEqual(antigo.idiomas.find((i) => i.idioma === 'pt-PT'), { idioma: 'pt-PT', receitas: 179, publicadas: 179, editadas: 0, em_teste: 0, locais: 0 })
  const novo = L.normalizarResumoMaquina({ ...RESUMO, idiomas_preferencia: { 'pt-PT': ['pt-BR', 3] }, idiomas_receita_local: ['pt-BR', '', null] })
  assert.deepEqual(novo.idiomas_preferencia, { 'pt-PT': ['pt-BR'] })
  assert.deepEqual(novo.idiomas_receita_local, ['pt-BR'])
  assert.deepEqual([novo.maquinas_teste, novo.rotas_receitas_locais], [1, false])
  assert.deepEqual(novo.idiomas.find((i) => i.idioma === 'pt-BR'), { idioma: 'pt-BR', receitas: 1, publicadas: 0, editadas: 0, em_teste: 0, locais: 1 })
  assert.deepEqual(L.idiomasReceitaLocal(antigo), ['pt-BR', 'pt-PT', 'en-US', 'es-ES'])
  assert.deepEqual(L.idiomasReceitaLocal(novo), ['pt-BR'])

  // Situação da linha e o filtro da lista.
  assert.equal(L.situacaoDaLinhaMaquina({ situacao: 'teste', publicada: false }), 'teste')
  assert.equal(L.situacaoDaLinhaMaquina({ publicada: true }), 'publicada', 'API de antes: pela publicada')
  assert.equal(L.situacaoDaLinhaMaquina({ publicada: false }), 'rascunho')
  assert.equal(L.rotuloSituacaoLinhaMaquina('rascunho', false), 'Oculta')
  assert.equal(L.rotuloSituacaoLinhaMaquina('rascunho', true), 'Rascunho')
  assert.equal(L.rotuloSituacaoLinhaMaquina('teste', false), 'Em teste')
  assert.equal(L.receitaNossa({ editavel: false, origem: 'local' }), false, '`editavel` manda')
  assert.equal(L.receitaNossa({ origem: 'local' }), true)
  assert.equal(L.receitaNossa(null), false)
  const linhas = [
    { id: 3, idioma: 'pt-BR', nome: 'A', categoria_id: 1, publicada: true, situacao: 'publicada', editavel: false, origem: 'traducao' },
    { id: 9, idioma: 'pt-BR', nome: 'B', categoria_id: 1, publicada: false, situacao: 'teste', editavel: false, origem: 'traducao' },
    { id: 20000, idioma: 'pt-BR', nome: 'C', categoria_id: 1, publicada: false, situacao: 'rascunho', editavel: true, origem: 'local' },
    { id: 20001, idioma: 'pt-BR', nome: 'D', categoria_id: 1, publicada: true, situacao: 'publicada', editavel: true, origem: 'local' },
  ]
  const ids = (situacao) => L.filtrarReceitasMaquina(linhas, { categoria: '', busca: '', situacao }).map((r) => r.id)
  assert.deepEqual(ids('nossas'), [20000, 20001])
  assert.deepEqual(ids('em_teste'), [9])
  assert.deepEqual(ids('rascunho'), [20000])
  assert.deepEqual(ids('ocultas'), [9, 20000], 'em teste conta como oculta, como a API do app')
  assert.deepEqual(ids('publicadas'), [3, 20001])
  assert.deepEqual(Object.keys(L.SITUACAO_RECEITA_MAQUINA_LABEL).filter((k) => ['em_teste', 'rascunho', 'nossas'].includes(k)).length, 3)

  // A aba "Smart Cooking" marcada também no editor.
  const aba = L.TABS_APP_URANYX_RECEITA_MAQUINA.find((t) => t.to === '/app-uranyx/smart-cooking')
  assert.deepEqual(aba.abas.map((a) => a.to), ['/app-uranyx/smart-cooking', '/app-uranyx/maquina-receita'])
  assert.equal(L.TABS_APP_URANYX_RECEITA_MAQUINA.length, L.TABS_APP_URANYX.length)
  assert.ok(!L.TABS_APP_URANYX.find((t) => t.to === '/app-uranyx/smart-cooking').abas, 'as abas de sempre ficam como estão')
  assert.deepEqual(L.rotaEditorReceitaMaquina(20000, 'en-US'), { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'en-US' } })

  // Miúdos: fração, mover, MAC, busca das máquinas, molduras, foto, apagar.
  assert.equal(L.juntarFracao('1', '½'), '1½')
  assert.equal(L.juntarFracao('1½', '¼'), '1¼', 'troca a fração')
  assert.equal(L.juntarFracao('', '¾'), '¾')
  assert.equal(L.juntarFracao('a gosto', '½'), '½')
  const arr = ['a', 'b', 'c']
  assert.equal(L.moverItem(arr, 0, 2), true)
  assert.deepEqual(arr, ['b', 'c', 'a'])
  assert.equal(L.moverItem(arr, 0, -1), false)
  assert.equal(L.moverItem(arr, 2, 3), false)
  const o1 = {}
  const o2 = {}
  assert.equal(L.chaveItemMaquina(o1), L.chaveItemMaquina(o1))
  assert.notEqual(L.chaveItemMaquina(o1), L.chaveItemMaquina(o2))
  assert.equal(L.macMaquina('cc:c4:b2-62 08.0d'), 'CCC4B262080D')
  assert.ok(L.MAC_MAQUINA.test(L.macMaquina('ccc4b262080d')))
  assert.ok(!L.MAC_MAQUINA.test(L.macMaquina('CCC4B26208')))
  assert.equal(L.buscouDepois(null, '2026-12-09T17:00:00Z'), 'nunca')
  assert.equal(L.buscouDepois('2026-12-09T16:00:00Z', '2026-12-09T17:00:00Z'), 'antes')
  assert.equal(L.buscouDepois('2026-12-09T18:00:00Z', '2026-12-09T17:00:00Z'), 'depois')
  assert.equal(L.buscouDepois('2026-12-09T18:00:00Z', null), 'depois')
  assert.deepEqual(L.molduraCentral({ largura: 1200, altura: 800 }, { largura: 1024, altura: 600 }), { esquerda: 0, topo: 6.05, largura: 100, altura: 87.89 })
  assert.deepEqual(L.molduraCentral({ largura: 1200, altura: 800 }, { largura: 420, altura: 600 }), { esquerda: 26.67, topo: 0, largura: 46.67, altura: 100 })
  assert.deepEqual(L.MOLDURAS_FOTO_MAQUINA.map((m) => m.rotulo), ['1024×600', '420×600', '280×150'])
  assert.equal(L.problemaFotoMaquina({ size: 10, type: 'image/heic', name: 'IMG_1.HEIC' }), L.MSG_FOTO_MAQUINA_FORMATO)
  assert.equal(L.problemaFotoMaquina({ size: 10, type: '', name: 'IMG_1.heic' }), L.MSG_FOTO_MAQUINA_FORMATO)
  assert.equal(L.problemaFotoMaquina({ size: 0, type: 'image/jpeg' }), 'O arquivo chegou vazio.')
  assert.equal(L.problemaFotoMaquina({ size: 10, type: 'image/png' }), null)
  assert.equal(L.precisaReduzirFotoMaquina({ size: 15 * 1024 * 1024 }), false)
  assert.equal(L.precisaReduzirFotoMaquina({ size: 15 * 1024 * 1024 + 1 }), true)
  assert.match(L.confirmacaoApagarReceitaLocal({ nome: 'X', idioma: 'pt-BR', situacao: 'publicada', idiomas: [{}] }), /sai de todas as máquinas.*É a última versão desta receita: apaga também os favoritos das máquinas\./)
  assert.ok(!/favoritos/.test(L.confirmacaoApagarReceitaLocal({ nome: 'X', idioma: 'pt-BR', situacao: 'rascunho', idiomas: [{}, {}] })))
}

// ---------------------------------------------------------------- rodar o <script setup>
function rodarScript(descriptor, nomesRetorno, extras) {
  const src = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const js = transpile(src, ts.ModuleKind.ESNext) + `\nreturn { ${nomesRetorno.join(', ')} }`
  const params = {
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, reactive: Vue.reactive, nextTick: Vue.nextTick, toRaw: Vue.toRaw,
    onMounted: (fn) => fn(),
    onBeforeUnmount: () => {},
    definePageMeta: () => {},
    defineExpose: () => {},
    withDefaults: (p, padrao) => {
      const out = Vue.reactive({ ...Object.fromEntries(Object.entries(padrao).map(([k, v]) => [k, typeof v === 'function' ? v() : v])) })
      for (const k of Object.keys(p)) {
        Object.defineProperty(out, k, { get: () => p[k], enumerable: true, configurable: true })
      }
      return out
    },
    Button: {},
    ...L,
    ...extras,
  }
  const icones = (descriptor.scriptSetup.content.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/) || [])[1] || ''
  for (const n of icones.split(',').map((s) => s.trim()).filter(Boolean)) params[n] = {}
  const nomes = Object.keys(params)
  return new Function(...nomes, js)(...nomes.map((n) => params[n]))
}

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
      await ticks()
    },
  }
}

// ---------------------------------------------------------------- pages/app-uranyx/maquina-receita/[id].vue
function apiDoEditor() {
  const servidor = { 'pt-BR': copia(RECEITA), 'en-US': { ...copia(RECEITA), idioma: 'en-US', nome: 'Carrot salad', copiada_de: null } }
  const api = apiFalsa({
    'maquina/receitas/20000/completa': (o) => {
      const r = servidor[o.query.idioma]
      if (!r) throw erro(404, { erro: 'nao_encontrado', mensagem: 'Receita não encontrada.' })
      if (o.method === 'PUT') {
        if (o.body.revisao !== r.revisao) throw erro(409, { erro: 'conflito', mensagem: 'Outra pessoa salvou esta receita.' })
        // O servidor normaliza: o ingrediente novo ganha número, os passos ganham `numero`.
        const nova = { ...r, ...copia(o.body), revisao: r.revisao + 1, problemas: [] }
        nova.porcao.grupos.forEach((g) => g.ingredientes.forEach((i) => { if (i.ingrediente_id == null) i.ingrediente_id = 10000 }))
        nova.porcao.passos.forEach((p, i) => { p.numero = i + 1 })
        servidor[o.query.idioma] = nova
        return copia(nova)
      }
      return copia(r)
    },
    'maquina/modos': () => copia(MODOS),
    'maquina/utensilios': () => copia(UTENSILIOS),
    'maquina/ingredientes/categorias': () => copia(CATEGORIAS_ING),
    'maquina/resumo': () => copia(RESUMO),
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    'maquina/receitas/20000/validar': (o) => ({ problemas: o.body.nome.length < 3 ? [{ campo: 'nome', nivel: 'erro', codigo: 'curto', mensagem: 'Nome curto demais.' }] : [], item: {} }),
    'maquina/receitas/20000/situacao': (o) => {
      const r = servidor[o.query.idioma]
      r.situacao = o.body.situacao
      r.revisao += 1
      r.idiomas = r.idiomas.map((i) => (i.idioma === r.idioma ? { ...i, situacao: o.body.situacao } : i))
      return copia(r)
    },
    'maquina/receitas/20000/versoes': (o) => {
      servidor[o.query.para] = { ...copia(servidor[o.query.de]), idioma: o.query.para, situacao: 'rascunho', revisao: 1 }
      return copia(servidor[o.query.para])
    },
    'maquina/receitas/20000': () => null,
  })
  return { api, servidor }
}

async function testarEditor() {
  const { api, servidor } = apiDoEditor()
  const toasts = fakeToasts()
  const r = relogio()
  const route = Vue.reactive({ params: { id: '20000' }, query: { idioma: 'pt-BR' } })
  const rotas = []
  const guardas = {}
  const confirmacoes = []
  let confirmar = true
  let copiado = null
  const desmontar = []
  const nomes = ['receita', 'form', 'mudou', 'editavel', 'catalogo', 'utensilios', 'categorias', 'categoriasIngrediente', 'resumo', 'avisosCarga',
    'listaProblemas', 'porCampo', 'comErro', 'conflito', 'erro', 'erroCarga', 'salvar', 'mudarSituacao', 'criarVersao', 'paraVersao', 'apagar',
    'recarregar', 'copiarJson', 'idiomasNovos', 'rotasDesligadas', 'situacao', 'carregar', 'abrirIdioma', 'trocarFotoPrincipal']
  const tela = rodarScript(editor, nomes, {
    useToasts: () => toasts,
    useAppUranyx: () => ({ indisponivel: Vue.ref(null), chamar: api.chamar }),
    useRoute: () => route,
    useRouter: () => ({ push: (x) => { rotas.push(['push', x]) }, replace: (x) => { rotas.push(['replace', x]) } }),
    onBeforeRouteLeave: (fn) => { guardas.sair = fn },
    onBeforeRouteUpdate: (fn) => { guardas.trocar = fn },
    onBeforeUnmount: (fn) => desmontar.push(fn),
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
    window: { confirm: (m) => { confirmacoes.push(m); return confirmar }, addEventListener: () => {}, removeEventListener: () => {} },
    navigator: { clipboard: { writeText: async (t) => { copiado = t } } },
  })
  await ticks()

  // Carga: a receita e os catálogos (categorias da receita pela cadeia do painel: pt-BR e o recuo pt-PT).
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query ?? null]), [
    ['maquina/receitas/20000/completa', { idioma: 'pt-BR' }],
    ['maquina/modos', null],
    ['maquina/utensilios', { idioma: 'pt-BR' }],
    ['maquina/ingredientes/categorias', { idioma: 'pt-BR' }],
    ['maquina/resumo', null],
    ['maquina/categorias', { idioma: 'pt-BR' }],
    ['maquina/categorias', { idioma: 'pt-PT' }],
  ])
  assert.equal(tela.form.value.nome, 'Salada de cenoura')
  assert.equal(tela.editavel.value, true)
  assert.equal(tela.mudou.value, false)
  assert.equal(tela.catalogo.value.modos.length, 10, 'os 10 modos do catálogo real (Turbo incluso)')
  assert.deepEqual(tela.categorias.value.map((c) => [c.id, c.nome]), [[1, 'Entradas e Saladas'], [3, 'Vegetarianos']])
  assert.deepEqual(tela.avisosCarga.value, [])
  assert.equal(tela.rotasDesligadas.value, true)
  assert.deepEqual(tela.idiomasNovos.value, ['pt-PT', 'es-ES'])
  assert.deepEqual(tela.listaProblemas.value.map((p) => p.campo), ['porcao.passos.0.velocidade'])
  assert.equal(r.fila.size, 0, 'abrir não confere')

  // Mexer: 1,5 s parado e confere (POST validar com a entrada, SEM a revisão).
  tela.form.value.nome = 'Sa'
  await ticks()
  assert.equal(tela.mudou.value, true)
  assert.equal(r.fila.size, 1)
  assert.equal([...r.fila.values()][0].ms, 1500)
  tela.form.value.nome = 'Sb'
  await ticks()
  assert.equal(r.fila.size, 1, 'outra mudança: o relógio recomeça (um só agendado)')
  api.pedidos.length = 0
  await r.rodar()
  const val = api.pedidos.at(-1)
  assert.deepEqual([val.caminho, val.opts.method, val.opts.query], ['maquina/receitas/20000/validar', 'POST', { idioma: 'pt-BR' }])
  assert.ok(!('revisao' in val.opts.body))
  assert.deepEqual(Object.keys(val.opts.body), Object.keys(L.entradaDaReceita({ ...RECEITA, revisao: undefined })))
  assert.deepEqual(tela.listaProblemas.value.map((p) => p.mensagem), ['Nome curto demais.'])
  assert.deepEqual(tela.porCampo.value.nome.map((p) => p.nivel), ['erro'])
  assert.equal(tela.comErro.value, true)

  // Salvar: PUT completa com a revisão; volta como o servidor gravou (ingrediente novo com número).
  tela.form.value.nome = 'Salada de cenoura e maçã'
  tela.form.value.porcao.grupos[0].ingredientes.push({ ingrediente_id: null, nome: 'Maçã verde', quantidade: '1½', unidade: 'unidade', categoria_id: 8 })
  tela.trocarFotoPrincipal(null)
  await ticks()
  api.pedidos.length = 0
  assert.equal(await tela.salvar(), true)
  const put = api.pedidos.find((p) => p.opts.method === 'PUT')
  assert.equal(put.caminho, 'maquina/receitas/20000/completa')
  assert.deepEqual(put.opts.query, { idioma: 'pt-BR' })
  assert.equal(put.opts.body.revisao, 7)
  assert.equal(put.opts.body.foto, null)
  assert.ok(!/"(origem|editavel|situacao|problemas|categoria_nome|icone|numero|modo_rotulo)"/.test(JSON.stringify(put.opts.body)))
  assert.equal(tela.mudou.value, false)
  assert.equal(tela.receita.value.revisao, 8)
  assert.equal(tela.form.value.porcao.grupos[0].ingredientes[1].ingrediente_id, 10000, 'o número que o servidor deu')
  assert.equal(r.fila.size, 0, 'a receita que voltou do servidor não pede conferência')
  assert.equal(toasts.log.at(-1).kind, 'success')

  // 409 de revisão: a faixa; o que se digitou fica; "Copiar" leva o JSON sem a revisão.
  servidor['pt-BR'].revisao = 20
  tela.form.value.descricao = 'Mudou aqui.'
  await ticks()
  assert.equal(await tela.salvar(), false)
  assert.equal(tela.conflito.value, true)
  assert.equal(tela.erro.value, null)
  assert.equal(tela.form.value.descricao, 'Mudou aqui.')
  await tela.copiarJson()
  assert.equal(JSON.parse(copiado).descricao, 'Mudou aqui.')
  assert.ok(!('revisao' in JSON.parse(copiado)))
  // Recarregar com mudança pergunta; quem desiste fica com a mudança.
  confirmar = false
  await tela.recarregar()
  assert.equal(tela.form.value.descricao, 'Mudou aqui.')
  confirmar = true
  await tela.recarregar()
  await ticks()
  assert.equal(tela.conflito.value, false)
  assert.equal(tela.mudou.value, false)
  assert.equal(tela.receita.value.revisao, 20)

  // 409 de números esgotados (ingrediente novo): a frase como veio, sem a faixa de revisão.
  const putOk = api.respostas['maquina/receitas/20000/completa']
  api.respostas['maquina/receitas/20000/completa'] = (o) => (o.method === 'PUT'
    ? (() => { throw erro(409, { erro: 'conflito', mensagem: 'Acabaram os números de ingrediente nosso (10000 a 19999).' }) })()
    : putOk(o))
  tela.form.value.dica_do_chef = 'Outra dica.'
  await ticks()
  assert.equal(await tela.salvar(), false)
  assert.equal(tela.conflito.value, false)
  assert.equal(tela.erro.value, 'Acabaram os números de ingrediente nosso (10000 a 19999).')
  api.respostas['maquina/receitas/20000/completa'] = putOk

  // Situação com mudança não salva: salva antes (PUT completa) e só então PUT situacao com a revisão nova.
  api.pedidos.length = 0
  await tela.mudarSituacao('teste')
  assert.deepEqual(api.pedidos.filter((p) => p.opts.method === 'PUT').map((p) => [p.caminho, p.opts.body.revisao, p.opts.body.situacao ?? null]), [
    ['maquina/receitas/20000/completa', 20, null],
    ['maquina/receitas/20000/situacao', 21, 'teste'],
  ])
  assert.equal(tela.situacao.value, 'teste')
  assert.equal(tela.receita.value.revisao, 22)
  assert.equal(tela.mudou.value, false)
  assert.match(toasts.log.at(-1).title, /^Em teste: /)

  // 422 receita_incompleta ao publicar: o erro embaixo do campo (índice 0 = "Passo 1").
  api.respostas['maquina/receitas/20000/situacao'] = () => {
    throw erro(422, { erro: 'receita_incompleta', mensagem: 'Corrija os erros antes de pôr em teste ou publicar.', campos: { 'porcao.passos.0.temperatura': 'Manual: temperatura 0 (sem aquecer) ou de 37 a 200 °C. Veio 30.' } })
  }
  await tela.mudarSituacao('publicada')
  assert.equal(tela.situacao.value, 'teste', 'não mudou')
  assert.equal(tela.erro.value, 'Corrija os erros antes de pôr em teste ou publicar.')
  const doPasso = tela.porCampo.value['porcao.passos.0.temperatura']
  assert.deepEqual(doPasso.map((p) => [p.nivel, p.codigo]), [['erro', 'receita_incompleta']])
  assert.equal(L.campoLabel(doPasso[0].campo), 'Passo 1 › Temperatura')

  // Versão em outro idioma: POST versoes com de/para e abre a nova.
  tela.paraVersao.value = 'es-ES'
  rotas.length = 0
  await tela.criarVersao()
  const ver = api.pedidos.at(-1)
  assert.deepEqual([ver.caminho, ver.opts.method, ver.opts.query], ['maquina/receitas/20000/versoes', 'POST', { de: 'pt-BR', para: 'es-ES' }])
  assert.deepEqual(rotas, [['push', { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'es-ES' } }]])
  assert.equal(tela.paraVersao.value, '')
  // A que já existe (409): abre ela.
  api.respostas['maquina/receitas/20000/versoes'] = () => { throw erro(409, { erro: 'conflito', mensagem: 'A receita 20000 já existe em en-US.' }) }
  tela.paraVersao.value = 'en-US'
  await tela.criarVersao()
  assert.deepEqual(rotas.at(-1), ['push', { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'en-US' } }])
  assert.equal(toasts.log.at(-1).kind, 'info')

  // Sair com mudança não salva: pergunta (e quem desiste fica). Trocar de idioma também.
  tela.form.value.nome = 'Mais uma mudança'
  await ticks()
  confirmar = false
  assert.equal(guardas.sair(), false)
  assert.equal(guardas.trocar({ params: { id: '20000' }, query: { idioma: 'en-US' } }, { params: { id: '20000' }, query: { idioma: 'pt-BR' } }), false)
  confirmar = true
  assert.equal(guardas.sair(), undefined)

  // Apagar esta versão: a frase da confirmação; DELETE com ?idioma=; volta para a outra versão sem perguntar de novo.
  confirmacoes.length = 0
  rotas.length = 0
  await tela.apagar()
  assert.match(confirmacoes[0], /^Apagar a versão pt-BR de "Salada de cenoura e maçã"\? Não dá para desfazer\. Ela sai das máquinas de teste\.$/)
  const del = api.pedidos.at(-1)
  assert.deepEqual([del.caminho, del.opts.method, del.opts.query], ['maquina/receitas/20000', 'DELETE', { idioma: 'pt-BR' }])
  assert.deepEqual(rotas, [['replace', { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'en-US' } }]])
  confirmar = false
  assert.equal(guardas.sair(), undefined, 'apagou: sai sem perguntar')
  confirmar = true

  // Trocar a rota (outro idioma): recarrega aquela versão.
  api.pedidos.length = 0
  route.query = { idioma: 'en-US' }
  await ticks(6)
  assert.equal(api.pedidos[0].caminho, 'maquina/receitas/20000/completa')
  assert.deepEqual(api.pedidos[0].opts.query, { idioma: 'en-US' })
  assert.equal(tela.form.value.nome, 'Carrot salad')
  assert.equal(tela.mudou.value, false)

  // Versão que não existe: a frase do 404.
  route.query = { idioma: 'pt-PT' }
  await ticks(6)
  assert.equal(tela.erroCarga.value, 'A receita nº 20000 não existe em pt-PT.')

  // Saiu da tela: a conferência agendada é cancelada.
  route.query = { idioma: 'en-US' }
  await ticks(6)
  tela.form.value.nome = 'Carrot salad 2'
  await ticks()
  assert.equal(r.fila.size, 1)
  desmontar.forEach((fn) => fn())
  assert.equal(r.fila.size, 0)
}

// A receita do fornecedor aberta no editor: só leitura, nada de salvar nem conferir.
async function testarEditorSoLeitura() {
  const api = apiFalsa({
    'maquina/receitas/3/completa': () => ({ ...copia(RECEITA), id: 3, idioma: 'pt-PT', origem: 'fornecedor', editavel: false, situacao: 'publicada', idiomas: [{ idioma: 'pt-PT', situacao: 'publicada' }] }),
    'maquina/modos': () => { throw erro(500, { erro: 'interno', mensagem: 'Falhou.' }) },
    'maquina/utensilios': () => copia(UTENSILIOS),
    'maquina/ingredientes/categorias': () => copia(CATEGORIAS_ING),
    'maquina/resumo': () => copia(RESUMO),
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
  })
  const r = relogio()
  const tela = rodarScript(editor, ['editavel', 'salvar', 'catalogo', 'avisosCarga', 'form', 'mudou'], {
    useToasts: fakeToasts,
    useAppUranyx: () => ({ indisponivel: Vue.ref(null), chamar: api.chamar }),
    useRoute: () => Vue.reactive({ params: { id: '3' }, query: { idioma: 'pt-PT' } }),
    useRouter: () => ({ push: () => {}, replace: () => {} }),
    onBeforeRouteLeave: () => {},
    onBeforeRouteUpdate: () => {},
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
    window: { confirm: () => true, addEventListener: () => {}, removeEventListener: () => {} },
  })
  await ticks()
  assert.equal(tela.editavel.value, false)
  assert.equal(tela.catalogo.value, null)
  assert.match(tela.avisosCarga.value[0], /^O catálogo de modos não carregou: Falhou\./)
  tela.form.value.nome = 'x'
  await ticks()
  assert.equal(r.fila.size, 0, 'só leitura: não confere')
  const n = api.pedidos.length
  assert.equal(await tela.salvar(), false)
  assert.equal(api.pedidos.length, n)
}

// ---------------------------------------------------------------- componentes (lógica)
async function testarPasso() {
  const passo = Vue.reactive(copia(RECEITA.porcao.passos[0]))
  const props = Vue.reactive({ passo, indice: 0, total: 2, catalogo: MODOS, utensilios: UTENSILIOS, porCampo: {} })
  const c = rodarScript(d['AppUranyxMaquinaEditorPasso.vue'], ['opcoesModo', 'trocarModo', 'campos', 'degraus', 'regraUtensilio', 'definirTempo', 'hms', 'resumo', 'faixaTempo'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    defineEmits: () => () => {},
  })
  assert.deepEqual(
    c.opcoesModo.value.map((o) => o.valor),
    ['descricao', 'balanca', 'manual', 'cozinha_aberta', 'fermentar', 'vapor', 'temporizador', 'manter_quente', 'alta_temperatura'],
    'só os liberados',
  )
  assert.match(c.opcoesModo.value.find((o) => o.valor === 'alta_temperatura').label, /nunca testado/)
  assert.deepEqual(c.campos.value, ['tempo_s', 'temperatura', 'velocidade'])
  assert.equal(c.regraUtensilio.value, 'obrigatorio')
  assert.equal(c.resumo.value, 'sem tempo · sem aquecer · vel. 6')
  assert.match(c.faixaTempo.value, /de sem tempo a 12 h; 0 = sem tempo: a máquina conta para cima até pausar/)
  c.definirTempo('m', '2')
  c.definirTempo('s', '30')
  assert.equal(passo.tempo_s, 150)
  assert.deepEqual(c.hms.value, { h: 0, m: 2, s: 30 })
  c.trocarModo('cozinha_aberta')
  assert.deepEqual([passo.modo, passo.tempo_s, passo.temperatura, passo.velocidade, passo.utensilio_id], ['cozinha_aberta', 600, 100, 0, 0])
  assert.equal(passo.descricao, 'Picar.', 'a descrição fica')
  assert.equal(c.regraUtensilio.value, 'nenhum')
  assert.deepEqual(c.degraus.value, DEGRAUS.slice(1), 'cozinha aberta: 37 a 200, sem o 0')
  assert.match(c.faixaTempo.value, /^de 1 s a 3 h 30 min/)
  // Alta temperatura: 110 a 200 °C e velocidade 1 a 6 (o padrão do modo entra).
  c.trocarModo('alta_temperatura')
  assert.deepEqual([passo.tempo_s, passo.temperatura, passo.velocidade, passo.utensilio_id], [600, 160, 2, 0])
  assert.deepEqual(c.degraus.value, [110, 115, 120, 125, 130, 135, 140, 145, 150, 155, 160, 170, 180, 190, 200])
  assert.deepEqual(c.campos.value, ['tempo_s', 'temperatura', 'velocidade'])
  c.trocarModo('cozinha_aberta')
  // Valor fora dos degraus (não deveria): continua na lista para trocar.
  passo.temperatura = 102
  assert.ok(c.degraus.value.includes(102))
  // Modo fora do liberado (Turbo, vindo de uma duplicação): aparece como "não liberado".
  passo.modo = 'turbo'
  assert.match(c.opcoesModo.value.at(-1).label, /Turbo \(não liberado\)/)
}

async function testarIngredientes() {
  const receita = Vue.reactive(copia(RECEITA))
  const props = Vue.reactive({ receita, idioma: 'pt-BR', categorias: CATEGORIAS_ING, porCampo: {} })
  const c = rodarScript(d['AppUranyxMaquinaEditorIngredientes.vue'], ['maisIngrediente', 'escolher', 'novo', 'fracao', 'maisGrupo', 'tirarGrupo', 'tirarIngrediente', 'buscandoEm', 'cancelarBusca', 'unidades', 'total', 'caminho'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    window: { confirm: () => true },
  })
  assert.equal(c.caminho(0, 1, 'nome'), 'porcao.grupos.0.ingredientes.1.nome')
  c.maisIngrediente(0)
  const g = receita.porcao.grupos[0]
  assert.equal(g.ingredientes.length, 2)
  assert.ok(c.buscandoEm.value, 'o novo já abre a busca')
  // Cancelar a busca da linha vazia: a linha sai.
  c.cancelarBusca(0, 1)
  assert.equal(g.ingredientes.length, 1)
  c.maisIngrediente(0)
  const x = g.ingredientes[1]
  c.escolher(x, { id: 18, nome: 'Cebola', categoria_id: 8, categoria_nome: 'Vegetable', icone: 'uploads/heybez/veg.png', unidades: ['g', 'unidade', 'peça'] })
  assert.deepEqual([x.ingrediente_id, x.nome, x.categoria_id, x.unidade], [18, 'Cebola', 8, 'g'])
  assert.equal(c.buscandoEm.value, null)
  assert.deepEqual(c.unidades(x).slice(0, 3), ['g', 'unidade', 'peça'], 'as unidades do catálogo primeiro')
  c.novo(x, 'Cebola roxa')
  assert.deepEqual([x.ingrediente_id, x.nome], [null, 'Cebola roxa'], 'novo: sem número (a API do app dá ao salvar)')
  x.quantidade = '1'
  c.fracao(x, '½')
  assert.equal(x.quantidade, '1½')
  c.maisGrupo()
  assert.deepEqual(receita.porcao.grupos.map((gr) => gr.nome), ['Ingredientes', ''])
  receita.porcao.grupos.splice(0, 2)
  c.maisGrupo()
  assert.equal(receita.porcao.grupos[0].nome, 'Ingredientes', 'o primeiro grupo já vem com o nome')
  assert.equal(c.total.value, 0)
  // As entradas só levam os campos do contrato (icone/categoria_nome ficam fora do PUT).
  receita.porcao.grupos[0].ingredientes.push({ ingrediente_id: 18, nome: 'Cebola', quantidade: '1', unidade: 'g', categoria_id: 8, icone: 'x', categoria_nome: 'Vegetable' })
  assert.deepEqual(Object.keys(L.entradaDaReceita(receita).porcao.grupos[0].ingredientes[0]), ['ingrediente_id', 'nome', 'quantidade', 'unidade', 'categoria_id'])
}

async function testarBusca() {
  const api = apiFalsa({ 'maquina/ingredientes': (o) => (o.query.busca === 'cebo' ? [{ id: 18, nome: 'Cebola' }] : [{ id: 97, nome: 'Cenoura' }]) })
  const r = relogio()
  const emitidos = []
  const props = Vue.reactive({ idioma: 'pt-BR', inicial: '' })
  const c = rodarScript(d['AppUranyxMaquinaBuscaIngrediente.vue'], ['busca', 'resultados', 'novo', 'textoNovo'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useAppUranyx: () => ({ chamar: api.chamar }),
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
  })
  await ticks()
  assert.deepEqual(api.pedidos.map((p) => p.opts.query), [{ idioma: 'pt-BR', limite: 20 }], 'abre com os mais usados')
  c.busca.value = 'ceb'
  await ticks()
  c.busca.value = 'cebo'
  await ticks()
  assert.equal(r.fila.size, 1, 'espera parar de digitar')
  await r.rodar()
  assert.deepEqual(api.pedidos.at(-1).opts.query, { idioma: 'pt-BR', limite: 20, busca: 'cebo' })
  assert.deepEqual(c.resultados.value.map((x) => x.id), [18])
  c.busca.value = '  Cebola roxa '
  c.novo()
  assert.deepEqual(emitidos.at(-1), ['novo', 'Cebola roxa'])
}

async function testarNovaReceita() {
  const api = apiFalsa({
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    'maquina/receitas': (o) => {
      if (o.method === 'POST') return { ...copia(RECEITA), id: 20001, idioma: o.body.idioma }
      return [{ id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', origem: 'fornecedor', imagem: null }]
    },
  })
  const r = relogio()
  const emitidos = []
  const toasts = fakeToasts()
  const props = Vue.reactive({ open: false, idiomas: ['pt-BR', 'pt-PT', 'en-US', 'es-ES'], recuo: null, origem: null })
  const c = rodarScript(d['AppUranyxMaquinaNovaReceita.vue'], ['modo', 'idioma', 'nome', 'categoriaId', 'busca', 'resultados', 'escolher', 'escolhida', 'criar', 'erro', 'podeCriar'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useAppUranyx: () => ({ chamar: api.chamar }),
    useToasts: () => toasts,
    setTimeout: r.setTimeout,
    clearTimeout: r.clearTimeout,
  })
  props.open = true
  await ticks()
  assert.equal(c.modo.value, 'branco')
  assert.equal(c.idioma.value, 'pt-BR')
  assert.equal(c.categoriaId.value, 1, 'a primeira ativa')
  // Em branco: idioma, categoria e o nome, se tiver.
  c.nome.value = '  Teste Uranyx 01 (só água) '
  await c.criar()
  const post = api.pedidos.at(-1)
  assert.deepEqual([post.caminho, post.opts.method, post.opts.body], ['maquina/receitas', 'POST', { idioma: 'pt-BR', nome: 'Teste Uranyx 01 (só água)', categoria_id: 1 }])
  assert.deepEqual(emitidos.map(([ev]) => ev), ['criada', 'update:open'])
  assert.equal(emitidos[0][1].id, 20001)
  // Duplicar: busca em todos os idiomas (sem `idioma`) e manda a origem.
  emitidos.length = 0
  c.modo.value = 'duplicar'
  c.nome.value = ''
  assert.equal(c.podeCriar.value, false, 'sem a origem escolhida')
  c.busca.value = '3'
  await ticks()
  await r.rodar()
  assert.deepEqual(api.pedidos.at(-1).opts.query, { busca: '3' })
  c.escolher(c.resultados.value[0])
  await c.criar()
  assert.deepEqual(api.pedidos.at(-1).opts.body, { idioma: 'pt-BR', duplicar: { id: 3, idioma: 'pt-PT' } })
  // 409 (números esgotados): a frase como veio; nada é emitido.
  emitidos.length = 0
  api.respostas['maquina/receitas'] = () => { throw erro(409, { erro: 'conflito', mensagem: 'Acabaram os números de receita nossa (20000 a 32767). Apague receitas que não usa: os números delas não voltam.' }) }
  await c.criar()
  assert.match(c.erro.value, /^Acabaram os números de receita nossa \(20000 a 32767\)/)
  assert.deepEqual(emitidos, [])
  // Aberto pela gaveta ("Duplicar como receita nossa"): já duplicando a origem.
  props.open = false
  await ticks()
  props.origem = { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', origem: 'fornecedor' }
  props.open = true
  await ticks()
  assert.equal(c.modo.value, 'duplicar')
  assert.deepEqual(c.escolhida.value, { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', origem: 'fornecedor' })
}

async function testarMaquinasTeste() {
  const lista = {
    maquinas: [{ device_id: 'CCC4B262080D', nome: 'Cozinha de testes', criado_em: null, ultima_chamada: '2026-12-09T16:00:00Z', ultima_busca_receitas: '2026-12-09T15:00:00Z', chamadas_7d: 41, idiomas_7d: ['pt-PT'] }],
    vistas: [{ device_id: '304A260F68C5', ultima_chamada: '2026-12-09T16:00:00Z', chamadas: 120, idiomas: ['pt-PT', 'en-US'], de_teste: false }, { device_id: 'CCC4B262080D', ultima_chamada: null, chamadas: 1, idiomas: [], de_teste: true }],
    tocadas_em: '2026-12-09T16:30:00Z',
  }
  const api = apiFalsa({
    'maquina/maquinas-teste': () => copia(lista),
    'maquina/maquinas-teste/CCC4B26207B6': (o) => ({ device_id: 'CCC4B26207B6', nome: o.body.nome ?? '', criado_em: null, ultima_chamada: null, ultima_busca_receitas: null, chamadas_7d: 0, idiomas_7d: [] }),
    'maquina/maquinas-teste/304A260F68C5': (o) => ({ device_id: '304A260F68C5', nome: o.body.nome ?? '', criado_em: null, ultima_chamada: null, ultima_busca_receitas: null, chamadas_7d: 0, idiomas_7d: [] }),
    'maquina/maquinas-teste/CCC4B262080D': (o) => (o.method === 'DELETE' ? null : { ...lista.maquinas[0], nome: o.body.nome }),
    'maquina/forcar-atualizacao': () => ({ categorias: 14, quando: '2026-12-09T17:00:00-03:00' }),
  })
  const emitidos = []
  const toasts = fakeToasts()
  const c = rodarScript(d['AppUranyxMaquinasTeste.vue'], ['dados', 'novoMac', 'novoNome', 'erroNovo', 'incluir', 'tornarDeTeste', 'renomear', 'nomes', 'tirar', 'forcar', 'vistasForaDaLista', 'situacaoBusca'], {
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useAppUranyx: () => ({ chamar: api.chamar }),
    useToasts: () => toasts,
    window: { confirm: () => true },
  })
  await ticks()
  assert.equal(c.dados.value.maquinas.length, 1)
  assert.deepEqual(c.vistasForaDaLista.value.map((v) => v.device_id), ['304A260F68C5'])
  assert.equal(c.situacaoBusca(c.dados.value.maquinas[0]), 'antes', 'buscou antes da última mudança: âmbar')
  // MAC errado: a frase, sem chamar a API.
  const n = api.pedidos.length
  c.novoMac.value = 'CCC4B2'
  await c.incluir()
  assert.equal(c.erroNovo.value, 'Use o MAC da máquina: 12 caracteres de 0-9 e A-F, como AABBCCDDEEFF.')
  assert.equal(api.pedidos.length, n)
  // MAC com ":" e minúsculo: normalizado no caminho.
  c.novoMac.value = 'cc:c4:b2:62:07:b6'
  c.novoNome.value = 'Loja RJ'
  await c.incluir()
  const put = api.pedidos.find((p) => p.opts.method === 'PUT')
  assert.deepEqual([put.caminho, put.opts.body], ['maquina/maquinas-teste/CCC4B26207B6', { nome: 'Loja RJ' }])
  assert.equal(c.novoMac.value, '')
  assert.deepEqual(emitidos.at(-1), ['mudou', undefined])
  // Tornar de teste uma vista.
  await c.tornarDeTeste('304A260F68C5')
  assert.ok(api.pedidos.some((p) => p.caminho === 'maquina/maquinas-teste/304A260F68C5' && p.opts.method === 'PUT'))
  // Renomear: só se mudou.
  const m = c.dados.value.maquinas.find((x) => x.device_id === 'CCC4B262080D')
  const antes = api.pedidos.length
  await c.renomear(m)
  assert.equal(api.pedidos.length, antes, 'nome igual: nada sai')
  c.nomes['CCC4B262080D'] = 'Cozinha de testes 2'
  await c.renomear(m)
  assert.deepEqual(api.pedidos.at(-1).opts.body, { nome: 'Cozinha de testes 2' })
  // Tirar.
  await c.tirar(c.dados.value.maquinas.find((x) => x.device_id === 'CCC4B262080D'))
  assert.ok(api.pedidos.some((p) => p.caminho === 'maquina/maquinas-teste/CCC4B262080D' && p.opts.method === 'DELETE'))
  // Forçar atualização.
  await c.forcar()
  assert.deepEqual([api.pedidos.at(-1).caminho, api.pedidos.at(-1).opts.method], ['maquina/forcar-atualizacao', 'POST'])
  assert.match(toasts.log.at(-1).lines, /14 categorias/)
  // MAC inválido pela API do app: a frase do campo.
  api.respostas['maquina/maquinas-teste/CCC4B26207B6'] = () => { throw erro(422, { erro: 'validacao', mensagem: 'Confira.', campos: { device_id: 'Use o MAC da máquina: 12 caracteres de 0-9 e A-F, como AABBCCDDEEFF.' } }) }
  c.novoMac.value = 'CCC4B26207B6'
  await c.incluir()
  assert.equal(c.erroNovo.value, 'Use o MAC da máquina: 12 caracteres de 0-9 e A-F, como AABBCCDDEEFF.')
}

async function testarPrevia() {
  const api = apiFalsa({ 'maquina/receitas/20000/previa': () => ({ pedido: { language: 'pt-PT', device_code: 'JS6008', device_id: null, maquina_de_teste: false, rotas_locais: true, idioma_com_copia: true }, servida: null, motivo_ausente: 'rascunho: nenhuma máquina recebe', listas: [], item: null, detalhe: { code: 204 }, corpo_detalhe: null }) })
  const props = Vue.reactive({ open: false, id: 20000, nome: 'Salada', idiomas: ['pt-BR', 'en-US'], categorias: [] })
  const c = rodarScript(d['AppUranyxMaquinaPrevia.vue'], ['language', 'deviceCode', 'deviceId', 'comoTeste', 'simular', 'previa', 'macInvalido', 'carregar', 'foraDasListas'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    defineEmits: () => () => {},
    useAppUranyx: () => ({ chamar: api.chamar }),
  })
  assert.equal(api.pedidos.length, 0, 'fechada: nada')
  props.open = true
  await ticks()
  assert.deepEqual(api.pedidos.at(-1).opts.query, { language: 'pt-PT', device_code: 'JS6008', teste: 0 })
  assert.equal(c.previa.value.motivo_ausente, 'rascunho: nenhuma máquina recebe')
  c.comoTeste.value = true
  c.simular.value = 'en-US'
  c.deviceCode.value = '6008'
  await ticks()
  c.deviceId.value = 'cc:c4:b2:62:08:0d'
  await c.carregar()
  assert.deepEqual(api.pedidos.at(-1).opts.query, { language: 'pt-PT', device_code: '6008', teste: 1, device_id: 'CCC4B262080D', simular: 'en-US' })
  c.deviceId.value = 'xyz'
  assert.equal(c.macInvalido.value, true)
  const n = api.pedidos.length
  await c.carregar()
  assert.equal(api.pedidos.length, n, 'MAC inválido: não pede')
  assert.equal(c.foraDasListas.value, null, 'nenhuma versão servida: a faixa de "nenhuma versão" já explica')
  // Servida, mas a categoria está desativada: a API do app manda `listas: []` e
  // o motivo; a tela avisa embaixo da faixa verde.
  const servida = { idioma: 'pt-BR', language: 'pt-PT', situacao: 'publicada', motivo: 'preferência pt-PT → pt-BR', simulada: false }
  c.previa.value = { ...c.previa.value, servida, motivo_ausente: 'categoria desativada', listas: [] }
  assert.equal(c.foraDasListas.value, 'categoria desativada')
  c.previa.value = { ...c.previa.value, listas: [{ category_id: 1, posicao: 3, total: 20 }], motivo_ausente: null }
  assert.equal(c.foraDasListas.value, null, 'numa lista: nada de aviso')
  const tpl = d['AppUranyxMaquinaPrevia.vue'].template.content
  assert.match(tpl, /<p v-if="foraDasListas"[^>]*>\s*Mas ela não aparece em nenhuma lista da máquina: \{\{ foraDasListas \}\}\./)
  assert.ok(tpl.indexOf('v-if="previa.servida"') < tpl.indexOf('v-if="foraDasListas"'), 'o aviso vem logo depois da faixa verde')
}

async function testarFoto() {
  const enviados = []
  let falhar = null
  const emitidos = []
  const toasts = fakeToasts()
  const props = Vue.reactive({ caminho: null, rotulo: 'Foto principal', molduras: true, desabilitado: false, podeTirar: true, rotuloTirar: 'Tirar', aviso: null, valeAoSalvar: true })
  const c = rodarScript(d['AppUranyxMaquinaFotoMaquina.vue'], ['enviar', 'erro', 'enviada', 'enviadaPronta', 'quadros'], {
    defineProps: () => props,
    withDefaults: (p) => p,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useAppUranyx: () => ({
      subirFotoMaquina: async (f) => {
        enviados.push(f.name)
        if (falhar) throw falhar
        return { caminho: 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg', largura: 1200, altura: 800, tamanho: 214533, sha256: 'a'.repeat(64), ja_existia: false }
      },
    }),
    useToasts: () => toasts,
  })
  assert.deepEqual(c.quadros.value.map((q) => q.chave), ['tela', 'vertical', 'pequena'])
  await c.enviar({ name: 'IMG_1.HEIC', size: 100, type: 'image/heic' })
  assert.equal(c.erro.value, L.MSG_FOTO_MAQUINA_FORMATO)
  assert.deepEqual(enviados, [], 'HEIC não sai do navegador')
  await c.enviar({ name: 'bolo.jpg', size: 100, type: 'image/jpeg' })
  assert.deepEqual(emitidos.at(-1), ['update:caminho', 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg'])
  assert.equal(c.erro.value, null)
  assert.equal(c.enviadaPronta.value?.largura, 1200, 'no editor: pronta já ao enviar (vale ao salvar)')
  // Na gaveta (troca na hora): o "Trocar foto" (PUT foto) falhou e a receita
  // ficou com a foto de antes: nada de "Foto pronta" em verde ao lado do erro.
  props.valeAoSalvar = false
  props.caminho = 'uploads/heybez/antiga.jpg'
  await ticks()
  await c.enviar({ name: 'bolo.jpg', size: 100, type: 'image/jpeg' })
  assert.ok(c.enviada.value)
  assert.equal(c.enviadaPronta.value, null, 'a troca ainda não valeu')
  props.caminho = 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg'
  await ticks()
  assert.equal(c.enviadaPronta.value?.caminho, props.caminho, 'trocou: agora sim')
  props.valeAoSalvar = true
  props.caminho = null
  await ticks()
  falhar = erro(422, { erro: 'arquivo_invalido', mensagem: 'Confira o arquivo.', campos: { arquivo: 'Foto pequena demais: depois do recorte 3:2 ela tem 600×400; o mínimo é 960×640.' } })
  await c.enviar({ name: 'mini.jpg', size: 100, type: 'image/jpeg' })
  assert.match(c.erro.value, /^Foto pequena demais/)
  assert.equal(toasts.log.at(-1).kind, 'error')
}

async function testarComposable() {
  const pedidos = []
  let comprimiu = 0
  const C = loadLib('../composables/useAppUranyx.ts', {
    useApi: () => ({ api: async (url, opts) => { pedidos.push({ url, opts }); return { caminho: 'x' } } }),
    useState: (_k, init) => Vue.ref(init()),
  })
  // `comprimirFoto` vem da lib (import): no teste, conta as chamadas.
  const Lfalsa = { ...L, comprimirFoto: async (f) => { comprimiu++; return new File(['x'], f.name, { type: 'image/jpeg' }) } }
  ALIAS['~/lib/appUranyx'] = Lfalsa
  const C2 = loadLib('../composables/useAppUranyx.ts', {
    useApi: () => ({ api: async (url, opts) => { pedidos.push({ url, opts }); return { caminho: 'x' } } }),
    useState: (_k, init) => Vue.ref(init()),
  })
  ALIAS['~/lib/appUranyx'] = L
  const u = C2.useAppUranyx()
  const pequena = new File([new Uint8Array(2048)], 'bolo.jpg', { type: 'image/jpeg' })
  await u.subirFotoMaquina(pequena)
  const up = pedidos.at(-1)
  assert.equal(up.url, '/api/app-uranyx/maquina/fotos')
  assert.equal(up.opts.method, 'POST')
  assert.ok(up.opts.body instanceof FormData)
  assert.equal(up.opts.body.get('arquivo').name, 'bolo.jpg', 'multipart `arquivo`')
  assert.equal(up.opts.body.get('arquivo').size, 2048, 'abaixo de 15 MB vai como está')
  assert.equal(comprimiu, 0)
  const grande = { name: 'grande.jpg', size: 15 * 1024 * 1024 + 1, type: 'image/jpeg' }
  await u.subirFotoMaquina(grande)
  assert.equal(comprimiu, 1, 'acima de 15 MB: reduz antes')
  await u.trocarFotoMaquina(3, 'pt-PT', null, 4)
  assert.deepEqual([pedidos.at(-1).url, pedidos.at(-1).opts], ['/api/app-uranyx/maquina/receitas/3/foto', { method: 'PUT', query: { idioma: 'pt-PT' }, body: { foto: null, revisao: 4 } }])
  assert.ok(C.useAppUranyx().subirFotoMaquina)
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
    computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, reactive: Vue.reactive, nextTick: Vue.nextTick, toRaw: Vue.toRaw,
    onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount, useToasts: fakeToasts, ...globais,
  }
  const nomes = Object.keys(g)
  new Function('exports', 'require', ...nomes, transpile(content))(mod, requerer, ...nomes.map((n) => g[n]))
  const app = Vue.createSSRApp(mod.default, props)
  for (const [n, c] of Object.entries(componentes)) app.component(n, c)
  return renderToString(app)
}

async function testarSSR() {
  // Problemas: "Passo 1 › Temperatura" com o link; erros antes dos avisos.
  const lista = [
    { campo: 'nome', nivel: 'aviso', codigo: 'x', mensagem: 'Nome curto.' },
    { campo: 'porcao.passos.0.temperatura', nivel: 'erro', codigo: 'temperatura_fora', mensagem: 'Fora da faixa.' },
  ]
  const p = await renderizar(d['AppUranyxMaquinaProblemas.vue'], { lista })
  assert.match(p, /1 erro/)
  assert.match(p, /1 aviso/)
  assert.ok(p.indexOf('Passo 1 › Temperatura') < p.indexOf('>Nome<'), 'erro primeiro')
  const vazio = await renderizar(d['AppUranyxMaquinaProblemas.vue'], { lista: [] })
  assert.match(vazio, /Nenhum: a receita pode ir para teste e ser publicada\./)
  const compacto = await renderizar(d['AppUranyxMaquinaProblemas.vue'], { lista: lista.slice(1), compacto: true })
  assert.match(compacto, /text-red-600[^"]*">\s*Fora da faixa\./)
  assert.ok(!/Problemas/.test(compacto))

  // Situação: "Oculta" na do fornecedor, "Rascunho" na nossa.
  const s1 = await renderizar(d['AppUranyxMaquinaSituacao.vue'], { valor: 'teste', editavel: false })
  assert.match(s1, />\s*Oculta\s*</)
  assert.match(s1, /aria-checked="true"[^>]*>[\s\S]*?Em teste/)
  const s2 = await renderizar(d['AppUranyxMaquinaSituacao.vue'], { valor: 'rascunho', editavel: true })
  assert.match(s2, />\s*Rascunho\s*</)

  // Passo na tela: tempo h:min:s, os degraus, o utensílio obrigatório, a foto opcional.
  const passo = { ...copia(RECEITA.porcao.passos[0]), temperatura: 60 }
  const htmlPasso = await renderizar(d['AppUranyxMaquinaEditorPasso.vue'], { passo, indice: 2, total: 3, catalogo: MODOS, utensilios: UTENSILIOS, porCampo: { 'porcao.passos.2.velocidade': [{ campo: 'porcao.passos.2.velocidade', nivel: 'erro', codigo: 'x', mensagem: 'Com o batedor (11), velocidade até 8.' }] } }, {
    componentes: { AppUranyxMaquinaProblemas: d.ProblemasSSR, AppUranyxMaquinaFotoMaquina: caixaFalsa('foto') },
  })
  assert.match(htmlPasso, /Passo 3/)
  assert.match(htmlPasso, /id="campo-porcao-passos-2-temperatura"/)
  assert.match(htmlPasso, /0 – sem aquecer/)
  assert.match(htmlPasso, /<option value="60">60 °C<\/option>/)
  assert.match(htmlPasso, /sem tempo · 60 °C · vel\. 6/)
  assert.match(htmlPasso, /Utensílio</, 'obrigatório: sem "(opcional)"')
  assert.match(htmlPasso, /Velocidade \(0 a 18\)/)
  assert.match(htmlPasso, /Com o batedor \(11\), velocidade até 8\./)
  assert.match(htmlPasso, /foto do passo \(opcional\)/)

  // Nova receita: o aviso fixo do duplicar.
  const htmlNova = await renderizar(d['AppUranyxMaquinaNovaReceita.vue'], { open: true, idiomas: ['pt-BR'], origem: { id: 3, idioma: 'pt-PT', nome: 'Salada', origem: 'fornecedor' } }, {
    globais: { useAppUranyx: () => ({ chamar: async () => [] }) },
    componentes: { AppUranyxGaveta: caixaFalsa() },
  })
  assert.match(htmlNova, /Duplicar cria OUTRA receita: as duas aparecem na máquina\. Para substituir a do fornecedor, oculte a original\./)
  assert.match(htmlNova, /Duplicar <b>Salada<\/b>/)
}

// O Problemas de verdade dentro do passo (SSR).
d.ProblemasSSR = null

async function preparar() {
  const { content } = compileScript(d['AppUranyxMaquinaProblemas.vue'], { id: 'problemas', inlineTemplate: true })
  const mod = {}
  const g = { computed: Vue.computed, ref: Vue.ref }
  new Function('exports', 'require', ...Object.keys(g), transpile(content))(mod, requerer, ...Object.values(g))
  d.ProblemasSSR = mod.default
  ALIAS['~/composables/useAppUranyx'] = { useAppUranyx: () => ({ chamar: async () => [] }) }
}

preparar()
  .then(testarEditor)
  .then(testarEditorSoLeitura)
  .then(testarPasso)
  .then(testarIngredientes)
  .then(testarBusca)
  .then(testarNovaReceita)
  .then(testarMaquinasTeste)
  .then(testarPrevia)
  .then(testarFoto)
  .then(testarComposable)
  .then(testarSSR)
  .then(() => console.log('ok: app-uranyx-smart-cooking-editor-sfc'))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
