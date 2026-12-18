// Run from apps/web: node tests/juridico-selecao-lote.cjs
// M-567 (06/12/2026, pedido do dono, regra 18): Ouvidoria › Jurídico — incluir e excluir como no
// Estoque, pela peça comum da M-550: caixinha na frente de cada linha (e a célula vazia na linha
// dos grupos); "+ Incluir" branco depois do Atualizar, no lugar do "novo processo" (abre o mesmo
// formulário); à direita dos filtros, Selecionar todos | lixeira | "12 processos · 0 selecionados"
// ×. A lixeira abre "Excluir selecionados" com "Apagar estes processos do painel? Não dá pra
// desfazer." e cada marcado pelo Nº (sem nº: Pedido / Ref.) com a Origem do servidor; o ligado a
// caso ou chamado mostra "será recusado" e volta recusado (segue marcado). O "apagar processo" saiu
// da janela do processo.
//
// Monta o JuridicoPainel.vue DE VERDADE num DOM do jsdom (com a peça de verdade) e um servidor dublê
// (nenhum dado real, nada de rede: o fetch do Diário recusa). Os testes do pedido:
//  (a) sem marcadas: lixeira desligada, "12 processos · 0 selecionados";
//  (b) + Incluir: cria 2 Manual, Pedido / Ref. TESTE-JUR-1 e TESTE-JUR-2, Nº vazio: "14 processos",
//      Manual 3, Aguardando nº 2;
//  (c) marcar os 2: "14 processos · 2 selecionados"; × limpa;
//  (d) marcar os 2, lixeira: a frase e os 2 por Pedido / Ref., sem "será recusado"; Excluir: "2
//      excluídos", 12 processos, Manual 1, Aguardando nº 0 (só os 2 foram ao servidor);
//  (e) 1 manual + 1 Logística à mão + 1 de caso + 1 de chamado: "será recusado" nos 2 ligados; saem
//      os 2 primeiros, os outros voltam recusados com o motivo, ficam e seguem marcados;
//  (f) aba Manual, Selecionar todos: "1 processo · 1 selecionado" e × limpa;
//  (g) com marcadas, trocar aba, chip, filtro, busca ou Atualizar limpa; a linha abre o painel sem
//      "apagar processo"; a caixinha não abre; rodapé com "+ Incluir";
//  (h) sem a de excluir da Denúncia: caixinhas, Selecionar todos e lixeira desligados com a dica (o
//      servidor que recusa no meio: "Sem permissão." e seguem marcados); sem a de editar: + Incluir
//      desligado;
//  e o limite: 1.001 marcados, a janela avisa e o Excluir não liga.
// M-1085 (17/12/2026): Pedido / Ref. com o nº da plataforma, dica e placeholders sem "Bling" e a
// busca pelos dois números (pedido_antigo do servidor, que não aparece).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/ouvidoria/juridico' })
for (const nome of ['window', 'document', 'navigator', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
// Nada de rede: o Diário (DJEN) é buscado pelo navegador no Atualizar.
let fetches = 0
globalThis.fetch = async () => { fetches++; throw new Error('sem rede no teste') }
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// O mundo de cada montagem (o usuário e o servidor dublê): as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  useApi: () => ({ api: (...a) => G.api(...a) }),
  useCan: (r, a) => Vue.computed(() => G.user?.role === 'admin' || G.user?.permissions?.[r]?.[a] === true),
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte, descriptor }
}
const { comp: Painel, fonte: fontePainel, descriptor: descPainel } = componente('../components/JuridicoPainel.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
const STUBS = { SelecaoLoteBarra: Barra, SelecaoLoteCaixa: Caixa, SelecaoLoteResultado: Resultado }

// ---------------------------------------------------------------- o servidor dublê
const MOTIVO = 'esse processo veio de um caso/chamado e voltaria sozinho; não dá pra apagar'
const ORIGEM = { denuncia: 'Denúncia', logistica: 'Logística', manual: 'Manual' }
function processo(id, o = {}) {
  return {
    id, origem: 'manual', denuncia_caso_id: null, caso_codigo: null, chamado_id: null, pedido: null,
    encaminhado_em: '2026-11-20', numero: `TESTE-NUM-${id}`, lado: 'autor', autor: 'Autor de teste', autor_obs: null,
    reu: 'Réu de teste', reu_obs: null, advogado: 'Advogado de teste', advogado_escritorio: null, assunto: 'Teste',
    situacao: 'em_andamento', vara: null, valor_causa: null, jusbrasil_link: null, jusbrasil_tentado_em: null,
    jusbrasil_erro: null, observacao: null, ultima_mov: null, criado_por: 'teste', atualizado_por: null, atualizado_em: null,
    ...o,
  }
}
// Como a produção (só para os números): 11 da Denúncia (ligados a caso) e 1 Manual, todos com nº e
// em andamento. `extras`: mais processos de teste.
function mundo({ user, extras = [], semCasos = false } = {}) {
  const w = {
    user,
    processos: [
      ...(semCasos ? [] : Array.from({ length: 11 }, (_, i) => processo(100 + i, {
        origem: 'denuncia', denuncia_caso_id: 900 + i, caso_codigo: `Caso 9${String(i).padStart(2, '0')}`,
      }))),
      processo(200, { origem: 'manual', pedido: 'TESTE-REF-0' }),
      ...extras,
    ],
    proximo: 500,
    chamadas: [], // [método, url, corpo]
    lotes: [], // os ids de cada lote (sem o só conferir)
    conferidos: [], // os ids de cada só conferir
    tirarPermissao: false, // o servidor passa a recusar (a permissão saiu no meio)
  }
  const pode = (r, a) => (w.tirarPermissao ? false : user.role === 'admin' || user.permissions?.[r]?.[a] === true)
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const ref = (p) => p.numero || (p.denuncia_caso_id ? p.caso_codigo || 'caso' : '') || p.pedido || 'sem nº nem Pedido / Ref.'
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body])
    await new Promise((r) => setTimeout(r, 0))
    if (url === '/api/juridico/processos' && metodo === 'GET') {
      return { hoje: '2026-12-06', itens: w.processos.map((p) => ({ ...p })), diario: { mac_mini: null, navegador: null, jusbrasil: null }, pedido: null }
    }
    if (url === '/api/juridico/processos' && metodo === 'POST') {
      if (!pode('denuncia', 'edit')) throw recusa(403, { code: 'forbidden' })
      const b = opts.body
      const numero = (b.numero || '').trim() || null
      const p = processo(w.proximo++, {
        origem: b.origem, pedido: (b.pedido || '').trim() || null, numero, lado: b.lado,
        autor: b.autor || null, reu: b.reu || null, advogado: b.advogado || null, assunto: b.assunto || null,
        encaminhado_em: b.encaminhado_em, situacao: numero ? 'em_andamento' : 'aguardando_numero',
      })
      w.processos.unshift(p)
      return { ok: true, processo: { ...p } }
    }
    if (url === '/api/juridico/processos/excluir-varios' && metodo === 'POST') {
      if (!pode('denuncia', 'delete')) throw recusa(403, { code: 'forbidden', resource: 'denuncia', action: 'delete' })
      const b = opts.body
      const achar = (id) => w.processos.find((p) => String(p.id) === String(id))
      if (b.so_conferir) {
        w.conferidos.push([...b.ids])
        const detalhes = {}
        const recusados = []
        for (const id of b.ids) {
          const p = achar(id)
          if (!p) { recusados.push({ id, nome: id, motivo: 'Processo não encontrado (já tinha saído?).' }); continue }
          const o = ORIGEM[p.origem]
          detalhes[id] = p.denuncia_caso_id ? `${o} · será recusado: veio de um caso e voltaria sozinho`
            : p.chamado_id ? `${o} · será recusado: veio de um chamado e voltaria sozinho` : o
        }
        return { detalhes, recusados }
      }
      w.lotes.push([...b.ids])
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const p = achar(id)
        if (!p) recusados.push({ id, nome: id, motivo: 'Processo não encontrado (já tinha saído?).' })
        else if (p.denuncia_caso_id || p.chamado_id) recusados.push({ id, nome: ref(p), motivo: MOTIVO })
        else {
          w.processos = w.processos.filter((x) => x !== p)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const m = /^\/api\/juridico\/processos\/(\d+)$/.exec(url)
    if (m && metodo === 'GET') {
      const p = w.processos.find((x) => x.id === Number(m[1]))
      if (!p) throw recusa(404, { code: 'juridico_processo_nao_encontrado' })
      return { ...p, movimentacoes: [], documentos: { pasta: null, pasta_url: null, dossie_url: null } }
    }
    if (m && metodo === 'DELETE') throw new Error('a tela não apaga mais um por um')
    if (url === '/api/juridico/atualizar' && metodo === 'POST') return { pedido: null, motivo: 'recente' }
    if (url === '/api/juridico/leituras' && metodo === 'POST') return { ok: true }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async () => {
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null

async function montar(w) {
  G = w
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Painel) })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(STUBS)) app.component(n, c)
  app.mount(el)
  await esperar()
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linha = (id) => $(`tbody tr[data-processo="${id}"]`)
  const caixa = (id) => linha(id)?.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const linhas = () => $$('tbody tr[data-processo]').map((tr) => Number(tr.getAttribute('data-processo')))
  const marcados = () => $$('tbody tr[data-processo]').filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => Number(tr.getAttribute('data-processo')))
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const todos = () => $('[data-acao="selecionar-todos"]')
  const aba = (nome) => $$('.abas-padrao button').find((b) => texto(b).startsWith(nome))
  const contagemAba = (nome) => Number(texto(aba(nome)).split(' ').pop())
  const chip = (rotulo) => $$('.grid button').find((b) => texto(b.querySelector('span')) === rotulo)
  const valorChip = (rotulo) => Number(texto(chip(rotulo).querySelectorAll('span')[1]))
  const mudar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event(no.tagName === 'SELECT' ? 'change' : 'input'))
    await esperar()
  }
  return {
    el, $, $$, clicar, linha, caixa, linhas, marcados, contador, lixeira, todos, aba, contagemAba, chip, valorChip, mudar,
    // O título da janela do processo ("Processo · réu") ou do formulário ("Novo processo").
    janelaProcesso: () => {
      const t = [...el.querySelectorAll('.fixed.inset-0 span')].map(texto).find((x) => x === 'Novo processo' || x === 'Processo' || x.startsWith('Processo ·'))
      return t ? (t === 'Novo processo' ? t : 'Processo') : null
    },
    fechar: () => { app.unmount(); el.remove() },
  }
}
const marcar = async (t, ids) => { for (const id of ids) await t.clicar(t.caixa(id)) }

