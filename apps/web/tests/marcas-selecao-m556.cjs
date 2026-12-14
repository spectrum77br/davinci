// Run from apps/web: node tests/marcas-selecao-m556.cjs
// M-556 (Harry 06/12/2026, pedido do dono; regra 18): Cadastros › Marcas inclui, exclui e inativa
// como Estoque › Produtos, com a peça comum da M-550. A página DE VERDADE (pages/marcas.vue, o setup
// e o template compilados) montada num DOM do jsdom, com o topo de Cadastros e a barra, a caixinha
// e o resultado da peça de verdade; o servidor é de mentira (só dados FALSOS, nenhuma rede): ele
// confere como as rotas POST /api/marcas/excluir-varios, /inativar-varios e /ativar-varios
// (routers/marcas.py: o "só conferir" da lixeira conta as redes sociais e os padrões de e-mail; a
// marca que já saiu volta com a nota; inativar/ativar gravam fixo, "já estava inativa"/"já estava
// ativa"; a permissão de hoje de cada ação; até 1.000). Os testes do pedido que dá para cobrir sem
// a produção (TESTE-MARCA-A e B criadas e apagadas aqui; as 9 "reais" são de mentira):
//  (a) sem Ações; caixinhas; "9 marcas · 0 selecionadas"; Inativar e lixeira desligados;
//  (b) + Incluir cria A e B: 11; marcar A: "11 marcas · 1 selecionada"; trocar a busca limpa;
//  (c) a linha de A abre a janela do lápis; a caixinha, a Senha (••••), os menus do INPI e da
//      Classe e o botão Ativo não abrem; Enter na linha abre;
//  (d) A e B, Inativar: janela com os 2 nomes, "2 inativadas", vão para Inativas, 9, saem da
//      seleção; em Inativas, Ativar devolve as 2;
//  (e) a rede e o padrão de e-mail da A (no servidor de mentira); A e B, lixeira: as 2 com o
//      detalhe (o Excluir só liga com ele) e o aviso; apaga A, B, a rede e o padrão; 9;
//  (f) Selecionar todos marca as 9; o × limpa;
//  (g) no (d), B inativada em outra aba: A passa, B volta "já estava inativa", não é reativada e
//      sai da seleção; no (e), B excluída em outra aba: A sai, B volta com o motivo e sai;
//  e mais: a recusada segue marcada com o motivo; Atualizar e Inativas limpam; 1.001 marcadas não
//  vão; quem não tem a permissão de hoje (edit / delete) vê os botões desligados com a dica e o
//  servidor recusa.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos e componentes
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const slotSo = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() })
// Os menus do INPI e da Classe: o gatilho (o botão da célula) aparece; o menu, não (fora daqui).
const reka = {
  PopoverRoot: slotSo('PopoverRoot'),
  PopoverTrigger: slotSo('PopoverTrigger'),
  PopoverPortal: { name: 'PopoverPortal', setup: () => () => null },
  PopoverContent: slotSo('PopoverContent'),
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) throw new Error(`import inesperado: ${nome}`)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
function componente(rel) {
  const arq = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [])
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const PECAS = {
  CadastrosTopo: componente('../components/CadastrosTopo.vue'),
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue'),
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue'),
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue'),
}
const vazio = (nome) => ({ name: nome, setup: () => () => Vue.h('span', { 'data-stub': nome }) })
const Button = {
  name: 'Button',
  props: ['size', 'variant', 'disabled'],
  setup: (p, { slots }) => () => Vue.h('button', { type: 'button', disabled: p.disabled }, slots.default?.()),
}
const Input = {
  name: 'Input',
  props: ['modelValue'],
  emits: ['update:modelValue'],
  setup: (p, { emit, attrs }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }),
}
const Label = { name: 'Label', setup: (_, { slots }) => () => Vue.h('label', slots.default?.()) }
const NuxtLink = { name: 'NuxtLink', props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) }

// A página: o setup (com os globais do Nuxt passados à mão) e o template, compilados.
const arqPagina = path.join(__dirname, '../pages/marcas.vue')
const fontePagina = fs.readFileSync(arqPagina, 'utf8')
const pagina = (() => {
  const { descriptor, errors } = parse(fontePagina, { filename: arqPagina })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id: 'marcas-m556' })
  const tp = compileTemplate({
    source: descriptor.template.content,
    filename: arqPagina,
    id: 'marcas-m556',
    compilerOptions: { isTS: true, bindingMetadata: sc.bindings },
  })
  assert.deepEqual(tp.errors, [])
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
})()

