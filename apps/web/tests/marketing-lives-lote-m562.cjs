// Run from apps/web: node tests/marketing-lives-lote-m562.cjs
// M-562 (Harry 06/12/2026, pedido do dono, regra 18): Marketing › Lives inclui e exclui "como na
// tabela de estoque", com a peça comum da M-550 (composables/useSelecaoLote.ts e os
// SelecaoLote*.vue). A tela de VERDADE (components/MarketingLives.vue) é compilada e montada num
// DOM do jsdom, com as peças de verdade e um DUBLÊ do servidor (nenhuma rede, nenhuma live real:
// 7 lives gravadas de mentira, como na produção, e as de "TESTE" criadas pelo próprio teste). A
// recarga sozinha de 30 s é o relógio de mentira (`tique()`). Os TESTES do pedido:
//  (a) 7 cartões com caixinha; "7 lives · 0 selecionadas"; sem "+ Nova live", Editar e lixeira
//      do cartão; recarregar | + Incluir … Selecionar todos | lixeira | contador;
//  (b) + Incluir: 2 lives com link TikTok/Shopee inexistente, Conta "—", sem apresentador,
//      Observação "TESTE"; aguardando/erro, sem arquivo, fora do pagamento; "9 lives";
//      pagamento igual;
//  (c) clicar numa de teste abre a edição e salva como hoje; caixinha, link, "Copiar caminho" e
//      "tentar de novo" não abrem;
//  (d) marcar as 2, esperar 1 min: seguem marcadas; "recarregar" limpa; Selecionar todos: "9
//      lives · 9 selecionadas"; "×" na hora, sem abrir a lixeira;
//  (e) só as 2 → janela com aviso e "Apagar esta live da lista?", Excluir já ligado → Excluir:
//      "2 excluídas"; volta a 7; arquivos e pagamento iguais;
//  (f) gravada + gravando + aguardando → só a aguardando sai; as outras recusadas com motivo e
//      seguem marcadas;
//  (g) sem permissão: desligado, sem "Só administrador"; o servidor que recusa deixa todas
//      marcadas; quem tem só a permissão de Lives (sem ser administrador) consegue.
// E mais: a marcada que some na recarga sai da seleção (e a janela aberta fecha); a janela mostra
// o status de agora; acima de 1.000 a janela avisa e não liga.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables|utils)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}

