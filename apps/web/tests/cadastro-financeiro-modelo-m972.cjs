// Run from apps/web: node tests/cadastro-financeiro-modelo-m972.cjs
// M-972 (Prévia 171, 16/12/2026): Cadastros › Financeiro › Cliente modelo e Fornecedor modelo. A página
// DE VERDADE (setup + HTML de SSR) com o topo de Cadastros de verdade e a peça da M-550 de verdade; o
// servidor é um dublê (só dados falsos, nenhuma rede). Trava:
//  - as abas: Financeiro em A–Z (Cliente | Cliente modelo | Fornecedor | Fornecedor modelo), todas só
//    administrador; o grupo segue abrindo em Cliente; uma página para as duas, pelo :aba;
//  - a tela: Layout | Excel | Atualizar | + Incluir e, à direita, "3 clientes modelo · 0 selecionados";
//    caixinha + Nome em A–Z; vazio "Nenhum cliente modelo." / "Nenhum fornecedor modelo.";
//  - incluir e renomear (clique na linha); nome repetido mostra a recusa do servidor;
//  - a lixeira: a janela mostra antes o uso ("em uso em 3 clientes") e o aviso; o em uso volta
//    recusado com o motivo do servidor; o sem uso sai de vez;
//  - o Excel: Nome e Em uso, arquivo "cliente-modelo-AAAA-MM-DD";
//  - quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre;
//  - sem Bling, sem símbolo nem contagem no nome das abas; cores só pelo tema.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')
const { registrarTopo, nav, ler, transpile } = require('./topo-cadastros.cjs')

const icones = new Proxy({}, { get: (_, icone) => ({ render: () => Vue.h('i', { 'data-icone': String(icone) }) }) })
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const fileiras = (h) => [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) =>
  [...m[2].matchAll(/<a href="[^"]+" class="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((a) => (/aba-ativa/.test(a[1]) ? '*' : '') + texto(a[2])))
const contagem = (h) => texto(/data-contador>([\s\S]*?)<\/span>/.exec(h)[1]).replace(/\s*×$/, '')
const tabela = (h) => h.slice(h.indexOf('<table'), h.indexOf('</table>'))
const semComentario = (s) => s.replace(/<!--[\s\S]*?-->/g, '')
const nomes = (h) => [...tabela(h).matchAll(/data-celula="nome"[^>]*>([\s\S]*?)<\/td>/g)].map((m) => texto(m[1]))

const lib = {}
new Function('exports', transpile(ler('lib/financeiroAgentes.ts')))(lib)

// A peça da M-550, de verdade.
const pecaLote = {}
new Function('exports', 'require', transpile(ler('composables/useSelecaoLote.ts')))(pecaLote, (n) => (n === 'vue' ? Vue : require(n)))
const caixa = { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('span', { class: attrs.class, disabled: attrs.disabled }, slots.default?.()) }
const reka = { PopoverRoot: caixa, PopoverTrigger: caixa, PopoverPortal: caixa, PopoverContent: { setup: () => () => null } }
const requererComp = (n) => ({ vue: Vue, 'lucide-vue-next': icones, '~/composables/useSelecaoLote': pecaLote, 'reka-ui': reka })[n] ?? require(n)
const COMPONENTES = Object.fromEntries(['SelecaoLoteBarra', 'SelecaoLoteCaixa', 'SelecaoLoteResultado'].map((nome) => {
  const { descriptor: d } = parse(ler(`components/${nome}.vue`), { filename: `${nome}.vue` })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(compileScript(d, { id: nome, inlineTemplate: true }).content))(requererComp, mod, mod.exports)
  return [nome, mod.exports.default]
}))

const ARQUIVO = 'pages/cadastro-financeiro-modelo.vue'
const fonte = ler(ARQUIVO)
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-financeiro-modelo.vue' })
assert.deepEqual(errors, [])
const script = compileScript(descriptor, { id: 'mod' })
const template = compileTemplate({ source: descriptor.template.content, filename: ARQUIVO, id: 'mod', compilerOptions: { bindingMetadata: script.bindings, comments: false } })
assert.deepEqual(template.errors, [])
const codigo = transpile(script.content)
const desenho = transpile(template.code)

