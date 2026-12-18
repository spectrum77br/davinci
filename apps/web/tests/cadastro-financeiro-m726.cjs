// Run from apps/web: node tests/cadastro-financeiro-m726.cjs
// M-726 (Prévia 137, 10/12/2026): Cadastros › Financeiro › Fornecedor e Cliente. A página de verdade
// (script e template) com a API de mentira, o topo de Cadastros de verdade, a peça da M-550 e o
// Layout comum (LayoutColunasMenu) de verdade. Trava:
//  - a aba: grupo Financeiro (A–Z, depois de Estoque) com Cliente e Fornecedor, só administrador
//    (decisão do Eduardo, 10/12/2026: aba `adminOnly` e página com o middleware `admin`; antes era
//    a permissão `cadastro_produtos`); uma página para as duas, pelo :aba;
//  - a tela: três fileiras (Financeiro e Fornecedor marcados); barra Layout | Atualizar | + Incluir e,
//    à direita, "2 fornecedores · 0 selecionados"; colunas caixinha, Nome, Tipo, CPF / CNPJ,
//    Inscrição estadual, Endereço, E-mail, Telefone, Contato; vazio = "—"; CPF/CNPJ com máscara;
//  - quem deixa de ser administrador com a tela aberta: + Incluir desligado ("Só administrador") e a
//    linha não abre;
//  - Incluir: o POST leva os campos limpos (PF sem Inscrição estadual); editar: o PATCH só o que mudou;
//  - Cliente: a mesma tela, com a rota e as palavras dele ("0 clientes · 0 selecionados").
// M-972 (Prévia 171, 16/12/2026): a coluna "Fornecedor modelo" / "Cliente modelo" logo depois do Nome
// (vazio "—"; no Layout; ordem guardada antes dela a põe depois do Nome), a lista dos modelos lida ao
// abrir a página e o campo da janela abaixo do Nome ("—" = null; o PATCH só se mudou).
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile, pecaDaOrdem } = require('./topo-cadastros.cjs')

const lib = {}
new Function('exports', transpile(ler('lib/financeiroAgentes.ts')))(lib)
const filtrosLib = {}
new Function('exports', 'require', transpile(ler('lib/importacaoFiltros.ts')))(filtrosLib, require)

// ─────────────── a lib: máscara e o que vai para o servidor
{
  assert.equal(lib.mascaraDocumento('11222333000181', 'PJ'), '11.222.333/0001-81')
  assert.equal(lib.mascaraDocumento('11.222', 'PJ'), '11.222')
  assert.equal(lib.mascaraDocumento('12abc34500019x', 'PJ'), '12.ABC.345/0001-9X', 'CNPJ alfanumérico')
  assert.equal(lib.mascaraDocumento('11144477735', 'PF'), '111.444.777-35')
  assert.equal(lib.mascaraDocumento('1114447773599', 'PF'), '111.444.777-35', 'CPF para em 11')
  assert.equal(lib.mascaraDocumento('111a', 'PF'), '111', 'CPF só números')
  assert.equal(lib.documentoNaTabela({ documento: '11222333000181' }), '11.222.333/0001-81')
  assert.equal(lib.documentoNaTabela({ documento: '11144477735' }), '111.444.777-35')
  assert.equal(lib.documentoNaTabela({ documento: null }), '')
  const f = { ...lib.formularioVazio(), nome: ' Ana ', tipo_pessoa: 'PF', documento: '111.444.777-35', inscricao_estadual: '123', email: ' ' }
  assert.deepEqual(lib.camposDo(f), { nome: 'ana', modelo_id: null, tipo_pessoa: 'PF', documento: '11144477735', inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null })
  assert.equal(lib.camposDo({ ...f, tipo_pessoa: null }).documento, null, 'sem Tipo, sem documento')
  assert.equal(lib.camposDo({ ...f, tipo_pessoa: 'PJ', documento: '11.222.333/0001-81' }).inscricao_estadual, '123')
  assert.deepEqual(lib.mudancas(lib.camposDo(f), { ...lib.camposDo(f), telefone: '11 9' }), { telefone: '11 9' })
  assert.deepEqual(lib.PALAVRAS.cliente, { singular: 'cliente', plural: 'clientes', titulo: 'Cliente' })
}

