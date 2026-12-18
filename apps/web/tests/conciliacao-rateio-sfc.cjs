// node tests/conciliacao-rateio-sfc.cjs — o RATEIO DE DESPESA ENTRE PEDIDOS na Conciliação
// (tarefa 14, aprovada pelo dono em 19/11/2026). A linha de despesa sem pedido (Ads da
// Amazon, ajuste no extrato; Product Ads do ML na fatura) é dividida entre pedidos da
// mesma loja: a parte de cada um sai só do Sobrou e da margem (como o ICMS DIFAL).
// O que estas travas protegem, e por quê:
//  - o diálogo (ConciliacaoRateio): os 3 critérios (proporcional marcado), a prévia do
//    servidor com "Total rateado = R$ X ✔" só quando a soma bate no centavo, o digitado
//    que confere a soma antes, a pergunta antes de gravar, o botão que não manda duas
//    vezes, as recusas 409/422 em frase (rodada_em_andamento, linha_rateada) e a
//    resposta que não chegou (pode ter gravado: trava até fechar);
//  - o Extrato do dia: "Ou ratear entre pedidos" só com canEdit e FORA do bloco que some
//    com o dia fechado (quase todo dia está fechado: dentro dele o botão nunca aparecia);
//    a linha rateada esconde Vincular/Classificar e o Desfazer pede motivo;
//  - o Resumo: o link "Ratear" nas Cobranças só com canEdit, a linha informativa
//    "Rateado para pedidos" e o "Ver rateios" do rateio com linha sumida;
//  - a página: a marca RAT, o termo "− rateio" na conta do Raio-X, o bloco "Rateios
//    recebidos" com o aviso de pedido cancelado, Desfazer e Refazer, e o colspan das
//    linhas vazias igual ao cabeçalho (era 19 para 20 colunas).
// Aqui: Vue SSR com a API falsa (o molde de reembolso-sfc e atendimento-reembolso-cliente).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(compiled.errors, [], `${rel}: template compila`)
  const script = compileScript(descriptor, { id: path.basename(rel) })
  return { descriptor, fonte, filename, render: compiled.code, bindings: script.bindings }
}

// lib/conciliacao.ts: o módulo dos rótulos e ajudantes (não importa nada)
const LIB = (() => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/conciliacao.ts'), 'utf8')))(require, mod, mod.exports)
  return mod.exports
})()
// lib/date.ts: o dia de Brasília (a página importa o isoDateBrt para o Refazer)
const DATA = (() => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/date.ts'), 'utf8')))(require, mod, mod.exports)
  return mod.exports
})()
// lib/gerentes.ts: quem vê a aba Gerente (M-723; a página importa o podeVerGerente)
const GERENTES = (() => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, '../lib/gerentes.ts'), 'utf8')))(require, mod, mod.exports)
  return mod.exports
})()
// M-764/M-765: a lista de plataformas da tela (o composable de verdade; fora do Nuxt fica a reserva)
const PLAT = (() => {
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(fs.readFileSync(path.join(__dirname, '../composables/usePlataformas.ts'), 'utf8')))(require, mod, mod.exports)
  return mod.exports
})()
const cache = new Map()
const icone =(nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) })
const icones = new Proxy({}, { get: (_, nome) => icone(nome) })
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/lib/conciliacao') return LIB
  const m = /^~\/components\/(.+\.vue)$/.exec(nome)
  if (!m) return require(nome)
  if (!cache.has(m[1])) cache.set(m[1], exportsDe(sfc(`../components/${m[1]}`).descriptor))
  return cache.get(m[1])
}
// O <script> comum (não o setup) é o módulo dos ajudantes exportados.
function exportsDe(descriptor) {
  const mod = { exports: {} }
  if (!descriptor.script) return mod.exports
  new Function('require', 'module', 'exports', transpile(descriptor.script.content))(requerer, mod, mod.exports)
  return mod.exports
}
function renderDe(sfcx) {
  const compilado = {}
  new Function('exports', 'require', transpile(sfcx.render))(compilado, require)
  return compilado.render
}
// Todos os nomes do topo do <script setup> (o que o template usa).
function nomesDoSetup(sfcx) {
  return Object.keys(sfcx.bindings).filter((n) => new RegExp(`^(?:const|let|function|async function) ${n}\\b`, 'm').test(sfcx.descriptor.scriptSetup.content))
}
// O setup sem os imports, com o que ele usa por parâmetro (async: a página tem await no topo).
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
function setupDe(sfcx, params) {
  const src = sfcx.descriptor.scriptSetup.content.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '')
  const nomes = Object.keys(params)
  return new AsyncFunction(...nomes, transpile(src, ts.ModuleKind.ESNext) + `\nreturn { ${nomesDoSetup(sfcx).join(', ')} }`)(...nomes.map((n) => params[n]))
}
const semComentarios = (h) => h.replace(/<!--[\s\S]*?-->/g, '')
// O espaço do Intl ("R$ 50,00") vira espaço comum; as marcas somem; as entidades voltam.
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')
  .replace(/[\s ]+/g, ' ').trim()
const esperar = () => new Promise((r) => setTimeout(r, 0))
const assentar = async () => { for (let i = 0; i < 4; i++) await esperar() }
const botao = (h, dado) => (h.match(new RegExp(`<button[^>]*${dado}[^>]*>`)) || [])[0] || ''
const desligado = (tag) => /\sdisabled(?=[\s>=])/.test(tag)
const erroHttp = (status, detail) => Object.assign(new Error(String(status)), { status, statusCode: status, data: { detail } })
const semRede = () => new Error('[POST] "/api/conciliacao/rateios": <no response> Failed to fetch')

// A API falsa: guarda as chamadas e responde por "MÉTODO /caminho".
function apiFalsa(rotas) {
  const chamadas = []
  return {
    chamadas,
    api: async (url, opts) => {
      const metodo = (opts && opts.method) || 'GET'
      chamadas.push({ url, metodo, query: opts && opts.query ? structuredClone(opts.query) : undefined, body: opts && opts.body !== undefined ? structuredClone(opts.body) : undefined })
      const rota = rotas[`${metodo} ${url}`]
      if (!rota) throw new Error(`rota inesperada: ${metodo} ${url}`)
      const r = await rota(url, opts)
      if (r instanceof Error) throw r
      return structuredClone(r)
    },
  }
}
function toastsFalsos() {
  const lista = []
  const empurra = (tipo) => (t, l) => lista.push([tipo, t, l])
  return { lista, success: empurra('ok'), error: empurra('erro'), info: empurra('info'), warning: empurra('aviso') }
}
// Renderiza um SFC com o estado dado; os componentes viram marcas (o ConciliacaoRateio
// mostra as props que recebeu).
async function html(sfcx, estado) {
  const app = Vue.createSSRApp({ setup: () => estado, render: renderDe(sfcx) })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...sfcx.descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) {
    if (nome === 'ConciliacaoRateio') {
      app.component(nome, {
        props: ['aberto', 'loja', 'integrationId', 'linhas', 'de', 'ate', 'inicio', 'criterio', 'descricao', 'pedidosDeAntes', 'canEdit'],
        setup: (p) => () => Vue.h('div', { 'data-stub-rateio': '', 'data-props': JSON.stringify({ ...p }) }),
      })
    } else app.component(nome, icone(nome))
  }
  return semComentarios(await renderToString(app))
}
const propsDoStub = (h) => {
  const m = h.match(/data-stub-rateio[^>]*data-props="([^"]*)"/)
  return m ? JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, '&')) : null
}

// 17/12 (M-1082): render no "cliente" com um renderizador mínimo (sem DOM): os @click do
// template viram props onClick que o teste chama — um clique de verdade no handler.
function montarNoCliente(sfcx, estado) {
  const solto = (extra) => ({ props: {}, children: [], parent: null, ...extra })
  const ops = {
    insert(filho, pai, ancora) {
      filho.parent = pai
      const i = ancora ? pai.children.indexOf(ancora) : -1
      if (i >= 0) pai.children.splice(i, 0, filho)
      else pai.children.push(filho)
    },
    remove(filho) { const p = filho.parent; if (p) p.children.splice(p.children.indexOf(filho), 1) },
    // o bastante para as diretivas v-model (escutam eventos e leem options/value)
    createElement: (tag) => solto({ tag, options: [], style: {}, addEventListener() {}, removeEventListener() {}, setAttribute() {} }),
    createText: (text) => solto({ text }),
    createComment: (comentario) => solto({ comentario }),
    setText(no, text) { no.text = text },
    setElementText(el, text) { el.children = [solto({ text, parent: el })] },
    parentNode: (no) => no.parent || null,
    nextSibling(no) { const p = no.parent; return p ? p.children[p.children.indexOf(no) + 1] || null : null },
    patchProp(el, chave, _antes, depois) { el.props[chave] = depois },
    insertStaticContent(conteudo, pai, ancora) { const n = solto({ text: conteudo }); ops.insert(n, pai, ancora); return [n, n] },
  }
  const raiz = solto({ tag: 'raiz' })
  const app = Vue.createRenderer(ops).createApp({ setup: () => estado, render: renderDe(sfcx) })
  app.config.warnHandler = () => {}
  for (const nome of new Set([...sfcx.descriptor.template.content.matchAll(/<([A-Z][A-Za-z0-9]*)/g)].map((m) => m[1]))) app.component(nome, { render: () => null })
  app.mount(raiz)
  const achar = (no, attr, lista = []) => {
    if (no.props && no.props[attr] !== undefined) lista.push(no)
    for (const f of no.children || []) achar(f, attr, lista)
    return lista
  }
  const textoDe = (no) => (no.text || '') + (no.children || []).map(textoDe).join('')
  return { raiz, achar: (attr) => achar(raiz, attr), textoDe, desmontar: () => app.unmount() }
}

const RC = requerer('~/components/AtendimentoReembolsoCliente.vue')
const dialogoSfc = sfc('../components/ConciliacaoRateio.vue')
const RT = exportsDe(dialogoSfc.descriptor)
const extratoSfc = sfc('../components/ConciliacaoExtrato.vue')
const resumoSfc = sfc('../components/ConciliacaoResumo.vue')
const paginaSfc = sfc('../pages/conciliacao.vue')

// ------------------------------------------------------------------ os dados
const PEDIDOS = [
  // 17/12 (M-1081): o nº na plataforma (p3 sem ele: balcão, aparece o 300003)
  { id: 'p1', pedido_bling: '300001', numeroloja: '2000015873341921', data_venda: '2026-11-10T15:00:00Z', bling_total: 100, situacao: 'bateu', situacao_label: 'Bateu', etapa: 'conciliado', sobrou: 30, rateio: null },
  { id: 'p2', pedido_bling: '300002', numeroloja: '2612162AWPSD54', data_venda: '2026-11-11T15:00:00Z', bling_total: 50, situacao: 'aguardando', situacao_label: 'Aguardando liberação', etapa: 'aguardando', sobrou: null, rateio: null },
  { id: 'p3', pedido_bling: '300003', numeroloja: null, data_venda: '2026-11-12T15:00:00Z', bling_total: 50, situacao: 'vencido', situacao_label: 'Não liberado (vencido)', etapa: 'pendencia', sobrou: null, rateio: 5 },
]
const DESPESAS = [
  { id: 'm1', origem: 'ml_fatura', tipo: 'fatura_publicidade', tipo_label: 'Fatura: publicidade', data: '2026-11-10T03:00:00Z', descricao: 'Product Ads', valor: 60, classificacao: 'publicidade', dia_fechado: false, tem_credito_igual: false },
  { id: 'm2', origem: 'ml_fatura', tipo: 'fatura_publicidade', tipo_label: 'Fatura: publicidade', data: '2026-11-11T03:00:00Z', descricao: 'Product Ads', valor: 40, classificacao: 'publicidade', dia_fechado: false, tem_credito_igual: false },
  { id: 'm3', origem: 'tiktok_extrato', tipo: 'ajuste_tiktok', tipo_label: 'Ajuste da TikTok', data: '2026-11-12T13:00:00Z', descricao: 'ajuste', valor: 15, classificacao: null, dia_fechado: true, tem_credito_igual: true },
]
// A prévia como o servidor faz: centavos, sobra para o pedido de maior base (empate: menor nº).
function previaFalsa(body, pedidos = PEDIDOS, linhas = DESPESAS) {
  const total = body.movimento_ids.reduce((s, id) => s + Math.round(linhas.find((l) => l.id === id).valor * 100), 0)
  const alvo = body.pedido_ids.map((id) => pedidos.find((p) => p.id === id))
  let partes
  if (body.criterio === 'digitado') {
    partes = body.partes.map((x) => ({ id: x.pedido_id, c: Math.round(x.valor * 100) }))
  } else {
    const pesos = alvo.map((p) => (body.criterio === 'iguais' ? 1 : Math.round(p.bling_total * 100)))
    const soma = pesos.reduce((a, b) => a + b, 0)
    partes = alvo.map((p, i) => ({ id: p.id, c: Math.round((total * pesos[i]) / soma) }))
    const resto = total - partes.reduce((s, x) => s + x.c, 0)
    const maior = [...alvo].sort((a, b) => b.bling_total - a.bling_total || Number(a.pedido_bling) - Number(b.pedido_bling))[0]
    partes.find((x) => x.id === maior.id).c += resto
  }
  const soma = partes.reduce((s, x) => s + x.c, 0)
  return {
    valor_total: total / 100,
    partes: partes.map((x) => {
      const p = pedidos.find((y) => y.id === x.id)
      return { pedido_id: p.id, pedido_bling: p.pedido_bling, base: p.bling_total, valor: x.c / 100 }
    }),
    soma: soma / 100,
    confere: soma === total,
  }
}
function rotasDoDialogo(extra = {}) {
  return {
    'GET /api/conciliacao/lojas': () => ({ lojas: [{ conta: 'Loja A', integration_id: 'int-a', platform: 'ml', inicio: '2026-10-24' }] }),
    'GET /api/conciliacao/despesas-sem-pedido': () => ({ linhas: DESPESAS, total: DESPESAS.length }),
    'GET /api/conciliacao/rateios/pedidos-elegiveis': () => ({ pedidos: PEDIDOS, total: PEDIDOS.length }),
    'POST /api/conciliacao/rateios/previa': (_u, o) => previaFalsa(o.body),
    'POST /api/conciliacao/rateios': (_u, o) => ({ id: 'r-novo', valor_total: 100, criterio: o.body.criterio, partes: [], origens: [] }),
    ...extra,
  }
}

