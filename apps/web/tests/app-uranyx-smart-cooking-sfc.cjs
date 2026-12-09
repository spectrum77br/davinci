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
//  · os helpers puros: resumo incompleto não quebra (os 4 idiomas sempre, o
//    recuo pt-BR → pt-PT), a miniatura pela rota maquina/arquivo/<caminho>
//    (sem ".."), o filtro (busca sem acento; categoria em TODAS as categorias
//    da receita, como o `categoria_id=` da API do app; situação como ela conta:
//    a que sumiu do fornecedor é oculta; "mudaram no fornecedor"), as
//    categorias pela cadeia de idiomas, a dificuldade no vocabulário da
//    receita, os parâmetros de cozimento para ler (chaves em português da API
//    do app e, por garantia, as do fornecedor), o selo ('parcial' não é
//    sucesso) e o resumo REAL da sincronização (por idioma, imagens, chamadas,
//    avisos; nada de JSON cru nem linha vazia), o rótulo dos campos das porções;
//  · o corpo do PUT: só o que mudou e, nas porções, só o CAMPO que mudou, na
//    posição dele (o PUT grava todo texto que recebe: o que ninguém tocou não
//    vai, e o \n do fim do texto editado fica); parâmetros, modo, utensílio e
//    tempos nunca vão; \r\n do fornecedor não conta como mudança; nome curto /
//    texto apagado / quantidade que não é número não saem;
//  · a página carrega resumo, categorias (do idioma e do recuo) e receitas do
//    idioma (pt-PT de início), filtra, troca de idioma (a lista do anterior sai
//    na hora, e não volta se o pedido falhar), sincroniza (POST 202 →
//    acompanha o histórico até terminar → aviso e recarrega; 'parcial' dá
//    aviso amarelo com os avisos), segue a sincronização que já estava rodando,
//    409 no sincronizar acompanha a que está rodando, o histórico não mostra
//    erro velho, e para de consultar ao sair da tela;
//  · a gaveta: carrega a receita do idioma (categorias com o recuo), salva só
//    o que mudou (PUT com ?idioma=), "Traduzir para pt-BR" (POST com de/para)
//    abre a cópia, 409 abre a que já existe, apaga só tradução (DELETE com
//    ?idioma=), não troca de versão enquanto salva e a resposta atrasada não
//    cai na outra versão, avisa "mudou no fornecedor" / "saiu do fornecedor",
//    e mostra modo/utensílio/parâmetros só para ler;
//  · as categorias (PUT só do que mudou, com o ?idioma= da LISTA: em pt-BR a
//    que vem do pt-PT ganha a cópia pt-BR), a troca de idioma que falha não
//    deixa a lista anterior editável, e o histórico.
//  · contrato 2 (receitas nossas) na lista e na gaveta: a receita nossa abre
//    no editor (a do fornecedor, na gaveta); "Duplicar como receita nossa" abre
//    o diálogo já com a origem; o salvo/a situação nova voltam para a linha; o
//    aviso pt-PT → pt-BR e a faixa das rotas desligadas; na gaveta com
//    `revisao`, o seletor de situação (PUT situacao com a revisão, 409 sem
//    perder o que se digitou) e a troca de foto (PUT foto; null = original) no
//    lugar da caixa "Publicada", que fica para a API do app de antes; o resumo
//    com "Em teste"/"Nossas" e o aviso de recipe/categories desligada.
//    O editor e os helpers novos têm o seu teste: app-uranyx-smart-cooking-editor-sfc.cjs.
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
  // "Nova receita" e o cartão das máquinas de teste só com a API do app do contrato 2.
  assert.match(tpl, /<Button v-if="contrato2"[^>]*@click="novaReceita">/)
  assert.match(tpl, /<AppUranyxMaquinasTeste v-if="contrato2"/)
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