// ─────────────── a aba (lib/navGroups) e a página (rota, permissão)
const ARQUIVO = 'pages/cadastro-financeiro.vue'
const fonte = ler(ARQUIVO)
{
  const g = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
  // M-972: + Cliente modelo e Fornecedor modelo, em A–Z (Cliente | Cliente modelo | Fornecedor |
  // Fornecedor modelo), também só administrador.
  // M-1094: + Categoria, a primeira na A–Z, também só administrador.
  assert.deepEqual(g.abas.map((t) => [t.label, t.to, t.adminOnly, t.resource]), [
    ['Categoria', '/cadastros/financeiro-categoria', true, undefined],
    ['Cliente', '/cadastros/financeiro-cliente', true, undefined],
    ['Cliente modelo', '/cadastros/financeiro-cliente-modelo', true, undefined],
    // M-1068: a aba Conta financeira (era a aba Banco da primeira fileira).
    ['Conta financeira', '/cadastros/financeiro-conta-financeira', true, undefined],
    ['Fornecedor', '/cadastros/financeiro-fornecedor', true, undefined],
    ['Fornecedor modelo', '/cadastros/financeiro-fornecedor-modelo', true, undefined],
  ])
  const labels = nav.TABS_CADASTROS_GRUPO.map((t) => t.label)
  assert.equal(labels.indexOf('Financeiro'), labels.indexOf('Estoque') + 1, 'depois de Estoque (A–Z)')
  // Só administrador: quem não é não vê o grupo, nem com todas as permissões dos Cadastros.
  const tudo = { view: true, edit: true, delete: true }
  const veFinanceiro = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).some((t) => t.label === 'Financeiro')
  assert.ok(veFinanceiro({ role: 'admin' }))
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'admin' }).find((t) => t.label === 'Financeiro').to, '/cadastros/financeiro-categoria', 'M-1094: abre na primeira (Categoria)')
  for (const permissions of [{ cadastro_produtos: { view: true } }, { cadastro: { view: true } }, { cadastro_produtos: tudo, cadastro: tudo, valuation: tudo }]) {
    assert.ok(!veFinanceiro({ role: 'user', permissions }), JSON.stringify(permissions))
  }
  assert.match(fonte, /path: '\/cadastros\/:aba\(financeiro-fornecedor\|financeiro-cliente\)'/)
  assert.match(fonte, /middleware: \['admin'\],\n\}\)/, 'a página: só administrador (vai para o 403)')
  assert.doesNotMatch(fonte, /middleware: \['permission'\]|resource: 'cadastro_produtos'/)
  const agentes = ler('../api/app/routers/financeiro_agentes.py')
  assert.doesNotMatch(agentes, /require_permission|cadastro_produtos"/, 'o servidor: só administrador, inclusive para ver')
  assert.match(fonte, /key: \(r\) => r\.path/, 'trocar de sub-aba monta a tela de novo')
  const nomes = ler('../api/app/historico/nomes.py')
  assert.ok(nomes.includes('"/cadastros/financeiro-fornecedor": "Cadastros › Financeiro › Fornecedor"'))
  assert.ok(nomes.includes('"/cadastros/financeiro-cliente": "Cadastros › Financeiro › Cliente"'))
}

// ─────────────── a página por SSR
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-financeiro.vue' })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'fin' })
const template = compileTemplate({ source: descriptor.template.content, filename: 'cadastro-financeiro.vue', id: 'fin', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka, '~/lib/importacaoFiltros': filtrosLib })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado', 'LayoutColunasMenu'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))

const MODELOS = () => [
  { id: 'm2', papel: 'fornecedor', nome: 'Serviço', usos: 1 },
  { id: 'm1', papel: 'fornecedor', nome: 'Insumo', usos: 0 },
]
const AGENTES = () => [
  { id: 'a1', papel: 'fornecedor', nome: 'adspower', tipo_pessoa: null, documento: null, inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null },
  { id: 'a2', papel: 'fornecedor', nome: 'company hero', tipo_pessoa: 'PJ', documento: '11222333000181', inscricao_estadual: 'isento', endereco: 'Av. Paulista, 1636', email: 'a@b.com', telefone: '11 4000', contato: 'Ana' },
]

