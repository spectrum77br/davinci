// Run from apps/web: node tests/bancos-sfc.cjs
// Cadastros › Banco (M-443, 04/12/2026): a página de verdade (script e template), com a API de
// mentira e o topo de Cadastros. Só dados FALSOS; nenhuma rede. A aba (só de administrador, em 1º em
// A–Z, com o item Cadastros do menu aceso) está em menu-configuracoes-integracoes.cjs.
// M-471 (04/12/2026): a ordem das colunas, arrastando a linha no Layout ▾ (com a peça comum de
// verdade, composables/useOrdemColunas.ts; as regras dela em tests/ordem-colunas.cjs).
// M-554 (07/12/2026): sem a coluna da lixeira — a caixinha de seleção na 1ª coluna, "+ Incluir"
// (branco) no lugar do "Novo banco", Salvar e Cancelar na célula da Conta da linha nova; a barra, a
// caixinha e o resultado são os da peça da M-550, de verdade. O excluir vários (a janela, o uso, as
// recusas, a seleção que limpa) está em tests/bancos-selecao-m554.cjs, com a página no jsdom.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, ler, transpile } = require('./topo-cadastros.cjs')

const { descriptor, errors } = parse(ler('pages/bancos.vue'), { filename: 'bancos.vue' })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = compileScript(descriptor, { id: 'bancos' })
const template = compileTemplate({ source: tpl, filename: 'bancos.vue', id: 'bancos', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const lib = {}
new Function('exports', transpile(ler('lib/importacaoFiltros.ts')))(lib)
const libOrdem = {}
new Function('exports', transpile(ler('lib/ordemColunas.ts')))(libOrdem)
const pecaDaOrdem = transpile(ler('composables/useOrdemColunas.ts'))
// M-554: a peça de seleção da M-550 (o composable e os 3 componentes), de verdade.
const fonteSelecao = transpile(ler('composables/useSelecaoLote.ts'))
const COMPONENTES_SELECAO = ['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  return [nome, transpile(compileScript(descriptor, { id: nome, inlineTemplate: true }).content)]
})
// Menus fechados não aparecem: o de empresa só quando `aberto`; o Layout ▾, sempre.
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const popover = { props: { open: { default: true } }, setup: (p, { slots }) => { Vue.provide('aberto', () => p.open); return () => slots.default?.() } }
const conteudo = { inheritAttrs: false, setup: (_, { slots, attrs }) => { const aberto = Vue.inject('aberto'); return () => (aberto() ? Vue.h('div', attrs, slots.default?.()) : null) } }
const reka = { PopoverRoot: popover, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: conteudo }

const EMPRESAS = [['e1', 'KIA'], ['e2', 'atlas'], ['e3', 'Órion'], ['e4', 'BARBOSA']].map(([id, apelido]) => ({ id, apelido, razao_social: `${apelido} LTDA` }))
const BANCOS = () => [
  { id: 'b1', company_id: 'e2', empresa: 'atlas', banco: 'Itaú', agencia: '1234', conta: '56789-0' },
  { id: 'b2', company_id: 'e1', empresa: 'KIA', banco: 'Bradesco', agencia: '20', conta: '111-1' },
  { id: 'b3', company_id: 'e1', empresa: 'KIA', banco: 'Itaú', agencia: '3', conta: '' },
]
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })

