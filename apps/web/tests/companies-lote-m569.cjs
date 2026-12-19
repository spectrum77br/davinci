// Run from apps/web: node tests/companies-lote-m569.cjs
// M-569 (Harry 06/12/2026, pedido do dono, regra 18): Cadastros › Empresas inclui e exclui "como
// no Estoque", com a peça comum da M-550 (composables/useSelecaoLote.ts e os SelecaoLote*.vue). A
// página de VERDADE (pages/companies/index.vue) é compilada e montada num DOM do jsdom, com as
// peças de verdade e um DUBLÊ do servidor (nenhuma rede, nenhuma empresa real: 50 de mentira e as
// "TESTE LOTE" criadas pelo próprio teste). Os casos do pedido:
//  (a) antes do Desbloquear: sem + Incluir, caixinhas e lixeira; depois: sem lixeira no nome; a
//      página da empresa sem o Excluir;
//  (b) barra Atualizar | + Incluir (branco); à direita Selecionar todos, lixeira apagada e
//      "50 empresas · 0 selecionadas";
//  (c) + Incluir cria "teste lote 1" e "teste lote 2" pela janela de antes (digitados "TESTE LOTE 1"
//      e "TESTE LOTE 2": o apelido vai em minúsculas desde a M-1123); contador 52; no 2 a razão
//      social na célula grava como antes; o apelido abre a página dele;
//  (d) com uma conta de teste (sem integração) no 1, marcar as 2: "2 selecionadas", a lixeira
//      acende; o × limpa;
//  (e) a janela lista as 2 com o aviso das contas e vínculos; Excluir desligado até a 2ª
//      confirmação de hoje ("Confirmar novamente — ação irreversível."); Cancelar não apaga nada;
//  (f) confirmar: saem as 2 (com a conta), contador 50, "2 excluídas.";
//  (g) sem a permissão de excluir: caixinhas e lixeira desligadas com a dica; a rota que recusa
//      (403) deixa todas marcadas com o motivo; a empresa com banco volta recusada, com o motivo,
//      e segue marcada;
//  (h) Selecionar todos: "50 selecionadas"; o × limpa; nada vai ao servidor.
// E o resto do padrão: a busca, os filtros, o Atualizar e o cadeado limpam a seleção; a caixinha
// não abre nada; acima de 1.000 a janela avisa e o botão não liga; nenhum texto cita o sistema de
// hoje.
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

// As globais do Nuxt que a página usa (auto-import), trocadas a cada montagem.
const G = {}
const NOMES_GLOBAIS = ['definePageMeta', 'useApi', 'useSenhaExtra', 'useCan', 'useIsAdmin', 'onMounted', 'onBeforeUnmount']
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
const { comp: Pagina, fonte, descriptor } = componente('../pages/companies/index.vue')
const tpl = descriptor.template.content
const fonteFicha = ler('../pages/companies/[id].vue')