async function pagina({ aba = 'financeiro-fornecedor', admin = true, agentes = AGENTES(), modelos = MODELOS(), modelosFalham = false } = {}) {
  const chamadas = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
    if (method === 'GET' && url.startsWith('/api/financeiro/agente-modelos/')) {
      if (modelosFalham) throw Object.assign(new Error('fora'), { data: { detail: 'Fora do ar.' } })
      return structuredClone(modelos)
    }
    if (method === 'GET') return structuredClone(agentes)
    return {}
  }
  const user = admin ? { role: 'admin', status: 'active' } : { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true } } }
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useIsAdmin: () => Vue.ref(admin),
    useRoute: () => ({ params: { aba }, path: `/cadastros/${aba}` }),
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/composables/useOrdemColunas') return pecaDaOrdem()
    if (n === '~/lib/importacaoFiltros') return filtrosLib
    if (n === '~/lib/financeiroAgentes') return lib
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: `/cadastros/${aba}` })
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('Button', { setup: (_, { slots, attrs }) => () => Vue.h('button', attrs, slots.default?.()) })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  return { p, chamadas, html, assentar }
}

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const titulos = (h) => [...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1]))
const linhas = (h) => [...tabela(h).split('<tbody>')[1].matchAll(/<tr\b[\s\S]*?<\/tr>/g)].map((m) => [...m[0].matchAll(/<td\b[^>]*data-coluna="(?!selecao)[^"]*"[^>]*>([\s\S]*?)<\/td>/g)].map((c) => texto(c[1])))
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([^<]*)/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + a[2].trim()))

