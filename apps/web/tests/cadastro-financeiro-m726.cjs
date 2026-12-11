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
  assert.deepEqual(lib.camposDo(f), { nome: 'Ana', tipo_pessoa: 'PF', documento: '11144477735', inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null })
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
  assert.deepEqual(g.abas.map((t) => [t.label, t.to, t.adminOnly, t.resource]), [
    ['Cliente', '/cadastros/financeiro-cliente', true, undefined],
    ['Fornecedor', '/cadastros/financeiro-fornecedor', true, undefined],
  ])
  const labels = nav.TABS_CADASTROS_GRUPO.map((t) => t.label)
  assert.equal(labels.indexOf('Financeiro'), labels.indexOf('Estoque') + 1, 'depois de Estoque (A–Z)')
  // Só administrador: quem não é não vê o grupo, nem com todas as permissões dos Cadastros.
  const tudo = { view: true, edit: true, delete: true }
  const veFinanceiro = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).some((t) => t.label === 'Financeiro')
  assert.ok(veFinanceiro({ role: 'admin' }))
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'admin' }).find((t) => t.label === 'Financeiro').to, '/cadastros/financeiro-cliente')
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

const AGENTES = () => [
  { id: 'a1', papel: 'fornecedor', nome: 'adspower', tipo_pessoa: null, documento: null, inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null },
  { id: 'a2', papel: 'fornecedor', nome: 'company hero', tipo_pessoa: 'PJ', documento: '11222333000181', inscricao_estadual: 'isento', endereco: 'Av. Paulista, 1636', email: 'a@b.com', telefone: '11 4000', contato: 'Ana' },
]

async function pagina({ aba = 'financeiro-fornecedor', admin = true, agentes = AGENTES() } = {}) {
  const chamadas = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [body] : [])])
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
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/agentes/fornecedor']])
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[1].includes('*Financeiro'), f[1].join())
    assert.deepEqual(f[2], ['Cliente', '*Fornecedor'])
    // M-747 (11/12/2026): no Fornecedor, as 5 do pagamento depois das de hoje (vazio = "—").
    assert.deepEqual(titulos(h), ['', 'Nome', 'Tipo', 'CPF / CNPJ', 'Inscrição estadual', 'Endereço', 'E-mail', 'Telefone', 'Contato',
      'Forma de pagamento', 'Chave PIX', 'Banco', 'Agência', 'Conta'])
    assert.deepEqual(linhas(h), [
      ['adspower', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—', '—'],
      ['company hero', 'Pessoa jurídica', '11.222.333/0001-81', 'isento', 'Av. Paulista, 1636', 'a@b.com', '11 4000', 'Ana', '—', '—', '—', '—', '—'],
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
    assert.deepEqual(chamadas[1], ['POST', '/api/financeiro/agentes/fornecedor', {
      nome: 'Ana', tipo_pessoa: 'PF', documento: '11144477735', inscricao_estadual: null, endereco: null, email: 'ana@x.com', telefone: null, contato: null,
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
    assert.deepEqual(chamadas, [['GET', '/api/financeiro/agentes/cliente']])
    assert.deepEqual(fileiras(h)[2], ['*Cliente', 'Fornecedor'])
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
    assert.deepEqual(Object.keys(lib.camposDo(base)), ['nome', 'tipo_pessoa', 'documento', 'inscricao_estadual', 'endereco', 'email', 'telefone', 'contato'], 'sem o papel (o Cliente), só os campos de sempre')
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
    assert.match(h, /<table class="tabela-padrao w-full text-sm border-collapse min-w-\[1300px\]"/, 'a tabela do fornecedor mais larga (13 colunas)')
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
    assert.deepEqual(titulos(h), ['', 'Nome', 'Tipo', 'CPF / CNPJ', 'Inscrição estadual', 'Endereço', 'E-mail', 'Telefone', 'Contato'])
    assert.deepEqual(linhas(h), [['Shopee', '—', '—', '—', '—', '—', '—', '—']], 'só o Nome; o resto "—"')
    assert.match(h, /min-w-\[900px\]/)
    p.abrir(null)
    h = await html()
    assert.doesNotMatch(h, /data-bloco="pagamento"|Dados de pagamento/)
    p.form.nome = 'Amazon'
    await p.salvar()
    assert.deepEqual(chamadas.find((c) => c[0] === 'POST')[2], { nome: 'Amazon', tipo_pessoa: null, documento: null, inscricao_estadual: null, endereco: null, email: null, telefone: null, contato: null })
  }
  console.log('cadastro-financeiro-m726: ok')
})().catch((e) => { console.error(e); process.exit(1) })