async function pagina(bancos = BANCOS(), { guardado = {}, recusar = null } = {}) {
  const chamadas = []
  const montados = []
  const servidor = { bancos, recusar, antes: null }
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    await servidor.antes?.(method)
    if (url === '/api/companies') return structuredClone(EMPRESAS)
    if (servidor.recusar) throw servidor.recusar
    // M-554: a rota de lote (aqui, nenhum banco em uso): o "só conferir" só lê.
    if (url === '/api/bancos/excluir-varios') {
      if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((i) => [i, 'sem uso'])), recusados: [] }
      servidor.bancos = servidor.bancos.filter((b) => !body.ids.includes(b.id))
      return { excluidos: body.ids, recusados: [], notas: [] }
    }
    const id = url.split('/')[3]
    if (method === 'GET') return structuredClone(servidor.bancos)
    if (method === 'POST') {
      const criado = { id: 'novo1', empresa: EMPRESAS.find((e) => e.id === body.company_id)?.apelido, ...body }
      servidor.bancos.splice(1, 0, criado) // o lugar dele na ordem do servidor
      return structuredClone(criado)
    }
    const i = servidor.bancos.findIndex((b) => b.id === id)
    if (method === 'DELETE') servidor.bancos.splice(i, 1)
    else Object.assign(servidor.bancos[i], body)
    return {}
  }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.computed(() => true),
    localStorage: { getItem: (k) => guardado[k] ?? null, setItem: (k, v) => { guardado[k] = v }, removeItem: (k) => { delete guardado[k] } },
  }
  // A peça da ordem, uma por página; `ordem` = o que ela deu à tela (o `mover` é o soltar do arrasto).
  let ordem
  let selecao
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}], onMounted: (f) => montados.push(f), onBeforeUnmount: () => {} }
    if (n === '~/composables/useOrdemColunas') {
      const peca = {}
      new Function('exports', 'require', 'localStorage', pecaDaOrdem)(peca, requerer, globais.localStorage)
      return { useOrdemColunas: (...a) => (ordem = peca.useOrdemColunas(...a)) }
    }
    if (n === '~/composables/useSelecaoLote') {
      selecao ??= (() => { const m = {}; new Function('exports', 'require', fonteSelecao)(m, requerer); return m })()
      return selecao
    }
    if (n === 'lucide-vue-next') return new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
    return { 'reka-ui': reka, '~/lib/importacaoFiltros': lib, '~/lib/ordemColunas': libOrdem, '~/assets/css/ordemColunas.css': {} }[n] ?? require(n)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  montados.forEach((f) => f())
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    registrarTopo(app, { user: { role: 'admin', status: 'active' }, rota: '/bancos' })
    for (const [nome, fonte] of COMPONENTES_SELECAO) {
      const c = { exports: {} }
      new Function('require', 'module', 'exports', fonte)(requerer, c, c.exports)
      app.component(nome, c.exports.default)
    }
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const campo = () => ({ target: { value: '', defaultValue: '', blur() {} } })
  return {
    p, chamadas, servidor, guardado, html, assentar, ordem,
    row: (id) => p.bancos.find((b) => b.id === id),
    // Entrar numa célula, digitar (sem `valor`, nada) e sair dela (Enter também sai do campo).
    entrar(id, coluna) { const e = campo(); p.preencher(this.row(id), coluna, e); return e },
    sairDe(id, coluna, e, valor = e.target.value) { e.target.value = valor; p.aoSair(this.row(id), coluna, e) },
    async editar(id, coluna, valor) { this.sairDe(id, coluna, this.entrar(id, coluna), valor); await assentar() },
    gravacoes: () => chamadas.filter(([m]) => !['GET', 'confirm'].includes(m)),
  }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const corpo = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)]
  .map((tr) => [...tr[0].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1])))
const item = (h, coluna) => texto(h.split(`data-layout-item="${coluna}">`)[1])