const MODELOS = () => [
  { id: 'm-var', papel: 'cliente', nome: 'Varejo', usos: 3 },
  { id: 'm-ata', papel: 'cliente', nome: 'atacado', usos: 0 },
  { id: 'm-mkt', papel: 'cliente', nome: 'Marketplace', usos: 1 },
]

// O dublê do servidor (routers/financeiro_agente_modelos.py).
const servidor = (estado, papel) => (method, url, body) => {
  const rota = `/api/financeiro/agente-modelos/${papel}`
  if (estado.recusar) throw estado.recusar
  if (method === 'GET' && url === rota) return structuredClone(estado.modelos)
  if (method === 'POST' && url === rota) {
    if (estado.modelos.some((m) => m.nome.toLowerCase() === body.nome.toLowerCase())) throw recusa(409, { code: 'modelo_repetido', mensagem: 'Já existe um modelo com este nome.' })
    const m = { id: `m-${estado.modelos.length}`, papel, nome: body.nome, usos: 0 }
    estado.modelos.push(m)
    return structuredClone(m)
  }
  const um = new RegExp(`^${rota}/(m-[a-z0-9]+)$`).exec(url)
  if (method === 'PATCH' && um) {
    const m = estado.modelos.find((x) => x.id === um[1])
    m.nome = body.nome
    return structuredClone(m)
  }
  if (method === 'POST' && url === `${rota}/excluir-varios`) {
    const plural = papel === 'cliente' ? 'clientes' : 'fornecedores'
    const singular = papel
    const usos = (id) => estado.modelos.find((m) => m.id === id).usos
    const quem = (n) => `${n} ${n === 1 ? singular : plural}`
    if (body.so_conferir) return { detalhes: Object.fromEntries(body.ids.map((id) => [id, usos(id) ? `em uso em ${quem(usos(id))}` : 'sem uso'])), recusados: [] }
    const recusados = body.ids.filter(usos).map((id) => ({ id, nome: estado.modelos.find((m) => m.id === id).nome, motivo: `Em uso em ${quem(usos(id))}.` }))
    const livres = body.ids.filter((id) => !usos(id))
    estado.modelos = estado.modelos.filter((m) => !livres.includes(m.id))
    return { excluidos: livres, recusados, notas: [] }
  }
  throw new Error(`api falsa não conhece ${method} ${url}`)
}

async function montar({ aba = 'financeiro-cliente-modelo', admin = true, estado = { modelos: MODELOS() } } = {}) {
  const papel = aba === 'financeiro-fornecedor-modelo' ? 'fornecedor' : 'cliente'
  const chamadas = []
  const baixados = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, ...(body ? [structuredClone(body)] : [])])
    return servidor(estado, papel)(method, url, body)
  }
  const user = admin ? { role: 'admin', status: 'active' } : { role: 'user', status: 'active', permissions: { cadastro_produtos: { view: true } } }
  const ajudas = []
  const globais = {
    definePageMeta: () => {}, useApi: () => ({ api }), useAjuda: (a) => ajudas.push(a), useIsAdmin: () => Vue.ref(admin),
    useRoute: () => ({ params: { aba }, path: `/cadastros/${aba}` }),
    document: { createElement: () => { const a = { click() { baixados.push(a.download) } }; return a } },
    URL: { createObjectURL: () => 'blob:0', revokeObjectURL() {} },
    Blob: class { constructor(partes) { this.partes = partes; baixados.push(partes.join('')) } },
  }
  const requerer = (n) => {
    if (n === 'vue') return { ...Vue, withAsyncContext: (f) => [f(), () => {}] }
    if (n === 'lucide-vue-next') return icones
    if (n === '~/composables/useSelecaoLote') return pecaLote
    if (n === '~/lib/financeiroAgentes') return lib
    if (n === '~/lib/date') return { isoToday: () => '2026-12-16' }
    if (n === 'reka-ui') return reka
    throw new Error(`import inesperado: ${n}`)
  }
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...Object.keys(globais), codigo)(requerer, mod, mod.exports, ...Object.values(globais))
  const cru = await mod.exports.default.setup({}, { expose() {}, emit() {}, attrs: {}, slots: {} })
  const p = Vue.proxyRefs(cru)
  async function html() {
    await assentar()
    const t = {}
    new Function('require', 'exports', desenho)(requerer, t)
    const app = Vue.createSSRApp({ ...mod.exports.default, setup: () => cru, render: t.render })
    app.config.warnHandler = () => {}
    registrarTopo(app, { user, rota: `/cadastros/${aba}` })
    for (const [nome, c] of Object.entries(COMPONENTES)) app.component(nome, c)
    app.component('Button', { inheritAttrs: false, setup: (_, { slots, attrs }) => () => Vue.h('button', { 'data-acao': attrs['data-acao'], disabled: attrs.disabled, type: attrs.type }, slots.default?.()) })
    return semComentario(await renderToString(app))
  }
  return { p, chamadas, html, estado, baixados, ajudas }
}