// As globais do Nuxt que a tela usa (auto-import), trocadas a cada montagem.
const G = {}
const NOMES_GLOBAIS = ['useApi', 'useToasts', 'useCan']
function componente(rel) {
  const fonte = ler(rel)
  const { descriptor, errors } = parse(fonte, { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...NOMES_GLOBAIS, transpile(s.content))(
    requerer, mod, mod.exports, ...NOMES_GLOBAIS.map((n) => (...a) => G[n](...a)),
  )
  return { comp: mod.exports.default, fonte, descriptor }
}
// Os componentes de interface do Nuxt (auto-import) que a tela usa, simples: Button vira <button>
// (o resto dos atributos passa), Input vira <input> com v-model, EmptyState, um aviso.
const UI = {
  Button: Vue.defineComponent({
    props: { size: String, variant: String, as: { type: String, default: 'button' }, asChild: Boolean },
    setup(props, { slots }) { return () => Vue.h('button', { type: 'button', 'data-variante': props.variant || 'default' }, slots.default?.()) },
  }),
  Input: Vue.defineComponent({
    props: { modelValue: [String, Number] },
    emits: ['update:modelValue'],
    setup(props, { emit }) { return () => Vue.h('input', { value: props.modelValue ?? '', onInput: (e) => emit('update:modelValue', e.target.value) }) },
  }),
  EmptyState: Vue.defineComponent({ props: { icon: null, title: String, description: String }, setup(p) { return () => Vue.h('div', { 'data-vazio': '' }, p.title) } }),
}
const PECAS = {
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
}
const { comp: Tela, fonte, descriptor } = componente('../components/MarketingLives.vue')
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // Nenhum texto novo cita o sistema de hoje.
  const novos = fonte.split('\n').filter((l) => /M-562|Incluir|selecao|excluir-varios|naoSai|linhaDaLive|agoraDa/.test(l)).join('\n')
  assert.doesNotMatch(novos, /bling/i)
  // Saíram o "+ Nova live", o Editar e a lixeira do cartão (e o confirm de um por vez).
  assert.doesNotMatch(fonte, /Nova live<|aria-label="Editar"|aria-label="Apagar"|Trash2|Pencil|window\.confirm|method: 'DELETE'/)
  // A peça comum (não outra): o composable, a rota de lote e os três componentes.
  assert.match(script, /import \{ rotaDeLote, useSelecaoLote \} from '~\/composables\/useSelecaoLote'/)
  assert.match(script, /rotaDeLote<Live>\(\{ api, url: '\/api\/marketing\/lives\/excluir-varios', idDe: \(l\) => l\.id \}\)/)
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selecao">/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selecao" \/>/)
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selecao" :item="l" canto \/>/)
  // A peça: feminino, a permissão de hoje (sem "Só administrador"), sem detalhe, sem extras, sem
  // guardar entre páginas, sem limparAo (a aba troca a tela inteira; o recarregar limpa à mão).
  const ini = script.indexOf('const selecao = useSelecaoLote')
  const bloco = script.slice(ini, script.indexOf('\n})\n', ini))
  assert.match(bloco, /singular: 'live',\s*plural: 'lives',\s*genero: 'a',/)
  assert.match(bloco, /pode: canEdit,/)
  assert.doesNotMatch(bloco, /detalhe|guardarEntrePaginas|extras|podeConfirmar|dica|Só administrador|limparAo|botao|verbo/)
  assert.doesNotMatch(fonte, /Só administrador/)
}