;(async () => {
  {
    const { html, chamadas, p } = await pagina()
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/agentes/fornecedor'], ['GET', '/api/financeiro/agente-modelos/fornecedor']])
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[1].includes('*Financeiro'), f[1].join())
    assert.deepEqual(f[2], ['Categoria', 'Cliente', 'Cliente modelo', 'Conta financeira', '*Fornecedor', 'Fornecedor modelo'])
    // M-747 (11/12/2026): no Fornecedor, as 5 do pagamento depois das de hoje (vazio = "—").
    // M-972: "Fornecedor modelo" logo depois do Nome.
    assert.deepEqual(titulos(h), ['', 'Nome', 'Fornecedor modelo', 'Tipo', 'CPF / CNPJ', 'Inscrição estadual', 'Endereço', 'E-mail', 'Telefone', 'Contato',
      'Forma de pagamento', 'Chave PIX', 'Banco', 'Agência', 'Conta'])
    assert.deepEqual(linhas(h), [
      ['adspower', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—'],
      ['company hero', '—', 'Pessoa jurídica', '11.222.333/0001-81', 'isento', 'Av. Paulista, 1636', 'a@b.com', '11 4000', 'Ana', '—', '—', '—', '—', '—'],
    ])
    const barra = h.slice(h.indexOf('data-cadastros-barra'))
    const acoes = [...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1])
    assert.deepEqual(acoes.slice(0, 3), ['layout', 'atualizar', 'incluir'])
    assert.match(texto(h), /2 fornecedores · 0 selecionados/)
    assert.doesNotMatch(barra.slice(0, barra.indexOf('</div>')), /Só administrador/)

    // Incluir: POST com os campos limpos (PF não leva Inscrição estadual).
    p.abrir(null)
    Object.assign(p.form, { nome: ' Ana ', tipo_pessoa: 'PF', documento: '111.444.777-35', inscricao_estadual: 'esquecida', email: 'ana@x.com' })
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'POST'), ['POST', '/api/financeiro/agentes/fornecedor', {
      nome: 'ana', modelo_id: null, tipo_pessoa: 'PF', documento: '11144477735', inscricao_estadual: null, endereco: null, email: 'ana@x.com', telefone: null, contato: null,
      forma_pagamento: null, chave_pix: null, banco: null, agencia: null, conta: null,
    }])
    assert.equal(p.janela, false)
    // Editar: só o que mudou.
    p.abrir(AGENTES()[1])
    assert.equal(p.form.documento, '11.222.333/0001-81', 'a janela mostra com a máscara')
    p.form.telefone = '11 5000'
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'PATCH'), ['PATCH', '/api/financeiro/agentes/fornecedor/a2', { telefone: '11 5000' }])
    // Nome vazio não sai.
    p.abrir(null)
    await p.salvar()
    assert.equal(p.erroJanela, 'Digite o nome.')
  }
  {
    // Quem deixa de ser administrador com a tela aberta (a página já barra quem não é): + Incluir
    // desligado e a linha não abre.
    const { html, p } = await pagina({ admin: false })
    const h = await html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    p.abrir(AGENTES()[0])
    assert.equal(p.janela, false)
  }
  {
    // Cliente: a mesma tela, a rota do cliente e as palavras dele.
    const { html, chamadas } = await pagina({ aba: 'financeiro-cliente', agentes: [] })
    const h = await html()
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/agentes/cliente'], ['GET', '/api/financeiro/agente-modelos/cliente']])
    assert.deepEqual(fileiras(h)[2], ['Categoria', '*Cliente', 'Cliente modelo', 'Conta financeira', 'Fornecedor', 'Fornecedor modelo'])
    assert.match(texto(h), /Nenhum cliente\./)
    assert.match(texto(h), /0 clientes · 0 selecionados/)
  }

  // ─────────────── M-747 (Prévia 142, Parte B, 11/12/2026): os dados de pagamento do Fornecedor
  {
    // A lib: o campo que não vale na Forma vai vazio; a regra "com dados de pagamento".
    const base = { ...lib.formularioVazio(), nome: 'X', chave_pix: ' a@b.com ', banco: 'Itaú', agencia: '0001', conta: '12345-6' }
    assert.deepEqual(lib.pagamentoDo({ ...base, forma_pagamento: 'pix' }), { forma_pagamento: 'pix', chave_pix: 'a@b.com', banco: null, agencia: null, conta: null })
    assert.deepEqual(lib.pagamentoDo({ ...base, forma_pagamento: 'transferencia' }), { forma_pagamento: 'transferencia', chave_pix: null, banco: 'Itaú', agencia: '0001', conta: '12345-6' })
    assert.deepEqual(lib.pagamentoDo(base), { forma_pagamento: null, chave_pix: null, banco: null, agencia: null, conta: null })
    assert.deepEqual(Object.keys(lib.camposDo(base)), ['nome', 'modelo_id', 'tipo_pessoa', 'documento', 'inscricao_estadual', 'endereco', 'email', 'telefone', 'contato'], 'sem o papel (o Cliente), só os campos de sempre')
    assert.equal(lib.camposDo({ ...base, forma_pagamento: 'pix' }, 'fornecedor').chave_pix, 'a@b.com')
    assert.equal('forma_pagamento' in lib.camposDo({ ...base, forma_pagamento: 'pix' }, 'cliente'), false)
    const pix = { documento: '11222333000181', forma_pagamento: 'pix', chave_pix: 'a@b.com', banco: null, agencia: null, conta: null }
    const ted = { documento: '11144477735', forma_pagamento: 'transferencia', chave_pix: null, banco: 'Itaú', agencia: '0001', conta: '1-2' }
    assert.equal(lib.temDadosDePagamento(pix), true)
    assert.equal(lib.temDadosDePagamento(ted), true)
    for (const falta of [{ ...pix, documento: null }, { ...pix, chave_pix: null }, { ...pix, forma_pagamento: null }, { ...ted, banco: null }, { ...ted, agencia: null }, { ...ted, conta: null }, { ...ted, chave_pix: 'x', banco: null }]) {
      assert.equal(lib.temDadosDePagamento(falta), false, JSON.stringify(falta))
    }
    assert.deepEqual(lib.colunasDo('fornecedor').map((c) => c.rotulo).slice(-5), ['Forma de pagamento', 'Chave PIX', 'Banco', 'Agência', 'Conta'])
    assert.deepEqual(lib.colunasDo('cliente').map((c) => c.chave), lib.COLUNAS.map((c) => c.chave), 'o Cliente não tem as colunas do pagamento')
  }
  {
    // A lista: as 5 colunas com o que o fornecedor tem (PIX mostra a Chave; Transferência, os três).
    const agentes = [
      { ...AGENTES()[0], forma_pagamento: 'pix', chave_pix: 'financeiro@ads.com', com_dados_de_pagamento: false },
      { ...AGENTES()[1], forma_pagamento: 'transferencia', banco: 'Itaú', agencia: '0001', conta: '12345-6', com_dados_de_pagamento: true },
    ]
    const { html, chamadas, p } = await pagina({ agentes })
    let h = await html()
    assert.deepEqual(linhas(h).map((l) => l.slice(-5)), [
      ['PIX', 'financeiro@ads.com', '—', '—', '—'],
      ['Transferência', '—', 'Itaú', '0001', '12345-6'],
    ])
    assert.match(h, /<table class="tabela-padrao w-full text-sm border-collapse min-w-\[1420px\]"/, 'a tabela do fornecedor mais larga (14 colunas)')
    // A janela: o bloco depois do Contato, com a nota; sem Forma, os 4 campos desligados.
    p.abrir(null)
    h = await html()
    const janela = h.slice(h.indexOf('data-janela="agente"'))
    assert.ok(janela.indexOf('data-campo="contato"') < janela.indexOf('data-bloco="pagamento"'), 'depois dos campos de hoje')
    const bloco = janela.slice(janela.indexOf('data-bloco="pagamento"'), janela.indexOf('</fieldset>', janela.indexOf('data-bloco="pagamento"')))
    assert.match(bloco, /<legend[^>]*>Dados de pagamento<\/legend>/)
    assert.match(texto(bloco), /Forma de pagamento \* — PIX Transferência Chave PIX \* Banco \* Agência \* Conta \* Sem estes dados o fornecedor não recebe conta a pagar/)
    // O atributo `disabled` (e não o "disabled:" das classes).
    const desligado = (campo, trecho) => new RegExp(`<input[^>]*\\sdisabled(?![:\\w-])[^>]*data-campo="${campo}"`).test(trecho)
    const blocoDe = async () => { const x = await html(); const i = x.indexOf('data-bloco="pagamento"'); return x.slice(i, x.indexOf('</fieldset>', i)) }
    for (const campo of ['chave_pix', 'banco', 'agencia', 'conta']) assert.ok(desligado(campo, bloco), `${campo} desligado sem Forma`)
    // PIX: só a Chave ligada; Transferência: só Banco, Agência e Conta.
    p.escolherForma({ target: { value: 'pix' } })
    let b = await blocoDe()
    assert.deepEqual(['chave_pix', 'banco', 'agencia', 'conta'].map((c) => desligado(c, b)), [false, true, true, true])
    p.escolherForma({ target: { value: 'transferencia' } })
    b = await blocoDe()
    assert.deepEqual(['chave_pix', 'banco', 'agencia', 'conta'].map((c) => desligado(c, b)), [true, false, false, false])
    // Incluir com Transferência: a Chave PIX digitada antes não vai.
    Object.assign(p.form, { nome: 'Oficina', chave_pix: 'sobrou', banco: ' Itaú ', agencia: '0001', conta: '9-9' })
    await p.salvar()
    const post = chamadas.find((c) => c[0] === 'POST')
    assert.deepEqual([post[2].forma_pagamento, post[2].chave_pix, post[2].banco, post[2].agencia, post[2].conta], ['transferencia', null, 'Itaú', '0001', '9-9'])
    // Editar: trocar para PIX manda só o que mudou (os três do banco viram vazio).
    p.abrir(agentes[1])
    assert.equal(p.form.forma_pagamento, 'transferencia')
    p.escolherForma({ target: { value: 'pix' } })
    p.form.chave_pix = '11222333000181'
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'PATCH'), ['PATCH', '/api/financeiro/agentes/fornecedor/a2',
      { forma_pagamento: 'pix', chave_pix: '11222333000181', banco: null, agencia: null, conta: null }])
    // Tirar a Forma ("—") limpa o pagamento.
    p.abrir(agentes[0])
    p.escolherForma({ target: { value: '' } })
    await p.salvar()
    assert.deepEqual(chamadas.filter((c) => c[0] === 'PATCH')[1], ['PATCH', '/api/financeiro/agentes/fornecedor/a1', { forma_pagamento: null, chave_pix: null }])
  }
  {
    // Cliente: sem as 5 colunas, sem o bloco e sem mandar campo de pagamento.
    const { html, chamadas, p } = await pagina({ aba: 'financeiro-cliente', agentes: [{ ...AGENTES()[0], papel: 'cliente', nome: 'Shopee' }] })
    let h = await html()
    assert.deepEqual(titulos(h), ['', 'Nome', 'Cliente modelo', 'Tipo', 'CPF / CNPJ', 'Inscrição estadual', 'Endereço', 'E-mail', 'Telefone', 'Contato'])
    assert.deepEqual(linhas(h), [['Shopee', '—', '—', '—', '—', '—', '—', '—', '—']], 'só o Nome; o resto "—"')
    assert.match(h, /min-w-\[1020px\]/)
    p.abrir(null)
    h = await html()
    assert.doesNotMatch(h, /data-bloco="pagamento"|Dados de pagamento/)
    p.form.nome = 'Amazon'
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'POST')[2], { nome: 'amazon', modelo_id: null, tipo_pessoa: null, documento: null, inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null })
  }
  // ─────────────── M-972 (Prévia 171, 16/12/2026): o modelo do Fornecedor / Cliente
  {
    // A lib: a coluna logo depois do Nome, com o nome do cadastro; o texto é o modelo_nome.
    assert.deepEqual(lib.colunasDo('fornecedor').slice(0, 3).map((c) => [c.chave, c.rotulo]), [['nome', 'Nome'], ['modelo', 'Fornecedor modelo'], ['tipo', 'Tipo']])
    assert.deepEqual(lib.colunasDo('cliente').slice(0, 3).map((c) => [c.chave, c.rotulo]), [['nome', 'Nome'], ['modelo', 'Cliente modelo'], ['tipo', 'Tipo']])
    assert.equal(lib.COLUNAS.find((c) => c.chave === 'modelo').rotulo, 'Modelo', 'a lista de fábrica não muda com o papel')
    assert.equal(lib.textoDaColuna({ modelo_nome: ' Serviço ' }, 'modelo'), 'Serviço')
    assert.equal(lib.textoDaColuna({ modelo_nome: null }, 'modelo'), '')
    assert.equal(lib.textoDaColuna({}, 'modelo'), '')
    // "—" na lista = '' no formulário = null no corpo; o PATCH só leva o modelo se ele mudou.
    assert.equal(lib.formularioVazio().modelo_id, '')
    assert.equal(lib.formularioDe({ ...AGENTES()[1], modelo_id: 'm2', modelo_nome: 'Serviço' }).modelo_id, 'm2')
    assert.equal(lib.formularioDe(AGENTES()[1]).modelo_id, '', 'sem modelo_id (resposta antiga) = "—"')
    assert.equal(lib.camposDo({ ...lib.formularioVazio(), nome: 'X', modelo_id: 'm1' }).modelo_id, 'm1')
    assert.equal(lib.camposDo({ ...lib.formularioVazio(), nome: 'X' }).modelo_id, null)
    const antes = lib.camposDo(lib.formularioDe({ ...AGENTES()[1], modelo_id: 'm2' }), 'fornecedor')
    assert.deepEqual(lib.mudancas(antes, { ...antes, modelo_id: null }), { modelo_id: null })
    assert.deepEqual(lib.mudancas(antes, { ...antes, modelo_id: 'm1' }), { modelo_id: 'm1' })
    assert.deepEqual(lib.mudancas(antes, { ...antes, contato: 'Bia' }), { contato: 'Bia' }, 'sem mudar o modelo, ele não vai')
    // Quem já guardou ordem (de antes da coluna) vê a coluna nova logo depois do Nome; as ocultas
    // guardadas são só as que a pessoa escondeu (a nova não está nelas: fica à vista).
    const ordemLib = {}
    new Function('exports', transpile(ler('lib/ordemColunas.ts')))(ordemLib)
    const fabrica = lib.colunasDo('fornecedor').map((c) => c.chave)
    const guardada = JSON.stringify(fabrica.filter((c) => c !== 'modelo').reverse())
    const lida = ordemLib.lerOrdem(guardada, fabrica)
    assert.equal(lida[lida.indexOf('nome') + 1], 'modelo', lida.join())
    assert.equal(lida.length, fabrica.length)
    assert.match(fonte, /colunasOcultas\.value = guardadas\.filter\(\(chave\) => COLUNAS\.some\(\(c\) => c\.chave === chave\)\)/)
  }
  {
    // A tela: a coluna com o nome do modelo, o campo abaixo do Nome com "—" e os modelos em A–Z.
    const agentes = [
      { ...AGENTES()[0], modelo_id: null, modelo_nome: null },
      { ...AGENTES()[1], modelo_id: 'm2', modelo_nome: 'Serviço' },
    ]
    const { html, chamadas, p } = await pagina({ agentes })
    let h = await html()
    assert.deepEqual(linhas(h).map((l) => l.slice(0, 3)), [['adspower', '—', '—'], ['company hero', 'Serviço', 'Pessoa jurídica']])
    // Centralizada como as outras (só Nome e Endereço à esquerda).
    assert.match(tabela(h), /<th class="px-2 py-2 whitespace-nowrap"[^>]*>Fornecedor modelo<\/th>/)
    assert.match(tabela(h), /<td class="px-2 py-1 whitespace-nowrap" data-coluna="modelo">Serviço<\/td>/)
    // No Layout (mostrar/esconder, ordem e Filtrar): a coluna está na lista do menu, e o Filtrar dela
    // tem "(em branco)" e "Serviço".
    assert.ok(p.colunasOrdenadas.some((c) => c.chave === 'modelo' && c.rotulo === 'Fornecedor modelo'))
    assert.deepEqual(p.opcoes.modelo.map((o) => o.rotulo), ['Serviço', '(em branco)'])
    p.filtrar('modelo', ['Serviço'])
    h = await html()
    assert.deepEqual(linhas(h).map((l) => l[0]), ['adspower'], 'Filtrar pela coluna do modelo')
    p.filtrar('modelo', [])
    // Esconder a coluna pelo Layout.
    p.colunasOcultas = ['modelo']
    h = await html()
    assert.ok(!titulos(h).includes('Fornecedor modelo'))
    p.colunasOcultas = []

    // A janela: o campo logo abaixo do Nome; "—" e os modelos em A–Z (o servidor manda fora de ordem aqui).
    p.abrir(null)
    h = await html()
    const janela = h.slice(h.indexOf('data-janela="agente"'))
    const iNome = janela.indexOf('data-campo="nome"')
    const iModelo = janela.indexOf('data-campo="modelo_id"')
    assert.ok(iNome > 0 && iModelo > iNome && iModelo < janela.indexOf('data-tipo="PJ"'), 'abaixo do Nome, antes do Tipo')
    const campo = janela.slice(janela.lastIndexOf('<label', iModelo), janela.indexOf('</label>', iModelo))
    assert.match(texto(campo), /^Fornecedor modelo — Insumo Serviço$/)
    // ("—" = value vazio: o SSR escreve `<option value>`.)
    assert.deepEqual([...campo.matchAll(/<option value(?:="([^"]*)")?[ >]/g)].map((m) => m[1] ?? ''), ['', 'm1', 'm2'])
    // Incluir com o modelo: vai no POST.
    Object.assign(p.form, { nome: 'Oficina', modelo_id: 'm1' })
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'POST')[2].modelo_id, 'm1')
    // Editar: a janela abre com o modelo dele; trocar manda só o modelo_id; "—" manda null.
    p.abrir(agentes[1])
    assert.equal(p.form.modelo_id, 'm2', 'a lista abre no modelo dele (v-model)')
    p.form.modelo_id = 'm1'
    await p.salvar()
    assert.deepEqual(chamadas.filter((c) => c[0] === 'PATCH').at(-1), ['PATCH', '/api/financeiro/agentes/fornecedor/a2', { modelo_id: 'm1' }])
    p.abrir(agentes[1])
    p.form.modelo_id = ''
    await p.salvar()
    assert.deepEqual(chamadas.filter((c) => c[0] === 'PATCH').at(-1), ['PATCH', '/api/financeiro/agentes/fornecedor/a2', { modelo_id: null }])
    // Sem mexer no modelo, ele não vai.
    p.abrir(agentes[1])
    p.form.contato = 'Bia'
    await p.salvar()
    assert.deepEqual(chamadas.filter((c) => c[0] === 'PATCH').at(-1)[2], { contato: 'Bia' })
    // O Atualizar lê os modelos de novo.
    const antesAtualizar = chamadas.length
    await p.atualizar()
    assert.deepEqual(chamadas.slice(antesAtualizar).map((c) => c[1]).sort(), ['/api/financeiro/agente-modelos/fornecedor', '/api/financeiro/agentes/fornecedor'])
  }
  {
    // A lista dos modelos não veio (fora do ar): a tabela continua e a janela mostra "—" e o modelo
    // que o cadastro aberto já tem.
    const agentes = [{ ...AGENTES()[1], papel: 'cliente', modelo_id: 'mc', modelo_nome: 'Varejo' }]
    const { html, p } = await pagina({ aba: 'financeiro-cliente', agentes, modelosFalham: true })
    let h = await html()
    assert.doesNotMatch(h, /role="alert"/)
    assert.deepEqual(linhas(h).map((l) => l.slice(0, 2)), [['company hero', 'Varejo']])
    p.abrir(agentes[0])
    h = await html()
    const janela = h.slice(h.indexOf('data-janela="agente"'))
    const iModelo = janela.indexOf('data-campo="modelo_id"')
    const campo = janela.slice(janela.lastIndexOf('<label', iModelo), janela.indexOf('</label>', iModelo))
    assert.match(texto(campo), /^Cliente modelo — Varejo$/)
    assert.match(campo, /<option value="mc">Varejo<\/option>/)
    assert.equal(p.form.modelo_id, 'mc')
  }
  // ─────────────── M-986 (16/12/2026): o Nome vira minúscula enquanto se digita
  {
    // A lib: o nome vai sem os espaços das pontas e em minúsculas (com acento também).
    const f = lib.formularioVazio()
    assert.equal(lib.camposDo({ ...f, nome: ' Magazine Luiza ' }).nome, 'magazine luiza')
    assert.equal(lib.camposDo({ ...f, nome: 'AÇÚCAR ÉLITE' }, 'fornecedor').nome, 'açúcar élite')
  }
  {
    // A janela: a dica cinza logo depois do campo, dentro do rótulo do Nome.
    const { html, chamadas, p } = await pagina()
    p.abrir(null)
    let h = await html()
    const janela = h.slice(h.indexOf('data-janela="agente"'))
    const iNome = janela.indexOf('data-campo="nome"')
    const rotulo = janela.slice(janela.lastIndexOf('<label', iNome), janela.indexOf('</label>', iNome))
    assert.match(rotulo, /data-campo="nome"[^>]*><span class="mt-1 block text-\[11px\] text-muted-foreground" data-nota-nome>Fica em letras minúsculas\.<\/span>$/)
    assert.equal(texto(rotulo), 'Nome * Fica em letras minúsculas.')
    // O que se digita vira minúscula e o cursor (ou o trecho marcado) fica onde estava.
    const campo = { value: 'Magazine LUiza', selectionStart: 3, selectionEnd: 5, faixa: null, setSelectionRange(a, b) { this.faixa = [a, b] } }
    p.digitarNome({ target: campo })
    assert.equal(p.form.nome, 'magazine luiza')
    assert.equal(campo.value, 'magazine luiza')
    assert.deepEqual(campo.faixa, [3, 5], 'o cursor fica no lugar')
    h = await html()
    assert.match(h, /<input value="magazine luiza"[^>]*data-campo="nome"/)
    await p.salvar()
    assert.equal(chamadas.find((c) => c[0] === 'POST')[2].nome, 'magazine luiza')
    // Cadastro antigo com maiúscula: ao abrir, o campo já mostra em minúsculas; mudar só o telefone
    // não manda o nome (o servidor baixa o nome ao gravar qualquer campo).
    p.abrir({ ...AGENTES()[1], nome: 'Company Hero' })
    h = await html()
    assert.match(h, /<input value="company hero"[^>]*data-campo="nome"/)
    p.form.telefone = '11 5000'
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'PATCH'), ['PATCH', '/api/financeiro/agentes/fornecedor/a2', { telefone: '11 5000' }])
  }
  console.log('cadastro-financeiro-m726: ok')
})().catch((e) => { console.error(e); process.exit(1) })