// O resumo que a cópia do fornecedor grava (formato real, números da nº 2 da
// cópia de 09/12; só pt-PT e en-US aqui).
const RESUMO_SYNC_REAL = {
  avisos: [],
  idiomas: {
    'en-US': { novas: 0, sumiram: 0, receitas: 20, categorias: 14, utensilios: 8, atualizadas: 0, por_categoria: 20, lista_completa: true, categorias_novas: 0, categorias_sumiram: 0, fora_das_categorias: 0 },
    'pt-PT': { novas: 0, sumiram: 0, receitas: 179, categorias: 14, utensilios: 8, atualizadas: 0, por_categoria: 179, lista_completa: true, categorias_novas: 0, categorias_sumiram: 0, fora_das_categorias: 0 },
  },
  imagens: { baixadas: 0, falharam: 0, ja_tinha: 236, fora_da_lista: 0, referenciadas: 236 },
  chamadas: 55,
  retentativas: 0,
  idiomas_sem_receitas: [],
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
  assert.deepEqual(r0.idiomas_recuo, { 'pt-BR': ['pt-PT'] }, 'sem o recuo no resumo: o padrão do servidor IoT')
  assert.deepEqual(L.normalizarResumoMaquina({ idiomas_recuo: { 'pt-BR': ['pt-PT', 7], 'es-AR': ['es-ES'] } }).idiomas_recuo, { 'pt-BR': ['pt-PT'], 'es-AR': ['es-ES'] })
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
  // `categorias` = todas em que a máquina mostra a receita (a 3 está na 1 e na 3,
  // como na cópia real do fornecedor); a 14 sumiu do fornecedor (publicada, mas
  // fora da máquina); a 9 e a 12 foram editadas aqui e a 12 mudou lá depois.
  const LISTA = [
    { id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', categoria_id: 1, categorias: [1, 3], categoria_nome: 'Aperitivos e Saladas', publicada: true, editada: false, sumiu: false, mudou_no_fornecedor: false },
    { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', categoria_id: 5, categorias: [5], categoria_nome: 'Sobremesas e Doces', publicada: false, editada: true, sumiu: false, mudou_no_fornecedor: false },
    { id: 12, idioma: 'pt-PT', nome: 'Caldo verde', categoria_id: null, categorias: [], categoria_nome: null, publicada: true, editada: true, sumiu: false, mudou_no_fornecedor: true },
    { id: 14, idioma: 'pt-PT', nome: 'Arroz de pato', categoria_id: 11, categorias: [11], categoria_nome: 'Massas e Arroz', publicada: true, editada: false, sumiu: true, mudou_no_fornecedor: false },
    // API do app sem `categorias`: vale a principal.
    { id: 20, idioma: 'pt-PT', nome: 'Sopa de legumes', categoria_id: 3, categoria_nome: 'Vegetarianos', publicada: true, editada: false },
  ]
  const ids = (f) => L.filtrarReceitasMaquina(LISTA, f).map((r) => r.id)
  assert.deepEqual(ids({}), [3, 9, 12, 14, 20])
  assert.deepEqual(ids({ busca: 'MACA' }), [3], 'sem acento e sem caixa')
  assert.deepEqual(ids({ busca: 'pao de lo' }), [9])
  assert.deepEqual(ids({ busca: 'doces' }), [9], 'acha pela categoria')
  assert.deepEqual(ids({ busca: '12' }), [12], 'acha pelo número')
  assert.deepEqual(ids({ categoria: '1' }), [3])
  assert.deepEqual(ids({ categoria: '3' }), [3, 20], 'a categoria que não é a principal também conta')
  assert.deepEqual(ids({ situacao: 'ocultas' }), [9, 14], 'a que sumiu do fornecedor está fora da máquina')
  assert.deepEqual(ids({ situacao: 'publicadas' }), [3, 12, 20])
  assert.deepEqual(ids({ situacao: 'editadas' }), [9, 12])
  assert.deepEqual(ids({ situacao: 'editadas', busca: 'caldo' }), [12])
  assert.deepEqual(ids({ situacao: 'mudou_no_fornecedor' }), [12])
  assert.equal(L.semAcento('Maçã Pão'), 'maca pao')
  assert.equal(L.naMaquina({ publicada: true, sumiu: true }), false)
  assert.equal(L.naMaquina({ publicada: true }), true)
  assert.deepEqual(L.categoriasDaReceitaMaquina({ categoria_id: 4, categorias: [] }), [4])
  assert.deepEqual(L.categoriasDaReceitaMaquina({ categoria_id: null }), [])

  // Categorias pela cadeia de idiomas: em pt-BR, a que não tem nome pt-BR vem do pt-PT.
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-BR'), ['pt-BR', 'pt-PT'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-PT'), ['pt-PT'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('pt-BR', { 'pt-BR': ['pt-PT', 'en-US'] }), ['pt-BR', 'pt-PT', 'en-US'])
  assert.deepEqual(L.cadeiaIdiomaMaquina('es-ES', {}), ['es-ES'])
  const juntas = L.juntarCategoriasMaquina([
    [{ id: 1, idioma: 'pt-BR', nome: 'Entradas e Saladas', ordem: 1, ativa: true, editada: true }],
    [{ id: 1, idioma: 'pt-PT', nome: 'Aperitivos e Saladas', ordem: 1, ativa: true, editada: false }, { id: 3, idioma: 'pt-PT', nome: 'Vegetarianos', ordem: 3, ativa: false, editada: false }],
  ])
  assert.deepEqual(juntas.map((c) => [c.id, c.idioma, c.nome]), [[1, 'pt-BR', 'Entradas e Saladas'], [3, 'pt-PT', 'Vegetarianos']])
  // Todas as categorias da receita inativas: fora da máquina.
  assert.equal(L.emCategoriaInativaMaquina({ categoria_id: 3, categorias: [3] }, juntas), true)
  assert.equal(L.emCategoriaInativaMaquina({ categoria_id: 1, categorias: [1, 3] }, juntas), false, 'uma ativa basta')
  assert.equal(L.emCategoriaInativaMaquina({ categoria_id: 99, categorias: [99] }, juntas), false, 'categoria que a tela não conhece não conta')

  // Dificuldade no vocabulário da própria receita.
  assert.deepEqual(L.opcoesDificuldadeMaquina('easy').map((o) => o.valor), ['easy', 'medium', 'hard'])
  assert.deepEqual(L.opcoesDificuldadeMaquina(null).map((o) => o.valor), ['easy', 'medium', 'hard'])
  assert.deepEqual(L.opcoesDificuldadeMaquina('media').map((o) => [o.valor, o.label]), [['facil', 'Fácil'], ['media', 'Média'], ['dificil', 'Difícil']])
  assert.deepEqual(L.opcoesDificuldadeMaquina('extrema').map((o) => o.valor), ['easy', 'medium', 'hard', 'extrema'], 'valor desconhecido continua na lista')
  assert.equal(L.rotulo(L.DIFICULDADE_MAQUINA_LABEL, 'hard'), 'Difícil')

  // Parâmetros de cozimento, para ler. A API do app manda os `cooking_params` com
  // as chaves em português (maquina_painel._parametros); as do fornecedor
  // também valem.
  assert.deepEqual(L.parametrosTexto([{ horas: 0, velocidade: 0, minutos: 11, segundos: 0, temperatura: 100 }]), ['11 min · 100 °C'], 'como a API do app manda')
  assert.deepEqual(L.parametrosTexto([{ horas: 0, velocidade: 6, minutos: 0, segundos: 0, temperatura: 0 }]), ['velocidade 6'])
  assert.deepEqual(L.parametrosTexto([{ horas: 1, minutos: 5, segundos: 0, temperatura: 40, velocidade: 0 }]), ['1 h 05 min · 40 °C'])
  assert.deepEqual(L.parametrosTexto([{ horas: 0, minutos: 0, segundos: 30, temperatura: 0, velocidade: 2 }]), ['30 s · velocidade 2'])
  assert.deepEqual(L.parametrosTexto([{ horas: 0, minutos: 2, sentido: 1 }]), ['2 min · sentido 1'], 'campo desconhecido aparece cru')
  assert.deepEqual(L.parametrosTexto([{ horas: 0, minutos: 0, segundos: 0, temperatura: 0, velocidade: 0 }]), [])
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 11, seconds: 0, temperature: 100, speed: 0 }]), ['11 min · 100 °C'], 'chaves do fornecedor')
  assert.deepEqual(L.parametrosTexto([{ hours: 0, minutes: 40, seconds: 0, temperature: 95, speed: 4 }]), ['40 min · 95 °C · velocidade 4'])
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
  // 'parcial' (algum idioma ficou como estava, imagens que não vieram): nem sucesso nem falha.
  assert.equal(L.seloSincronizacao({ situacao: 'parcial', fim: '2026-12-09T12:04:00Z', erro: null }), 'parcial')
  assert.equal(L.rotulo(L.SITUACAO_SINCRONIZACAO_LABEL, 'parcial'), 'em parte')

  // Resumo da sincronização em linhas, no formato que a cópia grava
  // (maquina_espelho.Resumo.json; esta é a nº 2 da cópia real, com 2 idiomas).
  assert.deepEqual(L.linhasResumoSincronizacao(null), [])
  assert.deepEqual(L.linhasResumoSincronizacao('227 receitas copiadas'), ['227 receitas copiadas'])
  assert.deepEqual(L.linhasResumoSincronizacao(RESUMO_SYNC_REAL), [
    'pt-PT: 179 receitas · 14 categorias · 8 utensílios',
    'en-US: 20 receitas · 14 categorias · 8 utensílios',
    'Imagens: 236 · nenhuma nova',
    'Chamadas ao fornecedor: 55',
  ])
  const parcial = {
    ...RESUMO_SYNC_REAL,
    idiomas: { 'pt-PT': { ...RESUMO_SYNC_REAL.idiomas['pt-PT'], novas: 1, atualizadas: 3, sumiram: 1, lista_completa: true } },
    idiomas_sem_receitas: ['fr-FR'],
    imagens: { referenciadas: 240, baixadas: 4, ja_tinha: 234, falharam: 2, fora_da_lista: 0 },
    retentativas: 2,
    avisos: ['es-ES: ficou como estava (JSON cortado)', '2 imagem(ns) não vieram; a primeira: uploads/x.jpg: 404'],
  }
  const linhas = L.linhasResumoSincronizacao(parcial)
  assert.deepEqual(linhas, [
    'pt-PT: 179 receitas · 1 nova · 3 atualizadas · 1 sumiu · 14 categorias · 8 utensílios',
    'Sem receitas no fornecedor: fr-FR',
    'Imagens: 240 · 4 baixadas agora · 2 falharam',
    'Chamadas ao fornecedor: 55 (2 repetidas)',
    'Aviso: es-ES: ficou como estava (JSON cortado)',
    'Aviso: 2 imagem(ns) não vieram; a primeira: uploads/x.jpg: 404',
  ])
  assert.ok(!linhas.some((l) => /[{}]|: $/.test(l)), 'nada de JSON cru nem linha vazia')
  assert.deepEqual(L.avisosSincronizacao(parcial), parcial.avisos)
  assert.deepEqual(L.avisosSincronizacao(null), [])
  assert.match(L.linhasResumoSincronizacao({ idiomas: { 'pt-PT': { receitas: 10, lista_completa: false } } })[0], /lista completa não veio/)
  // Chave que a tela não conhece: "rótulo: valor"; vazio não sai.
  assert.deepEqual(
    L.linhasResumoSincronizacao({ receitas: 227, mantidas_editadas: 2, 'pt-PT': { receitas: 179, categorias: 9 }, vazio: null, lista: [], obj: {} }),
    ['receitas: 227', 'editadas mantidas: 2', 'Português (Portugal): receitas 179, categorias 9'],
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
// Receita no formato do painel (contrato, seção 5; modo já traduzido e os
// parâmetros com as chaves em português, como a API do app manda), com os
// textos do fornecedor como vêm (\r\n, espaço e \n no fim). FALSA.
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
        { nome: 'Cenoura', quantidade: '300', unidade: 'g ' },
        { nome: 'Maçã', quantidade: '200', unidade: 'g' },
      ],
    }],
    passos: [
      { numero: 1, modo: 'Descrição', modo_fornecedor: '描述', utensilio: '切菜配件', descricao: 'Montar o acessório.\n', parametros: [] },
      { numero: 2, modo: 'Cozinha aberta', modo_fornecedor: '开放式', utensilio: null, descricao: 'Cozinhar.', parametros: [{ horas: 0, velocidade: 0, minutos: 11, segundos: 0, temperatura: 100 }] },
      { numero: 3, modo: 'Descrição', modo_fornecedor: '描述', utensilio: null, descricao: 'Servir. \n', parametros: [] },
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

  // Um passo mudou: só ele vai, na posição dele (o PUT grava todo texto que
  // recebe e pula o `{}`); o \n e o espaço do fim dos outros passos e o 'g ' do
  // ingrediente ficam como o fornecedor mandou.
  const g = L.formReceitaMaquina(RECEITA)
  g.porcoes[0].passos[1].descricao = 'Cozinhar 11 min a 100 °C.'
  const { corpo, problemas } = L.corpoReceitaMaquina(RECEITA, g)
  assert.deepEqual(problemas, [])
  assert.deepEqual(corpo, { porcoes: [{ passos: [{}, { descricao: 'Cozinhar 11 min a 100 °C.' }] }] })
  assert.ok(!/parametros|modo|utensilio|numero|preparo|cozimento|temperatura|temperature/.test(JSON.stringify(corpo)), 'parâmetros de cozimento nunca vão')

  // O texto editado vai como está no campo: o \n do fim que ninguém apagou fica
  // (só o \r\n vira \n). Mexer na unidade de um ingrediente leva só ela.
  const e = L.formReceitaMaquina(RECEITA)
  e.porcoes[0].passos[2].descricao = 'Servir quente. \n'
  e.porcoes[0].grupos[0].ingredientes[1].unidade = 'kg'
  e.dica_do_chef = 'Para além disso\r\nFolhas de salsa picadas\r\n'
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, e).corpo, {
    dica_do_chef: 'Para além disso\nFolhas de salsa picadas\n',
    porcoes: [{
      grupos: [{ ingredientes: [{}, { unidade: 'kg' }] }],
      passos: [{}, {}, { descricao: 'Servir quente. \n' }],
    }],
  })
  // A quantidade da porção que veio número volta número.
  const q = L.formReceitaMaquina(RECEITA)
  q.porcoes[0].quantidade = '6'
  assert.deepEqual(L.corpoReceitaMaquina(RECEITA, q).corpo, { porcoes: [{ quantidade: 6 }] })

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
  { id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', categoria_id: 1, categorias: [1], categoria_nome: 'Aperitivos e Saladas', dificuldade: 'easy', imagem: 'uploads/20260815/e5c9.jpg', publicada: true, editada: false, origem: 'fornecedor', idiomas: ['pt-PT', 'pt-BR'], atualizado_em: null, sumiu: false, mudou_no_fornecedor: false, versao: 3 },
  { id: 9, idioma: 'pt-PT', nome: 'Pão de ló', categoria_id: 5, categorias: [5], categoria_nome: 'Sobremesas e Doces', dificuldade: 'medium', imagem: null, publicada: false, editada: true, origem: 'fornecedor', idiomas: ['pt-PT'], atualizado_em: null, sumiu: false, mudou_no_fornecedor: true, versao: 5 },
  // Sumiu do fornecedor: publicada, mas fora da máquina. Está na 1 e também na 5.
  { id: 14, idioma: 'pt-PT', nome: 'Arroz de pato', categoria_id: 1, categorias: [1, 5], categoria_nome: 'Aperitivos e Saladas', dificuldade: 'hard', imagem: null, publicada: true, editada: false, origem: 'fornecedor', idiomas: ['pt-PT'], atualizado_em: null, sumiu: true, mudou_no_fornecedor: false, versao: 2 },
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
    'carregar', 'sincronizar', 'acompanhando', 'sincronizacaoNaTela', 'erroSync', 'abrir', 'alvo', 'gavetaAberta', 'aoSalvar', 'aoAbrir', 'rotuloIdioma',
    'abrirHistorico', 'erroHistorico', 'historico', 'outrasCategorias',
    'emTeste', 'avisoPreferenciaPt', 'rotasDesligadas', 'contrato2', 'editar', 'novaReceita', 'novaAberta', 'origemNova', 'idiomasNova', 'duplicar', 'aoCriar']
  const rotas = []
  const tela = rodarScript(pagina, nomes, {
    useToasts: () => toasts,
    useAppUranyx: () => ({ indisponivel: Vue.ref(null), chamar: api.chamar }),
    useRouter: () => ({ push: (r) => { rotas.push(r) } }),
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
  assert.equal(tela.receitas.value.length, 3)
  assert.deepEqual(tela.contagem.value, { total: 3, ocultas: 2, editadas: 1, mudaram: 1 }, 'a que sumiu do fornecedor conta como oculta')
  assert.deepEqual(tela.outrasCategorias(LISTA_PT[2]), ['Sobremesas e Doces'])
  assert.equal(tela.rotuloIdioma('pt-PT'), 'pt-PT · Português (Portugal) (179)')
  assert.equal(tela.rotuloIdioma('pt-BR'), 'pt-BR · Português (Brasil) (0)')
  assert.equal(tela.acompanhando.value, false, 'a última sincronização já terminou')

  // Filtros.
  tela.busca.value = 'MACA'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [3])
  tela.busca.value = ''
  tela.situacao.value = 'ocultas'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [9, 14])
  tela.situacao.value = 'publicadas'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [3])
  tela.situacao.value = 'mudou_no_fornecedor'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [9])
  tela.situacao.value = ''
  tela.categoria.value = '5'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [9, 14], 'a 14 também está na 5')

  // Troca de idioma: relê categorias (do pt-BR e do pt-PT, o recuo) e receitas.
  // Em pt-BR a categoria 5 ainda não tem nome pt-BR: vem do pt-PT e o filtro fica.
  api.pedidos.length = 0
  tela.idioma.value = 'pt-BR'
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query]), [
    ['maquina/categorias', { idioma: 'pt-BR' }],
    ['maquina/categorias', { idioma: 'pt-PT' }],
    ['maquina/receitas', { idioma: 'pt-BR' }],
  ])
  assert.deepEqual(tela.categorias.value.map((c) => [c.id, c.idioma, c.nome]), [[1, 'pt-BR', 'Entradas e Saladas'], [5, 'pt-PT', 'Sobremesas e Doces']])
  assert.equal(tela.categoria.value, '5')
  assert.deepEqual(tela.receitas.value, [])

  // Idioma sem a categoria: ela sai do filtro.
  tela.idioma.value = 'es-ES'
  await tick()
  await tick()
  assert.equal(tela.categoria.value, '', 'categoria 5 não existe em es-ES')

  // Troca para um idioma que falha: a lista do anterior sai já (carregando) e
  // não volta com o erro (o seletor diz en-US; nada do pt-PT na tela).
  tela.idioma.value = 'pt-PT'
  await tick()
  await tick()
  assert.equal(tela.receitas.value.length, 3)
  const receitasOk = api.respostas['maquina/receitas']
  let falhar
  api.respostas['maquina/receitas'] = (o) => (o.query.idioma === 'en-US'
    ? new Promise((_, rejeita) => { falhar = () => rejeita(Object.assign(new Error('x'), { status: 500, data: { erro: 'interno', mensagem: 'Erro interno.' } })) })
    : receitasOk(o))
  tela.idioma.value = 'en-US'
  await tick()
  assert.deepEqual([tela.receitas.value, tela.categorias.value, tela.filtradas.value], [[], [], []], 'carregando: o pt-PT já saiu')
  falhar()
  await tick()
  await tick()
  assert.ok(tela.erro.value)
  assert.deepEqual([tela.receitas.value, tela.categorias.value], [[], []], 'falhou: nada do pt-PT')
  api.respostas['maquina/receitas'] = receitasOk
  tela.idioma.value = 'pt-PT'
  await tick()
  await tick()
  assert.equal(tela.erro.value, null)
  assert.equal(tela.receitas.value.length, 3)

  // Gaveta: abre na versão da linha ou na de outro idioma.
  tela.abrir(LISTA_PT[0])
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-PT' })
  assert.equal(tela.gavetaAberta.value, true)
  tela.abrir(LISTA_PT[0], 'pt-BR')
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-BR' })
  tela.aoAbrir({ id: 3, idioma: 'pt-PT' })
  assert.deepEqual(tela.alvo.value, { id: 3, idioma: 'pt-PT' })
  // O salvo volta para a lista (a categoria nova pelo nome da lista de categorias).
  tela.aoSalvar({ ...LISTA_PT[1], nome: 'Pão de ló de Ovar', categoria_id: 1, categorias: [1], categoria_nome: undefined, publicada: true, editada: true, versao: 6 })
  const salva = tela.receitas.value.find((x) => x.id === 9)
  assert.deepEqual([salva.nome, salva.categoria_nome, salva.categorias, salva.publicada, salva.versao], ['Pão de ló de Ovar', 'Aperitivos e Saladas', [1], true, 6])
  // Contrato 2: a situação mudada na gaveta (em teste), a revisão e a foto nossa voltam para a linha.
  tela.aoSalvar({ ...LISTA_PT[0], publicada: false, situacao: 'teste', em_teste: true, revisao: 5, foto_trocada: true })
  const emTeste = tela.receitas.value.find((x) => x.id === 3)
  assert.deepEqual([emTeste.situacao, emTeste.revisao, emTeste.foto_trocada, emTeste.publicada], ['teste', 5, true, false])
  assert.equal(tela.emTeste.value, 1)
  tela.situacao.value = 'em_teste'
  assert.deepEqual(tela.filtradas.value.map((x) => x.id), [3])
  tela.situacao.value = 'ocultas'
  assert.ok(tela.filtradas.value.some((x) => x.id === 3), 'em teste conta como oculta, como a API do app')
  tela.situacao.value = ''

  // A receita nossa abre no editor (não na gaveta), na versão da linha ou na de outro idioma.
  tela.gavetaAberta.value = false
  const nossa = { ...LISTA_PT[0], id: 20000, idioma: 'pt-BR', origem: 'local', editavel: true, idiomas: ['pt-BR', 'en-US'] }
  tela.abrir(nossa)
  tela.abrir(nossa, 'en-US')
  assert.deepEqual(rotas, [
    { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'pt-BR' } },
    { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'en-US' } },
  ])
  assert.equal(tela.gavetaAberta.value, false)
  // API do app de antes (sem `editavel`): pela origem.
  tela.abrir({ id: 20001, idioma: 'pt-BR', origem: 'local' })
  assert.deepEqual(rotas.at(-1), { path: '/app-uranyx/maquina-receita/20001', query: { idioma: 'pt-BR' } })
  // A gaveta pede o editor ("Abrir no editor" numa nossa).
  tela.gavetaAberta.value = true
  tela.editar({ id: 20000, idioma: 'pt-BR' })
  assert.equal(tela.gavetaAberta.value, false)
  assert.deepEqual(rotas.at(-1), { path: '/app-uranyx/maquina-receita/20000', query: { idioma: 'pt-BR' } })

  // "Nova receita" (em branco) só com a API do app do contrato 2: com a de antes
  // (sem POST maquina/receitas) não abre. "Duplicar como receita nossa" (da
  // gaveta: já com a origem) só aparece na gaveta com `revisao`.
  assert.equal(tela.contrato2.value, false)
  tela.novaReceita()
  assert.equal(tela.novaAberta.value, false, 'API do app de antes: nada de receita nova')
  const resumoAntes = tela.resumo.value
  tela.resumo.value = L.normalizarResumoMaquina({ ...RESUMO, idiomas_receita_local: ['pt-BR', 'pt-PT', 'en-US', 'es-ES'] })
  tela.novaReceita()
  assert.deepEqual([tela.novaAberta.value, tela.origemNova.value], [true, null])
  tela.resumo.value = resumoAntes
  tela.novaAberta.value = false
  tela.gavetaAberta.value = true
  tela.duplicar({ ...LISTA_PT[0], nome: 'Salada de cenouras com maçã' })
  assert.equal(tela.gavetaAberta.value, false)
  assert.equal(tela.novaAberta.value, true)
  assert.deepEqual(tela.origemNova.value, { id: 3, idioma: 'pt-PT', nome: 'Salada de cenouras com maçã', origem: 'fornecedor' })
  assert.deepEqual(tela.idiomasNova.value, ['pt-BR', 'pt-PT', 'en-US', 'es-ES'], 'API do app de antes: os 4 idiomas')
  tela.aoCriar({ id: 20002, idioma: 'pt-BR' })
  assert.deepEqual(rotas.at(-1), { path: '/app-uranyx/maquina-receita/20002', query: { idioma: 'pt-BR' } })

  // Sem os campos do contrato 2 no resumo: nada de aviso pt-PT nem da faixa das rotas.
  assert.equal(tela.avisoPreferenciaPt.value, null)
  assert.equal(tela.rotasDesligadas.value, false)
  assert.equal(tela.contrato2.value, false)
  tela.resumo.value = L.normalizarResumoMaquina({
    ...RESUMO,
    idiomas: [...RESUMO.idiomas, { idioma: 'pt-BR', receitas: 4, publicadas: 2, editadas: 0, em_teste: 1, locais: 3 }],
    idiomas_preferencia: { 'pt-PT': ['pt-BR'] },
    idiomas_receita_local: ['pt-BR', 'pt-PT', 'en-US', 'es-ES'],
    rotas_receitas_locais: false,
  })
  assert.equal(tela.avisoPreferenciaPt.value, '3 receitas em pt-BR chegam às máquinas em português (preferência pt-PT → pt-BR).')
  assert.equal(tela.rotasDesligadas.value, true)
  assert.equal(tela.contrato2.value, true)
  tela.resumo.value = { ...tela.resumo.value, rotas_receitas_locais: true, idiomas_preferencia: {} }
  assert.equal(tela.avisoPreferenciaPt.value, null, 'sem a preferência pt-PT → pt-BR: sem aviso')
  assert.equal(tela.rotasDesligadas.value, false)
  tela.situacao.value = 'nossas'
  assert.deepEqual(tela.filtradas.value, [], 'nenhuma nossa no pt-PT')
  tela.situacao.value = ''

  // Histórico que não abriu: o erro fica até a próxima abertura.
  const sincronizacoesOk = api.respostas['maquina/sincronizacoes']
  api.respostas['maquina/sincronizacoes'] = () => { throw Object.assign(new Error('x'), { status: 500, data: { erro: 'interno', mensagem: 'Falhou.' } }) }
  await tela.abrirHistorico()
  assert.ok(tela.erroHistorico.value)
  api.respostas['maquina/sincronizacoes'] = sincronizacoesOk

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
  // O histórico aberto agora mostra a lista viva, sem o erro da abertura que falhou.
  await tela.abrirHistorico()
  assert.equal(tela.erroHistorico.value, null)
  assert.equal(api.pedidos.length, n, 'acompanhando: o histórico é o da consulta')

  sincronizacoes[0] = { ...sincronizacoes[0], situacao: 'rodando' }
  await r.rodar()
  assert.equal(tela.acompanhando.value, true)
  assert.equal(r.fila.size, 1)

  sincronizacoes[0] = { ...sincronizacoes[0], situacao: 'ok', fim: '2026-12-09T12:04:00Z', resumo: copia(RESUMO_SYNC_REAL) }
  RESUMO.ultima_sincronizacao = copia(sincronizacoes[0])
  api.pedidos.length = 0
  await r.rodar()
  assert.equal(tela.acompanhando.value, false)
  assert.equal(r.fila.size, 0, 'parou de consultar')
  assert.equal(toasts.log.at(-1).kind, 'success')
  assert.deepEqual(toasts.log.at(-1).lines, L.linhasResumoSincronizacao(RESUMO_SYNC_REAL))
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

  // Terminou em parte (um idioma ficou como estava): aviso amarelo com os avisos, não "concluída".
  api.respostas['maquina/sincronizar'] = () => ({ id: 44 })
  sincronizacoes.unshift({ id: 44, inicio: '2026-12-09T13:30:00Z', fim: '2026-12-09T13:34:00Z', situacao: 'parcial', resumo: { ...copia(RESUMO_SYNC_REAL), avisos: ['es-ES: ficou como estava (JSON cortado)'] }, erro: null })
  await tela.sincronizar()
  await tick()
  await tick()
  assert.equal(toasts.log.at(-1).kind, 'warning')
  assert.equal(toasts.log.at(-1).title, 'Sincronização terminou em parte')
  assert.deepEqual(toasts.log.at(-1).lines, ['es-ES: ficou como estava (JSON cortado)'])
  assert.ok(!toasts.log.some((t) => t.kind === 'success' && t.title.includes('concluída') && JSON.stringify(t.lines).includes('ficou como estava')))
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
    useRouter: () => ({ push: () => {} }),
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
  const g = rodarScript(dg, ['receita', 'form', 'salvar', 'traduzir', 'apagar', 'erros', 'podeTraduzir', 'doFornecedor', 'opcoesCategoria', 'dificuldades', 'mudou', 'ocupado', 'trocarIdioma'], {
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
  // As categorias vêm do pt-BR e, as que não têm nome pt-BR, do pt-PT (recuo):
  // dá para trocar a categoria da tradução.
  api.pedidos.length = 0
  props.alvo = { id: 3, idioma: 'pt-BR' }
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => [p.caminho, p.opts.query]), [
    ['maquina/receitas/3', { idioma: 'pt-BR' }],
    ['maquina/categorias', { idioma: 'pt-BR' }],
    ['maquina/categorias', { idioma: 'pt-PT' }],
  ])
  assert.equal(g.receita.value.idioma, 'pt-BR')
  assert.equal(g.podeTraduzir.value, false)
  assert.equal(g.doFornecedor.value, false)
  assert.deepEqual(g.opcoesCategoria.value.map((x) => [x.valor, x.label]), [['1', 'Entradas e Saladas'], ['5', 'Sobremesas e Doces']])
  emitidos.length = 0
  await g.apagar()
  assert.match(confirmacoes.at(-1), /Apagar a tradução pt-BR de "Salada de cenoura com aipo"\? Não dá para desfazer\. A máquina volta a mostrar a versão pt-PT\./)
  const del = api.pedidos.at(-1)
  assert.deepEqual([del.caminho, del.opts.method, del.opts.query], ['maquina/receitas/3', 'DELETE', { idioma: 'pt-BR' }])
  assert.deepEqual(emitidos, [['apagada', { id: 3, idioma: 'pt-BR' }], ['update:open', false]])

  // Salvando: as outras versões não abrem. E a resposta que chega depois de a
  // gaveta trocar de versão (a tela mudou o alvo) não cai na versão nova: nem o
  // erro nem o "fechar".
  props.alvo = { id: 3, idioma: 'pt-PT' }
  await tick()
  await tick()
  g.receita.value = { ...g.receita.value, idiomas: ['pt-PT', 'pt-BR'] }
  let responder
  api.respostas['maquina/receitas/3'] = (o) => (o.method === 'PUT'
    ? new Promise((ok, falha) => { responder = { ok, falha } })
    : copia(versoes[o.query.idioma]))
  g.form.nome = 'Salada S'
  const salvando = g.salvar()
  await tick()
  assert.equal(g.ocupado.value, true)
  emitidos.length = 0
  g.trocarIdioma('pt-BR')
  assert.deepEqual(emitidos, [], 'salvando: não abre a outra versão')
  props.alvo = { id: 3, idioma: 'pt-BR' }
  await tick()
  await tick()
  assert.equal(g.receita.value.idioma, 'pt-BR')
  responder.falha(Object.assign(new Error('422'), { status: 422, data: { erro: 'validacao', mensagem: 'Confira os dados.', campos: { nome: 'Muito curto' } } }))
  await salvando
  assert.deepEqual(g.erros.value, [], 'o erro do pt-PT não aparece no pt-BR')
  assert.equal(toasts.log.at(-1).kind, 'error')
  assert.match(toasts.log.at(-1).title, /\(pt-PT\)/)
  assert.ok(!emitidos.some(([ev]) => ev === 'update:open'))
  // E o PUT que dá certo depois da troca: avisa a lista, mas não fecha a gaveta da outra versão.
  props.alvo = { id: 3, idioma: 'pt-PT' }
  await tick()
  await tick()
  g.form.nome = 'Salada de cenouras'
  const salvando2 = g.salvar()
  await tick()
  props.alvo = { id: 3, idioma: 'pt-BR' }
  await tick()
  await tick()
  emitidos.length = 0
  responder.ok({ ...versoes['pt-PT'], nome: 'Salada de cenouras', editada: true })
  await salvando2
  assert.deepEqual(emitidos.map(([ev]) => ev), ['salva'])
  assert.equal(emitidos[0][1].idioma, 'pt-PT')
  assert.equal(g.ocupado.value, false)
  api.respostas['maquina/receitas/3'] = (o) => (o.method === 'DELETE' ? null : copia(versoes[o.query.idioma]))

  // Na tela (SSR): modo, utensílio e parâmetros para ler; o botão de traduzir no pt-PT.
  const componentes = {
    AppUranyxGaveta: caixaFalsa(),
    Button: caixaFalsa('button'),
    AppUranyxMaquinaSituacao: caixaFalsa('situacao'),
    AppUranyxMaquinaFotoMaquina: caixaFalsa('foto'),
  }
  ALIAS['~/composables/useAppUranyx'] = { useAppUranyx: () => ({ chamar: api.chamar }) }
  const htmlPt = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-PT' } }, componentes)
  assert.match(htmlPt, /Traduzir para pt-BR/)
  assert.match(htmlPt, /title="开放式">Cozinha aberta</, 'o modo como a API do app traduziu; o original no title')
  assert.match(htmlPt, /Acessório de corte/)
  assert.match(htmlPt, /11 min · 100 °C/, 'parâmetros com as chaves em português da API do app')
  assert.match(htmlPt, /Ao salvar a primeira edição, a máquina passa a receber a cópia daqui/)
  assert.ok(!/mudou no fornecedor<|saiu do fornecedor/.test(htmlPt))
  assert.match(htmlPt, /preparo 5 min · cozimento 5 min/)
  assert.match(htmlPt, /A do fornecedor não se apaga/)
  assert.ok(!/Apagar tradução/.test(htmlPt))
  const htmlBr = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-BR' } }, componentes)
  assert.ok(!/Traduzir para pt-BR/.test(htmlBr))
  assert.match(htmlBr, /Apagar tradução/)

  // Editada aqui e mudou no fornecedor depois: o aviso (a máquina segue com os
  // parâmetros de antes) e os textos de lá. Sumiu do fornecedor: fora da máquina.
  versoes['pt-PT'] = {
    ...copia(RECEITA),
    editada: true,
    mudou_no_fornecedor: true,
    sumiu: true,
    fornecedor: { nome: 'Salada de cenoura e aipo', descricao: 'Esta salada de legumes crus combina muito bem.\t\r\n', dica_do_chef: 'Sirva fria.' },
  }
  const htmlMudou = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-PT' } }, componentes)
  assert.match(htmlMudou, /pill-danger">mudou no fornecedor</)
  assert.match(htmlMudou, /O fornecedor mudou esta receita depois da edição feita aqui/)
  assert.match(htmlMudou, /parâmetros de cozimento \(tempos, temperaturas, velocidades\) de quando ela foi editada/)
  assert.match(htmlMudou, /Os textos do fornecedor agora/)
  assert.match(htmlMudou, /Salada de cenoura e aipo/)
  assert.match(htmlMudou, /Sirva fria\./)
  assert.ok(!/<dt[^>]*>Descrição</.test(htmlMudou), 'texto igual ao daqui não se repete')
  assert.match(htmlMudou, /Esta versão é uma cópia feita na primeira edição/)
  assert.match(htmlMudou, /saiu do fornecedor: não aparece na máquina/)
  assert.match(htmlMudou, /O fornecedor tirou esta receita: a máquina não a recebe/)
  assert.ok(!/· aparece na máquina/.test(htmlMudou))
}