// ═══════════════════════════════════════════════ o dublê do servidor
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const quando = (n) => new Date(Date.UTC(2026, 10, 3, 20, 0) + n * 3600000).toISOString()
const LOJAS = [
  { id: uuid(900001), nome: 'Loja TikTok de mentira', plataforma: 'tiktok' },
  { id: uuid(900002), nome: 'Loja Shopee de mentira', plataforma: 'shopee' },
]
function live(n, status, extra = {}) {
  const gravou = status === 'gravada' || status === 'gravando'
  return {
    id: uuid(n), plataforma: 'tiktok', link: `https://www.tiktok.com/@mentira${n}/live`, apresentador: `Apresenta ${n}`,
    integration_id: LOJAS[0].id, loja: LOJAS[0].nome, produtos: 'Mala ABS 28', observacao: null, status,
    titulo: gravou ? `Live de mentira ${n}` : null, canal: gravou ? `mentira${n}` : null, sala_id: null,
    inicio_em: gravou ? quando(n) : null, fim_em: status === 'gravada' ? quando(n + 1) : null,
    duracao_s: status === 'gravada' ? 3600 : null, arquivo: gravou ? `/Users/mentira/lives/${n}.ts` : null,
    tamanho_bytes: status === 'gravada' ? 123456789 : null,
    metricas: gravou ? { espectadores_pico: 80 + n, curtidas: 10, comentarios: 2, serie: [[0, 5, 0], [60, 9, 0]] } : null,
    erro: null, robo_visto_em: gravou ? quando(n + 1) : null, created_at: quando(n - 2), created_by_nome: 'Pessoa de mentira',
    ...extra,
  }
}
function dubleServidor({ lives = Array.from({ length: 7 }, (_, i) => live(i + 1, 'gravada')), recusarLote = null } = {}) {
  let seq = 800000
  const banco = { lives: lives.map((l) => structuredClone(l)) }
  const calls = []
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined })
    if (method === 'GET' && url === '/api/marketing/lives') {
      return [...banco.lives].sort((a, b) => b.created_at.localeCompare(a.created_at)).map((l) => structuredClone(l))
    }
    if (method === 'GET' && url === '/api/marketing/lives/lojas') return structuredClone(LOJAS)
    if (method === 'POST' && url === '/api/marketing/lives') {
      const b = opts.body
      const plataforma = /tiktok\.com/.test(b.link) ? 'tiktok' : 'shopee'
      const loja = LOJAS.find((x) => x.id === b.integration_id)
      const l = {
        ...live(++seq, 'aguardando'), plataforma, link: b.link, apresentador: b.apresentador || null,
        integration_id: b.integration_id, loja: loja?.nome ?? null, produtos: b.produtos || null,
        observacao: b.observacao || null, created_at: new Date(Date.UTC(2026, 11, 7, 12) + seq).toISOString(), created_by_nome: 'Eu',
      }
      banco.lives.push(l)
      return structuredClone(l)
    }
    let m = /^\/api\/marketing\/lives\/([^/]+)$/.exec(url)
    if (m && method === 'PATCH') {
      const l = banco.lives.find((x) => x.id === m[1])
      if (!l) throw erro(404, { code: 'live_nao_encontrada' })
      Object.assign(l, { ...opts.body, apresentador: opts.body.apresentador || null, produtos: opts.body.produtos || null, observacao: opts.body.observacao || null })
      return structuredClone(l)
    }
    m = /^\/api\/marketing\/lives\/([^/]+)\/regravar$/.exec(url)
    if (m && method === 'POST') {
      const l = banco.lives.find((x) => x.id === m[1])
      if (!l || l.status !== 'erro') throw erro(409, { code: 'live_nao_deu_erro' })
      Object.assign(l, { status: 'aguardando', erro: null })
      return structuredClone(l)
    }
    if (url === '/api/marketing/lives/excluir-varios' && method === 'POST') {
      if (recusarLote) throw recusarLote
      assert.equal(opts.body.so_conferir, undefined, 'a tela não pede o "só conferir"')
      assert.deepEqual(opts.body.confirmados, [], 'nada vai como confirmado (sem detalhe por item)')
      assert.deepEqual(opts.body.vistos, {}, 'nenhum detalhe visto')
      const excluidos = []
      const recusados = []
      for (const id of opts.body.ids) {
        const l = banco.lives.find((x) => x.id === id)
        if (!l) recusados.push({ id, nome: id, motivo: 'Live não encontrada.' })
        else if (l.status === 'gravada' || l.status === 'gravando') recusados.push({ id, nome: l.titulo, motivo: `Live ${l.status} não sai.` })
        else {
          banco.lives = banco.lives.filter((x) => x.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    throw new Error(`chamada inesperada: ${method} ${url}`)
  }
  return { api, calls, banco }
}
// "O pagamento por equipe": as gravadas (a base do pagamento), por conta, com o arquivo de cada uma.
const pagamento = (banco) => banco.lives.filter((l) => l.status === 'gravada')
  .map((l) => `${l.loja} · ${l.id} · ${l.arquivo} · ${l.duracao_s}`).sort()

// ═══════════════════════════════════════════════ a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()
const dataHora = (iso) => (iso ? new Date(iso).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—')

// A recarga sozinha de 30 s: o relógio de mentira guarda o que a tela agendou.
const relogios = []
globalThis.setInterval = (fn, ms) => { relogios.push({ fn, ms, vivo: true }); return relogios.length }
globalThis.clearInterval = (id) => { if (relogios[id - 1]) relogios[id - 1].vivo = false }
// "Copiar caminho" (a área de transferência do navegador).
const copiados = []
if (!globalThis.navigator) Object.defineProperty(globalThis, 'navigator', { value: {}, configurable: true })
Object.defineProperty(globalThis.navigator, 'clipboard', { value: { writeText: async (t) => { copiados.push(t) } }, configurable: true })

function montar({ servidor = dubleServidor(), pode = { criativos: true, lives: false } } = {}) {
  const avisos = []
  G.useApi = () => ({ api: servidor.api })
  G.useToasts = () => Object.fromEntries(['success', 'error', 'warning', 'info'].map((k) => [k, (...a) => avisos.push([k, ...a])]))
  G.useCan = (recurso, acao) => Vue.computed(() => acao === 'edit' && ((recurso === 'marketing_criativos' && pode.criativos) || (recurso === 'marketing_lives' && pode.lives)))

  const el = document.createElement('div')
  document.body.appendChild(el)
  // O link da live abre outra aba no navegador; aqui, só não navega.
  el.addEventListener('click', (e) => { if (e.target.closest?.('a')) e.preventDefault() }, true)
  const antes = relogios.length
  const app = Vue.createApp(Tela)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries({ ...UI, ...PECAS })) app.component(n, c)
  app.mount(el)

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor, evento = 'input') => {
    assert.ok(no, 'achou o campo')
    no.value = valor
    no.dispatchEvent(new window.Event(evento, { bubbles: true }))
    await esperar()
  }
  const cartoes = () => $$('li[data-live]')
  const cartao = (id) => $(`li[data-live="${id}"]`)
  const caixa = (id) => cartao(id)?.querySelector('input[data-selecionar]')
  const marcadas = () => cartoes().filter((c) => c.querySelector('input[data-selecionar]')?.checked).map((c) => c.dataset.live)
  const contador = () => texto($('[data-contador]')).replace(/\s*×$/, '')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const linhasDaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') || [])].map(texto)
  const excluir = () => naJanela('[data-acao="confirmar-selecao"]')
  const edicao = () => document.querySelector('section[role="dialog"][aria-labelledby="live-titulo"]')
  const tituloEdicao = () => texto(edicao()?.querySelector('#live-titulo'))
  const botaoDaEdicao = (rotulo) => [...(edicao()?.querySelectorAll('button') || [])].find((b) => texto(b) === rotulo)
  const fecharEdicao = async () => clicar(botaoDaEdicao('Cancelar'))
  const posts = () => servidor.calls.filter((c) => c.url === '/api/marketing/lives/excluir-varios')
  const leituras = () => servidor.calls.filter((c) => c.method === 'GET' && c.url === '/api/marketing/lives').length
  // A recarga sozinha de 30 s (o relógio que a tela agendou, uma vez).
  const tique = async () => {
    const r = relogios.slice(antes).filter((x) => x.vivo)
    assert.equal(r.length, 1, 'um relógio da tela')
    assert.equal(r[0].ms, 30000, 'a cada 30 s')
    r[0].fn()
    await esperar()
  }
  return {
    el, $, $$, clicar, digitar, cartoes, cartao, caixa, marcadas, contador, lixeira, janela, naJanela,
    linhasDaJanela, excluir, edicao, tituloEdicao, botaoDaEdicao, fecharEdicao, posts, leituras, tique, servidor, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── (a)–(e): a tela como na produção (7 gravadas) e as 2 lives de teste
  {
    const t = montar()
    await esperar()
    const pagoAntes = pagamento(t.servidor.banco)
    assert.equal(pagoAntes.length, 7)

    // (a) 7 cartões, cada um com a caixinha (no canto); "7 lives · 0 selecionadas".
    assert.equal(t.cartoes().length, 7)
    assert.ok(t.cartoes().every((c) => c.querySelector('[data-caixa-selecao] input[data-selecionar]')), 'caixinha em todo cartão')
    assert.ok(t.cartoes().every((c) => c.classList.contains('relative') && c.querySelector('[data-caixa-selecao]').className.includes('absolute left-2 top-2')), 'no canto de cima à esquerda')
    assert.equal(t.contador(), '7 lives · 0 selecionadas')
    assert.equal(t.lixeira().disabled, true, 'lixeira apagada sem marcadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    // Sem "+ Nova live", Editar e lixeira do cartão; a única lixeira é a da barra.
    assert.doesNotMatch(texto(t.el), /Nova live/)
    assert.equal(t.$$('[aria-label="Editar"], [aria-label="Apagar"]').length, 0)
    assert.equal(t.$$('[data-icone="Trash2"]').length, 1)
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'))
    // A barra, nesta ordem: recarregar | + Incluir … Selecionar todos | lixeira | contador.
    const barra = t.$('[data-barra="lives"]')
    const ordem = ['[data-acao="recarregar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...barra.querySelectorAll('*')].indexOf(barra.querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `recarregar | + Incluir … Selecionar todos | lixeira | contador (${ordem})`)
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.ok(t.$('[data-acao="incluir"] [data-icone="Plus"]'), 'o "+" do Incluir')
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/, '+ Incluir branco')
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    // O resto do cartão e do topo não mudou.
    assert.match(texto(t.el), /Cole o link de compartilhar da live \(Shopee ou TikTok\)/)
    assert.match(texto(t.el), /0 gravando · 0 aguardando · 7 gravada\(s\) · 0 com erro/)
    const c1 = t.cartao(uuid(1))
    for (const parte of ['Gravada', 'TikTok', 'Live de mentira 1', '· mentira1', 'Apresenta: Apresenta 1', 'Conta: Loja TikTok de mentira',
      'por Pessoa de mentira', 'Produtos: Mala ABS 28', 'Início → fim', 'Espectadores (pico · média)', 'Curtidas · comentários',
      'Audiência ao longo da live', 'Arquivo no Mac mini:', '/Users/mentira/lives/1.ts']) {
      assert.ok(texto(c1).includes(parte), `o cartão segue com "${parte}"`)
    }
    assert.ok(c1.querySelector('a[href="https://www.tiktok.com/@mentira1/live"]'), 'o link')
    assert.ok(c1.querySelector('[aria-label="Copiar caminho"]'))

    // (b) + Incluir abre a janela de cadastro de hoje ("Nova live"); 2 lives de teste.
    const criar = async (link) => {
      await t.clicar('[data-acao="incluir"]')
      assert.equal(t.tituloEdicao(), 'Nova live')
      await t.digitar(t.edicao().querySelector('#live-link'), link)
      assert.equal(t.edicao().querySelector('#live-loja').value, '', 'Conta "—"')
      assert.equal(t.edicao().querySelector('#live-apresentador').value, '', 'sem apresentador')
      await t.digitar(t.edicao().querySelector('#live-obs'), 'TESTE')
      await t.clicar(t.botaoDaEdicao('Cadastrar'))
      assert.equal(t.edicao(), null, 'a janela fechou')
    }
    await criar('https://www.tiktok.com/@zzteste-m562-inexistente/live')
    await criar('https://live.shopee.com.br/share?from=live&session=000000562')
    const criados = t.servidor.calls.filter((c) => c.url === '/api/marketing/lives' && c.method === 'POST')
    assert.deepEqual(criados.map((c) => c.body), [
      { link: 'https://www.tiktok.com/@zzteste-m562-inexistente/live', apresentador: '', integration_id: null, produtos: '', observacao: 'TESTE' },
      { link: 'https://live.shopee.com.br/share?from=live&session=000000562', apresentador: '', integration_id: null, produtos: '', observacao: 'TESTE' },
    ], 'o mesmo corpo de hoje')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    const [tk, sp] = t.servidor.banco.lives.filter((l) => l.observacao === 'TESTE').map((l) => l.id)
    // O robô não acha a da Shopee: erro. A do TikTok segue aguardando. Nenhuma com arquivo.
    Object.assign(t.servidor.banco.lives.find((l) => l.id === sp), { status: 'erro', erro: 'a live não começou' })
    await t.clicar('[data-acao="recarregar"]')
    assert.match(texto(t.el), /0 gravando · 1 aguardando · 7 gravada\(s\) · 1 com erro/)
    assert.ok([tk, sp].every((id) => t.servidor.banco.lives.find((l) => l.id === id).arquivo === null), 'sem arquivo')
    assert.deepEqual(pagamento(t.servidor.banco), pagoAntes, 'fora do pagamento: igual')

    // (c) Clicar na de teste abre a edição e salva como hoje.
    await t.clicar(t.cartao(tk).querySelector('span.font-medium'))
    assert.equal(t.tituloEdicao(), 'Editar live')
    assert.equal(t.edicao().querySelector('#live-link').value, 'https://www.tiktok.com/@zzteste-m562-inexistente/live')
    await t.digitar(t.edicao().querySelector('#live-obs'), 'TESTE editado')
    await t.clicar(t.botaoDaEdicao('Salvar'))
    const patch = t.servidor.calls.filter((c) => c.method === 'PATCH')
    assert.deepEqual(patch.map((c) => [c.url, c.body]), [[`/api/marketing/lives/${tk}`,
      { link: 'https://www.tiktok.com/@zzteste-m562-inexistente/live', apresentador: '', integration_id: null, produtos: '', observacao: 'TESTE editado' }]])
    assert.equal(t.edicao(), null)
    assert.ok(texto(t.cartao(tk)).includes('TESTE editado'))
    assert.ok(t.avisos.some(([k, m]) => k === 'success' && m === 'Live atualizada'))
    // A caixinha, o link, "Copiar caminho" e "tentar de novo" não abrem.
    await t.clicar(t.caixa(tk))
    assert.equal(t.edicao(), null, 'a caixinha só marca')
    assert.deepEqual(t.marcadas(), [tk])
    await t.clicar(t.caixa(tk))
    await t.clicar(t.cartao(tk).querySelector('a'))
    assert.equal(t.edicao(), null, 'o link não abre')
    await t.clicar(t.cartao(uuid(1)).querySelector('[aria-label="Copiar caminho"]'))
    assert.equal(t.edicao(), null, '"Copiar caminho" não abre')
    assert.deepEqual(copiados, ['/Users/mentira/lives/1.ts'], 'e copia como hoje')
    const tentar = [...t.cartao(sp).querySelectorAll('button')].find((b) => texto(b) === 'tentar de novo')
    assert.ok(tentar, '"tentar de novo" no cartão da que deu erro')
    await t.clicar(tentar)
    assert.equal(t.edicao(), null, '"tentar de novo" não abre')
    assert.equal(t.servidor.banco.lives.find((l) => l.id === sp).status, 'aguardando', 'e manda gravar de novo, como hoje')
    // O robô tenta e dá erro de novo (a de teste segue fora do pagamento).
    Object.assign(t.servidor.banco.lives.find((l) => l.id === sp), { status: 'erro', erro: 'a live não começou' })
    // Gravada também abre a edição (o link fica travado, como hoje).
    await t.clicar(t.cartao(uuid(2)).querySelector('p.text-sm'))
    assert.equal(t.tituloEdicao(), 'Editar live')
    assert.equal(t.edicao().querySelector('#live-link').disabled, true)
    await t.fecharEdicao()

    // (d) Marcar as 2 e esperar 1 min (2 recargas sozinhas): seguem marcadas.
    await t.clicar(t.caixa(tk))
    await t.clicar(t.caixa(sp))
    assert.equal(t.contador(), '9 lives · 2 selecionadas')
    const lidas = t.leituras()
    await t.tique()
    await t.tique()
    assert.equal(t.leituras(), lidas + 2, 'releu 2 vezes')
    assert.deepEqual(t.marcadas().sort(), [tk, sp].sort(), 'a recarga sozinha não desmarca')
    assert.equal(t.contador(), '9 lives · 2 selecionadas')
    // "recarregar" limpa.
    await t.clicar('[data-acao="recarregar"]')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])
    // Selecionar todos: "9 lives · 9 selecionadas"; o × limpa na hora, sem abrir a lixeira.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '9 lives · 9 selecionadas')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '9 lives · 0 selecionadas')
    assert.equal(t.janela(), null, 'o × não abre a lixeira')
    assert.equal(t.posts().length, 0, 'nada foi ao servidor')

    // (e) Só as 2 → a janela: as 2 (status · plataforma · título · conta · início), o aviso e a
    // pergunta de antes; Excluir já ligado (sem conferência por item).
    await t.clicar(t.caixa(tk))
    await t.clicar(t.caixa(sp))
    await t.clicar(t.lixeira())
    assert.ok(t.janela(), 'a janela abriu')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Apagar esta live da lista?')
    assert.deepEqual(t.linhasDaJanela(), [
      'Erro · Shopee · Live sem título ainda · — · —',
      'Aguardando · TikTok · Live sem título ainda · — · —',
    ], 'só as 2, como estão')
    assert.equal(t.naJanela('[data-nao-sai]'), null, 'nenhuma "não sai"')
    assert.equal(texto(t.naJanela('[data-aviso="pagamento"]')), 'Estas lives são a base do pagamento das lives gravadas. Excluir tira a live do pagamento.')
    assert.equal(t.naJanela('[data-aviso="detalhe-carregando"]'), null, 'sem "Conferindo…"')
    assert.equal(texto(t.excluir()), 'Excluir')
    assert.equal(t.excluir().disabled, false, 'Excluir já ligado')
    assert.equal(t.posts().length, 0, 'abrir a janela não chama o servidor')
    await t.clicar(t.excluir())
    assert.deepEqual(t.posts().map((c) => c.body), [{ ids: [sp, tk], confirmados: [], vistos: {} }], 'só as 2')
    assert.equal(t.janela(), null)
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '7 lives · 0 selecionadas', 'volta a 7')
    assert.equal(t.cartoes().length, 7)
    assert.deepEqual(pagamento(t.servidor.banco), pagoAntes, 'arquivos e pagamento iguais')
    assert.equal(t.servidor.calls.filter((c) => c.method === 'DELETE').length, 0)
    t.fechar()
  }

  // ─────────────── (f) gravada + gravando + aguardando: só a aguardando sai
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'gravando'), live(3, 'aguardando', { observacao: 'TESTE' })] })
    const t = montar({ servidor })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '3 lives · 3 selecionadas')
    await t.clicar(t.lixeira())
    const linhas = t.linhasDaJanela()
    assert.deepEqual(linhas, [
      'Aguardando · TikTok · Live sem título ainda · Loja TikTok de mentira · —',
      `Gravando · TikTok · Live de mentira 2 · Loja TikTok de mentira · ${dataHora(quando(2))} — não sai`,
      `Gravada · TikTok · Live de mentira 1 · Loja TikTok de mentira · ${dataHora(quando(1))} — não sai`,
    ])
    assert.equal(t.excluir().disabled, false, 'Excluir liga logo (o servidor recusa as que não saem)')
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída; 2 recusadas:')
    assert.deepEqual(t.$$('[data-lista-recusados] li').map(texto), [
      `${linhas[1].replace(' — não sai', '')}: Live gravando não sai.`,
      `${linhas[2].replace(' — não sai', '')}: Live gravada não sai.`,
    ])
    assert.deepEqual(t.marcadas().sort(), [uuid(1), uuid(2)].sort(), 'as recusadas seguem marcadas')
    assert.equal(t.contador(), '2 lives · 2 selecionadas')
    assert.deepEqual(servidor.banco.lives.map((l) => [l.status, l.arquivo]), [['gravada', '/Users/mentira/lives/1.ts'], ['gravando', '/Users/mentira/lives/2.ts']])
    t.fechar()
  }

  // ─────────────── a recarga de 30 s: a marcada que some sai; a janela segue a live de agora
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'aguardando'), live(3, 'aguardando')] })
    const t = montar({ servidor })
    await esperar()
    await t.clicar(t.caixa(uuid(2)))
    await t.clicar(t.caixa(uuid(3)))
    await t.clicar(t.lixeira())
    assert.equal(t.naJanela('[data-nao-sai]'), null)
    // O robô começa a gravar a 2 com a janela aberta: na recarga, a janela mostra "não sai".
    Object.assign(servidor.banco.lives.find((l) => l.id === uuid(2)), { status: 'gravando', inicio_em: quando(5) })
    await t.tique()
    assert.ok(t.janela(), 'a janela segue aberta')
    assert.ok(t.linhasDaJanela().some((x) => x.startsWith('Gravando · ') && x.endsWith('— não sai')), 'o status de agora')
    // Outra pessoa apagou a 3: na recarga ela sai da seleção e a janela fecha.
    servidor.banco.lives = servidor.banco.lives.filter((l) => l.id !== uuid(3))
    await t.tique()
    assert.equal(t.janela(), null, 'a janela fecha quando a seleção perde uma live')
    assert.deepEqual(t.marcadas(), [uuid(2)])
    assert.equal(t.contador(), '2 lives · 1 selecionada')
    assert.equal(t.posts().length, 0)
    t.fechar()
    // Trocar de aba desmonta a tela: na volta, nada marcado.
    const t2 = montar({ servidor })
    await esperar()
    assert.equal(t2.contador(), '2 lives · 0 selecionadas')
    t2.fechar()
  }

  // ─────────────── (g) sem permissão: tudo desligado, sem "Só administrador"
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'erro', { erro: 'x' })] })
    const t = montar({ servidor, pode: { criativos: false, lives: false } })
    await esperar()
    assert.equal(t.contador(), '2 lives · 0 selecionadas')
    const incluir = t.$('[data-acao="incluir"]')
    assert.equal(incluir.disabled, true, '+ Incluir desligado')
    assert.equal(incluir.title, 'Sem permissão')
    assert.ok(t.cartoes().every((c) => c.querySelector('input[data-selecionar]').disabled), 'caixinhas desligadas')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão')
    assert.doesNotMatch(t.el.innerHTML, /Só administrador/)
    await t.clicar(t.cartao(uuid(1)).querySelector('span.font-medium'))
    assert.equal(t.edicao(), null, 'o clique que edita, desligado')
    assert.equal(t.cartao(uuid(1)).getAttribute('tabindex'), null)
    assert.doesNotMatch(t.cartao(uuid(1)).className, /cursor-pointer/)
    assert.ok(![...t.cartao(uuid(2)).querySelectorAll('button')].some((b) => texto(b) === 'tentar de novo'), '"tentar de novo" só para quem edita, como hoje')
    await t.clicar(t.caixa(uuid(2)))
    assert.deepEqual(t.marcadas(), [])
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── (g) o servidor que recusa (403): todas seguem marcadas, com o motivo
  {
    const servidor = dubleServidor({
      lives: [live(1, 'aguardando'), live(2, 'erro')],
      recusarLote: erro(403, { code: 'forbidden', resource: 'marketing_lives', action: 'edit' }),
    })
    const t = montar({ servidor })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.ok(t.$$('[data-lista-recusados] li').every((li) => texto(li).endsWith(': Sem permissão.')))
    assert.equal(t.contador(), '2 lives · 2 selecionadas')
    assert.equal(servidor.banco.lives.length, 2)
    t.fechar()
  }

  // ─────────────── (g) a equipe só com a permissão de Lives (sem ser administrador) consegue
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada'), live(2, 'aguardando', { observacao: 'TESTE' })] })
    const t = montar({ servidor, pode: { criativos: false, lives: true } })
    await esperar()
    assert.equal(t.$('[data-acao="incluir"]').disabled, false)
    await t.clicar(t.cartao(uuid(2)).querySelector('span.font-medium'))
    assert.equal(t.tituloEdicao(), 'Editar live', 'o cartão abre')
    await t.fecharEdicao()
    await t.clicar(t.caixa(uuid(2)))
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluída.')
    assert.equal(t.contador(), '1 live · 0 selecionadas')
    t.fechar()
  }

  // ─────────────── acima de 1.000: a janela avisa e não liga; nada vai ao servidor
  {
    const servidor = dubleServidor({ lives: Array.from({ length: 1001 }, (_, i) => live(i + 1, 'aguardando')) })
    const t = montar({ servidor })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 lives · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(t.excluir().disabled, true)
    await t.clicar(t.excluir())
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  console.log('marketing-lives-lote-m562: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
