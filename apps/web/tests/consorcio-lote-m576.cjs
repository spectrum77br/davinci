// Run from apps/web: node tests/consorcio-lote-m576.cjs
// M-576 (06/12/2026, pedido do dono, regra 18): Financeiro › Consórcio inclui e exclui como Estoque ›
// Produtos, pela peça comum da M-550. Sem a coluna Ações (a lixeira de cada linha); a caixinha na
// 1ª coluna (cabeçalho vazio, fora do Layout); na barra Buscar | Layout | Atualizar | + Incluir
// (branco, no lugar do "Nova linha": a mesma linha em branco) e, à direita, Selecionar todos |
// lixeira | "62 linhas · 0 selecionadas" ×. A lixeira manda as marcadas para POST
// /api/financeiro/consorcio/excluir-varios (sem "só conferir": o Excluir liga assim que a janela
// abre). A exclusão é FÍSICA, como hoje: a janela avisa em destaque.
//
// Monta o components/ContasConsorcio.vue (M-805: a tela do Consórcio virou a aba da Contas) DE VERDADE num DOM do jsdom (com a peça de verdade), com
// um servidor dublê (nenhuma linha real, nada de rede): 62 linhas "de hoje" e as linhas de teste do
// pedido ("TESTE P542" na Observação). Os testes do pedido:
//  (a) sem coluna Ações e lixeira desligada; "62 linhas · 0 selecionadas"; Grupo, Cota e Crédito de
//      cada linha e a soma do Crédito anotados;
//  (b) "+ Incluir" cria 3 linhas (os ids anotados ao criar); "TESTE P542" na Observação de cada,
//      gravada sozinha na célula e igual depois do Atualizar; "65 linhas";
//  (c) a caixinha de 1 linha de teste não abre edição nem grava; "1 selecionada"; × → "0
//      selecionadas", lixeira desligada;
//  (d) marcar 1 de teste e trocar a busca: a seleção limpa (e o Atualizar e o filtro do Layout);
//  (e) buscar "TESTE P542" e "Selecionar todos": só as 3 ("3 linhas · 3 selecionadas");
//  (f) a lixeira lista as 3, cada uma terminando em "TESTE P542", vazios como "(em branco)", com o
//      aviso, Excluir já ligado; Cancelar: nada sai;
//  (g) Excluir as 3: "3 excluídas"; Atualizar, busca vazia: "62 linhas" e Grupo/Cota/Crédito e a
//      soma iguais às de (a); só os ids de (b) foram ao servidor (o Histórico: no teste da API);
//  (h) no código, a tela só fala com a rota de lote; caixinhas, lixeira e "+ Incluir" com as
//      permissões de hoje (ver, editar, excluir).
// E a exclusão de várias: recusada segue marcada com o motivo; a rota inteira recusada (403) ou sem
// rede: todas seguem marcadas; 1.001 marcadas: a janela avisa e não chama o servidor.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/financeiro/consorcio',
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (window[nome] !== undefined) globalThis[nome] = nome === 'window' ? window : window[nome]
}
globalThis.localStorage = window.localStorage
globalThis.confirm = () => {
  throw new Error('a tela não usa mais o confirm() do navegador')
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// ---------------------------------------------------------------- os módulos
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
// Os menus do reka-ui: abrem no clique do gatilho (ou pelo :open da tela), como no navegador.
const CHAVE_POPOVER = Symbol('popover')
const reka = {
  PopoverRoot: {
    props: { open: { type: null, default: undefined } },
    emits: ['update:open'],
    setup(p, { slots, emit }) {
      const aberto = Vue.ref(false)
      const estaAberto = Vue.computed(() => (p.open === undefined ? aberto.value : !!p.open))
      Vue.provide(CHAVE_POPOVER, {
        estaAberto,
        alternar: () => {
          const novo = !estaAberto.value
          if (p.open === undefined) aberto.value = novo
          emit('update:open', novo)
        },
      })
      return () => slots.default?.()
    },
  },
  // Com as-child, o próprio filho; sem filho (o Banco da célula), um botão com os atributos da tela.
  PopoverTrigger: {
    props: { asChild: Boolean },
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      return () => {
        const filhos = slots.default?.() ?? []
        if (filhos.length) return filhos.map((v) => Vue.cloneVNode(v, { onClick: () => pop.alternar() }))
        return Vue.h('button', { ...attrs, type: 'button', onClick: () => pop.alternar() })
      }
    },
  },
  PopoverPortal: { setup: (_p, { slots }) => () => slots.default?.() },
  PopoverContent: {
    inheritAttrs: false,
    setup(_p, { slots, attrs }) {
      const pop = Vue.inject(CHAVE_POPOVER)
      const limpos = () => Object.fromEntries(Object.entries(attrs).filter(([k]) => !['side', 'align', 'side-offset', 'sideOffset', 'collision-padding', 'collisionPadding', 'style'].includes(k)))
      return () => (pop.estaAberto.value ? Vue.h('div', limpos(), slots.default?.()) : null)
    },
  },
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  if (nome === 'reka-ui') return reka
  if (nome.endsWith('.css')) return {}
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// O mundo de cada montagem (a pessoa e o servidor dublê) — as auto-importações do Nuxt leem daqui.
let G = null
const AUTO = {
  definePageMeta: () => {},
  useApi: () => ({ api: (...a) => G.api(...a) }),
  // Como o store de verdade: isAdmin e as permissões da pessoa.
  useAuthStore: () => ({ get isAdmin() { return G.user.role === 'admin' }, get user() { return { permissions: G.user.permissions ?? {} } } }),
}
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(AUTO)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => AUTO[n]))
  return { comp: mod.exports.default, fonte }
}
const { comp: Tela, fonte } = componente('../components/ContasConsorcio.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')