// ═══════════════════════════════════════════════ o código (o que não precisa montar)
{
  // Nenhum texto novo cita o sistema de hoje.
  const novos = fonte.split('\n').filter((l) => /M-569|Incluir|selecao|Selecao|confirmouDeNovo|excluir-varios|Confirmar novamente/.test(l)).join('\n')
  assert.doesNotMatch(novos, /bling/i)
  // Saiu a exclusão de uma por vez (lixeira do nome) e o "Nova empresa" da barra.
  assert.doesNotMatch(fonte, /deleteCompany|title="Excluir empresa"|data-acao="nova-empresa"|> Nova empresa/)
  assert.doesNotMatch(fonte, /method: 'DELETE' \}\)\s*\n\s*await refresh\(\)\s*\n\s*\} catch \(e: any\) \{\s*\n\s*error\.value = e\?\.data\?\.detail\?\.code \|\| e\?\.message \|\| 'erro ao excluir'/)
  assert.doesNotMatch(fonte, /\/api\/companies\/\$\{row\.company\.id\}`, \{ method: 'DELETE'/)
  // A peça comum (não outra): o composable, a rota de lote e os três componentes.
  assert.match(fonte, /import \{ rotaDeLote, useSelecaoLote \} from '~\/composables\/useSelecaoLote'/)
  assert.match(fonte, /rotaDeLote<GridRow>\(\{ api: apiE, url: '\/api\/companies\/excluir-varios', idDe: \(r\) => r\.company\.id \}\)/, 'a rota de lote com a chave da senha extra (apiE)')
  assert.match(tpl, /<SelecaoLoteBarra :selecao="selecao">/)
  assert.match(tpl, /<SelecaoLoteResultado :selecao="selecao" \/>/)
  assert.equal((tpl.match(/<SelecaoLoteCaixa :selecao="selecao" :item="row"/g) || []).length, 2, 'na linha da tabela e no canto do cartão')
  assert.match(tpl, /<SelecaoLoteCaixa :selecao="selecao" :item="row" canto \/>/)
  // A barra só existe com a senha (o topo segue com o v-if de antes).
  assert.match(tpl, /<template v-if="trava\.token\.value" #barra>/)
  // + Incluir: branco (sem btn-primary), depois do Atualizar, só para quem cria empresa.
  assert.match(tpl, /data-acao="atualizar" @click="atualizar">\s*<RefreshCw class="size-4 mr-1" \/> Atualizar\s*<\/button>\s*(<!--[\s\S]*?-->\s*)?<button v-if="canEdit" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="showNew = true">\s*<Plus class="size-4 mr-1" \/> Incluir\s*<\/button>/)
  // A 1ª coluna é a da caixinha (cabeçalho vazio); a caixinha não abre nada (@click.stop).
  assert.match(tpl, /<tr>\s*<th class="w-8 px-2 py-2" aria-label="Seleção" data-coluna="selecao"><\/th>\s*<th class="px-3 py-2 sticky left-0 z-20">Empresa<\/th>/)
  assert.match(tpl, /<td class="w-8 px-2 py-2 text-center" data-coluna="selecao" @click\.stop>\s*<SelecaoLoteCaixa :selecao="selecao" :item="row" \/>\s*<\/td>/)
  // A Empresa do celular (10,5rem) passa a ser a 2ª coluna.
  assert.match(fonte, /\.companies-table :is\(th, td\):nth-child\(2\) \{ width: 10\.5rem;/)
  assert.doesNotMatch(fonte, /:first-child \{ width: 10\.5rem|company-row-action/)
  // A Empresa continua à esquerda: o padrão da tabela só alinha à esquerda a 1ª coluna (agora a
  // caixinha), então a 2ª ganha a regra própria, fora da faixa do celular.
  const estilo = fonte.slice(fonte.indexOf('<style scoped>'))
  const esquerda = estilo.indexOf('.companies-table > table > :is(thead, tbody) > tr > :is(th, td):nth-child(2):not(:only-child) { text-align: left; }')
  assert.ok(esquerda > 0, 'a Empresa à esquerda')
  assert.ok(esquerda < estilo.indexOf('@media (max-width: 1023px)'), 'em qualquer largura')
  // A linha de "nenhuma empresa" ocupa todas as colunas (a caixinha a mais).
  assert.match(tpl, /<td :colspan="MARKETPLACES\.length \+ \(isAdmin \? 13 : 12\)"[^>]*>nenhuma empresa<\/td>/)
  // A peça: a permissão de excluir de hoje, sem detalhe por empresa, a 2ª confirmação na condição.
  const bloco = fonte.slice(fonte.indexOf('const selecao = useSelecaoLote'), fonte.indexOf('async function atualizar()'))
  assert.match(bloco, /singular: 'empresa',\s*plural: 'empresas',\s*genero: 'a',/)
  assert.match(bloco, /limparAo: \[search, filterUf, filterMk, filterResponsavel, filterContabilidade\]/)
  assert.match(bloco, /pode: canDelete,/)
  assert.match(bloco, /podeConfirmar: \(\) => confirmouDeNovo\.value,/)
  assert.doesNotMatch(bloco, /detalhe|guardarEntrePaginas|extras/, 'sem detalhe, sem guardar entre páginas, sem botões extras')
  assert.doesNotMatch(fonte, /SelecaoLoteBarra[^>]*class="mr-/, 'a tabela vai até a borda: sem margem da direita')

  // A página da empresa: saiu o "excluir" (e as duas confirmações dele); o resto fica.
  assert.doesNotMatch(fonteFicha, /deleteCompany|Excluir empresa\?|Confirmar novamente|canDelete|useRouter/)
  assert.doesNotMatch(fonteFicha, /\/api\/companies\/\$\{company\.value\.id\}`, \{ method: 'DELETE'/)
  assert.match(fonteFicha, /async function deleteStore\(s: StoreOut\)/, 'excluir conta da empresa continua')
  assert.match(fonteFicha, /async function deleteCertificate\(cert: CompanyCertificate\)/, 'excluir certificado continua')
}

