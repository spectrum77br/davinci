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
  // Sem "Bling" e sem símbolos nos títulos; M-1066: nenhum texto de tela cita o Duoke.
  assert.doesNotMatch(templateSrc, /Bling|Duoke/)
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
    chamadas.push({ url, method: opts.method || 'GET', body: opts.body === undefined ? undefined : JSON.parse(JSON.stringify(opts.body)) })
    const chave = Object.keys(respostas).find((k) => {
      const [metodo, rota] = k.includes(' ') ? k.split(' ') : ['GET', k]
      return metodo === (opts.method || 'GET') && (url === rota || url.startsWith(`${rota}?`) || (metodo === 'PATCH' && url.startsWith(`${rota}/`)))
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
  // ── M-1061: a ficha da Amazon (PUT, teste com o texto GRAVADO, histórico)
  {
    const HIST = [
      { data: '2026-12-17T13:00:00Z', conta: 'kia', pedido: '701-1111111-1111111', situacao: 'Enviada', tentativas: 1 },
      { data: '2026-12-16T10:00:00Z', conta: 'vr', pedido: '701-2222222-2222222', situacao: 'Falhou', tentativas: 3 },
    ]
    const t = montar({
      respostas: {
        [M.ROTAS.lista()]: LISTA,
        [M.ROTAS.historico('amazon_rastreio').split('?')[0]]: HIST,
        [`PUT ${M.ROTAS.amazonGravar('rastreio')}`]: {},
        [`POST ${M.ROTAS.amazonTestar('rastreio')}`]: { assunto: 'x', corpo: 'y', pedido: 'exemplo', cartao: false },
      },
    })
    await t.montar()
    t.estado.abrir(t.estado.naTela.find((l) => l.chave === 'amazon_rastreio'))
    await esperar()
    assert.equal(t.chamadas.at(-1).url, '/api/atendimento/mensagens/amazon_rastreio/historico?limite=20')
    let html = await t.html()
    const ficha = trecho(html, /<aside[^>]*data-ficha-mensagem[\s\S]*<\/aside>/)
    assert.match(ficha, /class="fixed inset-y-0 right-0 z-\[60\] flex w-\[480px\]/, '480px à direita, sem fundo escuro')
    assert.match(ficha, /data-ficha-titulo>Aviso de rastreio</)
    assert.match(ficha, /data-ficha-sub>Amazon · e-mail ao comprador · 13 enviadas desde o início</)
    assert.match(ficha, /data-ficha-situacao>Situação: Postado nos Correios</)
    assert.match(ficha, /Sim \(vale para todas as contas Amazon\)/)
    assert.match(ficha, /Campos que o texto pode usar/)
    assert.match(ficha, /<code class="font-mono">\{pedido_amazon\}<\/code>/)
    assert.match(ficha, /data-acao="fechar"[^>]*>× Fechar</)
    // O histórico: Data | Conta | Pedido | Situação.
    const hist = trecho(ficha, /<div[^>]*data-historico[\s\S]*<\/table>/)
    assert.deepEqual([...hist.matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]), ['Data', 'Conta', 'Pedido', 'Situação'])
    assert.equal((hist.match(/data-historico-linha/g) || []).length, 2)
    assert.match(hist, /701-2222222-2222222<\/td><td[^>]*text-red-600[^>]*>Falhou</)
    // O e-mail do teste vem do usuário; sem mudança, o teste vai com o texto gravado.
    assert.equal(t.estado.emailTeste, 'eu@davinci.test')
    await t.estado.testarAmazon()
    assert.deepEqual(t.chamadas.at(-1), { url: '/api/logistica/mensagens-cliente/rastreio/teste', method: 'POST', body: { email: 'eu@davinci.test' } })
    assert.match(await t.html(), /data-ok>Teste enviado para eu@davinci\.test\.</)
    // Mudança não gravada: o teste trava ("Grave antes de testar").
    t.estado.formAmz.corpo = 'Pedido {pedido_amazon} a caminho.'
    html = await t.html()
    assert.match(html, /<button[^>]*disabled[^>]*data-acao="testar-amazon"/)
    assert.match(html, /data-aviso="grave-antes">Grave antes de testar</)
    const antes = t.chamadas.length
    await t.estado.testarAmazon()
    assert.equal(t.chamadas.length, antes, 'não testa texto não gravado')
    // Gravar: PUT {assunto, corpo, ativo} e relê a lista.
    t.estado.formAmz.ativo = false
    await t.estado.gravarAmazon()
    const put = t.chamadas.find((c) => c.method === 'PUT')
    assert.deepEqual(put, { url: '/api/logistica/mensagens-cliente/rastreio', method: 'PUT', body: { assunto: 'Pedido {pedido_amazon}: Aviso de rastreio', corpo: 'Pedido {pedido_amazon} a caminho.', ativo: false } })
    assert.equal(t.chamadas.filter((c) => c.url === M.ROTAS.lista()).length, 2, 'relê a lista depois de gravar')
    // Os erros 422/502 com os textos de sempre.
    const t2 = montar({
      respostas: {
        [M.ROTAS.lista()]: LISTA,
        [M.ROTAS.historico('amazon_rastreio').split('?')[0]]: [],
        [`PUT ${M.ROTAS.amazonGravar('rastreio')}`]: Object.assign(new Error('HTTP 422'), { statusCode: 422, data: { detail: { code: 'mensagem_sem_pedido' } } }),
        [`POST ${M.ROTAS.amazonTestar('rastreio')}`]: Object.assign(new Error('HTTP 502'), { statusCode: 502, data: { detail: { code: 'email_falhou' } } }),
      },
    })
    await t2.montar()
    t2.estado.abrir(t2.estado.naTela.find((l) => l.chave === 'amazon_rastreio'))
    await t2.estado.testarAmazon()
    assert.match(await t2.html(), /O servidor de e-mail não respondeu/)
    t2.estado.formAmz.corpo = 'sem número'
    await t2.estado.gravarAmazon()
    assert.match(await t2.html(), /O corpo precisa conter \{pedido_amazon\}/)
    assert.match(await t2.html(), /Nenhuma enviada ainda\./)
    // Esc e Fechar fecham.
    t2.estado.fechar()
    assert.doesNotMatch(await t2.html(), /data-ficha-mensagem/)
  }

  // ── M-1061: a ficha do chat (PATCH só das contas mudadas, as partes de cada uma, o Duoke ao ligar)
  {
    const cartao = { tipo: 'cartao_pedido' }
    const fig = { tipo: 'figurinha', figurinha: '0007', pacote: 'br_shoppito' }
    const lojaX = (id, nome, modo, partes, extra = {}) => ({ integration_id: id, loja: nome, modo, partes, pode_enviar: true, por_que_nao_enviar: [], pode_trocar: true, ...extra })
    const ENTREGUE = chat('shopee_entregue', 'Shopee', 'Entregue', 'Entregue → das 9h às 20h', [
      lojaX('s-atlas', 'Atlas', 'simular', [cartao, { tipo: 'texto', texto: 'Seu celular chegou!' }]),
      lojaX('s-bela', 'Bela', 'desligado', [cartao, { tipo: 'texto', texto: 'Sua mala chegou!' }, fig]),
      lojaX('s-kia', 'Kia', 'enviar', [{ tipo: 'texto', texto: 'Sua mala chegou!' }], { pode_trocar: false }),
      lojaX('s-luz', 'Luz', 'desligado', [cartao, { tipo: 'texto', texto: 'Sua mala chegou!' }], { por_que_nao_enviar: ['loja_sem_acesso'] }),
      lojaX('s-mega', 'Mega', 'desligado', [cartao, { tipo: 'texto', texto: 'Sua mala chegou!' }]),
    ])
    ENTREGUE.detalhe.textos_iguais = false
    const respostas = (lista) => ({
      [M.ROTAS.lista()]: lista,
      [M.ROTAS.historico('shopee_entregue').split('?')[0]]: [{ data: '2026-12-17T12:00:00Z', conta: 'Kia', pedido: '251217ABC', situacao: 'Enviada', tentativas: 1 }],
      'PATCH /api/atendimento/automacoes/shopee_entregue': {},
      [`POST ${M.ROTAS.previa()}`]: (_u, o) => ({ partes: o.body.partes.map((p) => ({ ...p, texto: (p.texto || '').replace('{comprador}', 'maria.silva') })), motivos: [] }),
    })
    const t = montar({ respostas: respostas({ ...LISTA, linhas: [ENTREGUE] }) })
    await t.montar()
    t.estado.abrir(t.estado.naTela[0])
    await esperar()
    let html = await t.html()
    let ficha = trecho(html, /<aside[^>]*data-ficha-mensagem[\s\S]*<\/aside>/)
    assert.match(ficha, /data-ficha-sub>Shopee · chat da loja · liga e desliga por conta</)
    // Uma caixinha por conta (A–Z, duas colunas), marcada = enviar; a sem acesso não liga.
    assert.match(ficha, /class="mt-1 grid grid-cols-2/)
    assert.deepEqual([...ficha.matchAll(/data-conta="([^"]+)"/g)].map((m) => m[1]), ['s-atlas', 's-bela', 's-kia', 's-luz', 's-mega'])
    assert.match(trecho(ficha, /<label[^>]*data-conta="s-kia"[\s\S]*?<\/label>/), /checked/)
    assert.match(trecho(ficha, /<label[^>]*data-conta="s-luz"[\s\S]*?<\/label>/), /disabled[\s\S]*data-motivo>conta sem acesso</)
    // O texto mostrado é o da 1ª em enviar (Kia); o aviso dos textos diferentes, com os nomes.
    assert.deepEqual(t.estado.editadas.map((p) => p.texto), ['Sua mala chegou!'])
    assert.match(ficha, /data-aviso="textos-diferentes">\s*O texto não é igual em todas as contas\. Com outro texto: Atlas\./)
    assert.match(ficha, /Campos: <code[^>]*>\{comprador\}<\/code>/)
    // O histórico desenhado.
    assert.match(ficha, /data-historico-linha>[\s\S]*251217ABC[\s\S]*Enviada/)
    // Nada mudou: Gravar travado.
    assert.equal(t.estado.plano.length, 0)
    assert.match(ficha, /<button[^>]*disabled[^>]*data-acao="gravar-chat"/)

    // Liga a Mega e muda o texto. M-1066: ligar não abre quadro nenhum (sem o Duoke e sem o
    // critério); o PATCH só das mudadas.
    t.estado.marcarConta(t.estado.det.lojas.find((l) => l.integration_id === 's-mega'), true)
    t.estado.mudarTexto(0, 'Sua mala chegou, {comprador}!')
    html = await t.html()
    assert.doesNotMatch(html, /data-confirmar-ligar|desliguei-no-duoke|troca-sem-criterio|Duoke/)
    assert.doesNotMatch(html, /<button[^>]*disabled[^>]*data-acao="gravar-chat"/, 'grava direto')
    // A prévia com as partes em edição.
    await t.estado.verPrevia()
    assert.deepEqual(t.chamadas.at(-1).body, { automacao: 'shopee_entregue', integration_id: 's-kia', partes: [{ tipo: 'texto', texto: 'Sua mala chegou, {comprador}!' }] })
    assert.match(await t.html(), /data-previa[\s\S]*Sua mala chegou, maria\.silva!/)
    await t.estado.gravarChat()
    const patches = t.chamadas.filter((c) => c.method === 'PATCH')
    assert.deepEqual(patches.map((c) => c.url.split('/').at(-1)), ['s-bela', 's-kia', 's-luz', 's-mega'], 'só as que mudaram (a Atlas, de outro texto, não)')
    const corpo = Object.fromEntries(patches.map((c) => [c.url.split('/').at(-1), c.body]))
    // A Bela (desligada, mesmo texto): só as partes DELA com o texto trocado (cartão e figurinha ficam).
    assert.deepEqual(corpo['s-bela'], { partes: [cartao, { tipo: 'texto', texto: 'Sua mala chegou, {comprador}!' }, fig] })
    assert.deepEqual(corpo['s-kia'], { partes: [{ tipo: 'texto', texto: 'Sua mala chegou, {comprador}!' }] })
    assert.deepEqual(corpo['s-mega'], { modo: 'enviar', partes: [cartao, { tipo: 'texto', texto: 'Sua mala chegou, {comprador}!' }] }, 'só o modo e as partes')
    assert.equal(t.chamadas.filter((c) => c.url === M.ROTAS.lista()).length, 2, 'gravou: relê a lista')
    assert.match(await t.html(), /data-ok>Gravado em 4 contas\.</)

    // Desmarcar a conta em enviar: o aviso de hoje; cancelou, fica marcada.
    const avisos = []
    const t2 = montar({ respostas: respostas({ ...LISTA, linhas: [ENTREGUE] }), confirmar: (m) => { avisos.push(m); return false } })
    await t2.montar()
    t2.estado.abrir(t2.estado.naTela[0])
    const kia = t2.estado.det.lojas.find((l) => l.integration_id === 's-kia')
    t2.estado.marcarConta(kia, false)
    assert.equal(avisos.length, 1)
    assert.match(avisos[0], /^Tirar "Entregue" de ENVIAR em Kia\?\n\nO DaVinci para de mandar esta mensagem nesta conta: o comprador fica sem ela\.$/)
    assert.doesNotMatch(avisos[0], /Duoke/, 'M-1066: nenhum texto de tela cita o Duoke')
    assert.equal(t2.estado.marcadas['s-kia'], true)
    // Confirmou: desmarca, e o Gravar manda só o modo desligado.
    const t2b = montar({ respostas: respostas({ ...LISTA, linhas: [ENTREGUE] }), confirmar: () => true })
    await t2b.montar()
    t2b.estado.abrir(t2b.estado.naTela[0])
    t2b.estado.marcarConta(t2b.estado.det.lojas.find((l) => l.integration_id === 's-kia'), false)
    await t2b.estado.gravarChat()
    assert.deepEqual(t2b.chamadas.filter((c) => c.method === 'PATCH').map((c) => [c.url.split('/').at(-1), c.body]), [['s-kia', { modo: 'desligado' }]])
    // A Kia não passa no critério (pode_trocar falso): M-1066, ligar não pede o "sei disso".
    const t3 = montar({ respostas: respostas({ ...LISTA, linhas: [{ ...ENTREGUE, detalhe: { ...ENTREGUE.detalhe, lojas: ENTREGUE.detalhe.lojas.map((l) => (l.integration_id === 's-kia' ? { ...l, modo: 'desligado' } : l)) } }] }) })
    await t3.montar()
    t3.estado.abrir(t3.estado.naTela[0])
    t3.estado.marcarConta(t3.estado.det.lojas.find((l) => l.integration_id === 's-kia'), true)
    assert.doesNotMatch(await t3.html(), /troca-sem-criterio|data-confirmar-ligar/)
    assert.equal(t3.estado.podeGravarChat, true)
    await t3.estado.gravarChat()
    assert.deepEqual(t3.chamadas.find((c) => c.method === 'PATCH').body, { modo: 'enviar' })

    // O brinde (duoke_nao_manda): ligar não pede o Duoke.
    const BRINDE = chat('shopee_nao_pago_brinde', 'Shopee', 'Pedido não pago, com brinde por faixa', 'Não pago → 3 h', [lojaX('s-kia', 'Kia', 'desligado', [cartao, { tipo: 'texto', texto: 'Ganhe um brinde!' }])])
    BRINDE.detalhe.duoke_nao_manda = true
    const t4 = montar({ respostas: { ...respostas({ ...LISTA, linhas: [BRINDE] }), [M.ROTAS.historico('shopee_nao_pago_brinde').split('?')[0]]: [], 'PATCH /api/atendimento/automacoes/shopee_nao_pago_brinde': {} } })
    await t4.montar()
    t4.estado.abrir(t4.estado.naTela[0])
    t4.estado.marcarConta(t4.estado.det.lojas[0], true)
    assert.doesNotMatch(await t4.html(), /data-confirmar-ligar/)
    await t4.estado.gravarChat()
    assert.deepEqual(t4.chamadas.find((c) => c.method === 'PATCH').body, { modo: 'enviar' })

    // Sem atendimento_mexe: só leitura (caixinhas e texto travados, sem Gravar).
    const t5 = montar({ respostas: respostas({ ...LISTA, linhas: [ENTREGUE] }), usuario: { email: 'eu@davinci.test', atendimento_mexe: false } })
    await t5.montar()
    t5.estado.abrir(t5.estado.naTela[0])
    html = await t5.html()
    ficha = trecho(html, /<aside[^>]*data-ficha-mensagem[\s\S]*<\/aside>/)
    assert.match(ficha, /data-aviso="so-leitura"/)
    assert.doesNotMatch(ficha, /data-acao="gravar-chat"/)
    for (const m of ficha.matchAll(/<input type="checkbox"[^>]*>/g)) assert.match(m[0], /disabled/)
    assert.match(ficha, /<textarea[^>]*disabled/)
    // Sem "Bling" na ficha.
    assert.doesNotMatch(ficha, /Bling/)

    // Uma conta falhou no meio: o que foi gravado fica, e o que não foi continua marcado e
    // editado na ficha, para tentar de novo (não volta ao que estava no servidor).
    const recusou = Object.assign(new Error('HTTP 409'), { statusCode: 409, data: { detail: { code: 'loja_sem_acesso', motivos: ['loja_sem_acesso'] } } })
    const t6 = montar({ respostas: { ...respostas({ ...LISTA, linhas: [ENTREGUE] }), 'PATCH /api/atendimento/automacoes/shopee_entregue': (url) => (url.endsWith('/s-kia') ? recusou : {}) } })
    await t6.montar()
    t6.estado.abrir(t6.estado.naTela[0])
    t6.estado.marcarConta(t6.estado.det.lojas.find((l) => l.integration_id === 's-mega'), true)
    t6.estado.mudarTexto(0, 'Sua mala chegou, {comprador}!')
    await t6.estado.gravarChat()
    assert.deepEqual(t6.chamadas.filter((c) => c.method === 'PATCH').map((c) => c.url.split('/').at(-1)), ['s-bela', 's-kia'], 'parou na que falhou')
    assert.equal(t6.chamadas.filter((c) => c.url === M.ROTAS.lista()).length, 2, 'releu a lista')
    assert.equal(t6.estado.marcadas['s-mega'], true, 'a Mega continua marcada')
    assert.deepEqual(t6.estado.editadas.map((p) => p.texto), ['Sua mala chegou, {comprador}!'], 'o texto editado fica')
    assert.match(t6.estado.erroFicha.texto, /^Kia: /)
    assert.equal(t6.estado.okFicha, null)
    // Gravando, clicar em outra linha não troca a ficha (a resposta é desta).
    t6.estado.ocupado = true
    t6.estado.abrir({ ...ENTREGUE, chave: 'shopee_outra' })
    assert.equal(t6.estado.selecionada, 'shopee_entregue')
    t6.estado.ocupado = false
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