// ---------------------------------------------------------------- o servidor dublê
const URL_LISTA = '/api/financeiro/consorcio'
const URL_LOTE = '/api/financeiro/consorcio/excluir-varios'
const MARCA = 'TESTE P542'
const SUMIU = 'Linha não encontrada (já tinha saído).'
const linhaVazia = (o) => ({
  id: 'x', banco_id: null, banco_nome: null, banco_empresa: null, credito: null, emp: null, grupo: null, cota: null, alienacao: null, nf: null,
  parc_a_pagar: null, lance: null, valor_parc: null, atualizado: null, fundo_reserva: null, obs: null, imposto1_manual: null, ...o,
})
// As 62 de hoje (de mentira, no formato da API: dinheiro em texto). A 1ª é a do exemplo do pedido.
const EMPRESAS = ['KIA', 'LOCAGIL', 'VELASCO', 'Vita']
const HOJE = () => Array.from({ length: 62 }, (_, i) => linhaVazia({
  id: `h${String(i + 1).padStart(2, '0')}`,
  emp: EMPRESAS[i % 4],
  grupo: i === 0 ? 1513 : 1500 + i,
  cota: i === 0 ? 143 : 100 + i,
  credito: i === 0 ? '131042.96' : (50000 + i * 1234.5).toFixed(2),
  alienacao: i % 3 ? 'pago' : 'a contemplar',
  obs: i % 5 ? null : `contemplada ${i}`,
  _ordem: i,
}))