// ═══════════════════════════════════════════════ 1) as abas, a página e o servidor
{
  const g = nav.TABS_CADASTROS_GRUPO.find((t) => t.label === 'Financeiro')
  assert.deepEqual(g.abas.map((t) => [t.label, t.to, t.adminOnly, t.resource]), [
    ['Categoria', '/cadastros/financeiro-categoria', true, undefined], // M-1094
    ['Cliente', '/cadastros/financeiro-cliente', true, undefined],
    ['Cliente modelo', '/cadastros/financeiro-cliente-modelo', true, undefined],
    ['Conta financeira', '/cadastros/financeiro-conta-financeira', true, undefined], // M-1068
    ['Fornecedor', '/cadastros/financeiro-fornecedor', true, undefined],
    ['Fornecedor modelo', '/cadastros/financeiro-fornecedor-modelo', true, undefined],
  ], 'A–Z, todas só administrador')
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, { role: 'admin' }).find((t) => t.label === 'Financeiro').to, '/cadastros/financeiro-categoria', 'M-1094: o grupo abre na primeira (Categoria)')
  for (const to of ['/cadastros/financeiro-cliente-modelo', '/cadastros/financeiro-fornecedor-modelo']) {
    assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, to).label, 'Financeiro', to)
  }
  // Sem símbolo nem contagem no nome das abas.
  for (const t of g.abas) assert.match(t.label, /^[A-Za-zÀ-ú ]+$/, t.label)
  const tudo = { view: true, edit: true, delete: true }
  const veModelo = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).flatMap((x) => nav.allowedTabs(x.abas, u)).some((t) => /modelo$/.test(t.label) && t.to.includes('financeiro'))
  assert.ok(veModelo({ role: 'admin' }))
  assert.ok(!veModelo({ role: 'user', permissions: { cadastro_produtos: tudo, cadastro: tudo, financeiro_pagar: tudo, financeiro_receber: tudo } }))

  assert.match(fonte, /path: '\/cadastros\/:aba\(financeiro-cliente-modelo\|financeiro-fornecedor-modelo\)'/)
  assert.match(fonte, /key: \(r\) => r\.path/, 'trocar de sub-aba monta a tela de novo')
  assert.match(fonte, /middleware: \['admin'\],\n\}\)/, 'a página: só administrador')
  assert.doesNotMatch(fonte, /Bling/, 'não cita Bling')
  assert.doesNotMatch(semComentario(descriptor.template.content), /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')

  // O servidor e o Histórico (os nomes que a tela usa).
  const rotas = ler('../api/app/routers/financeiro_agente_modelos.py')
  assert.ok(rotas.includes('APIRouter(prefix="/api/financeiro/agente-modelos"'))
  assert.doesNotMatch(rotas, /require_permission/, 'só administrador')
  assert.ok(ler('../api/app/main.py').includes('app.include_router(financeiro_agente_modelos_router.router)'))
  const hnomes = ler('../api/app/historico/nomes.py')
  assert.ok(hnomes.includes('"/cadastros/financeiro-cliente-modelo": "Cadastros › Financeiro › Cliente modelo"'))
  assert.ok(hnomes.includes('"/cadastros/financeiro-fornecedor-modelo": "Cadastros › Financeiro › Fornecedor modelo"'))
}

