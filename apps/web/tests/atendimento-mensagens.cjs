// node tests/atendimento-mensagens.cjs — a aba "Mensagens" do Atendimento
// (`components/AtendimentoMensagens.vue`, M-1060 e M-1061, Prévia 186, aprovado pelo dono em 17/12/2026).
// O que a tela tem de garantir:
//  - a aba: só o administrador, entre Garantia e Métricas (?tab=mensagens);
//  - o contrato: as rotas que a tela chama existem no backend (M-1059);
//  - a lista: as 7 colunas na ordem, Plataforma e depois Mensagem (A–Z), "Nenhuma" em cinza, o Texto
//    numa linha (inteiro na dica), Enviadas à direita, a faixa da Amazon desligada;
//  - a barra: a busca procura também na Situação; Plataforma; Contas (a Amazon e as linhas em que a
//    conta marcada está em enviar); Layout esconde, filtra e reordena, e guarda no navegador; Excel do
//    que está na tela; "N mensagens".
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, fonte, filename }
}
const guardado = new Map()
globalThis.localStorage = {
  getItem: (k) => (guardado.has(k) ? guardado.get(k) : null),
  setItem: (k, v) => guardado.set(k, String(v)),
  removeItem: (k) => guardado.delete(k),
}
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    if (rel.endsWith('.vue')) {
      const { descriptor } = sfc(`../${rel}`)
      new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
    } else {
      const fonte = fs.readFileSync(path.resolve(__dirname, `../${rel}.ts`), 'utf8')
      new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    }
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const apiPy = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}

const tela = sfc('../components/AtendimentoMensagens.vue')
const M = requerer('~/components/AtendimentoMensagens.vue')
const setupSrc = tela.descriptor.scriptSetup.content
const templateSrc = semComentarios(tela.descriptor.template.content)

// ------------------------------------------------ a aba no Atendimento
{
  const pagina = fs.readFileSync(path.resolve(__dirname, '../pages/atendimento.vue'), 'utf8')
  const abas = [...(pagina.match(/const ABAS[\s\S]*?\n\]/) || [''])[0].matchAll(/value: '([a-z]+)', label: '([^']+)'/g)].map((m) => `${m[1]}:${m[2]}`)
  assert.deepEqual(abas, ['gerente:Gerente', 'caixa:Caixa', 'mail:E-mail', 'garantia:Garantia', 'mensagens:Mensagens', 'metricas:Métricas'], 'entre Garantia e Métricas')
  assert.match(pagina, /\| 'gerente' \| 'mensagens'\n/, 'no type Aba')
  assert.match(pagina, /\(a\.value !== 'mensagens' \|\| ehAdmin\.value\)/, 'só o administrador')
  assert.match(pagina, /function abasDe\(veEmail: boolean, veGerente: boolean\)/, 'os 2 argumentos')
  assert.match(pagina, /<LazyAtendimentoMensagens v-if="aba === 'mensagens'" \/>/)
  // Sem "Bling" e sem símbolos nos títulos.
  assert.doesNotMatch(templateSrc, /Bling/)
}