// `extras`: linhas de teste a mais (para o limite de 1.000). `quebrar`: ids cuja exclusão o servidor
// recusa (o motivo); `rotaRecusa`: a rota inteira responde 403 (perdeu a permissão) ou cai (rede).
function mundo({ user, extras = 0, quebrar = [], rotaRecusa = null } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    lotes: [], // o corpo de cada POST da lixeira
    criadas: [], // os ids do "+ Incluir", na ordem
    linhas: [
      ...HOJE(),
      ...Array.from({ length: extras }, (_, i) => linhaVazia({ id: `x${i + 1}`, emp: '', alienacao: '', obs: MARCA, _ordem: 100 + i })),
    ],
    quebrar: new Map(quebrar),
    rotaRecusa,
    ordem: 1000,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const pode = (acao) => w.user.role === 'admin' || !!w.user.permissions?.financeiro_consorcio?.[acao]
  const saida = (r) => {
    const { _ordem, ...resto } = r
    return JSON.parse(JSON.stringify(resto))
  }
  // A ordem da rota: Empresa (vazia primeiro, nula por último), Grupo, Cota, criação.
  const ordenada = () => [...w.linhas].sort((a, b) => {
    const ea = a.emp ?? '￿'
    const eb = b.emp ?? '￿'
    if (ea !== eb) return ea < eb ? -1 : 1
    for (const k of ['grupo', 'cota']) {
      const x = a[k] ?? Infinity
      const y = b[k] ?? Infinity
      if (x !== y) return x - y
    }
    return a._ordem - b._ordem
  })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    if (url === URL_LISTA && metodo === 'GET') return ordenada().map(saida)
    if (url === URL_LISTA && metodo === 'POST') {
      if (!pode('edit')) throw recusa(403, { code: 'forbidden', resource: 'financeiro_consorcio', action: 'edit' })
      const r = linhaVazia({ id: `t-${w.criadas.length + 1}`, ...opts.body, _ordem: w.ordem++ })
      w.linhas.push(r)
      w.criadas.push(r.id)
      return saida(r)
    }
    if (url === URL_LOTE && metodo === 'POST') {
      const b = opts.body
      w.lotes.push(JSON.parse(JSON.stringify(b)))
      if (w.rotaRecusa === 'rede') throw new Error('rede')
      if (!pode('delete') || w.rotaRecusa === 403) throw recusa(403, { code: 'forbidden', resource: 'financeiro_consorcio', action: 'delete' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const r = w.linhas.find((x) => x.id === id)
        if (!r) recusados.push({ id, nome: id, motivo: SUMIU })
        else if (w.quebrar.has(id)) recusados.push({ id, nome: id, motivo: w.quebrar.get(id) })
        else {
          w.linhas = w.linhas.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const uma = /^\/api\/financeiro\/consorcio\/([^/]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      if (!pode('edit')) throw recusa(403, { code: 'forbidden', resource: 'financeiro_consorcio', action: 'edit' })
      const r = w.linhas.find((x) => x.id === uma[1])
      if (!r) throw recusa(404, { code: 'consorcio_not_found' })
      Object.assign(r, opts.body)
      return saida(r)
    }
    if (uma && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de uma linha')
    if (url.startsWith('/api/bancos/opcoes')) return []
    // M-804/M-806: o % do imposto (um só, para todas as cotas); este teste não o muda.
    if (url === '/api/financeiro/consorcio/imposto' && metodo === 'GET') return { percentual: 7 }
    throw recusa(404, `rota de teste não prevista: ${metodo} ${url}`)
  }
  return w
}

// ---------------------------------------------------------------- a montagem
const esperar = async (n = 10) => {
  for (let i = 0; i < n; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const dormir = (ms) => new Promise((r) => setTimeout(r, ms))
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const janela = () => document.querySelector('[data-janela="selecao-lote"]')
const naJanela = (s) => janela()?.querySelector(s) ?? null
const reais = (t) => Number(t.replace(/[^\d,-]/g, '').replace(',', '.'))
const avisos = []

async function montar(w) {
  G = w
  window.localStorage.clear()
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Tela) }) })
  app.config.warnHandler = (msg) => { avisos.push(msg) }
  app.component('PageHeader', { props: ['title'], render() { return Vue.h('h1', this.title) } })
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  app.mount(el)
  await esperar(20)
  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const buscar = async (valor) => {
    const campo = $('[data-busca]')
    campo.value = valor
    campo.dispatchEvent(new window.Event('input'))
    await esperar()
  }
  const linhas = () => $$('tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const celula = (tr, chave) => texto(tr.querySelector(`[data-celula="${chave}"] span`))
  const deTeste = () => linhas().filter((tr) => celula(tr, 'obs') === MARCA)
  const caixaDa = (tr) => tr.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcadas = () => linhas().filter((tr) => caixaDa(tr).checked)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  // Digitar numa célula como o navegador: um evento por digitação e, ao sair, o blur.
  const digitarNaCelula = async (tr, chave, valor) => {
    const campo = tr.querySelector(`[data-celula="${chave}"] input.cell-input`)
    assert.ok(campo, `campo ${chave}`)
    campo.focus()
    campo.value = valor
    campo.dispatchEvent(new window.Event('input'))
    campo.dispatchEvent(new window.Event('blur'))
    campo.blur()
    await esperar()
  }
  // O que a tabela mostra de cada linha: Grupo, Cota e Crédito.
  const foto = () => linhas().map((tr) => [celula(tr, 'grupo'), celula(tr, 'cota'), celula(tr, 'credito')])
  return {
    el, $, $$, clicar, buscar, linhas, celula, deTeste, caixaDa, marcadas, contador, lixeira, digitarNaCelula, foto,
    fechar: () => { app.unmount(); el.remove() },
  }
}
const somaCredito = (f) => Math.round(f.reduce((s, [, , c]) => s + (c === '—' ? 0 : reais(c)), 0) * 100) / 100
const listaDaJanela = () => [...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto)
const resultado = (t) => texto(t.$('[data-texto="resultado"]'))
const recusadas = (t) => t.$$('[data-lista-recusados] li').map(texto)
const lotes = (w) => w.chamadas.filter(([m, u]) => m === 'POST' && u === URL_LOTE)
const NOME_TESTE = `(em branco) · (em branco) · (em branco) · (em branco) · ${MARCA}`

const ADMIN = { role: 'admin' }
const NOMES = ['Banco', 'Crédito', 'Empresa', 'Grupo', 'Cota', 'Alienação', 'NF', 'Parcela a pagar', 'Lance', 'Imposto',
  'Valor parc.', 'Devedor', 'Atualizado', 'Finalizado', 'Crédito líquido', 'Fundo de reserva', 'Observação']

;(async () => {
  // ---------------------------------------------------------------- (h) o que saiu do código
  const semComentarios = fonte.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
  assert.doesNotMatch(semComentarios, /Nova linha|nova-linha|removeRow|Excluir linha|Trash2|confirm\(|method: 'DELETE'/,
    'a lixeira de cada linha, a coluna Ações e o "Nova linha" saíram')
  assert.doesNotMatch(semComentarios, /bling/i, 'nenhum texto cita o Bling')
  assert.match(fonte, /url: '\/api\/financeiro\/consorcio\/excluir-varios'/)
  // As permissões de hoje: + Incluir com canEdit (como o Nova linha); caixinhas e lixeira com canDelete.
  assert.match(fonte, /<button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="addRow">/)
  assert.match(fonte, /excluir: \{\s*pode: canDelete,/)
  assert.match(fonte, /const canDelete = computed\(\(\) => \{\s*if \(auth\.isAdmin\) return true\s*return Boolean\(auth\.user\?\.permissions\?\.financeiro_consorcio\?\.delete\)\s*\}\)/)
  assert.match(fonte, /<td class="h-\[34px\] px-2 py-0 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="row" \/>/)
  // A rota de lote faz a exclusão de UMA linha de hoje em cada uma (a mesma função do DELETE).
  const rota = fs.readFileSync(path.resolve(__dirname, '../../api/app/routers/financeiro.py'), 'utf8')
  const doDelete = rota.slice(rota.indexOf('async def delete_consorcio'), rota.indexOf('MOTIVO_CONSORCIO_SUMIU ='))
  const doLote = rota.slice(rota.indexOf('async def excluir_varias_consorcio'), rota.indexOf('# ── Suprimentos'))
  for (const trecho of [doDelete, doLote]) {
    assert.match(trecho, /Depends\(require_permission\("financeiro_consorcio", "delete"\)\)/, 'a mesma permissão')
    assert.match(trecho, /await _excluir_consorcio\(session, /, 'a mesma exclusão')
  }

  // ---------------------------------------------------------------- (a)–(g) com as linhas de teste
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    // (a) sem coluna Ações; a lixeira desligada; o total do dia, Grupo/Cota/Crédito e a soma.
    assert.equal(t.contador(), '62 linhas · 0 selecionadas')
    assert.equal(t.linhas().length, 62)
    const ths = t.$$('thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.equal(texto(ths[0]), '')
    assert.deepEqual(ths.slice(1).map(texto), NOMES, 'as 17 colunas (M-806: um só Imposto), sem Ações')
    for (const tr of t.linhas()) {
      assert.equal(tr.children[0].getAttribute('data-coluna'), 'selecao')
      assert.ok(t.caixaDa(tr), 'caixinha em cada linha')
      assert.equal(tr.children.length, 18, 'sem a coluna da lixeira')
      assert.equal(tr.querySelector('[title="Excluir linha"]'), null)
    }
    assert.equal(t.lixeira().disabled, true, 'sem marcadas, a lixeira fica desligada')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'o × só com marcadas')
    // A barra: Buscar | Layout | Atualizar | + Incluir | Imposto % (M-806) e, à direita, a peça.
    const barra = t.$('[data-barra-consorcio]')
    const filhos = [...barra.children].map((c) => {
      if (c.querySelector('[data-busca]')) return 'busca'
      if (c.matches('[data-selecao]')) return 'peça'
      if (c.matches('[data-imposto]')) return 'imposto'
      return texto(c)
    })
    assert.deepEqual(filhos, ['busca', 'Layout', 'Atualizar', 'Incluir', 'imposto', 'peça'], 'M-806: o quadro do % depois do Incluir')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '"+ Incluir" branco, no tamanho da barra')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(t.$('[data-acao="atualizar"]').className, 'btn btn-sm btn-primary h-7 gap-1.5 py-0', 'o Atualizar não mudou')
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.equal(texto(peca.querySelector('label')), 'Selecionar todos')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'), 'a lixeira')
    // A caixinha fica fora do Layout.
    await t.clicar('[data-acao="layout"]')
    assert.equal(t.$$('[data-layout-item]').length, 17)
    assert.equal(t.$('[data-layout-item="selecao"]'), null)
    await t.clicar('[data-acao="layout"]')
    const antes = t.foto()
    const somaAntes = somaCredito(antes)
    assert.deepEqual(antes.find(([g]) => g === '1513'), ['1513', '143', 'R$ 131.042,96'])
    assert.ok(somaAntes > 0)

    // (b) "+ Incluir" cria 3 linhas (os ids anotados ao criar); a Observação gravada na célula.
    for (let i = 0; i < 3; i++) await t.clicar('[data-acao="incluir"]')
    assert.deepEqual(w.chamadas.filter(([m, u]) => m === 'POST' && u === URL_LISTA).map(([, , b]) => b), Array(3).fill({ emp: '', alienacao: '' }),
      'a mesma linha em branco do "Nova linha"')
    const ids = [...w.criadas]
    assert.equal(ids.length, 3)
    assert.equal(t.contador(), '65 linhas · 0 selecionadas')
    for (let i = 0; i < 3; i++) await t.digitarNaCelula(t.linhas()[i], 'obs', MARCA)
    await dormir(650)
    await t.clicar('[data-acao="atualizar"]')
    const patches = w.chamadas.filter(([m]) => m === 'PATCH')
    assert.deepEqual(patches.map(([, u, b]) => [u, b]).sort(), ids.map((id) => [`${URL_LISTA}/${id}`, { obs: MARCA }]).sort(), 'grava sozinho, um PATCH por linha')
    assert.equal(t.contador(), '65 linhas · 0 selecionadas')
    assert.equal(t.deTeste().length, 3, 'volta igual depois do Atualizar')

    // (c) a caixinha de 1 linha de teste: não abre edição nem grava; "1 selecionada"; × limpa.
    w.chamadas.length = 0
    const primeira = t.deTeste()[0]
    const textoAntes = texto(primeira)
    await t.clicar(t.caixaDa(primeira))
    await dormir(600)
    assert.equal(t.contador(), '65 linhas · 1 selecionada')
    assert.equal(t.caixaDa(primeira).checked, true)
    assert.ok(!document.activeElement?.classList?.contains('cell-input'), 'nenhuma célula em edição')
    assert.equal(texto(primeira), textoAntes, 'a linha não mudou')
    assert.deepEqual(w.chamadas, [], 'nada foi ao servidor')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '65 linhas · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true)

    // (d) marcar 1 de teste e trocar a busca: a seleção limpa (também a que continua à vista).
    await t.clicar(t.caixaDa(t.deTeste()[0]))
    assert.equal(t.contador(), '65 linhas · 1 selecionada')
    await t.buscar('TESTE')
    assert.equal(t.contador(), '3 linhas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    // O Atualizar e o filtro do Layout também limpam.
    await t.clicar(t.caixaDa(t.deTeste()[0]))
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '3 linhas · 0 selecionadas')
    await t.buscar('')
    await t.clicar(t.caixaDa(t.deTeste()[0]))
    assert.equal(t.contador(), '65 linhas · 1 selecionada')
    await t.clicar('[data-acao="layout"]')
    await t.clicar(t.$('[aria-label="Filtrar: Empresa"]'))
    await t.clicar(t.$('[data-quadro="emp"]').querySelectorAll('button')[0]) // Marcar todas (já estavam): nada muda
    assert.equal(t.contador(), '65 linhas · 1 selecionada')
    const caixaVita = [...t.$('[data-quadro="emp"]').querySelectorAll('label')].find((l) => texto(l) === 'VITA').querySelector('input')
    await t.clicar(caixaVita) // tira a Vita
    assert.equal(t.contador(), '50 linhas · 0 selecionadas', 'o filtro limpa')
    await t.clicar(caixaVita)
    await t.clicar('[data-acao="layout"]')
    assert.equal(t.contador(), '65 linhas · 0 selecionadas')

    // (e) buscar "TESTE P542" e "Selecionar todos": só as 3.
    await t.buscar(MARCA)
    assert.equal(t.contador(), '3 linhas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '3 linhas · 3 selecionadas')
    assert.equal(t.marcadas().length, 3)

    // (f) a lixeira: as 3, terminando em "TESTE P542", vazios "(em branco)", o aviso; Excluir já ligado.
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 3 linhas marcadas?')
    assert.deepEqual(listaDaJanela(), Array(3).fill(NOME_TESTE))
    for (const nome of listaDaJanela()) assert.ok(nome.endsWith(`· ${MARCA}`), nome)
    const aviso = naJanela('[data-aviso="apaga-de-vez"]')
    assert.equal(texto(aviso), 'Estas linhas serão apagadas de vez do banco. Não dá para desfazer.')
    assert.match(aviso.className, /\bborder-destructive\/50\b.*\bbg-destructive\/10\b.*\btext-destructive\b/, 'em destaque, em vermelho')
    assert.equal(naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem detalhe do servidor')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'Excluir já ligado')
    assert.equal(texto(naJanela('[data-acao="confirmar-selecao"]')), 'Excluir')
    assert.deepEqual(lotes(w), [], 'abrir a janela não chama o servidor')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(lotes(w), [], 'Cancelar: nada sai')
    assert.equal(t.contador(), '3 linhas · 3 selecionadas')

    // (g) Excluir as 3: "3 excluídas"; Atualizar com a busca vazia: tudo como em (a).
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(lotes(w).map(([, , b]) => b), [{ ids, confirmados: [], vistos: {} }], 'só os ids de (b), uma vez')
    assert.equal(resultado(t), '3 excluídas.')
    assert.equal(t.contador(), '0 linhas · 0 selecionadas')
    await t.buscar('')
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '62 linhas · 0 selecionadas')
    assert.deepEqual(t.foto(), antes, 'Grupo, Cota e Crédito iguais aos de (a)')
    assert.equal(somaCredito(t.foto()), somaAntes)
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'))
    t.fechar()
  }

  // ---------------------------------------------------------------- 1 linha: a pergunta de hoje
  {
    const w = mundo({ user: ADMIN, extras: 1 })
    const t = await montar(w)
    await t.buscar(MARCA)
    await t.clicar(t.caixaDa(t.deTeste()[0]))
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir esta linha?')
    assert.equal(texto(naJanela('[data-aviso="apaga-de-vez"]')), 'Esta linha será apagada de vez do banco. Não dá para desfazer.')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(resultado(t), '1 excluída.')
    assert.equal(t.contador(), '0 linhas · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- válidas + recusada
  {
    const w = mundo({ user: ADMIN, extras: 3, quebrar: [['x2', SUMIU]] })
    const t = await montar(w)
    await t.buscar(MARCA)
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(resultado(t), '2 excluídas; 1 recusada:')
    assert.deepEqual(recusadas(t), [`${NOME_TESTE}: ${SUMIU}`])
    assert.equal(t.contador(), '1 linha · 1 selecionada', 'a recusada fica na tabela, marcada')
    assert.equal(t.marcadas().length, 1)
    assert.deepEqual(w.linhas.filter((r) => r.obs === MARCA).map((r) => r.id), ['x2'])
    // O × do resultado fecha o aviso; a seleção fica.
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    assert.equal(t.contador(), '1 linha · 1 selecionada')
    t.fechar()
  }

  // ---------------------------------------------------------------- a rota inteira recusada ou sem rede
  for (const [rotaRecusa, motivo] of [[403, 'Sem permissão.'], ['rede', 'Não deu para concluir agora. Tente de novo.']]) {
    const w = mundo({ user: ADMIN, extras: 2, rotaRecusa })
    const t = await montar(w)
    await t.buscar(MARCA)
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(resultado(t), '0 excluídas; 2 recusadas:')
    assert.deepEqual(recusadas(t), Array(2).fill(`${NOME_TESTE}: ${motivo}`))
    assert.equal(t.contador(), '2 linhas · 2 selecionadas', 'todas seguem marcadas')
    assert.equal(w.linhas.filter((r) => r.obs === MARCA).length, 2, 'nada saiu')
    t.fechar()
  }

  // ---------------------------------------------------------------- 1.001: a janela avisa e não chama o servidor
  {
    const w = mundo({ user: ADMIN, extras: 1001 })
    const t = await montar(w)
    await t.buscar(MARCA)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 linhas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(lotes(w), [])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    // Desmarcando 1, cabe.
    await t.clicar(t.caixaDa(t.deTeste()[0]))
    assert.equal(t.contador(), '1.001 linhas · 1.000 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(naJanela('[data-aviso="limite"]'), null)
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 1.000 linhas marcadas?', 'o número com ponto, como o contador')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(lotes(w).length, 1)
    assert.equal(lotes(w)[0][2].ids.length, 1000)
    assert.equal(resultado(t), '1.000 excluídas.')
    assert.equal(t.contador(), '1 linha · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (h) as permissões de hoje
  // [permissões, + Incluir à vista, caixinhas/lixeira ligadas]. Hoje: o "Nova linha" com editar OU
  // excluir (canEdit), a lixeira com excluir (canDelete). Nada a mais, nada a menos.
  for (const [permissoes, incluir, exclui] of [
    [{ view: true }, false, false],
    [{ view: true, edit: true }, true, false],
    [{ view: true, delete: true }, true, true],
    [{ view: true, edit: true, delete: true }, true, true],
  ]) {
    const w = mundo({ user: { role: 'user', permissions: { financeiro_consorcio: permissoes } }, extras: 1 })
    const t = await montar(w)
    const nome = JSON.stringify(permissoes)
    assert.equal(!!t.$('[data-acao="incluir"]'), incluir, `${nome}: + Incluir`)
    assert.equal(t.contador(), '63 linhas · 0 selecionadas', nome)
    const caixa = t.caixaDa(t.deTeste()[0])
    assert.equal(caixa.disabled, !exclui, `${nome}: caixinha`)
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, !exclui, `${nome}: Selecionar todos`)
    assert.equal(t.lixeira().disabled, true, `${nome}: sem marcadas, lixeira desligada`)
    if (!exclui) {
      assert.equal(t.lixeira().title, 'Sem permissão para excluir')
      assert.equal(caixa.closest('[data-caixa-selecao]').title, 'Sem permissão para excluir')
      await t.clicar(caixa)
      assert.equal(t.contador(), '63 linhas · 0 selecionadas', `${nome}: não marca`)
    } else {
      await t.clicar(caixa)
      assert.equal(t.contador(), '63 linhas · 1 selecionada')
      assert.equal(t.lixeira().disabled, false)
      assert.equal(t.lixeira().title, 'Excluir selecionadas')
    }
    // A edição na célula continua como hoje (campos só para quem edita: editar ou excluir).
    assert.equal(t.$$('tbody input.cell-input').length > 0, incluir, `${nome}: células editáveis`)
    t.fechar()
  }

  assert.deepEqual([...new Set(avisos)], [], 'sem avisos do Vue')
  console.log('consorcio-lote-m576: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
