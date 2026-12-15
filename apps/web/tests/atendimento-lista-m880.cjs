// Run from apps/web: node tests/atendimento-lista-m880.cjs
// M-880 (o dono, 14/12/2026): Atendimento › Caixa. "Nas conversas, tire o símbolo da plataforma e o símbolo do
// nome da pessoa E o nome da conta que fica na frente da pessoa." "não quero que tire os comentários como
// pergunta, pós-vendas, chat." A lista DE VERDADE (components/AtendimentoLista.vue) montada num DOM do jsdom,
// com conversas inventadas. Trava:
//  - nenhuma linha com o círculo, a foto ou o símbolo da plataforma; a faixa da etiqueta fica;
//  - "Nome | Canal" só onde a conta tem mais de uma caixa (ML, Magalu, Instagram com comentários); nos outros
//    só o nome, sem a barra; o nome da conta não aparece em lugar nenhum da linha;
//  - a bolinha vermelha colada à esquerda da hora, com o número e a dica de antes, "99+" acima de 99 — na
//    linha comum, na escolhida e na Caixa Humano;
//  - o círculo continua no componente e no cabeçalho da conversa aberta.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const raiz = path.resolve(__dirname, '..')
const ler = (rel) => fs.readFileSync(path.join(raiz, rel), 'utf8')
const transpile = (fonte) => ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const sfc = (rel) => {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  return descriptor
}
const rodar = (codigo, globais = {}) => {
  const exp = {}
  new Function('exports', 'require', ...Object.keys(globais), transpile(codigo))(exp, requerer, ...Object.values(globais))
  return exp
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '@vueuse/core') return { onClickOutside: () => {} }
  if (nome === '~/composables/usePlataformas') return { usePlataformas: () => ({ lista: () => [], nome: () => null }) }
  if (!nome.startsWith('~/')) return require(nome)
  const rel = nome.slice(2)
  if (!libs.has(nome)) libs.set(nome, rodar(/\.vue$/.test(rel) ? sfc(rel).script?.content || '' : ler(`${rel}.ts`)))
  return libs.get(nome)
}
const ARQUIVO = 'components/AtendimentoLista.vue'
const globais = Object.fromEntries(['computed', 'ref', 'watch', 'nextTick', 'onMounted', 'onBeforeUnmount', 'onUnmounted', 'useId', 'toRef', 'reactive'].filter((n) => Vue[n]).map((n) => [n, Vue[n]]))
const LISTA = rodar(compileScript(sfc(ARQUIVO), { id: ARQUIVO, inlineTemplate: true }).content, globais).default

// ------------------------------------------------ conversas inventadas
const AGORA = Date.parse('2026-12-14T15:00:00-03:00')
const conversa = (id, plataforma, canal, o = {}) => ({
  id, plataforma, canal, conta: `conta-${id}`, comprador_nome: `Cliente ${id}`, comprador_avatar: `https://exemplo.test/${id}.jpg`, pedido_marketplace: null,
  etiqueta: null, situacao: 'aberta', aguardando_resposta: false, falta_responder: false, pendentes: 0, nao_lidas: 0, numero_duoke: 0,
  ultima_mensagem_em: '2026-12-14T14:20:00-03:00', ultima_mensagem: 'oi', ...o,
})
const ITENS = [
  conversa('perg', 'ml', 'pergunta', { numero_duoke: 2, falta_responder: true, aguardando_resposta: true }),
  conversa('pos', 'ml', 'pos_venda', { comprador_nome: null, pedido_marketplace: '2000000000000001', etiqueta: 'devolucao' }),
  conversa('recl', 'ml', 'reclamacao', { etiqueta: 'reclamacao', numero_duoke: 120, falta_responder: true, aguardando_resposta: true }),
  conversa('shop', 'shopee', 'chat', { numero_duoke: 1, falta_responder: true, aguardando_resposta: true }),
  conversa('igc', 'instagram', 'comentario'),
  conversa('igd', 'instagram', 'dm'),
  conversa('mag', 'magalu', 'chat'),
  conversa('tk', 'tiktok', 'chat'),
  conversa('zap', 'whatsapp', 'zap'),
]
const RESUMO = { plataformas: [], flags: {}, lojas: [], canais: [{ plataforma: 'instagram', canal: 'comentario', status: 'ok' }] }
const filtros = { plataforma: '', integration_id: '', canal: '', filtro: 'todas', q: '', externo_ref: '', rede_social_id: '', plataforma_topo: '' }
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar(o = {}) {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp({
    render: () => Vue.h(LISTA, { itens: ITENS, carregando: false, carregandoMais: false, erro: null, temMais: false, selecionada: null, resumo: RESUMO, agora: AGORA, meuId: null, caixa: '', filtros, ...o }),
  })
  app.config.warnHandler = () => {}
  for (const n of ['AtendimentoIconePlataforma', 'PlataformaSimbolo', 'AtendimentoAvatar']) app.component(n, { props: ['plataforma'], render() { return Vue.h('i', { 'data-simbolo': this.plataforma }) } })
  app.mount(el)
  await Vue.nextTick()
  const linha = (id) => [...el.querySelectorAll('[role="option"]')].find((b) => b.id.endsWith(id))
  // A 1ª linha da conversa: nome, canal e hora.
  const primeira = (id) => linha(id).querySelector('[data-hora]').parentElement.parentElement
  return { el, app, linha, primeira }
}

