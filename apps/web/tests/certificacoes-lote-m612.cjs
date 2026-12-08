// Run from apps/web: node tests/certificacoes-lote-m612.cjs
// M-612 (07/12/2026, pedido do dono, regra 18): Compras › Certificações inclui e exclui como
// Estoque › Produtos, pela peça comum da M-550 (composables/useSelecaoLote.ts e
// components/SelecaoLote*.vue). Saiu a última coluna (a lixeira das linhas manuais e o "—" das
// ligadas à Anatel/Inmetro) e o confirm() do navegador; a caixinha fica na 1ª coluna (cabeçalho
// vazio) e no canto do cartão do celular; na barra Layout | Excel | Atualizar | + Incluir (branco,
// no lugar do "+ Nova certificação": a mesma linha em branco no topo) e, à direita, Selecionar
// todos | lixeira | "28 certificações · 0 selecionadas" ×. A lixeira abre "Excluir selecionadas"
// com cada marcada como "Produto (Modelo)", "ligada a N produtos" e "será recusada: atualizada
// pela Anatel" nas ligadas, mais o aviso de que a exclusão é definitiva nos 3 departamentos, e
// manda as marcadas para POST /api/financeiro/suprimentos/excluir-varios.
//
// Monta o components/CertificacoesPainel.vue DE VERDADE num DOM do jsdom (com a peça, as caixas
// do Layout e a gravação de verdade), com um servidor dublê: 28 certificações "de hoje" (de
// mentira; nenhuma real) e as linhas de teste do pedido (TESTE-CERT-1 e TESTE-CERT-2). Os testes:
//  (a) caixinhas (tabela e cartão), "+ Incluir" e "28 certificações · 0 selecionadas"; o "+ Nova
//      certificação" e a última coluna sumiram; tabela vazia: "Clique em Incluir para começar";
//  (b) "+ Incluir" 2 vezes, Produto TESTE-CERT-1 e TESTE-CERT-2 (gravados na célula): 30; um código
//      inventado ligado à TESTE-CERT-1; as 2 marcadas: a janela com os 2 nomes e "ligada a 1
//      produto"; Excluir: "2 excluídas", 28, e sumiram também em Eletro e Mala;
//  (c) a ligada à Anatel: a janela diz "será recusada" e o Cancelar não manda nada; no servidor
//      de teste, Excluir volta "1 recusada" com o motivo e ela segue marcada;
//  (d) Selecionar todos e o ×; trocar o filtro do Layout, o departamento ou Atualizar limpa a
//      seleção; com filtro, só as linhas à vista vão (Status = Inativo: só a S41 Plus);
//  (e) sem "excluir": caixinhas, Selecionar todos e lixeira desligados (e a rota recusa); sem
//      "editar": + Incluir desligado.
// E mais: a caixinha não abre a edição da célula; a edição que esperava a vez da linha grava
// antes do lote; 1.001 marcadas: a janela avisa e não chama o servidor; a rota inteira recusada
// ou sem rede: todas seguem marcadas.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM, VirtualConsole } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://localhost/importacao?cat=celular',
  virtualConsole: new VirtualConsole(),
})
for (const nome of ['window', 'document', 'navigator', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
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
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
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
  useApi: () => ({ api: (...a) => G.api(...a), url: (p) => p }),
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
const { comp: Tela, fonte } = componente('../components/CertificacoesPainel.vue')
const { comp: Barra } = componente('../components/SelecaoLoteBarra.vue')
const { comp: Caixa } = componente('../components/SelecaoLoteCaixa.vue')
const { comp: Resultado } = componente('../components/SelecaoLoteResultado.vue')
const { comp: Caixas } = componente('../components/ImportacaoCaixas.vue')

// ---------------------------------------------------------------- o servidor dublê
const BASE = '/api/financeiro/suprimentos'
const URL_LOTE = `${BASE}/excluir-varios`
const SUMIU = 'Certificação não encontrada (já tinha saído).'
const AUTOMATICA = (fonte) => `Atualizada automaticamente ${fonte === 'Anatel' ? 'pela' : 'pelo'} ${fonte}: não pode ser excluída.`
const AVISO = 'A exclusão é definitiva e vale para Celular, Eletro e Mala: apaga o PDF e os códigos ligados, e os produtos ficam sem este certificado. Certificação atualizada automaticamente pela Anatel ou Inmetro é recusada e continua na lista.'
const linha = (o) => ({
  id: 'x', produto: null, modelo: null, nome_comercial: null, certificado: '', numero: null, valor: null,
  inicio: null, fim: null, tem_pdf: false, pdf_nome: null, campos_manuais: null,
  anatel_numero: null, anatel_dados: null, anatel_consultado_em: null, anatel_encontrado: null,
  inmetro_chave: null, inmetro_dados: null, inmetro_consultado_em: null, inmetro_encontrado: null,
  garantia_meses: null, skus: [], ...o,
})
// As 28 de hoje (de mentira, no formato da API): 5 Inmetro ativas, 12 Anatel emitidas, a S41 Plus
// suspensa (Anatel) e 10 manuais (3 de Inmetro sem ligação).
const HOJE = () => {
  const l = []
  for (let i = 1; i <= 5; i++) {
    l.push(linha({
      id: `inm${i}`, produto: `airfryer ${i}`, modelo: `UAF00${i}`, certificado: 'inmetro', numero: `MODERNA-00${i}/25`,
      fim: '2032-04-30', inmetro_chave: `K${i}`, inmetro_encontrado: true, skus: [`ua00${i}`],
      inmetro_dados: { situacao_certificado: 'Ativo', alertas: [], campos_confirmados: [] },
    }))
  }
  for (let i = 1; i <= 12; i++) {
    l.push(linha({
      id: `ana${i}`, produto: `smartphone 4G ${String(i).padStart(2, '0')}`, modelo: `USM0${10 + i}`, certificado: 'anatel',
      numero: `071${String(i).padStart(2, '0')}-26-18234`, fim: '2028-07-30', anatel_numero: `071${String(i).padStart(2, '0')}-26-18234`,
      anatel_encontrado: true, anatel_dados: { situacao_requerimento: 'Homologação Emitida', alertas: [] },
      skus: i === 1 ? ['dg115', 'dg116'] : [],
    }))
  }
  l.push(linha({
    id: 's41', produto: 'smartphone 4G S41 Plus', modelo: 'S41', certificado: 'anatel', numero: '09999-25-18234',
    fim: '2026-10-28', anatel_numero: '09999-25-18234', anatel_encontrado: true,
    anatel_dados: { situacao_requerimento: 'Suspensa', alertas: [] },
  }))
  const manuais = [
    ['bateria a17', 'A17', 'anatel'], ['cooktop de indução', 'CK1', 'inmetro'], ['cookware', 'CW1', 'inmetro'],
    ['purificador de água', 'PA1', 'inmetro'], ['smartphone 4G USM001 F109', 'USM001', 'anatel'], ['bateria f109', 'F109', 'anatel'],
    ['escova', 'E1', 'anvisa'], ['balança', 'B1', ''], ['mala 20', 'M20', ''], ['mala 24', 'M24', ''],
  ]
  manuais.forEach(([produto, modelo, certificado], i) => l.push(linha({ id: `man${i + 1}`, produto, modelo, certificado, skus: i === 0 ? ['a017'] : [] })))
  return l.map((r, i) => ({ ...r, _ordem: i }))
}
const STATUS = { cnpj: '40191104000145', nome_empresa: 'MAKISA TRADING LTDA', automatico: true, periodicidade: 'diaria', ultimo_sucesso_em: null, ultima_tentativa_em: null, proxima_tentativa_em: null, erro: null, source_updated_at: null, fonte_url: 'x' }

// `extras`: linhas manuais a mais (para o limite de 1.000). `vazia`: nenhuma certificação.
// `rotaRecusa`: a rota inteira responde 403 (perdeu a permissão) ou cai (rede).
function mundo({ user, extras = 0, vazia = false, rotaRecusa = null } = {}) {
  const w = {
    user,
    chamadas: [], // [método, url, corpo]
    criadas: [],
    codigosApagados: [],
    linhas: vazia ? [] : [
      ...HOJE(),
      ...Array.from({ length: extras }, (_, i) => linha({ id: `x${i + 1}`, produto: `TESTE-LOTE ${String(i + 1).padStart(4, '0')}`, _ordem: 100 + i })),
    ],
    rotaRecusa,
    ordem: 1000,
  }
  const recusa = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
  const pode = (acao) => w.user.role === 'admin' || !!w.user.permissions?.financeiro_suprimentos?.[acao]
  const saida = (r) => {
    const { _ordem, ...resto } = r
    return JSON.parse(JSON.stringify(resto))
  }
  // A ordem da rota: Produto (vazio por último), Modelo, criação.
  const ordenada = () => [...w.linhas].sort((a, b) => {
    for (const k of ['produto', 'modelo']) {
      const x = a[k] ?? null
      const y = b[k] ?? null
      if (x === y) continue
      if (x === null) return 1
      if (y === null) return -1
      const c = x.localeCompare(y, 'pt-BR')
      if (c) return c
    }
    return a._ordem - b._ordem
  })
  w.api = async (url, opts = {}) => {
    const metodo = opts.method || 'GET'
    w.chamadas.push([metodo, url, opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body))])
    await new Promise((r) => setTimeout(r, 0))
    if (url === BASE && metodo === 'GET') return ordenada().map(saida)
    if (url === `${BASE}/anatel/status` || url === `${BASE}/inmetro/status`) return { ...STATUS }
    if (/\/(anatel|inmetro)\/sincronizar$/.test(url)) return { status: 'ok', criados: 0, atualizados: 0, nao_localizados: 0, conflitos: 0 }
    if (url === BASE && metodo === 'POST') {
      if (!pode('edit')) throw recusa(403, { code: 'forbidden', resource: 'financeiro_suprimentos', action: 'edit' })
      const r = linha({ id: `t-${w.criadas.length + 1}`, ...opts.body, _ordem: w.ordem++ })
      w.linhas.push(r)
      w.criadas.push(r.id)
      return saida(r)
    }
    if (url === URL_LOTE && metodo === 'POST') {
      const b = opts.body
      if (w.rotaRecusa === 'rede') throw new Error('rede')
      if (!pode('delete') || w.rotaRecusa === 403) throw recusa(403, { code: 'forbidden', resource: 'financeiro_suprimentos', action: 'delete' })
      if (b.so_conferir) throw recusa(400, 'Esta tela não tem a conferência por item.')
      if (b.ids.length > 1000) return { excluidos: [], recusados: b.ids.map((id) => ({ id, nome: id, motivo: 'Mais de 1.000 de uma vez. Marque menos e tente de novo.' })), notas: [] }
      const excluidos = []
      const recusados = []
      for (const id of b.ids) {
        const r = w.linhas.find((x) => x.id === id)
        if (!r) recusados.push({ id, nome: id, motivo: SUMIU })
        else if (r.anatel_numero || r.inmetro_chave) recusados.push({ id, nome: id, motivo: AUTOMATICA(r.anatel_numero ? 'Anatel' : 'Inmetro') })
        else {
          w.linhas = w.linhas.filter((x) => x.id !== id)
          w.codigosApagados.push(...r.skus)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const uma = /^\/api\/financeiro\/suprimentos\/([^/]+)$/.exec(url)
    if (uma && metodo === 'PATCH') {
      if (!pode('edit')) throw recusa(403, { code: 'forbidden', resource: 'financeiro_suprimentos', action: 'edit' })
      const r = w.linhas.find((x) => x.id === uma[1])
      if (!r) throw recusa(404, { code: 'suprimentos_not_found' })
      Object.assign(r, opts.body)
      return saida(r)
    }
    if (uma && metodo === 'DELETE') throw new Error('a tela não usa mais o DELETE de uma certificação')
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
const listaDaJanela = () => [...naJanela('[data-lista-selecao]').querySelectorAll('li')].map(texto)
const avisos = []

async function montar(w, { departamento = 'celular' } = {}) {
  G = w
  window.localStorage.clear()
  const dep = Vue.ref(departamento)
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(Tela, { embutido: true, departamento: dep.value }) }),
  })
  app.config.warnHandler = (msg) => { avisos.push(msg) }
  app.component('SelecaoLoteBarra', Barra)
  app.component('SelecaoLoteCaixa', Caixa)
  app.component('SelecaoLoteResultado', Resultado)
  app.component('ImportacaoCaixas', Caixas)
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
  const linhas = () => $$('tbody tr').filter((tr) => tr.querySelector('[data-coluna="selecao"]'))
  const produtoDa = (tr) => texto(tr.querySelector('[data-celula="produto"]'))
  const linhaDe = (nome) => linhas().find((tr) => produtoDa(tr) === nome)
  const caixaDa = (tr) => tr.querySelector('[data-coluna="selecao"] input[data-selecionar]')
  const marcadas = () => linhas().filter((tr) => caixaDa(tr).checked).map(produtoDa)
  const contador = () => $('[data-contador]').firstChild.textContent.trim()
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const resultado = () => texto($('[data-texto="resultado"]'))
  const recusadas = () => $$('[data-lista-recusados] li').map(texto)
  // O Atualizar: quem consulta escolhe no menu e confirma; quem só vê, só relê.
  const atualizar = async () => {
    await clicar('[data-acao="atualizar"]')
    if (document.querySelector('[data-acao="atualizar-executar"]')) await clicar('[data-acao="atualizar-executar"]')
    await esperar(20)
  }
  // Digitar o Produto na célula como o navegador: clicar, digitar e Enter.
  const digitarProduto = async (tr, valor) => {
    await clicar(tr.querySelector('[data-celula="produto"]'))
    const campo = tr.querySelector('[data-celula="produto"] input')
    assert.ok(campo, 'o campo do Produto abriu')
    campo.value = valor
    campo.dispatchEvent(new window.Event('input'))
    campo.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter' }))
    await esperar()
  }
  // Um filtro do Layout: abre o menu e o "Filtrar" da coluna e marca/desmarca a opção.
  const filtrar = async (chave, valor) => {
    if (!document.querySelector('[data-menu-layout-certificacoes]')) await clicar('[data-acao="layout-certificacoes"]')
    if (!document.querySelector(`[data-caixa-filtro="${chave}"]`)) await clicar(`[data-filtrar="${chave}"]`)
    await clicar(document.querySelector(`[data-opcao-filtro="${chave}:${valor}"]`))
  }
  const fecharLayout = async () => {
    if (document.querySelector('[data-menu-layout-certificacoes]')) await clicar('[data-acao="layout-certificacoes"]')
  }
  return {
    el, $, $$, clicar, linhas, produtoDa, linhaDe, caixaDa, marcadas, contador, lixeira, resultado, recusadas,
    atualizar, digitarProduto, filtrar, fecharLayout,
    trocarDepartamento: async (d) => { dep.value = d; await esperar() },
    fechar: () => { app.unmount(); el.remove() },
  }
}
const lotes = (w) => w.chamadas.filter(([m, u]) => m === 'POST' && u === URL_LOTE).map(([, , b]) => b)

const ADMIN = { role: 'admin' }
const TITULOS = ['', 'Produto', 'Modelo do certificado', 'Nome comercial', 'Certificadora', 'Número', 'Valor', 'Validade', 'Status', 'Certificado']

;(async () => {
  // ---------------------------------------------------------------- o que saiu do código
  const semComentarios = fonte.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
  assert.doesNotMatch(semComentarios, /Nova certificação|nova-certificacao|removeRow|perguntaExcluir|Excluir certificação|Trash2|confirm\(|method: 'DELETE'/,
    'a lixeira de cada linha, a última coluna, o confirm() e o "+ Nova certificação" saíram')
  assert.doesNotMatch(semComentarios, /bling/i, 'nenhum texto cita o Bling')
  assert.match(fonte, /url: '\/api\/financeiro\/suprimentos\/excluir-varios'/)
  assert.match(fonte, /import \{[^}]*useSelecaoLote[^}]*\} from '~\/composables\/useSelecaoLote'/, 'a peça comum da M-550')
  // As permissões de hoje: + Incluir com "editar"; caixinhas e lixeira com "excluir".
  assert.match(fonte, /data-acao="incluir"\s*:disabled="!canEdit \|\| busy"/)
  assert.match(fonte, /excluir: \{\s*pode: canDelete,/)
  assert.match(fonte, /const canDelete = computed\(\(\) => \{\s*if \(auth\.isAdmin\) return true\s*return Boolean\(auth\.user\?\.permissions\?\.financeiro_suprimentos\?\.delete\)\s*\}\)/)
  assert.match(fonte, /<td class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="row" \/>/)
  assert.match(fonte, /<SelecaoLoteCaixa :selecao="selecao" :item="row" canto \/>/, 'a caixinha no canto do cartão')
  // A Importação passa o departamento (trocar limpa a seleção).
  assert.match(ler('../pages/importacao.vue'), /<CertificacoesPainel v-if="tab === 'certificacoes'" embutido :departamento="categoria" \/>/)
  // A rota de lote faz a exclusão do DELETE de hoje em cada uma (a mesma função).
  const rota = ler('../../api/app/routers/financeiro.py')
  const doDelete = rota.slice(rota.indexOf('async def delete_suprimentos'), rota.indexOf('MOTIVO_CERTIFICACAO_SUMIU ='))
  const doLote = rota.slice(rota.indexOf('async def excluir_varias_certificacoes'), rota.indexOf('# ── Simulação'))
  for (const trecho of [doDelete, doLote]) {
    assert.match(trecho, /Depends\(require_permission\("financeiro_suprimentos", "delete"\)\)/, 'a mesma permissão')
    assert.match(trecho, /await _excluir_certificacao\(session, /, 'a mesma exclusão')
  }

  // ---------------------------------------------------------------- (a)–(d) com as linhas de teste
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    // (a) a 1ª coluna é a caixinha; sem a última coluna; contador; lixeira desligada.
    assert.equal(t.contador(), '28 certificações · 0 selecionadas')
    assert.equal(t.linhas().length, 28)
    const ths = t.$$('thead th')
    assert.equal(ths[0].getAttribute('aria-label'), 'Seleção')
    assert.deepEqual(ths.map(texto), TITULOS, 'a caixinha + as 9 colunas, sem a da lixeira')
    for (const tr of t.linhas()) {
      assert.equal(tr.children[0].getAttribute('data-coluna'), 'selecao')
      assert.ok(t.caixaDa(tr), 'caixinha em cada linha (manual ou ligada)')
      assert.equal(tr.children.length, 10, 'sem a última coluna')
    }
    assert.equal(t.$('[aria-label="Excluir certificação"]'), null)
    assert.doesNotMatch(texto(t.el), /Nova certificação/)
    assert.equal(t.$('[data-acao="nova-certificacao"]'), null)
    // Os cartões do celular: a caixinha no canto de cada um.
    const cartoes = t.$$('[data-cartao-certificacao]')
    assert.equal(cartoes.length, 28)
    for (const c of cartoes) {
      assert.match(c.className, /\brelative\b/)
      assert.match(c.querySelector('[data-caixa-selecao]').className, /\babsolute left-2 top-2\b/)
    }
    assert.equal(t.lixeira().disabled, true, 'sem marcadas, a lixeira fica desligada')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'o × só com marcadas')
    // A barra: Layout | Excel | Atualizar | + Incluir e, à direita, a peça.
    const barra = t.$('[data-barra-certificacoes]')
    assert.deepEqual([...barra.children].map((c) => (c.matches('[data-selecao]') ? 'peça' : texto(c))), ['Layout', 'Excel', 'Atualizar', 'Incluir', 'peça'])
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.className, 'btn btn-sm h-7 py-0', '"+ Incluir" branco, no tamanho da barra')
    assert.ok(incluir.querySelector('[data-icone="Plus"]'), '"+ Incluir"')
    assert.equal(incluir.disabled, false)
    const peca = t.$('[data-selecao]')
    assert.match(peca.className, /\bml-auto\b/, 'a peça à direita')
    assert.equal(texto(peca.querySelector('label')), 'Selecionar todos')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'), 'a lixeira')
    // A caixinha fica fora do Layout (as 9 de sempre).
    await t.clicar('[data-acao="layout-certificacoes"]')
    assert.equal(document.querySelectorAll('[data-layout-item]').length, 9)
    assert.equal(document.querySelector('[data-layout-item="selecao"]'), null)
    await t.fecharLayout()

    // (b) "+ Incluir" 2 vezes: a mesma linha em branco no topo; Produto gravado na célula.
    await t.clicar('[data-acao="incluir"]')
    await t.clicar('[data-acao="incluir"]')
    assert.deepEqual(w.chamadas.filter(([m, u]) => m === 'POST' && u === BASE).map(([, , b]) => b), [{ certificado: '' }, { certificado: '' }],
      'a mesma linha em branco do "+ Nova certificação"')
    assert.equal(t.contador(), '30 certificações · 0 selecionadas')
    await t.digitarProduto(t.linhas()[1], 'TESTE-CERT-1')
    await t.digitarProduto(t.linhas()[0], 'TESTE-CERT-2')
    await dormir(650)
    assert.deepEqual(w.chamadas.filter(([m]) => m === 'PATCH').map(([, u, b]) => [u, b]).sort(), [
      [`${BASE}/t-1`, { produto: 'TESTE-CERT-1' }], [`${BASE}/t-2`, { produto: 'TESTE-CERT-2' }],
    ], 'grava sozinho, um PATCH por linha')
    // Um código inventado (não existe na Tabela de Preços nem na Garantia) ligado à TESTE-CERT-1.
    w.linhas.find((r) => r.id === 't-1').skus = ['zz9612']
    await t.atualizar()
    assert.equal(t.contador(), '30 certificações · 0 selecionadas')
    assert.ok(t.linhaDe('TESTE-CERT-1') && t.linhaDe('TESTE-CERT-2'))

    // A caixinha só marca: não abre a edição da célula nem grava.
    w.chamadas.length = 0
    const um = t.linhaDe('TESTE-CERT-1')
    await t.clicar(t.caixaDa(um))
    await dormir(600)
    assert.equal(t.contador(), '30 certificações · 1 selecionada')
    assert.equal(t.$('tbody input[type="text"]'), null, 'nenhuma célula em edição')
    assert.deepEqual(w.chamadas, [], 'nada foi ao servidor')
    // A caixinha do cartão é a mesma seleção.
    const cartaoUm = t.$$('[data-cartao-certificacao]').find((c) => c.querySelector('h2')?.textContent === 'TESTE-CERT-1')
    assert.equal(cartaoUm.querySelector('input[data-selecionar]').checked, true)
    await t.clicar(t.$('[data-acao="limpar-selecao"]'))
    assert.equal(t.contador(), '30 certificações · 0 selecionadas')
    await t.clicar(cartaoUm.querySelector('input[data-selecionar]'))
    assert.equal(t.contador(), '30 certificações · 1 selecionada')
    assert.equal(t.caixaDa(t.linhaDe('TESTE-CERT-1')).checked, true)

    // As 2 marcadas: a janela com os 2 nomes, "ligada a 1 produto" e o aviso; Excluir.
    await t.clicar(t.caixaDa(t.linhaDe('TESTE-CERT-2')))
    assert.equal(t.contador(), '30 certificações · 2 selecionadas')
    // Abrir e Cancelar não mexe em nada; abre de novo.
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.equal(t.contador(), '30 certificações · 2 selecionadas')
    await t.clicar(t.lixeira())
    assert.ok(janela(), 'a janela abriu')
    assert.equal(texto(naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 2 certificações marcadas?')
    assert.deepEqual(listaDaJanela(), ['TESTE-CERT-1 — ligada a 1 produto', 'TESTE-CERT-2'])
    const aviso = naJanela('[data-aviso="exclusao-definitiva"]')
    assert.equal(texto(aviso), AVISO)
    assert.match(aviso.className, /\bborder-destructive\/50\b.*\bbg-destructive\/10\b.*\btext-destructive\b/, 'em destaque, em vermelho')
    assert.deepEqual([...janela().querySelectorAll('button')].map(texto), ['Cancelar', 'Excluir'])
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, false, 'Excluir ligado')
    assert.deepEqual(lotes(w), [], 'abrir a janela não chama o servidor')
    const ids = ['t-1', 't-2']
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    assert.equal(janela(), null)
    assert.deepEqual(lotes(w).map((b) => b.ids), [ids], 'só os 2 ids de teste, uma vez')
    assert.equal(t.resultado(), '2 excluídas.')
    assert.equal(t.contador(), '28 certificações · 0 selecionadas')
    assert.equal(t.linhaDe('TESTE-CERT-1'), undefined)
    assert.deepEqual(w.codigosApagados, ['zz9612'], 'o código ligado saiu junto')
    // Sumiram também em Eletro e Mala (a mesma lista nos 3).
    for (const d of ['eletro', 'mala']) {
      await t.trocarDepartamento(d)
      assert.equal(t.contador(), '28 certificações · 0 selecionadas', d)
    }
    t.fechar()
    for (const d of ['eletro', 'mala']) {
      const outra = await montar(w, { departamento: d })
      assert.equal(outra.contador(), '28 certificações · 0 selecionadas', d)
      assert.ok(!outra.linhas().some((tr) => /TESTE-CERT/.test(outra.produtoDa(tr))), d)
      outra.fechar()
    }
    assert.ok(!w.chamadas.some(([m]) => m === 'DELETE'))
  }

  // ---------------------------------------------------------------- (c) a ligada: "será recusada"; Cancelar
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    const ligada = t.linhaDe('smartphone 4G 01')
    await t.clicar(t.caixaDa(ligada))
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir esta certificação?', 'a pergunta da lixeira de antes')
    assert.deepEqual(listaDaJanela(), ['smartphone 4G 01 (USM011) — ligada a 2 produtos · será recusada: atualizada pela Anatel'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(janela(), null)
    assert.deepEqual(lotes(w), [], 'Cancelar: nada vai ao servidor')
    assert.equal(t.contador(), '28 certificações · 1 selecionada')
    await t.clicar(t.caixaDa(t.linhaDe('smartphone 4G 01')))
    assert.equal(t.contador(), '28 certificações · 0 selecionadas')
    // A do Inmetro.
    await t.clicar(t.caixaDa(t.linhaDe('airfryer 1')))
    await t.clicar(t.lixeira())
    assert.deepEqual(listaDaJanela(), ['airfryer 1 (UAF001) — ligada a 1 produto · será recusada: atualizada pelo Inmetro'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.deepEqual(lotes(w), [])
    t.fechar()
  }

  // ---------------------------------------------------------------- (c) no servidor de teste: a recusa 409
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    await t.digitarProduto(t.linhas()[0], 'TESTE-CERT-3')
    // Marca logo (a edição ainda espera a vez): ela grava antes do lote.
    await t.clicar(t.caixaDa(t.linhaDe('TESTE-CERT-3')))
    await t.clicar(t.caixaDa(t.linhaDe('smartphone 4G 02')))
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    const ordem = w.chamadas.filter(([m, u]) => m === 'PATCH' || u === URL_LOTE).map(([m, u, b]) => [m, u, b])
    assert.deepEqual(ordem, [
      ['PATCH', `${BASE}/t-1`, { produto: 'TESTE-CERT-3' }],
      // (o que a janela mostrou da ligada vai junto, como na peça; a rota não depende disso)
      ['POST', URL_LOTE, { ids: ['t-1', 'ana2'], confirmados: ['ana2'], vistos: { ana2: 'será recusada: atualizada pela Anatel' } }],
    ], 'a edição pendente grava antes; as 2 marcadas vão juntas')
    assert.equal(t.resultado(), '1 excluída; 1 recusada:')
    assert.deepEqual(t.recusadas(), ['smartphone 4G 02 (USM012): Atualizada automaticamente pela Anatel: não pode ser excluída.'])
    assert.equal(t.contador(), '28 certificações · 1 selecionada', 'a recusada fica na tabela, marcada')
    assert.deepEqual(t.marcadas(), ['smartphone 4G 02'])
    assert.ok(w.linhas.some((r) => r.id === 'ana2'), 'continua na lista')
    // O × do resultado fecha o aviso; a seleção fica.
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    assert.equal(t.contador(), '28 certificações · 1 selecionada')
    t.fechar()
  }

  // ---------------------------------------------------------------- (c2) 07/12/2026 (M-612): a edição que não grava
  // A linha saiu em outra aba com uma edição ainda esperando a vez aqui: a gravação dá 404. Só ela
  // volta recusada (com a frase, não o código); a outra marcada sai.
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="incluir"]')
    await t.digitarProduto(t.linhas()[0], 'TESTE-CERT-4')
    w.linhas = w.linhas.filter((r) => r.id !== 't-1') // excluída em outra aba
    await t.clicar(t.caixaDa(t.linhaDe('TESTE-CERT-4')))
    await t.clicar(t.caixaDa(t.linhaDe('mala 20')))
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    assert.deepEqual(lotes(w).map((b) => b.ids), [['man9']], 'só a que gravou vai ao servidor')
    assert.equal(t.resultado(), '1 excluída; 1 recusada:')
    assert.equal(t.recusadas().length, 1)
    assert.match(t.recusadas()[0], /^TESTE-CERT-4.*: Certificação não encontrada \(já tinha saído\)\.$/)
    assert.ok(!w.linhas.some((r) => r.id === 'man9'), 'a outra saiu')
    t.fechar()
  }

  // ---------------------------------------------------------------- (c3) 07/12/2026 (M-612): tela ou linha ocupada
  // Como a lixeira de antes: com o PDF da linha baixando, ou com o Atualizar consultando, nada vai
  // ao servidor; a marcada volta recusada com a frase, e o download segue segurando o Excel.
  {
    const w = mundo({ user: ADMIN })
    w.linhas.find((r) => r.id === 'man10').tem_pdf = true
    let soltar
    const fetchAntes = globalThis.fetch
    globalThis.fetch = () => new Promise((r) => { soltar = () => r({ ok: true, blob: async () => new window.Blob(['x']) }) })
    const falsa = { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined }
    Object.assign(window.URL, falsa)
    Object.assign(globalThis.URL, falsa)
    const t = await montar(w)
    const cartao = t.$$('[data-cartao-certificacao]').find((a) => /mala 24/.test(texto(a)))
    const baixar = [...cartao.querySelectorAll('button')].find((b) => /Baixar PDF/.test(texto(b)))
    baixar.click()
    await esperar()
    t.caixaDa(t.linhaDe('mala 24')).click()
    await esperar()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    assert.deepEqual(lotes(w), [], 'com o PDF indo/vindo, a linha não vai ao servidor')
    assert.deepEqual(t.recusadas(), ['mala 24 (M24): O PDF desta linha está sendo enviado ou baixado. Tente de novo em instantes.'])
    assert.ok(t.$('[data-acao="excel-certificacoes"]').disabled, 'o download ainda segura o Excel')
    if (soltar) soltar()
    await esperar(10)
    globalThis.fetch = fetchAntes
    t.fechar()
  }
  {
    const w = mundo({ user: ADMIN })
    const apiAntes = w.api
    let soltar
    w.api = async (url, opts = {}) => {
      if (/anatel\/sincronizar$/.test(url)) await new Promise((r) => { soltar = r })
      return apiAntes(url, opts)
    }
    const t = await montar(w)
    await t.clicar('[data-acao="atualizar"]')
    await t.clicar('[data-acao="atualizar-executar"]')
    await esperar()
    t.caixaDa(t.linhaDe('mala 24')).click()
    await esperar()
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    assert.deepEqual(lotes(w), [], 'com o Atualizar consultando, nada vai ao servidor')
    assert.deepEqual(t.recusadas(), ['mala 24 (M24): A tela está ocupada (atualizando ou baixando o Excel). Tente de novo em instantes.'])
    if (soltar) soltar()
    await esperar(30)
    t.fechar()
  }

  // ---------------------------------------------------------------- (d) Selecionar todos, filtro, departamento, Atualizar
  {
    const w = mundo({ user: ADMIN })
    const t = await montar(w)
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '28 certificações · 28 selecionadas')
    assert.equal(t.marcadas().length, 28)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '28 certificações · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true)
    // Trocar o filtro do Layout limpa (também a que continua à vista).
    await t.clicar(t.caixaDa(t.linhaDe('bateria a17')))
    await t.filtrar('situacao', 'ativo') // tira as Ativas
    assert.equal(t.contador(), '11 certificações · 0 selecionadas', 'o filtro limpa')
    assert.ok(t.linhaDe('bateria a17'), 'a marcada continua à vista, desmarcada')
    await t.filtrar('situacao', 'ativo') // volta
    await t.fecharLayout()
    assert.equal(t.contador(), '28 certificações · 0 selecionadas')
    // Trocar Celular/Eletro/Mala limpa.
    await t.clicar(t.caixaDa(t.linhaDe('bateria a17')))
    assert.equal(t.contador(), '28 certificações · 1 selecionada')
    await t.trocarDepartamento('eletro')
    assert.equal(t.contador(), '28 certificações · 0 selecionadas', 'o departamento limpa')
    // O Atualizar limpa.
    await t.clicar(t.caixaDa(t.linhaDe('bateria a17')))
    await t.atualizar()
    assert.equal(t.contador(), '28 certificações · 0 selecionadas', 'o Atualizar limpa')
    // Só as linhas à vista vão: Status = Inativo → só a S41 Plus.
    await t.clicar(t.caixaDa(t.linhaDe('bateria a17')))
    await t.filtrar('situacao', 'ativo')
    await t.filtrar('situacao', '')
    await t.fecharLayout()
    assert.ok(t.$('[data-acao="layout-certificacoes"]').hasAttribute('data-filtro-ligado'), 'o botão Layout cheio')
    assert.equal(t.contador(), '1 certificação · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1 certificação · 1 selecionada')
    await t.clicar(t.lixeira())
    assert.deepEqual(listaDaJanela(), ['smartphone 4G S41 Plus (S41) — será recusada: atualizada pela Anatel'])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    assert.deepEqual(lotes(w), [])
    t.fechar()
  }

  // ---------------------------------------------------------------- tabela vazia
  {
    const t = await montar(mundo({ user: ADMIN, vazia: true }))
    assert.equal(t.contador(), '0 certificações · 0 selecionadas')
    const vazio = t.$('tbody td[data-sem-certificacoes]')
    assert.equal(texto(vazio), 'Nenhuma certificação. Clique em Incluir para começar.')
    assert.equal(vazio.colSpan, t.$$('thead th').length)
    assert.equal(texto(t.$('section [data-sem-certificacoes]')), 'Nenhuma certificação. Clique em Incluir para começar.')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    t.fechar()
  }

  // ---------------------------------------------------------------- a rota inteira recusada ou sem rede
  for (const [rotaRecusa, motivo] of [[403, 'Sem permissão.'], ['rede', 'Não deu para concluir agora. Tente de novo.']]) {
    const w = mundo({ user: ADMIN, rotaRecusa })
    const t = await montar(w)
    await t.clicar(t.caixaDa(t.linhaDe('mala 20')))
    await t.clicar(t.caixaDa(t.linhaDe('mala 24')))
    await t.clicar(t.lixeira())
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(20)
    assert.equal(t.resultado(), '0 excluídas; 2 recusadas:')
    assert.deepEqual(t.recusadas(), [`mala 20 (M20): ${motivo}`, `mala 24 (M24): ${motivo}`])
    assert.equal(t.contador(), '28 certificações · 2 selecionadas', 'todas seguem marcadas')
    assert.equal(w.linhas.length, 28, 'nada saiu')
    t.fechar()
  }

  // ---------------------------------------------------------------- 1.001: a janela avisa e não chama o servidor
  {
    const w = mundo({ user: ADMIN, extras: 1001 })
    const t = await montar(w)
    await t.filtrar('certificado', 'anatel')
    await t.filtrar('certificado', 'anvisa')
    await t.filtrar('certificado', 'inmetro')
    await t.fecharLayout()
    assert.equal(t.contador(), '1.004 certificações · 0 selecionadas', 'as 1.001 de teste + as 3 manuais sem certificadora')
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar(t.caixaDa(t.linhaDe('balança')))
    await t.clicar(t.caixaDa(t.linhaDe('mala 20')))
    await t.clicar(t.caixaDa(t.linhaDe('mala 24')))
    assert.equal(t.contador(), '1.004 certificações · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(naJanela('[data-acao="confirmar-selecao"]').disabled, true)
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    assert.deepEqual(lotes(w), [])
    await t.clicar(naJanela('[data-acao="cancelar-selecao"]'))
    // Desmarcando 1, cabe.
    await t.clicar(t.caixaDa(t.linhaDe('TESTE-LOTE 0001')))
    assert.equal(t.contador(), '1.004 certificações · 1.000 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(naJanela('[data-aviso="limite"]'), null)
    assert.equal(texto(naJanela('[data-texto="frase"]')), 'Excluir as 1.000 certificações marcadas?')
    await t.clicar(naJanela('[data-acao="confirmar-selecao"]'))
    await esperar(40)
    assert.equal(lotes(w).length, 1)
    assert.equal(lotes(w)[0].ids.length, 1000)
    assert.equal(t.resultado(), '1.000 excluídas.')
    assert.equal(t.contador(), '4 certificações · 0 selecionadas')
    t.fechar()
  }

  // ---------------------------------------------------------------- (e) as permissões de hoje
  // [permissões, + Incluir ligado, caixinhas/Selecionar todos/lixeira ligados].
  for (const [permissoes, incluir, exclui] of [
    [{ view: true }, false, false],
    [{ view: true, edit: true }, true, false],
    [{ view: true, delete: true }, false, true],
    [{ view: true, edit: true, delete: true }, true, true],
  ]) {
    const w = mundo({ user: { role: 'user', permissions: { financeiro_suprimentos: permissoes } } })
    const t = await montar(w)
    const nome = JSON.stringify(permissoes)
    const botao = t.$('[data-acao="incluir"]')
    assert.ok(botao, `${nome}: o + Incluir aparece`)
    assert.equal(botao.disabled, !incluir, `${nome}: + Incluir`)
    if (!incluir) assert.equal(botao.title, 'Sem permissão para incluir')
    assert.equal(t.contador(), '28 certificações · 0 selecionadas', nome)
    const caixa = t.caixaDa(t.linhaDe('bateria a17'))
    assert.equal(caixa.disabled, !exclui, `${nome}: caixinha`)
    assert.equal(t.$('[data-cartao-certificacao] [data-caixa-selecao] input').disabled, !exclui, `${nome}: caixinha do cartão`)
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, !exclui, `${nome}: Selecionar todos`)
    assert.equal(t.lixeira().disabled, true, `${nome}: sem marcadas, lixeira desligada`)
    if (!exclui) {
      assert.equal(t.lixeira().title, 'Sem permissão para excluir')
      assert.equal(caixa.closest('[data-caixa-selecao]').title, 'Sem permissão para excluir')
      await t.clicar(caixa)
      assert.equal(t.contador(), '28 certificações · 0 selecionadas', `${nome}: não marca`)
    } else {
      await t.clicar(caixa)
      assert.equal(t.contador(), '28 certificações · 1 selecionada')
      assert.equal(t.lixeira().disabled, false)
      assert.equal(t.lixeira().title, 'Excluir selecionadas')
    }
    t.fechar()
    // A rota também recusa quem não exclui (a tela, burlada, não passa).
    if (!exclui) {
      await assert.rejects(w.api(URL_LOTE, { method: 'POST', body: { ids: ['man1'] } }), (e) => e.statusCode === 403)
      assert.equal(w.linhas.length, 28)
    }
  }

  assert.deepEqual([...new Set(avisos)], [], 'sem avisos do Vue')
  console.log('certificacoes-lote-m612: ok')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