// ================================================================ os rótulos (lib)
function testarLib() {
  assert.equal(LIB.CLASSIFICACAO_RATEADO, 'rateado')
  assert.equal(LIB.rotuloClassificacao({ classificacao: 'rateado', classificacao_label: 'rateado' }), 'Rateada entre pedidos', 'o rótulo à parte (rateado não é botão)')
  assert.equal(LIB.rotuloClassificacao({ classificacao: 'publicidade', classificacao_label: 'Publicidade' }), 'Publicidade')
  assert.deepEqual(LIB.CRITERIOS_RATEIO.map((c) => c.key), ['proporcional', 'iguais', 'digitado'], 'os 3 critérios do dono, o proporcional primeiro')
  const linha = (extra = {}) => ({ tipo: 'publicidade', pedido_bling: null, classificacao: 'publicidade', status: 'classificado', debito: 120.5, credito: null, ...extra })
  assert.equal(LIB.podeRatear(linha()), true, 'Ads da Amazon sem pedido')
  assert.equal(LIB.podeRatear(linha({ tipo: 'ajuste_amazon', classificacao: null, status: 'pendente' })), true, 'ajuste sem dono')
  assert.equal(LIB.podeRatear(linha({ classificacao: 'outro' })), true)
  for (const [extra, porque] of [
    [{ pedido_bling: '300001' }, 'com pedido'],
    [{ debito: null, credito: 10 }, 'crédito'],
    [{ debito: 10, credito: 10 }, 'débito = crédito'],
    [{ tipo: 'saque' }, 'saque'],
    [{ tipo: 'reserva_disputa', classificacao: 'reserva' }, 'reserva'],
    [{ tipo: 'fatura_cobrada', classificacao: 'fatura_ml' }, 'fatura do ML cobrada do saldo'],
    [{ tipo: 'cobranca_divida' }, 'segurado pra dívida'],
    [{ tipo: 'imposto' }, 'imposto'],
    [{ classificacao: 'venda_desfeita' }, 'venda desfeita'],
    [{ classificacao: 'anterior_ao_inicio', status: 'anterior' }, 'anterior ao início'],
    [{ classificacao: 'rateado' }, 'já rateada'],
  ]) assert.equal(LIB.podeRatear(linha(extra)), false, `não rateia: ${porque}`)

  // As recusas em frase: as nossas para a trava, a do servidor para o resto.
  const e409 = LIB.erroDoRateio(erroHttp(409, { code: 'rodada_em_andamento', mensagem: 'rodada em andamento, tente em instantes' }))
  assert.equal(e409.code, 'rodada_em_andamento')
  assert.match(e409.texto, /recalculando esta conta agora/)
  const rateada = LIB.erroDoRateio(erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.' }))
  assert.equal(rateada.texto, 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.')
  assert.match(LIB.erroDoRateio(erroHttp(409, { code: 'linha_rateada' })).texto, /já está rateada/)
  const lista = LIB.erroDoRateio(erroHttp(422, { code: 'pedido_nao_pode_receber', mensagem: 'pedidos que não podem receber parte', pedidos: ['300009', { pedido_bling: '300010', motivo: 'cancelado' }] }))
  assert.deepEqual(lista.detalhes, ['300009', '300010: cancelado'], 'a lista do porquê vem junto')
  // o servidor manda pedidos (nºs) E detalhes (nº + motivo): vale o detalhe, sem repetir o nº
  // 17/12 (M-1083): o detalhe com o nº na plataforma mostra ele (o texto do servidor já sem "Bling")
  const comMotivo = LIB.erroDoRateio(erroHttp(422, { code: 'pedido_nao_pode_receber', mensagem: 'não recebe parte', pedidos: ['301014'], pedidos_plataforma: ['2612162AWPSD54'], detalhes: [{ pedido_bling: '301014', numeroloja: '2612162AWPSD54', situacao: 'bateu', motivo: 'devolvido (mudou desde a última rodada)' }] }))
  assert.deepEqual(comMotivo.detalhes, ['2612162AWPSD54: devolvido (mudou desde a última rodada)'], 'o motivo de cada pedido aparece, pelo nº na plataforma')
  // sem o nº na plataforma (balcão): o nº de hoje, como antes
  const semNumero = LIB.erroDoRateio(erroHttp(422, { code: 'pedido_nao_pode_receber', mensagem: 'não recebe parte', pedidos: ['301014'], detalhes: [{ pedido_bling: '301014', numeroloja: null, motivo: 'devolvido' }] }))
  assert.deepEqual(semNumero.detalhes, ['301014: devolvido'])
  // "pedidos_plataforma"/"faltando_plataforma" no lugar de "pedidos"/"faltando"; sem elas, como hoje
  assert.deepEqual(LIB.erroDoRateio(erroHttp(422, { code: 'base_zero', mensagem: 'sem total', pedidos: ['300001'], pedidos_plataforma: ['2000015873341921'] })).detalhes, ['2000015873341921'])
  assert.deepEqual(LIB.erroDoRateio(erroHttp(422, { code: 'partes_nao_batem', mensagem: 'cada pedido', faltando: ['300002'], faltando_plataforma: ['2612162AWPSD54'], sobrando: [] })).detalhes, ['2612162AWPSD54'])
  assert.deepEqual(LIB.erroDoRateio(erroHttp(422, { code: 'base_zero', mensagem: 'sem total', pedidos: ['300001'] })).detalhes, ['300001'])
  const linhas = LIB.erroDoRateio(erroHttp(422, { code: 'linha_nao_rateavel', mensagem: 'linha que não pode', linhas: [{ id: 'm9', descricao: 'Saque', motivo: 'saque não é despesa' }] }))
  assert.deepEqual(linhas.detalhes, ['Saque: saque não é despesa'])
  // a recusa diz a linha como está na tela (data, tipo, valor), nunca o id (UUID) cru
  const nomes = { m2: '11/11 Fatura: publicidade R$ 40,00' }
  const pelaTela = (id) => nomes[id] || null
  const rateadaComId = LIB.erroDoRateio(erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.', linhas: ['m2', '7c1e2f3a-9b8d-4c6e-a1f0-2b3c4d5e6f70'], rateios: ['r9'] }), undefined, pelaTela)
  assert.deepEqual(rateadaComId.detalhes, ['11/11 Fatura: publicidade R$ 40,00', 'uma linha que não está nesta lista'], 'o id vira a linha da tela; o desconhecido não aparece cru')
  assert.equal(rateadaComId.texto, 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.')
  const recusadaComId = LIB.erroDoRateio(erroHttp(422, { code: 'linha_nao_rateavel', linhas: [{ id: 'm2', motivo: 'é de outra conta' }, { id: 'x9', descricao: 'Saque', motivo: 'saque não é despesa' }] }), undefined, pelaTela)
  assert.deepEqual(recusadaComId.detalhes, ['11/11 Fatura: publicidade R$ 40,00: é de outra conta', 'Saque: saque não é despesa'])
  assert.deepEqual(LIB.erroDoRateio(erroHttp(422, { code: 'pedido_nao_pode_receber', pedidos: ['m2'] }), undefined, pelaTela).detalhes, ['m2'], 'só as linhas passam pela tela')
  assert.match(LIB.erroDoRateio(erroHttp(403, { code: 'forbidden' })).texto, /permissão/)
  assert.equal(LIB.respostaIncerta(semRede()), true)
  assert.equal(LIB.respostaIncerta(erroHttp(502, null)), true)
  assert.equal(LIB.respostaIncerta(erroHttp(409, {})), false)
  // Desfazer pede motivo de pelo menos 3 letras
  assert.match(LIB.problemaDoMotivo('  '), /Escreva o motivo/)
  assert.match(LIB.problemaDoMotivo('ab'), /pelo menos 3/)
  assert.equal(LIB.problemaDoMotivo('errei'), null)
  assert.match(LIB.textoDesfeito({ ok: true, dias_reabertos: ['2026-11-12'] }), /dia 12\/11 foi reaberto/)
  assert.match(LIB.textoDesfeito({ ok: true, dias_reabertos: [] }), /voltaram como estavam/)
  assert.equal(LIB.urlDesfazerRateio('r/1'), '/api/conciliacao/rateios/r%2F1/desfazer')
  assert.equal(LIB.temPedidoCancelado({ avisos: { tem_pedido_cancelado: true } }), true)
  assert.deepEqual(LIB.listaDeRateios({ rateios: [{ id: 'a' }, null] }).map((r) => r.id), ['a'])
  assert.deepEqual(LIB.listaDeRateios([{ id: 'b' }]).map((r) => r.id), ['b'])
  console.log('PASS lib: rótulo à parte, 3 critérios, linhas que se rateiam, recusas em frase, motivo do desfazer')
}

// ================================================================ os ajudantes do diálogo
// 17/12 (M-1081): Margem sem a coluna "Número", Raio-X do saldo sem o "· mkt", frases da
// lib sem "no Bling" (leitura dos arquivos).
function testarArquivosM1081() {
  const ler = (rel) => fs.readFileSync(path.join(__dirname, rel), 'utf8')
  const margem = ler('../components/MargemPainel.vue')
  assert.ok(!margem.includes('o mesmo da tela Pedidos'), 'MargemPainel sem a coluna Número')
  assert.match(margem, /\{\{ r\.pedido_marketplace \|\| r\.pedido_bling \|\| '—' \}\}/, 'Pedido Marketplace com o nº do pedido no balcão')
  assert.match(margem, /colspan="2">Identificação</)
  assert.equal((margem.match(/canSeeFreteResultado \? 22 : 21/g) || []).length, 2, 'linhas vazias com uma coluna a menos')
  assert.match(margem, /:numero="raioXNumero"/)
  const modal = ler('../components/MargemSaldoRaioXModal.vue')
  assert.ok(!modal.includes('· mkt'), 'Raio-X do saldo sem o "· mkt"')
  assert.match(modal, /Raio-X do saldo — pedido <PlataformaSimbolo v-if="temMarketplace"[^>]*\/> \{\{ numeroDoTitulo \}\}/)
  const lib = ler('../lib/conciliacao.ts')
  assert.ok(!lib.includes('pelo total do pedido no Bling') && !lib.includes('não tem valor no Bling'), 'lib sem "no Bling" nas frases do proporcional e do base_zero')
  assert.equal(LIB.ERROS_RATEIO.base_zero, 'Algum pedido não tem valor total: tire o pedido ou use partes iguais.')
  assert.match(LIB.CRITERIOS_RATEIO.find((c) => c.key === 'proporcional').dica, /\(pelo total do pedido\)$/)
  console.log('PASS arquivos (M-1081): Margem sem "Número", Raio-X do saldo sem "· mkt", lib sem "no Bling"')
}

function testarAjudantes() {
  assert.equal(RT.totalDasLinhas([{ valor: 0.1 }, { valor: 0.2 }]), 0.3, 'em centavos (0,1 + 0,2 = 0,30)')
  assert.deepEqual(RT.periodoDoMes('2026-11', '2026-10-24', '2026-11-18'), { de: '2026-11-01', ate: '2026-11-18' }, 'até ontem')
  assert.deepEqual(RT.periodoDoMes('2026-10', '2026-10-24', '2026-11-18'), { de: '2026-10-24', ate: '2026-10-31' }, 'do início da loja')
  assert.deepEqual(RT.periodoDaSemana('2026-11-12', '2026-10-24'), { de: '2026-11-06', ate: '2026-11-12' })
  assert.deepEqual(RT.periodoDaSemana('2026-10-26', '2026-10-24'), { de: '2026-10-24', ate: '2026-10-26' })
  // o digitado: soma exata no centavo
  const ped = PEDIDOS.slice(0, 2)
  let d = RT.partesDigitadas(ped, { p1: '60,00', p2: '40' }, 100)
  assert.equal(d.problema, null)
  assert.deepEqual(d.partes, [{ pedido_id: 'p1', valor: 60 }, { pedido_id: 'p2', valor: 40 }])
  d = RT.partesDigitadas(ped, { p1: '59,99', p2: '40' }, 100)
  assert.match(d.problema.replace(/ /g, ' '), /Faltam R\$ 0,01/)
  d = RT.partesDigitadas(ped, { p1: '60,01', p2: '40' }, 100)
  assert.match(d.problema.replace(/ /g, ' '), /passou R\$ 0,01/)
  assert.match(RT.partesDigitadas(ped, { p1: '100' }, 100).problema, /Digite a parte do pedido 2612162AWPSD54/)
  assert.match(RT.partesDigitadas(ped, { p1: '-1', p2: '101' }, 100).problema, /maior que zero/)
  // a prévia só confere com uma parte por pedido marcado e a soma no centavo
  const pv = previaFalsa({ movimento_ids: ['m1', 'm2'], pedido_ids: ['p1', 'p2', 'p3'], criterio: 'iguais' })
  assert.deepEqual(pv.partes.map((p) => p.valor), [33.34, 33.33, 33.33], '100,00 em 3: o centavo no de maior base')
  assert.equal(RT.previaConfere(pv, 100, PEDIDOS), true)
  assert.equal(RT.previaConfere({ ...pv, soma: 99.99 }, 100, PEDIDOS), false)
  assert.equal(RT.previaConfere(pv, 100, PEDIDOS.slice(0, 2)), false, 'pedido a mais na prévia')
  assert.equal(RT.previaConfere({ ...pv, confere: false }, 100, PEDIDOS), false)
  assert.match(RT.problemaDoRateio({ linhas: [{ valor: 10 }], pedidosNoPeriodo: 0, pedidos: [], criterio: 'iguais' }), /Nenhum pedido no período — a despesa continua nas Cobranças/)
  assert.match(RT.problemaDoRateio({ linhas: [{ valor: 10 }], pedidosNoPeriodo: 2, pedidos: [{ ...PEDIDOS[0], bling_total: 0 }], criterio: 'proporcional' }), /tire o pedido ou use partes iguais/)
  assert.equal(RT.problemaDoRateio({ linhas: [{ valor: 10 }], pedidosNoPeriodo: 2, pedidos: [{ ...PEDIDOS[0], bling_total: 0 }], criterio: 'iguais' }), null)
  assert.match(RT.problemaDoRateio({ linhas: [{ valor: -5 }], pedidosNoPeriodo: 2, pedidos: PEDIDOS, criterio: 'iguais' }), /não somam despesa/)
  const corpo = RT.corpoDoRateio({ loja: 'int-a', linhas: [{ id: 'm1' }], pedidos: PEDIDOS.slice(0, 1), criterio: 'iguais', partes: [{ pedido_id: 'p1', valor: 1 }] })
  assert.deepEqual(corpo, { loja: 'int-a', movimento_ids: ['m1'], pedido_ids: ['p1'], criterio: 'iguais' }, 'partes só no digitado')
  assert.match(RT.perguntaDoRateio({ total: 100, linhas: 2, pedidos: 3, conta: 'Loja A', criterio: 'proporcional' }).replace(/ /g, ' '), /^Ratear R\$ 100,00 \(2 linhas\) entre 3 pedidos da conta Loja A — proporcional ao valor do pedido\?/)
  // a linha como aparece na tela, os ids de uma recusa e a escolha que fica ao reler
  assert.equal(RT.nomeDaLinha(DESPESAS[1]).replace(/ /g, ' '), '11/11 Fatura: publicidade R$ 40,00')
  assert.deepEqual(RT.idsDaRecusa(erroHttp(409, { linhas: ['a', { id: 'b', motivo: 'x' }, null, {}] })), ['a', 'b'])
  assert.deepEqual(RT.idsDaRecusa(erroHttp(409, { code: 'linha_rateada' })), [])
  assert.deepEqual(RT.manterEscolha([{ id: 'a' }, { id: 'b' }, { id: 'c' }], [{ id: 'a' }, { id: 'b' }], new Set(['b']), () => true), ['b', 'c'], 'a escolha fica; só quem é novo recebe o padrão')
  assert.deepEqual(RT.manterEscolha([{ id: 'a' }], [], new Set(), () => false), [])
  console.log('PASS ajudantes: período, digitado no centavo, prévia que confere, corpo, pergunta, escolha que fica')
}

// ================================================================ o diálogo
async function montarDialogo({ props = {}, rotas = {}, confirma = true } = {}) {
  const p = Vue.reactive({ loja: 'Loja A', integrationId: null, linhas: null, de: '2026-11-01', ate: '2026-11-18', inicio: '2026-10-24', criterio: 'proporcional', descricao: null, pedidosDeAntes: null, canEdit: true, ...props })
  const aberto = Vue.ref(true)
  const falsa = apiFalsa(rotasDoDialogo(rotas))
  const toasts = toastsFalsos()
  const emitidos = []
  const perguntas = []
  const estado = await setupDe(dialogoSfc, {
    ...RC, ...LIB, ...RT,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick,
    withDefaults: (x) => x,
    defineProps: () => p,
    defineModel: () => aberto,
    defineEmits: () => (...a) => emitidos.push(a),
    useApi: () => ({ api: falsa.api }),
    useToasts: () => toasts,
    confirm: (q) => { perguntas.push(q); return confirma },
    setTimeout: (fn) => { fn(); return 0 },
    clearTimeout: () => {},
  })
  await assentar()
  const posts = (url) => falsa.chamadas.filter((c) => c.metodo === 'POST' && (!url || c.url === url))
  return {
    p, aberto, estado, chamadas: falsa.chamadas, posts, toasts: toasts.lista, emitidos, perguntas,
    html: () => html(dialogoSfc, { ...LIB, ...RT, ...p, ...estado, moeda: RC.moeda }),
  }
}

async function testarDialogo() {
  // Aberto pelo Resumo (sem o id da loja): acha a loja, lê despesas e pedidos do período.
  {
    const m = await montarDialogo()
    assert.deepEqual(m.chamadas.slice(0, 3).map((c) => `${c.metodo} ${c.url}`), [
      'GET /api/conciliacao/lojas',
      'GET /api/conciliacao/despesas-sem-pedido',
      'GET /api/conciliacao/rateios/pedidos-elegiveis',
    ])
    assert.deepEqual(m.chamadas[1].query, { loja: 'int-a', de: '2026-11-01', ate: '2026-11-18' }, 'a loja pelo id e o período')
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1', 'm2'], 'o ajuste com crédito igual no dia começa desmarcado')
    assert.equal(m.estado.total.value, 100)
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p2', 'p3'], 'todos os pedidos do filtro começam marcados')
    // a prévia: proporcional, sem partes, a lista final de linhas e pedidos
    const pv = m.posts('/api/conciliacao/rateios/previa')
    assert.equal(pv.length, 1, 'uma prévia ao abrir')
    assert.deepEqual(pv[0].body, { loja: 'int-a', movimento_ids: ['m1', 'm2'], pedido_ids: ['p1', 'p2', 'p3'], criterio: 'proporcional' })
    assert.equal(m.estado.confere.value, true)
    assert.equal(m.estado.bloqueio.value, null)
    const h = await m.html()
    const t = texto(h)
    assert.match(h, /data-dialogo-rateio/)
    assert.match(h, /role="dialog" aria-modal="true" aria-label="Ratear despesa entre pedidos"/)
    assert.deepEqual([...h.matchAll(/data-criterio="([^"]+)"/g)].map((x) => x[1]), ['proporcional', 'iguais', 'digitado'], 'os 3 critérios')
    assert.match(h, /<input[^>]*value="proporcional"[^>]*checked|<input[^>]*checked[^>]*value="proporcional"/, 'o proporcional vem marcado')
    assert.match(h, /data-aviso-credito-igual/, 'avisa o ajuste que se anula')
    assert.match(t, /Total rateado = R\$ 100,00 ✔/, 'a soma bate no centavo')
    assert.match(h, /data-rateio-total[^>]*data-confere="sim"/)
    assert.equal((h.match(/data-pedido-elegivel/g) || []).length, 3)
    assert.match(t, /50,00 .* 25,00 .* 25,00|50,00[\s\S]*25,00[\s\S]*25,00/, 'as partes do proporcional na tabela')
    assert.ok(!desligado(botao(h, 'data-botao-ratear')), 'com a prévia batendo, o Ratear liga')
    assert.doesNotMatch(h, /data-campo-parte/, 'sem o digitado, sem campos')
  }

  // A prévia que não fecha no centavo: sem ✔ e o Ratear desligado com o porquê.
  {
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios/previa': (_u, o) => ({ ...previaFalsa(o.body), soma: 99.99 }) } })
    assert.equal(m.estado.confere.value, false)
    const h = await m.html()
    assert.doesNotMatch(texto(h), /✔/)
    assert.match(h, /data-confere="nao"/)
    assert.ok(desligado(botao(h, 'data-botao-ratear')))
    assert.match(m.estado.bloqueio.value, /não fecha no centavo/)
  }

  // Os 3 critérios: iguais manda de novo; digitado abre os campos (começam com a prévia) e
  // confere a soma ANTES de pedir a prévia.
  {
    const m = await montarDialogo()
    m.estado.criterio.value = 'iguais'
    await assentar()
    const pv = m.posts('/api/conciliacao/rateios/previa')
    assert.equal(pv.at(-1).body.criterio, 'iguais')
    assert.deepEqual(m.estado.previa.value.partes.map((x) => x.valor), [33.34, 33.33, 33.33])
    assert.equal(m.estado.confere.value, true)

    m.estado.criterio.value = 'digitado'
    await assentar()
    assert.deepEqual({ ...m.estado.digitados.value }, { p1: '33,34', p2: '33,33', p3: '33,33' }, 'os campos começam com a prévia')
    let ultimo = m.posts('/api/conciliacao/rateios/previa').at(-1)
    assert.deepEqual(ultimo.body.partes, [{ pedido_id: 'p1', valor: 33.34 }, { pedido_id: 'p2', valor: 33.33 }, { pedido_id: 'p3', valor: 33.33 }], 'o digitado manda as partes')
    let h = await m.html()
    assert.equal((h.match(/data-campo-parte/g) || []).length, 3, 'um campo por pedido marcado')
    assert.ok(!desligado(botao(h, 'data-botao-ratear')))

    const antes = m.posts('/api/conciliacao/rateios/previa').length
    m.estado.digitados.value = { ...m.estado.digitados.value, p1: '33,33' }
    await assentar()
    assert.equal(m.posts('/api/conciliacao/rateios/previa').length, antes, 'soma errada: nem pede a prévia')
    assert.match(m.estado.bloqueio.value.replace(/ /g, ' '), /Faltam R\$ 0,01/)
    h = await m.html()
    assert.ok(desligado(botao(h, 'data-botao-ratear')))
    m.estado.digitados.value = { ...m.estado.digitados.value, p1: '33,34' }
    await assentar()
    ultimo = m.posts('/api/conciliacao/rateios/previa').at(-1)
    assert.equal(m.estado.confere.value, true)
    // desmarcar um pedido tira o campo dele e a conta muda
    m.estado.pedidosMarcados.value = ['p1', 'p2']
    await assentar()
    assert.match(m.estado.bloqueio.value.replace(/ /g, ' '), /Faltam R\$ 33,33/)
  }

  // Proporcional com pedido sem valor no Bling: avisa antes, nem pede a prévia.
  {
    const semBase = [{ ...PEDIDOS[0], bling_total: 0 }, PEDIDOS[1]]
    const m = await montarDialogo({ rotas: { 'GET /api/conciliacao/rateios/pedidos-elegiveis': () => ({ pedidos: semBase, total: 2 }) } })
    assert.equal(m.posts('/api/conciliacao/rateios/previa').length, 0)
    assert.match(m.estado.bloqueio.value, /O pedido 2000015873341921 não tem valor total: tire o pedido ou use partes iguais/)
  }

  // A lista cortada no teto do servidor: avisa para encurtar o período.
  {
    const m = await montarDialogo({ rotas: { 'GET /api/conciliacao/rateios/pedidos-elegiveis': () => ({ pedidos: PEDIDOS, total: 3, cortado: true }) } })
    assert.match(texto(await m.html()), /a lista parou em 3 pedidos: encurte o período/)
  }

  // Pedido em devolução no Bling: aparece marcado (pode receber), com a etiqueta.
  {
    assert.equal(RT.emDevolucaoNoBling({ situacao_bling: 'Aguardando Devolução' }), true)
    assert.equal(RT.emDevolucaoNoBling({ situacao_bling: 'Entregue' }), false)
    assert.equal(RT.emDevolucaoNoBling({}), false)
    const comDev = PEDIDOS.map((p) => (p.pedido_bling === '300002' ? { ...p, situacao_bling: 'Aguardando Devolução' } : { ...p, situacao_bling: 'Entregue' }))
    const m = await montarDialogo({ rotas: { 'GET /api/conciliacao/rateios/pedidos-elegiveis': () => ({ pedidos: comDev, total: comDev.length }) } })
    const h = await m.html()
    assert.equal((h.match(/data-devolucao-bling/g) || []).length, 1, 'só o pedido em devolução ganha a etiqueta')
    assert.match(texto(h), /2612162AWPSD54[^]*devolução/)
    assert.doesNotMatch(texto(h), /Bling/, '17/12 (M-1081): sem "Bling" na janela')
    assert.match(h, /title="pedido em devolução: se a devolução se confirmar/)
    assert.match(texto(h), /Total do pedido/)
    assert.match(texto(h), /300003/, 'sem nº na plataforma: o nº que o pedido já tem')
    assert.equal(RT.numeroDoPedido({ pedido_bling: '300003', numeroloja: null }), '300003')
    assert.equal(RT.numeroDoPedido({ pedido_bling: '300002', numeroloja: '2612162AWPSD54' }), '2612162AWPSD54')
    assert.ok(m.estado.pedidosMarcados.value.includes('p2'), 'continua marcado: quem decide é a pessoa')
  }
  // Sem pedido no período: a despesa continua nas Cobranças (decisão 10).
  {
    const m = await montarDialogo({ rotas: { 'GET /api/conciliacao/rateios/pedidos-elegiveis': () => ({ pedidos: [], total: 0 }) } })
    const h = await m.html()
    assert.match(texto(h), /Nenhum pedido no período — a despesa continua nas Cobranças\./)
    assert.match(h, /data-sem-pedidos/)
    assert.ok(desligado(botao(h, 'data-botao-ratear')))
    assert.equal(m.posts().length, 0)
  }

  // A pergunta antes de gravar; o "não" não grava; o botão não manda duas vezes.
  {
    const nao = await montarDialogo({ confirma: false })
    await nao.estado.ratear()
    assert.equal(nao.perguntas.length, 1, 'perguntou')
    assert.match(nao.perguntas[0].replace(/ /g, ' '), /Ratear R\$ 100,00 \(2 linhas\) entre 3 pedidos da conta Loja A/)
    assert.equal(nao.posts('/api/conciliacao/rateios').length, 0, 'disse não: nada gravado')
    assert.equal(nao.aberto.value, true)

    let soltar
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios': (_u, o) => new Promise((r) => { soltar = () => r({ id: 'r-novo', valor_total: 100, criterio: o.body.criterio }) }) } })
    m.estado.descricao.value = '  Ads ML 01 a 18/11 '
    const a = m.estado.ratear()
    const b = m.estado.ratear() // o clique duplo
    await esperar()
    assert.equal(m.posts('/api/conciliacao/rateios').length, 1, 'clique duplo: um POST só')
    assert.equal(m.perguntas.length, 1)
    let h = await m.html()
    assert.ok(desligado(botao(h, 'data-botao-ratear')), 'enviando: desligado')
    soltar()
    await Promise.all([a, b])
    const post = m.posts('/api/conciliacao/rateios')[0]
    assert.deepEqual(post.body, {
      loja: 'int-a', movimento_ids: ['m1', 'm2'], pedido_ids: ['p1', 'p2', 'p3'], criterio: 'proporcional',
      descricao: 'Ads ML 01 a 18/11', periodo_de: '2026-11-01', periodo_ate: '2026-11-18', filtro: { de: '2026-11-01', ate: '2026-11-18', situacao: null },
    }, 'a lista FINAL de linhas e pedidos (a foto), o período e o filtro só como registro')
    assert.equal(m.aberto.value, false, 'gravou: fecha')
    assert.equal(m.emitidos.at(-1)[0], 'rateado')
    assert.equal(m.toasts[0][0], 'ok')
    h = await m.html()
    assert.doesNotMatch(h, /data-dialogo-rateio/)
  }

  // As recusas legíveis: a trava da loja (409 rodada_em_andamento) e a linha já rateada.
  {
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios': () => erroHttp(409, { code: 'rodada_em_andamento', mensagem: 'rodada em andamento, tente em instantes' }) } })
    await m.estado.ratear()
    const h = await m.html()
    assert.match(h, /data-erro-rateio[^>]*data-code="rodada_em_andamento"|data-code="rodada_em_andamento"[^>]*data-erro-rateio/)
    assert.match(texto(h), /O robô está recalculando esta conta agora\. Espere um minuto e tente de novo\./)
    assert.equal(m.aberto.value, true, 'continua aberto para tentar de novo')
    assert.ok(!desligado(botao(h, 'data-botao-ratear')), 'pode tentar de novo')
    assert.equal(m.emitidos.length, 0)
  }
  {
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios': () => erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.' }) } })
    const lidas = m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length
    await m.estado.ratear()
    await assentar()
    const h = await m.html()
    assert.match(texto(h), /Esta linha está rateada entre pedidos: desfaça o rateio primeiro\./)
    assert.match(h, /data-code="linha_rateada"/)
    assert.deepEqual(m.emitidos.at(-1), ['recarregar'], 'a tela de trás relê')
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length, lidas + 1, 'a lista de despesas relê')
  }
  {
    // 17/12 (M-1070/M-1083): o motivo do servidor sem "Bling"; o p3 não tem nº na plataforma
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios': () => erroHttp(422, { code: 'pedido_nao_pode_receber', mensagem: 'pedido que não pode receber parte', pedidos: ['300003'], pedidos_plataforma: ['300003'], detalhes: [{ pedido_bling: '300003', numeroloja: null, situacao: 'cancelado', motivo: 'cancelado (mudou desde a última rodada)' }] }) } })
    const lidas = m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios/pedidos-elegiveis').length
    await m.estado.ratear()
    const t = texto(await m.html())
    assert.match(t, /pedido que não pode receber parte/)
    assert.match(t, /300003: cancelado \(mudou desde a última rodada\)/, 'o motivo do pedido aparece')
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios/pedidos-elegiveis').length, lidas + 1, 'a lista de pedidos relê')
  }

  // A resposta não chegou: pode ter gravado. Trava até fechar; fechar faz a tela de trás reler.
  {
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios': () => semRede() } })
    await m.estado.ratear()
    assert.equal(m.estado.travado.value, 'incerto')
    let h = await m.html()
    assert.match(texto(h), /Não sei se o rateio foi gravado/)
    assert.ok(desligado(botao(h, 'data-botao-ratear')))
    await m.estado.ratear()
    assert.equal(m.posts('/api/conciliacao/rateios').length, 1, 'travado: não manda de novo')
    m.estado.fechar()
    assert.deepEqual(m.emitidos.at(-1), ['recarregar'])
    assert.equal(m.aberto.value, false)
  }

  // Só com Conciliação › editar.
  {
    const m = await montarDialogo({ props: { canEdit: false } })
    await m.estado.ratear()
    assert.equal(m.posts('/api/conciliacao/rateios').length, 0)
    assert.match(m.estado.bloqueio.value, /permissão de edição/)
    assert.ok(desligado(botao(await m.html(), 'data-botao-ratear')))
  }

  // Linhas prontas (Extrato / Refazer): sem procurar a loja nem as despesas; os pedidos do
  // rateio desfeito vêm marcados (os que não podem mais nem aparecem na lista).
  {
    const linha = { id: 'm1', tipo: 'publicidade', tipo_label: 'Publicidade (Ads)', data: '2026-11-12T13:00:00Z', descricao: 'Amazon Ads', valor: 100, dia_fechado: true }
    const m = await montarDialogo({ props: { integrationId: 'int-a', linhas: [linha], pedidosDeAntes: ['300001', '300003', '300009'], criterio: 'iguais' } })
    assert.deepEqual(m.chamadas.filter((c) => c.metodo === 'GET').map((c) => c.url), ['/api/conciliacao/rateios/pedidos-elegiveis'])
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p3'])
    assert.deepEqual(m.posts('/api/conciliacao/rateios/previa')[0].body, { loja: 'int-a', movimento_ids: ['m1'], pedido_ids: ['p1', 'p3'], criterio: 'iguais' })
    const h = await m.html()
    assert.match(h, /data-linha-despesa[^>]*data-id="m1"/)
    assert.doesNotMatch(h, /<input[^>]*type="checkbox"[^>]*aria-label="ratear a linha/, 'linha pronta: sem caixa')
    assert.match(texto(h), /dia fechado/)
    // Refazer: o diálogo diz que o rateio de antes já foi desfeito (fechar deixa sem rateio)
    assert.match(h, /data-aviso-refazer/)
    assert.match(texto(h), /O rateio anterior já foi desfeito\. Se fechar sem ratear, a despesa fica sem rateio/)
    // mudar a Situação não perde os pedidos do rateio desfeito
    m.estado.situacao.value = 'aguardando'
    m.estado.mudouSituacao()
    await assentar()
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p3'], 'a Situação mantém os pedidos de antes')
  }
  {
    const m = await montarDialogo()
    assert.doesNotMatch(await m.html(), /data-aviso-refazer/, 'fora do Refazer, sem o aviso')
  }
  // Refazer em que nenhum pedido do rateio vale mais (todas as partes desfeitas): lista
  // vazia NÃO é "não é Refazer" — nada vem marcado (antes marcava todos do período, até o
  // pedido do aviso) e o aviso do rateio desfeito continua.
  {
    const linha = { id: 'm1', tipo: 'publicidade', tipo_label: 'Publicidade (Ads)', data: '2026-11-12T13:00:00Z', descricao: 'Amazon Ads', valor: 100, dia_fechado: true }
    const m = await montarDialogo({ props: { integrationId: 'int-a', linhas: [linha], pedidosDeAntes: [] } })
    assert.deepEqual(m.estado.pedidosMarcados.value, [], 'Refazer sem pedido que valha: nada marcado')
    assert.equal(m.estado.bloqueio.value, 'Marque pelo menos um pedido.')
    assert.equal(m.posts('/api/conciliacao/rateios/previa').length, 0)
    const h = await m.html()
    assert.match(h, /data-aviso-refazer/, 'o aviso do rateio desfeito continua')
    assert.equal((h.match(/data-pedido-elegivel/g) || []).length, 3, 'os pedidos do período aparecem para marcar à mão')
  }

  // A Situação filtra só os pedidos: não relê as despesas e a escolha delas fica (a linha
  // desmarcada não volta marcada; a pergunta e o POST levam só o que a pessoa deixou).
  {
    assert.match(dialogoSfc.descriptor.template.content, /data-campo-situacao @change="mudouSituacao"/, 'o select chama mudouSituacao')
    const m = await montarDialogo()
    m.estado.linhasMarcadas.value = ['m1']
    m.estado.pedidosMarcados.value = ['p1', 'p3']
    await assentar()
    assert.equal(m.estado.total.value, 60)
    const lidas = m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length
    m.estado.situacao.value = 'bateu'
    m.estado.mudouSituacao()
    await assentar()
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length, lidas, 'a Situação não relê as despesas')
    assert.deepEqual(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios/pedidos-elegiveis').at(-1).query, { loja: 'int-a', de: '2026-11-01', ate: '2026-11-18', situacao: 'bateu' })
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1'], 'a linha desmarcada continua desmarcada')
    assert.equal(m.estado.total.value, 60)
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p3'], 'o pedido desmarcado continua desmarcado')
    assert.equal(m.estado.confere.value, true)
    await m.estado.ratear()
    assert.match(m.perguntas[0].replace(/ /g, ' '), /Ratear R\$ 60,00 \(1 linha\) entre 2 pedidos/)
    const post = m.posts('/api/conciliacao/rateios')[0]
    assert.deepEqual([post.body.movimento_ids, post.body.pedido_ids, post.body.filtro.situacao], [['m1'], ['p1', 'p3'], 'bateu'])
  }
  // De/Até relê as despesas, mas a escolha fica: o ajuste com crédito igual marcado de
  // propósito continua marcado.
  {
    const m = await montarDialogo()
    m.estado.linhasMarcadas.value = ['m1', 'm2', 'm3']
    await assentar()
    const lidas = m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length
    m.estado.de.value = '2026-11-05'
    m.estado.mudouPeriodo()
    await assentar()
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length, lidas + 1)
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1', 'm2', 'm3'], 'o m3 marcado de propósito continua')
    assert.equal(m.estado.total.value, 115)
  }

  // O que SAI da lista e VOLTA fica como a pessoa deixou (não só o que continua nela):
  // antes, o pedido desmarcado voltava marcado depois de filtrar a Situação e voltar para
  // "todas", e a pergunta antes de gravar só dizia quantos pedidos.
  const filtrados = () => ({
    'GET /api/conciliacao/rateios/pedidos-elegiveis': (_u, o) => {
      const s = o.query.situacao
      const lista = PEDIDOS.filter((p) => (!s || p.situacao === s) && (!o.query.de || p.data_venda.slice(0, 10) >= o.query.de))
      return { pedidos: lista, total: lista.length }
    },
    'GET /api/conciliacao/despesas-sem-pedido': (_u, o) => {
      const lista = DESPESAS.filter((l) => !o.query.de || l.data.slice(0, 10) >= o.query.de)
      return { linhas: lista, total: lista.length }
    },
  })
  {
    const m = await montarDialogo({ rotas: filtrados() })
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p2', 'p3'])
    m.estado.pedidosMarcados.value = ['p2', 'p3'] // tira o 300001 de propósito
    await assentar()
    m.estado.situacao.value = 'aguardando'
    m.estado.mudouSituacao()
    await assentar()
    assert.deepEqual(m.estado.pedidos.value.map((p) => p.id), ['p2'], 'o filtro tirou o 300001 da lista')
    m.estado.situacao.value = ''
    m.estado.mudouSituacao()
    await assentar()
    assert.deepEqual(m.estado.pedidos.value.map((p) => p.id), ['p1', 'p2', 'p3'])
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p2', 'p3'], 'o 300001 desmarcado volta desmarcado')
    await m.estado.ratear()
    assert.match(m.perguntas[0], /entre 2 pedidos/)
    assert.deepEqual(m.posts('/api/conciliacao/rateios')[0].body.pedido_ids, ['p2', 'p3'], 'o POST não leva o pedido tirado')
  }
  // Refazer: o pedido do período que NÃO estava no rateio desfeito continua desmarcado
  // depois de filtrar a Situação e voltar (antes ele entrava marcado).
  {
    const linha = { id: 'm1', tipo: 'publicidade', tipo_label: 'Publicidade (Ads)', data: '2026-11-12T13:00:00Z', descricao: 'Amazon Ads', valor: 100, dia_fechado: true }
    const m = await montarDialogo({ props: { integrationId: 'int-a', linhas: [linha], pedidosDeAntes: ['300001', '300002'] }, rotas: filtrados() })
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p2'])
    m.estado.situacao.value = 'aguardando'
    m.estado.mudouSituacao()
    await assentar()
    m.estado.situacao.value = ''
    m.estado.mudouSituacao()
    await assentar()
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p2'], 'o 300003 (fora do rateio desfeito) não entra sozinho')
  }
  // De depois do Até (a lista some) e depois um período válido: a escolha se mantém.
  {
    const m = await montarDialogo()
    m.estado.pedidosMarcados.value = ['p2', 'p3']
    await assentar()
    m.estado.de.value = '2026-11-25'
    m.estado.mudouPeriodo()
    assert.deepEqual(m.estado.pedidos.value, [])
    m.estado.de.value = '2026-11-01'
    m.estado.mudouPeriodo()
    await assentar()
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p2', 'p3'], 'o 300001 desmarcado não volta marcado')
  }
  // As linhas: a desmarcada que sai do período e volta continua desmarcada; o ajuste com
  // crédito igual marcado de propósito continua marcado.
  {
    const m = await montarDialogo({ rotas: filtrados() })
    m.estado.linhasMarcadas.value = ['m1', 'm3']
    await assentar()
    m.estado.de.value = '2026-11-12'
    m.estado.mudouPeriodo()
    await assentar()
    assert.deepEqual(m.estado.despesas.value.map((l) => l.id), ['m3'], 'o período tirou m1 e m2')
    m.estado.de.value = '2026-11-01'
    m.estado.mudouPeriodo()
    await assentar()
    assert.deepEqual(m.estado.despesas.value.map((l) => l.id), ['m1', 'm2', 'm3'])
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1', 'm3'], 'm2 desmarcada volta desmarcada; m3 marcada volta marcada')
    assert.equal(m.estado.total.value, 75)
  }
  // Fechar e abrir de novo: começa do zero (a memória é só deste diálogo aberto).
  {
    const m = await montarDialogo({ rotas: filtrados() })
    m.estado.pedidosMarcados.value = ['p2', 'p3']
    m.estado.linhasMarcadas.value = ['m1']
    await assentar()
    m.estado.situacao.value = 'aguardando'
    m.estado.mudouSituacao()
    await assentar()
    m.estado.fechar()
    await assentar()
    m.aberto.value = true
    await assentar()
    assert.deepEqual(m.estado.pedidosMarcados.value, ['p1', 'p2', 'p3'], 'aberto de novo: o padrão')
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1', 'm2'])
  }

  // Campo de data vazio = período aberto: a chave nem vai na URL ("?ate" vazio dá 422).
  {
    const m = await montarDialogo()
    const ultima = (url) => m.chamadas.filter((c) => c.url === url).at(-1).query
    m.estado.ate.value = ''
    m.estado.mudouPeriodo()
    await assentar()
    assert.deepEqual(ultima('/api/conciliacao/despesas-sem-pedido'), { loja: 'int-a', de: '2026-11-01' }, 'sem a chave "ate"')
    assert.deepEqual(ultima('/api/conciliacao/rateios/pedidos-elegiveis'), { loja: 'int-a', de: '2026-11-01' })
    assert.equal(m.estado.erroLeitura.value, '')
    m.estado.de.value = ''
    m.estado.situacao.value = 'bateu'
    m.estado.mudouSituacao()
    await assentar()
    assert.deepEqual(ultima('/api/conciliacao/rateios/pedidos-elegiveis'), { loja: 'int-a', situacao: 'bateu' }, 'sem "de" nem "ate"')
    await m.estado.ratear()
    const post = m.posts('/api/conciliacao/rateios').at(-1)
    assert.deepEqual([post.body.periodo_de, post.body.periodo_ate], [null, null])
  }

  // De depois do Até com uma leitura em andamento: o "lendo" não fica preso e o aviso
  // aparece (antes o spinner ficava no lugar dele).
  {
    let segurar = false
    let soltar = null
    const m = await montarDialogo({ rotas: { 'GET /api/conciliacao/rateios/pedidos-elegiveis': () => (segurar ? new Promise((r) => { soltar = () => r({ pedidos: PEDIDOS, total: 3 }) }) : { pedidos: PEDIDOS, total: 3 }) } })
    segurar = true
    m.estado.de.value = '2026-11-05'
    m.estado.mudouPeriodo()
    await esperar()
    assert.equal(m.estado.lendo.value, true, 'leitura em andamento')
    m.estado.de.value = '2026-11-25'
    m.estado.mudouPeriodo()
    assert.equal(m.estado.lendo.value, false)
    soltar()
    await assentar()
    assert.equal(m.estado.lendo.value, false, 'a resposta antiga não prende o "lendo"')
    assert.equal(m.estado.bloqueio.value, 'O "De" está depois do "Até".')
    let h = await m.html()
    assert.match(h, /data-erro-leitura/)
    assert.match(texto(h), /O "De" está depois do "Até"\./)
    assert.doesNotMatch(texto(h), /lendo os pedidos/)
    segurar = false
    m.estado.de.value = '2026-11-05'
    m.estado.mudouPeriodo()
    await assentar()
    assert.equal(m.estado.erroLeitura.value, '')
    assert.equal(m.estado.bloqueio.value, null, 'data certa: volta ao normal')
  }

  // A prévia recusa com 409 linha_rateada (outra aba rateou a linha): a tela de trás relê,
  // a linha sai da conta e a lista relê; o aviso diz QUAL linha (a da tela, não o UUID).
  {
    const UUID = '7c1e2f3a-9b8d-4c6e-a1f0-2b3c4d5e6f70'
    const desp = DESPESAS.map((l) => (l.id === 'm2' ? { ...l, id: UUID } : l))
    let rateadaPorTras = false
    // freio: se a tela pedir a mesma prévia recusada em laço, a 6ª vira 500 (o laço para e
    // a contagem abaixo falha, em vez de o teste travar)
    let recusadas = 0
    const m = await montarDialogo({ rotas: {
      'GET /api/conciliacao/despesas-sem-pedido': () => ({ linhas: rateadaPorTras ? desp.filter((l) => l.id !== UUID) : desp }),
      'POST /api/conciliacao/rateios/previa': (_u, o) => (rateadaPorTras && o.body.movimento_ids.includes(UUID)
        ? (++recusadas > 5 ? erroHttp(500, null) : erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.', linhas: [UUID], rateios: ['r9'] }))
        : previaFalsa(o.body, PEDIDOS, desp)),
    } })
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1', UUID])
    const lidas = m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length
    rateadaPorTras = true
    m.estado.criterio.value = 'iguais'
    await assentar()
    await assentar()
    assert.deepEqual(m.emitidos.at(-1), ['recarregar'], 'a tela de trás relê')
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length, lidas + 1, 'a lista de despesas relê')
    assert.equal(m.posts('/api/conciliacao/rateios/previa').filter((c) => c.body.movimento_ids.includes(UUID)).length, 2, 'a abertura e a recusa: sem laço')
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1'], 'a linha rateada saiu do total')
    assert.deepEqual(m.posts('/api/conciliacao/rateios/previa').at(-1).body.movimento_ids, ['m1'])
    assert.equal(m.estado.confere.value, true, 'a prévia refeita sem a linha confere')
    assert.equal(m.estado.bloqueio.value, null)
    const h = await m.html()
    const t = texto(h).replace(/ /g, ' ')
    assert.ok(!t.includes(UUID), 'o UUID não aparece na tela')
    assert.match(h, /data-aviso-linhas-tiradas[^>]*data-code="linha_rateada"|data-code="linha_rateada"[^>]*data-aviso-linhas-tiradas/)
    assert.match(t, /Uma linha marcada acabou de ser rateada \(por outra pessoa ou em outra aba\) e saiu do total\. Confira o total antes de ratear\. · 11\/11 Fatura: publicidade R\$ 40,00/)
  }
  // Com linhas prontas (Extrato/Refazer) não há o que desmarcar: a tela de trás relê, o
  // Ratear fica travado com o porquê e a linha aparece como na tela; sem laço de prévias.
  {
    const UUID = '7c1e2f3a-9b8d-4c6e-a1f0-2b3c4d5e6f70'
    const linha = { id: UUID, tipo: 'publicidade', tipo_label: 'Publicidade (Ads)', data: '2026-11-12T13:00:00Z', descricao: 'Amazon Ads', valor: 100, dia_fechado: true }
    const m = await montarDialogo({ props: { integrationId: 'int-a', linhas: [linha] }, rotas: { 'POST /api/conciliacao/rateios/previa': () => erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.', linhas: [UUID], rateios: ['r9'] }) } })
    await assentar()
    assert.equal(m.posts('/api/conciliacao/rateios/previa').length, 1, 'uma prévia só: sem laço')
    assert.deepEqual(m.emitidos.at(-1), ['recarregar'])
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/despesas-sem-pedido').length, 0)
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios/pedidos-elegiveis').length, 1, 'linhas prontas: não relê')
    assert.deepEqual(m.estado.previaErro.value.detalhes.map((d) => d.replace(/ /g, ' ')), ['12/11 Publicidade (Ads) R$ 100,00'])
    assert.equal(m.estado.bloqueio.value, 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.')
    const h = await m.html()
    assert.ok(!texto(h).includes(UUID), 'o UUID não aparece na tela')
    assert.ok(desligado(botao(h, 'data-botao-ratear')))
    assert.doesNotMatch(h, /data-aviso-linhas-tiradas/)
  }
  // 422 linha_nao_rateavel de uma linha que a lista ainda traz: ela sai da conta e NÃO
  // volta marcada ao reler (senão a prévia recusava de novo, em laço).
  {
    let recusa = false
    let recusadas = 0 // freio do laço, como acima
    const m = await montarDialogo({ rotas: { 'POST /api/conciliacao/rateios/previa': (_u, o) => (recusa && o.body.movimento_ids.includes('m2')
      ? (++recusadas > 5 ? erroHttp(500, null) : erroHttp(422, { code: 'linha_nao_rateavel', mensagem: 'há linha que não pode ser rateada', linhas: [{ id: 'm2', motivo: 'é de outra conta' }] }))
      : previaFalsa(o.body)) } })
    recusa = true
    m.estado.criterio.value = 'iguais'
    await assentar()
    await assentar()
    assert.equal(m.posts('/api/conciliacao/rateios/previa').filter((c) => c.body.movimento_ids.includes('m2')).length, 2, 'a abertura e a recusa: sem laço')
    assert.ok(m.estado.despesas.value.some((l) => l.id === 'm2'), 'a lista ainda traz a linha')
    assert.deepEqual(m.estado.linhasMarcadas.value, ['m1'], 'mas ela fica desmarcada')
    assert.equal(m.estado.confere.value, true)
    const t = texto(await m.html()).replace(/ /g, ' ')
    assert.match(t, /O servidor não deixa ratear uma linha marcada: ela saiu do total\. Confira o total antes de ratear\. · 11\/11 Fatura: publicidade R\$ 40,00: é de outra conta/)
  }
  console.log('PASS diálogo: 3 critérios, prévia com soma exata, digitado, pergunta, clique duplo, 409/422 legíveis, resposta incerta, permissão, escolha que fica, período aberto, De > Até, prévia 409 com a linha da tela')
}

// ================================================================ o Extrato do dia
const MOV = (extra = {}) => ({
  id: 'mv1', origem: 'amazon_transacoes', data: '2026-11-12T13:00:00Z', tipo: 'publicidade', tipo_label: 'Publicidade (Ads)', descricao: 'ProductAdsPayment', sub_tipo: null,
  pagamento_id: null, pedido_marketplace: null, pack_id: null, pedido_bling: null, bruto: null, tarifa: null, parcelamento: null, frete: null, cupom: null,
  credito: null, debito: 120.5, saldo_apos: 1000, sku: null, classificacao: 'publicidade', classificacao_label: 'Publicidade', status: 'classificado',
  vinculado_por: null, vinculado_em: null, pedido_situacao: null, pedido_situacao_label: null, pedido_etapa: null, ...extra,
})
const EXTRATO = (movs, fechado = true) => ({
  loja: 'KFA', dia: '2026-11-12', inicio: '2026-10-24', movimentos: movs,
  totais: { linhas: movs.length, saldo_inicial: 0, creditos: 0, debitos: 120.5, saldo_final: 0, saldo_informado: 0, diferenca: 0 },
  contagem: { automatico: 0, manual: 0, classificado: movs.length, anterior: 0, pendente: 0, divergente: 0 }, resolvidos: movs.length,
  fechado: fechado ? { em: '2026-11-13T09:00:00Z', por: 'robô', motivo: null } : null,
  classificacoes: [{ key: 'publicidade', label: 'Publicidade' }, { key: 'outro', label: 'Outro' }],
})
const RATEIO = (extra = {}) => ({
  id: 'r1', integration_id: 'int-kfa', valor_total: 120.5, criterio: 'iguais', n_pedidos: 3, n_linhas: 1, ativo: true, periodo_de: '2026-11-06', periodo_ate: '2026-11-12', descricao: 'Amazon Ads 12/11',
  criado_por: 'fulana', criado_em: '2026-11-13T12:30:00Z',
  origens: [{ movimento_id: 'mv1', origem: 'amazon_transacoes', tipo: 'publicidade', data: '2026-11-12T13:00:00Z', descricao: 'ProductAdsPayment', valor: 120.5 }],
  // 17/12 (M-1082): a 1ª parte com o nº na plataforma
  partes: [{ pedido_bling: '300001', numeroloja: '2612162AWPSD54', valor: 40.18, situacao: 'bateu', situacao_label: 'Bateu' }, { pedido_bling: '300002', valor: 40.16, situacao: 'aguardando' }, { pedido_bling: '300003', valor: 40.16, situacao: 'cancelado', situacao_label: 'Cancelado' }],
  avisos: { tem_pedido_cancelado: true, orfao: false },
  ...extra,
})
async function montarExtrato({ canEdit = true, movs = [MOV()], fechado = true, rotas = {} } = {}) {
  const p = Vue.reactive({ loja: 'KFA', canEdit, dia: '2026-11-12', plataforma: 'amazon', integrationId: 'int-kfa' })
  const falsa = apiFalsa({
    'GET /api/conciliacao/extrato': () => EXTRATO(movs, fechado),
    'GET /api/conciliacao/movimentos/mv1/sugestoes': () => ({ sugestoes: [] }),
    'GET /api/conciliacao/rateios': () => ({ rateios: [RATEIO()] }),
    ...rotas,
  })
  const toasts = toastsFalsos()
  const emitidos = []
  const perguntas = []
  const estado = await setupDe(extratoSfc, {
    ...LIB, periodoDaSemana: RT.periodoDaSemana, usePlataformas: PLAT.usePlataformas,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, onMounted: () => {},
    defineProps: () => p,
    defineEmits: () => (...a) => emitidos.push(a),
    useApi: () => ({ api: falsa.api }),
    useToasts: () => toasts,
    confirm: (pergunta) => { perguntas.push(pergunta); return true },
    window: { prompt: () => null },
  })
  estado.dia.value = '2026-11-12' // o watch lê o extrato
  await assentar()
  return {
    p, estado, chamadas: falsa.chamadas, toasts: toasts.lista, emitidos, perguntas,
    async abrir(id = 'mv1') { await estado.abrir(estado.dados.value.movimentos.find((m) => m.id === id)); await assentar() },
    html: () => html(extratoSfc, { ...LIB, ...p, props: p, ...estado }),
  }
}

async function testarExtrato() {
  // Dia FECHADO, linha de Ads sem pedido: o "Ou ratear" aparece (fora do bloco que some), o
  // Vincular/Classificar não; a frase do cadeado diz que ratear pode sem reabrir.
  {
    const m = await montarExtrato()
    await m.abrir()
    const h = await m.html()
    const t = texto(h)
    assert.match(h, /data-ratear-linha/, 'o botão aparece com o dia fechado')
    assert.match(t, /Ou ratear entre pedidos/)
    assert.doesNotMatch(t, /Vincular a um pedido|Ou classificar sem pedido/, 'dia fechado: sem vincular/classificar')
    assert.match(t, /Ratear entre pedidos \(e desfazer\) pode sem reabrir/)
    // o botão abre o diálogo com a linha, a semana que termina no dia e a loja pelo id
    m.estado.abrirRateio()
    const props = propsDoStub(await m.html())
    assert.ok(props, 'o diálogo abriu')
    assert.equal(props.integrationId, 'int-kfa')
    assert.equal(props.loja, 'KFA')
    assert.equal(props.de, '2026-11-06')
    assert.equal(props.ate, '2026-11-12')
    assert.deepEqual(props.linhas.map((l) => [l.id, l.valor, l.dia_fechado]), [['mv1', 120.5, true]])
    assert.equal(props.canEdit, true)
  }
  // Dia aberto: o "Ou ratear" vem depois do "Ou classificar"; a cadeia v-if/v-else-if intacta.
  {
    const m = await montarExtrato({ fechado: false, movs: [MOV({ classificacao: null, classificacao_label: null, status: 'pendente', tipo: 'ajuste_amazon', tipo_label: 'Ajuste da Amazon' })] })
    await m.abrir()
    const t = texto(await m.html())
    assert.match(t, /Vincular a um pedido[\s\S]*Ou classificar sem pedido[\s\S]*Ou ratear entre pedidos/)
  }
  // Só com canEdit.
  {
    const m = await montarExtrato({ canEdit: false })
    await m.abrir()
    const h = await m.html()
    assert.doesNotMatch(h, /data-ratear-linha|Ou ratear entre pedidos/)
    m.estado.abrirRateio()
    assert.equal(propsDoStub(await m.html()), null, 'sem permissão o diálogo nem abre')
  }
  // Linha que não se rateia: crédito, saque, com pedido.
  for (const extra of [{ debito: null, credito: 50 }, { tipo: 'saque', classificacao: 'saque' }, { pedido_bling: '300001', classificacao: null, status: 'automatico' }]) {
    const m = await montarExtrato({ movs: [MOV(extra)] })
    await m.abrir()
    assert.doesNotMatch(await m.html(), /data-ratear-linha/, JSON.stringify(extra))
  }

  // A linha RATEADA (dia aberto): sem Vincular/Classificar/Ratear; a caixa diz entre quantos,
  // quem e quando; "ver pedidos"; o aviso do pedido cancelado; o Desfazer pede motivo.
  {
    const rateada = MOV({ classificacao: 'rateado', classificacao_label: 'rateado', vinculado_por: 'fulana', vinculado_em: '2026-11-13T12:30:00Z' })
    const m = await montarExtrato({
      fechado: false,
      movs: [rateada],
      rotas: { 'POST /api/conciliacao/rateios/r1/desfazer': () => ({ ok: true, dias_reabertos: ['2026-11-12'] }) },
    })
    await m.abrir()
    assert.deepEqual(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios').map((c) => c.query), [{ loja: 'int-kfa', movimento_id: 'mv1' }], 'sem o rateio na linha: procura pela linha')
    assert.equal(m.chamadas.filter((c) => c.url.includes('/sugestoes')).length, 0, 'rateada: sem sugestões do robô')
    let h = await m.html()
    let t = texto(h)
    assert.doesNotMatch(t, /Vincular a um pedido|Ou classificar sem pedido|Ou ratear entre pedidos/, 'rateada esconde Vincular e Classificar')
    assert.match(h, /data-linha-rateada/)
    assert.match(t, /Rateada entre 3 pedidos por fulana em 13\/11/)
    assert.match(t, /Rateada entre pedidos/, 'o rótulo à parte no chip')
    assert.match(h, /data-aviso-pedido-cancelado/)
    assert.match(h, /data-desfazer-rateio/)
    m.estado.verPartes.value = true
    t = texto(await m.html())
    assert.match(t, /2612162AWPSD54 Bateu − 40,18/)
    assert.match(t, /300002 aguardando − 40,16/, 'parte sem nº na plataforma: o nº que já tem')
    // 17/12 (M-1082): "ver pedidos" leva a chave e o nº na plataforma
    {
      const c = montarNoCliente(extratoSfc, { ...LIB, ...m.p, props: m.p, ...m.estado })
      const [primeira] = c.achar('data-ver-pedido-parte')
      assert.equal(c.textoDe(primeira), '2612162AWPSD54')
      primeira.props.onClick()
      assert.deepEqual(m.emitidos.at(-1), ['ver-pedido', '300001', '2612162AWPSD54'])
      c.achar('data-ver-pedido-parte')[1].props.onClick()
      assert.deepEqual(m.emitidos.at(-1), ['ver-pedido', '300002', ''])
      c.desmontar()
    }

    // Desfazer: sem motivo (ou curto) não manda; com motivo, POST + aviso do dia reaberto.
    m.estado.pedirDesfazer()
    h = await m.html()
    assert.match(h, /data-caixa-desfazer/)
    assert.match(h, /data-motivo-desfazer/)
    await m.estado.confirmarDesfazer()
    assert.match(m.estado.erroDesfazer.value, /Escreva o motivo/)
    m.estado.motivoDesfazer.value = 'ab'
    await m.estado.confirmarDesfazer()
    assert.match(m.estado.erroDesfazer.value, /pelo menos 3/)
    assert.equal(m.chamadas.filter((c) => c.metodo === 'POST').length, 0, 'sem motivo: nada sai')
    m.estado.motivoDesfazer.value = '  rateado no período errado '
    const lidos = m.chamadas.filter((c) => c.url === '/api/conciliacao/extrato').length
    await m.estado.confirmarDesfazer()
    await assentar()
    const post = m.chamadas.filter((c) => c.metodo === 'POST')
    assert.deepEqual(post.map((c) => [c.url, c.body]), [['/api/conciliacao/rateios/r1/desfazer', { motivo: 'rateado no período errado' }]])
    assert.equal(m.toasts[0][1], 'Rateio desfeito')
    assert.match(m.toasts[0][2], /dia 12\/11 foi reaberto/)
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/extrato').length, lidos + 1, 'relê o extrato')
  }
  // Desfazer de novo (outra pessoa já desfez): 409 ja_desfeito vira aviso e relê.
  {
    const m = await montarExtrato({ fechado: false, movs: [MOV({ classificacao: 'rateado' })], rotas: { 'POST /api/conciliacao/rateios/r1/desfazer': () => erroHttp(409, { code: 'ja_desfeito' }) } })
    await m.abrir()
    m.estado.pedirDesfazer()
    m.estado.motivoDesfazer.value = 'errei'
    await m.estado.confirmarDesfazer()
    assert.equal(m.toasts[0][0], 'info')
    assert.match(m.toasts[0][1], /já tinha sido desfeito/)
  }
  // O PATCH em linha rateada (outra aba): 409 linha_rateada em frase.
  {
    const m = await montarExtrato({ fechado: false, movs: [MOV({ classificacao: null, status: 'pendente' })], rotas: { 'PATCH /api/conciliacao/movimentos/mv1': () => erroHttp(409, { code: 'linha_rateada', message: 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.' }) } })
    await m.abrir()
    await m.estado.marcar({ classificacao: 'outro' })
    assert.deepEqual(m.toasts.at(-1).slice(0, 2), ['erro', 'Esta linha está rateada entre pedidos: desfaça o rateio primeiro.'])
  }
  // O rateio que o servidor já manda na linha (o resumo dele): lê o inteiro pelo id; se a
  // leitura falhar, a caixa continua dizendo entre quantos, quem e quando.
  {
    const resumo = { id: 'r1', valor_total: 120.5, criterio: 'iguais', descricao: null, n_pedidos: 4, criado_por: 'beltrano', criado_em: '2026-11-14T10:00:00Z' }
    const m = await montarExtrato({ fechado: false, movs: [MOV({ classificacao: 'rateado', classificacao_label: 'Rateada entre pedidos', rateio: resumo })], rotas: { 'GET /api/conciliacao/rateios/r1': () => RATEIO({ avisos: null, tem_pedido_cancelado: false }) } })
    await m.abrir()
    assert.ok(m.chamadas.some((c) => c.url === '/api/conciliacao/rateios/r1'))
    assert.equal(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios').length, 0)
    assert.doesNotMatch(await m.html(), /data-aviso-pedido-cancelado/)
    const falha = await montarExtrato({ fechado: false, movs: [MOV({ classificacao: 'rateado', rateio: resumo })], rotas: { 'GET /api/conciliacao/rateios/r1': () => erroHttp(503, null) } })
    await falha.abrir()
    const hf = await falha.html()
    const t = texto(hf)
    assert.match(t, /Rateada entre 4 pedidos por beltrano em 14\/11/)
    assert.match(t, /não consegui ler os pedidos deste rateio agora/)
    assert.doesNotMatch(t, /Vincular a um pedido|Ou classificar sem pedido/)
    assert.match(hf, /data-desfazer-rateio/, 'desfaz pelo id que veio na linha, mesmo sem o detalhe')
    assert.doesNotMatch(hf, /data-ver-pedidos-rateio/)
  }
  // 17/12 (M-1082): UMA coluna "Pedido" (13 colunas): a linha vinculada mostra o nº na
  // plataforma do pedido ligado; a sem vínculo, o nº da própria linha e "?"; a rateada,
  // "rateada". "Vinculado ao pedido", Desvincular, Vincular e sugestões sem "Bling".
  {
    const tpl = extratoSfc.descriptor.template.content
    const tabela = tpl.slice(tpl.indexOf('<thead class="sticky top-0 z-10">'), tpl.indexOf('v-for="m in movimentosVisiveis"'))
    const colunas = (tabela.split('</thead>')[0].match(/<th[\s>]/g) || []).length
    assert.equal(colunas, 13, 'o cabeçalho tem 13 colunas')
    assert.deepEqual([...tabela.split('</thead>')[1].matchAll(/colspan="(\d+)"/g)].map((x) => Number(x[1])), [13, 13, 13], 'linhas vazias com 13')
    assert.ok(!/Bling/.test(tpl), 'template sem "Bling"')
    const script = extratoSfc.descriptor.scriptSetup.content
    for (const frase of ['não é desta conta', 'do pedido Bling', 'Pedido Bling']) assert.ok(!script.includes(frase), `script sem "${frase}"`)
    const vinculada = MOV({ id: 'mvA', tipo: 'liberacao', tipo_label: 'Liberação', descricao: null, debito: null, credito: 80, classificacao: null, classificacao_label: null, status: 'manual', pedido_bling: '300001', pedido_numeroloja: '2612162AWPSD54', pedido_situacao: 'bateu', pedido_situacao_label: 'Bateu', vinculado_por: 'fulana', vinculado_em: '2026-11-12T15:00:00Z' })
    const solta = MOV({ id: 'mvB', tipo: 'liberacao', tipo_label: 'Liberação', descricao: null, debito: null, credito: 30, classificacao: null, classificacao_label: null, status: 'pendente', pedido_marketplace: '2000015873341921' })
    const rateada = MOV({ id: 'mvC', classificacao: 'rateado', classificacao_label: 'Rateada entre pedidos', rateio: { id: 'r1', valor_total: 120.5, criterio: 'iguais', n_pedidos: 3, criado_por: 'fulana', criado_em: '2026-11-13T12:30:00Z' } })
    const m = await montarExtrato({ movs: [vinculada, solta, rateada], fechado: false, rotas: {
      'GET /api/conciliacao/movimentos/mvA/sugestoes': () => ({ sugestoes: [] }),
      'GET /api/conciliacao/movimentos/mvB/sugestoes': () => ({ sugestoes: [{ pedido_bling: '300009', numeroloja: '2612169SUGEST1', data_pedido: '2026-11-11T12:00:00Z', total: 30, motivo: 'mesmo valor' }] }),
      'PATCH /api/conciliacao/movimentos/mvA': () => ({ movimento: {}, status: 'pendente', pedido_numeroloja: null }),
      'PATCH /api/conciliacao/movimentos/mvB': () => erroHttp(404, { code: 'pedido_bling_nao_encontrado', pedido: '999', loja: 'KFA' }),
    } })
    let h = await m.html()
    const ths = [...h.split('<thead')[1].split('</thead>')[0].matchAll(/<th[^>]*>([^<]*)</g)].map((x) => x[1].trim())
    assert.ok(ths.includes('Pedido') && !ths.includes('Pedido Bling') && !ths.includes('Venda ML'), `cabeçalho: ${ths.join(' | ')}`)
    const celulas = [...h.matchAll(/<td[^>]*data-celula-pedido[^>]*>([\s\S]*?)<\/td>/g)].map((x) => texto(x[1]))
    assert.deepEqual(celulas, ['2612162AWPSD54', '2000015873341921 ?', 'rateada'])
    assert.doesNotMatch(texto(h), /300001/, 'o nº de hoje não aparece na tabela')
    // a linha vinculada: "Vinculado ao pedido <nº na plataforma>", clique com os dois números
    await m.abrir('mvA')
    h = await m.html()
    assert.match(texto(h), /Vinculado ao pedido 2612162AWPSD54/)
    assert.match(texto(h), /nº na plataforma —/, 'o nº da própria linha (vazio aqui)')
    let c = montarNoCliente(extratoSfc, { ...LIB, ...m.p, props: m.p, ...m.estado })
    c.achar('data-vinculado-pedido')[0].props.onClick()
    assert.deepEqual(m.emitidos.at(-1), ['ver-pedido', '300001', '2612162AWPSD54'])
    c.achar('data-celula-pedido')[0].children.find((n) => n.tag === 'button').props.onClick({ stopPropagation() {} })
    assert.deepEqual(m.emitidos.at(-1), ['ver-pedido', '300001', '2612162AWPSD54'], 'o nº da tabela também')
    c.desmontar()
    // Desvincular pergunta com o nome da plataforma + nº nela
    await m.estado.marcar({ desvincular: true })
    assert.equal(m.perguntas.at(-1), 'Desvincular esta linha do pedido Amazon 2612162AWPSD54? O robô não religa sozinho.')
    // sem o nº na plataforma: o nº de hoje, sem o nome
    m.estado.selecionado.value = { ...m.estado.selecionado.value, pedido_numeroloja: null }
    await m.estado.marcar({ desvincular: true })
    assert.equal(m.perguntas.at(-1), 'Desvincular esta linha do pedido 300001? O robô não religa sozinho.')
    // a linha sem vínculo: Vincular pelo nº na plataforma e a sugestão pelo nº na plataforma
    await m.abrir('mvB')
    h = await m.html()
    const t = texto(h)
    assert.match(h, /placeholder="nº do pedido na plataforma"/)
    assert.match(t, /sugestões do robô: 2612169SUGEST1 · 11\/11 · 30,00 mesmo valor/)
    assert.doesNotMatch(t, /300009/, 'a sugestão não mostra o nº de hoje')
    assert.doesNotMatch(t, /Bling/)
    await m.estado.marcar({ pedido_bling: '999' })
    assert.deepEqual(m.toasts.at(-1), ['erro', 'pedido 999 não achado nesta conta', undefined])
  }
  console.log('PASS extrato: "Ou ratear" fora do bloco do dia fechado, só com canEdit; linha rateada sem Vincular/Classificar; Desfazer com motivo; 409; coluna "Pedido" pelo nº na plataforma, ver-pedido com os dois números, sem "Bling"')
}

// ================================================================ o Resumo
const COB = (extra = {}) => ({ publicidade: 0, penalidades: 0, penalidades_linhas: 0, sem_dono: 0, sem_dono_valor: 0, anteriores_entrou: 0, anteriores_saiu: 0, anteriores_linhas: 0, rateado: 0, ...extra })
const LOJA_RESUMO = (conta, extra = {}) => ({
  conta, platform: 'ml', inicio: '2026-10-24', modo_extrato: 'api',
  dinheiro: { na_conta: 100, saldo_em: null, a_liberar: 0, a_liberar_pedidos: 0, reservado: null },
  dia: { status: 'fechado', texto: '', linhas: 3, pendentes: 0, divergentes: 0, saldo_bate: true, diferenca: 0, fechado_em: '2026-11-18T09:00:00Z', fechado_por: 'robô' },
  pedidos: { pendencia: 0, reabertos: 0, aguardando: 0, finalizados: 0, conciliados: 0, vencidos: 0, recebido_a_menos: 0, estornados: 0 },
  leituras: { extrato_em: null, fatura_em: null, recalculo_em: null, extrato_atrasado: false, erro: null },
  mes: {}, situacao: 'ok', gravidade: 'ok', obs_dia: [], problemas_dia: [], ...extra,
})
const RESUMO = () => ({
  dia: '2026-11-18', mes: '2026-11', inicio: '2026-10-24',
  lojas: [LOJA_RESUMO('Loja A', { rateio_orfao: 1 }), LOJA_RESUMO('Loja B')],
  agir: [{ gravidade: 'warn', loja: 'Loja A', titulo: 'Loja A · 1 rateio(s) com linha de despesa sumida', detalhe: 'a linha sumiu', acao: 'rateios', rateio_orfao: 1 }],
  por_plataforma: { ml: { dinheiro: { a_liberar: 0 } } }, empresa: { dinheiro: { a_liberar: 0 } },
  cartoes: { dias_fechados: 2, lojas: 2, pendentes: 0, reabertos: 0, vencidos: 0, extrato_atrasado: 0, saldo_bate: 2, com_movimento: 2 },
  dias: [{ dia: '2026-11-18', fechados: 2, sem_movimento: 0, aguardando_repasse: 0, com_pendencia: 0, pendentes: [], obs: [] }],
  cobrancas_meses: [{
    mes: '2026-11',
    empresa: COB({ publicidade: 300, rateado: 100, rateado_linhas: 2 }),
    por_plataforma: { ml: COB({ publicidade: 300, rateado: 100 }) },
    lojas: { 'Loja A': COB({ publicidade: 300, rateado: 100 }), 'Loja B': COB() },
  }],
})
async function montarResumo({ canEdit = true, rotas = {} } = {}) {
  const p = Vue.reactive({ canEdit })
  const falsa = apiFalsa({
    'GET /api/conciliacao/resumo': () => RESUMO(),
    'GET /api/conciliacao/lojas': () => ({ lojas: [{ conta: 'Loja A', integration_id: 'int-a' }] }),
    'GET /api/conciliacao/rateios': () => ({ rateios: [RATEIO({ avisos: { orfao: true } }), RATEIO({ id: 'r2', avisos: { orfao: false } })] }),
    ...rotas,
  })
  const emitidos = []
  const router = { resolve: ({ path: caminho, query }) => ({ href: `${caminho}?${new URLSearchParams(query).toString()}` }) }
  const estado = await setupDe(resumoSfc, {
    ...LIB, periodoDoMes: RT.periodoDoMes, usePlataformas: PLAT.usePlataformas,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, onMounted: () => {},
    defineProps: () => p,
    defineEmits: () => (...a) => emitidos.push(a),
    defineExpose: () => {},
    useApi: () => ({ api: falsa.api }),
    useRouter: () => router,
  })
  estado.dia.value = '2026-11-18'
  await assentar()
  return { p, estado, chamadas: falsa.chamadas, emitidos, html: () => html(resumoSfc, { ...LIB, ...p, props: p, ...estado }) }
}

async function testarResumo() {
  {
    const m = await montarResumo()
    assert.ok(m.estado.dados.value, 'leu o resumo')
    const h = await m.html()
    const t = texto(h)
    assert.equal((h.match(/data-ratear-cobranca/g) || []).length, 1, '"Ratear" só na loja com despesa no mês')
    assert.match(h, /data-rateado-mes/)
    assert.match(t, /Rateado para pedidos \(2 linha\(s\); já saiu do Sobrou de cada pedido, marca RAT; não soma aqui\) 100,00/)
    assert.match(h, /data-rateado-loja/)
    // a linha informativa não entra nas colunas: Publicidade continua 300
    assert.match(t, /Novembro 2026 mostrar − 300,00/)
    // o "Ratear" abre o diálogo com a loja e o mês (até ontem, a partir do início)
    m.estado.abrirRateio('2026-11', m.estado.dados.value.lojas[0])
    const props = propsDoStub(await m.html())
    assert.equal(props.loja, 'Loja A')
    assert.equal(props.de, '2026-11-01')
    assert.equal(props.ate <= '2026-11-30', true)
    assert.equal(props.canEdit, true)
    assert.equal(props.linhas, undefined, 'sem linhas prontas: o diálogo lista as do período')

    // "Onde agir": o rateio com linha sumida → "Ver rateios" lista os órfãos com o link do pedido
    const a = m.estado.dados.value.agir[0]
    assert.equal(m.estado.rotuloAcao(a), 'Ver rateios')
    assert.equal(m.estado.linkDe(a), null)
    m.estado.agir(a)
    await assentar()
    assert.deepEqual(m.chamadas.filter((c) => c.url === '/api/conciliacao/rateios').map((c) => c.query), [{ loja: 'int-a', orfao: 1 }]) // 19/11: só os órfãos, o servidor filtra
    const h2 = await m.html()
    assert.match(h2, /data-orfaos-rateio/)
    // 17/12 (M-1083): o link leva o nº na plataforma no q e a chave no pedido; o texto mostra o nº na plataforma
    assert.match(h2, /href="\/conciliacao\?visao=pedidos&amp;loja=Loja\+A&amp;q=2612162AWPSD54&amp;pedido=300001"/)
    assert.match(h2, /href="\/conciliacao\?visao=pedidos&amp;loja=Loja\+A&amp;q=300002&amp;pedido=300002"/, 'parte sem nº na plataforma: o nº de hoje nos dois')
    assert.match(texto(h2), /pelo Raio-X de um deles: 2612162AWPSD54 , 300002 , 300003/)
    assert.equal((h2.match(/Amazon Ads 12\/11/g) || []).length, 1, 'só o órfão')
    assert.equal(m.estado.rotuloAcao(a), 'Esconder')
  }
  {
    const m = await montarResumo({ canEdit: false })
    const h = await m.html()
    assert.doesNotMatch(h, /data-ratear-cobranca/, 'sem editar, sem "Ratear"')
    assert.match(h, /data-rateado-mes/, 'a informação aparece para todos')
    m.estado.abrirRateio('2026-11', m.estado.dados.value.lojas[0])
    assert.equal(propsDoStub(await m.html()), null)
  }
  // Resultado do mês, bloco 1 (Caixa): ratear tira a despesa das Cobranças, mas o dinheiro
  // saiu da conta do mesmo jeito — o "Entrou líquido" não muda (cenário (i) do backend:
  // 100 + 60 + 30 rateados, entrou 425). O bloco está escondido (MOSTRAR_MES); aqui ligado.
  {
    const doMes = (cob) => ({ dinheiro: { a_liberar: 0 }, cobrancas: cob, resultado_mes: { entrou_pedidos_mes: 425 } })
    const comCaixa = (cob) => () => ({ ...RESUMO(), por_plataforma: { ml: doMes(cob) }, empresa: doMes(cob) })
    const antes = await montarResumo({ rotas: { 'GET /api/conciliacao/resumo': comCaixa(COB({ publicidade: 175 })) } })
    const depois = await montarResumo({ rotas: { 'GET /api/conciliacao/resumo': comCaixa(COB({ publicidade: -15, rateado: 190, rateado_linhas: 3 })) } })
    for (const k of ['ml', 'empresa']) {
      assert.equal(antes.estado.entrouLiquido(k), 250)
      assert.equal(depois.estado.entrouLiquido(k), 250, `${k}: ratear não muda o caixa`)
    }
    const h = await html(resumoSfc, { ...LIB, ...depois.p, props: depois.p, ...depois.estado, MOSTRAR_MES: true })
    const t = texto(h)
    assert.match(h, /data-caixa-rateado/)
    assert.match(t, /Cobranças sem pedido: Ads, penalidades e ajustes [^+−]*\+ 15,00 \+ 15,00 Despesa rateada para pedidos \(Ads, ajustes\) saiu da conta do mesmo jeito; a parte de cada pedido sai do Sobrou dele \(bloco 2\) − 190,00 − 190,00/, 'a linha do rateado logo depois das Cobranças, no bloco 1')
    assert.match(t, /= Entrou líquido nas plataformas no mês \+ 250,00 \+ 250,00/)
    assert.match(t, /a despesa rateada entre pedidos continua no caixa/)
  }
  // 17/12 (M-1083): Conferidos, esperando — o texto mostra o nº na plataforma; o link leva
  // ele no q e a chave no pedido (sem o nº na plataforma: o nº de hoje nos dois).
  {
    const comEsperando = () => ({ ...RESUMO(), esperando: [
      { loja: 'oliveira', pedido: '314711', numeroloja: '2612162AWPSD54', situacao_label: 'Bateu', etapa: 'pendencia', dif: null, motivo: 'celular voltando', por: 'fulana', em: null, ate: null },
      { loja: 'balcão', pedido: '313800', numeroloja: null, situacao_label: 'Bateu', etapa: 'pendencia', dif: null, motivo: null, por: null, em: null, ate: null },
    ] })
    const m = await montarResumo({ rotas: { 'GET /api/conciliacao/resumo': comEsperando } })
    m.estado.esperandoAberto.value = true
    const h = await m.html()
    const t = texto(h)
    assert.match(t, /oliveira · 2612162AWPSD54 · Bateu/)
    assert.doesNotMatch(t, /314711/, 'o nº de hoje não aparece')
    assert.match(t, /balcão · 313800 · Bateu/)
    assert.match(h, /href="\/conciliacao\?visao=pedidos&amp;loja=oliveira&amp;q=2612162AWPSD54&amp;pedido=314711"/)
    assert.match(h, /href="\/conciliacao\?visao=pedidos&amp;loja=balc%C3%A3o&amp;q=313800&amp;pedido=313800"/)
  }
  console.log('PASS resumo: "Ratear" só com canEdit, "Rateado para pedidos" informativo, "Ver rateios" dos órfãos, caixa do mês com o rateado; órfãos e esperando pelo nº na plataforma (q) com a chave (pedido)')
}

// ================================================================ a página (Pedidos e Raio-X)
const PEDIDO = (extra = {}) => ({
  id: 'id-1', integration_id: 'int-a', pedido_bling: '300001', numeroloja: 'ML1', pack_id: null, conta: 'Loja A', data_pedido: '2026-11-10T15:00:00Z', situacao_bling: 'Atendido',
  bling_total: 100, venda_valor: 100, venda_tarifa: 12, venda_frete: 10, venda_cupom: 0, venda_afiliados: 0, venda_frete_pago: null, venda_estorno: 0, venda_liquido: 78, venda_extras: 0,
  venda_status: null, previsao_liberacao: null, fatura_tarifa: null, fatura_parcelamento: null, fatura_frete: null, fatura_bonificacao: null, liberado_em: '2026-11-12T10:00:00Z',
  liberado_valor: 78, saidas_depois: 0, recebido: 78, custo: 40, custo_regra: 'cheio', custo_zerado_por: null, custo_zerado_em: null, custo_zerado_motivo: null,
  reembolso: 0, imposto: null, rateio: 25.5, sobrou: 12.5, margem: 0.3125, dif_bling_venda: 0, dif_previsto_recebido: 0, situacao: 'bateu', situacao_label: 'Bateu', motivo: null,
  etapa: 'conciliado', etapa_label: 'conciliado', etapa_em: null, etapa_por: null, etapa_motivo: null, conferido: false, conferido_por: null, conferido_em: null, observacao: null, ...extra,
})
const RAIOX = (pedido = PEDIDO(), extra = {}) => ({
  pedido, versoes: { bling: {}, venda: {}, fatura: {}, extrato: {} }, comparativo: { linhas: [], real_rotulo: 'extrato', rodape: null, comparar: false, nota: null, frete_liquido_loja: null },
  movimentos: [], frete_pago: [], troca: null,
  rateios: [{ rateio_id: 'r1', valor: 25.5, base: 100, descricao: 'Ads ML 09 a 15/11', criado_por: 'fulana', criado_em: '2026-11-16T12:00:00Z', criterio: 'proporcional', valor_total: 51, n_pedidos: 2, n_linhas: 1, origens: [{ tipo: 'fatura_publicidade', tipo_label: 'Product Ads (fatura do ML)', data: '2026-11-10T03:00:00Z', valor: 51 }], tem_pedido_cancelado: true, pedidos_cancelados: ['300005'], pedidos_cancelados_plataforma: ['2612162AWPSD54'], este_cancelado: false, orfao: false }],
  ...extra,
})
async function montarPagina({ canEdit = true, rotas = {}, itens = [PEDIDO()], query = {} } = {}) {
  const falsa = apiFalsa({
    'GET /api/conciliacao/lojas': () => ({ lojas: [{ conta: 'Loja A', integration_id: 'int-a', platform: 'ml', inicio: '2026-10-24', ultimo_extrato_em: null, ultimo_fatura_em: null, ultimo_recalculo_em: null, ultimo_erro: null }] }),
    'GET /api/conciliacao/pedidos': () => ({ itens, total: itens.length, resumo: { pedidos: itens.length, vendido: 0, tarifas_frete: 0, previsto: 0, recebido: 0, diferenca: 0, custo: 0, reembolso: 0, sobrou: 0, margem: null, liberados: 0, rateio: itens.reduce((x, i) => x + (i.rateio || 0), 0), com_rateio: itens.filter((i) => i.rateio).length, por_situacao: {}, por_etapa: {} } }),
    'GET /api/conciliacao/pedidos/300001': () => RAIOX(),
    'GET /api/conciliacao/rateios/r1': () => RATEIO({ id: 'r1', integration_id: 'int-a', criterio: 'proporcional', periodo_de: '2026-11-09', periodo_ate: '2026-11-15', descricao: 'Ads ML 09 a 15/11', origens: [{ movimento_id: 'm1', tipo: 'fatura_publicidade', data: '2026-11-10T03:00:00Z', descricao: 'Product Ads', valor: 51 }, { movimento_id: null, tipo: 'fatura_publicidade', valor: 1 }], partes: [{ pedido_bling: '300001', valor: 25.5 }, { pedido_bling: '300005', valor: 25.5, situacao: 'cancelado', cancelado: true }] }),
    'POST /api/conciliacao/rateios/r1/desfazer': () => ({ ok: true, dias_reabertos: [] }),
    ...rotas,
  })
  const toasts = toastsFalsos()
  const estado = await setupDe(paginaSfc, {
    ...LIB,
    isoDateBrt: DATA.isoDateBrt,
    ref: Vue.ref, computed: Vue.computed, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {},
    definePageMeta: () => {},
    useApi: () => ({ api: falsa.api }),
    useCan: (recurso) => Vue.ref(recurso === 'conciliacao' ? canEdit : true),
    useToasts: () => toasts,
    podeVerGerente: GERENTES.podeVerGerente, usePlataformas: PLAT.usePlataformas,
    useAuthStore: () => ({ user: { role: 'user', permissions: { conciliacao: { view: true } } } }),
    useRouter: () => ({ replace: async () => {}, resolve: () => ({ href: '' }) }),
    useRoute: () => ({ query }),
    confirm: () => true,
  })
  estado.visao.value = 'pedidos'
  await assentar()
  return { estado, chamadas: falsa.chamadas, toasts: toasts.lista, html: () => html(paginaSfc, { ...LIB, ...estado }) }
}

async function testarPagina() {
  // O cabeçalho tem 18 colunas (17/12, M-1080: saíram "Pedido" e "Status Bling"): as
  // linhas vazias (carregando, erro, nenhum) também.
  {
    const tpl = paginaSfc.descriptor.template.content
    const tabela = tpl.slice(tpl.indexOf('Pedidos — uma linha por pedido<'), tpl.indexOf('v-for="p in itens"'))
    const linhasDoCabecalho = tabela.split('<thead')[1].split('</thead>')[0].split('<tr').slice(1)
    const grupos = [...linhasDoCabecalho[0].matchAll(/colspan="(\d+)"/g)].map((x) => Number(x[1])).reduce((a, b) => a + b, 0) + (linhasDoCabecalho[0].match(/<th(?![^>]*colspan)/g) || []).length
    const colunas = (linhasDoCabecalho[1].match(/<th[\s>]/g) || []).length
    assert.equal(colunas, 18, 'o cabeçalho tem 18 colunas')
    assert.equal(grupos, colunas, 'os grupos de cima somam as colunas')
    const vazias = [...tabela.split('</thead>')[1].matchAll(/colspan="(\d+)"/g)].map((x) => Number(x[1]))
    assert.deepEqual(vazias, [colunas, colunas, colunas], 'carregando, erro e "nenhum pedido" com o colspan do cabeçalho')
    assert.match(tpl, /<span v-if="p\.rateio"[^>]*data-marca-rat>RAT<\/span>/, 'a marca RAT ao lado do Sobrou')
    assert.match(tpl, /<template v-if="raiox\.pedido\.rateio"> − rateio \{\{ fmtMoney\(raiox\.pedido\.rateio\) \}\}<\/template> = \{\{ fmtMoney\(raiox\.pedido\.sobrou\) \}\}/, 'o termo na conta do Raio-X')
    assert.match(tpl, /<b v-if="raiox\.pedido\.sobrou != null">Sobrou: \{\{ fmtMoney\(raiox\.pedido\.recebido \?\? 0\) \}\} − custo/, 'a conta aparece sempre que há Sobrou (o cancelado sem dinheiro também)')
    assert.match(tpl, /despesa rateada entre pedidos, como Ads e ajustes \(marcado RAT\)/, 'o rodapé explica a marca')
  }

  // 17/12 (M-1080): sem "Pedido Bling", "Status Bling" nem "Bling:" na aba Pedidos e no
  // Raio-X; o título do Raio-X usa o nº na plataforma (com o símbolo) e, sem ele, o nº
  // que o pedido já tem (sem símbolo).
  {
    const tpl = paginaSfc.descriptor.template.content
    for (const sai of ['Status Bling', 'Pedido Bling', 'Bling:', 'pedido Bling']) assert.ok(!tpl.includes(sai), `sem "${sai}" na página`)
    const comNumero = PEDIDO({ numeroloja: '2612162AWPSD54' })
    const m = await montarPagina({ itens: [comNumero], rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(comNumero, { rateios: [] }) } })
    await m.estado.abrir(m.estado.itens.value[0])
    let h = await m.html()
    let t = texto(h)
    assert.match(t, /Raio-X do pedido 2612162AWPSD54/)
    assert.doesNotMatch(t, /300001/, 'o nº de hoje não aparece')
    assert.doesNotMatch(t, /Bling/, 'nem a palavra Bling')
    assert.match(h, /<span>Raio-X do pedido <i data-icone="PlataformaSimbolo" plataforma="ml" tamanho="14" decorativo><\/i> 2612162AWPSD54<\/span>/, 'o símbolo da plataforma da aba antes do nº')
    const balcao = PEDIDO({ numeroloja: null })
    const b = await montarPagina({ itens: [balcao], rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(balcao, { rateios: [] }) } })
    await b.estado.abrir(b.estado.itens.value[0])
    h = await b.html()
    t = texto(h)
    assert.match(t, /Raio-X do pedido 300001/, 'sem nº na plataforma: o nº que o pedido já tem')
    assert.doesNotMatch(h, /<span>Raio-X do pedido <i data-icone="PlataformaSimbolo"/, 'e sem símbolo')
    // revisão (18/12, regra geral da Prévia 185): sem a coluna "Pedido", a linha do balcão
    // mostra o nº que o pedido já tem na coluna do nº (não fica sem número)
    assert.match(h, /<td class="whitespace-nowrap px-1 py-1" data-celula-numero>300001</)
    assert.match(await m.html(), /<td class="whitespace-nowrap px-1 py-1" data-celula-numero>2612162AWPSD54</)
    // a troca no ML: o botão do outro pedido mostra o nº na plataforma
    const troca = await montarPagina({ itens: [comNumero], rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(comNumero, { rateios: [], troca: { papel: 'antigo', outro: PEDIDO({ pedido_bling: '300009', numeroloja: '2612169TROCA01' }), venda_inteira: 150, falta_liberar: false } }) } })
    await troca.estado.abrir(troca.estado.itens.value[0])
    assert.match(texto(await troca.html()), /O produto novo está no pedido 2612169TROCA01 \./)
  }
  // 17/12 (M-1080): o link ?q=<nº na plataforma>&pedido=<nº de hoje> abre o Raio-X da
  // chave e deixa o nº na plataforma no campo; ?q= de um pedido que não está avisa com o q.
  {
    const comNumero = PEDIDO({ numeroloja: '2612162AWPSD54' })
    const m = await montarPagina({ itens: [comNumero], query: { visao: 'pedidos', q: '2612162AWPSD54', pedido: '300001' }, rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(comNumero, { rateios: [] }) } })
    await m.estado.carregar()
    await assentar()
    assert.equal(m.estado.q.value, '2612162AWPSD54', 'o campo fica com o nº na plataforma')
    assert.equal(m.estado.selecionado.value?.pedido_bling, '300001', 'abriu o pedido da chave')
    assert.match(texto(await m.html()), /Raio-X do pedido 2612162AWPSD54/)
    // link antigo (só o nº de hoje no q, como o da Chamados) continua abrindo
    const antigo = await montarPagina({ itens: [comNumero], query: { visao: 'pedidos', q: '300001' }, rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(comNumero, { rateios: [] }) } })
    await antigo.estado.carregar()
    await assentar()
    assert.equal(antigo.estado.selecionado.value?.pedido_bling, '300001')
    // só o nº na plataforma no q: acha pelo numeroloja
    const soQ = await montarPagina({ itens: [comNumero], query: { visao: 'pedidos', q: '2612162AWPSD54' }, rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(comNumero, { rateios: [] }) } })
    await soQ.estado.carregar()
    await assentar()
    assert.equal(soQ.estado.selecionado.value?.pedido_bling, '300001')
    const fora = await montarPagina({ itens: [], query: { visao: 'pedidos', q: '999' } })
    await fora.estado.carregar()
    await assentar()
    assert.match(fora.estado.avisoPedido.value, /^O pedido 999 não está na Conciliação\./)
  }

  // 17/12 (M-1082): do Extrato, "ver pedido" põe no campo o nº na plataforma (sem ele, o
  // nº de hoje); a aba Pedidos busca pelos dois no servidor.
  {
    const m = await montarPagina()
    m.estado.visao.value = 'extrato'
    m.estado.verPedido('300001', '2612162AWPSD54')
    assert.equal(m.estado.visao.value, 'pedidos')
    assert.equal(m.estado.q.value, '2612162AWPSD54')
    m.estado.verPedido('300001', '')
    assert.equal(m.estado.q.value, '300001')
    m.estado.verPedido('300002')
    assert.equal(m.estado.q.value, '300002')
  }

  // A lista: a marca RAT; vazia, o colspan renderizado bate com o cabeçalho.
  {
    const m = await montarPagina()
    let h = await m.html()
    assert.match(h, /data-marca-rat[^>]*>RAT</)
    assert.match(h, /title="Despesa rateada entre pedidos \(Ads, ajustes\): 25,50 \(já descontada do Sobrou\)"/)
    assert.match(texto(h), /1 com rateio \(RAT\) · 25,50/, 'a soma do rateio no resumo da lista')
    const vazia = await montarPagina({ itens: [] })
    h = await vazia.html()
    assert.match(h, /colspan="18"[^>]*>nenhum pedido com esse filtro</)
  }

  // O Raio-X: a conta com "− rateio", o bloco "Rateios recebidos", o aviso de pedido
  // cancelado, Desfazer e Refazer (só com canEdit).
  {
    const m = await montarPagina()
    await m.estado.abrir(m.estado.itens.value[0])
    let h = await m.html()
    let t = texto(h)
    assert.match(t, /Sobrou: 78,00 − custo 40,00 − reembolso 0,00 − rateio 25,50 = 12,50/)
    assert.match(h, /data-rateios-recebidos/)
    assert.match(t, /Rateios recebidos Ads ML 09 a 15\/11 − 25,50/)
    assert.match(t, /51,00 entre 2 pedidos · proporcional ao valor do pedido · rateado por fulana em 16\/11/)
    assert.match(h, /data-aviso-rateio-cancelado/)
    // 17/12 (M-1083): o aviso mostra o nº na plataforma (o Refazer segue pelo 300005)
    assert.match(t, /O pedido 2612162AWPSD54 deixou de ser venda depois do rateio/)
    assert.doesNotMatch(t, /300005 deixou/)
    assert.match(t, /Product Ads \(fatura do ML\) 10\/11/, 'as linhas de origem resumidas')
    assert.match(h, /data-desfazer-rateio/)
    assert.match(h, /data-refazer-rateio/)

    // Desfazer pede motivo
    m.estado.pedirDesfazerRateio(m.estado.rateiosDoPedido.value[0], false)
    h = await m.html()
    assert.match(h, /data-caixa-desfazer-rateio/)
    await m.estado.confirmarDesfazerRateio()
    assert.match(m.estado.desfazerRateio.value.erro, /Escreva o motivo/)
    assert.equal(m.chamadas.filter((c) => c.metodo === 'POST').length, 0)

    // Refazer: lê o rateio inteiro ANTES, desfaz com o motivo e abre o diálogo com as mesmas
    // linhas (só as que ainda existem), o período e o critério; os pedidos de antes vão juntos
    m.estado.pedirDesfazerRateio(m.estado.rateiosDoPedido.value[0], true)
    m.estado.desfazerRateio.value.motivo = 'pedido 300005 cancelou'
    await m.estado.confirmarDesfazerRateio()
    await assentar()
    const ordem = m.chamadas.filter((c) => c.url.startsWith('/api/conciliacao/rateios')).map((c) => `${c.metodo} ${c.url}`)
    assert.deepEqual(ordem, ['GET /api/conciliacao/rateios/r1', 'POST /api/conciliacao/rateios/r1/desfazer'])
    assert.deepEqual(m.chamadas.find((c) => c.metodo === 'POST').body, { motivo: 'pedido 300005 cancelou' })
    const d = m.estado.rateioDialogo.value
    assert.equal(d.aberto, true)
    assert.equal(d.loja, 'Loja A')
    assert.equal(d.integrationId, 'int-a')
    assert.deepEqual(d.linhas.map((l) => [l.id, l.valor]), [['m1', 51]], 'a origem sem linha fica de fora')
    assert.deepEqual([d.de, d.ate, d.criterio, d.descricao], ['2026-11-09', '2026-11-15', 'proporcional', 'Ads ML 09 a 15/11'])
    assert.deepEqual(d.pedidosDeAntes, ['300001'], 'o pedido do aviso (parte desfeita) não vem marcado de novo')
    assert.ok(propsDoStub(await m.html()), 'o diálogo do Refazer está na tela')
    assert.ok(m.chamadas.filter((c) => c.url === '/api/conciliacao/pedidos/300001').length >= 2, 'relê o Raio-X')
  }
  // Refazer de rateio cujas linhas sumiram do extrato (órfão): recusa ANTES do desfazer,
  // nada é mexido; a caixa diz para usar Desfazer.
  {
    const semLinhas = RATEIO({ id: 'r1', integration_id: 'int-a', origens: [{ movimento_id: null, tipo: 'fatura_publicidade', valor: 51 }], partes: [{ pedido_bling: '300001', valor: 25.5 }, { pedido_bling: '300005', valor: 25.5 }] })
    const m = await montarPagina({ rotas: { 'GET /api/conciliacao/rateios/r1': () => semLinhas } })
    await m.estado.abrir(m.estado.itens.value[0])
    m.estado.pedirDesfazerRateio(m.estado.rateiosDoPedido.value[0], true)
    m.estado.desfazerRateio.value.motivo = 'pedido 300005 cancelou'
    await m.estado.confirmarDesfazerRateio()
    await assentar()
    assert.ok(m.chamadas.some((c) => c.metodo === 'GET' && c.url === '/api/conciliacao/rateios/r1'), 'leu o rateio inteiro')
    assert.equal(m.chamadas.filter((c) => c.metodo === 'POST').length, 0, 'nada foi desfeito')
    assert.equal(m.estado.desfazerRateio.value.erro, 'As linhas deste rateio sumiram do extrato: não dá para refazer com elas. Use Desfazer.')
    assert.equal(m.estado.desfazerRateio.value.enviando, false)
    assert.equal(m.estado.rateioDialogo.value.aberto, false)
    assert.equal(m.toasts.length, 0, 'sem "Rateio desfeito"')
    assert.match(await m.html(), /data-erro-desfazer/)
  }
  // Sem editar: o bloco aparece, os botões não.
  {
    const m = await montarPagina({ canEdit: false })
    await m.estado.abrir(m.estado.itens.value[0])
    const h = await m.html()
    assert.match(h, /data-rateios-recebidos/)
    assert.doesNotMatch(h, /data-desfazer-rateio|data-refazer-rateio/)
  }
  // Pedido aguardando (Sobrou vazio): a parte aparece como guardada.
  {
    const aguardando = PEDIDO({ recebido: null, sobrou: null, liberado_em: null, situacao: 'aguardando', situacao_label: 'Aguardando liberação' })
    const m = await montarPagina({ itens: [aguardando], rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(aguardando, { rateios: [] }) } })
    let h = await m.html()
    assert.match(h, /title="Despesa rateada entre pedidos \(Ads, ajustes\): 25,50 \(sai do Sobrou quando o dinheiro entrar\)"/)
    await m.estado.abrir(m.estado.itens.value[0])
    h = await m.html()
    assert.match(texto(h), /o rateio de 25,50 já está guardado e sai do Sobrou/)
    assert.match(texto(h), /25,50 de despesa rateada para este pedido/)
  }
  // Cancelado sem dinheiro com parte de rateio (decisão 6): o Sobrou já é −parte. O
  // Raio-X mostra a conta (recebido 0,00) e não "só depois que o dinheiro entrar" — o
  // dinheiro nunca vai entrar.
  {
    const cancelado = PEDIDO({ recebido: null, liberado_em: null, liberado_valor: null, custo: 0, custo_regra: 'cancelado', rateio: 33.34, sobrou: -33.34, margem: null, situacao: 'cancelado', situacao_label: 'Cancelado', motivo: 'cancelado no Bling, nada entrou' })
    const m = await montarPagina({ itens: [cancelado], rotas: { 'GET /api/conciliacao/pedidos/300001': () => RAIOX(cancelado, { rateios: [] }) } })
    await m.estado.abrir(m.estado.itens.value[0])
    const t = texto(await m.html())
    assert.match(t, /Sobrou: 0,00 − custo 0,00 − reembolso 0,00 − rateio 33,34 = -33,34 · margem —/, 'a conta explica o −33,34')
    assert.doesNotMatch(t, /só depois que o dinheiro entrar/)
  }
  // Refazer de rateio gravado SEM período (De e Até vazios): o período vem do dia de
  // Brasília das linhas. A linha de 31/10 às 22:30 chega da API como 01/11 01:30 UTC;
  // cortar a string abria o diálogo em 01/11 (os pedidos de 31/10 sumiam). E o pedido
  // que o servidor lista em avisos.pedidos_cancelados não vem marcado de novo.
  {
    const semPeriodo = RATEIO({
      id: 'r1', integration_id: 'int-a', criterio: 'iguais', periodo_de: null, periodo_ate: null, descricao: null,
      origens: [{ movimento_id: 'm7', tipo: 'publicidade', data: '2026-11-01T01:30:00+00:00', descricao: 'Amazon Ads', valor: 30 }],
      partes: [{ pedido_bling: '300001', valor: 15 }, { pedido_bling: '300006', valor: 15, situacao: 'estornado_depois' }],
      avisos: { tem_pedido_cancelado: true, pedidos_cancelados: ['300006'], orfao: false },
    })
    const m = await montarPagina({ rotas: { 'GET /api/conciliacao/rateios/r1': () => semPeriodo } })
    await m.estado.abrir(m.estado.itens.value[0])
    m.estado.pedirDesfazerRateio(m.estado.rateiosDoPedido.value[0], true)
    m.estado.desfazerRateio.value.motivo = 'pedido 300006 estornou'
    await m.estado.confirmarDesfazerRateio()
    await assentar()
    const d = m.estado.rateioDialogo.value
    assert.equal(d.aberto, true)
    assert.deepEqual([d.de, d.ate], ['2026-10-31', '2026-10-31'], 'o dia de Brasília da linha, não o dia UTC')
    assert.deepEqual(d.pedidosDeAntes, ['300001'], 'o pedido do aviso fica de fora das marcadas')
    // a virada do dia em Brasília (UTC−3), seja qual for o fuso da máquina
    assert.equal(m.estado.diaBrt('2026-11-01T02:59:00Z'), '2026-10-31')
    assert.equal(m.estado.diaBrt('2026-11-01T03:00:00Z'), '2026-11-01')
    assert.equal(m.estado.diaBrt('2026-10-31'), '2026-10-31', 'o dia puro passa como está')
    assert.equal(m.estado.diaBrt(null), '')
  }
  console.log('PASS página: colspan = cabeçalho (18), sem Bling, Raio-X pelo nº na plataforma, link ?q=&pedido=, marca RAT, "− rateio" no Raio-X, Rateios recebidos com aviso, Desfazer e Refazer')
}

async function principal() {
  testarLib()
  testarAjudantes()
  await testarDialogo()
  await testarExtrato()
  await testarResumo()
  testarArquivosM1081()
  await testarPagina()
}
principal().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