;(async () => {
  // ─────────────── a tela: topo, barra e tabela
  {
    const { html, chamadas } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/companies'], ['GET', '/api/bancos']])
    assert.equal((h.match(/<h1\b/g) || []).length, 1)
    assert.match(h, /<h1 [^>]*>Cadastros<\/h1>/)
    assert.equal((h.match(/<nav\b/g) || []).length, 1, 'sem 2ª fileira')
    assert.match(h, /<a href="\/bancos" class="[^"]*aba-ativa/)
    // M-554: busca | Layout | Atualizar | + Incluir (branco, no lugar do "Novo banco") e, à direita,
    // a barra da peça: Selecionar todos | lixeira | "3 bancos · 0 selecionados".
    assert.deepEqual([...h.matchAll(/data-(?:acao|campo)="(busca|layout|atualizar|incluir|selecionar-todos|excluir-selecionados)"/g)].map((m) => m[1]), ['busca', 'layout', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.doesNotMatch(h, /novo-banco|Novo banco/)
    assert.match(h, /placeholder="buscar banco, agência, conta\.\.\."/)
    assert.match(h, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*><i data-icone="RefreshCw"/)
    assert.match(h, /<button type="button" class="btn btn-sm h-7 py-0"[^>]*data-acao="incluir"><i data-icone="Plus" class="size-4 mr-1"><\/i> Incluir <\/button>/)
    assert.match(texto(h.split('data-selecao')[1]), /^> Selecionar todos 3 bancos · 0 selecionados/)
    assert.deepEqual(titulos(h), ['', 'Empresa', 'Banco', 'Agência', 'Conta'], 'a caixinha na 1ª; sem a coluna da lixeira')
    assert.match(tabela(h), /<th class="h-\[34px\] w-8 px-2 py-\[5px\]" aria-label="Seleção" data-coluna="selecao"><\/th>/)
    assert.deepEqual(corpo(h).map((l) => l.slice(0, 5)), [
      ['', 'atlas', 'Itaú', '1234', '56789-0'], ['', 'KIA', 'Bradesco', '20', '111-1'], ['', 'KIA', 'Itaú', '3', '—'],
    ], 'na ordem do servidor; vazio = "—"')
    assert.equal((tabela(h).match(/data-caixa-selecao/g) || []).length, 3)
    assert.doesNotMatch(tabela(h), /title="Excluir"|data-icone="Trash2"/)
    const lados = (tag) => [...tabela(h).matchAll(new RegExp(`<${tag} class="[^"]*\\btext-(left|center)\\b`, 'g'))].map((m) => m[1])
    assert.deepEqual(lados('th').slice(0, 4), ['left', 'center', 'center', 'center'], 'só a Empresa à esquerda')
    assert.deepEqual(lados('td').slice(0, 5), ['center', 'left', 'center', 'center', 'center'], 'a caixinha no centro, a Empresa à esquerda')
    // Cores só pelo tema (Amarelo, Azul…): nenhuma fixa; e a tela não cita o Bling.
    assert.match(h, /<table class="tabela-padrao /)
    assert.doesNotMatch(tpl, /#[0-9a-fA-F]{6}\b|rgb\(|\b(bg|text|border|ring)-(white|black|blue|yellow|amber|sky|red|green|emerald|gray|slate)\b/)
    assert.doesNotMatch(ler('pages/bancos.vue'), /bling/i)
  }

  // ─────────────── nenhum banco e nenhuma linha
  {
    const vazia = await pagina([])
    assert.match(tabela(await vazia.html()), /<td colspan="5"[^>]*>\s*Nenhum banco cadastrado\s*<\/td>/)
    vazia.servidor.recusar = recusa(500, { code: 'erro_interno' })
    await vazia.p.naFila(vazia.p.carregar)
    assert.match(await vazia.html(), /role="alert"[^>]*>.*erro_interno[\s\S]*Nenhuma linha/, 'sem ler, não diz que não há banco')
    // A lista não carregou: cancelar um Novo banco tira a mensagem, mas a tela não diz que não há
    // banco; e o menu da empresa tem as empresas.
    const falhou = await pagina([], { recusar: recusa(500, 'Falhou') })
    assert.match(await falhou.html(), /role="alert"[^>]*>.*Falhou[\s\S]*Nenhuma linha/)
    falhou.p.abrirNovo()
    assert.equal(falhou.p.empresasAZ.length, EMPRESAS.length)
    falhou.p.cancelarNovo()
    assert.match(tabela(await falhou.html()), /<td colspan="5"[^>]*>\s*Nenhuma linha\s*<\/td>/)
    const { p, html } = await pagina()
    p.busca = 'zzz'
    assert.match(tabela(await html()), /<td colspan="5"[^>]*>\s*Nenhuma linha\s*<\/td>/)
    p.marcarColunas(false)
    assert.match(tabela(await html()), /<td colspan="1"/)
  }

  // ─────────────── Novo banco
  {
    const t = await pagina([], { guardado: { 'bancos.colunasOcultas': 'agencia,conta' } })
    const { p, chamadas, gravacoes } = t
    assert.deepEqual(titulos(await t.html()), ['', 'Empresa', 'Banco'])
    p.abrirNovo()
    let h = await t.html()
    assert.deepEqual(titulos(h), ['', 'Empresa', 'Banco', 'Agência', 'Conta'], 'com as 4, mesmo escondidas')
    assert.deepEqual(p.colunasOcultas, ['agencia', 'conta'], 'o Layout não muda')
    // M-554: a célula da caixinha vazia; Salvar e Cancelar na célula da Conta.
    assert.deepEqual(corpo(h), [['', 'Escolher empresa *', '', '', 'Salvar Cancelar']], 'sem "Nenhum banco cadastrado"')
    assert.match(tabela(h), /<td class="[^"]*" data-coluna="selecao"><\/td>/)
    assert.match(tabela(h), /data-celula="conta"><div class="flex items-center gap-1"><input[^>]*placeholder="Conta \*"[^>]*><button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar">Salvar<\/button><button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar">Cancelar<\/button><\/div><\/td>/)
    assert.deepEqual([...tabela(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Banco *', 'Agência *', 'Conta *'])
    assert.doesNotMatch(tpl, /\brequired\b/, 'sem borda vermelha')
    assert.match(tabela(h), /class="btn btn-sm btn-primary [^"]*"[^>]*data-acao="salvar"/)
    // Salvar sem empresa: o servidor recusa e o digitado fica.
    Object.assign(p.novo, { banco: 'Itaú', agencia: '1234', conta: '56789-0' })
    t.servidor.recusar = recusa(400, 'Escolha uma empresa cadastrada')
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(gravacoes(), [['POST', '/api/bancos', { company_id: null, banco: 'Itaú', agencia: '1234', conta: '56789-0' }]])
    assert.match(h, /role="alert"[^>]*>.*Escolha uma empresa cadastrada/)
    assert.match(tabela(h), /value="Itaú"[\s\S]*value="1234"[\s\S]*value="56789-0"/)
    // Desmarcar a empresa volta a "Escolher empresa *".
    p.escolherEmpresa(p.novo, EMPRESAS[0], true)
    assert.equal(corpo(await t.html())[0][1], 'KIA')
    p.escolherEmpresa(p.novo, EMPRESAS[0], false)
    assert.equal(corpo(await t.html())[0][1], 'Escolher empresa *')
    // Repetido (409); depois grava, uma vez só no clique duplo, e relê a lista.
    p.escolherEmpresa(p.novo, EMPRESAS[0], true)
    t.servidor.recusar = recusa(409, 'Esse banco já está cadastrado para essa empresa')
    p.salvarNovo()
    assert.match(await t.html(), /Esse banco já está cadastrado para essa empresa/)
    t.servidor.recusar = null
    chamadas.length = 0
    p.salvarNovo()
    p.salvarNovo()
    h = await t.html()
    assert.deepEqual(chamadas, [['POST', '/api/bancos', { company_id: 'e1', banco: 'Itaú', agencia: '1234', conta: '56789-0' }], ['GET', '/api/companies'], ['GET', '/api/bancos']])
    assert.deepEqual([titulos(h), corpo(h)], [['', 'Empresa', 'Banco'], [['', 'KIA', 'Itaú']]])
    assert.doesNotMatch(h, /role="alert"/)
    // Até a resposta a linha nova fica parada: nada se digita, cancela nem salva de novo.
    const s = await pagina()
    s.p.abrirNovo()
    const parados = async () => {
      const linha = tabela(await s.html()).split('data-linha="novo"')[1].split('</tr>')[0]
      return [/<span class="[^"]*" disabled/.test(linha), (linha.match(/ readonly/g) || []).length, (linha.match(/<button[^>]* disabled/g) || []).length]
    }
    assert.deepEqual(await parados(), [false, 0, 0])
    let responder
    s.servidor.antes = (m) => (m === 'POST' ? new Promise((ok) => { responder = ok }) : null)
    s.servidor.recusar = recusa(409, 'Repetido')
    s.p.salvarNovo()
    assert.deepEqual(await parados(), [true, 3, 2])
    responder()
    assert.deepEqual(await parados(), [false, 0, 0], 'recusado: dá para corrigir')
    // No lugar dele na ordem do servidor, mesmo com busca que não o acha. Cancelar fecha a linha.
    const u = await pagina()
    u.p.busca = 'itau'
    u.p.abrirNovo()
    Object.assign(u.p.novo, { company_id: 'e4', banco: 'Caixa', agencia: '1', conta: '2' })
    u.p.salvarNovo()
    assert.deepEqual(corpo(await u.html()).map((l) => l[2]), ['Itaú', 'Caixa', 'Itaú'])
    u.p.abrirNovo()
    u.p.cancelarNovo()
    assert.equal(corpo(await u.html()).length, 3)
    // M-554: + Incluir desligado com a linha nova aberta (como o "Novo banco").
    u.p.abrirNovo()
    assert.match(await u.html(), /<button type="button" class="btn btn-sm h-7 py-0" disabled[^>]*data-acao="incluir"/)
  }

  // ─────────────── menu da empresa
  {
    const { p, html, gravacoes, row, servidor } = await pagina()
    p.abrirMenuEmpresa(row('b2'), true)
    const menu = async () => (await html()).split('data-menu-empresa')[1].split('</table>')[0].split('</td>')[0]
    let h = await menu()
    assert.match(h, /class="[^"]*\bw-64\b/)
    assert.match(h, /placeholder="buscar empresa\.\.\."/)
    const opcoes = (x) => [...x.matchAll(/<label\b([^>]*)>([\s\S]*?)<\/label>/g)].filter((m) => !m[1].includes('display:none')).map((m) => [texto(m[2]), m[2].includes(' checked')])
    assert.deepEqual(opcoes(h), [['atlas', false], ['BARBOSA', false], ['KIA', true], ['Órion', false]], 'A–Z, a atual marcada')
    assert.doesNotMatch(h, /Marcar todas|Limpar/)
    p.buscaEmpresa = 'orion'
    assert.deepEqual(opcoes(await menu()), [['Órion', false]])
    p.buscaEmpresa = 'LTDA' // só no apelido
    assert.deepEqual(opcoes(await menu()), [])
    // Na edição, desmarcar não muda nada; escolher outra grava só o company_id.
    p.escolherEmpresa(row('b2'), EMPRESAS[0], false)
    assert.deepEqual([gravacoes(), row('b2').empresa, p.menuEmpresa], [[], 'KIA', null])
    p.escolherEmpresa(row('b2'), EMPRESAS[2], true)
    assert.equal(corpo(await html())[1][1], 'Órion')
    assert.deepEqual(gravacoes(), [['PATCH', '/api/bancos/b2', { company_id: 'e3' }]])
    servidor.recusar = recusa(409, 'Banco em uso em 2 contas; a empresa não pode mudar')
    p.escolherEmpresa(row('b1'), EMPRESAS[0], true)
    const recusado = await html()
    assert.match(recusado, /Banco em uso em 2 contas; a empresa não pode mudar/)
    assert.deepEqual([corpo(recusado)[0][1], row('b1').company_id], ['atlas', 'e2'], 'a célula volta')
  }

  // ─────────────── editar a célula
  {
    const t = await pagina()
    const { p, gravacoes, chamadas, servidor, row } = t
    // Enter sai do campo (e sair grava); Esc põe de volta o valor gravado antes de sair.
    assert.match(tpl, /@blur="aoSair\(row, c\.chave, \$event\)"\s+@keydown\.enter="sair"\s+@keydown\.esc="preencher\(row, c\.chave, \$event\); sair\(\$event\)"/)
    const e = t.entrar('b1', 'agencia')
    e.target.blur = () => { e.saiu = true }
    p.sair(e)
    assert.deepEqual([e.target.value, e.saiu], ['1234', true])
    for (const igual of ['1234', ' 1234 ']) await t.editar('b1', 'agencia', igual)
    assert.deepEqual(gravacoes(), [], 'sem mudança, nada')
    await t.editar('b1', 'agencia', ' 99 ')
    assert.deepEqual([gravacoes(), row('b1').agencia], [[['PATCH', '/api/bancos/b1', { agencia: '99' }]], '99'], 'só o campo mudado')
    servidor.recusar = recusa(400, 'Preencha banco, agência e conta')
    await t.editar('b1', 'banco', '')
    assert.deepEqual([p.erro, row('b1').banco], ['Preencha banco, agência e conta', 'Itaú'], 'recusado: mensagem, e a célula volta')
    servidor.recusar = recusa(422, [{ loc: ['body', 'banco'], msg: 'x' }]) // sem texto: como no Consórcio
    await t.editar('b1', 'banco', 'X')
    assert.equal(p.erro, '[API] 422')
    // Atualizar clicado logo depois de mexer na célula: lê só depois de gravar.
    servidor.recusar = null
    servidor.antes = (m) => (m === 'PATCH' ? new Promise((r) => setTimeout(r, 30)) : null)
    chamadas.length = 0
    void t.editar('b1', 'conta', '7')
    await p.naFila(p.carregar)
    assert.deepEqual([chamadas.map(([m]) => m), row('b1').conta, p.erro], [['PATCH', 'GET', 'GET'], '7', null])
    // Mexer na célula com a leitura no caminho: o valor novo fica.
    servidor.antes = null
    void p.naFila(p.carregar)
    await t.editar('b1', 'conta', '8')
    assert.equal(row('b1').conta, '8')
    // A linha muda com o campo em foco (Atualizar traz o que outra pessoa gravou): sair sem digitar
    // não grava o valor velho por cima.
    chamadas.length = 0
    const parado = t.entrar('b1', 'conta')
    servidor.bancos[0].conta = 'DE OUTRA PESSOA'
    await p.naFila(p.carregar)
    t.sairDe('b1', 'conta', parado)
    await t.assentar()
    assert.deepEqual([gravacoes(), row('b1').conta], [[], 'DE OUTRA PESSOA'])
    // Com uma gravação lenta na frente, a célula já mostra o valor novo e conferi-la não grava nada;
    // recusadas as duas, volta o que está no servidor.
    const respostas = []
    servidor.antes = (m) => (m === 'PATCH' ? new Promise((ok) => respostas.push(ok)) : null)
    servidor.recusar = recusa(409, 'Não')
    await t.editar('b1', 'conta', 'C1')
    await t.editar('b1', 'conta', 'C2')
    await t.editar('b1', 'agencia', 'A2')
    await t.editar('b1', 'conta')
    assert.deepEqual([row('b1').conta, row('b1').agencia, gravacoes().length], ['C2', 'A2', 1])
    respostas.shift()()
    await t.assentar()
    respostas.shift()()
    await t.assentar()
    assert.deepEqual([row('b1').conta, row('b1').agencia, p.erro], ['DE OUTRA PESSOA', 'A2', 'Não'])
    servidor.recusar = null
    respostas.shift()()
    await t.assentar()
    assert.deepEqual([row('b1').agencia, servidor.bancos[0].agencia, gravacoes().length], ['A2', 'A2', 3])
  }

  // ─────────────── Excluir (M-554: só pela lixeira da barra, a peça da M-550)
  {
    const t = await pagina()
    const { p, html, servidor, chamadas, row } = t
    assert.equal(p.excluir, undefined, 'sem a lixeira de um por vez')
    // A rota de lote espera a vez na fila (uma ida ao servidor por vez): sai só depois da célula
    // que ainda grava; o "só conferir" é leitura e não espera.
    let soltar
    servidor.antes = (m) => (m === 'PATCH' ? new Promise((ok) => { soltar = ok }) : null)
    await t.editar('b2', 'agencia', '21')
    p.selecao.alternar(row('b1'))
    assert.match(texto(await html()), /3 bancos · 1 selecionado ×/)
    await p.selecao.abrir(p.selecao.excluir)
    assert.equal(p.selecao.detalheTexto(row('b1')), 'sem uso')
    const fim = p.selecao.confirmar()
    await t.assentar()
    const lote = '/api/bancos/excluir-varios'
    assert.deepEqual(chamadas.slice(-2), [['PATCH', '/api/bancos/b2', { agencia: '21' }], ['POST', lote, { ids: ['b1'], so_conferir: true }]])
    soltar()
    await fim
    await t.assentar()
    assert.deepEqual(chamadas.slice(-3), [
      ['POST', lote, { ids: ['b1'], confirmados: ['b1'], vistos: { b1: 'sem uso' } }], ['GET', '/api/companies'], ['GET', '/api/bancos'],
    ])
    let h = await html()
    assert.deepEqual(corpo(h).map((l) => l.slice(1, 4)), [['KIA', 'Bradesco', '21'], ['KIA', 'Itaú', '3']])
    assert.match(h, /data-aviso="resultado-selecao"[\s\S]*1 excluído\./)
    assert.match(texto(h), /2 bancos · 0 selecionados/)
    // O Atualizar limpa a seleção e relê.
    p.selecao.alternar(row('b2'))
    assert.equal(p.selecao.selecionados.length, 1)
    await p.atualizar()
    assert.deepEqual([p.selecao.selecionados.length, chamadas.slice(-2).map(([m, u]) => `${m} ${u}`)], [0, ['GET /api/companies', 'GET /api/bancos']])
    h = await html()
    assert.doesNotMatch(h, /role="alert"/)
  }

  // ─────────────── busca e Layout ▾
  {
    const t = await pagina()
    const { p, guardado, html } = t
    const ids = async () => { await t.assentar(); return p.linhas.map((r) => r.id).join() }
    for (const [busca, esperado] of [['ITAU', 'b1,b3'], ['kia', 'b2,b3'], ['1234', 'b1'], ['56789', 'b1'], ['', 'b1,b2,b3']]) {
      p.busca = busca
      assert.equal(await ids(), esperado, `busca "${busca}"`)
    }
    let h = await html()
    assert.deepEqual([...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1]), ['empresa', 'banco', 'agencia', 'conta'])
    for (const c of p.COLUNAS) assert.ok(item(h, c.chave).startsWith(`${c.rotulo} Filtrar`), c.rotulo)
    p.alternarQuadro('conta')
    assert.match(item(await html(), 'conta'), /^Conta Filtrar Marcar todas · Limpar 111-1 56789-0 \(em branco\)/, 'A–Z e "(em branco)" no fim')
    p.marcarValor('conta', '', false)
    assert.equal(await ids(), 'b1,b2')
    h = await html()
    assert.match(item(h, 'conta'), /^Conta Filtro ligado/)
    assert.match(h, /class="btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground[^"]*"[^>]*data-acao="layout"/)
    p.busca = 'kia' // vale junto com o filtro
    assert.equal(await ids(), 'b2')
    await t.editar('b2', 'conta', '') // editar não faz a linha sumir
    assert.equal(await ids(), 'b2')
    p.marcarValores('conta', true)
    p.busca = ''
    assert.equal(await ids(), 'b1,b2,b3')
    assert.equal(p.layoutLigado, false)
    // No navegador ficam só as colunas escondidas.
    p.mostrarColuna('agencia', false)
    assert.deepEqual(titulos(await html()), ['', 'Empresa', 'Banco', 'Conta'])
    assert.deepEqual(guardado, { 'bancos.colunasOcultas': 'agencia' })
    const outra = await pagina(BANCOS(), { guardado: { 'bancos.colunasOcultas': 'coluna_velha,banco,{{' } })
    assert.deepEqual(outra.p.colunasOcultas, ['banco'])
    outra.p.marcarColunas(true)
    assert.equal(titulos(await outra.html()).length, 5)
  }

  // ─────────────── ordem das colunas (M-471)
  {
    const CHAVE = 'bancos.colunasOrdem'
    const FABRICA = ['empresa', 'banco', 'agencia', 'conta']
    const NOVA = ['empresa', 'conta', 'banco', 'agencia']
    const noMenu = (h) => [...h.matchAll(/data-layout-item="(\w+)"/g)].map((m) => m[1])
    const celulas = (h) => [...tabela(h).matchAll(/<tr data-linha="[\s\S]*?<\/tr>/g)].map((tr) => [...tr[0].matchAll(/data-celula="(\w+)"/g)].map((m) => m[1]).join())

    // O exemplo do pedido: Conta solta antes de Banco. Menu, cabeçalho e células na hora, sem reler.
    const t = await pagina()
    const { p, guardado, ordem, html } = t
    assert.deepEqual([noMenu(await html()), guardado], [FABRICA, {}], 'abrir a tela não grava')
    p.alternarQuadro('conta')
    p.busca = 'a'
    const lidas = t.chamadas.length
    ordem.mover('conta', 'banco', FABRICA)
    let h = await html()
    assert.deepEqual([noMenu(h), titulos(h)], [NOVA, ['', 'Empresa', 'Conta', 'Banco', 'Agência']])
    assert.deepEqual(celulas(h), Array(3).fill(NOVA.join()))
    assert.deepEqual(corpo(h)[0], ['', 'atlas', '56789-0', 'Itaú', '1234'])
    // M-554: a caixinha fica na 1ª coluna, fora da ordem do Layout.
    for (const tr of tabela(h).split('<tr data-linha').slice(1)) assert.ok(tr.indexOf('data-coluna="selecao"') < tr.indexOf('data-celula='), 'a caixinha antes')
    assert.deepEqual([t.chamadas.length, p.busca, guardado], [lidas, 'a', { [CHAVE]: JSON.stringify(NOVA) }])
    // A caixa aberta do Filtrar anda com a linha (o mesmo bloco); a ordem não acende o Layout.
    const blocos = h.split('data-menu-layout')[1].split('</table>')[0].split('data-ordem-item="').slice(1)
    assert.deepEqual(blocos.map((b) => [b.match(/^\w+/)[0], b.match(/data-quadro="(\w+)"/)?.[1]]), [['empresa', undefined], ['conta', 'conta'], ['banco', undefined], ['agencia', undefined]])
    assert.equal(p.layoutLigado, false)
    assert.doesNotMatch(h, /bg-primary text-primary-foreground[^"]*"[^>]*data-acao="layout"/)
    // A alça fora do label, com a dica; o arrasto começa só na linha (o quadro do Filtrar fica fora dela).
    for (const b of blocos) assert.match(b, /^\w+"><div class="ordem-linha [^"]*" data-layout-item="\w+"><span class="ordem-alca" title="Arraste para mudar a ordem" aria-hidden="true"><\/span><label /)
    assert.equal((tpl.match(/@pointerdown=/g) || []).length, 1)
    // No alto, numa linha, 6px entre eles.
    assert.match(h, /<div class="flex h-6 items-center gap-\[6px\] whitespace-nowrap [^"]*"><button type="button"[^>]*>Marcar todas<\/button><span[^>]*>·<\/span><button type="button"[^>]*>Limpar<\/button><span[^>]*>·<\/span><button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original">Ordem original<\/button><\/div>/)

    // Esconder, mostrar, Marcar todas e Limpar não mudam a ordem: a coluna volta para o lugar dela.
    p.mostrarColuna('banco', false)
    h = await html()
    assert.deepEqual([titulos(h), noMenu(h)], [['', 'Empresa', 'Conta', 'Agência'], NOVA])
    p.mostrarColuna('banco', true)
    assert.deepEqual(titulos(await html()), ['', 'Empresa', 'Conta', 'Banco', 'Agência'])
    p.marcarColunas(false)
    h = await html()
    assert.deepEqual([titulos(h), noMenu(h)], [[''], NOVA])
    p.marcarColunas(true)
    assert.deepEqual(titulos(await html()), ['', 'Empresa', 'Conta', 'Banco', 'Agência'])
    assert.equal(guardado[CHAVE], JSON.stringify(NOVA))

    // Recarregar mantém. Linha nova: as 4, mesmo escondidas, na ordem; o digitado anda com a coluna.
    const r = await pagina(BANCOS(), { guardado: { [CHAVE]: JSON.stringify(NOVA), 'bancos.colunasOcultas': 'agencia' } })
    assert.deepEqual(titulos(await r.html()), ['', 'Empresa', 'Conta', 'Banco'])
    r.p.abrirNovo()
    h = await r.html()
    assert.deepEqual([...tabela(h).matchAll(/placeholder="([^"]+)"/g)].map((m) => m[1]), ['Conta *', 'Banco *', 'Agência *'])
    // M-554: Salvar e Cancelar andam com a Conta (a célula dela), não ficam no fim.
    assert.deepEqual(corpo(h)[0], ['', 'Escolher empresa *', 'Salvar Cancelar', '', ''])
    Object.assign(r.p.novo, { banco: 'Itaú', agencia: '1234', conta: '56789-0' })
    const digitado = async () => [...tabela(await r.html()).split('data-linha="novo"')[1].split('</tr>')[0].matchAll(/data-celula="(\w+)"[^>]*>(?:<div[^>]*>)?(?:<input[^>]* value="([^"]*)")?/g)].map((m) => [m[1], m[2]])
    assert.deepEqual(await digitado(), [['empresa', undefined], ['conta', '56789-0'], ['banco', 'Itaú'], ['agencia', '1234']])
    r.ordem.mover('empresa', null, NOVA)
    assert.deepEqual(await digitado(), [['conta', '56789-0'], ['banco', 'Itaú'], ['agencia', '1234'], ['empresa', undefined]])
    // A Empresa leva o menu e o alinhamento dela.
    h = await r.html()
    for (const tag of ['th', 'td']) {
      const lados = [...tabela(h).matchAll(new RegExp(`<${tag} class="[^"]*\\btext-(left|center)\\b`, 'g'))].map((m) => m[1])
      assert.deepEqual(lados.slice(tag === 'td' ? 1 : 0).slice(0, 4), ['center', 'center', 'center', 'left'], tag)
    }
    assert.equal(corpo(h)[0][4], 'Escolher empresa *')

    // Ordem original: a de fábrica, sem a chave nova; caixinhas, filtros e o digitado ficam.
    r.p.marcarValor('banco', r.p.opcoes.banco[0].valor, false)
    r.p.ordemOriginal()
    assert.deepEqual((await digitado()).map((c) => c[0]), FABRICA)
    assert.deepEqual([r.guardado, r.p.colunasOcultas, r.p.filtros.banco.length, r.p.novo.conta], [{ 'bancos.colunasOcultas': 'agencia' }, ['agencia'], 1, '56789-0'])

    // Guardada estragada, com desconhecida, repetida ou faltando.
    for (const [texto, esperada] of [
      ['{{{', FABRICA], ['', FABRICA], ['"conta"', FABRICA], ['{"conta":1}', FABRICA],
      ['["conta","coluna_velha","conta","empresa","banco","agencia"]', ['conta', 'empresa', 'banco', 'agencia']],
      ['["conta","empresa"]', ['conta', 'empresa', 'banco', 'agencia']],
      ['["conta","banco"]', ['empresa', 'conta', 'banco', 'agencia']],
    ]) {
      const e = await pagina(BANCOS(), { guardado: { [CHAVE]: texto } })
      assert.deepEqual([noMenu(await e.html()), e.guardado], [esperada, { [CHAVE]: texto }], texto)
    }

    // A peça é a comum: nada dela copiado na tela. As cores dela são do tema (Amarelo e Azul têm as suas).
    assert.deepEqual(descriptor.styles, [])
    assert.doesNotMatch(ler('pages/bancos.vue'), /draggable|@drag|pointermove|pointerup|Arraste para/)
    const temas = ler('assets/css/globals.css')
    for (const cor of ['--primary', '--tema-cabecalho']) {
      assert.ok(ler('assets/css/ordemColunas.css').includes(`hsl(var(${cor}))`), cor)
      for (const tema of ['amarelo', 'azul']) assert.match(temas, new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*${cor}: `), `${tema}: ${cor}`)
    }
  }

  console.log('bancos-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
