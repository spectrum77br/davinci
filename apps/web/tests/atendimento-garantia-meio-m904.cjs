// node tests/atendimento-garantia-meio-m904.cjs — M-904 (Prévia 162, 15/12/2026): a coluna do MEIO da
// aba Garantia do Atendimento (`components/AtendimentoGarantiaCaso.vue`) e a leitura por caso
// (`composables/useGarantiaCaso.ts`), os dois DE VERDADE, com uma API falsa. O que a tela garante:
//  - o cabeçalho sem foto: nome curto, "Garantia", plataforma · conta da ficha (sem venda, "venda não
//    reconhecida" em vermelho), "E-mail" e o bloco protocolo + prazo + situação;
//  - o produto do Estoque, com "—" no que falta: nunca o modelo do certificado nem o custo do caso;
//  - Vincular venda | Imprimir | Finalizar, nessa ordem; o PDF numa aba aberta no clique; as opções com
//    laudo apagadas sem laudo salvo;
//  - os e-mails do mais antigo ao mais novo, cliente à esquerda e SAC à direita; o do formulário vira
//    cartão, sem o texto; "ver inteiro"; os avisos (lendo, vazio, sem acesso, erro);
//  - a leitura uma vez por caso: relê no Atualizar e quando a venda muda; a atrasada de outro caso não
//    entra; duplo clique não repete o pedido.
// Todos os nomes, protocolos e endereços daqui são inventados.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (rel) => path.resolve(__dirname, '..', rel)
const transpile = (src) => ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText
const copia = (x) => structuredClone(x)
const espera = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const tick = async () => { for (let i = 0; i < 5; i++) { await espera(); await Vue.nextTick() } }
const texto = (el) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()

// ------------------------------------------------ as peças de fora
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const MENU = Symbol('menu')
const reka = {
  PopoverRoot: { props: ['open'], emits: ['update:open'], setup(p, { slots, emit }) { Vue.provide(MENU, { aberto: () => p.open, mudar: (v) => emit('update:open', v) }); return () => slots.default() } },
  PopoverTrigger: { props: { asChild: Boolean }, setup(_, { slots }) { const m = Vue.inject(MENU); return () => Vue.cloneVNode(slots.default().find((v) => v.type !== Vue.Comment), { onClick: () => m.mudar(!m.aberto()) }, true) } },
  PopoverPortal: { setup: (_, { slots }) => () => slots.default() },
  PopoverContent: { inheritAttrs: false, props: ['side', 'align', 'sideOffset', 'collisionPadding'], setup(p, { slots, attrs }) { const m = Vue.inject(MENU); return () => (m.aberto() ? Vue.h('div', { ...attrs, 'data-align': p.align }, slots.default()) : null) } },
  Primitive: { render() { return Vue.h('span') } },
}
const toasts = []
const auto = {
  ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: Vue.onMounted, onBeforeUnmount: Vue.onBeforeUnmount,
  useToasts: () => ({ success: (t) => toasts.push(t), error: (t) => toasts.push(t) }),
  useApi: () => ({ api: (url, op) => servidor(url, op) }),
  useCan: () => Vue.ref(true),
  useAuthStore: () => ({ user: { id: 'pessoa-1' } }),
}
// Os módulos reais do projeto, com o ciclo AbaGarantia ↔ GarantiaCaso como no navegador: as
// exportações ficam no cache antes de o módulo rodar.
const cache = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === '@vueuse/core') return { useMediaQuery: () => Vue.ref(true), useResizeObserver() {}, useWindowSize: () => ({ height: Vue.ref(900), width: Vue.ref(1440) }) }
  if (nome.endsWith('.css')) return {}
  if (!nome.startsWith('~/')) return require(nome)
  if (cache.has(nome)) return cache.get(nome).exports
  const mod = { exports: {} }
  cache.set(nome, mod)
  let fonte
  if (nome.endsWith('.vue')) {
    const { descriptor, errors } = parse(fs.readFileSync(web(nome.slice(2)), 'utf8'), { filename: web(nome.slice(2)) })
    assert.deepEqual(errors, [], nome)
    fonte = compileScript(descriptor, { id: path.basename(nome), inlineTemplate: true }).content
  } else {
    fonte = fs.readFileSync(web(`${nome.slice(2)}.ts`), 'utf8')
  }
  // O que o arquivo importa ou declara sozinho ganha do automático do Nuxt.
  const js = transpile(fonte)
  const nomes = Object.keys(auto).filter((n) => !new RegExp(`(?:const|let|function)\\s+${n}\\b`).test(js))
  new Function('require', 'module', 'exports', ...nomes, js)(requerer, mod, mod.exports, ...nomes.map((n) => auto[n]))
  return mod.exports
}

const G = requerer('~/components/AtendimentoAbaGarantia.vue')
const M = requerer('~/components/AtendimentoGarantiaCaso.vue')
const ABA_LAUDO = requerer('~/components/AtendimentoGarantiaLaudo.vue')
const L = requerer('~/lib/garantiaCaso')
const { useGarantiaCaso } = requerer('~/composables/useGarantiaCaso')

// ------------------------------------------------ os casos inventados
const HOJE = '2026-12-15'
const VAZIOS = { cpf: null, email: null, telefone: null, cep: null, endereco: null, nota_fiscal: null, nf_cliente: null, produto_descricao: null, produto_modelo: null, centro_custo: null, produto_cliente: null, data_defeito_texto: null, defeito: null, queda: null, conexao: null, fotos: [], video: null, custo: null, confirmado: false, finalizado: false, encerrado_em: null, estoque_codigo: null, estoque_descricao: null, estoque_produto_modelo: null, estoque_cor: null, estoque_condicao: null, estoque_custo: null }
const COM_VENDA = { ...VAZIOS, id: 10, protocolo: 'US-26-9010', recebido_em: '2026-12-09T12:12:00Z', nome: 'Ivan da Silva Exemplo', reconhecida: true, nota_fiscal: '9596', produto_descricao: 'Linha da Vendas', produto_modelo: 'CERT-AF45', custo: 35, data_defeito: '2026-12-06', garantia_id: 501, conversa_id: 'conv-10',
  fotos: [{ id: 'f1', nome: 'produto.jpg', tipo: 'image/jpeg', papel: 'Foto do produto', url: '/api/garantias/sac/10/anexos/f1' }], video: { id: 'v1', nome: 'defeito.mp4', tipo: 'video/mp4', papel: null, url: '/api/garantias/sac/10/anexos/v1' },
  estoque_codigo: 'dg089', estoque_descricao: 'Air Fryer 4,5 L', estoque_produto_modelo: 'AF-45D', estoque_cor: 'Preto', estoque_condicao: 'Novo', estoque_custo: 123.45 }