// ═══════════════════════════════════════════════ o dublê do servidor
const MKS = ['ml', 'shopee', 'amazon', 'aliexpress', 'temu', 'tiktok', 'shein', 'magalu', 'carrefour', 'netshoes', 'site']
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const uuid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
function empresa(n, apelido, extra = {}) {
  return {
    id: uuid(n), razao_social: `${apelido} LTDA`, apelido, responsavel_id: null, responsavel_nome: null,
    uf: 'SP', cnpj: null, inscricao_estadual: null, site_url: null, operacao: null, contabilidade: null,
    percentual_servico: null, ip: null, ip_adspower: null, ip_adspower_em: null, ip_adspower_erro: null,
    proxy_configurado: false, obs: null, enabled_marketplaces: [...MKS], created_at: '', updated_at: '', ...extra,
  }
}
function dubleServidor({ total = 50, presas = {}, recusarLote = null } = {}) {
  let seq = 1000
  const banco = {
    empresas: Array.from({ length: total }, (_, i) => empresa(i + 1, `EMPRESA ${String(i + 1).padStart(4, '0')}`)),
    contas: {}, // id da empresa → { mk: conta }
  }
  const calls = []
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body ? structuredClone(opts.body) : undefined, headers: opts.headers })
    if (url === '/api/companies/grid' && method === 'GET') {
      const rows = [...banco.empresas].sort((a, b) => a.apelido.localeCompare(b.apelido)).map((c) => ({
        company: structuredClone(c),
        stores: Object.fromEntries(MKS.map((mk) => [mk, banco.contas[c.id]?.[mk] ? structuredClone(banco.contas[c.id][mk]) : null])),
        certificado: null,
      }))
      return { marketplaces: MKS, rows }
    }
    if (url === '/api/pricing/store-info') return []
    if (url === '/api/companies' && method === 'POST') {
      const c = empresa(++seq, opts.body.apelido, { razao_social: opts.body.razao_social })
      banco.empresas.push(c)
      return structuredClone(c)
    }
    if (url === '/api/companies/excluir-varios' && method === 'POST') {
      if (recusarLote) throw recusarLote
      assert.equal(opts.body.so_conferir, undefined, 'a tela não pede o "só conferir"')
      const excluidos = []
      const recusados = []
      for (const id of opts.body.ids) {
        const c = banco.empresas.find((x) => x.id === id)
        if (!c) recusados.push({ id, nome: id, motivo: 'Não encontrado.' })
        else if (presas[id]) recusados.push({ id, nome: c.apelido, motivo: presas[id] })
        else {
          banco.empresas = banco.empresas.filter((x) => x.id !== id)
          delete banco.contas[id] // as contas e os vínculos saem junto
          excluidos.push(id)
        }
      }
      return { excluidos, recusados, notas: [] }
    }
    const m = /^\/api\/companies\/([^/]+)$/.exec(url)
    if (m && method === 'PATCH') {
      const c = banco.empresas.find((x) => x.id === m[1])
      Object.assign(c, opts.body)
      return structuredClone(c)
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

function montar({ servidor = dubleServidor(), aberta = false, perms = { admin: true } } = {}) {
  const token = Vue.ref(aberta ? 'chave-de-teste' : null)
  const navegacoes = []
  G.definePageMeta = () => {}
  G.useApi = () => ({ api: servidor.api })
  G.useSenhaExtra = () => ({
    token,
    headers: () => (token.value ? { 'X-Empresas-Token': token.value } : {}),
    eTravamento: (e) => e?.statusCode === 401,
    trancar: () => { token.value = null },
    iniciar: () => !!token.value,
  })
  G.useCan = (recurso, acao) => Vue.computed(() => !!perms.admin || !!perms[`${recurso}.${acao}`])
  G.useIsAdmin = () => Vue.computed(() => !!perms.admin)
  G.onMounted = Vue.onMounted
  G.onBeforeUnmount = Vue.onBeforeUnmount

  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = Vue.createApp(Pagina)
  app.config.warnHandler = () => {}
  for (const [n, c] of Object.entries(PECAS)) app.component(n, c)
  app.component('CadastrosTopo', {
    setup: (_, { slots }) => () => Vue.h('div', { 'data-cadastros-topo': '' }, [
      Vue.h('h1', 'Cadastros'), slots.default?.(),
      slots.barra ? Vue.h('div', { 'data-cadastros-barra': '' }, slots.barra()) : null,
    ]),
  })
  app.component('SenhaExtraTrava', { props: ['titulo', 'trava'], render: () => Vue.h('div', { 'data-trava': '' }, 'Digite a senha') })
  app.component('IpCelularPainel', { render: () => null })
  app.component('NuxtLink', {
    inheritAttrs: false,
    props: ['to'],
    setup: (p, { slots, attrs }) => () => Vue.h('a', {
      ...attrs,
      href: p.to,
      onClick: (e) => { e.preventDefault(); attrs.onClick?.(e); navegacoes.push(p.to) },
    }, slots.default?.()),
  })
  app.component('Button', {
    inheritAttrs: false,
    props: ['size', 'variant', 'disabled'],
    setup: (p, { slots, attrs }) => () => Vue.h('button', { ...attrs, type: 'button', disabled: p.disabled }, slots.default?.()),
  })
  app.component('Input', {
    inheritAttrs: false,
    props: ['modelValue'],
    emits: ['update:modelValue'],
    setup: (p, { attrs, emit }) => () => Vue.h('input', { ...attrs, value: p.modelValue ?? '', onInput: (e) => { emit('update:modelValue', e.target.value); attrs.onInput?.(e) } }),
  })
  app.component('Label', { setup: (_, { slots }) => () => Vue.h('label', slots.default?.()) })
  app.mount(el)

  const $ = (s) => el.querySelector(s)
  const $$ = (s) => [...el.querySelectorAll(s)]
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? ($(alvo) || document.querySelector(alvo)) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const digitar = async (no, valor) => {
    no.value = valor
    no.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
  }
  const tabela = () => $('.companies-table')
  const linhaDe = (apelido) => tabela() && [...tabela().querySelectorAll('tbody tr')].find((tr) => texto(tr.querySelector('[data-abrir-empresa]')) === apelido)
  const caixaDe = (apelido) => linhaDe(apelido)?.querySelector('input[data-selecionar]')
  const marcadas = () => [...tabela().querySelectorAll('tbody tr')].filter((tr) => tr.querySelector('input[data-selecionar]')?.checked).map((tr) => texto(tr.querySelector('[data-abrir-empresa]')))
  const contador = () => texto($('[data-contador]')).replace(/\s*×$/, '')
  const lixeira = () => $('[data-acao="excluir-selecionados"]')
  const janela = () => document.querySelector('[data-janela="selecao-lote"]')
  const naJanela = (s) => janela()?.querySelector(s) ?? null
  const posts = () => servidor.calls.filter((c) => c.url === '/api/companies/excluir-varios')
  return {
    el, $, $$, clicar, digitar, linhaDe, caixaDe, marcadas, contador, lixeira, janela, naJanela, posts,
    token, navegacoes, servidor, perms,
    fechar: () => { app.unmount(); el.remove() },
  }
}

;(async () => {
  // ─────────────── (a) antes do Desbloquear; depois, sem lixeira no nome
  {
    const t = montar()
    await esperar()
    assert.ok(t.$('[data-trava]'), 'o cartão da senha')
    assert.equal(t.$('[data-cadastros-barra]'), null, 'sem a barra: sem + Incluir, Selecionar todos e lixeira')
    assert.equal(t.$('input[data-selecionar]'), null, 'sem caixinhas')
    assert.equal(t.lixeira(), null)
    assert.equal(t.servidor.calls.length, 0, 'nada é lido sem a senha')
    t.token.value = 'chave-de-teste' // a pessoa digitou a senha
    await esperar()
    assert.equal(t.$('[data-trava]'), null)
    assert.equal(t.$$('.companies-table tbody tr').length, 50)
    assert.equal(t.$$('[title="Excluir empresa"]').length, 0, 'sem lixeira no nome')
    assert.equal(t.$$('.companies-table [title="Abrir empresa"] [data-icone="ExternalLink"]').length, 0, 'sem o símbolo de abrir no nome')
    // A chave da senha vai em toda chamada (inclusive a do lote, abaixo).
    assert.ok(t.servidor.calls.every((c) => c.headers?.['X-Empresas-Token'] === 'chave-de-teste'))
    t.fechar()
  }

  // ─────────────── (b) a barra; (h) Selecionar todos e ×; (c) + Incluir e a célula; (d)–(f)
  {
    const t = montar({ aberta: true })
    await esperar()
    const barra = t.$('[data-cadastros-barra]')
    const ordem = ['[data-acao="bloquear"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]', '[data-acao="excluir-selecionados"]', '[data-contador]']
      .map((s) => [...barra.querySelectorAll('*')].indexOf(barra.querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `Atualizar | + Incluir … Selecionar todos | lixeira | contador (${ordem})`)
    assert.equal(texto(t.$('[data-acao="incluir"]')), 'Incluir')
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/, '+ Incluir branco')
    assert.match(t.$('[data-acao="atualizar"]').className, /btn-primary/, 'Atualizar cheio, como antes')
    assert.doesNotMatch(texto(barra), /Nova empresa/)
    assert.equal(t.lixeira().disabled, true, 'lixeira apagada sem marcadas')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    assert.equal(t.$('[data-acao="limpar-selecao"]'), null, 'o × só com marcadas')

    // (h) Selecionar todos só para conferir; o × limpa; nada vai ao servidor.
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '50 empresas · 50 selecionadas')
    assert.equal(t.marcadas().length, 50)
    assert.equal(t.lixeira().disabled, false)
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    assert.equal(t.marcadas().length, 0)
    assert.equal(t.posts().length, 0)

    // (c) + Incluir abre a janela de antes ("Nova empresa") e cria pela mesma rota.
    for (const nome of ['TESTE LOTE 1', 'TESTE LOTE 2']) {
      await t.clicar('[data-acao="incluir"]')
      const dlg = t.$('[aria-labelledby="new-company-title"]')
      assert.ok(dlg, 'a janela de antes')
      assert.equal(texto(dlg.querySelector('#new-company-title')), 'Nova empresa')
      const [razao, apelido] = dlg.querySelectorAll('input')
      await t.digitar(razao, `${nome} LTDA`)
      await t.digitar(apelido, nome)
      await t.clicar([...dlg.querySelectorAll('button')].find((b) => texto(b) === 'Criar'))
      assert.equal(t.$('[aria-labelledby="new-company-title"]'), null, 'fechou')
    }
    const criadas = t.servidor.calls.filter((c) => c.url === '/api/companies' && c.method === 'POST')
    assert.deepEqual(criadas.map((c) => c.body), [
      { razao_social: 'TESTE LOTE 1 LTDA', apelido: 'teste lote 1' },
      { razao_social: 'TESTE LOTE 2 LTDA', apelido: 'teste lote 2' },
    ])
    assert.equal(t.contador(), '52 empresas · 0 selecionadas')
    const id1 = t.servidor.banco.empresas.find((c) => c.apelido === 'teste lote 1').id
    const id2 = t.servidor.banco.empresas.find((c) => c.apelido === 'teste lote 2').id

    // No 2: a razão social na célula grava como antes (PATCH só do campo).
    await t.clicar(t.linhaDe('teste lote 2').querySelector('.company-name').closest('td'))
    const campo = t.linhaDe('teste lote 2').querySelector('td.sticky input')
    assert.ok(campo, 'a célula abriu para editar')
    await t.digitar(campo, 'TESTE LOTE 2 EDITADA LTDA')
    campo.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    assert.deepEqual(t.servidor.calls.filter((c) => c.method === 'PATCH').map((c) => [c.url, c.body]), [[`/api/companies/${id2}`, { razao_social: 'TESTE LOTE 2 EDITADA LTDA' }]])
    assert.equal(texto(t.linhaDe('teste lote 2').querySelector('.company-name')), 'TESTE LOTE 2 EDITADA LTDA')
    // O apelido abre a página dele (e não abre a edição da célula).
    const link = t.linhaDe('teste lote 2').querySelector('[data-abrir-empresa]')
    assert.equal(link.getAttribute('href'), `/companies/${id2}`)
    await t.clicar(link)
    assert.deepEqual(t.navegacoes, [`/companies/${id2}`])
    assert.equal(t.linhaDe('teste lote 2').querySelector('td input[type="text"]'), null, 'o clique no apelido não abriu a edição')
    // A caixinha só marca: não abre a página nem a edição.
    await t.clicar(t.caixaDe('teste lote 2'))
    assert.deepEqual(t.navegacoes, [`/companies/${id2}`])
    assert.equal(t.linhaDe('teste lote 2').querySelector('td input[type="text"]'), null)
    await t.clicar(t.caixaDe('teste lote 2'))

    // (d) Uma conta de teste no 1 (sem integração nem plataforma: nada sincroniza).
    t.servidor.banco.contas[id1] = { ml: { id: 'conta-teste', status: 'active', label: 'TESTE LOTE 1', integration_id: null, bling_store_id: null } }
    await t.clicar('[data-acao="atualizar"]')
    assert.ok(t.linhaDe('teste lote 1'))
    await t.clicar(t.caixaDe('teste lote 1'))
    assert.equal(t.contador(), '52 empresas · 1 selecionada')
    await t.clicar(t.caixaDe('teste lote 2'))
    assert.equal(t.contador(), '52 empresas · 2 selecionadas')
    assert.equal(t.lixeira().disabled, false, 'a lixeira acende')
    await t.clicar('[data-acao="limpar-selecao"]')
    assert.equal(t.contador(), '52 empresas · 0 selecionadas')
    assert.deepEqual(t.marcadas(), [])

    // (e) A janela: as 2, o aviso de hoje, a 2ª confirmação de hoje; Cancelar não apaga nada.
    await t.clicar(t.caixaDe('teste lote 1'))
    await t.clicar(t.caixaDe('teste lote 2'))
    await t.clicar(t.lixeira())
    assert.ok(t.janela(), 'a janela abriu')
    assert.equal(texto(t.naJanela('[data-texto="titulo"]')), 'Excluir selecionadas')
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir as 2 empresas marcadas?')
    assert.deepEqual([...t.janela().querySelectorAll('[data-lista-selecao] li')].map(texto), ['teste lote 1 (TESTE LOTE 1 LTDA)', 'teste lote 2 (TESTE LOTE 2 EDITADA LTDA)'])
    assert.equal(t.naJanela('[data-detalhe]'), null, 'sem detalhe por empresa')
    assert.equal(texto(t.naJanela('[data-aviso="contas-vinculos"]')), 'Isso apaga TODAS as contas e vínculos de cada uma. Não dá pra desfazer.')
    const segunda = t.naJanela('input[data-confirmar-de-novo]')
    assert.equal(texto(segunda.closest('label')), 'Confirmar novamente — ação irreversível.')
    assert.equal(segunda.checked, false)
    const excluir = () => t.naJanela('[data-acao="confirmar-selecao"]')
    assert.equal(texto(excluir()), 'Excluir')
    assert.equal(excluir().disabled, true, 'Excluir desligado até a 2ª confirmação')
    excluir().click() // o clique no botão desligado não faz nada
    await esperar()
    assert.equal(t.posts().length, 0)
    await t.clicar(segunda)
    assert.equal(excluir().disabled, false, 'com a 2ª confirmação, liga')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.janela(), null)
    assert.equal(t.posts().length, 0, 'Cancelar não apaga nada')
    assert.deepEqual(t.marcadas(), ['teste lote 1', 'teste lote 2'], 'seguem marcadas')
    // Abrir de novo: a 2ª confirmação volta desmarcada.
    await t.clicar(t.lixeira())
    assert.equal(t.naJanela('input[data-confirmar-de-novo]').checked, false, 'a cada janela, confirmar de novo')
    assert.equal(excluir().disabled, true)

    // (f) Confirmar: saem as 2, com a conta de teste; contador 50.
    await t.clicar(t.naJanela('input[data-confirmar-de-novo]'))
    await t.clicar(excluir())
    assert.equal(t.posts().length, 1)
    assert.deepEqual(t.posts()[0].body, { ids: [id1, id2], confirmados: [], vistos: {} }, 'só as 2 marcadas e listadas; nada confirmado por item')
    assert.equal(t.posts()[0].headers['X-Empresas-Token'], 'chave-de-teste', 'com a chave da senha extra')
    assert.equal(t.janela(), null)
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas.')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    assert.equal(t.linhaDe('teste lote 1'), undefined)
    assert.equal(t.linhaDe('teste lote 2'), undefined)
    assert.equal(t.servidor.banco.contas[id1], undefined, 'a conta de teste saiu junto')
    t.fechar()
  }

  // ─────────────── uma só: o aviso de hoje no singular
  {
    const t = montar({ aberta: true })
    await esperar()
    await t.clicar(t.caixaDe('EMPRESA 0007'))
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-texto="frase"]')), 'Excluir a empresa marcada?')
    assert.equal(texto(t.naJanela('[data-aviso="contas-vinculos"]')), 'Isso apaga TODAS as contas e vínculos dela. Não dá pra desfazer.')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── (g) a recusa de hoje: a empresa com banco fica marcada, com o motivo
  {
    const presa = uuid(3)
    const t = montar({ aberta: true, servidor: dubleServidor({ presas: { [presa]: 'Tem banco cadastrado.' } }) })
    await esperar()
    await t.clicar(t.caixaDe('EMPRESA 0002'))
    await t.clicar(t.caixaDe('EMPRESA 0003'))
    await t.clicar(t.caixaDe('EMPRESA 0004'))
    await t.clicar(t.lixeira())
    await t.clicar(t.naJanela('input[data-confirmar-de-novo]'))
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '2 excluídas; 1 recusada:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-recusados] li')].map(texto), ['EMPRESA 0003 (EMPRESA 0003 LTDA): Tem banco cadastrado.'])
    assert.deepEqual(t.marcadas(), ['EMPRESA 0003'], 'a recusada continua marcada')
    assert.equal(t.contador(), '48 empresas · 1 selecionada')
    t.fechar()
  }

  // ─────────────── (g) sem a permissão de excluir: desligado com a dica; a rota que recusa (403)
  {
    const t = montar({ aberta: true, perms: { 'empresa.view': true, 'empresa.edit': true } })
    await esperar()
    assert.ok(t.$('[data-acao="incluir"]'), 'quem edita continua incluindo')
    assert.equal(t.lixeira().disabled, true)
    assert.equal(t.lixeira().title, 'Sem permissão')
    assert.equal(t.caixaDe('EMPRESA 0001').disabled, true, 'as caixinhas desligadas')
    assert.equal(t.$('[data-acao="selecionar-todos"]').disabled, true)
    await t.clicar(t.caixaDe('EMPRESA 0001'))
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    assert.equal(t.posts().length, 0)
    t.fechar()
    // Sem editar: nem o + Incluir (como o "Nova empresa" de antes).
    const s = montar({ aberta: true, perms: { 'empresa.view': true } })
    await esperar()
    assert.equal(s.$('[data-acao="incluir"]'), null)
    s.fechar()
  }
  {
    // A tela deixou (a permissão mudou depois), o servidor recusa: todas seguem marcadas.
    const recusa = erro(403, { code: 'forbidden', resource: 'empresa', action: 'delete' })
    const t = montar({ aberta: true, servidor: dubleServidor({ recusarLote: recusa }) })
    await esperar()
    await t.clicar(t.caixaDe('EMPRESA 0001'))
    await t.clicar(t.caixaDe('EMPRESA 0002'))
    await t.clicar(t.lixeira())
    await t.clicar(t.naJanela('input[data-confirmar-de-novo]'))
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.equal(texto(t.$('[data-texto="resultado"]')), '0 excluídas; 2 recusadas:')
    assert.deepEqual([...t.el.querySelectorAll('[data-lista-recusados] li')].map(texto), [
      'EMPRESA 0001 (EMPRESA 0001 LTDA): Sem permissão.',
      'EMPRESA 0002 (EMPRESA 0002 LTDA): Sem permissão.',
    ])
    assert.deepEqual(t.marcadas(), ['EMPRESA 0001', 'EMPRESA 0002'])
    assert.equal(t.contador(), '50 empresas · 2 selecionadas')
    t.fechar()
  }
  {
    // A chave da senha venceu bem na hora: o servidor recusa (401), a tela tranca e nada sai; ao
    // abrir de novo, nada marcado e sem o aviso de antes.
    const t = montar({ aberta: true, servidor: dubleServidor({ recusarLote: erro(401, { code: 'empresas_locked' }) }) })
    await esperar()
    await t.clicar(t.caixaDe('EMPRESA 0001'))
    await t.clicar(t.lixeira())
    await t.clicar(t.naJanela('input[data-confirmar-de-novo]'))
    await t.clicar(t.naJanela('[data-acao="confirmar-selecao"]'))
    assert.ok(t.$('[data-trava]'), 'trancou')
    assert.equal(t.janela(), null)
    t.token.value = 'chave-de-teste'
    await esperar()
    assert.equal(t.$('[data-aviso="resultado-selecao"]'), null, 'sem o aviso de antes do cadeado')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    assert.ok(t.linhaDe('EMPRESA 0001'), 'nada saiu')
    t.fechar()
  }

  // ─────────────── a seleção é só do que está na tela: busca, filtros, Atualizar e cadeado limpam
  {
    const t = montar({ aberta: true })
    await esperar()
    const marcarDuas = async () => {
      await t.clicar(t.caixaDe('EMPRESA 0001'))
      await t.clicar(t.caixaDe('EMPRESA 0010'))
      assert.equal(t.contador(), '50 empresas · 2 selecionadas')
    }
    await marcarDuas()
    await t.digitar(t.$('[data-campo-busca] input'), 'EMPRESA 001')
    assert.equal(t.contador(), '10 empresas · 0 selecionadas', 'a busca limpa; o total é o da busca')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '10 empresas · 10 selecionadas', 'Selecionar todos marca só as da busca')
    await t.digitar(t.$('[data-campo-busca] input'), '')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas')
    await marcarDuas()
    const uf = t.$('input[aria-label="Filtrar por UF"]')
    await t.digitar(uf, 'SP')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas', 'o filtro limpa')
    await t.digitar(uf, '')
    await marcarDuas()
    const mk = t.$('select[aria-label="Filtrar por marketplace"]')
    mk.value = 'ml'
    mk.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
    assert.equal(t.contador(), '0 empresas · 0 selecionadas')
    mk.value = ''
    mk.dispatchEvent(new window.Event('change', { bubbles: true }))
    await esperar()
    await marcarDuas()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.contador(), '50 empresas · 0 selecionadas', 'o Atualizar limpa')
    await marcarDuas()
    await t.clicar(t.lixeira())
    assert.ok(t.janela())
    await t.clicar('[data-acao="bloquear"]')
    assert.equal(t.janela(), null, 'o cadeado fecha a janela')
    t.token.value = 'chave-de-teste'
    await esperar()
    assert.equal(t.contador(), '50 empresas · 0 selecionadas', 'e ao abrir de novo nada está marcado')
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── celular: a caixinha no canto do cartão marca a mesma seleção
  {
    const t = montar({ aberta: true })
    await esperar()
    const cartao = t.$$('.company-cards article').find((a) => /EMPRESA 0005/.test(texto(a.querySelector('h2'))))
    const caixa = cartao.querySelector('input[data-selecionar]')
    assert.ok(caixa, 'caixinha no cartão')
    await t.clicar(caixa)
    assert.equal(t.contador(), '50 empresas · 1 selecionada')
    assert.deepEqual(t.marcadas(), ['EMPRESA 0005'], 'a mesma seleção da tabela')
    assert.deepEqual(t.navegacoes, [], 'a caixinha do cartão não abre a empresa')
    t.fechar()
  }

  // ─────────────── limite de 1.000: a janela avisa e o botão não liga
  {
    const t = montar({ aberta: true, servidor: dubleServidor({ total: 1001 }) })
    await esperar()
    assert.equal(t.contador(), '1.001 empresas · 0 selecionadas')
    await t.clicar('[data-acao="selecionar-todos"]')
    assert.equal(t.contador(), '1.001 empresas · 1.001 selecionadas')
    await t.clicar(t.lixeira())
    assert.equal(texto(t.naJanela('[data-aviso="limite"]')), 'Mais de 1.000 de uma vez. Marque menos e tente de novo.')
    await t.clicar(t.naJanela('input[data-confirmar-de-novo]'))
    assert.equal(t.naJanela('[data-acao="confirmar-selecao"]').disabled, true, 'nem com a 2ª confirmação')
    await t.clicar(t.naJanela('[data-acao="cancelar-selecao"]'))
    assert.equal(t.posts().length, 0)
    t.fechar()
  }

  // ─────────────── M-757 (12/12/2026): uma coluna por plataforma do cadastro (Cadastros › Contas ›
  // Plataforma), na ordem e com o Nome dele; plataforma incluída = coluna nova com o "+" em cada empresa
  {
    const plat = requerer('~/composables/usePlataformas')
    const cabecalho = (t) => {
      const ths = t.$$('.companies-table thead th').map(texto)
      return ths.slice(ths.indexOf('IP') + 2, ths.indexOf('obs')) // depois do IP e do certificado digital
    }
    const t = montar({ aberta: true })
    await esperar()
    assert.deepEqual(cabecalho(t), ['ML', 'Shopee', 'Amazon', 'AliExpress', 'Temu', 'TikTok', 'Shein', 'Magalu', 'Carrefour', 'Netshoes', 'Site'], 'as 11 de hoje, na ordem e com os nomes de hoje')
    t.fechar()

    // O cadastro com o Mercado Pago no fim (e o TikTok renomeado): a coluna nova e o nome novo; a
    // empresa com a plataforma liberada (o servidor libera na inclusão) mostra o "+".
    const servidor = dubleServidor({ total: 2 })
    for (const c of servidor.banco.empresas) c.enabled_marketplaces.push('mercadopago')
    servidor.banco.empresas[1].enabled_marketplaces = [...MKS] // a 2ª bloqueou a nova (o "×")
    const api0 = servidor.api
    servidor.api = async (url, opts = {}) => {
      if (url.startsWith('/api/cadastros/available?')) { servidor.calls.push({ url, method: 'GET' }); return [] }
      const r = await api0(url, opts)
      if (url === '/api/companies/grid') {
        r.marketplaces.push('mercadopago')
        for (const linha of r.rows) linha.stores.mercadopago = null
      }
      return r
    }
    const lista = plat.PLATAFORMAS_RESERVA.map((p) => ({ ...p, nome: p.codigo === 'tiktok' ? 'TikTok Shop' : p.nome }))
    assert.equal(plat.aplicarPlataformas([...lista, { codigo: 'mercadopago', nome: 'Mercado Pago', ordem: 12, simbolo: '' }]), true)
    const u = montar({ aberta: true, servidor })
    await esperar()
    assert.deepEqual(cabecalho(u), ['ML', 'Shopee', 'Amazon', 'AliExpress', 'Temu', 'TikTok Shop', 'Shein', 'Magalu', 'Carrefour', 'Netshoes', 'Site', 'Mercado Pago'])
    const celulas = (apelido) => {
      const tds = [...u.linhaDe(apelido).querySelectorAll('td')]
      return tds.slice(tds.length - 13, tds.length - 1) // as 12 plataformas (antes da obs)
    }
    const nova = celulas('EMPRESA 0001').at(-1).querySelector('button')
    assert.equal(texto(nova), '+')
    assert.equal(nova.title, 'Criar conta em Mercado Pago')
    const bloqueada = celulas('EMPRESA 0002').at(-1).querySelector('button')
    assert.equal(texto(bloqueada), '×')
    assert.equal(bloqueada.title, 'Mercado Pago bloqueado para esta empresa — clique para liberar')
    // O "+" abre a conta nova da plataforma nova, como nas outras (os livres pelo código do cadastro).
    await u.clicar(nova)
    assert.match(texto(document.body), /EMPRESA 0001 · Mercado Pago/)
    assert.deepEqual(servidor.calls.filter((c) => c.url.startsWith('/api/cadastros/available')).map((c) => c.url), [
      '/api/cadastros/available?tipo=fone&marketplace=mercadopago',
      '/api/cadastros/available?tipo=email&marketplace=mercadopago',
      '/api/cadastros/available?tipo=servidor&marketplace=mercadopago',
    ])
    // O filtro de marketplace em A–Z com os nomes do cadastro.
    const opcoes = [...u.$$('select option')].map((o) => [o.value, texto(o)]).filter(([v]) => [...lista.map((p) => p.codigo), 'mercadopago'].includes(v))
    assert.deepEqual(opcoes.map(([, n]) => n), ['AliExpress', 'Amazon', 'Carrefour', 'Magalu', 'Mercado Pago', 'ML', 'Netshoes', 'Shein', 'Shopee', 'Site', 'Temu', 'TikTok Shop'])
    // A leitura do cadastro chegando com a tela aberta: cabeçalho e filtro mudam sozinhos.
    plat.aplicarPlataformas([...lista, { codigo: 'mercadopago', nome: 'Pago', ordem: 12, simbolo: '' }])
    await esperar()
    assert.equal(cabecalho(u).at(-1), 'Pago')
    assert.ok(u.$$('select option').some((o) => o.value === 'mercadopago' && texto(o) === 'Pago'), 'o filtro com o nome novo')
    u.fechar()
    plat.aplicarPlataformas(plat.PLATAFORMAS_RESERVA)
  }

  console.log('companies-lote-m569: ok')
})().catch((e) => { console.error(e); process.exit(1) })