;(async () => {
  {
    const t = await montar()
    const linhas = [...t.el.querySelectorAll('[role="option"]')]
    assert.equal(linhas.length, ITENS.length)
    for (const l of linhas) {
      assert.equal(l.querySelectorAll('[data-simbolo], img, svg').length, 0, `${l.id}: sem círculo, foto nem símbolo da plataforma`)
      assert.doesNotMatch(`${texto(l)} ${[...l.querySelectorAll('[title]')].map((x) => x.title).join(' ')}`, /conta-/, 'o nome da conta não aparece')
    }
    // O texto começa no recuo da linha: o 1º filho (fora a faixa) é o bloco do texto.
    assert.ok([...t.linha('shop').children].find((x) => !x.hasAttribute('data-faixa')).classList.contains('flex-1'))
    // A faixa da etiqueta fica.
    assert.deepEqual(['recl', 'pos', 'shop'].map((id) => !!t.linha(id).querySelector('[data-faixa]')), [true, true, false])
    // "Nome | Canal" só com mais de uma caixa; sem canal, sem a barra.
    const nomes = Object.fromEntries(ITENS.map((c) => [c.id, [...t.primeira(c.id).children].slice(0, -1).map(texto).join(' ')]))
    assert.deepEqual(nomes, {
      perg: 'Cliente perg | Pergunta', pos: 'Pedido 2000000000000001 | Pós-venda', recl: 'Cliente recl | Reclamação', shop: 'Cliente shop',
      igc: 'Cliente igc | Comentário', igd: 'Cliente igd | Direct', mag: 'Cliente mag | Chat', tk: 'Cliente tk', zap: 'Cliente zap',
    })
    // Nome comprido: quem corta é o nome; o canal aparece inteiro.
    assert.ok(t.primeira('pos').firstElementChild.classList.contains('truncate'))
    const canal = t.linha('pos').querySelector('[data-canal]')
    assert.ok(canal.classList.contains('shrink-0') && !canal.classList.contains('truncate'))
    // A bolinha: colada à esquerda da hora, o número e a dica de antes.
    for (const [id, n, dica] of [['perg', '2', '2'], ['recl', '99+', '120'], ['shop', '1', '1']]) {
      const b = t.linha(id).querySelector('[data-bolinha]')
      assert.equal(texto(b), n)
      assert.equal(b.title, `${dica} mensagem(ns) do comprador sem resposta`)
      assert.ok(b.nextElementSibling.hasAttribute('data-hora'), `${id}: logo à esquerda da hora`)
      assert.match(b.className, /h-\[18px\] min-w-\[18px\] .* bg-red-500 /)
      assert.doesNotMatch(b.className, /absolute|ring|-top|-right/)
      for (const c of ['ml-auto', 'flex', 'shrink-0', 'items-center', 'gap-1', 'pl-1']) assert.ok(b.parentElement.classList.contains(c), c)
      assert.doesNotMatch(b.nextElementSibling.className, /\bml-auto\b|\bpl-1\b/)
    }
    assert.equal(t.linha('pos').querySelector('[data-bolinha]'), null, 'sem número, sem bolinha')
    assert.match(texto(t.linha('pos').querySelector('[data-hora]')), /^\d\d:\d\d$/, 'a hora fica')
    // O negrito do nome de quem falta responder continua.
    assert.ok(t.primeira('perg').firstElementChild.classList.contains('font-semibold'))
    assert.ok(t.primeira('igd').firstElementChild.classList.contains('font-medium'))
    t.app.unmount()
  }
  // Na linha escolhida (o fundo na cor do tema) e na Caixa Humano, igual.
  for (const o of [{ selecionada: 'shop' }, { caixa: 'humano' }]) {
    const t = await montar(o)
    assert.equal(t.linha('shop').querySelectorAll('[data-simbolo], img').length, 0)
    const b = t.linha('shop').querySelector('[data-bolinha]')
    assert.equal(texto(b), '1')
    assert.ok(b.nextElementSibling.hasAttribute('data-hora'))
    t.app.unmount()
  }
  // Sem caixa de comentários no Instagram, só o nome.
  {
    const t = await montar({ resumo: { ...RESUMO, canais: [] } })
    assert.equal([...t.primeira('igd').children].length, 2, 'o nome e a hora')
    t.app.unmount()
  }
  // O círculo não muda: o componente e o cabeçalho da conversa aberta.
  {
    assert.match(ler('components/AtendimentoConversa.vue'), /<AtendimentoAvatar\b/)
    const avatar = ler('components/AtendimentoAvatar.vue')
    assert.match(avatar, /<AtendimentoIconePlataforma :plataforma="plataforma"/)
    assert.match(avatar, /absolute -right-1\.5 -top-1/)
    assert.doesNotMatch(ler(ARQUIVO).replace(/^\s*(\/\/|<!--).*$/gm, ''), /AtendimentoAvatar|comprador_avatar/)
  }
  console.log('atendimento-lista-m880: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