const SEM_VENDA = { ...VAZIOS, id: 7, protocolo: 'US-26-9007', recebido_em: '2026-12-12T21:40:00Z', nome: 'Marta Modelo', reconhecida: false, nf_cliente: '9999', produto_cliente: 'Caixa de som preta', data_defeito: '2026-10-01', garantia_id: null, conversa_id: 'conv-7' }
const email = (id, quando, direcao, txt, o = {}) => ({ id, recebido_em: quando, direcao, de: direcao === 'sent' ? 'sac@exemplo.test' : 'cliente@exemplo.test', de_nome: null, assunto: `Assunto ${id}`, pasta: 'Entrada', tem_anexos: false, texto: txt, anexos: [], formulario: false, de_terceiro: false, ...o })
const EMAILS = [
  email('e1', '2026-12-09T12:12:00Z', 'inbound', null, { formulario: true, de: 'site@exemplo.test', assunto: 'SEGREDO DO FORMULARIO' }),
  email('e2', '2026-12-09T17:30:00Z', 'sent', 'Olá!\n\nRecebemos o formulário.'),
  // 01:05 UTC do dia 14 = 22:05 do dia 13 em Brasília.
  email('e3', '2026-12-14T01:05:00Z', 'inbound', 'A luz acende.', { anexos: [{ id: 'a1', nome: 'nota.pdf', tipo: 'application/pdf', tamanho: 2048, papel: null, url: '/api/garantias/sac/10/anexos/a1' }] }),
  email('e4', '2026-12-15T10:41:00Z', 'inbound', null),
]
const FICHA = { estado: 'ficha', motivo: null, garantia: { garantia_id: 501, plataforma: 'tiktok', conta: 'Loja Exemplo' } }
const FICHA_SEM = { estado: 'sem_ficha', motivo: 'sem_venda', texto: 'Venda não reconhecida.', garantia: null }
const LAUDO = { laudo_diagnostico: null, laudo_tecnico: 'x', laudo_status: 'salvo', pode_editar: true }
const R = '/api/garantias/sac'
const falha = (status, detail) => Object.assign(new Error(`HTTP ${status}`), { statusCode: status, status, data: { detail } })

// O servidor falso: `rotas` por "MÉTODO url"; a função decide na hora, o Error recusa. `segurar(url)`
// prende a resposta até `soltar()`.
let rotas = {}
let chamadas = []
let presas = []
let prender = () => false
async function servidor(url, op = {}) {
  const chave = `${op.method || 'GET'} ${url}`
  chamadas.push(op.body === undefined ? chave : `${chave} ${JSON.stringify(op.body)}`)
  if (prender(chave)) await new Promise((r) => presas.push({ chave, soltar: r }))
  let v = rotas[chave]
  if (typeof v === 'function') v = v(op)
  if (v instanceof Error) throw v
  if (v === undefined) throw new Error(`rota inesperada: ${chave}`)
  return v instanceof Blob ? v : copia(v)
}
const PADRAO = () => ({
  [`GET ${R}/10/ficha`]: FICHA, [`GET ${R}/10/ficha?atualizar=1`]: FICHA, [`GET ${R}/10/emails`]: { itens: EMAILS, total: 4 }, [`GET ${R}/10/laudo`]: LAUDO,
  [`GET ${R}/7/ficha`]: FICHA_SEM, [`GET ${R}/7/emails`]: { itens: [email('m1', '2026-12-12T21:40:00Z', 'sent', 'Só do 7')], total: 1 }, [`GET ${R}/7/laudo`]: { ...LAUDO, laudo_status: null, laudo_tecnico: null },
})

// O pai de mentira: o caso, o tique e a leitura de verdade, como o AtendimentoAbaGarantia monta.
const BOTAO = { props: ['disabled', 'size', 'variant'], setup: (p, { slots }) => () => Vue.h('button', { type: 'button', disabled: p.disabled }, slots.default()) }
async function montar(caso = COM_VENDA, props = {}) {
  chamadas = []; presas = []; prender = props.prender || (() => false); rotas = { ...PADRAO(), ...props.rotas }
  delete props.prender; delete props.rotas
  const s = Vue.reactive({ caso: copia(caso), podeMexer: true, resumoAberto: true, canResponder: true, ocupado: false, erro: null, ...props })
  const tique = Vue.ref(0)
  const emitidos = []
  let leitura
  const em = (n) => (...a) => emitidos.push([n, ...a])
  const app = Vue.createApp({
    setup() {
      leitura = useGarantiaCaso(Vue.computed(() => s.caso), tique)
      return () => (s.caso ? Vue.h(M.default, { ...s, leitura, hoje: HOJE, flags: null, onVoltar: em('voltar'), onAbrirResumo: em('abrir-resumo'), onFinalizar: em('finalizar'), onAbrirAnexo: em('abrir-anexo'), onVinculado: em('vinculado') }) : null)
    },
  })
  app.component('Button', BOTAO)
  app.component('AtendimentoIconePlataforma', { props: ['plataforma', 'tamanho', 'decorativo'], render() { return Vue.h('i', { 'data-plataforma': this.plataforma }) } })
  // O símbolo da plataforma (Prévia 180, M-1032): só diz qual.
  app.component('PlataformaSimbolo', { props: ['plataforma', 'tamanho', 'decorativo'], render() { return Vue.h('i', { 'data-simbolo': this.plataforma }) } })
  app.component('AtendimentoGarantiaResposta', { props: ['conversaId', 'versao', 'enviados', 'ultimoEnviado', 'rotulo', 'flags', 'canResponder', 'garantiaId'], emits: ['enviado'], render() { return Vue.h('div', { 'data-resposta': `${this.conversaId}|${this.versao}|${this.garantiaId}`, 'data-enviados': String(this.enviados), onClick: () => this.$emit('enviado') }) } })
  const avisos = []
  app.config.warnHandler = (m) => avisos.push(m)
  const el = document.createElement('div')
  document.body.appendChild(el)
  app.mount(el)
  await tick()
  const $ = (sel) => document.querySelector(sel)
  return {
    s, tique, emitidos, el, $, $$: (sel) => [...document.querySelectorAll(sel)], get leitura() { return leitura },
    async clicar(sel) { const b = typeof sel === 'string' ? $(sel) : sel; assert.ok(b, `não achei ${sel}`); b.dispatchEvent(new window.MouseEvent('click', { bubbles: true })); await tick() },
    async fim() { app.unmount(); el.remove(); await tick(); assert.deepEqual(avisos, [], 'o Vue não reclama') },
  }
}

