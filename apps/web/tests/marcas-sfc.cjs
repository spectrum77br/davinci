// Run from apps/web: node tests/marcas-sfc.cjs
// Cadastros › Marcas (15/09/2026): parse + compileTemplate do SFC e, no molde
// de certificacoes-anatel.cjs, executa o <script setup> com api/timers falsos
// pra travar as regras de higiene da senha (SPEC v2), o corpo do POST/PATCH e,
// na v3, empresa da assinatura / site / logo (checagem de tamanho no cliente,
// PUT multipart, DELETE). Só dados FALSOS aqui — nunca senha real.
// M-150/M-151/M-152 (Harry 28/11/2026): saem Empresa, Site, Função, Tipo e Obs
// (tela e janela; nenhum deles vai em gravação nenhuma); INPI em texto simples
// com menu de duas caixinhas de escolha única; Classe = classes do INPI 1–45
// (até 6) num menu de caixinhas que grava a lista inteira a cada clique; barra
// e as letras do padrão.
// M-414 (03/12/2026): o topo de Cadastros e a barra busca | Inativas | Atualizar | + Nova marca.
// M-556 (06/12/2026): sem a coluna Ações; caixinha na frente; "+ Incluir" branco no lugar do
// "+ Nova marca"; a edição direto na célula do texto deu lugar à janela (clique na linha); a
// lixeira de uma marca virou a das marcadas (a tela montada de verdade, com a peça e um servidor
// de mentira, está em marcas-selecao-m556.cjs).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

// ---------------------------------------------------------------- SFC
const filename = path.join(__dirname, '../pages/marcas.vue')
const sfcSource = fs.readFileSync(filename, 'utf8')
const { descriptor, errors } = parse(sfcSource, { filename })
assert.deepEqual(errors, [])
const compiled = compileTemplate({ source: descriptor.template.content, filename, id: 'marcas-check' })
assert.deepEqual(compiled.errors, [])
// O render compilado precisa ser JS válido (imports do vue resolvem via require).
new Function('exports', 'require', transpile(compiled.code))({}, require)

// Peças do template que a spec v3 exige (o ui <Input> não faz type=file, então
// é <input> nativo escondido; miniatura só com has_logo; nota no "Nova marca").
{
  const tpl = descriptor.template.content
  assert.match(tpl, /<input\s+ref="logoInputRef"\s+type="file"/, 'input file nativo escondido')
  assert.match(tpl, /:accept="LOGO_ACCEPT"/)
  // M-857 (13/12/2026): a miniatura do Marca saiu; o logo é a coluna Logo, com a peça Símbolo/Logo
  // (Trocar; Tirar só com has_logo). A tela de verdade: tests/marcas-sites-m857.cjs.
  assert.match(tpl, /<SimboloTrocarTirar[\s\S]{0,200}:src="logoDe\(row\)"[\s\S]{0,120}:proprio="row\.has_logo"/, 'a peça na coluna Logo')
  assert.match(tpl, /salve a marca para enviar o logo/, 'nota no Nova marca')
  assert.match(tpl, /editar em Cadastros › Marketing › Marcas x redes sociais/, 'link pro dono do sac_*')
  assert.match(tpl, /to="\/cadastros\/redes-sociais"/, 'o link vai direto à sub-aba')
  assert.doesNotMatch(tpl, /sac_senha|whatsapp_verificacao/, 'senha das redes e verificação do Zap NÃO são desta aba')
}