// ---------------------------------------------------------------- o servidor de mentira
// As frases são as da rota (conferidas no código, abaixo).
const NOTA_NAO_ENCONTRADA = 'não encontrada (já tinha sido excluída)'
const MOTIVO_NAO_ENCONTRADA = 'Marca não encontrada (já tinha sido excluída).'
const MOTIVO_LIMITE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
const MOTIVO_FALHA = 'Não deu para concluir agora. Tente de novo.'
const erro = (status, detail) => Object.assign(new Error(String(status)), { status, data: { detail } })
const marca = (id, nome, extra = {}) => ({
  id, nome, slug: nome.toLowerCase().replace(/[^a-z0-9]+/g, '-'), inpi_status: 'aguardando', usuario: null, has_senha: true,
  email: null, dominio_br: null, dominio: null, dono_dominio: null, dominio_validade: null, classe: null, classes_inpi: [9],
  funcao: null, tipo: null, obs: null, ativo: true, sac_fone: null, sac_email: null, has_sac_senha: false,
  whatsapp_verificacao_status: 'nao_solicitado', whatsapp_verificacao_obs: null, company_id: null, empresa_razao_social: null,
  site: null, has_logo: false, created_at: '2026-12-01', updated_at: '2026-12-01', ...extra,
})
const quantos = (n, um, varios, nenhum) => (n ? `${n} ${n === 1 ? um : varios}` : nenhum)

function servidor({ perms = { view: true, edit: true, delete: true }, extras = 0 } = {}) {
  const marcas = Array.from({ length: 9 }, (_, i) => marca(`real-${i + 1}`, `Marca real ${i + 1}`))
  for (let i = 1; i <= extras; i++) marcas.push(marca(`x-${i}`, `Extra ${String(i).padStart(4, '0')}`))
  // As redes sociais e os padrões de e-mail de cada marca (o que a exclusão leva junto).
  const estado = { marcas, redes: [], padroes: [], calls: [], falhar: new Set(), antesDeResponder: null, seq: 0 }
  const precisa = (acao) => { if (!perms[acao]) throw erro(403, { code: 'forbidden', resource: 'marcas', action: acao }) }
  const levados = (id) => [
    quantos(estado.redes.filter((r) => r.marca_id === id).length, 'rede social', 'redes sociais', 'nenhuma rede social'),
    quantos(estado.padroes.filter((r) => r.marca_id === id).length, 'padrão de e-mail', 'padrões de e-mail', 'nenhum padrão de e-mail'),
  ].join(', ')
  const nomeDe = (id) => estado.marcas.find((m) => m.id === id)?.nome || id
  function lote(body, chave, fazer) {
    const ids = [...new Set(body.ids.map(String))]
    if (ids.length > 1000) {
      const recusados = ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE }))
      return body.so_conferir ? { detalhes: {}, recusados } : { [chave]: [], recusados, notas: [] }
    }
    const feitos = []
    const recusados = []
    const notas = []
    for (const id of ids) {
      if (estado.falhar.has(id)) { recusados.push({ id, nome: nomeDe(id), motivo: MOTIVO_FALHA }); continue }
      const nota = fazer(id)
      feitos.push(id)
      if (nota) notas.push({ id, nome: nomeDe(id), motivo: nota })
    }
    return { [chave]: feitos, recusados, notas }
  }
  function excluir(body) {
    precisa('delete')
    if (body.so_conferir) {
      const ids = body.ids.map(String)
      if (ids.length > 1000) return { detalhes: {}, recusados: ids.map((id) => ({ id, nome: id, motivo: MOTIVO_LIMITE })) }
      const detalhes = {}
      const recusados = []
      for (const id of ids) {
        if (estado.marcas.some((m) => m.id === id)) detalhes[id] = levados(id)
        else recusados.push({ id, nome: id, motivo: MOTIVO_NAO_ENCONTRADA })
      }
      return { detalhes, recusados }
    }
    return lote(body, 'excluidos', (id) => {
      if (!estado.marcas.some((m) => m.id === id)) return NOTA_NAO_ENCONTRADA
      estado.marcas = estado.marcas.filter((m) => m.id !== id)
      estado.redes = estado.redes.filter((r) => r.marca_id !== id) // FK CASCADE
      estado.padroes = estado.padroes.filter((r) => r.marca_id !== id)
      return null
    })
  }
  function gravarAtivo(body, ativo) {
    precisa('edit')
    if (body.so_conferir) throw erro(400, 'Esta tela não tem a conferência por item.')
    return lote(body, ativo ? 'ativados' : 'inativados', (id) => {
      const m = estado.marcas.find((x) => x.id === id)
      if (!m) return NOTA_NAO_ENCONTRADA
      if (m.ativo === ativo) return ativo ? 'já estava ativa' : 'já estava inativa'
      m.ativo = ativo
      return null
    })
  }
  const api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    estado.calls.push({ url, metodo, body: opts.body ? JSON.parse(JSON.stringify(opts.body)) : undefined })
    const [caminho, qs] = url.split('?')
    if (metodo === 'GET' && caminho === '/api/marcas') {
      const ativo = new URLSearchParams(qs).get('ativo') !== 'false'
      return estado.marcas.filter((m) => m.ativo === ativo).sort((a, b) => a.nome.localeCompare(b.nome)).map((m) => ({ ...m }))
    }
    if (metodo === 'POST' && caminho === '/api/marcas') {
      precisa('edit')
      const m = marca(`n-${++estado.seq}`, opts.body.nome, { has_senha: false, classes_inpi: [], inpi_status: opts.body.inpi_status })
      estado.marcas.push(m)
      return { ...m }
    }
    const fim = estado.antesDeResponder
    if (fim) { estado.antesDeResponder = null; await fim() }
    if (metodo === 'POST' && caminho === '/api/marcas/excluir-varios') return excluir(opts.body)
    if (metodo === 'POST' && caminho === '/api/marcas/inativar-varios') return gravarAtivo(opts.body, false)
    if (metodo === 'POST' && caminho === '/api/marcas/ativar-varios') return gravarAtivo(opts.body, true)
    const m = /^\/api\/marcas\/([^/]+)$/.exec(caminho)
    if (m && metodo === 'PATCH') {
      precisa('edit')
      const x = estado.marcas.find((y) => y.id === m[1])
      if (!x) throw erro(404, { code: 'marca_not_found' })
      Object.assign(x, opts.body)
      return { ...x }
    }
    throw erro(404, 'not_found')
  }
  return { estado, api }
}