;(async () => {
  // ══════════════════════════════════════════════ 1. as funções puras
  {
    assert.deepEqual(M.produtoDoCaso(COM_VENDA).map((c) => `${c.rotulo}=${c.valor.replace(/\s/g, ' ')}`), ['Descrição=Air Fryer 4,5 L', 'Produto modelo=AF-45D', 'Cor=Preto', 'Condição=Novo', 'Custo=R$ 123,45'])
    assert.deepEqual(M.produtoDoCaso(SEM_VENDA).map((c) => `${c.rotulo}=${c.valor}`), ['Produto (cliente)=Caixa de som preta', 'Produto modelo=—', 'Cor=—', 'Condição=—', 'Custo=—'])
    const semCadastro = M.produtoDoCaso({ ...COM_VENDA, estoque_descricao: null, estoque_produto_modelo: null, estoque_custo: null })
    assert.deepEqual(semCadastro.map((c) => c.valor), ['—', '—', 'Preto', 'Novo', '—'], 'nem a linha da Vendas, nem o modelo do certificado, nem o custo do caso')
    assert.equal(M.produtoDoCaso({ ...COM_VENDA, estoque_custo: 0 })[4].valor.replace(/\s/g, ' '), 'R$ 0,00', 'zero é um custo, não falta')

    assert.equal(M.situacaoDoCaso(false, null), null, 'sem a leitura, não inventa')
    assert.equal(M.situacaoDoCaso(false, EMAILS), 'falta_responder')
    assert.equal(M.situacaoDoCaso(false, EMAILS.slice(0, 2)), 'respondida', 'o último é do SAC')
    assert.equal(M.situacaoDoCaso(false, []), 'falta_responder')
    // o e-mail com o técnico não conta: nem responde o cliente, nem pede resposta
    assert.equal(M.situacaoDoCaso(false, [...EMAILS, email('t1', '2026-12-15T11:00:00Z', 'sent', 'Ver orçamento', { de_terceiro: true })]), 'falta_responder')
    assert.equal(M.situacaoDoCaso(false, [...EMAILS.slice(0, 2), email('t2', '2026-12-15T11:00:00Z', 'inbound', 'Placa oxidada', { de_terceiro: true })]), 'respondida')
    assert.equal(M.situacaoDoCaso(true, EMAILS), 'fechada')
    assert.equal(M.situacaoDoCaso(true, null), 'fechada')

    const l = M.linhasDosEmails(EMAILS, HOJE)
    assert.deepEqual(l.map((x) => (x.tipo === 'dia' ? x.texto : x.e.id)), ['qua., 09/12/2026', 'e1', 'e2', 'dom., 13/12/2026', 'e3', 'Hoje', 'e4'], 'o dia é o de Brasília')
    assert.equal(M.linhasDosEmails(EMAILS.slice(2, 3), '2026-12-14')[0].texto, 'Ontem')
    assert.equal(new Set(l.map((x) => x.chave)).size, l.length)
    assert.equal(M.horaDoEmail('2026-12-14T17:16:00Z'), '14/12 14:16')

    assert.equal(L.rotaDoPdf(10, 'tudo'), '/api/garantias/sac/10/pdf?partes=tudo')
    assert.equal(L.nomeDoPdf('US-26-9010', 'laudo'), 'garantia_US-26-9010_laudo.pdf')
    assert.equal(L.fraseDoErro(falha(409, { code: 'sem_laudo' }), 'x'), 'Este caso ainda não tem laudo salvo.')
    assert.equal(L.fraseDoErro(falha(409, { code: 'codigo_novo' }), 'Não deu'), 'Não deu', 'nunca o código cru')
    assert.equal(L.fraseDoErro(falha(409, { code: 'codigo_novo', message: 'A frase do servidor.' }), 'Não deu'), 'A frase do servidor.')
    assert.equal(L.fraseDoErro(falha(409, { code: 'sac_restrito' }), 'x'), requerer('~/lib/garantias').ERROS.sac_restrito)
  }

  // ══════════════════════════════════════════════ 2. o cabeçalho
  {
    const t = await montar()
    assert.equal(t.$$('img').length + t.$$('[data-avatar]').length, 0, 'sem foto')
    assert.doesNotMatch(fs.readFileSync(web('components/AtendimentoGarantiaCaso.vue'), 'utf8'), /<AtendimentoAvatar/)
    assert.equal(texto(t.$('h2')), 'Ivan E.')
    assert.equal(texto(t.$('[data-selo-garantia]')), 'Garantia')
    assert.equal(texto(t.$('[data-loja]')), 'TikTok · Loja Exemplo', 'da ficha')
    assert.equal(t.$('[data-loja] [data-plataforma]').dataset.plataforma, 'tiktok')
    assert.equal(texto(t.$('[data-selo-canal]')), 'E-mail')
    const bloco = t.$('[data-bloco-protocolo]')
    assert.equal(texto(bloco), 'US-26-9010faltam 21 diasfalta responder', 'protocolo, prazo e situação, nessa ordem')
    assert.match(bloco.className, /whitespace-nowrap/, 'não quebra por dentro')
    const linha1 = [...t.$('[data-linha-caso="1"]').children].map((e) => e.tagName === 'H2' ? 'nome' : Object.keys(e.dataset)[0])
    assert.deepEqual(linha1.slice(1), ['nome', 'seloGarantia', 'loja', 'seloCanal', 'blocoProtocolo'])
    assert.equal(texto(t.$('[data-linha-caso="2"]')), 'Descrição: Air Fryer 4,5 L · Produto modelo: AF-45D · Cor: Preto · Condição: Novo · Custo: R$ 123,45')
    assert.doesNotMatch(texto(t.el), /CERT-AF45|Linha da Vendas|R\$ 35/)
    assert.deepEqual(t.$$('[data-acoes-caso] button').map((b) => b.dataset.acao), ['imprimir', 'finalizar'], 'com venda não há Vincular')
    assert.equal(t.$$('[data-acoes-caso]').length, 1, 'uma fileira só de botões')

    // copiar o protocolo
    let copiado = null
    Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: { writeText: async (x) => { copiado = x } } })
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: window.navigator })
    await t.clicar('[data-acao="copiar-protocolo"]')
    assert.equal(copiado, 'US-26-9010')
    assert.deepEqual(toasts.splice(0), ['Protocolo copiado'])

    // finalizar / reabrir é do pai; ocupado, sem permissão
    await t.clicar('[data-acao="finalizar"]')
    assert.deepEqual(t.emitidos.splice(0), [['finalizar', true]])
    t.$('[data-acao="finalizar"]').dispatchEvent(new window.MouseEvent('click', { bubbles: true, detail: 2 })); await tick()
    assert.deepEqual(t.emitidos, [], 'o 2º clique do duplo clique não desfaz o 1º')
    t.s.ocupado = true; await tick()
    assert.equal(t.$('[data-acao="finalizar"]').disabled, true)
    t.s.ocupado = false; t.s.caso = { ...t.s.caso, finalizado: true, encerrado_em: '2026-12-10T12:00:00Z' }; await tick()
    assert.equal(texto(t.$('[data-acao="finalizar"]')), 'Reabrir')
    assert.equal(t.$('[data-situacao]').dataset.situacao, 'fechada')
    assert.equal(texto(t.$('[data-prazo]')), 'resolvido em 4 dias')
    await t.clicar('[data-acao="finalizar"]')
    assert.deepEqual(t.emitidos.splice(0), [['finalizar', false]])
    t.s.podeMexer = false; await tick()
    assert.equal(t.$('[data-acao="finalizar"]').disabled, true)
    assert.equal(chamadas.length, 3, 'finalizar não relê o caso')

    // o erro do pai, o Resumo e o voltar
    assert.equal(t.$('[data-erro-caso]'), null)
    t.s.erro = 'Não deu para finalizar'; await tick()
    assert.equal(texto(t.$('[data-erro-caso]')), 'Não deu para finalizar')
    assert.equal(t.$('[data-acao="abrir-resumo"]'), null)
    t.s.resumoAberto = false; await tick()
    await t.clicar('[data-acao="abrir-resumo"]')
    await t.clicar('[data-acao="voltar"]')
    assert.match(t.$('[data-acao="voltar"]').className, /lg:hidden/)
    assert.deepEqual(t.emitidos.splice(0), [['abrir-resumo'], ['voltar']])
    await t.fim()
  }
  {
    // a ficha que não veio: a loja fica "—" com o porquê; o resto do caso abre
    const t = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/ficha`]: falha(500, null) } })
    assert.equal(texto(t.$('[data-loja]')), '—')
    assert.match(t.$('[data-loja]').title, /^Não consegui ler o pedido: /)
    assert.equal(t.$$('[data-email]').length, 4)
    await t.fim()
  }

  // ══════════════════════════════════════════════ 3a. Prévia 180 (M-1032): o nº da plataforma
  {
    const VENDAS = [{ id: 591, cliente_nome: 'M••• M•••', nf_numero: '9591', pedido_bling: '314711', pedido_marketplace: '2612162AWPSD54', plataforma: 'shopee', conta: 'Loja Ligada' }]
    const t = await montar(SEM_VENDA, { rotas: { 'POST /api/garantias/busca': VENDAS } })
    await t.clicar('[data-acao="vincular"]')
    const li = t.$('[data-vincular-aberto] li')
    assert.equal(li.querySelector('[data-simbolo]').dataset.simbolo, 'shopee', 'o símbolo da plataforma antes do nº')
    assert.match(texto(li), /^2612162AWPSD54 · NF 9591 · M••• M••• · Loja Ligada/, 'sem "Pedido" e sem o nº do Bling')
    assert.doesNotMatch(texto(li), /314711|Bling/)
    const confirmes = []
    window.confirm = (x) => { confirmes.push(x); return false }
    await t.clicar('[data-acao="vincular-esta"]')
    assert.deepEqual(confirmes, ['Vincular o SAC US-26-9007 à venda do pedido 2612162AWPSD54 (NF 9591)?'])
    await t.fim()
  }

  // ══════════════════════════════════════════════ 3. sem venda: vincular
  {
    const VENDAS = [{ id: 590, cliente_nome: 'M••• M•••', nf_numero: '9590', pedido_bling: '90590', conta: 'Loja Ligada' }]
    const t = await montar(SEM_VENDA, { rotas: { 'POST /api/garantias/busca': VENDAS, [`POST ${R}/7/vincular`]: {} } })
    assert.deepEqual(t.$$('[data-acoes-caso] button').map((b) => b.dataset.acao), ['vincular', 'imprimir', 'finalizar'], 'a ordem do pedido')
    assert.equal(texto(t.$('[data-loja]')), 'venda não reconhecida')
    assert.match(t.$('[data-loja]').className, /text-red-600/)
    assert.match(texto(t.$('[data-linha-caso="2"]')), /^Produto \(cliente\): Caixa de som preta · Produto modelo: — · Cor: — · Condição: — · Custo: —$/)
    assert.equal(t.$('[data-acao="finalizar"]').disabled, true)
    assert.equal(t.$('[data-acao="finalizar"]').title, 'Vincule a venda antes de finalizar')
    assert.match(texto(t.$('[data-prazo]')), /^vencido há 45 dias$/)
    assert.match(t.$('[data-prazo]').className, /text-red-600/)

    const antes = chamadas.length
    await t.clicar('[data-acao="vincular"]')
    assert.deepEqual(chamadas.slice(antes), ['POST /api/garantias/busca {"q":"9999"}'], 'já busca pela NF do cliente')
    assert.match(texto(t.$('[data-vincular-aberto] li')), /^Pedido 90590 · NF 9590 · M••• M••• · Loja Ligada/)
    assert.equal(t.$('[data-vincular-aberto] li [data-simbolo]'), null, 'sem o nº da plataforma: sem símbolo')
    // duplo clique em Vincular: um pedido só
    const confirmes = []
    window.confirm = (x) => { confirmes.push(x); return false }
    await t.clicar('[data-acao="vincular-esta"]')
    assert.deepEqual(confirmes, ['Vincular o SAC US-26-9007 à venda do pedido 90590 (NF 9590)?'])
    assert.equal(chamadas.filter((c) => /vincular/.test(c)).length, 0, 'sem o sim, nada')
    window.confirm = () => true
    prender = (c) => /vincular/.test(c)
    const b = t.$('[data-acao="vincular-esta"]')
    b.click(); b.click(); await tick()
    assert.equal(chamadas.filter((c) => /vincular/.test(c)).length, 1)
    presas.forEach((p) => p.soltar()); await tick()
    assert.deepEqual(chamadas.filter((c) => /vincular/.test(c)), [`POST ${R}/7/vincular {"garantia_id":590}`])
    assert.deepEqual(t.emitidos, [['vinculado']])
    assert.equal(t.$('[data-vincular-aberto]'), null)
    // o pai relê a lista e o caso volta com a venda: lê de novo o caso, a ficha de antes sai na hora
    prender = (c) => /7\/ficha/.test(c); presas = []
    rotas[`GET ${R}/7/ficha`] = { ...FICHA, garantia: { garantia_id: 590, plataforma: 'shopee', conta: 'Loja Ligada' } }
    const n = chamadas.length
    t.s.caso = { ...SEM_VENDA, garantia_id: 590, reconhecida: true, estoque_descricao: 'Caixa de Som 50 W' }; await tick()
    assert.deepEqual(chamadas.slice(n).sort(), [`GET ${R}/7/emails`, `GET ${R}/7/ficha`, `GET ${R}/7/laudo`])
    assert.equal(texto(t.$('[data-loja]')), 'lendo a venda…')
    assert.equal(t.leitura.ficha.dados, null)
    assert.equal(t.$$('[data-email]').length, 1, 'os e-mails não piscam')
    presas.forEach((p) => p.soltar()); await tick()
    assert.equal(texto(t.$('[data-loja]')), 'Shopee · Loja Ligada')
    assert.equal(t.$('[data-acao="vincular"]'), null)
    await t.fim()
  }
  {
    // quem só vê não vincula; a busca vazia e a recusa dizem por quê
    const t = await montar(SEM_VENDA, { podeMexer: false })
    assert.deepEqual(t.$$('[data-acoes-caso] button').map((b) => b.dataset.acao), ['imprimir', 'finalizar'])
    await t.fim()
    const r = await montar(SEM_VENDA, { rotas: { 'POST /api/garantias/busca': [], [`POST ${R}/7/vincular`]: falha(409, { code: 'sac_restrito' }) } })
    await r.clicar('[data-acao="vincular"]')
    assert.equal(texto(r.$('[data-erro-vinculo]')), 'Nenhuma venda encontrada.')
    rotas['POST /api/garantias/busca'] = [{ id: 1, cliente_nome: 'X', nf_numero: '1', pedido_bling: '2', conta: null }]
    await r.clicar('[data-acao="buscar-venda"]')
    await r.clicar('[data-acao="vincular-esta"]')
    assert.equal(texto(r.$('[data-erro-vinculo]')), requerer('~/lib/garantias').ERROS.sac_restrito)
    assert.deepEqual(r.emitidos, [])
    // trocou de caso com a busca a caminho: o painel fecha e a resposta atrasada não aparece
    prender = (c) => /busca/.test(c); presas = []
    await r.clicar('[data-acao="buscar-venda"]')
    r.s.caso = { ...SEM_VENDA, id: 10, protocolo: 'US-26-9010', nf_cliente: null }; await tick()
    presas.forEach((p) => p.soltar()); await tick()
    assert.equal(r.$('[data-vincular-aberto]'), null)
    await r.clicar('[data-acao="vincular"]')
    assert.equal(r.$$('[data-vincular-aberto] li').length, 0, 'a lista do caso de antes não aparece no outro')
    await r.fim()
  }

  // ══════════════════════════════════════════════ 4. Imprimir
  {
    const abas = []
    window.open = (url, alvo) => { const a = { url, alvo, opener: 'x', closed: false, document: { title: '', body: { textContent: '' } }, location: { href: '' }, close() { this.closed = true } }; abas.push(a); return a }
    globalThis.URL.createObjectURL = () => 'blob:pdf'
    globalThis.URL.revokeObjectURL = () => {}
    const pdf = new Blob(['%PDF'], { type: 'application/pdf' })
    const t = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/pdf?partes=historico`]: pdf, [`GET ${R}/10/pdf?partes=laudo`]: pdf, [`GET ${R}/10/pdf?partes=tudo`]: pdf } })
    assert.equal(t.$('[data-menu-imprimir]'), null)
    await t.clicar('[data-acao="imprimir"]')
    assert.equal(t.$('[data-menu-imprimir]').dataset.align, 'end')
    assert.deepEqual(t.$$('[data-imprimir]').map(texto), ['Histórico', 'Laudo', 'Histórico e laudo'])
    assert.deepEqual(t.$$('[data-imprimir]').map((b) => b.disabled), [false, false, false], 'com o laudo salvo')
    // a aba abre no clique, antes de o servidor responder; clicar de novo não pede outro
    prender = (c) => /pdf/.test(c)
    const item = t.$('[data-imprimir="historico"]')
    item.click()
    assert.equal(abas.length, 1, 'a aba abriu já no clique')
    assert.equal(abas[0].opener, null)
    item.click(); await tick()
    assert.equal(abas.length, 1)
    assert.equal(t.$('[data-acao="imprimir"]').disabled, true)
    assert.equal(abas[0].location.href, '')
    presas.forEach((p) => p.soltar()); await tick()
    prender = () => false
    assert.equal(abas[0].location.href, 'blob:pdf')
    assert.equal(t.$('[data-menu-imprimir]'), null, 'o menu fecha')
    for (const partes of ['laudo', 'tudo']) {
      await t.clicar('[data-acao="imprimir"]')
      await t.clicar(`[data-imprimir="${partes}"]`)
    }
    assert.deepEqual(chamadas.filter((c) => /pdf/.test(c)), ['historico', 'laudo', 'tudo'].map((p) => `GET ${R}/10/pdf?partes=${p}`))
    // a recusa vem como Blob: fecha a aba e mostra a frase
    rotas[`GET ${R}/10/pdf?partes=historico`] = Object.assign(falha(409), { data: new Blob([JSON.stringify({ detail: { code: 'qualquer', message: 'Não consegui ler os e-mails.' } })]) })
    await t.clicar('[data-acao="imprimir"]')
    await t.clicar('[data-imprimir="historico"]'); await tick()
    assert.equal(abas.at(-1).closed, true)
    assert.equal(texto(t.$('[data-erro-pdf]')), 'Não consegui ler os e-mails.')
    // trocou de caso com o PDF a caminho: o erro de um não aparece no outro
    prender = (c) => /pdf/.test(c); presas = []
    await t.clicar('[data-acao="imprimir"]')
    await t.clicar('[data-imprimir="historico"]')
    t.s.caso = copia(SEM_VENDA); await tick()
    assert.equal(t.$('[data-erro-pdf]'), null)
    assert.equal(t.$('[data-acao="imprimir"]').disabled, false)
    presas.forEach((p) => p.soltar()); await tick()
    assert.equal(t.$('[data-erro-pdf]'), null)
    // sem venda e sem laudo: só o Histórico
    await t.clicar('[data-acao="imprimir"]')
    assert.deepEqual(t.$$('[data-imprimir]').map((b) => b.disabled), [false, true, true])
    assert.equal(t.$('[data-imprimir="laudo"]').title, 'Este caso ainda não tem laudo salvo.')
    await t.fim()
    // rascunho, erro e ainda lendo: apagados
    for (const resposta of [{ ...LAUDO, laudo_status: 'rascunho' }, falha(500, null), falha(403, { code: 'forbidden' })]) {
      const x = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/laudo`]: resposta } })
      await x.clicar('[data-acao="imprimir"]')
      assert.deepEqual(x.$$('[data-imprimir]').map((b) => b.disabled), [false, true, true])
      await x.fim()
    }
    // salvou o laudo no resumo: relido, acende
    const y = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/laudo`]: { ...LAUDO, laudo_status: 'rascunho' } } })
    rotas[`GET ${R}/10/laudo`] = LAUDO
    const n = chamadas.length
    await y.leitura.reler('laudo'); await tick()
    assert.deepEqual(chamadas.slice(n), [`GET ${R}/10/laudo`])
    await y.clicar('[data-acao="imprimir"]')
    assert.deepEqual(y.$$('[data-imprimir]').map((b) => b.disabled), [false, false, false])
    // bloqueador de janelas: baixa com o nome do caso
    window.open = () => null
    const baixados = []
    window.HTMLAnchorElement.prototype.click = function () { baixados.push(this.download) }
    rotas[`GET ${R}/10/pdf?partes=tudo`] = pdf
    await y.clicar('[data-imprimir="tudo"]')
    assert.deepEqual(baixados, ['garantia_US-26-9010_tudo.pdf'])
    await y.fim()
  }

  // ─── mudança por salvar na aba Laudo: o PDF sairia com o texto velho, então o laudo não imprime
  {
    const t = await montar()
    const aba = document.createElement('div')
    document.body.appendChild(aba)
    const app = Vue.createApp({ setup: () => () => Vue.h(ABA_LAUDO.default, { caso: t.s.caso, leitura: t.leitura, podeMexer: true }) })
    app.component('AtendimentoFichaGrupo', { props: ['titulo'], setup: (_, { slots }) => () => Vue.h('div', [slots.acao?.(), slots.default()]) })
    app.mount(aba)
    await tick()
    const digitar = async (v) => { const c = aba.querySelector('[data-laudo-texto]'); c.value = v; c.dispatchEvent(new window.Event('input')); await tick() }
    const apagados = () => t.$$('[data-imprimir]').map((b) => b.disabled)
    await t.clicar('[data-acao="imprimir"]')
    assert.deepEqual(apagados(), [false, false, false])
    await digitar('Corrigido e não salvo')
    assert.deepEqual(apagados(), [false, true, true])
    assert.deepEqual(t.$$('[data-imprimir]').map((b) => b.title), ['', 'Salve o laudo primeiro', 'Salve o laudo primeiro'])
    t.s.caso = { ...copia(COM_VENDA), id: 7 }; await tick()
    assert.equal(ABA_LAUDO.laudoPorSalvar('pessoa-1', 7), false, 'a mudança é de cada caso')
    assert.equal(ABA_LAUDO.laudoPorSalvar('pessoa-2', 10), false, 'e de cada pessoa')
    assert.equal(ABA_LAUDO.laudoPorSalvar('pessoa-1', 10), true)
    t.s.caso = copia(COM_VENDA); await tick()
    await digitar('x')
    assert.equal(ABA_LAUDO.laudoPorSalvar('pessoa-1', 10), false, 'desfez a mudança: imprime')
    app.unmount(); aba.remove()
    await t.fim()
  }

  // ══════════════════════════════════════════════ 5. os e-mails
  {
    const t = await montar()
    const ordem = t.$$('[data-dia], [data-email]').map((e) => e.dataset.email ?? `(${texto(e)})`)
    assert.deepEqual(ordem, ['(qua., 09/12/2026)', 'formulario', 'sac', '(dom., 13/12/2026)', 'cliente', '(Hoje)', 'cliente'], 'do mais antigo ao mais novo')
    const [form, sac, cli, ilegivel] = t.$$('[data-email]')
    // o formulário: cartão, sem o texto nem o assunto
    assert.match(texto(form), /^Formulário do SAC recebido pelo siteUS-26-9010 · 09\/12\/2026 09:12Os dados estão na aba Formulário/)
    assert.doesNotMatch(t.el.innerHTML, /SEGREDO DO FORMULARIO/)
    assert.equal(form.querySelector('[data-acao="ver-inteiro"]'), null)
    assert.deepEqual([...form.querySelectorAll('[data-arquivo]')].map(texto), ['Foto do produto', 'Vídeo'])
    await t.clicar(form.querySelectorAll('[data-arquivo]')[1])
    assert.deepEqual(t.emitidos.splice(0), [['abrir-anexo', '/api/garantias/sac/10/anexos/v1', 'defeito.mp4']])
    // os lados e as cores da Caixa
    assert.match(sac.className, /items-end/); assert.match(cli.className, /items-start/)
    assert.match(sac.querySelector('[data-balao]').className, /bg-sky-100/)
    assert.match(cli.querySelector('[data-balao]').className, /border .*bg-background/)
    assert.equal(texto(sac.querySelector('[data-de]')), 'SAC · sac@exemplo.test')
    assert.equal(texto(cli.querySelector('[data-de]')), 'Cliente · cliente@exemplo.test')
    assert.equal(sac.querySelector('[data-texto]').textContent, 'Olá!\n\nRecebemos o formulário.')
    assert.match(sac.querySelector('[data-texto]').className, /whitespace-pre-wrap/, 'com as quebras')
    assert.equal(texto(cli.querySelector('[data-hora]')), '13/12 22:05')
    assert.equal(texto(ilegivel.querySelector('[data-texto]')), 'Não consegui abrir o texto deste e-mail')
    assert.equal(texto(cli.querySelector('[data-anexo]')), 'nota.pdf2 KB')
    await t.clicar(cli.querySelector('[data-anexo]'))
    assert.deepEqual(t.emitidos.splice(0), [['abrir-anexo', '/api/garantias/sac/10/anexos/a1', 'nota.pdf']])

    // ver inteiro: uma leitura só, mesmo com duplo clique; depois abre e fecha sem rede
    const INTEIRO = { id: 'e3', de: 'cliente@exemplo.test', para: ['sac@exemplo.test'], cc: [], reply_to: ['outro@exemplo.test'], assunto: 'Assunto e3', texto: 'A luz acende.\n> Olá!', links_removidos: 1, formulario: false, anexos: [] }
    rotas[`GET ${R}/10/emails/e3`] = INTEIRO
    prender = (c) => /emails\/e3/.test(c)
    const ver = () => t.$$('[data-email]')[2].querySelector('[data-acao="ver-inteiro"]')
    ver().click(); ver().click(); await tick()
    assert.equal(chamadas.filter((c) => /emails\/e3/.test(c)).length, 1)
    presas.forEach((p) => p.soltar()); await tick()
    prender = () => false
    const aberto = t.$$('[data-email]')[2]
    assert.equal(aberto.querySelector('[data-texto]').textContent, 'A luz acende.\n> Olá!')
    assert.deepEqual([...aberto.querySelectorAll('dl > div')].map(texto), ['De: cliente@exemplo.test', 'Para: sac@exemplo.test', 'Responder para: outro@exemplo.test', 'Assunto: Assunto e3', 'Um link de acesso (login, senha, confirmação) foi tirado do texto.'])
    await t.clicar(ver())
    assert.equal(t.$$('[data-email]')[2].querySelector('[data-texto]').textContent, 'A luz acende.')
    await t.clicar(ver())
    assert.equal(chamadas.filter((c) => /emails\/e3/.test(c)).length, 1, 'guardado')
    // o que falha diz por quê e deixa tentar de novo
    rotas[`GET ${R}/10/emails/e2`] = falha(404, { code: 'email_nao_encontrado' })
    await t.clicar(t.$$('[data-email]')[1].querySelector('[data-acao="ver-inteiro"]'))
    assert.equal(texto(t.$('[data-erro-inteiro]')), requerer('~/lib/garantias').ERROS.email_nao_encontrado ?? 'Não consegui abrir o e-mail inteiro')
    rotas[`GET ${R}/10/emails/e2`] = { ...INTEIRO, texto: 'agora foi' }
    await t.clicar(t.$$('[data-email]')[1].querySelector('[data-acao="ver-inteiro"]'))
    assert.equal(t.$$('[data-email]')[1].querySelector('[data-texto]').textContent, 'agora foi')
    assert.equal(t.$('[data-erro-inteiro]'), null)

    // a caixa do pé: pela conversa do caso; enviou, relê só os e-mails
    assert.equal(t.$('[data-resposta]').dataset.resposta, 'conv-10|4|501')
    rotas[`GET ${R}/10/emails`] = { itens: [...EMAILS, email('e5', '2026-12-15T13:00:00Z', 'sent', 'Respondido.')], total: 5 }
    const n = chamadas.length
    await t.clicar('[data-resposta]')
    assert.deepEqual(chamadas.slice(n), [`GET ${R}/10/emails`])
    assert.equal(t.$('[data-situacao]').dataset.situacao, 'respondida')
    assert.equal(t.$('[data-resposta]').dataset.resposta, 'conv-10|5|501')
    t.s.canResponder = false; await tick()
    assert.equal(t.$('[data-resposta]'), null)
    await t.fim()
  }
  {
    // os avisos de hoje
    const t = await montar(COM_VENDA, { prender: (c) => /10\/emails/.test(c) })
    assert.equal(texto(t.$('[data-aviso-emails]')), G.CARREGANDO_EMAILS)
    assert.equal(t.$('[data-situacao]'), null, 'sem os e-mails não diz se foi respondida')
    presas.forEach((p) => p.soltar()); await tick()
    assert.equal(t.$('[data-aviso-emails]'), null)
    await t.fim()
    const v = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/emails`]: { itens: [], total: 0 } } })
    assert.equal(texto(v.$('[data-aviso-emails]')), G.SEM_EMAILS)
    await v.fim()
    const s = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/emails`]: falha(403, { code: 'sem_acesso_emails' }) } })
    assert.equal(texto(s.$('[data-aviso-emails]')), G.SEM_ACESSO_EMAILS)
    assert.equal(s.$('[data-acao="reler-emails"]'), null)
    assert.equal(s.leitura.emails.estado, 'sem_acesso')
    await s.fim()
    const e = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/emails`]: falha(500, null) } })
    assert.match(texto(e.$('[data-aviso-emails]')), /^Não consegui carregar os e-mails: .*tentar de novo$/)
    rotas[`GET ${R}/10/emails`] = { itens: EMAILS, total: 4 }
    await e.clicar('[data-acao="reler-emails"]')
    assert.equal(e.$$('[data-email]').length, 4)
    await e.fim()
  }
  {
    // abre no fim; ao reler, só desce quem já estava no fim
    const alturas = { scrollHeight: 2000, clientHeight: 500 }
    for (const k of Object.keys(alturas)) Object.defineProperty(window.HTMLElement.prototype, k, { configurable: true, get() { return this.hasAttribute('data-garantia-emails') ? alturas[k] : 0 } })
    const t = await montar()
    const r = t.$('[data-garantia-emails]')
    assert.equal(r.scrollTop, 2000)
    r.scrollTop = 1450; t.tique.value++; await tick()
    assert.equal(r.scrollTop, 1450, 'a releitura sem e-mail novo não mexe em quem subiu um pouco')
    const chega = async (id) => {
      const { itens } = rotas[`GET ${R}/10/emails`]
      rotas[`GET ${R}/10/emails`] = { total: itens.length + 1, itens: [...itens, email(id, '2026-12-15T12:00:00Z', 'inbound', 'Mais um')] }
      t.tique.value++; await tick()
    }
    r.scrollTop = 300; await chega('n1')
    assert.equal(r.scrollTop, 300, 'lendo em cima: fica onde está')
    r.scrollTop = 1450; await chega('n2')
    assert.equal(r.scrollTop, 2000)
    // A busca da resposta que saiu (a cada 15 s): se uma leitura falhar, os e-mails continuam na tela.
    const quantos = t.$$('[data-email]').length
    rotas[`GET ${R}/10/emails`] = falha(502, null)
    await t.leitura.reler('emails', true); await tick()
    assert.equal(t.$$('[data-email]').length, quantos)
    assert.equal(t.$('[data-aviso-emails]'), null)
    await t.leitura.reler('emails'); await tick()
    assert.match(texto(t.$('[data-aviso-emails]')), /^Não consegui carregar os e-mails/, 'a pedida pela pessoa diz que falhou')
    r.scrollTop = 10; t.s.caso = copia(SEM_VENDA); await tick()
    assert.equal(r.scrollTop, 2000, 'outro caso abre no fim')
    await t.fim()
    for (const k of Object.keys(alturas)) delete window.HTMLElement.prototype[k]
  }

  // ─── o e-mail que não é do cliente, nem foi para ele
  {
    const t = await montar(COM_VENDA, { rotas: { [`GET ${R}/10/emails`]: { total: 6, itens: [...EMAILS,
      email('t1', '2026-12-15T11:00:00Z', 'sent', 'Ver orçamento', { de_terceiro: true }),
      email('t2', '2026-12-15T12:00:00Z', 'inbound', 'Placa oxidada', { de: 'tecnico@exemplo.test', de_terceiro: true })] } } })
    const rotulos = () => t.$$('[data-de]').map(texto).slice(-2)
    assert.deepEqual(rotulos(), ['SAC · sac@exemplo.test para outra pessoa', 'Outro · tecnico@exemplo.test'])
    assert.deepEqual(t.$$('[data-email]').slice(-3).map((e) => e.dataset.email), ['cliente', 'sac', 'outro'])
    assert.match(t.$$('[data-email]').at(-1).className, /items-start/)
    assert.equal(t.$('[data-situacao]').dataset.situacao, 'falta_responder')
    assert.equal(t.$('[data-resposta]').dataset.enviados, '2', 'os nossos, também o que foi para o técnico')
    rotas[`GET ${R}/10/emails/t1`] = { de: 'sac@exemplo.test', para: ['tecnico@exemplo.test'], cc: [], reply_to: [], assunto: 'x', texto: 'Ver orçamento', links_removidos: 0 }
    await t.clicar(t.$$('[data-email]').at(-2).querySelector('[data-acao="ver-inteiro"]'))
    assert.equal(rotulos()[0], 'SAC · sac@exemplo.test para tecnico@exemplo.test')
    await t.fim()
  }

  // ─── o meio em tela baixa: os e-mails têm um mínimo e o meio rola inteiro
  {
    const t = await montar()
    assert.match(t.$('[data-garantia-caso]').className, /\boverflow-y-auto\b/)
    assert.match(t.$('[data-garantia-emails]').className, /min-h-\[200px\].*lg:min-h-\[96px\]/)
    // com o cabeçalho rolado para fora, o voltar e o nome continuam à mão
    assert.equal(t.$('[data-acao="voltar-flutuante"]'), null)
    const meio = t.$('[data-garantia-caso]')
    meio.scrollTop = 90; meio.dispatchEvent(new window.Event('scroll')); await tick()
    assert.equal(texto(t.$('[data-acao="voltar-flutuante"]')), 'Ivan E.')
    await t.clicar('[data-acao="voltar-flutuante"]')
    assert.deepEqual(t.emitidos.splice(0), [['voltar']])
    meio.scrollTop = 0; meio.dispatchEvent(new window.Event('scroll')); await tick()
    assert.equal(t.$('[data-acao="voltar-flutuante"]'), null)
    await t.fim()
  }

  // ══════════════════════════════════════════════ 6. a leitura por caso
  {
    const t = await montar()
    const TRES = [`GET ${R}/10/emails`, `GET ${R}/10/ficha`, `GET ${R}/10/laudo`]
    assert.deepEqual([...chamadas].sort(), TRES, 'uma vez por caso')
    assert.deepEqual([t.leitura.ficha.estado, t.leitura.emails.estado, t.leitura.laudo.estado], ['ok', 'ok', 'ok'])
    // o Atualizar relê as três, sem apagar o que está na tela
    prender = () => true; chamadas = []
    t.tique.value++; await tick()
    assert.deepEqual([...chamadas].sort(), TRES.map((c) => (c.endsWith('/ficha') ? `${c}?atualizar=1` : c)), 'só o Atualizar relê o pedido no ERP')
    assert.equal(t.leitura.emails.estado, 'lendo')
    assert.equal(t.$$('[data-email]').length, 4)
    // mexer no caso (custo, finalizado) não relê
    presas.forEach((p) => p.soltar()); presas = []; await tick(); chamadas = []
    t.s.caso = { ...t.s.caso, custo: 99, finalizado: true }; await tick()
    assert.deepEqual(chamadas, [])
    t.s.caso = { ...t.s.caso, finalizado: false }

    // troca rápida 10 → 7 → 10 com tudo preso: cada resposta atrasada é descartada
    t.s.caso = copia(SEM_VENDA); await tick()
    assert.deepEqual([...chamadas].sort(), TRES.map((c) => c.replace('/10/', '/7/')), 'trocar de caso, sem o atualizar')
    assert.equal(t.$$('[data-email]').length, 0, 'nada do caso de antes')
    assert.equal(texto(t.$('h2')), 'Marta M.')
    const do7 = presas; presas = []
    t.s.caso = copia(COM_VENDA); await tick()
    const do10 = presas; presas = []
    do10.forEach((p) => p.soltar()); await tick()
    do7.forEach((p) => p.soltar()); await tick()
    assert.equal(t.$$('[data-email]').length, 4)
    assert.equal(t.leitura.ficha.dados.garantia.conta, 'Loja Exemplo')
    assert.doesNotMatch(texto(t.el), /Só do 7/)
    // duas releituras seguidas: vale a última
    chamadas = []
    rotas[`GET ${R}/10/laudo`] = { ...LAUDO, laudo_status: 'rascunho' }
    const a = t.leitura.reler('laudo'); await tick()
    const b = t.leitura.reler('laudo'); await tick()
    const [p1, p2] = presas
    p2.soltar(); await b
    rotas[`GET ${R}/10/laudo`] = falha(500, null)
    p1.soltar(); await a; await tick()
    assert.equal(t.leitura.laudo.estado, 'ok', 'o erro da primeira não derruba a segunda')
    assert.equal(t.leitura.laudo.dados.laudo_status, 'rascunho')
    // "ver inteiro" pedido no caso de antes não abre nada neste
    presas = []; rotas[`GET ${R}/10/emails/e3`] = { de: null, para: [], cc: [], reply_to: [], assunto: '', texto: 'atrasado', links_removidos: 0 }
    t.$$('[data-email]')[2].querySelector('[data-acao="ver-inteiro"]').click(); await tick()
    const velho = presas; prender = () => false
    t.s.caso = copia(SEM_VENDA); await tick(); t.s.caso = copia(COM_VENDA); await tick()
    velho.forEach((p) => p.soltar()); await tick()
    assert.doesNotMatch(texto(t.el), /atrasado/)
    // sem caso, nada é lido
    chamadas = []
    t.s.caso = null; await tick()
    assert.deepEqual(chamadas, [])
    assert.equal(t.leitura.emails.dados, null)
    await t.fim()
  }
  console.log('ok — atendimento-garantia-meio-m904')
})().catch((e) => { console.error(e); process.exit(1) })