// ------------------------------------------------ o contrato com o backend (M-1059)
{
  const py = apiPy('routers/atendimento_automacoes.py')
  const rotas = new Set([...py.matchAll(/^@router\.(get|post|patch|put)\("([^"]+)"/gm)].map((m) => `${m[1].toUpperCase()} /api/atendimento${m[2]}`))
  assert.ok(rotas.has(`GET ${M.ROTAS.lista()}`))
  assert.match(py, /async def listar_mensagens\(\n(?:    .*\n){1,3}?    user: Annotated\[User, Depends\(require_admin\)\],\n\) ->/, 'só administrador')
  for (const c of ['chave', 'plataforma', 'mensagem', 'situacao', 'canal', 'contas_ligadas', 'texto', 'enviadas_7d', 'detalhe']) {
    assert.match(py, new RegExp(`"${c}": `), c)
  }
  assert.deepEqual(M.COLUNAS.map((c) => c.rotulo), ['Plataforma', 'Situação', 'Mensagem', 'Canal', 'Contas ligadas', 'Texto', 'Enviadas 7 dias'])
  for (const c of M.COLUNAS) assert.doesNotMatch(c.rotulo, /[^\p{L}\p{N} ]/u, `sem símbolo: ${c.rotulo}`)
  assert.deepEqual(Object.values(M.GUARDA).map((k) => k.split('.').slice(0, 2).join('.')), ['atendimento.mensagens', 'atendimento.mensagens', 'atendimento.mensagens'])
}

// ------------------------------------------------ as funções puras
const loja = (id, nome, modo, texto = 'Oi, {comprador}!') => ({
  integration_id: id, loja: nome, modo, partes: [{ tipo: 'cartao_pedido' }, { tipo: 'texto', texto }], pode_enviar: true, por_que_nao_enviar: [], pode_trocar: true,
})
const chat = (chave, plataforma, mensagem, situacao, lojas, extra = {}) => ({
  chave, plataforma, mensagem, situacao, canal: 'Chat',
  contas_ligadas: lojas.some((l) => l.modo === 'enviar') ? `${lojas.filter((l) => l.modo === 'enviar').length} de ${lojas.length}` : 'Nenhuma',
  texto: lojas[0]?.partes.find((p) => p.tipo === 'texto')?.texto || '',
  enviadas_7d: 0,
  detalhe: { automacao: chave, campos: { comprador: 'o usuário do comprador' }, so_simulacao: null, travada: false, duoke_nao_manda: false, textos_iguais: true, lojas },
  ...extra,
})
const amazon = (evento, mensagem, situacao, ativo = true, enviadas = 0) => ({
  chave: `amazon_${evento}`, plataforma: 'Amazon', mensagem, situacao, canal: 'E-mail', contas_ligadas: ativo ? 'Todas' : 'Nenhuma',
  texto: `Olá, {cliente}. Pedido {pedido_amazon}: ${mensagem}.`, enviadas_7d: enviadas,
  detalhe: { evento, assunto: `Pedido {pedido_amazon}: ${mensagem}`, corpo: `Olá, {cliente}. Pedido {pedido_amazon}: ${mensagem}.`, ativo, enviadas_total: enviadas + 10, campos: { cliente: 'primeiro nome', pedido_amazon: 'número do pedido na Amazon (obrigatório)' } },
})
const LISTA = {
  envio_amazon_ligado: false,
  linhas: [
    chat('tiktok_convite', 'TikTok', 'Convite para seguir a loja', '1ª mensagem do comprador → 1 min', [loja('t-mini', 'Mini', 'enviar')]),
    chat('shopee_entregue', 'Shopee', 'Entregue', 'Entregue → das 9h às 20h', [loja('s-kia', 'Kia', 'enviar', 'Sua mala chegou, {comprador}!'), loja('s-atlas', 'Atlas', 'simular')], { enviadas_7d: 42 }),
    chat('shopee_convite', 'Shopee', 'Convite para seguir a loja', '1ª mensagem do comprador → 1 min', [loja('s-kia', 'Kia', 'desligado'), loja('s-atlas', 'Atlas', 'enviar')]),
    chat('shopee_pos_conclusao', 'Shopee', 'Pós-conclusão', 'Concluído sem avaliação → 4 h', [loja('s-kia', 'Kia', 'simular'), loja('s-atlas', 'Atlas', 'desligado')]),
    amazon('rastreio', 'Aviso de rastreio', 'Postado nos Correios', true, 3),
    amazon('entregue', 'Pacote entregue', 'Rastreio registrou a entrega', false),
  ],
}
{
  const ordenadas = M.ordenarLinhas(LISTA.linhas)
  assert.deepEqual(ordenadas.map((l) => l.chave), ['amazon_rastreio', 'amazon_entregue', 'shopee_convite', 'shopee_entregue', 'shopee_pos_conclusao', 'tiktok_convite'])
  assert.deepEqual(M.opcoesDeContas(LISTA.linhas), [
    { valor: 's-atlas', rotulo: 'Atlas · Shopee' },
    { valor: 's-kia', rotulo: 'Kia · Shopee' },
    { valor: 't-mini', rotulo: 'Mini · TikTok' },
  ])
  const todas = ['s-atlas', 's-kia', 't-mini']
  const passa = (desmarcadas) => ordenadas.filter((l) => M.passaContas(l, desmarcadas, todas)).map((l) => l.chave)
  assert.equal(passa([]).length, 6, 'sem filtro: tudo')
  assert.deepEqual(passa(['s-atlas', 't-mini']), ['amazon_rastreio', 'amazon_entregue', 'shopee_entregue'], 'só a Kia: a Amazon e onde a Kia está em enviar')
  assert.deepEqual(passa(['s-kia', 's-atlas', 't-mini']), ['amazon_rastreio', 'amazon_entregue'], 'nenhuma marcada: só a Amazon')
  assert.equal(M.contadorTexto(1), '1 mensagem')
  assert.equal(M.contadorTexto(22), '22 mensagens')
  assert.deepEqual(M.lerFiltros('{"texto":["a"],"x":3}'), { texto: ['a'] })
  assert.deepEqual(M.lerFiltros('estragado'), {})
  assert.equal(M.textoDaCelula(LISTA.linhas[1], 'enviadas_7d'), '42')
}

// ------------------------------------------------ a tela de verdade (setup + SSR, API falsa)
const script = compileScript(tela.descriptor, { id: 'mensagens', inlineTemplate: false })
const tpl = compileTemplate({ source: tela.descriptor.template.content, filename: tela.filename, id: 'mensagens', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [], 'o template compila')

const LAYOUT = { props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], render() { return Vue.h('span', { 'data-layout': this.colunas.map((c) => c.chave).join(',') }) } }
const BOTAO = { props: ['rotulo', 'opcoes', 'desmarcados', 'acao', 'dica', 'baixo'], render() { return Vue.h('button', { 'data-acao': this.acao, 'data-opcoes': this.opcoes.map((o) => o.rotulo).join('|') }, this.rotulo) } }

function montar({ respostas, usuario = { email: 'eu@davinci.test', atendimento_mexe: true }, confirmar = () => true }) {
  const chamadas = []
  const montados = []
  const baixados = []
  const responder = async (url, opts = {}) => {
    chamadas.push({ url, method: opts.method || 'GET', body: opts.body === undefined ? undefined : structuredClone(opts.body) })
    const chave = Object.keys(respostas).find((k) => {
      const [metodo, rota] = k.includes(' ') ? k.split(' ') : ['GET', k]
      return metodo === (opts.method || 'GET') && (url === rota || url.startsWith(`${rota}?`))
    })
    if (!chave) throw new Error(`rota inesperada: ${opts.method || 'GET'} ${url}`)
    const valor = typeof respostas[chave] === 'function' ? respostas[chave](url, opts) : respostas[chave]
    if (valor instanceof Error) throw valor
    return structuredClone(valor)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    useApi: () => ({ api: responder }),
    useAuthStore: () => ({ user: usuario }),
    confirm: confirmar,
    window: { addEventListener: () => {}, removeEventListener: () => {} },
    URL: { createObjectURL: (b) => { baixados.push({ blob: b }); return 'blob:x' }, revokeObjectURL: () => {} },
    document: { createElement: () => { const a = { click: () => { baixados.at(-1).nome = a.download } }; return a } },
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const bruto = comp.setup({}, { emit: () => {}, expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho) })
    a.config.warnHandler = () => {}
    a.component('LayoutColunasMenu', LAYOUT)
    a.component('AtendimentoCaixaFiltroBotao', BOTAO)
    return semComentarios(await renderToString(a))
  }
  return { estado, chamadas, baixados, html, async montar() { for (const fn of montados) await fn(); await esperar() } }
}
const linhasDe = (html) => [...html.matchAll(/<tr[^>]*data-mensagem="([^"]+)"[^>]*>([\s\S]*?)<\/tr>/g)].map((m) => [m[1], [...m[2].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((c) => c[1].trim())])
const cabecalhoDe = (html) => [...trecho(html, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])

async function principal() {
  // ── a lista
  {
    const t = montar({ respostas: { [M.ROTAS.lista()]: LISTA } })
    await t.montar()
    assert.deepEqual(t.chamadas.map((c) => c.url), [M.ROTAS.lista()])
    let html = await t.html()
    assert.match(trecho(html, /<div[^>]*data-tabela-mensagens[\s\S]*<\/table>/), /class="tabela-padrao/)
    assert.deepEqual(cabecalhoDe(html), ['Plataforma', 'Situação', 'Mensagem', 'Canal', 'Contas ligadas', 'Texto', 'Enviadas 7 dias'])
    const linhas = linhasDe(html)
    assert.deepEqual(linhas.map((l) => l[0]), ['amazon_rastreio', 'amazon_entregue', 'shopee_convite', 'shopee_entregue', 'shopee_pos_conclusao', 'tiktok_convite'])
    assert.deepEqual(linhas[3][1], ['Shopee', 'Entregue → das 9h às 20h', 'Entregue', 'Chat', '1 de 2', 'Sua mala chegou, {comprador}!', '42'])
    assert.deepEqual(linhas[1][1].slice(0, 5), ['Amazon', 'Rastreio registrou a entrega', 'Pacote entregue', 'E-mail', 'Nenhuma'])
    // "Nenhuma" em cinza; Texto numa linha com reticências (inteiro na dica); Enviadas à direita.
    const entregueAmz = trecho(html, /<tr[^>]*data-mensagem="amazon_entregue"[\s\S]*?<\/tr>/)
    assert.match(entregueAmz, /class="[^"]*text-muted-foreground[^"]*" data-celula="contas_ligadas">Nenhuma</)
    const entregue = trecho(html, /<tr[^>]*data-mensagem="shopee_entregue"[\s\S]*?<\/tr>/)
    assert.match(entregue, /class="[^"]*truncate[^"]*" data-celula="texto" title="Sua mala chegou, \{comprador\}!"/)
    assert.match(entregue, /class="[^"]*text-right[^"]*" data-celula="enviadas_7d">42</)
    assert.match(html, /<th[^>]*class="[^"]*text-right[^"]*"[^>]*>Enviadas 7 dias<\/th>/)
    // A faixa da Amazon desligada no servidor.
    assert.match(html, /data-aviso="amazon-desligada">\s*Envio da Amazon desligado no servidor\s*</)
    // A barra: busca, Contas, Plataforma, Layout, Excel e "N mensagens".
    const barra = trecho(html, /<div[^>]*data-barra-mensagens[\s\S]*?data-contador[^>]*>[^<]*<\/span>/)
    assert.match(barra, /placeholder="Buscar mensagem…"/)
    assert.match(barra, /data-acao="mensagens-contas"[^>]*>Contas<[\s\S]*data-acao="mensagens-plataforma"[^>]*>Plataforma<[\s\S]*data-layout="plataforma,situacao,mensagem,canal,contas_ligadas,texto,enviadas_7d"[\s\S]*data-acao="excel"/)
    assert.match(barra, /data-acao="mensagens-contas" data-opcoes="Atlas · Shopee\|Kia · Shopee\|Mini · TikTok"/)
    assert.match(barra, /data-acao="mensagens-plataforma" data-opcoes="Amazon\|Shopee\|TikTok"/)
    assert.match(barra, /data-contador>6 mensagens</)
    // Clicar na linha marca a linha.
    t.estado.abrir(t.estado.naTela[3])
    html = await t.html()
    assert.match(trecho(html, /<tr[^>]*data-mensagem="shopee_entregue"[^>]*>/), /linha-selecionada/)

    // A busca procura na Situação (e na mensagem e no texto), sem acento.
    t.estado.busca = 'concluido sem avaliacao'
    assert.deepEqual(t.estado.naTela.map((l) => l.chave), ['shopee_pos_conclusao'])
    t.estado.busca = 'mala chegou'
    assert.deepEqual(t.estado.naTela.map((l) => l.chave), ['shopee_entregue'])
    t.estado.busca = ''
    // Plataforma.
    t.estado.filtrar('_plataforma', ['Amazon', 'Shopee'])
    assert.deepEqual(t.estado.naTela.map((l) => l.chave), ['tiktok_convite'])
    t.estado.filtrar('_plataforma', [])
    // Contas: só a Atlas marcada — a Amazon e onde a Atlas está em enviar.
    t.estado.filtrar('_contas', ['s-kia', 't-mini'])
    assert.deepEqual(t.estado.naTela.map((l) => l.chave), ['amazon_rastreio', 'amazon_entregue', 'shopee_convite'])
    html = await t.html()
    assert.match(html, /data-contador>3 mensagens</)
    t.estado.filtrar('_contas', [])
    // Layout: o Filtrar de uma coluna (Canal).
    assert.deepEqual(Object.keys(t.estado.opcoes).sort(), M.COLUNAS.map((c) => c.chave).sort(), 'Filtrar em todas as colunas')
    t.estado.filtrar('canal', ['Chat'])
    assert.deepEqual(t.estado.naTela.map((l) => l.chave), ['amazon_rastreio', 'amazon_entregue'])
    await esperar()
    assert.deepEqual(JSON.parse(localStorage.getItem(M.GUARDA.filtros)).canal, ['Chat'], 'os filtros ficam no navegador')
    t.estado.filtrar('canal', [])
    // Layout: esconde coluna (e guarda).
    t.estado.colunasOcultas = ['situacao', 'canal']
    html = await t.html()
    assert.deepEqual(cabecalhoDe(html), ['Plataforma', 'Mensagem', 'Contas ligadas', 'Texto', 'Enviadas 7 dias'])
    await esperar()
    assert.equal(localStorage.getItem(M.GUARDA.ocultas), 'situacao,canal', 'fica neste navegador')
    // Layout: reordena (a mesma peça do arrastar) e guarda.
    t.estado.ordem.mover('texto', 'plataforma')
    html = await t.html()
    assert.deepEqual(cabecalhoDe(html), ['Texto', 'Plataforma', 'Mensagem', 'Contas ligadas', 'Enviadas 7 dias'])
    assert.equal(JSON.parse(localStorage.getItem(M.GUARDA.ordem))[0], 'texto')
    // Excel: as linhas e colunas à vista, na ordem do Layout.
    t.estado.filtrar('_plataforma', ['Amazon', 'TikTok'])
    t.estado.baixarExcel()
    assert.equal(t.baixados.length, 1)
    assert.match(t.baixados[0].nome, /^atendimento-mensagens-\d{4}-\d{2}-\d{2}\.csv$/)
    const csv = (await t.baixados[0].blob.text()).replace(/^﻿/, '').split('\n')
    assert.deepEqual(csv, [
      '"Texto","Plataforma","Mensagem","Contas ligadas","Enviadas 7 dias"',
      '"Oi, {comprador}!","Shopee","Convite para seguir a loja","1 de 2","0"',
      '"Sua mala chegou, {comprador}!","Shopee","Entregue","1 de 2","42"',
      '"Oi, {comprador}!","Shopee","Pós-conclusão","Nenhuma","0"',
    ])
    t.estado.filtrar('_plataforma', [])
    t.estado.ordem.original()
    t.estado.colunasOcultas = []
  }
  // ── com o envio da Amazon ligado: sem a faixa
  {
    const t = montar({ respostas: { [M.ROTAS.lista()]: { ...LISTA, envio_amazon_ligado: true } } })
    await t.montar()
    assert.doesNotMatch(await t.html(), /data-aviso="amazon-desligada"/)
  }
  // ── erro da API
  {
    const t = montar({ respostas: { [M.ROTAS.lista()]: Object.assign(new Error('HTTP 500'), { statusCode: 500 }) } })
    await t.montar()
    assert.match(await t.html(), /role="alert"[^>]*>\s*Não consegui carregar as mensagens/)
  }
}

principal().then(() => console.log('ok — atendimento-mensagens')).catch((e) => {
  console.error(e)
  process.exit(1)
})