// ═══════════════════════════════════════════════ 2) a lib
{
  assert.deepEqual(lib.palavrasModelo('cliente'), { singular: 'cliente modelo', plural: 'clientes modelo', titulo: 'Cliente modelo' })
  assert.deepEqual(lib.palavrasModelo('fornecedor'), { singular: 'fornecedor modelo', plural: 'fornecedores modelo', titulo: 'Fornecedor modelo' })
  assert.equal(lib.rotuloModelo('fornecedor'), 'Fornecedor modelo')
  assert.deepEqual(lib.SUBABA_MODELO, { fornecedor: 'financeiro-fornecedor-modelo', cliente: 'financeiro-cliente-modelo' })
  assert.equal(lib.textoUsos('cliente', 1), '1 cliente')
  assert.equal(lib.textoUsos('fornecedor', 3), '3 fornecedores')
  assert.equal(lib.textoUsos('cliente', null), '0 clientes')
  assert.equal(lib.avisoLixeiraModelo('cliente'), 'Modelo usado por algum cliente não sai: troque o modelo deles antes.')
  assert.equal(lib.avisoLixeiraModelo('fornecedor'), 'Modelo usado por algum fornecedor não sai: troque o modelo deles antes.')
  assert.deepEqual(lib.ordenarModelos(MODELOS()).map((m) => m.nome), ['atacado', 'Marketplace', 'Varejo'], 'A–Z sem diferenciar maiúscula')
  assert.equal(lib.csvModelos([{ nome: 'Varejo', usos: 3 }, { nome: 'Do "x"' }]), '"Nome","Em uso"\n"Varejo","3"\n"Do ""x""","0"')
  assert.equal(lib.arquivoExcelModelo('cliente', '2026-12-16'), 'cliente-modelo-2026-12-16.csv')
  assert.equal(lib.arquivoExcelModelo('fornecedor', '2026-12-16'), 'fornecedor-modelo-2026-12-16.csv')
  assert.equal(lib.NOME_MODELO_MAX, 60)
  assert.equal(lib.msgErroModelo(recusa(409, { code: 'modelo_repetido', mensagem: 'Já existe um modelo com este nome.' })), 'Já existe um modelo com este nome.')
  assert.equal(lib.msgErroModelo(recusa(403, { code: 'admin_only' })), 'Só administrador.')
  assert.equal(lib.msgErroModelo(recusa(422, [{ msg: 'String should have at most 60 characters' }])), 'String should have at most 60 characters')
}