const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar(opcoes = {}) {
  const srv = servidor(opcoes)
  const perms = opcoes.perms ?? { view: true, edit: true, delete: true }
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    watch: Vue.watch,
    nextTick: Vue.nextTick,
    onUnmounted: Vue.onUnmounted,
    definePageMeta: () => {},
    useApi: () => ({ api: srv.api }),
    useCan: (recurso, acao) => Vue.ref(recurso === 'marcas' && !!perms[acao]),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, pagina.codigo)(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const comp = { ...mod.exports.default, render: pagina.render }
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(comp) }) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  for (const n of ['RouteTabs', 'CadastrosSubAbas']) app.component(n, vazio(n))
  app.component('Button', Button)
  app.component('Input', Input)
  app.component('Label', Label)
  app.component('NuxtLink', NuxtLink)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (seletor, valor) => {
    const campo = typeof seletor === 'string' ? $(seletor) : seletor
    campo.value = valor
    campo.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
  }
  const linhaDe = (nome) => $(`tr[data-marca="${nome}"]`)
  const caixa = (nome) => linhaDe(nome)?.querySelector('input[data-selecionar]')
  const marcadas = () => [...el.querySelectorAll('tr[data-marca]')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => tr.dataset.marca)
  const linhas = () => [...el.querySelectorAll('tr[data-marca]')].map((tr) => tr.dataset.marca)
  const contador = () => texto($('[data-contador]')?.firstChild)
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const listaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') ?? [])].map(texto)
  const resultado = () => texto($('[data-aviso="resultado-selecao"] [data-texto="resultado"]'))
  const recusados = () => [...el.querySelectorAll('[data-aviso="resultado-selecao"] [data-lista-recusados] li')].map(texto)
  const notas = () => [...el.querySelectorAll('[data-aviso="resultado-selecao"] [data-lista-notas] li')].map(texto)
  const posts = (rota, so = null) => srv.estado.calls.filter((c) => c.url === `/api/marcas/${rota}` && (so === null || !!c.body.so_conferir === so))
  const leituras = () => srv.estado.calls.filter((c) => c.metodo === 'GET' && c.url.startsWith('/api/marcas?')).length
  const tituloModal = () => texto([...el.querySelectorAll('h2')].find((h) => /marca$/.test(texto(h))))
  const fecharModal = async () => {
    const b = [...el.querySelectorAll('button')].find((x) => texto(x) === 'cancelar')
    await clicar(b)
  }
  // + Incluir → a janela do "Nova marca" → Criar.
  const incluir = async (nome) => {
    await clicar('[data-acao="incluir"]')
    assert.equal(tituloModal(), 'Nova marca')
    await digitar('input[placeholder="poofy"]', nome)
    await clicar([...el.querySelectorAll('button')].find((x) => texto(x) === 'Criar'))
    assert.equal(tituloModal(), '', `${nome}: a janela fecha`)
  }
  return {
    el, $, clicar, digitar, linhaDe, caixa, marcadas, linhas, contador, janela, naJanela, listaJanela, resultado, recusados, notas,
    posts, leituras, tituloModal, fecharModal, incluir, srv,
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}
const A = 'TESTE-MARCA-A'
const B = 'TESTE-MARCA-B'
const REAIS = Array.from({ length: 9 }, (_, i) => `Marca real ${i + 1}`)