const ADMIN = { id: 'u1', role: 'admin', email: 'teste@x', permissions: {} }
const EQUIPE = { id: 'u2', role: 'user', email: 'equipe@x', permissions: { denuncia: { view: true, edit: true, delete: true } } }
const SEM_EXCLUIR = { id: 'u3', role: 'user', email: 'equipe2@x', permissions: { denuncia: { view: true, edit: true, delete: false } } }
const SO_VE = { id: 'u4', role: 'user', email: 'equipe3@x', permissions: { denuncia: { view: true } } }

// + Incluir → o formulário de hoje → criar (Origem Manual, Pedido / Ref., Nº vazio).
async function incluir(t, pedido) {
  await t.clicar('[data-acao="incluir"]')
  assert.equal(t.janelaProcesso(), 'Novo processo', 'abre o formulário do "novo processo"')
  const form = document.querySelector('.fixed.inset-0')
  const [origem] = form.querySelectorAll('select')
  assert.equal(origem.value, 'manual', 'Origem Manual')
  const campo = (ph) => [...form.querySelectorAll('input')].find((i) => (i.getAttribute('placeholder') || '').includes(ph))
  await t.mudar(campo('nº de referência'), pedido)
  assert.equal(campo('aguardando nº').value, '', 'Nº vazio')
  await t.clicar([...form.querySelectorAll('button')].find((b) => texto(b) === 'criar'))
  // criar abre o processo criado (como hoje): fecha a janela
  await t.clicar(document.querySelector('.fixed.inset-0 [title="fechar (Esc)"]'))
  assert.equal(t.janelaProcesso(), null)
}

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  assert.doesNotMatch(fontePainel, /apagarProcesso|podeApagarAberto|apagar processo<|Trash2/, 'o "apagar processo" saiu da janela')
  assert.doesNotMatch(fontePainel, /novo processo<\/|"\+ novo processo"/, 'o "novo processo" virou "+ Incluir"')
  assert.match(fontePainel, /<SelecaoLoteCaixa :selecao="selecao" :item="p" \/>/)
  // Os textos novos não citam o sistema de fora (os de hoje do formulário ficam como estão).
  const novos = fontePainel.split('\n').filter((l) => /M-567|Incluir|selecao|Selecion|excluir-varios|Apagar est/.test(l))
  assert.ok(novos.length > 5)
  for (const l of novos) assert.doesNotMatch(l, /bling/i, l)
  assert.ok(descPainel.template.content.includes('data-coluna="selecao"'))

  // (a) sem marcadas: lixeira desligada, "12 processos · 0 selecionados"; caixinha na 1ª coluna e a
  //     célula vazia na linha dos grupos; o "N de M processos" virou o contador.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    assert.equal(t.linhas().length, 12)
    assert.equal(t.contador(), '12 processos · 0 selecionados')
    assert.equal(t.lixeira().disabled, true, 'lixeira desligada sem marcadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'sem × sem marcadas')
    for (const id of t.linhas()) assert.ok(t.caixa(id), `caixinha na frente de ${id}`)
    const [grupos, colunas] = t.$$('thead tr')
    assert.equal(grupos.children[0].getAttribute('data-coluna'), 'selecao', 'célula vazia na linha dos grupos')
    assert.equal(texto(grupos.children[0]), '')
    assert.equal(texto(grupos.children[1]), 'Identificação')
    assert.equal(colunas.children[0].getAttribute('aria-label'), 'Seleção', 'a 1ª coluna é a da caixinha')
    assert.equal(texto(colunas.children[1]), 'Data')
    assert.equal(t.$$('colgroup col').length, 12)
    assert.equal(t.$('colgroup col').getAttribute('data-coluna'), 'selecao')
    assert.ok(!/\d+ de \d+ processos/.test(texto(t.el)), 'o "N de M processos" saiu (é o contador da peça)')
    // a peça fica à direita dos filtros, na mesma faixa
    const faixa = t.$('[data-filtros]').parentElement
    assert.ok(faixa.querySelector('[data-selecao]'), 'a peça na faixa dos filtros')
    assert.equal(texto(t.$('[data-filtros]')).includes('limpar'), true)
    t.fechar()
  }

  // (b) + Incluir: branco, depois do Atualizar; cria 2 Manual sem nº.
  // (c) marcar os 2: "14 processos · 2 selecionados"; × limpa.
  // (d) marcar os 2, lixeira: frase, os 2 por Pedido / Ref. com a Origem, sem "será recusado";
  //     Excluir: "2 excluídos", 12 processos, Manual 1, Aguardando nº 0.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const botao = t.$('[data-acao="incluir"]')
    assert.equal(botao.className, 'btn btn-sm h-7 py-0', 'branco, no tamanho da barra')
    assert.equal(texto(botao), 'Incluir')
    assert.ok(botao.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(texto(botao.previousElementSibling), 'Atualizar', 'logo depois do Atualizar')
    assert.equal(botao.disabled, false)

    await incluir(t, 'TESTE-JUR-1')
    await incluir(t, 'TESTE-JUR-2')
    const [n1, n2] = w.processos.filter((p) => p.pedido?.startsWith('TESTE-JUR-')).map((p) => p.id).sort()
    assert.equal(t.contador(), '14 processos · 0 selecionados')
    assert.equal(t.contagemAba('Manual'), 3)
    assert.equal(t.valorChip('Aguardando nº'), 2)
    assert.equal(texto(t.linha(n1).children[2]), 'aguardando nº')
    assert.equal(texto(t.linha(n1).children[3]), 'TESTE-JUR-1')

    // (c)
    await marcar(t, [n1, n2])
    assert.deepEqual(t.marcados().sort(), [n1, n2])
    assert.equal(t.contador(), '14 processos · 2 selecionados')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.deepEqual(t.marcados(), [])
    assert.equal(t.contador(), '14 processos · 0 selecionados')

    // (d)
    await marcar(t, [n1, n2])
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionados')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Apagar estes processos do painel? Não dá pra desfazer.')
    const itens = [...janela().querySelectorAll('[data-lista-selecao] li')].map(texto)
    assert.deepEqual(itens.sort(), ['TESTE-JUR-1 — Manual', 'TESTE-JUR-2 — Manual'])
    assert.ok(!texto(janela()).includes('será recusado'))
    assert.deepEqual(w.conferidos.map((ids) => ids.map(Number).sort()), [[n1, n2]], 'a janela conferiu só os 2')
    const confirmar = naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(confirmar), 'Excluir')
    assert.equal(confirmar.disabled, false)
    await t.clicar(confirmar)
    assert.equal(janela(), null, 'a janela fechou')
    assert.equal(w.lotes.length, 1)
    assert.deepEqual(w.lotes[0].map(Number).sort(), [n1, n2], 'só os 2 marcados foram ao servidor')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídos.')
    assert.equal(t.contador(), '12 processos · 0 selecionados')
    assert.equal(t.contagemAba('Manual'), 1)
    assert.equal(t.valorChip('Aguardando nº'), 0)
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'), 'nada de DELETE um por um')
    t.fechar()
  }

  // (e) 1 manual + 1 Logística à mão + 1 de caso + 1 de chamado: "será recusado" nos ligados;
  //     saem os 2 primeiros; os outros voltam recusados, ficam e seguem marcados.
  {
    const w = mundo({
      user: EQUIPE,
      extras: [
        processo(301, { origem: 'manual', numero: null, situacao: 'aguardando_numero', pedido: 'TESTE-JUR-1' }),
        processo(302, { origem: 'logistica', numero: null, situacao: 'aguardando_numero', pedido: 'TESTE-JUR-L1' }),
        processo(303, { origem: 'logistica', numero: null, situacao: 'aguardando_numero', pedido: 'TESTE-JUR-CH', chamado_id: 'c-teste' }),
      ],
    })
    const t = await montar(w)
    assert.equal(t.contador(), '15 processos · 0 selecionados')
    await marcar(t, [301, 302, 100, 303])
    await t.clicar(t.lixeira())
    const itens = [...janela().querySelectorAll('[data-lista-selecao] li')].map(texto).sort()
    assert.deepEqual(itens, [
      'TESTE-JUR-1 — Manual',
      'TESTE-JUR-CH — Logística · será recusado: veio de um chamado e voltaria sozinho',
      'TESTE-JUR-L1 — Logística',
      'TESTE-NUM-100 — Denúncia · será recusado: veio de um caso e voltaria sozinho',
    ], 'o Nº quando há; sem nº, o Pedido / Ref.; a Origem do servidor')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídos; 2 recusados:')
    const recusas = t.$$('[data-lista-recusados] li').map(texto).sort()
    assert.deepEqual(recusas, [`TESTE-JUR-CH: ${MOTIVO}`, `TESTE-NUM-100: ${MOTIVO}`])
    assert.ok(t.linha(100) && t.linha(303), 'os recusados ficam')
    assert.equal(t.linha(301), null)
    assert.equal(t.linha(302), null)
    assert.deepEqual(t.marcados().sort((a, b) => a - b), [100, 303], 'os recusados seguem marcados')
    assert.equal(t.contador(), '13 processos · 2 selecionados', 'abas e chips recontam')
    assert.equal(t.contagemAba('Logística'), 1)
    assert.equal(t.contagemAba('Manual'), 1)
    // o resultado fecha no × dele; a seleção fica
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    assert.deepEqual(t.marcados().sort((a, b) => a - b), [100, 303])
    t.fechar()
  }

  // (f) aba Manual, Selecionar todos: "1 processo · 1 selecionado"; × limpa logo depois.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar(t.aba('Manual'))
    assert.equal(t.contador(), '1 processo · 0 selecionados')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '1 processo · 1 selecionado')
    assert.deepEqual(t.marcados(), [200])
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '1 processo · 0 selecionados')
    assert.equal(w.lotes.length, 0, 'nada foi ao servidor')
    t.fechar()
  }

  // (g) com marcadas: trocar aba, chip, filtro (Situação e Lado), busca, limpar e Atualizar limpam;
  //     a linha abre o painel sem "apagar processo"; a caixinha não abre; rodapé com "+ Incluir".
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const [situacao, lado] = t.$$('[data-filtros] select')
    const busca = t.$('[data-filtros] input')
    const trocas = [
      ['aba', async () => t.clicar(t.aba('Denúncia'))],
      ['chip', async () => t.clicar(t.chip('Em andamento'))],
      ['Situação', async () => t.mudar(situacao, 'em_andamento')],
      ['Lado', async () => t.mudar(lado, 'autor')],
      ['busca', async () => t.mudar(busca, 'TESTE')],
      ['limpar', async () => t.clicar([...t.$$('[data-filtros] button')].find((b) => texto(b) === 'limpar'))],
      ['Atualizar', async () => t.clicar(t.$$('button').find((b) => texto(b) === 'Atualizar'))],
    ]
    for (const [nome, trocar] of trocas) {
      const visivel = t.linhas()[0]
      await t.clicar(t.caixa(visivel))
      assert.equal(t.marcados().length, 1, `${nome}: marcou`)
      await trocar()
      assert.deepEqual(t.marcados(), [], `${nome}: limpou`)
      assert.match(t.contador(), / · 0 selecionados$/, nome)
    }
    assert.equal(fetches, 0, 'o Atualizar não buscou o Diário (nenhum nº de 20 dígitos)')
    await t.clicar(t.aba('Todos'))
    await t.clicar([...t.$$('[data-filtros] button')].find((b) => texto(b) === 'limpar'))
    // a caixinha não abre o processo
    await t.clicar(t.caixa(200))
    assert.equal(t.janelaProcesso(), null, 'a caixinha só marca')
    assert.deepEqual(t.marcados(), [200])
    // a linha abre (sem "apagar processo")
    await t.clicar(t.linha(200).children[5])
    assert.equal(t.janelaProcesso(), 'Processo')
    assert.ok(!texto(document.querySelector('.fixed.inset-0')).includes('apagar processo'), 'sem "apagar processo" no painel')
    assert.ok(texto(document.querySelector('.fixed.inset-0')).includes('Movimentações'), 'o painel de hoje')
    await t.clicar(document.querySelector('.fixed.inset-0 [title="fechar (Esc)"]'))
    assert.deepEqual(t.marcados(), [200], 'abrir e fechar o painel não mexe na seleção')
    // rodapé
    const rodape = t.$$('div').map(texto).find((x) => x.startsWith('Data = quando foi encaminhado'))
    assert.equal(rodape, 'Data = quando foi encaminhado ao jurídico. Os casos da Denúncia que vão ao advogado entram sozinhos; o resto pelo "+ Incluir".')
    // a releitura de depois (a de 30 s, a do criar) não limpa
    await incluir(t, 'TESTE-JUR-9')
    assert.deepEqual(t.marcados(), [200], 'criar e reler não limpam')
    t.fechar()
  }

  // (h) sem a de excluir da Denúncia: caixinhas, Selecionar todos e lixeira desligados com a dica;
  //     + Incluir liga (tem a de editar). Só ver: + Incluir desligado também.
  {
    const w = mundo({ user: SEM_EXCLUIR })
    const t = await montar(w)
    assert.equal(t.$('[data-acao="incluir"]').disabled, false, 'com a de editar, + Incluir liga')
    assert.ok(t.linhas().every((id) => t.caixa(id).disabled), 'caixinhas desligadas')
    assert.equal(t.todos().disabled, true, 'Selecionar todos desligado')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão para excluir processos')
    assert.equal(t.caixa(200).closest('[data-caixa-selecao]').title, 'Sem permissão para excluir processos')
    await t.clicar(t.caixa(200))
    assert.deepEqual(t.marcados(), [])
    assert.equal(t.contador(), '12 processos · 0 selecionados')
    t.fechar()
  }
  {
    const w = mundo({ user: SO_VE })
    const t = await montar(w)
    const botao = t.$('[data-acao="incluir"]')
    assert.equal(botao.disabled, true, 'sem a de editar, + Incluir desligado')
    assert.equal(botao.title, 'Sem permissão para incluir processos')
    assert.equal(t.lixeira().disabled, true)
    t.fechar()
  }
  // A permissão que sai entre a janela e o Excluir: o servidor recusa ("Sem permissão.") e os
  // marcados ficam, marcados.
  {
    const w = mundo({ user: EQUIPE, extras: [processo(301, { pedido: 'TESTE-JUR-1', numero: null, situacao: 'aguardando_numero' })] })
    const t = await montar(w)
    await marcar(t, [301, 200])
    await t.clicar(t.lixeira())
    w.tirarPermissao = true
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídos; 2 recusados:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto).sort(), ['TESTE-JUR-1: Sem permissão.', 'TESTE-NUM-200: Sem permissão.'])
    assert.deepEqual(t.marcados().sort((a, b) => a - b), [200, 301])
    assert.ok(t.linha(200) && t.linha(301))
    t.fechar()
  }

  // Um só: a frase no singular.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await marcar(t, [200])
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Apagar este processo do painel? Não dá pra desfazer.')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(w.lotes.length, 0, 'Cancelar não apaga nada')
    assert.deepEqual(t.marcados(), [200])
    t.fechar()
  }

  // Limite: 1.001 marcados (Selecionar todos), a janela avisa e o Excluir não liga; nada vai.
  {
    const extras = Array.from({ length: 1001 }, (_, i) => processo(10000 + i, { pedido: `TESTE-JUR-${i}` }))
    const w = mundo({ user: ADMIN, extras, semCasos: true })
    const t = await montar(w)
    await t.clicar(t.aba('Manual'))
    assert.equal(t.contador(), '1.002 processos · 0 selecionados')
    await t.clicar(t.todos())
    assert.equal(t.contador(), '1.002 processos · 1.002 selecionados')
    await t.clicar(t.lixeira())
    assert.ok(naJanela('[data-aviso="limite"]'), 'a janela avisa o limite')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    assert.equal(w.conferidos.length, 0, 'nem confere acima do limite')
    assert.equal(w.lotes.length, 0)
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    t.fechar()
  }

  // M-1085 (Prévia 185, 17/12/2026): a coluna Pedido / Ref. mostra o nº da plataforma que o servidor
  // manda (M-1073) e, sem ele, o nº que o pedido já tem; dica e placeholders sem a palavra do sistema
  // de fora; a busca acha pelo nº da plataforma e pelo nº antigo (pedido_antigo, que não aparece).
  // Só números fictícios.
  {
    const w = mundo({
      user: ADMIN,
      extras: [
        processo(401, { origem: 'logistica', chamado_id: 'c-teste-1085', numero: null, situacao: 'aguardando_numero', pedido: 'PLAT-TESTE-1085', pedido_antigo: '399085' }),
        processo(402, { origem: 'logistica', numero: null, situacao: 'aguardando_numero', pedido: '399086', pedido_antigo: null }),
      ],
    })
    const t = await montar(w)
    const [, colunas] = t.$$('thead tr')
    const th = [...colunas.children].find((c) => texto(c) === 'Pedido / Ref.')
    assert.ok(th, 'a coluna Pedido / Ref. continua')
    assert.equal(th.title, 'Denúncia: o caso · Logística: o nº do pedido na plataforma · Manual: a referência que digitarem')
    assert.equal(texto(t.linha(401).children[3]), 'PLAT-TESTE-1085', 'a célula mostra o nº da plataforma')
    assert.equal(texto(t.linha(402).children[3]), '399086', 'sem o nº da plataforma, o nº que o pedido já tem')
    assert.ok(!t.el.innerHTML.includes('399085'), 'o nº antigo não aparece na tela')
    const busca = t.$('[data-filtros] input')
    await t.mudar(busca, '399085')
    assert.deepEqual(t.linhas(), [401], 'a busca pelo nº antigo acha o processo')
    await t.mudar(busca, 'PLAT-TESTE-1085')
    assert.deepEqual(t.linhas(), [401], 'a busca pelo nº da plataforma acha o processo')
    await t.mudar(busca, 'plat-teste-1085')
    assert.deepEqual(t.linhas(), [401], 'sem diferença de maiúscula')
    await t.mudar(busca, '399086')
    assert.deepEqual(t.linhas(), [402])
    await t.mudar(busca, '')
    assert.equal(t.linhas().length, 14)
    // Sem a palavra em nenhum texto, dica ou placeholder (tabela, janela Novo e ficha).
    const semBling = (onde) => {
      const raiz = document.body
      assert.doesNotMatch(raiz.textContent, /bling/i, `${onde}: texto`)
      for (const no of raiz.querySelectorAll('[title], [placeholder], [aria-label]')) {
        for (const a of ['title', 'placeholder', 'aria-label']) assert.doesNotMatch(no.getAttribute(a) || '', /bling/i, `${onde}: ${a}`)
      }
    }
    semBling('tabela')
    // Janela Novo, Origem Logística: o placeholder do Pedido / Ref.
    await t.clicar('[data-acao="incluir"]')
    const form = document.querySelector('.fixed.inset-0')
    const phs = () => [...document.querySelectorAll('.fixed.inset-0 input')].map((i) => i.getAttribute('placeholder'))
    assert.ok(phs().includes('nº de referência'), 'Manual: nº de referência')
    await t.mudar(form.querySelector('select'), 'logistica')
    assert.ok(phs().includes('nº do pedido na plataforma'), 'Logística: nº do pedido na plataforma')
    semBling('janela Novo')
    await t.clicar(document.querySelector('.fixed.inset-0 [title="fechar (Esc)"]'))
    // Ficha do processo da Logística: o mesmo placeholder; o do chamado segue travado com o nº da plataforma.
    await t.clicar(t.linha(402).children[5])
    assert.equal(t.janelaProcesso(), 'Processo')
    const campoPedido = () => [...document.querySelectorAll('.fixed.inset-0 input')].find((i) => i.getAttribute('placeholder') === 'nº do pedido na plataforma')
    assert.ok(campoPedido(), 'ficha: nº do pedido na plataforma')
    assert.equal(campoPedido().value, '399086')
    semBling('ficha')
    await t.clicar(document.querySelector('.fixed.inset-0 [title="fechar (Esc)"]'))
    await t.clicar(t.linha(401).children[5])
    assert.equal(campoPedido().value, 'PLAT-TESTE-1085')
    assert.equal(campoPedido().disabled, true, 'veio de chamado: travado')
    assert.ok(!document.body.innerHTML.includes('399085'), 'o nº antigo não aparece na ficha')
    await t.clicar(document.querySelector('.fixed.inset-0 [title="fechar (Esc)"]'))
    t.fechar()
  }

  console.log('juridico-selecao-lote: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