;(async () => {
  // ═══════════════════════════════════════════════ 3) a tela do Cliente modelo
  {
    const t = await montar()
    let h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/financeiro/agente-modelos/cliente']])
    const f = fileiras(h)
    assert.equal(f.length, 3, 'três fileiras')
    assert.ok(f[1].includes('*Financeiro'), f[1].join())
    assert.deepEqual(f[2], ['Categoria', 'Cliente', '*Cliente modelo', 'Conta financeira', 'Fornecedor', 'Fornecedor modelo'])
    const barra = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('<table'))
    assert.deepEqual([...barra.matchAll(/data-acao="([^"]+)"/g)].map((m) => m[1]).filter((a) => !/^nome-/.test(a)),
      ['layout', 'excel', 'atualizar', 'incluir', 'selecionar-todos', 'excluir-selecionados'])
    assert.equal(contagem(h), '3 clientes modelo · 0 selecionados')
    assert.deepEqual([...tabela(h).matchAll(/<th\b[^>]*>([\s\S]*?)<\/th>/g)].map((m) => texto(m[1])), ['', 'Nome'])
    assert.deepEqual(nomes(h), ['atacado', 'Marketplace', 'Varejo'], 'A–Z')
    assert.match(h, /<table class="tabela-padrao w-full border-collapse">/)
    assert.equal(t.ajudas.length, 1, 'a ajuda (useAjuda) como a dos Tipos')
    assert.match(JSON.stringify(t.ajudas[0]), /Cliente modelo/)

    // Layout: o filtro pelo Nome.
    t.p.alternarNome('Varejo', false)
    h = await t.html()
    assert.deepEqual(nomes(h), ['atacado', 'Marketplace'])
    assert.equal(t.p.filtroLigado, true)
    t.p.marcarNomes(false)
    h = await t.html()
    assert.match(texto(tabela(h)), /Nenhum cliente modelo com este filtro\./)
    t.p.marcarNomes(true)

    // + Incluir: abre vazia; grava e entra em A–Z.
    t.p.abrirCadastro()
    h = await t.html()
    assert.match(h, /data-janela="cadastro"[\s\S]*Incluir cliente modelo[\s\S]*Nome \*[\s\S]*maxlength="60"/)
    assert.equal(t.p.cadNome, '')
    t.p.cadNome = ' Assinatura '
    await t.p.salvarCadastro()
    h = await t.html()
    assert.deepEqual(t.chamadas.slice(1), [['POST', '/api/financeiro/agente-modelos/cliente', { nome: 'Assinatura' }], ['GET', '/api/financeiro/agente-modelos/cliente']])
    assert.doesNotMatch(h, /data-janela="cadastro"/)
    assert.deepEqual(nomes(h), ['Assinatura', 'atacado', 'Marketplace', 'Varejo'])
    assert.equal(contagem(h), '4 clientes modelo · 0 selecionados')
    // Repetido: a frase do servidor na janela, que fica aberta.
    t.p.abrirCadastro()
    t.p.cadNome = 'varejo'
    await t.p.salvarCadastro()
    h = await t.html()
    assert.match(h, /data-aviso="erro"[^>]*>[\s\S]*Já existe um modelo com este nome\./)
    // Vazio: nem chama o servidor.
    const n = t.chamadas.length
    t.p.cadNome = '  '
    await t.p.salvarCadastro()
    assert.equal(t.chamadas.length, n)
    assert.equal(t.p.cadErro, 'Digite o nome do modelo.')
    t.p.fecharCadastro()
    // Renomear (clicar na linha): a janela abre com o nome e diz quantos usam; PATCH só com o nome.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'Varejo'))
    assert.equal(t.p.cadNome, 'Varejo')
    h = await t.html()
    assert.match(texto(h), /Editar cliente modelo .* 3 clientes usam este modelo: o nome novo aparece neles\./)
    t.p.cadNome = 'Varejo online'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.at(-2), ['PATCH', '/api/financeiro/agente-modelos/cliente/m-var', { nome: 'Varejo online' }])
    // Sem mudar o nome, nem chama.
    t.p.abrirCadastro(t.p.visiveis.find((x) => x.nome === 'atacado'))
    const m = t.chamadas.length
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas.slice(m), [['GET', '/api/financeiro/agente-modelos/cliente']])

    // Excel: Nome e Em uso, todas as linhas, "cliente-modelo-AAAA-MM-DD.csv".
    t.p.alternarNome('Varejo online', false)
    t.p.baixarExcel()
    assert.equal(t.baixados.at(-1), 'cliente-modelo-2026-12-16.csv')
    assert.equal(t.baixados.at(-2), '﻿"Nome","Em uso"\n"Assinatura","0"\n"atacado","0"\n"Marketplace","1"\n"Varejo online","3"', 'com ou sem filtro, todas')
  }
  {
    // A lixeira: a janela mostra antes o uso e o aviso; o em uso volta recusado com o motivo; o sem
    // uso sai de vez (POST …/excluir-varios, nunca DELETE de um em um).
    const t = await montar()
    const varejo = t.p.visiveis.find((x) => x.nome === 'Varejo')
    const atacado = t.p.visiveis.find((x) => x.nome === 'atacado')
    t.p.selecao.alternar(varejo)
    t.p.selecao.alternar(atacado)
    assert.equal(contagem(await t.html()), '3 clientes modelo · 2 selecionados')
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    const [metodo, url, corpo] = t.chamadas.at(-1)
    assert.deepEqual([metodo, url, corpo.so_conferir], ['POST', '/api/financeiro/agente-modelos/cliente/excluir-varios', true], 'a janela pergunta antes (só conferir)')
    assert.equal(t.p.selecao.frase, 'Excluir os 2 clientes modelo marcados?')
    assert.equal(t.p.selecao.detalheTexto(varejo), 'em uso em 3 clientes', 'o uso aparece na janela, antes')
    assert.equal(t.p.selecao.detalheTexto(atacado), 'sem uso')
    // O aviso vai no espaço da janela da peça (#janela), com a palavra do cadastro.
    assert.match(descriptor.template.content, /<template #janela>\s*<p[^>]*data-aviso="de-vez"[^>]*>\s*\{\{ AVISO_LIXEIRA \}\}/)
    assert.equal(t.p.AVISO_LIXEIRA, 'Modelo usado por algum cliente não sai: troque o modelo deles antes.')
    await t.p.selecao.confirmar()
    await assentar()
    let h = await t.html()
    assert.match(t.p.selecao.textoResultado, /^1 excluído; 1 recusado:/)
    assert.match(texto(h), /Varejo[^]*Em uso em 3 clientes\./, 'a recusa com o motivo do servidor')
    assert.deepEqual(nomes(h), ['Marketplace', 'Varejo'], 'o sem uso saiu de vez')
    assert.ok(!t.chamadas.some(([mt]) => mt === 'DELETE'))
    // Um só: a frase com o nome.
    t.p.selecao.limpar()
    t.p.selecao.alternar(t.p.visiveis.find((x) => x.nome === 'Marketplace'))
    await t.p.selecao.abrir(t.p.selecao.excluir)
    await assentar()
    assert.equal(t.p.selecao.frase, 'Excluir o cliente modelo “Marketplace”?')
  }
  {
    // Fornecedor modelo: a mesma tela, a rota e as palavras dele; vazio.
    const t = await montar({ aba: 'financeiro-fornecedor-modelo', estado: { modelos: [] } })
    const h = await t.html()
    assert.deepEqual(t.chamadas, [['GET', '/api/financeiro/agente-modelos/fornecedor']])
    assert.deepEqual(fileiras(h)[2], ['Categoria', 'Cliente', 'Cliente modelo', 'Conta financeira', 'Fornecedor', '*Fornecedor modelo'])
    assert.match(texto(tabela(h)), /Nenhum fornecedor modelo\./)
    assert.equal(contagem(h), '0 fornecedores modelo · 0 selecionados')
    assert.match(h, /<button[^>]*disabled[^>]*data-acao="excel"/, 'Excel desligado sem linha')
    t.p.abrirCadastro()
    assert.match(await t.html(), /Incluir fornecedor modelo/)
    t.p.cadNome = 'Serviço'
    await t.p.salvarCadastro()
    assert.deepEqual(t.chamadas[1], ['POST', '/api/financeiro/agente-modelos/fornecedor', { nome: 'Serviço' }])
    t.p.baixarExcel()
    assert.equal(t.baixados.at(-1), 'fornecedor-modelo-2026-12-16.csv')
    // A lixeira do fornecedor avisa com a palavra dele.
    assert.equal(t.p.AVISO_LIXEIRA, 'Modelo usado por algum fornecedor não sai: troque o modelo deles antes.')
  }
  {
    // Quem deixa de ser administrador com a tela aberta: + Incluir desligado e a linha não abre.
    const t = await montar({ admin: false })
    const h = await t.html()
    assert.match(h, /<button[^>]*disabled[^>]*title="Só administrador"[^>]*data-acao="incluir"/)
    assert.doesNotMatch(tabela(h), /cursor-pointer/)
    t.p.abrirCadastro(t.p.visiveis[0])
    assert.doesNotMatch(await t.html(), /data-janela="cadastro"/)
    const e = await montar({ estado: { modelos: [], recusar: recusa(403, { code: 'admin_only' }) } })
    assert.match(await e.html(), /role="alert"[^>]*>[\s\S]*Só administrador\./)
  }
  console.log('cadastro-financeiro-modelo-m972: ok')
})().catch((e) => { console.error(e); process.exit(1) })