// M-150: sem a frase de baixo do título; a janela sem Empresa, Site, Classe, Função, Tipo e Obs.
// M-414 (03/12/2026): o topo de Cadastros no lugar das fileiras e do título próprios; a barra dele,
// da esquerda: busca | Inativas | Atualizar | + Nova marca (a tela montada com o topo de verdade
// está em cadastros-topo-m414-m415-sfc.cjs).
{
  const tpl = descriptor.template.content
  assert.match(tpl, /<CadastrosTopo>\s*<CadastrosSubAbas \/>\s*<template #barra>/, 'o topo de Cadastros, com a 2ª fileira e a barra')
  assert.doesNotMatch(tpl, /<PageHeader|<RouteTabs|Marcas da operação/, 'sem título próprio nem frase embaixo')
  assert.doesNotMatch(tpl, /recarregar/, '"recarregar" virou "Atualizar"')
  const barra = tpl.slice(tpl.indexOf('<template #barra>'), tpl.indexOf('</CadastrosTopo>'))
  // M-556: "+ Incluir" no lugar do "+ Nova marca" e, à direita, a barra da peça de seleção.
  const ordem = ['placeholder="buscar marca, domínio"', 'data-acao="inativas"', 'data-acao="atualizar"', 'data-acao="incluir"', '<SelecaoLoteBarra :selecao="selecao">']
  const pos = ordem.map((x) => barra.indexOf(x))
  assert.ok(pos.every((p) => p > 0), 'as cinco peças da barra')
  assert.deepEqual([...pos].sort((a, b) => a - b), pos, 'busca | Inativas | Atualizar | + Incluir | seleção')
  assert.doesNotMatch(barra, /nova-marca|Nova marca/, 'saiu o "+ Nova marca"')
  assert.match(barra, /class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"/, 'busca de 28px, letra 14px, raio 4px, com a lupa')
  assert.equal((barra.match(/class="btn btn-sm[^"]*h-7 py-0"/g) || []).length, 3, 'os três botões btn-sm de 28px')
  assert.match(barra, /<button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" :disabled="showModal" data-acao="incluir" @click="openNew">\s*<Plus class="size-4 mr-1" \/> Incluir\s*<\/button>/, '+ Incluir branco, a janela do Nova marca, só com edit (como o + Nova marca)')
  assert.match(barra, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"/, 'Atualizar na cor do tema')
  // M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao): o cabeçalho só com o recuo
  // (letra, cor e fundo vêm da classe comum); uma moldura só, por fora (0,75px, raio 4px);
  // linhas de 32px sem hover próprio (o da classe comum pinta a linha inteira).
  assert.match(tpl, /<table class="tabela-padrao w-full text-sm border-collapse">/)
  assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'sem o fundo cinza no thead')
  assert.match(tpl, /<th\s+v-for="col in COLS"\s+:key="col\.key"\s+class="px-2 py-2"\s+:class="col\.th"/)
  assert.match(tpl, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-340px\)\)\]">/, 'M-414: rola por dentro a partir de 1024px; M-692: três fileiras, 340px')
  assert.match(tpl, /class="h-8"\s+:class="\{ 'cursor-pointer': canEdit \}"\s+:tabindex="canEdit \? 0 : undefined"\s+:data-marca="row\.nome"\s+@click="abrirLinha\(row\)"/)
  const corpo = tpl.slice(tpl.indexOf('<tbody>'), tpl.indexOf('</tbody>'))
  for (const td of corpo.match(/<td\b[^>]*>/g)) {
    // M-556: só a Marca vai escrita à esquerda (a 1ª célula agora é a da caixinha). M-857: e o Logo.
    const semMarca = td.replace("col.key === 'nome' ? 'text-left' : ''", '').replace(/^(<td v-if="col\.kind === 'logo'" class="[^"]*)text-left/, '$1')
    assert.doesNotMatch(semMarca, /border-border|hover:|font-mono|font-medium|font-normal|text-left|text-right|text-foreground/, `sem borda, hover, mono, letra nem alinhamento próprios: ${td}`)
  }
  assert.doesNotMatch(corpo, /font-mono/, 'Senha na letra do sistema')
  // M-857: o logo é a peça Símbolo/Logo (22px de altura, o padrão dela; até 64px de largura) numa
  // célula de py-1: a linha continua em 32px.
  assert.match(tpl, /<td v-if="col\.kind === 'logo'" class="px-2 py-1 [^"]*"[\s\S]{0,120}<SimboloTrocarTirar[\s\S]{0,600}:largura-max="64"/, 'logo de 22px, até 64px de largura: a linha fica em 32px')
  assert.doesNotMatch(tpl.slice(tpl.indexOf('<SimboloTrocarTirar'), tpl.indexOf('/>', tpl.indexOf('<SimboloTrocarTirar'))), /:tamanho=/, 'a altura padrão da peça (22px)')
  // A janela: nenhum dos campos que saíram.
  const janela = tpl.slice(tpl.indexOf('<!-- modal Nova marca'))
  for (const campo of ['company_id', 'form.site', 'form.classe', 'form.funcao', 'form.tipo', 'form.obs', 'Empresa da assinatura', '>Site<', '>Classe<', '>Função<', '>Tipo<', 'Observação</Label>']) {
    assert.ok(!janela.includes(campo), `a janela não tem ${campo}`)
  }
  assert.doesNotMatch(tpl, /<select/, 'nenhum <select> (INPI e empresa saíram do select)')
}

// M-151 / M-152: as células e os menus de caixinhas.
{
  const tpl = descriptor.template.content
  const inpi = tpl.slice(tpl.indexOf("col.kind === 'inpi'"), tpl.indexOf("col.kind === 'classes'"))
  assert.doesNotMatch(inpi, /pill|inpiPill|rounded-full/, 'INPI sem selo nem cor')
  assert.match(inpi, /class="px-2 py-1\.5"/, 'INPI em texto 12px/400 (da .tabela-padrao)')
  assert.match(inpi, /class="block w-full text-center"/, 'INPI no centro')
  assert.match(inpi, /<PopoverPortal>/, 'o menu vai para o <body> (a moldura não corta)')
  assert.match(inpi, /side="bottom"/)
  assert.match(inpi, /class="z-\[70\] w-64 max-w-\[calc\(100vw-16px\)\] rounded-md border bg-background p-2 shadow-lg"/, 'menu de 256px, recuo 8px, raio 8px, sombra')
  assert.match(inpi, /class="flex cursor-pointer items-center gap-2 rounded px-1 text-xs font-normal leading-6 text-foreground hover:bg-muted\/50"/, 'opções 12px, linha 24px')
  assert.match(inpi, /type="checkbox"\s+class="size-4 shrink-0 accent-primary"/, 'caixinha de 16px na cor do tema (M-241)')
  assert.doesNotMatch(inpi, /Marcar todas|Limpar/, 'escolha única: sem Marcar todas · Limpar')
  assert.match(inpi, /<span v-else>\{\{ inpiTexto\(row\.inpi_status\) \}\}<\/span>/, 'sem editar: só o texto')
  const cls = tpl.slice(tpl.indexOf("col.kind === 'classes'"), tpl.indexOf("col.kind === 'senha'"))
  assert.match(cls, /whitespace-nowrap/, 'sem quebrar linha')
  assert.match(cls, /class="z-\[70\] w-\[330px\]/, 'grade de 330px')
  assert.match(cls, /Classes do INPI — até \{\{ CLASSES_LIMITE \}\} \(\{\{ \(row\.classes_inpi \?\? \[\]\)\.length \}\} de \{\{ CLASSES_LIMITE \}\}\)/)
  assert.match(cls, /class="px-1 pb-1 text-xs text-muted-foreground"/, 'contador em cinza 12px')
  assert.match(cls, /class="grid grid-cols-5 border-t pt-1"/, 'grade de 5 colunas embaixo de uma linha fina')
  assert.match(cls, /'cursor-default text-gray-400'/, 'desativadas em cinza')
  assert.match(cls, /:disabled="classeTravada\(row, n\)"/)
  assert.doesNotMatch(cls, /Marcar todas|Limpar/)
}

// ---------------------------------------------------------------- libs reais
function loadLib(rel) {
  const exp = {}
  new Function('exports', 'require', transpile(fs.readFileSync(path.join(__dirname, rel), 'utf8')))(exp, require)
  return exp
}
const redes = loadLib('../lib/redesSociais.ts')
const apiError = loadLib('../lib/apiError.ts')
const dateLib = loadLib('../lib/date.ts')
const peca = loadLib('../composables/useSelecaoLote.ts')

// ---------------------------------------------------------------- script setup
// Tira os imports (resolvidos por parâmetro abaixo) e mantém o `await load()`
// de topo — a factory é async, então a lista inicial vem do api falso.
const pageScript = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
const exportsForTest = `return {
  items, loading, error, search, showInativas, filtered, load, toggleInativas,
  isFlashed,
  toggleAtivo, abrirLinha, atualizar, selecao, avisoExcluir, acaoInativar, acaoAtivar,
  revealed, revealedPasswords, toggleReveal, copySenha, clearRevealed, copiedId,
  showModal, modalEditing, form, saveErr, senhaVisible, limparSenha, senhaRevelada,
  openNew, openEdit, closeModal, toggleSenha, marcarLimparSenha, buildBody, saveModal,
  fmtDate, daysUntil, validadeClass, validadeVencida, COLS,
  INPI_OPCOES, inpiTexto, inpiDepois, inpiAberto, abrirInpi, escolherInpi, escolherInpiNoForm,
  CLASSES_INPI, CLASSES_LIMITE, classesTexto, classeTravada, classesAberto, abrirClasses, alternarClasse,
  logoSrc, LOGO_MAX_BYTES, LOGO_TIPOS, LOGO_ACCEPT, checkLogoFile,
  logoBusy, logoErr, uploadLogo, removeLogo, onLogoChange, pickLogo, logoInputRef,
}`
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const factory = new AsyncFunction(
  'ref', 'computed', 'reactive', 'watch', 'nextTick', 'onUnmounted',
  'definePageMeta', 'useApi', 'useCan',
  'setTimeout', 'clearTimeout', 'navigator', 'confirm',
  'TABS_CADASTROS', 'apiErrMsg', 'MARCAS_ERROS', 'isoToday', 'fmtFone',
  'useSelecaoLote', 'rotaDeLote', 'numeroLote',
  transpile(pageScript, ts.ModuleKind.ESNext) + '\n' + exportsForTest,
)

const FAKE = { senha: 'senha-de-teste-123' }
function marca(over = {}) {
  return {
    id: 'm1', nome: 'Poofy', slug: 'poofy', inpi_status: 'aguardando', usuario: 'poofy@x',
    has_senha: true, email: 'sac@poofy.x', dominio_br: 'poofy.com.br', dominio: 'poofy.com',
    dono_dominio: 'omar', dominio_validade: '2034-07-04', classe: 'celular', classes_inpi: [],
    funcao: 'locação', tipo: 'cel', obs: null, ativo: true,
    sac_fone: '11987654321', sac_email: 'sac@poofy.x', has_sac_senha: true,
    whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null,
    company_id: 'c1', empresa_razao_social: 'Poofy Comércio LTDA', site: 'https://poofy.com.br',
    has_logo: false, created_at: 't', updated_at: '2026-09-15T10:00:00+00:00', ...over,
  }
}
const EMPRESAS = [
  { id: 'c1', apelido: 'POOFY', razao_social: 'Poofy Comércio LTDA', cnpj: '00000000000191' },
  { id: 'c2', apelido: 'LOCAGIL', razao_social: 'Locagil Locações LTDA', cnpj: null },
]

async function page({ canEdit = true, list = [marca()], confirmAnswer = true, postError = null, logoError = null, patchError = null } = {}) {
  const calls = []
  const timers = []
  const clipboard = []
  const unmountHooks = []
  const confirms = []
  let logoVersao = 0
  const api = (url, opts) => {
    calls.push({ url, opts })
    if (url === '/api/marcas/empresas') return Promise.resolve(EMPRESAS.map((x) => ({ ...x })))
    if (url.endsWith('/senha')) return Promise.resolve({ senha: FAKE.senha })
    if (url.endsWith('/logo')) {
      // PUT/DELETE /logo devolvem o MarcaOut (has_logo + updated_at novo).
      if (logoError) return Promise.reject(logoError)
      const row = list.find((x) => `/api/marcas/${x.id}/logo` === url) || marca()
      logoVersao += 1
      return Promise.resolve({ ...row, has_logo: opts?.method === 'PUT', updated_at: `v${logoVersao}` })
    }
    if (opts?.method === 'DELETE') return Promise.resolve(null)
    // M-556: as rotas de lote (o "só conferir" da lixeira devolve o que cada marca leva).
    if (url === '/api/marcas/excluir-varios') {
      const ids = opts.body.ids.map(String)
      if (opts.body.so_conferir) return Promise.resolve({ detalhes: Object.fromEntries(ids.map((id) => [id, '1 rede social, 1 padrão de e-mail'])), recusados: [] })
      list = list.filter((x) => !ids.includes(x.id))
      return Promise.resolve({ excluidos: ids, recusados: [], notas: [] })
    }
    if (url === '/api/marcas/inativar-varios' || url === '/api/marcas/ativar-varios') {
      const ativo = url.endsWith('/ativar-varios')
      const ids = opts.body.ids.map(String)
      list = list.map((x) => (ids.includes(x.id) ? { ...x, ativo } : x))
      return Promise.resolve({ [ativo ? 'ativados' : 'inativados']: ids, recusados: [], notas: [] })
    }
    if (opts?.method === 'PATCH') {
      if (patchError) return Promise.reject(patchError)
      const row = list.find((x) => `/api/marcas/${x.id}` === url) || marca()
      return Promise.resolve({ ...row, ...opts.body, senha: undefined, has_senha: opts.body.senha === null ? false : (opts.body.senha ? true : row.has_senha) })
    }
    if (opts?.method === 'POST') {
      if (postError) return Promise.reject(postError)
      return Promise.resolve(marca({ id: 'novo', nome: opts.body.nome, has_senha: !!opts.body.senha }))
    }
    // GET de uma marca (a Classe recarrega a linha quando a gravação falha).
    const uma = list.find((x) => `/api/marcas/${x.id}` === url)
    if (uma) return Promise.resolve({ ...uma })
    // M-556: a lista da aba (as inativadas pelo lote saem das Ativas).
    const ativo = /[?&]ativo=(true|false)/.exec(url)?.[1]
    return Promise.resolve(list.filter((x) => ativo == null || String(x.ativo) === ativo).map((x) => ({ ...x })))
  }
  const fakeTimeout = (fn, ms) => { timers.push({ fn, ms, cleared: false }); return timers.length }
  const fakeClear = (id) => { if (timers[id - 1]) timers[id - 1].cleared = true }
  const state = await factory(
    Vue.ref, Vue.computed, Vue.reactive, Vue.watch, Vue.nextTick, (fn) => unmountHooks.push(fn),
    () => {}, () => ({ api }), () => Vue.ref(canEdit),
    fakeTimeout, fakeClear,
    { clipboard: { writeText: async (t) => { clipboard.push(t) } } }, (msg) => { confirms.push(msg); return confirmAnswer },
    [], apiError.apiErrMsg, apiError.MARCAS_ERROS, dateLib.isoToday, redes.fmtFone,
    peca.useSelecaoLote, peca.rotaDeLote, peca.numeroLote,
  )
  return { state, calls, timers, clipboard, unmountHooks, confirms }
}
const settle = () => new Promise(setImmediate)
const senhaCalls = (calls) => calls.filter((c) => c.url.endsWith('/senha'))
const patches = (calls) => calls.filter((c) => c.opts?.method === 'PATCH')
const empresaCalls = (calls) => calls.filter((c) => c.url === '/api/marcas/empresas')
// M-150 / M-152: nenhuma gravação manda os campos que saíram da tela (nem vazios).
const FORA = ['company_id', 'site', 'funcao', 'tipo', 'obs', 'classe']
const semCamposFora = (calls) => calls
  .filter((c) => c.opts?.method === 'PATCH' || c.opts?.method === 'POST')
  .every((c) => FORA.every((k) => !(k in c.opts.body)))
const logoCalls = (calls) => calls.filter((c) => c.url.endsWith('/logo'))
// Arquivo falso pro upload (File é global no Node 20+). Nada de logo real.
const fakePng = (bytes = 16, type = 'image/png', name = 'logo.png') => new File([new Uint8Array(bytes)], name, { type })

async function run() {
  // Carga inicial: GET ?ativo=true, 12 colunas (colspan) — M-150: sem Empresa, Site, Função,
  // Tipo e Obs —, busca no cliente (o que achava continua: empresa, site e o texto antigo da
  // Classe; M-152: e o número inteiro da classe do INPI). Empresas nunca são buscadas aqui.
  {
    const list = [
      marca(),
      marca({ id: 'm2', nome: '7buyers', slug: '7buyers', dominio_br: null, dominio: null, classe: 'vendas', classes_inpi: [9, 18, 35], empresa_razao_social: null, site: null }),
      marca({ id: 'm3', nome: 'uranyx', slug: 'uranyx', dominio_br: null, dominio: null, classe: null, classes_inpi: [1], empresa_razao_social: null, site: null }),
    ]
    const { state: s, calls } = await page({ list })
    assert.equal(calls[0].url, '/api/marcas?ativo=true')
    assert.equal(s.items.value.length, 3)
    // M-556: saiu a coluna Ações (a caixinha de seleção vem antes de todas, fora do COLS).
    // M-857 (13/12/2026): + Logo, Atendimento e Fone / WhatsApp; o E-mail de antes virou Login; o E-mail
    // novo é a lista; Domínio .br e Domínio viraram uma coluna Domínio (lista).
    assert.equal(s.COLS.length, 14)
    assert.deepEqual(s.COLS.map((c) => c.label), [
      'Logo', 'Marca', 'Atendimento', 'Fone / WhatsApp', 'INPI', 'Classe', 'Usuário', 'Senha', 'Login', 'E-mail',
      'Domínio', 'Dono', 'Validade domínio', 'Ativo',
    ])
    assert.deepEqual(s.COLS.map((c) => c.kind), ['logo', 'text', 'atendimento', 'fone', 'inpi', 'classes', 'text', 'senha', 'text', 'emails', 'dominios', 'text', 'validade', 'ativo'])
    for (const fora of ['empresa', 'site', 'funcao', 'tipo', 'obs', 'classe']) {
      assert.ok(!s.COLS.some((c) => c.key === fora), `sem a coluna ${fora}`)
    }
    assert.equal(empresaCalls(calls).length, 0, 'a carga não busca empresas')
    const nomes = () => s.filtered.value.map((m) => m.nome)
    s.search.value = 'com.br'
    assert.deepEqual(nomes(), ['Poofy'])
    s.search.value = 'locações'
    assert.deepEqual(nomes(), [])
    s.search.value = 'comércio'
    assert.deepEqual(nomes(), ['Poofy'], 'busca pela razão social da empresa (fora da tela) continua')
    s.search.value = 'https://poofy'
    assert.deepEqual(nomes(), ['Poofy'], 'e pelo site')
    s.search.value = 'vendas'
    assert.deepEqual(nomes(), ['7buyers'], 'e pelo texto antigo da Classe')
    s.search.value = '18'
    assert.deepEqual(nomes(), ['7buyers'], 'M-152: "18" acha quem tem a classe 18')
    s.search.value = '1'
    assert.deepEqual(nomes(), ['uranyx'], '"1" acha só quem tem a 1 (não a 18)')
    s.search.value = ' 35 '
    assert.deepEqual(nomes(), ['7buyers'])
    s.search.value = 'zzz'
    assert.deepEqual(nomes(), [])
    s.search.value = ''
    s.toggleInativas()
    await settle()
    assert.equal(calls.at(-1).url, '/api/marcas?ativo=false')
    assert.equal(s.showInativas.value, true)
  }

  // Senha na tabela: revela só no clique, auto-oculta em 30 s, some ao
  // recarregar / filtrar / desmontar; copiar busca sem guardar.
  {
    const { state: s, calls, timers, clipboard, unmountHooks } = await page()
    assert.equal(senhaCalls(calls).length, 0, 'a carga inicial não pode buscar senha')
    await s.toggleReveal('m1')
    assert.equal(senhaCalls(calls).length, 1)
    assert.equal(s.revealedPasswords.value.get('m1'), FAKE.senha)
    assert.ok(s.revealed.value.has('m1'))
    const hide = timers.find((t) => t.ms === 30_000)
    assert.ok(hide, 'auto-ocultar em 30 s')
    hide.fn()
    assert.equal(s.revealed.value.has('m1'), false)
    assert.equal(s.revealedPasswords.value.has('m1'), false)

    await s.toggleReveal('m1')
    await s.load()
    assert.equal(s.revealedPasswords.value.size, 0, 'recarregar descarta a senha revelada')
    await s.toggleReveal('m1')
    s.search.value = 'po'
    await Vue.nextTick()
    assert.equal(s.revealedPasswords.value.size, 0, 'filtrar descarta a senha revelada')
    await s.toggleReveal('m1')
    assert.equal(unmountHooks.length, 1)
    unmountHooks[0]()
    assert.equal(s.revealedPasswords.value.size, 0, 'onUnmounted descarta a senha revelada')
    assert.ok(timers.filter((t) => t.ms === 30_000).every((t) => t.cleared), 'timers de auto-ocultar cancelados')

    const before = senhaCalls(calls).length
    await s.copySenha('m1')
    assert.equal(senhaCalls(calls).length, before + 1, 'copiar busca a senha')
    assert.deepEqual(clipboard, [FAKE.senha])
    assert.equal(s.revealedPasswords.value.has('m1'), false, 'copiar não guarda a senha')
    assert.equal(s.copiedId.value, 'm1')
  }

  // M-556: a edição direto na célula do texto saiu — o clique na linha abre a janela do lápis (os
  // mesmos campos; o PATCH só com o que a janela manda, sem empresa, site, função, tipo, obs nem
  // classe: o teste do modal, abaixo). Sem edit, a linha não abre; nada grava.
  {
    const { state: s, calls } = await page()
    const row = s.items.value[0]
    s.abrirLinha(row)
    assert.equal(s.showModal.value, true, 'o clique na linha abre a janela')
    assert.equal(s.modalEditing.value, row, 'a do lápis, com a marca da linha')
    assert.equal(s.form.value.nome, 'Poofy')
    assert.equal(s.form.value.dono_dominio, 'omar')
    s.form.value.dono_dominio = 'jessica'
    await s.saveModal()
    assert.equal(patches(calls).length, 1)
    assert.equal(patches(calls).at(-1).opts.body.dono_dominio, 'jessica')
    assert.ok(!('senha' in patches(calls).at(-1).opts.body), 'sem mexer na senha, ela não vai')
    assert.ok(semCamposFora(calls), 'nenhum PATCH com empresa, site, função, tipo, obs ou classe')
    // Com a janela aberta, outro clique na linha não troca a marca da janela.
    s.abrirLinha(row)
    s.abrirLinha({ ...row, id: 'm9', nome: 'Outra' })
    assert.equal(s.modalEditing.value, row)
    s.closeModal()
  }
  {
    const { state: s, calls } = await page({ canEdit: false })
    s.abrirLinha(s.items.value[0])
    assert.equal(s.showModal.value, false, 'sem edit a linha não abre a janela')
    await s.toggleAtivo(s.items.value[0])
    s.abrirInpi(s.items.value[0], true)
    assert.equal(s.inpiAberto.value, null, 'sem edit o menu do INPI não abre')
    await s.escolherInpi(s.items.value[0], 'registrado')
    s.abrirClasses(s.items.value[0], true)
    assert.equal(s.classesAberto.value, null, 'sem edit o menu das classes não abre')
    await s.alternarClasse(s.items.value[0], 18)
    assert.deepEqual(s.items.value[0].classes_inpi, [])
    assert.equal(patches(calls).length, 0)
  }

  // M-151 INPI: texto simples; "—" para nao_registrado, indeferido e expirado. Escolha única:
  // marcar grava e fecha; marcar a outra troca; desmarcar a marcada grava nao_registrado.
  {
    const { state: s, calls } = await page()
    assert.deepEqual(s.INPI_OPCOES.map((o) => o.label), ['Aguardando', 'Registrado'], 'duas opções, em A–Z')
    assert.equal(s.inpiTexto('aguardando'), 'Aguardando')
    assert.equal(s.inpiTexto('registrado'), 'Registrado')
    for (const v of ['nao_registrado', 'indeferido', 'expirado', '???']) assert.equal(s.inpiTexto(v), '—')
    const row = s.items.value[0] // aguardando
    s.abrirInpi(row, true)
    assert.equal(s.inpiAberto.value, 'm1')
    await s.escolherInpi(row, 'registrado')
    assert.equal(s.inpiAberto.value, null, 'marcar fecha o menu')
    assert.deepEqual(patches(calls).at(-1).opts.body, { inpi_status: 'registrado' }, 'marcar a outra troca')
    assert.equal(row.inpi_status, 'registrado')
    assert.ok(s.isFlashed('m1', 'inpi_status'))
    await s.escolherInpi(row, 'registrado')
    assert.deepEqual(patches(calls).at(-1).opts.body, { inpi_status: 'nao_registrado' }, 'desmarcar grava nao_registrado')
    assert.equal(s.inpiTexto(row.inpi_status), '—')
    await s.escolherInpi(row, 'aguardando')
    assert.deepEqual(patches(calls).at(-1).opts.body, { inpi_status: 'aguardando' })
    // Clique fora / Esc: o menu fecha sem gravar.
    const n = patches(calls).length
    s.abrirInpi(row, true)
    s.abrirInpi(row, false)
    assert.equal(s.inpiAberto.value, null)
    assert.equal(patches(calls).length, n)
    assert.ok(semCamposFora(calls))
  }
  {
    const { state: s, calls } = await page({ list: [marca({ inpi_status: 'indeferido' })] })
    const row = s.items.value[0]
    assert.equal(s.inpiTexto(row.inpi_status), '—', 'indeferido aparece como —')
    await s.escolherInpi(row, 'aguardando')
    assert.deepEqual(patches(calls).at(-1).opts.body, { inpi_status: 'aguardando' }, 'com "—", marcar grava')
  }

  // M-152 Classe: "9, 18, 35" em ordem numérica; "—" sem classe; cada caixinha grava a lista
  // inteira na hora (só classes_inpi); com 6, as outras ficam desativadas.
  {
    const { state: s, calls } = await page()
    assert.deepEqual(s.CLASSES_INPI, Array.from({ length: 45 }, (_, i) => i + 1), '1 a 45')
    assert.equal(s.CLASSES_LIMITE, 6)
    assert.equal(s.classesTexto([]), '—')
    assert.equal(s.classesTexto(null), '—')
    assert.equal(s.classesTexto([35, 9, 18]), '9, 18, 35')
    assert.equal(s.classesTexto([40, 41, 42, 43, 44, 45]), '40, 41, 42, 43, 44, 45')
    const row = s.items.value[0]
    s.abrirClasses(row, true)
    assert.equal(s.classesAberto.value, 'm1')
    await s.alternarClasse(row, 35)
    assert.deepEqual(patches(calls).at(-1).opts.body, { classes_inpi: [35] })
    assert.equal(s.classesAberto.value, 'm1', 'o menu fica aberto para marcar várias')
    assert.ok(s.isFlashed('m1', 'classes_inpi'))
    // Dois cliques seguidos: a célula muda na hora e os pedidos saem um depois do outro.
    const a = s.alternarClasse(row, 18)
    const b = s.alternarClasse(row, 9)
    assert.deepEqual(row.classes_inpi, [9, 18, 35], 'a célula muda na hora')
    await Promise.all([a, b])
    assert.deepEqual(patches(calls).slice(-2).map((c) => c.opts.body.classes_inpi), [[18, 35], [9, 18, 35]], 'a lista inteira, em ordem')
    assert.equal(s.classesTexto(row.classes_inpi), '9, 18, 35')
    for (const n of [1, 2, 3]) await s.alternarClasse(row, n)
    assert.deepEqual(row.classes_inpi, [1, 2, 3, 9, 18, 35])
    assert.equal(s.classeTravada(row, 4), true, 'com 6, as não marcadas ficam desativadas')
    assert.equal(s.classeTravada(row, 9), false, 'a marcada continua clicável')
    const n = patches(calls).length
    await s.alternarClasse(row, 4)
    assert.equal(patches(calls).length, n, 'a 7ª não vai')
    await s.alternarClasse(row, 9)
    assert.deepEqual(patches(calls).at(-1).opts.body, { classes_inpi: [1, 2, 3, 18, 35] }, 'desmarcar uma libera de novo')
    assert.equal(s.classeTravada(row, 4), false)
    s.abrirClasses(row, false)
    assert.equal(s.classesAberto.value, null, 'clique fora / Esc fecha')
    assert.ok(semCamposFora(calls), 'gravar as classes não manda classe (nem vazio)')
  }
  {
    // Falhou: a mensagem aparece e a linha volta ao que o servidor tem.
    const { state: s, calls } = await page({ list: [marca({ classes_inpi: [9] })], patchError: { data: { detail: [{ loc: ['body', 'classes_inpi'], msg: 'Value error, classes_inpi_limite' }] } } })
    const row = s.items.value[0]
    await s.alternarClasse(row, 18)
    assert.equal(s.error.value, 'classes_inpi: Até 6 classes do INPI por marca.')
    assert.deepEqual(row.classes_inpi, [9], 'voltou ao que o servidor tem')
    assert.ok(calls.some((c) => c.url === '/api/marcas/m1' && !c.opts), 'recarregou a linha')
  }

  // Ativo (pill): PATCH {ativo}, a linha sai da aba (M-556: continua na coluna Ativo).
  {
    const { state: s, calls } = await page()
    await s.toggleAtivo(s.items.value[0])
    assert.deepEqual(patches(calls).at(-1).opts.body, { ativo: false })
    assert.equal(s.items.value.length, 0, 'inativada sai da aba Ativas')
  }
  // M-556: a lixeira e o Inativar/Ativar das marcadas (a peça da M-550). A janela da lixeira mostra
  // o que cada marca leva (do servidor) e o aviso de que não tem volta; Cancelar não exclui nada.
  {
    const list = [marca(), marca({ id: 'm2', nome: '7buyers', slug: '7buyers' })]
    const { state: s, calls } = await page({ list })
    const sel = s.selecao
    assert.equal(sel.contador, '2 marcas · 0 selecionadas')
    assert.deepEqual(sel.extras.map((a) => a.rotulo), ['Inativar'])
    sel.alternar(s.items.value[0])
    assert.equal(sel.contador, '2 marcas · 1 selecionada')
    await sel.abrir(sel.excluir)
    assert.equal(sel.frase, 'Excluir a marca "Poofy"?', 'a pergunta de hoje')
    assert.equal(sel.detalheTexto(s.items.value[0]), '1 rede social, 1 padrão de e-mail')
    assert.match(s.avisoExcluir(sel.janelaItens), /^Irreversível: apaga a marca, as redes sociais \(com usuário e senha\) e os padrões de e-mail dela\. Para guardar os dados, use Inativar\.$/)
    assert.deepEqual(calls.at(-1).opts.body, { ids: ['m1'], so_conferir: true }, 'a janela só confere')
    sel.fechar()
    assert.equal(calls.some((c) => c.url === '/api/marcas/excluir-varios' && !c.opts.body.so_conferir), false, 'Cancelar não exclui')
    assert.equal(calls.some((c) => c.opts?.method === 'DELETE'), false, 'nem pelo DELETE de uma')
    sel.alternar(s.items.value[1])
    await sel.abrir(sel.excluir)
    assert.equal(sel.frase, 'Excluir as 2 marcas marcadas?')
    assert.match(s.avisoExcluir(sel.janelaItens), /^Irreversível: apaga as marcas, .* delas\./)
    await sel.confirmar()
    assert.deepEqual(calls.find((c) => c.url === '/api/marcas/excluir-varios' && !c.opts.body.so_conferir).opts.body.ids, ['m1', 'm2'])
    assert.equal(sel.textoResultado, '2 excluídas.')
    assert.equal(s.items.value.length, 0, 'a releitura tira as excluídas')
  }
  {
    const list = [marca(), marca({ id: 'm2', nome: '7buyers', slug: '7buyers' })]
    const { state: s, calls } = await page({ list })
    const sel = s.selecao
    sel.alternarTodos()
    await sel.abrir(s.acaoInativar)
    assert.equal(sel.frase, 'Inativar as 2 marcas marcadas?')
    await sel.confirmar()
    assert.deepEqual(calls.find((c) => c.url === '/api/marcas/inativar-varios').opts.body.ids, ['m1', 'm2'])
    assert.equal(sel.textoResultado, '2 inativadas.')
    assert.equal(s.items.value.length, 0, 'saem das Ativas')
    s.toggleInativas()
    await settle()
    assert.deepEqual(sel.extras.map((a) => a.rotulo), ['Ativar'], 'em Inativas, o extra é Ativar')
    assert.equal(s.items.value.length, 2)
    sel.alternarTodos()
    await sel.abrir(s.acaoAtivar)
    await sel.confirmar()
    assert.equal(sel.textoResultado, '2 ativadas.')
    assert.equal(patches(calls).length, 0, 'nenhum PATCH de uma por uma')
  }

  // Modal: senha só entra no corpo quando digitada; "limpar senha" manda
  // null; revelar traz a salva e não a reenvia se ficou igual; fechar zera.
  // M-150/M-152: a janela não tem Empresa, Site, Classe, Função, Tipo e Obs e o corpo nunca os
  // manda (nem vazios); empresas não são buscadas. M-151: INPI nas duas caixinhas (marca nova:
  // nenhuma = nao_registrado; no editar só vai se a pessoa mexeu).
  {
    const { state: s, calls } = await page()
    s.openNew()
    assert.equal(s.showModal.value, true)
    await settle()
    assert.equal(empresaCalls(calls).length, 0, 'a janela não busca empresas')
    for (const k of FORA) assert.equal(k in s.form.value, false, `a janela não tem ${k}`)
    assert.equal(s.form.value.inpi_status, 'nao_registrado', 'nenhuma caixinha do INPI marcada')
    s.form.value.nome = ' Nova '
    s.form.value.dominio_validade = ''
    await s.saveModal()
    const post = calls.find((c) => c.opts?.method === 'POST')
    assert.ok(post)
    assert.equal(post.opts.body.nome, 'Nova')
    assert.equal('senha' in post.opts.body, false, 'POST sem senha quando vazia')
    assert.equal('ativo' in post.opts.body, false, 'criar não manda ativo')
    assert.equal(post.opts.body.dominio_validade, null)
    assert.equal(post.opts.body.inpi_status, 'nao_registrado', 'marca nova grava nao_registrado')
    assert.equal(s.showModal.value, false)
    assert.equal(s.items.value.length, 2)

    s.openNew()
    s.form.value.nome = 'Com senha'
    s.form.value.senha = 'abc 123'
    s.escolherInpiNoForm('aguardando')
    assert.equal(s.form.value.inpi_status, 'aguardando')
    s.escolherInpiNoForm('registrado')
    assert.equal(s.form.value.inpi_status, 'registrado', 'escolha única: marcar a outra troca')
    await s.saveModal()
    assert.equal(calls.at(-1).opts.body.senha, 'abc 123', 'senha digitada vai sem strip')
    assert.equal(calls.at(-1).opts.body.inpi_status, 'registrado')
    assert.equal(s.form.value.senha, '', 'fechar zera a senha')
    s.openNew()
    s.escolherInpiNoForm('aguardando')
    s.escolherInpiNoForm('aguardando')
    assert.equal(s.form.value.inpi_status, 'nao_registrado', 'desmarcar volta a nenhuma')
    s.closeModal()
    assert.ok(semCamposFora(calls), 'nenhum POST com empresa, site, função, tipo, obs ou classe')
  }
  {
    const { state: s, calls } = await page()
    const row = s.items.value[0]
    s.openEdit(row)
    await settle()
    assert.equal(s.modalEditing.value.id, 'm1')
    assert.equal(s.form.value.senha, '')
    assert.equal(s.form.value.inpi_status, 'aguardando', 'editar abre com o INPI atual')
    assert.equal(senhaCalls(calls).length, 0, 'abrir o modal não busca a senha')
    s.form.value.dono_dominio = 'jessica'
    await s.saveModal()
    let patch = patches(calls).at(-1)
    assert.equal('senha' in patch.opts.body, false, 'PATCH sem senha = mantém')
    assert.equal(patch.opts.body.ativo, true)
    assert.equal(patch.opts.body.dono_dominio, 'jessica')
    assert.equal('inpi_status' in patch.opts.body, false, 'INPI intocado não vai')
    assert.equal(row.dono_dominio, 'jessica')
    assert.equal(row.obs, null, 'obs continua como estava')
    assert.equal(row.company_id, 'c1', 'a empresa continua')

    s.openEdit(row)
    s.escolherInpiNoForm('registrado')
    await s.saveModal()
    assert.equal(patches(calls).at(-1).opts.body.inpi_status, 'registrado', 'mexeu no INPI: vai')

    // revelar no modal e salvar sem mexer: não reenvia a senha
    s.openEdit(row)
    await s.toggleSenha()
    assert.equal(senhaCalls(calls).length, 1)
    assert.equal(s.form.value.senha, FAKE.senha)
    assert.equal(s.senhaVisible.value, true)
    await s.saveModal()
    patch = patches(calls).at(-1)
    assert.equal('senha' in patch.opts.body, false, 'senha revelada e intocada não é reenviada')
    assert.equal(s.form.value.senha, '')
    assert.equal(s.senhaRevelada.value, null)

    // revelar, trocar, salvar: manda a nova
    s.openEdit(row)
    await s.toggleSenha()
    s.form.value.senha = 'outra'
    await s.saveModal()
    assert.equal(patches(calls).at(-1).opts.body.senha, 'outra')

    // limpar senha → senha: null; digitar depois de limpar vence
    s.openEdit(row)
    s.marcarLimparSenha()
    assert.equal(s.limparSenha.value, true)
    await s.saveModal()
    assert.equal(patches(calls).at(-1).opts.body.senha, null, 'limpar senha manda null')
    assert.equal(s.limparSenha.value, false, 'fechar zera o flag')
    s.openEdit(row)
    s.marcarLimparSenha()
    s.form.value.senha = 'nova'
    await s.saveModal()
    assert.equal(patches(calls).at(-1).opts.body.senha, 'nova')

    // ativo desmarcado no modal: PATCH ativo=false e a linha sai da aba Ativas
    s.openEdit(row)
    s.form.value.ativo = false
    await s.saveModal()
    assert.equal(patches(calls).at(-1).opts.body.ativo, false)
    assert.equal(s.items.value.length, 0)

    // fechar sem salvar zera a senha
    s.openNew()
    s.form.value.senha = 'tmp'
    s.closeModal()
    assert.equal(s.form.value.senha, '')
    assert.equal(s.senhaVisible.value, false)
    assert.ok(semCamposFora(calls), 'nenhum PATCH com empresa, site, função, tipo, obs ou classe')
  }
  {
    // M-151: marca indeferida/expirada (aparece "—") não vira nao_registrado sozinha ao salvar a janela.
    const { state: s, calls } = await page({ list: [marca({ inpi_status: 'expirado' })] })
    s.openEdit(s.items.value[0])
    s.form.value.usuario = 'outro'
    await s.saveModal()
    assert.equal('inpi_status' in patches(calls).at(-1).opts.body, false)
  }

  // buildBody puro: senha nas combinações; os campos que saíram nunca entram; INPI só quando mexido.
  {
    const { state: s } = await page()
    const f = { ...s.form.value, nome: 'X', senha: '' }
    const novo = s.buildBody(f, { editing: false, limpar: false, senhaSalva: null })
    for (const k of FORA) assert.equal(k in novo, false, `criar não manda ${k}`)
    assert.equal(novo.inpi_status, 'nao_registrado')
    assert.equal('senha' in novo, false)
    assert.equal('ativo' in novo, false)
    const edit = s.buildBody({ ...f, senha: 's', inpi_status: 'aguardando' }, { editing: true, limpar: true, senhaSalva: 's', inpiAntes: 'aguardando' })
    for (const k of FORA) assert.equal(k in edit, false, `editar não manda ${k}`)
    assert.equal('inpi_status' in edit, false, 'INPI igual ao de antes não vai')
    assert.equal('senha' in edit, false, 'senha igual à revelada não vai, mesmo com limpar marcado')
    assert.equal(edit.ativo, true)
    const troca = s.buildBody({ ...f, inpi_status: 'registrado' }, { editing: true, limpar: false, senhaSalva: null, inpiAntes: 'aguardando' })
    assert.equal(troca.inpi_status, 'registrado')
    const limpa = s.buildBody({ ...f, senha: '' }, { editing: true, limpar: true, senhaSalva: null })
    assert.equal(limpa.senha, null)
  }

  // Logo: miniatura com cache-buster; checagem de tamanho/tipo no cliente
  // ANTES do PUT; PUT multipart campo "file" na hora de escolher; DELETE
  // com confirm; "Nova marca" (sem id) não sobe nada.
  {
    const { state: s, calls, confirms } = await page()
    assert.equal(s.logoSrc({ id: 'm1', updated_at: '2026-09-15T10:00:00+00:00' }), '/api/marcas/m1/logo?v=2026-09-15T10%3A00%3A00%2B00%3A00')
    assert.equal(s.LOGO_MAX_BYTES, 1_048_576)
    assert.deepEqual(s.LOGO_TIPOS, ['image/png', 'image/jpeg', 'image/gif'], 'sem webp/svg — igual ao backend')
    assert.equal(s.LOGO_ACCEPT, 'image/png,image/jpeg,image/gif')
    assert.equal(s.checkLogoFile({ size: 1_048_576, type: 'image/png' }), null, 'exatamente 1 MB passa')
    assert.equal(s.checkLogoFile({ size: 1_048_577, type: 'image/png' }), 'Logo muito grande — envie uma imagem menor (até 1 MB; depois de reduzida precisa caber em 300 KB)')
    assert.equal(s.checkLogoFile({ size: 10, type: 'text/plain' }), apiError.MARCAS_ERROS.logo_tipo_invalido)
    assert.equal(s.checkLogoFile({ size: 10, type: 'image/svg+xml' }), apiError.MARCAS_ERROS.logo_tipo_invalido)
    assert.equal(s.checkLogoFile({ size: 10, type: '' }), null, 'tipo desconhecido: deixa o backend decidir pelos magic bytes')
    assert.equal(s.checkLogoFile({ size: 10, type: 'image/jpeg' }), null)
    assert.equal(s.checkLogoFile({ size: 10, type: 'image/gif' }), null)

    // Nova marca: sem id, nada sobe
    s.openNew()
    await s.uploadLogo(fakePng())
    assert.equal(logoCalls(calls).length, 0, 'sem marca salva não há PUT')
    s.closeModal()

    // Editar: arquivo grande barra no cliente
    const row = s.items.value[0]
    s.openEdit(row)
    await s.uploadLogo(fakePng(1_048_577))
    assert.equal(logoCalls(calls).length, 0, 'arquivo > 1 MB não vai pro servidor')
    assert.equal(s.logoErr.value, 'Logo muito grande — envie uma imagem menor (até 1 MB; depois de reduzida precisa caber em 300 KB)')
    assert.equal(s.logoBusy.value, false)

    // PUT multipart campo "file"; a linha e o modal passam a ter logo
    const file = fakePng(32)
    const up = s.uploadLogo(file)
    assert.equal(s.logoBusy.value, true, 'spinner enquanto sobe')
    await up
    assert.equal(s.logoBusy.value, false)
    assert.equal(s.logoErr.value, null)
    const put = logoCalls(calls).at(-1)
    assert.equal(put.url, '/api/marcas/m1/logo')
    assert.equal(put.opts.method, 'PUT')
    assert.ok(put.opts.body instanceof FormData, 'corpo é FormData (multipart)')
    assert.equal(put.opts.body.get('file'), file, 'campo "file"')
    assert.equal(row.has_logo, true, 'linha atualizada no lugar')
    assert.equal(s.modalEditing.value.has_logo, true, 'prévia do modal atualizada')
    assert.equal(s.modalEditing.value, row, 'modal e linha são o mesmo objeto')
    assert.equal(row.updated_at, 'v1', 'updated_at novo → miniatura fura o cache')
    assert.equal(row.has_senha, true, 'o resto da linha continua')

    // o <input type=file> passa pelo mesmo caminho e permite re-escolher o mesmo arquivo
    const input = { files: [fakePng(8)], value: 'C:\\fakepath\\logo.png' }
    s.onLogoChange({ target: input })
    await settle()
    assert.equal(input.value, '', 'input zerado após escolher')
    assert.equal(logoCalls(calls).length, 2)
    s.onLogoChange({ target: { files: [], value: '' } })
    await settle()
    assert.equal(logoCalls(calls).length, 2, 'cancelar o seletor não sobe nada')

    // Remover: confirm → DELETE /logo; linha sem logo
    await s.removeLogo()
    assert.match(confirms.at(-1), /Remover o logo/)
    const del = logoCalls(calls).at(-1)
    assert.equal(del.opts.method, 'DELETE')
    assert.equal(del.url, '/api/marcas/m1/logo')
    assert.equal(row.has_logo, false)
    assert.equal(s.modalEditing.value.has_logo, false)
    const n = logoCalls(calls).length
    await s.removeLogo()
    assert.equal(logoCalls(calls).length, n, 'sem logo não há DELETE')
    s.closeModal()
  }
  {
    const { state: s, calls, confirms } = await page({ list: [marca({ has_logo: true })], confirmAnswer: false })
    const row = s.items.value[0]
    s.openEdit(row)
    await s.removeLogo()
    assert.equal(confirms.length, 1)
    assert.equal(logoCalls(calls).length, 0, 'cancelar o confirm não remove')
    assert.equal(row.has_logo, true)
  }
  {
    // erro do backend (415 logo_tipo_invalido) vira mensagem pt-BR e o modal segue aberto
    const { state: s } = await page({ logoError: { data: { detail: { code: 'logo_tipo_invalido' } } } })
    s.openEdit(s.items.value[0])
    await s.uploadLogo(fakePng(8, 'image/gif', 'x.gif'))
    assert.equal(s.logoErr.value, apiError.MARCAS_ERROS.logo_tipo_invalido)
    assert.equal(s.showModal.value, true)
    assert.equal(s.logoBusy.value, false)
    assert.equal(s.items.value[0].has_logo, false)
  }

  // Datas e pills.
  {
    const { state: s } = await page()
    assert.equal(s.fmtDate('2034-07-04'), '04/07/2034')
    assert.equal(s.fmtDate(null), '—')
    const today = dateLib.isoToday()
    assert.equal(s.validadeVencida('2000-01-01'), true)
    assert.equal(s.validadeVencida(today), false)
    assert.equal(s.validadeClass('2000-01-01'), 'text-red-500 font-semibold')
    const soon = new Date(); soon.setDate(soon.getDate() + 30)
    const far = new Date(); far.setDate(far.getDate() + 200)
    assert.equal(s.validadeClass(dateLib.isoDateBrt(soon)), 'text-amber-500')
    assert.equal(s.validadeClass(dateLib.isoDateBrt(far)), '')
    assert.equal(s.validadeClass(null), 'text-muted-foreground')
    assert.ok(s.daysUntil(dateLib.isoDateBrt(soon)) >= 29 && s.daysUntil(dateLib.isoDateBrt(soon)) <= 31)
  }

  // Erro da API vira mensagem pt-BR (apiErrMsg + MARCAS_ERROS) e o modal
  // fica aberto com a senha ainda no campo (o usuário corrige e tenta de novo).
  {
    const { state: s } = await page({ postError: { data: { detail: { code: 'marca_slug_conflict' } } } })
    s.openNew()
    s.form.value.nome = 'Dup'
    s.form.value.senha = 'abc'
    await s.saveModal()
    assert.equal(s.saveErr.value, 'Já existe uma marca com esse nome')
    assert.equal(s.showModal.value, true)
    assert.equal(s.form.value.senha, 'abc')
    s.closeModal()
    assert.equal(s.form.value.senha, '')
  }
  {
    const e422 = { data: { detail: [{ loc: ['body', 'nome'], msg: 'Value error, nome_too_long' }] } }
    const { state: s } = await page({ postError: e422 })
    s.openNew()
    s.form.value.nome = 'x'
    await s.saveModal()
    assert.equal(s.saveErr.value, 'nome: Nome muito longo (máx. 128)')
  }

  console.log('PASS: SFC parse/compile; barra/letras/colunas (M-150); carga+busca (+classe M-152); senha (reveal/auto-hide/clear/copy); linha abre a janela (M-556); INPI (M-151); classes (M-152); ativo; lixeira/Inativar/Ativar das marcadas (M-556); modal POST/PATCH/limpar senha/INPI; buildBody; logo (check/PUT/DELETE); datas; erros')
}
run().catch((error) => { console.error(error); process.exitCode = 1 })