// ---------------------------------------------------------------- gaveta, contrato 2
// API do app com `revisao`: a situação pelo seletor (PUT situacao com a
// revisão; a resposta vem no formato da receita nossa e só a situação e a
// revisão entram, o que se digitou fica); 409 = outra pessoa mexeu; a foto
// nossa (PUT foto, null = a original); "Duplicar"; e a receita nossa leva ao editor.
async function testarGavetaContrato2() {
  const dg = d['AppUranyxMaquinaReceitaGaveta.vue']
  const linha = { ...copia(RECEITA), situacao: 'publicada', editavel: false, revisao: 4, em_teste: false, foto_trocada: false, foto_original: null }
  const api = apiFalsa({
    'maquina/receitas/3': () => copia(linha),
    'maquina/categorias': (o) => copia(CATEGORIAS[o.query.idioma] ?? []),
    // A resposta do PUT situacao é a ReceitaLocal (seção 6.12): `foto`, `porcao`, sem `imagem`.
    'maquina/receitas/3/situacao': (o) => ({ id: 3, idioma: 'pt-PT', situacao: o.body.situacao, revisao: o.body.revisao + 1, versao: 4, foto: 'uploads/20260815/e5c9.jpg', porcao: {}, problemas: [{ campo: 'situacao', nivel: 'aviso', codigo: 'sem_maquina_teste', mensagem: 'nenhuma máquina de teste cadastrada: ninguém recebe' }] }),
  })
  const fotos = []
  const props = Vue.reactive({ open: true, alvo: { id: 3, idioma: 'pt-PT' } })
  const emitidos = []
  const toasts = fakeToasts()
  let confirmar = true
  const g = rodarScript(dg, ['receita', 'form', 'mudou', 'situacao', 'comRevisao', 'nossa', 'mudarSituacao', 'trocarFoto', 'erros', 'ocupado', 'salvar'], {
    defineProps: () => props,
    defineEmits: () => (ev, v) => emitidos.push([ev, v]),
    useToasts: () => toasts,
    useAppUranyx: () => ({
      chamar: api.chamar,
      trocarFotoMaquina: async (id, idioma, foto, revisao) => {
        fotos.push([id, idioma, foto, revisao])
        return { ...copia(linha), imagem: foto ?? linha.imagem, foto_trocada: !!foto, foto_original: foto ? linha.imagem : null, revisao: revisao + 1 }
      },
    }),
    window: { confirm: () => confirmar },
  })
  await tick()
  await tick()
  assert.equal(g.comRevisao.value, true)
  assert.equal(g.situacao.value, 'publicada')
  assert.equal(g.nossa.value, false)

  // Digita o nome e põe em teste: o PUT situacao leva a revisão; o nome digitado fica.
  g.form.nome = 'Salada nova'
  await g.mudarSituacao('teste')
  const put = api.pedidos.at(-1)
  assert.deepEqual([put.caminho, put.opts.method, put.opts.query, put.opts.body], ['maquina/receitas/3/situacao', 'PUT', { idioma: 'pt-PT' }, { situacao: 'teste', revisao: 4 }])
  assert.deepEqual([g.receita.value.situacao, g.receita.value.revisao, g.receita.value.publicada, g.receita.value.em_teste], ['teste', 5, false, true])
  assert.equal(g.receita.value.imagem, 'uploads/20260815/e5c9.jpg', 'a resposta sem `imagem` não apaga a foto')
  assert.equal(g.form.nome, 'Salada nova', 'o que se digitou fica')
  assert.equal(g.form.publicada, false)
  const salva = emitidos.find(([ev]) => ev === 'salva')[1]
  assert.deepEqual([salva.situacao, salva.revisao], ['teste', 5])
  assert.equal(toasts.log.at(-1).kind, 'success')
  assert.deepEqual(toasts.log.at(-1).lines, ['nenhuma máquina de teste cadastrada: ninguém recebe'])
  // O PUT dos textos não leva mais `publicada` (a situação já está gravada).
  api.respostas['maquina/receitas/3'] = (o) => (o.method === 'PUT' ? { ...copia(linha), ...o.body, revisao: 6 } : copia(linha))
  await g.salvar()
  const putTextos = api.pedidos.at(-1)
  assert.deepEqual(Object.keys(putTextos.opts.body), ['nome'])

  // 409 (outra pessoa mexeu): a frase de recarregar, nada muda.
  api.respostas['maquina/receitas/3/situacao'] = () => { throw Object.assign(new Error('409'), { status: 409, data: { erro: 'conflito', mensagem: 'Revisão desatualizada.' } }) }
  const antes = g.receita.value.situacao
  await g.mudarSituacao('rascunho')
  assert.equal(g.receita.value.situacao, antes)
  assert.match(g.erros.value[0], /Outra pessoa mudou esta receita/)
  assert.equal(toasts.log.at(-1).kind, 'error')

  // Foto nossa: a foto já enviada entra pelo PUT foto com a revisão; null volta à original.
  emitidos.length = 0
  const rev = g.receita.value.revisao
  await g.trocarFoto('uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg')
  assert.deepEqual(fotos.at(-1), [3, 'pt-PT', 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg', rev])
  assert.deepEqual([g.receita.value.foto_trocada, g.receita.value.imagem, g.receita.value.foto_original], [true, 'uploads/local/20261209/3f9c0b1e2d3c4b5a69788796a5b4c3d2.jpg', 'uploads/20260815/e5c9.jpg'])
  assert.equal(emitidos.find(([ev]) => ev === 'salva')[1].foto_trocada, true)
  confirmar = false
  await g.trocarFoto(null)
  assert.equal(fotos.length, 1, 'quem desistiu não volta à original')
  confirmar = true
  await g.trocarFoto(null)
  assert.deepEqual(fotos.at(-1).slice(2), [null, rev + 1])
  assert.deepEqual([g.receita.value.foto_trocada, g.receita.value.foto_original], [false, null])

  // Na tela (SSR): o seletor no lugar da caixa "Publicada", "Duplicar" e a foto.
  const componentes = {
    AppUranyxGaveta: caixaFalsa(),
    Button: caixaFalsa('button'),
    AppUranyxMaquinaSituacao: caixaFalsa('situacao'),
    AppUranyxMaquinaFotoMaquina: caixaFalsa('foto'),
  }
  ALIAS['~/composables/useAppUranyx'] = { useAppUranyx: () => ({ chamar: api.chamar }) }
  api.respostas['maquina/receitas/3'] = () => ({ ...copia(linha), situacao: 'teste', publicada: false, em_teste: true, foto_trocada: true, foto_original: 'uploads/20260815/orig.jpg' })
  const html = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-PT' } }, componentes)
  assert.match(html, /<situacao/)
  assert.ok(!/Publicada \(aparece na máquina\)/.test(html), 'sem a caixa "Publicada"')
  assert.match(html, /Duplicar como receita nossa/)
  assert.match(html, /<foto/)
  assert.match(html, /pill-warning" title="Só as máquinas de teste recebem">em teste</)
  assert.match(html, />foto nossa</)
  assert.match(html, /maquina\/arquivo\/uploads\/20260815\/orig\.jpg/, 'a original pequena ao lado')
  assert.match(html, /ponha em &quot;Oculta&quot; para tirar da máquina/)
  assert.match(html, /em teste: só as máquinas de teste/)
  // API do app de antes (sem revisao): a caixa "Publicada" de sempre, sem seletor nem troca de foto.
  api.respostas['maquina/receitas/3'] = () => copia(RECEITA)
  const antigo = await renderizarCarregado(dg, { open: true, alvo: { id: 3, idioma: 'pt-PT' } }, componentes)
  assert.match(antigo, /Publicada \(aparece na máquina\)/)
  assert.ok(!/<situacao|<foto/.test(antigo))
  // Receita nossa aberta na gaveta: o aviso leva ao editor; nada de "Duplicar".
  api.respostas['maquina/receitas/20000'] = () => ({ ...copia(linha), id: 20000, idioma: 'pt-BR', origem: 'local', editavel: true, situacao: 'rascunho', publicada: false })
  const nossa = await renderizarCarregado(dg, { open: true, alvo: { id: 20000, idioma: 'pt-BR' } }, componentes)
  assert.match(nossa, /Abrir no editor/)
  assert.ok(!/Duplicar como receita nossa/.test(nossa))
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

  // Terminou em parte: amarelo "em parte", não "deu certo"; o resumo real em
  // linhas legíveis, com os avisos.
  const parcial = await renderizar(dr, {
    resumo: base,
    sincronizacao: { id: 44, inicio: '2026-12-09T12:00:00Z', fim: '2026-12-09T12:04:00Z', situacao: 'parcial', erro: null, resumo: { ...RESUMO_SYNC_REAL, avisos: ['es-ES: ficou como estava (JSON cortado)'] } },
  })
  assert.match(parcial, /class="pill-warning" title="[^"]*"><!----> em parte<\/span>/)
  assert.ok(!/deu certo|pill-success/.test(parcial.split('Servidor IoT')[0]), 'parcial não é sucesso')
  assert.match(parcial, /pt-PT: 179 receitas · 14 categorias · 8 utensílios/)
  assert.match(parcial, /Imagens: 236 · nenhuma nova/)
  assert.match(parcial, /Aviso: es-ES: ficou como estava \(JSON cortado\)/)
  assert.ok(!/&quot;|\{"/.test(parcial), 'nada de JSON cru')

  const falhou = await renderizar(dr, {
    resumo: base,
    sincronizacao: { id: 42, inicio: '2026-12-09T13:00:00Z', fim: '2026-12-09T13:00:05Z', situacao: 'falhou', resumo: null, erro: 'O fornecedor cortou a resposta.' },
  })
  assert.match(falhou, /pill-danger/)
  assert.match(falhou, /O fornecedor cortou a resposta\./)

  const naFila = await renderizar(dr, { resumo: base, sincronizacao: null, acompanhando: true })
  assert.match(naFila, /na fila/, 'acompanhando sem a linha no histórico ainda: na fila')
  assert.ok(!/ainda não rodou/.test(naFila))

  // Contrato 2: "Em teste" e "Nossas" só quando há; as listas de receita ligadas sem
  // recipe/categories: o aviso de ligar as duas juntas.
  assert.ok(!/>Em teste<|>Nossas</.test(html), 'API do app de antes: sem as colunas novas')
  const c2 = await renderizar(dr, {
    resumo: L.normalizarResumoMaquina({
      ...RESUMO,
      idiomas: [...RESUMO.idiomas, { idioma: 'pt-BR', receitas: 3, publicadas: 1, editadas: 0, em_teste: 1, locais: 2 }],
      rotas_locais: ['recipe', 'recipes', 'recipe/detail', 'recipe/collect'],
    }),
    sincronizacao: null,
  })
  assert.match(c2, />Em teste</)
  assert.match(c2, />Nossas</)
  assert.match(c2, /mas <code>recipe\/categories<\/code> não/)
  assert.ok(!/ainda não estão ligadas/.test(c2))
  assert.ok(!/recipe\/categories<\/code> não/.test(ligado), 'com as duas ligadas: sem aviso')

  const semResumo = await renderizar(dr, { resumo: null, sincronizacao: null, carregando: true, erro: 'Não deu para carregar o resumo: sem conexão.' })
  assert.match(semResumo, /carregando…/)
  assert.match(semResumo, /Não deu para carregar o resumo/)
}

async function testarSincronizacoes() {
  const ds = d['AppUranyxMaquinaSincronizacoes.vue']
  const componentes = {
    AppUranyxGaveta: caixaFalsa(),
    Button: caixaFalsa('button'),
    AppUranyxMaquinaSituacao: caixaFalsa('situacao'),
    AppUranyxMaquinaFotoMaquina: caixaFalsa('foto'),
  }
  const html = await renderizar(ds, {
    open: true,
    lista: [
      { id: 43, inicio: '2026-12-09T14:00:00Z', fim: null, situacao: 'rodando', resumo: null },
      { id: 42, inicio: '2026-12-09T13:00:00Z', fim: '2026-12-09T13:00:05Z', situacao: 'falhou', resumo: null, erro: 'JSON cortado.' },
      { id: 41, inicio: '2026-12-09T12:00:00Z', fim: '2026-12-09T12:04:00Z', situacao: 'ok', resumo: { receitas: 227 } },
      { id: 40, inicio: '2026-12-09T11:00:00Z', fim: '2026-12-09T11:04:00Z', situacao: 'parcial', erro: null, resumo: { ...RESUMO_SYNC_REAL, avisos: ['es-ES: ficou como estava'] } },
    ],
  }, { componentes })
  assert.match(html, /class="pill-warning"><!----> em parte<\/span>/, 'parcial em amarelo')
  assert.match(html, /Aviso: es-ES: ficou como estava/)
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
    // A API do app cria a cópia no idioma pedido (pt-BR) a partir do pt-PT.
    'maquina/categorias/5': (o) => ({ ...CATEGORIAS['pt-PT'][1], idioma: o.query.idioma, origem: 'traducao', ...o.body, editada: true }),
  })
  const props = Vue.reactive({ open: false, idioma: 'pt-PT' })
  const emitidos = []
  const c = rodarScript(dc, ['lista', 'forms', 'erros', 'salvar', 'idiomaAtual', 'mudou', 'erro', 'doRecuo'], {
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

  // pt-BR na gaveta: as categorias como a máquina em pt-BR as vê (a 5 ainda
  // não tem nome pt-BR: vem do pt-PT, marcada).
  api.pedidos.length = 0
  c.idiomaAtual.value = 'pt-BR'
  await tick()
  await tick()
  assert.deepEqual(api.pedidos.map((p) => p.opts.query), [{ idioma: 'pt-BR' }, { idioma: 'pt-PT' }])
  assert.deepEqual(c.lista.value.map((x) => [x.id, x.idioma, x.nome]), [[1, 'pt-BR', 'Entradas e Saladas'], [5, 'pt-PT', 'Sobremesas e Doces']])
  assert.deepEqual(c.lista.value.map((x) => c.doRecuo(x)), [false, true])
  // Dar o nome pt-BR à 5: PUT com ?idioma=pt-BR (o da lista, não o da linha);
  // a linha passa a ser a pt-BR.
  c.forms['5'].nome = 'Doces e Sobremesas'
  await c.salvar(c.lista.value[1])
  const putBr = api.pedidos.at(-1)
  assert.deepEqual([putBr.caminho, putBr.opts.method, putBr.opts.query, putBr.opts.body], ['maquina/categorias/5', 'PUT', { idioma: 'pt-BR' }, { nome: 'Doces e Sobremesas' }])
  assert.deepEqual([c.lista.value[1].idioma, c.lista.value[1].nome, c.doRecuo(c.lista.value[1])], ['pt-BR', 'Doces e Sobremesas', false])

  // Troca de idioma que falha: a lista do pt-BR não fica na tela (nem editável)
  // com o seletor já em en-US.
  api.respostas['maquina/categorias'] = (o) => {
    if (o.query.idioma === 'en-US') throw Object.assign(new Error('x'), { status: 500, data: { erro: 'interno', mensagem: 'Erro interno.' } })
    return copia(CATEGORIAS[o.query.idioma] ?? [])
  }
  c.idiomaAtual.value = 'en-US'
  await tick()
  await tick()
  assert.ok(c.erro.value)
  assert.deepEqual(c.lista.value, [])
  assert.deepEqual(Object.keys(c.forms), [])
}

testarPagina()
  .then(testarPaginaAcompanhaAoAbrir)
  .then(testarGaveta)
  .then(testarGavetaContrato2)
  .then(testarResumo)
  .then(testarSincronizacoes)
  .then(testarCategorias)
  .then(() => console.log('ok: app-uranyx-smart-cooking-sfc'))
  .catch((e) => {
    console.error(e)
    process.exit(1)
  })
