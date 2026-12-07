// Run from apps/web: node tests/marketing-roteiros-lote-m561.cjs
// M-561 (Harry 06/12/2026, pedido do dono, regra 18): Marketing › Roteiros e Personagens incluem
// e excluem "como no Estoque", com a peça comum da M-550 (composables/useSelecaoLote.ts e os
// SelecaoLote*.vue). A tela de VERDADE (components/MarketingRoteiros.vue) é compilada e montada
// num DOM do jsdom, com as peças de verdade e um DUBLÊ do servidor (nenhuma rede, nenhum roteiro
// real: 938 roteiros e 27 personagens de mentira e os "ZZTESTE" criados pelo próprio teste). Os
// TESTES do pedido:
//  (a) Roteiros: filtro | + Incluir; à direita Selecionar todos | lixeira | "938 roteiros · 0
//      selecionados"; sem o "+" amarelo nem a lixeira dentro do roteiro;
//  (b) + Incluir cria como hoje ("Roteiro sem título", aberto no editor) e vira "ZZTESTE-0612-1";
//      -2 e -3 também;
//  (c) o texto de -1 abre o editor; a caixinha não; marcar 1: "1 selecionado"; o × limpa;
//  (d) filtro "ZZTESTE-0612": "3 roteiros"; Selecionar todos: "3 selecionados"; trocar o filtro
//      limpa;
//  (e) -3 aberto e mudado sem salvar; -1 e -2 marcados; a janela só com os 2, Excluir já ligado;
//      Excluir: os 2 saem; -3 segue aberto com a mudança;
//  (f) excluir -3: o editor fecha; "0 roteiros" com o filtro; sem filtro, o total anotado + os
//      roteiros novos que entraram no meio;
//  (g) Personagens: "27 personagens", sem o cartão "novo personagem"; + Incluir cria
//      "ZZTESTE-0612-P" só com o mínimo de hoje; o cartão abre; a caixinha não;
//  (h) só ele marcado: a janela só com ele; Excluir: saiu, o contador volta ao anotado, os
//      roteiros são relidos;
//  (i) quem edita Criativos (sem ser administrador) vê + Incluir, caixinhas e lixeira ligados.
// E a exclusão de vários da peça: o recusado volta com o motivo e segue marcado; acima de 1.000
// a janela avisa e não liga; sem a permissão de hoje, tudo desligado com a dica; a rota que
// recusa (403) deixa todos marcados; trocar a sub-aba limpa.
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
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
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
const PECAS = {
  SelecaoLoteBarra: componente('../components/SelecaoLoteBarra.vue').comp,
  SelecaoLoteCaixa: componente('../components/SelecaoLoteCaixa.vue').comp,
  SelecaoLoteResultado: componente('../components/SelecaoLoteResultado.vue').comp,
}
const { comp: Tela, fonte, descriptor } = componente('../components/MarketingRoteiros.vue')
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // Nenhum texto novo cita o sistema de hoje.
  const novos = fonte.split('\n').filter((l) => /M-561|Incluir|selRoteiros|selPersonagens|excluir-varios|reler|depoisDeExcluir/.test(l)).join('\n')
  assert.doesNotMatch(novos, /bling/i)
  // Saíram as lixeiras de um por vez (dentro do roteiro e da ficha), o "+" amarelo e o cartão
  // "novo personagem".
  assert.doesNotMatch(fonte, /apagarRoteiro|apagarPersonagem|title="Apagar roteiro"|Trash2|title="Novo roteiro"/)
  assert.doesNotMatch(tpl, /<Plus class="size-5" \/> novo personagem/)
  assert.doesNotMatch(script, /method: 'DELETE' \}\)\s*\n\s*roteiros\.value = roteiros\.value\.filter/)
  assert.doesNotMatch(script, /\/api\/marketing\/personagens\/\$\{p\.id\}`, \{ method: 'DELETE'/)
  // A peça comum (não outra): o composable, as rotas de lote e os três componentes, duas vezes.
  assert.match(script, /import \{ numeroLote, rotaDeLote, useSelecaoLote \} from '~\/composables\/useSelecaoLote'/)
  assert.match(script, /rotaDeLote<Roteiro>\(\{ api, url: '\/api\/marketing\/roteiros\/excluir-varios', idDe: \(r\) => r\.id \}\)/)
  assert.match(script, /rotaDeLote<Personagem>\(\{ api, url: '\/api\/marketing\/personagens\/excluir-varios', idDe: \(p\) => p\.id \}\)/)
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selRoteiros" \/>/)
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selPersonagens" \/>/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selRoteiros" \/>/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selPersonagens" \/>/)
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selRoteiros" :item="r" class="shrink-0 pl-2 pt-1\.5" \/>/)
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selPersonagens" :item="p" canto \/>/)
  // O texto (e só ele) abre: a linha e o cartão deixaram de ser um <button> com a caixinha dentro.
  assert.doesNotMatch(tpl, /<button\s+v-for="r in listaFiltrada"/)
  assert.doesNotMatch(tpl, /<button\s+v-for="p in personagens"/)
  // As duas peças: masculino, as permissões de hoje (edit de Criativos), sem detalhe, sem extras,
  // sem guardar entre páginas; o filtro e a sub-aba limpam.
  for (const [nome, sing, plur, limpar] of [
    ['selRoteiros', 'roteiro', 'roteiros', 'limparAo: \\[q, secao\\]'],
    ['selPersonagens', 'personagem', 'personagens', 'limparAo: \\[secao\\]'],
  ]) {
    const ini = script.indexOf(`const ${nome} = useSelecaoLote`)
    const bloco = script.slice(ini, script.indexOf('\n})\n', ini))
    assert.match(bloco, new RegExp(`singular: '${sing}',\\s*plural: '${plur}',\\s*${limpar},`))
    assert.match(bloco, /pode: canEdit,/)
    assert.doesNotMatch(bloco, /genero|detalhe|guardarEntrePaginas|extras|podeConfirmar|dica|Só administrador/)
  }
  // + Incluir: branco (sem btn-primary), um em cada barra, só para quem edita (como hoje).
  assert.equal((tpl.match(/v-if="canEdit"\s+type="button"\s+class="btn btn-sm h-7 py-0"[\s\S]{0,80}?data-acao="incluir"/g) || []).length, 2)
}

// ═══════════════════════════════════════════════ o dublê do servidor
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const dia = (n) => new Date(Date.UTC(2026, 0, 1) + n * 60000).toISOString()
function roteiro(n, titulo, extra = {}) {
  return {
    id: uuid(n), titulo, texto: `texto ${n}`, marca: null, marca_id: null, product_id: null, sku: null,
    equipe_destino: null, origem_id: null, criado_pela_equipe: null, tipo_conteudo: 'historia', ativo: true,
    referencias: [], personagens: [], created_at: dia(n), ...extra,
  }
}
function personagem(n, nome, extra = {}) {
  return { id: uuid(500000 + n), nome, descricao: null, referencia: null, video_url: null, ativo: true, imagens: [], vozes: [], created_at: dia(n), ...extra }
}
function dubleServidor({ roteiros = 938, personagens = 27, presos = {}, recusarLote = null } = {}) {
  let seq = 900000
  const banco = {
    roteiros: Array.from({ length: roteiros }, (_, i) => roteiro(i + 1, `Roteiro de mentira ${i + 1}`)),
    personagens: Array.from({ length: personagens }, (_, i) => personagem(i + 1, `Persona ${String(i + 1).padStart(2, '0')}`)),
  }
  const calls = []
  const ordenados = () => [...banco.roteiros].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined })
    if (method === 'GET') {
      if (url === '/api/marketing/roteiros') return ordenados().map((r) => structuredClone(r))
      if (url === '/api/marketing/personagens') return [...banco.personagens].sort((a, b) => a.nome.localeCompare(b.nome)).map((p) => structuredClone(p))
      if (url === '/api/marketing/roteiros/destinos') return []
      if (url === '/api/marcas?ativo=true') return []
      if (url === '/api/marketing/personagens/requisicoes' || url === '/api/marketing/roteiros/requisicoes') return { requisicoes: [] }
    }
    if (url === '/api/marketing/roteiros' && method === 'POST') {
      const r = roteiro(++seq, opts.body.titulo)
      banco.roteiros.push(r)
      return structuredClone(r)
    }
    if (url === '/api/marketing/personagens' && method === 'POST') {
      const p = personagem(++seq, opts.body.nome.trim())
      banco.personagens.push(p)
      return structuredClone(p)
    }
    const m = /^\/api\/marketing\/roteiros\/([^/]+)$/.exec(url)
    if (m && method === 'PATCH') {
      const r = banco.roteiros.find((x) => x.id === m[1])
      if (!r) throw erro(404, { code: 'roteiro_nao_encontrado' })
      Object.assign(r, opts.body)
      return structuredClone(r)
    }
    const lote = /^\/api\/marketing\/(roteiros|personagens)\/excluir-varios$/.exec(url)
    if (lote && method === 'POST') {
      if (recusarLote) throw recusarLote
      assert.equal(opts.body.so_conferir, undefined, 'a tela não pede o "só conferir"')
      assert.deepEqual(opts.body.confirmados, [], 'nada vai como confirmado (sem detalhe por item)')
      const lista = lote[1] === 'roteiros' ? 'roteiros' : 'personagens'
      const excluidos = []
      const recusados = []
      for (const id of opts.body.ids) {
        const x = banco[lista].find((y) => y.id === id)
        if (!x) recusados.push({ id, nome: id, motivo: lista === 'roteiros' ? 'Esse roteiro não existe mais.' : 'Esse personagem não existe mais.' })
        else if (presos[id]) recusados.push({ id, nome: x.titulo || x.nome, motivo: presos[id] })
        else {
          banco[lista] = banco[lista].filter((y) => y.id !== id)
          if (lista === 'personagens') for (const r of banco.roteiros) r.personagens = r.personagens.filter((p) => p.id !== id)
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    throw new Error(`chamada inesperada: ${method} ${url}`)
  }
  return { api, calls, banco }
}

// ═══════════════════════════════════════════════ a montagem
const esperar = async () => {
  for (let i = 0; i < 8; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent || '').replace(/\s+/g, ' ').trim()

function montar({ servidor = dubleServidor(), podeEditar = true } = {}) {
  const avisos = []
  G.useApi = () => ({ api: servidor.api })
  G.useToasts = () => Object.fromEntries(['success', 'error', 'warning', 'info'].map((k) => [k, (...a) => avisos.push([k, ...a])]))
  G.useCan = (recurso, acao) => Vue.computed(() => podeEditar && recurso === 'marketing_criativos' && acao === 'edit')

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Tela, { foco: null })
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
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
    no.value = valor
    no.dispatchEvent(new window.Event(evento, { bubbles: true }))
    await esperar()
  }
  const aba = (nome) => $$('.aba-padrao').find((b) => texto(b).startsWith(nome))
  const filtro = () => $('[data-barra="roteiros"] input[placeholder="filtrar…"]')
  const linha = (titulo) => $$('[data-roteiro]').find((d) => texto(d.querySelector('[data-abrir-roteiro] span.truncate')) === titulo)
  const caixa = (titulo) => linha(titulo)?.querySelector('input[data-selecionar]')
  const cartao = (nome) => $$('[data-personagem]').find((d) => texto(d.querySelector('[data-abrir-personagem] span.truncate')) === nome)
  const caixaCartao = (nome) => cartao(nome)?.querySelector('input[data-selecionar]')
  const titulos = () => $$('[data-roteiro] [data-abrir-roteiro] span.truncate').map(texto)
  const marcados = () => $$('[data-roteiro], [data-personagem]').filter((d) => d.querySelector('input[data-selecionar]')?.checked).map((d) => texto(d.querySelector('span.truncate')))
  const contador = () => texto($('[data-contador]')).replace(/\s*×$/, '')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const nomesNaJanela = () => [...(janela()?.querySelectorAll('[data-lista-selecao] li') || [])].map(texto)
  const excluir = () => naJanela('[data-acao="confirmar-selecao"]')
  const tituloAberto = () => $('input[placeholder="Título do roteiro"]')?.value ?? null
  const textoAberto = () => $('textarea[placeholder^="Cena, fala"]')
  const posts = (qual = 'roteiros') => servidor.calls.filter((c) => c.url === `/api/marketing/${qual}/excluir-varios`)
  return {
    el, $, $$, clicar, digitar, aba, filtro, linha, caixa, cartao, caixaCartao, titulos, marcados, contador,
    lixeira, janela, naJanela, nomesNaJanela, excluir, tituloAberto, textoAberto, posts, servidor, avisos,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── (a)–(f) Roteiros
  {
    const t = montar()
    await esperar()
    // (a) a barra, nesta ordem: filtro | + Incluir … Selecionar todos | lixeira | contador.
    const barra = t.$('[data-barra="roteiros"]')
    const ordem = ['input[placeholder="filtrar…"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...barra.querySelectorAll('*')].indexOf(barra.querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `filtro | + Incluir … Selecionar todos | lixeira | contador (${ordem})`)
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/, '+ Incluir branco')
    assert.equal(barra.querySelectorAll('.btn-primary').length, 0, 'sem o "+" amarelo')
    assert.equal(t.contador(), '938 roteiros · 0 selecionados', 'o total real')
    assert.equal(t.lixeira().disabled, true, 'lixeira apagada sem marcados')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null)
    assert.equal(t.titulos().length, 938)
    // O primeiro abre sozinho, como hoje; dentro do roteiro não há lixeira.
    assert.equal(t.tituloAberto(), 'Roteiro de mentira 938')
    assert.equal(t.$$('[title="Apagar roteiro"], [data-icone="Trash2"]').length, 1, 'só a lixeira da barra')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'))

    // (b) + Incluir cria como hoje ("Roteiro sem título", aberto); o título vira ZZTESTE-0612-n.
    const anotado = 938
    for (const n of [1, 2, 3]) {
      await t.clicar('[data-acao="incluir"]')
      assert.equal(t.tituloAberto(), 'Roteiro sem título', 'abre o novo no editor')
      await t.digitar(t.$('input[placeholder="Título do roteiro"]'), `ZZTESTE-0612-${n}`, 'change')
    }
    const criados = t.servidor.calls.filter((c) => c.url === '/api/marketing/roteiros' && c.method === 'POST')
    assert.deepEqual(criados.map((c) => c.body), [1, 2, 3].map(() => ({ titulo: 'Roteiro sem título' })), 'o mesmo corpo de hoje')
    assert.deepEqual(t.servidor.calls.filter((c) => c.method === 'PATCH').map((c) => c.body), [1, 2, 3].map((n) => ({ titulo: `ZZTESTE-0612-${n}` })))
    assert.equal(t.contador(), '941 roteiros · 0 selecionados')
    const idDe = (titulo) => t.servidor.banco.roteiros.find((r) => r.titulo === titulo).id
    const [id1, id2] = [idDe('ZZTESTE-0612-1'), idDe('ZZTESTE-0612-2')]

    // (c) O texto de -1 abre o editor; a caixinha de -2 não; "1 selecionado"; o × limpa.
    await t.clicar(t.linha('ZZTESTE-0612-1').querySelector('[data-abrir-roteiro]'))
    assert.equal(t.tituloAberto(), 'ZZTESTE-0612-1')
    await t.clicar(t.caixa('ZZTESTE-0612-2'))
    assert.equal(t.tituloAberto(), 'ZZTESTE-0612-1', 'a caixinha não abre o editor')
    assert.equal(t.contador(), '941 roteiros · 1 selecionado')
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '941 roteiros · 0 selecionados')
    assert.deepEqual(t.marcados(), [])

    // (d) Filtro: "3 roteiros"; Selecionar todos: "3 selecionados"; trocar o filtro limpa.
    await t.digitar(t.filtro(), 'ZZTESTE-0612')
    assert.equal(t.contador(), '3 roteiros · 0 selecionados')
    assert.deepEqual(t.titulos(), ['ZZTESTE-0612-3', 'ZZTESTE-0612-2', 'ZZTESTE-0612-1'], 'a ordem de hoje')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '3 roteiros · 3 selecionados')
    await t.digitar(t.filtro(), 'ZZTESTE-0612-')
    assert.equal(t.contador(), '3 roteiros · 0 selecionados', 'trocar o filtro limpa')
    await t.digitar(t.filtro(), 'ZZTESTE-0612')
    assert.equal(t.posts().length, 0, 'nada foi ao servidor')

    // (e) -3 aberto e mudado sem salvar; -1 e -2 marcados; a janela só com os 2; Excluir.
    await t.clicar(t.linha('ZZTESTE-0612-3').querySelector('[data-abrir-roteiro]'))
    assert.equal(t.tituloAberto(), 'ZZTESTE-0612-3')
    await t.digitar(t.textoAberto(), 'cena nova ainda não salva') // input, sem o change: não salva
    const patches = t.servidor.calls.filter((c) => c.method === 'PATCH').length
    // Um roteiro novo entra pelo portal enquanto isso (só aparece na releitura).
    t.servidor.banco.roteiros.push(roteiro(800000, 'Ideia nova da agência'))
    await t.clicar(t.caixa('ZZTESTE-0612-1'))
    await t.clicar(t.caixa('ZZTESTE-0612-2'))
    assert.equal(t.contador(), '3 roteiros · 2 selecionados')
    await t.clicar(t.lixeira())
    assert.ok(t.janela(), 'a janela abriu')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionados')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir os 2 roteiros marcados? Os criativos ligados a eles continuam.')
    assert.deepEqual(t.nomesNaJanela(), ['ZZTESTE-0612-2', 'ZZTESTE-0612-1'], 'só os 2')
    assert.equal(t.naJanela('[data-detalhe]'), null, 'sem detalhe por item')
    assert.equal(texto(t.excluir()), 'Excluir')
    assert.equal(t.excluir().disabled, false, 'Excluir já ligado')
    await t.clicar(t.excluir())
    assert.equal(t.janela(), null)
    assert.deepEqual(t.posts().map((c) => c.body.ids), [[id2, id1]], 'só os marcados e listados')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídos.')
    assert.deepEqual(t.titulos(), ['ZZTESTE-0612-3'], 'os 2 saíram')
    assert.equal(t.contador(), '1 roteiro · 0 selecionados')
    assert.equal(t.tituloAberto(), 'ZZTESTE-0612-3', '-3 segue aberto')
    assert.equal(t.textoAberto().value, 'cena nova ainda não salva', 'com a mudança que não foi salva')
    assert.equal(t.servidor.calls.filter((c) => c.method === 'PATCH').length, patches, 'e nada foi salvo por baixo')

    // (f) Excluir -3 (aberto): o editor fecha; "0 roteiros" com o filtro; sem filtro, o anotado
    //     + o roteiro novo que entrou no meio (os ZZTESTE não aparecem).
    await t.clicar(t.caixa('ZZTESTE-0612-3'))
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir o roteiro marcado? Os criativos ligados a ele continuam.')
    assert.deepEqual(t.nomesNaJanela(), ['ZZTESTE-0612-3'])
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(t.tituloAberto(), null, 'o editor fechou')
    assert.match(texto(t.el), /Escolha um roteiro à esquerda/, 'e não abriu outro no lugar')
    assert.equal(t.contador(), '0 roteiros · 0 selecionados')
    await t.digitar(t.filtro(), '')
    assert.equal(t.contador(), `${anotado + 1} roteiros · 0 selecionados`)
    assert.ok(t.titulos().includes('Ideia nova da agência'), 'a lista foi relida')
    assert.ok(!t.titulos().some((x) => x.startsWith('ZZTESTE')))
    assert.equal(t.tituloAberto(), null)
    t.fechar()
  }

  // ─────────────── (g)–(h) Personagens
  {
    const t = montar()
    await esperar()
    // A sub-aba limpa a seleção dos roteiros.
    await t.clicar(t.caixa('Roteiro de mentira 938'))
    assert.equal(t.contador(), '938 roteiros · 1 selecionado')
    await t.clicar(t.aba('Personagens'))
    assert.ok(t.$('[data-barra="personagens"]'))
    assert.equal(t.contador(), '27 personagens · 0 selecionados', 'o total real')
    assert.ok(!/novo personagem/.test(texto(t.$('[data-barra="personagens"]').parentElement.querySelector('.grid'))), 'sem o cartão "novo personagem"')
    assert.equal(t.$$('[data-personagem]').length, 27)
    assert.equal(t.$$('[data-icone="Trash2"]').length, 1, 'sem a lixeira na ficha: só a da barra')
    assert.ok(t.lixeira().querySelector('[data-icone="Trash2"]'))
    assert.equal(t.lixeira().disabled, true)
    const ordem = ['[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...t.$('[data-barra="personagens"]').querySelectorAll('*')].indexOf(t.$(`[data-barra="personagens"] ${s}`)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `+ Incluir … Selecionar todos | lixeira | contador (${ordem})`)

    // (g) + Incluir abre a ficha "Novo personagem" e cria só com o mínimo de hoje.
    await t.clicar(t.cartao('Persona 05').querySelector('[data-abrir-personagem]'))
    assert.equal(texto(t.$('h3')), 'Persona 05', 'o cartão abre a ficha')
    await t.clicar('[data-acao="incluir"]')
    assert.equal(texto(t.$('h3')), 'Novo personagem')
    await t.digitar(t.$('input[placeholder="ex.: Lívia"]'), 'ZZTESTE-0612-P')
    await t.clicar([...t.$$('button')].find((b) => texto(b) === 'salvar'))
    const criados = t.servidor.calls.filter((c) => c.url === '/api/marketing/personagens' && c.method === 'POST')
    assert.deepEqual(criados.map((c) => c.body), [{ nome: 'ZZTESTE-0612-P', descricao: '', referencia: '', video_url: '' }], 'só o nome, como hoje (sem voz)')
    assert.equal(t.servidor.calls.filter((c) => /\/arquivo/.test(c.url)).length, 0, 'nenhuma foto nem voz')
    assert.equal(t.contador(), '28 personagens · 0 selecionados')
    const idP = t.servidor.banco.personagens.find((x) => x.nome === 'ZZTESTE-0612-P').id
    await t.clicar(t.cartao('Persona 05').querySelector('[data-abrir-personagem]'))
    assert.equal(texto(t.$('h3')), 'Persona 05')
    await t.clicar(t.caixaCartao('ZZTESTE-0612-P'))
    assert.equal(texto(t.$('h3')), 'Persona 05', 'a caixinha do cartão não abre a ficha')
    assert.equal(t.contador(), '28 personagens · 1 selecionado')
    await t.clicar(t.cartao('ZZTESTE-0612-P').querySelector('[data-abrir-personagem]'))
    assert.equal(texto(t.$('h3')), 'ZZTESTE-0612-P', 'o cartão abre')

    // (h) Só ele marcado: a janela só com ele; Excluir: saiu, a ficha volta a "Novo personagem",
    //     o contador volta ao anotado e os roteiros são relidos.
    assert.deepEqual(t.marcados(), ['ZZTESTE-0612-P'])
    const leiturasAntes = t.servidor.calls.filter((c) => c.url === '/api/marketing/roteiros' && c.method === 'GET').length
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir o personagem marcado? Ele sai dos roteiros que o usam.')
    assert.deepEqual(t.nomesNaJanela(), ['ZZTESTE-0612-P'])
    assert.equal(t.excluir().disabled, false, 'Excluir já ligado')
    await t.clicar(t.excluir())
    assert.deepEqual(t.posts('personagens').map((c) => c.body.ids), [[idP]], 'só ele')
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído.')
    assert.equal(t.cartao('ZZTESTE-0612-P'), undefined, 'saiu')
    assert.equal(t.contador(), '27 personagens · 0 selecionados', 'volta ao anotado')
    assert.equal(texto(t.$('h3')), 'Novo personagem', 'a ficha do excluído fechou, como hoje')
    assert.ok(t.servidor.calls.filter((c) => c.url === '/api/marketing/roteiros' && c.method === 'GET').length > leiturasAntes, 'os roteiros relidos')
    // Os 2 de antes com os 2 nomes no plural.
    await t.clicar(t.caixaCartao('Persona 01'))
    await t.clicar(t.caixaCartao('Persona 02'))
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir os 2 personagens marcados? Eles saem dos roteiros que os usam.')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.posts('personagens').length, 1, 'Cancelar não exclui')
    assert.deepEqual(t.marcados(), ['Persona 01', 'Persona 02'])
    // A sub-aba limpa.
    await t.clicar(t.aba('Roteiros'))
    await t.clicar(t.aba('Personagens'))
    assert.equal(t.contador(), '27 personagens · 0 selecionados')
    t.fechar()
  }

  // ─────────────── o recusado volta com o motivo e segue marcado; o roteiro aberto que fica
  {
    const presos = { [uuid(10)]: '1 versão(ões) de agência saíram deste roteiro. Apague as versões primeiro, ou deixe a ideia no lugar.' }
    const t = montar({ servidor: dubleServidor({ roteiros: 12, presos }) })
    await esperar()
    await t.clicar(t.linha('Roteiro de mentira 10').querySelector('[data-abrir-roteiro]'))
    await t.clicar(t.caixa('Roteiro de mentira 10'))
    await t.clicar(t.caixa('Roteiro de mentira 9'))
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '1 excluído; 1 recusado:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), [`Roteiro de mentira 10: ${presos[uuid(10)]}`])
    assert.deepEqual(t.marcados(), ['Roteiro de mentira 10'], 'o recusado segue marcado')
    assert.equal(t.contador(), '11 roteiros · 1 selecionado')
    assert.equal(t.tituloAberto(), 'Roteiro de mentira 10', 'o aberto que não saiu segue aberto')
    // O × do aviso fecha; a próxima lixeira manda de novo só o que está marcado.
    await t.clicar('[data-acao="fechar-resultado"]')
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null)
    t.fechar()
  }

  // ─────────────── a rota que recusa (403): todos seguem marcados, com o motivo
  {
    const t = montar({ servidor: dubleServidor({ roteiros: 5, recusarLote: erro(403, { code: 'forbidden', resource: 'marketing_criativos', action: 'edit' }) }) })
    await esperar()
    await t.clicar(t.caixa('Roteiro de mentira 1'))
    await t.clicar(t.caixa('Roteiro de mentira 2'))
    await t.clicar(t.lixeira())
    await t.clicar(t.excluir())
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídos; 2 recusados:')
    assert.deepEqual([...t.$$('[data-lista-recusados] li')].map(texto), ['Roteiro de mentira 2: Sem permissão.', 'Roteiro de mentira 1: Sem permissão.'])
    assert.deepEqual(t.marcados().sort(), ['Roteiro de mentira 1', 'Roteiro de mentira 2'])
    assert.equal(t.titulos().length, 5, 'nada saiu')
    t.fechar()
  }

  // ─────────────── acima de 1.000: a janela avisa e não liga; nada vai ao servidor
  {
    const t = montar({ servidor: dubleServidor({ roteiros: 1001, personagens: 1 }) })
    await esperar()
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 roteiros · 1.001 selecionados')
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    assert.equal(t.excluir().disabled, true)
    t.excluir().click()
    await esperar()
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── (i) e sem permissão
  {
    // (i) Quem edita Criativos (não é administrador): + Incluir, caixinhas e lixeira ligados.
    const t = montar({ servidor: dubleServidor({ roteiros: 4, personagens: 3 }), podeEditar: true })
    await esperar()
    for (const secao of ['Roteiros', 'Personagens']) {
      await t.clicar(t.aba(secao))
      assert.ok(t.$('[data-acao="incluir"]'), `${secao}: + Incluir`)
      const caixas = t.$$('input[data-selecionar]')
      assert.ok(caixas.length > 0 && caixas.every((c) => !c.disabled), `${secao}: caixinhas ligadas`)
      await t.clicar(caixas[0])
      assert.equal(t.lixeira().disabled, false, `${secao}: lixeira ligada`)
      await t.clicar('[data-acao="limpar-selecao"]')
    }
    assert.equal(t.posts().length + t.posts('personagens').length, 0, 'só olhou')
    t.fechar()
  }
  {
    // Sem a permissão de hoje (só ver): sem + Incluir; caixinhas, Selecionar todos e lixeira
    // desligados com a dica.
    const t = montar({ servidor: dubleServidor({ roteiros: 4, personagens: 3 }), podeEditar: false })
    await esperar()
    for (const secao of ['Roteiros', 'Personagens']) {
      await t.clicar(t.aba(secao))
      assert.equal(t.$('[data-acao="incluir"]'), null, `${secao}: sem + Incluir`)
      const caixas = t.$$('input[data-selecionar]')
      assert.ok(caixas.length > 0 && caixas.every((c) => c.disabled), `${secao}: caixinhas desligadas`)
      assert.equal(caixas[0].closest('[data-caixa-selecao]').title, 'Sem permissão')
      assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
      assert.equal(t.lixeira().disabled, true)
      assert.equal(t.lixeira().title, 'Sem permissão')
      caixas[0].click()
      await esperar()
      assert.match(t.contador(), / · 0 selecionados$/)
    }
    // Ver continua: o texto abre o roteiro (só leitura, como hoje).
    await t.clicar(t.aba('Roteiros'))
    await t.clicar(t.linha('Roteiro de mentira 2').querySelector('[data-abrir-roteiro]'))
    assert.equal(t.tituloAberto(), 'Roteiro de mentira 2')
    t.fechar()
  }

  console.log('marketing-roteiros-lote-m561: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