;(async () => {
  // ---------------------------------------------------------------- o código: a peça, não outra
  assert.match(fontePagina, /from '~\/composables\/useSelecaoLote'/, 'usa a peça da M-550')
  assert.match(fontePagina, /singular: 'marca',\s*plural: 'marcas',\s*genero: 'a',/)
  assert.match(fontePagina, /limparAo: \[search, showInativas\],/, 'a busca e Inativas limpam')
  assert.doesNotMatch(fontePagina, /guardarEntrePaginas/, 'não guarda seleção')
  assert.match(fontePagina, /excluir: \{\s*pode: canDelete,/, 'a lixeira: a permissão de hoje (delete)')
  assert.match(fontePagina, /chave: 'inativar',\s*rotulo: 'Inativar',\s*pode: canEdit,/, 'Inativar: a de hoje (edit)')
  assert.match(fontePagina, /chave: 'ativar',\s*rotulo: 'Ativar',\s*pode: canEdit,/)
  assert.match(fontePagina, /extras: \(\) => \(showInativas\.value \? \[acaoAtivar\] : \[acaoInativar\]\),/, 'em Inativas, Ativar')
  assert.doesNotMatch(fontePagina, /function remove\(|confirm\(`Excluir a marca|data-acao="nova-marca"|<Pencil|startEdit|commitEdit/, 'saíram o lápis, a lixeira de uma, o + Nova marca e a edição na célula')
  assert.doesNotMatch(fontePagina.replace(/\/\/.*$/gm, '').replace(/<!--[\s\S]*?-->/g, ''), /bling/i, 'sem citar o sistema de fora')
  // A rota de verdade: as frases do dublê são as dela; a mesma URL nos dois modos, com o LoteIn.
  const router = ler('../../api/app/routers/marcas.py')
  for (const frase of [NOTA_NAO_ENCONTRADA, MOTIVO_NAO_ENCONTRADA, 'já estava inativa', 'já estava ativa', '"rede social", "redes sociais", "nenhuma rede social"', '"padrão de e-mail", "padrões de e-mail", "nenhum padrão de e-mail"']) {
    assert.ok(router.includes(frase), `a rota diz: ${frase}`)
  }
  assert.match(router, /@router\.post\("\/excluir-varios"\)\s*async def excluir_varias_marcas\(\s*body: LoteIn,[\s\S]*?Depends\(_delete\)/)
  assert.match(router, /@router\.post\("\/inativar-varios"\)\s*async def inativar_varias_marcas\(\s*body: LoteIn,[\s\S]*?Depends\(_edit\)/)
  assert.match(router, /@router\.post\("\/ativar-varios"\)\s*async def ativar_varias_marcas\(\s*body: LoteIn,[\s\S]*?Depends\(_edit\)/)

  // ---------------------------------------------------------------- (a) sem Ações, as caixinhas, o contador
  {
    const t = await montar()
    const cab = [...t.el.querySelectorAll('thead th')].map(texto)
    // M-857 (13/12/2026): as colunas da Marcas x sites (Logo, Atendimento, Fone / WhatsApp, Login, E-mail e
    // Domínio em lista); a caixinha continua na frente.
    assert.deepEqual(cab, ['', 'Logo', 'Marca', 'Atendimento', 'Fone / WhatsApp', 'INPI', 'Classe', 'Usuário', 'Senha', 'Login', 'E-mail', 'Domínio', 'Dono', 'Validade domínio', 'Ativo'], 'sem Ações; a caixinha na frente; as colunas da M-857')
    assert.equal(t.$('thead th').getAttribute('aria-label'), 'Seleção')
    assert.equal(t.el.querySelectorAll('[data-icone="Pencil"]').length, 0, 'sem lápis')
    assert.equal(t.el.querySelectorAll('tbody [data-icone="Trash2"]').length, 0, 'sem a lixeira de cada marca')
    assert.equal(t.el.querySelectorAll('tbody [title^="Excluir"], tbody [title^="Editar"]').length, 0)
    assert.deepEqual(t.linhas(), REAIS)
    assert.equal(t.el.querySelectorAll('tr[data-marca] td[data-coluna="selecao"] input[data-selecionar]').length, 9, 'caixinha nas 9')
    assert.equal(t.contador(), '9 marcas · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem marcadas, sem "×"')
    assert.ok(t.$('[data-acao="extra-inativar"]').disabled, 'Inativar desligado')
    assert.equal(texto(t.$('[data-acao="extra-inativar"]')), 'Inativar')
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled, 'lixeira desligada')
    // A barra: busca | Inativas | Atualizar | + Incluir e, à direita, Selecionar todos | Inativar | lixeira | contador.
    const barra = t.$('[data-cadastros-barra]')
    const pecas = [...barra.querySelectorAll('[data-acao], [data-campo="busca"]')].map((b) => b.dataset.acao || 'busca')
    assert.deepEqual(pecas, ['busca', 'inativas', 'atualizar', 'incluir', 'selecionar-todos', 'extra-inativar', 'excluir-selecionados'])
    assert.ok(barra.querySelector('[data-contador]'), 'o contador na barra')
    assert.equal(t.$('[data-acao="nova-marca"]'), null, 'o + Nova marca sai')
    const inc = t.$('[data-acao="incluir"]')
    assert.equal(texto(inc), 'Incluir')
    assert.doesNotMatch(inc.className, /btn-primary/, '+ Incluir branco')
    assert.match(t.$('[data-acao="atualizar"]').className, /btn-primary/, 'Atualizar como antes')
    // NÃO MUDA: senha escondida, INPI e Classe com o menu, o botão Ativo.
    const l1 = t.linhaDe('Marca real 1')
    assert.match(texto(l1.querySelector('[data-coluna="senha"]')), /^•+$/, 'a senha segue escondida')
    assert.equal(texto(l1.querySelector('[data-acao="inpi"]')), 'Aguardando')
    assert.equal(texto(l1.querySelector('[data-acao="classes"]')), '9')
    assert.equal(texto(l1.querySelector('[data-coluna="ativo"] button')), 'ativa')
    t.fechar()
  }

  // ---------------------------------------------------------------- (b) + Incluir cria A e B; a busca limpa
  {
    const t = await montar()
    await t.incluir(A)
    await t.incluir(B)
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'POST' && c.url === '/api/marcas').map((c) => c.body.nome), [A, B])
    assert.equal(t.contador(), '11 marcas · 0 selecionadas')
    await t.clicar(t.caixa(A))
    assert.equal(t.contador(), '11 marcas · 1 selecionada')
    assert.ok(t.$('[data-acao="limpar-selecao"]'), 'com marcada, o "×"')
    assert.ok(!t.$('[data-acao="extra-inativar"]').disabled && !t.$('[data-acao="excluir-selecionados"]').disabled, 'com marcada, ligados')
    // Trocar a busca limpa (o total segue a busca).
    await t.digitar('[data-campo="busca"]', 'teste-marca')
    assert.deepEqual(t.linhas(), [A, B])
    assert.equal(t.contador(), '2 marcas · 0 selecionadas', 'o total com a busca; a seleção limpa')
    await t.clicar(t.caixa(B))
    await t.digitar('[data-campo="busca"]', '')
    assert.equal(t.contador(), '11 marcas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    t.fechar()
  }

  // ---------------------------------------------------------------- (c) a linha abre a janela do lápis
  {
    const t = await montar()
    await t.incluir(A)
    const la = () => t.linhaDe(A)
    await t.clicar(la().querySelector('[data-coluna="nome"]'))
    assert.equal(t.tituloModal(), 'Editar marca', 'clicar na Marca abre a janela do lápis')
    assert.equal(t.$('input[placeholder="poofy"]').value, A)
    await t.fecharModal()
    await t.clicar(la().querySelector('[data-coluna="dono_dominio"]'))
    assert.equal(t.tituloModal(), 'Editar marca', 'e no Dono (sem editar na célula)')
    assert.equal(la().querySelector('[data-coluna="dono_dominio"] input'), null, 'nenhum campo na célula')
    await t.fecharModal()
    // A caixinha, a Senha, os menus do INPI e da Classe e o botão Ativo não abrem.
    await t.clicar(t.caixa(A))
    assert.equal(t.tituloModal(), '', 'a caixinha só marca')
    assert.deepEqual(t.marcadas(), [A])
    await t.clicar(t.caixa(A))
    await t.clicar(t.linhaDe('Marca real 1').querySelector('[data-coluna="senha"]'))
    assert.equal(t.tituloModal(), '', 'a Senha (••••) não abre')
    await t.clicar(la().querySelector('[data-acao="inpi"]'))
    await t.clicar(la().querySelector('[data-acao="classes"]'))
    assert.equal(t.tituloModal(), '', 'os menus do INPI e da Classe não abrem a janela')
    // Enter na linha abre.
    la().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
    assert.equal(t.tituloModal(), 'Editar marca', 'Enter na linha abre')
    // Salvar pela janela grava como antes (PATCH só do que a janela manda).
    await t.digitar(t.el.querySelector('input[placeholder="omar, jessica…"]'), 'teste')
    await t.clicar([...t.el.querySelectorAll('button')].find((x) => texto(x) === 'Salvar'))
    const patch = t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').at(-1)
    assert.equal(patch.url, '/api/marcas/n-1')
    assert.equal(patch.body.dono_dominio, 'teste')
    assert.equal(t.tituloModal(), '')
    // O botão Ativo da linha segue fazendo o de hoje, sem abrir a janela.
    await t.clicar(la().querySelector('[data-coluna="ativo"] button'))
    assert.equal(t.tituloModal(), '')
    assert.deepEqual(t.srv.estado.calls.filter((c) => c.metodo === 'PATCH').at(-1), { url: '/api/marcas/n-1', metodo: 'PATCH', body: { ativo: false } })
    assert.equal(t.linhaDe(A), null, 'inativada sai das Ativas, como hoje')
    t.fechar()
  }

  // ---------------------------------------------------------------- (d) Inativar A e B; Ativar em Inativas
  {
    const t = await montar()
    await t.incluir(A)
    await t.incluir(B)
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    assert.equal(t.contador(), '11 marcas · 2 selecionadas')
    await t.clicar('[data-acao="extra-inativar"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Inativar selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Inativar as 2 marcas marcadas?')
    assert.deepEqual(t.listaJanela(), [A, B], 'os 2 nomes')
    assert.equal(t.naJanela('[data-aviso="irreversivel"]'), null, 'sem o aviso da lixeira')
    assert.equal(t.posts('inativar-varios').length, 0, 'nada vai antes de confirmar (sem consulta)')
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Inativar')
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts('inativar-varios').map((c) => c.body), [{ ids: ['n-1', 'n-2'], confirmados: [], vistos: {} }])
    assert.equal(t.resultado(), '2 inativadas.')
    assert.equal(t.leituras(), antes + 1, 'relê')
    assert.deepEqual(t.linhas(), REAIS, 'vão para Inativas')
    assert.equal(t.contador(), '9 marcas · 0 selecionadas', 'saem da seleção')
    assert.ok(t.srv.estado.marcas.filter((m) => m.nome.startsWith('TESTE')).every((m) => m.ativo === false))
    // Em Inativas: só as inativas; o extra é Ativar; a troca limpa.
    await t.clicar(t.caixa('Marca real 1'))
    await t.clicar('[data-acao="inativas"]')
    assert.deepEqual(t.linhas(), [A, B])
    assert.equal(t.contador(), '2 marcas · 0 selecionadas', 'trocar para Inativas limpa')
    assert.equal(t.$('[data-acao="extra-inativar"]'), null)
    assert.equal(texto(t.$('[data-acao="extra-ativar"]')), 'Ativar')
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="extra-ativar"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Ativar as 2 marcas marcadas?')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '2 ativadas.')
    assert.deepEqual(t.linhas(), [])
    await t.clicar('[data-acao="inativas"]')
    assert.equal(t.contador(), '11 marcas · 0 selecionadas', 'de volta às Ativas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (e) a lixeira: detalhe, aviso, Excluir
  {
    const t = await montar()
    await t.incluir(A)
    await t.incluir(B)
    // A rede "@teste-marca-a" e o padrão de e-mail da A (no servidor de mentira).
    t.srv.estado.redes.push({ marca_id: 'n-1', conta: 'teste-marca-a' })
    t.srv.estado.padroes.push({ marca_id: 'n-1', tipo: 'sac' })
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    // A janela: o detalhe de cada uma vem do servidor (o "só conferir"); o Excluir só liga depois.
    let solta
    t.srv.estado.antesDeResponder = () => new Promise((r) => { solta = r })
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 marcas marcadas?')
    assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled, 'Excluir desligado até o detalhe chegar')
    assert.ok(t.naJanela('[data-aviso="detalhe-carregando"]'))
    solta()
    await esperar()
    assert.deepEqual(t.listaJanela(), [`${A} — 1 rede social, 1 padrão de e-mail`, `${B} — nenhuma rede social, nenhum padrão de e-mail`])
    assert.equal(texto(t.naJanela('[data-aviso="irreversivel"]')), 'Irreversível: apaga as marcas, as redes sociais (com usuário e senha) e os padrões de e-mail delas. Para guardar os dados, use Inativar.')
    assert.equal(texto(t.naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.ok(!t.naJanela('[data-acao="confirmar-selecao"]').disabled)
    assert.deepEqual(t.posts('excluir-varios').map((c) => c.body), [{ ids: ['n-1', 'n-2'], so_conferir: true }], 'a janela só consulta')
    // Cancelar não apaga nada.
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.posts('excluir-varios', false).length, 0, 'Cancelar não manda nada')
    assert.deepEqual(t.marcadas(), [A, B])
    // Uma só: a pergunta de hoje e o aviso no singular.
    await t.clicar(t.caixa(B))
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), `Excluir a marca "${A}"?`)
    assert.equal(texto(t.naJanela('[data-aviso="irreversivel"]')), 'Irreversível: apaga a marca, as redes sociais (com usuário e senha) e os padrões de e-mail dela. Para guardar os dados, use Inativar.')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    await t.clicar(t.caixa(B))
    await t.clicar('[data-acao="excluir-selecionados"]')
    const antes = t.leituras()
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(t.posts('excluir-varios', false).map((c) => c.body), [{
      ids: ['n-1', 'n-2'],
      confirmados: ['n-1', 'n-2'],
      vistos: { 'n-1': '1 rede social, 1 padrão de e-mail', 'n-2': 'nenhuma rede social, nenhum padrão de e-mail' },
    }])
    assert.equal(t.resultado(), '2 excluídas.')
    assert.equal(t.leituras(), antes + 1, 'relê')
    assert.deepEqual(t.linhas(), REAIS)
    assert.equal(t.contador(), '9 marcas · 0 selecionadas')
    assert.deepEqual([t.srv.estado.redes, t.srv.estado.padroes], [[], []], 'a rede e o padrão foram junto')
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo === 'DELETE').length, 0, 'nenhum DELETE de uma por uma')
    t.fechar()
  }

  // ---------------------------------------------------------------- (f) Selecionar todos; × limpa; Atualizar limpa
  {
    const t = await montar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '9 marcas · 9 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '9 marcas · 0 selecionadas', 'o × limpa')
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo !== 'GET').length, 0, 'nada foi ao servidor')
    await t.clicar(t.caixa('Marca real 3'))
    const antes = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.leituras(), antes + 1, 'o Atualizar relê')
    assert.equal(t.contador(), '9 marcas · 0 selecionadas', 'e limpa a seleção')
    t.fechar()
  }

  // ---------------------------------------------------------------- (g) outra aba no meio
  {
    const t = await montar()
    await t.incluir(A)
    await t.incluir(B)
    // Inativar: B inativada em outra aba antes do Inativar.
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    await t.clicar('[data-acao="extra-inativar"]')
    t.srv.estado.marcas.find((m) => m.id === 'n-2').ativo = false
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '2 inativadas.')
    assert.deepEqual(t.notas(), [`${B}: já estava inativa`])
    assert.deepEqual(t.recusados(), [])
    assert.equal(t.contador(), '9 marcas · 0 selecionadas', 'B sai da seleção')
    assert.equal(t.srv.estado.marcas.find((m) => m.id === 'n-2').ativo, false, 'B não é reativada')
    // Excluir (em Inativas): B excluída em outra aba depois de abrir a janela.
    await t.clicar('[data-acao="inativas"]')
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar('[data-acao="excluir-selecionados"]')
    assert.deepEqual(t.listaJanela(), [`${A} — nenhuma rede social, nenhum padrão de e-mail`, `${B} — nenhuma rede social, nenhum padrão de e-mail`])
    t.srv.estado.marcas = t.srv.estado.marcas.filter((m) => m.id !== 'n-2')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '2 excluídas.')
    assert.deepEqual(t.notas(), [`${B}: ${NOTA_NAO_ENCONTRADA}`], 'B volta com o motivo')
    assert.deepEqual(t.linhas(), [])
    assert.equal(t.contador(), '0 marcas · 0 selecionadas', 'e sai da seleção')
    t.fechar()
  }

  // ---------------------------------------------------------------- a recusada segue marcada
  {
    const t = await montar()
    await t.incluir(A)
    await t.incluir(B)
    t.srv.estado.falhar.add('n-1')
    await t.clicar(t.caixa(A))
    await t.clicar(t.caixa(B))
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusados(), [`${A}: ${MOTIVO_FALHA}`])
    assert.deepEqual(t.marcadas(), [A], 'a recusada segue marcada')
    assert.equal(t.contador(), '10 marcas · 1 selecionada')
    // Inativar também: a recusada fica marcada e ativa.
    await t.clicar('[data-acao="extra-inativar"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '0 inativadas; 1 recusada:')
    assert.deepEqual(t.marcadas(), [A])
    // Sem a falha de teste, sai (limpeza: nada "TESTE" fica).
    t.srv.estado.falhar.clear()
    await t.clicar('[data-acao="excluir-selecionados"]')
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(t.resultado(), '1 excluída.')
    assert.ok(!t.srv.estado.marcas.some((m) => m.nome.startsWith('TESTE')))
    t.fechar()
  }

  // ---------------------------------------------------------------- 1.001 marcadas
  {
    const t = await montar({ extras: 992 })
    assert.equal(t.contador(), '1.001 marcas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 marcas · 1.001 selecionadas')
    for (const acao of ['excluir-selecionados', 'extra-inativar']) {
      await t.clicar(`[data-acao="${acao}"]`)
      assert.equal(texto(t.naJanela('[data-aviso="limite"]')), MOTIVO_LIMITE)
      assert.ok(t.naJanela('[data-acao="confirmar-selecao"]').disabled)
      await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    }
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo === 'POST').length, 0, 'nem a consulta')
    t.fechar()
  }

  // ---------------------------------------------------------------- as permissões de hoje, separadas
  {
    // Só ver: sem + Incluir; tudo desligado com a dica; a linha não abre.
    const t = await montar({ perms: { view: true, edit: false, delete: false } })
    assert.equal(t.contador(), '9 marcas · 0 selecionadas', 'vê a tela como hoje')
    assert.equal(t.$('[data-acao="incluir"]'), null, 'sem + Incluir (como o + Nova marca)')
    assert.ok(t.$('[data-acao="selecionar-todos"]').disabled)
    assert.ok([...t.el.querySelectorAll('input[data-selecionar]')].every((i) => i.disabled), 'caixinhas desligadas')
    assert.equal(t.$('[data-caixa-selecao]').title, 'Sem permissão')
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Sem permissão')
    assert.equal(t.$('[data-acao="extra-inativar"]').title, 'Sem permissão')
    await t.clicar(t.caixa('Marca real 1'))
    assert.deepEqual(t.marcadas(), [])
    await t.clicar(t.linhaDe('Marca real 1').querySelector('[data-coluna="nome"]'))
    assert.equal(t.tituloModal(), '', 'a linha não abre')
    assert.equal(t.linhaDe('Marca real 1').getAttribute('tabindex'), null)
    assert.equal(t.srv.estado.calls.filter((c) => c.metodo !== 'GET').length, 0, 'nada vai ao servidor')
    for (const rota of ['excluir-varios', 'inativar-varios', 'ativar-varios']) {
      await assert.rejects(t.srv.api(`/api/marcas/${rota}`, { method: 'POST', body: { ids: ['real-1'] } }), (e) => e.status === 403, rota)
    }
    t.fechar()
  }
  {
    // Editar sem excluir: Inativar liga; a lixeira não, com a dica.
    const t = await montar({ perms: { view: true, edit: true, delete: false } })
    await t.clicar(t.caixa('Marca real 1'))
    assert.ok(!t.$('[data-acao="extra-inativar"]').disabled)
    assert.ok(t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.equal(t.$('[data-acao="excluir-selecionados"]').title, 'Sem permissão')
    assert.ok(t.$('[data-acao="incluir"]'))
    t.fechar()
  }
  {
    // Excluir sem editar: a lixeira liga; Inativar não; sem + Incluir; a linha não abre.
    const t = await montar({ perms: { view: true, edit: false, delete: true } })
    await t.clicar(t.caixa('Marca real 1'))
    assert.deepEqual(t.marcadas(), ['Marca real 1'])
    assert.ok(!t.$('[data-acao="excluir-selecionados"]').disabled)
    assert.ok(t.$('[data-acao="extra-inativar"]').disabled)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    await t.clicar(t.linhaDe('Marca real 1').querySelector('[data-coluna="nome"]'))
    assert.equal(t.tituloModal(), '')
    await t.clicar('[data-acao="limpar-selecao"]')
    t.fechar()
  }
  console.log('marcas-selecao-m556: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
