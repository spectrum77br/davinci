// node tests/atendimento-garantia-emails-m878.cjs — M-878 (14/12/2026): na aba Garantia do
// Atendimento (`components/AtendimentoAbaGarantia.vue`), a setinha à esquerda do nome abre embaixo
// da linha os e-mails trocados com o cliente (GET /api/garantias/sac/{id}/emails, M-877). O que a
// tela tem de garantir:
//  - toda linha tem a seta (ChevronRight 3,5 cinza, gira 90° aberta, aria-expanded, @click.stop);
//    com o Nome oculto no Layout ela fica ao lado da caixinha; nenhuma coluna nova;
//  - a linha aberta logo abaixo (colspan de todas as colunas, p-0), com o bloco preso à esquerda na
//    largura à vista da tabela e o recuo 6px 12px 10px 40px; a tabela Data | Sentido | De |
//    Assunto | Pasta (dd/mm/aaaa hh:mm de Brasília; Recebido/Enviado; assunto vazio = "—");
//  - os avisos: carregando, lista vazia (cinza), 403 e o erro; várias linhas abertas;
//  - busca só na 1ª abertura e guarda; o Atualizar joga fora o guardado e busca de novo as abertas,
//    que continuam abertas; o Excel e o contador não mudam.
// Todos os nomes, endereços e assuntos daqui são inventados.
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
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render() { return Vue.h('i', { 'data-icone': String(nome) }) } }) })
const cache = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    const fonte = rel.endsWith('.vue') ? sfc(`../${rel}`).descriptor.script.content : fs.readFileSync(path.resolve(__dirname, `../${rel}.ts`), 'utf8')
    new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = (ms = 0) => new Promise((r) => setTimeout(r, ms))
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}
const texto = (html) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

const tela = sfc('../components/AtendimentoAbaGarantia.vue')
const G = requerer('~/components/AtendimentoAbaGarantia.vue')

// ------------------------------------------------ o contrato com o backend
{
  const py = api('routers/garantias.py')
  assert.match(py, /@router\.get\("\/sac\/\{sac_id\}\/emails", response_model=GarantiaEmailsOut\)/)
  assert.match(py, /_erro\(403, "sem_acesso_emails"\)/)
  assert.match(py, /_erro\(404, "email_nao_encontrado"\)/)
  assert.ok(requerer('~/lib/garantias').ERROS.email_nao_encontrado, 'o e-mail que não abre tem frase (M-899)')
  assert.equal(G.rotaDosEmails(10), '/api/garantias/sac/10/emails')
  const bloco = trecho(api('schemas/garantia.py'), /class GarantiaEmailOut\(BaseModel\):[\s\S]*?\n\n\nclass GarantiaEmailsOut\(BaseModel\):\n    itens: list\[GarantiaEmailOut\]/)
  const doServidor = [...bloco.split('class GarantiaEmailsOut')[0].matchAll(/\n    ([a-z_]+): /g)].map((m) => m[1]).filter((c) => c !== 'model_config')
  const daTela = [...trecho(tela.fonte, /export type EmailTrocado = \{[\s\S]*?\n\}/).matchAll(/\n  ([a-z_]+): /g)].map((m) => m[1])
  assert.deepEqual(daTela, doServidor, 'a tela lê as chaves que a rota manda')
  assert.equal(requerer('~/lib/garantias').ERROS.sem_acesso_emails, G.SEM_ACESSO_EMAILS)
}

// ------------------------------------------------ as funções puras
{
  assert.deepEqual([...G.COLUNAS_EMAILS], ['Data', 'Sentido', 'De', 'Assunto', 'Pasta'])
  assert.equal(G.sentido('sent'), 'Enviado')
  assert.equal(G.sentido('inbound'), 'Recebido')
  assert.equal(G.dataHora('2026-12-14T17:16:00Z'), '14/12/2026 14:16', 'horário de Brasília')
  assert.equal(G.dataHora('2026-12-10T09:07:00+00:00'), '10/12/2026 06:07')
  assert.equal(G.dataHora(null), '—')
  assert.equal(G.SEM_EMAILS, 'Nenhum e-mail com este cliente')
  assert.equal(G.CARREGANDO_EMAILS, 'Carregando…')
  assert.equal(G.SEM_ACESSO_EMAILS, 'Sem acesso aos e-mails deste formulário')
}

// ------------------------------------------------ o template
{
  const t = tela.descriptor.template.content
  // A seta: dois lugares (o Nome e, com ele oculto, a caixinha), sempre com @click.stop.
  const setas = [...t.matchAll(/<button (?:v-if="semNome" )?v-bind="botaoDosEmails\(f\)"[^>]*>\s*<ChevronRight class="size-3\.5 transition-transform" :class="emailsAbertos\.has\(f\.id\) \? 'rotate-90' : ''" \/>/g)]
  assert.equal(setas.length, 2)
  for (const s of setas) assert.match(s[0], /@click\.stop="alternarEmails\(f\)"/)
  assert.match(t, /<button v-if="semNome" v-bind="botaoDosEmails\(f\)"/)
  // A linha dos e-mails vem logo depois da linha do formulário.
  assert.match(t, /<tr :data-formulario="f\.protocolo"[\s\S]*?<\/tr>\s*<tr v-if="emailsAbertos\.has\(f\.id\)" data-emails-abertos>\s*<td :colspan="colunasVisiveis\.length \+ 1" class="p-0">/)
  assert.match(t, /class="sticky left-0 pb-\[10px\] pl-10 pr-3 pt-\[6px\]" :style="\{ width: larguraVisivel \? `\$\{larguraVisivel\}px` : undefined \}"/)
  assert.match(t, /<div ref="moldura" class="overflow-x-auto rounded border-\[0\.75px\][^"]*"[^>]*data-tabela-garantia>/)
  // Moldura única de 0,75px e raio 4px; a tabela no padrão (cabeçalho 11px negrito na cor do
  // tema, 12px, sem linha vertical, linha com o mouse na cor do cabeçalho).
  assert.match(t, /<div class="overflow-x-auto rounded border-\[0\.75px\]">\s*<table class="tabela-padrao /)
  const css = fs.readFileSync(path.resolve(__dirname, '../assets/css/globals.css'), 'utf8')
  assert.match(css, /\.tabela-padrao > thead > tr > :is\(th, td\) \{\s*background-color: hsl\(var\(--tema-cabecalho\)\);[\s\S]*?font-size: 11px;\s*font-weight: 700;/)
  assert.match(css, /--muted-foreground: 220 9% 46%;/, 'o cinza da seta é rgb(107,114,128)')
}

// ------------------------------------------------ a tela de verdade (setup + SSR, API falsa)
const script = compileScript(tela.descriptor, { id: 'garantia', inlineTemplate: false })
const tpl = compileTemplate({ source: tela.descriptor.template.content, filename: tela.filename, id: 'garantia', compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
assert.deepEqual(tpl.errors, [], 'o template compila')
const LAYOUT = { props: ['colunas', 'ocultas', 'filtros', 'opcoes', 'ordem'], render() { return Vue.h('span', { 'data-layout': '' }) } }

function montar(respostas) {
  const chamadas = []
  const montados = []
  const baixados = []
  const responder = async (url, op = {}) => {
    chamadas.push(`${op.method || 'GET'} ${url}`)
    let valor = respostas[`${op.method || 'GET'} ${url}`]
    if (valor === undefined) throw new Error(`rota inesperada: ${url}`)
    if (Array.isArray(valor)) valor = valor.length > 1 ? valor.shift() : valor[0]
    if (typeof valor === 'function') valor = await valor()
    if (valor instanceof Error) throw valor
    return structuredClone(valor)
  }
  const g = {
    ref: Vue.ref, computed: Vue.computed, reactive: Vue.reactive, watch: Vue.watch, nextTick: Vue.nextTick,
    onMounted: (fn) => montados.push(fn), onBeforeUnmount: () => {},
    setInterval: () => 0, clearInterval: () => {},
    useApi: () => ({ api: responder }),
    useCan: () => Vue.computed(() => true),
    window: { confirm: () => true, open: () => null },
    URL: { createObjectURL: (b) => { baixados.push(b); return 'blob:x' }, revokeObjectURL: () => {} },
    document: { createElement: () => ({ click() {} }) },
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
    return semComentarios(await renderToString(a))
  }
  return { estado, chamadas, baixados, html, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

const BASE = {
  recebido_em: '2026-12-10T09:07:00Z', cpf: '***.000.000-**', email: 'cliente@example.com', telefone: null, cep: null, endereco: null,
  data_defeito_texto: null, defeito: null, queda: null, conexao: null, fotos: [], video: null, custo: null, confirmado: false,
  finalizado: false, encerrado_em: null, nf_cliente: null, produto_cliente: null, reconhecida: true, nota_fiscal: '1234',
  produto_descricao: 'Produto Inventado', produto_modelo: 'XX1', centro_custo: 'Celular', data_defeito: '2026-12-05', garantia_id: 1,
}
const UM = { ...BASE, id: 10, protocolo: 'US-26-0901', nome: 'Cliente Inventado Um' }
const DOIS = { ...BASE, id: 11, protocolo: 'US-26-0902', nome: 'Cliente Inventado Dois' }
const LISTA = { itens: [UM, DOIS], total: 2, prazo_dias: 30 }
const EMAILS = { total: 3, itens: [
  { id: 'e1', recebido_em: '2026-12-10T09:07:00Z', direcao: 'inbound', de: 'nao-responda@envio.exemplo.com.br', de_nome: 'Site', assunto: '[US-26-0901] SAC — Produto Inventado', pasta: '*uranyx', tem_anexos: true, texto: null, anexos: [], formulario: true },
  { id: 'e2', recebido_em: '2026-12-12T13:00:00Z', direcao: 'sent', de: 'sac@exemplo.com.br', de_nome: null, assunto: '', pasta: 'Enviados', tem_anexos: false, texto: 'Texto inventado.', anexos: [], formulario: false },
  { id: 'e3', recebido_em: '2026-12-14T17:16:00Z', direcao: 'inbound', de: 'cliente@example.com', de_nome: 'Cliente', assunto: 'Re: [US-26-0901] Meu aparelho', pasta: '*uranyx', tem_anexos: false, texto: 'Texto inventado.', anexos: [], formulario: false },
] }
const ROTA_LISTA = 'GET /api/garantias/sac/formularios'
const linhaDe = (html, protocolo) => trecho(html, new RegExp(`<tr[^>]*data-formulario="${protocolo}"[\\s\\S]*?</tr>`))
const abertaDe = (html, protocolo) => trecho(html, new RegExp(`data-formulario="${protocolo}"[\\s\\S]*?</tr>\\s*(<tr data-emails-abertos>[\\s\\S]*?</table>[\\s\\S]*?</tr>)`)).replace(/^[\s\S]*?(<tr data-emails-abertos>)/, '$1')
const celula = (linha, chave) => trecho(linha, new RegExp(`<td[^>]*data-celula="${chave}"[^>]*>[\\s\\S]*?</td>`))
const pendente = () => { let soltar; const p = new Promise((r) => { soltar = r }); return { p, soltar } }
const erro = (status, detail) => Object.assign(new Error(`HTTP ${status}`), { statusCode: status, data: { detail } })

async function principal() {
  // ── A seta em toda linha, à esquerda do nome; nada é buscado antes de abrir.
  {
    const t = montar({ [ROTA_LISTA]: LISTA, 'GET /api/garantias/sac/10/emails': EMAILS })
    await t.montar()
    let html = await t.html()
    assert.deepEqual(t.chamadas, [ROTA_LISTA])
    const cab = [...trecho(html, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])
    assert.deepEqual(cab, G.COLUNAS.map((c) => c.rotulo), 'nenhuma coluna nova')
    for (const f of [UM, DOIS]) {
      const nome = celula(linhaDe(html, f.protocolo), 'nome')
      assert.match(nome, new RegExp(`<button[^>]*aria-expanded="false"[^>]*data-acao="emails"[^>]*><i data-icone="ChevronRight" class="size-3\\.5 transition-transform"></i></button><span><span class="block whitespace-nowrap">${f.nome}</span><span class="block text-\\[10px\\] text-muted-foreground" data-protocolo>${f.protocolo}</span>`))
      assert.match(nome, /class="inline-flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground/)
      assert.match(nome, new RegExp(`aria-label="Mostrar os e-mails trocados com ${f.nome}"`))
      assert.equal(texto(nome), `${f.nome} ${f.protocolo}`)
      assert.doesNotMatch(trecho(linhaDe(html, f.protocolo), /<td[^>]*data-celula-caixinha[\s\S]*?<\/td>/), /data-acao="emails"/)
    }
    assert.doesNotMatch(html, /data-emails-abertos/)

    // Abre: carregando; logo abaixo da linha, ocupando todas as colunas.
    const espera = pendente()
    t.estado.emailsDaLinha = {}
    const respostas = { [ROTA_LISTA]: LISTA, 'GET /api/garantias/sac/10/emails': () => espera.p.then(() => EMAILS) }
    const t2 = montar(respostas)
    await t2.montar()
    t2.estado.larguraVisivel = 900
    t2.estado.alternarEmails(UM)
    html = await t2.html()
    let aberta = abertaDe(html, UM.protocolo)
    assert.match(aberta, /^<tr data-emails-abertos><td colspan="20" class="p-0"><div class="sticky left-0 pb-\[10px\] pl-10 pr-3 pt-\[6px\]" style="width:900px;" data-bloco-emails>/)
    assert.match(trecho(aberta, /<td[^>]*data-aviso-emails[^>]*>[^<]*<\/td>/), /class="h-\[30px\] px-2 py-0 text-center text-xs text-muted-foreground" role="status" data-aviso-emails>Carregando…</)
    assert.match(celula(linhaDe(html, UM.protocolo), 'nome'), /aria-expanded="true" data-acao="emails"><i data-icone="ChevronRight" class="size-3\.5 transition-transform rotate-90"><\/i>/)
    assert.match(celula(linhaDe(html, DOIS.protocolo), 'nome'), /aria-expanded="false" data-acao="emails"><i data-icone="ChevronRight" class="size-3\.5 transition-transform"><\/i>/)
    assert.match(celula(linhaDe(html, UM.protocolo), 'nome'), /aria-label="Esconder os e-mails/)
    espera.soltar()
    await esperar()
    html = await t2.html()
    aberta = abertaDe(html, UM.protocolo)
    assert.deepEqual([...trecho(aberta, /<thead[\s\S]*?<\/thead>/).matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]), ['Data', 'Sentido', 'De', 'Assunto', 'Pasta'])
    const linhas = [...aberta.matchAll(/<tr data-email>([\s\S]*?)<\/tr>/g)].map((m) => [...m[1].matchAll(/<td[^>]*>([^<]*)<\/td>/g)].map((c) => c[1]))
    assert.deepEqual(linhas, [
      ['10/12/2026 06:07', 'Recebido', 'nao-responda@envio.exemplo.com.br', '[US-26-0901] SAC — Produto Inventado', '*uranyx'],
      ['12/12/2026 10:00', 'Enviado', 'sac@exemplo.com.br', '—', 'Enviados'],
      ['14/12/2026 14:16', 'Recebido', 'cliente@example.com', 'Re: [US-26-0901] Meu aparelho', '*uranyx'],
    ], 'mais antigo primeiro, como a rota manda (M-899)')
    assert.doesNotMatch(aberta, /data-aviso-emails/)
    // Células 12px (a tabela-padrao), 30px, centralizadas; o assunto à esquerda com reticências.
    const tds = [...trecho(aberta, /<tr data-email>[\s\S]*?<\/tr>/).matchAll(/<td class="([^"]*)"/g)].map((m) => m[1])
    for (const c of tds) assert.match(c, /h-\[30px\]/)
    assert.match(tds[0], /text-center/)
    assert.match(tds[3], /truncate[\s\S]*text-left/)
    assert.match(trecho(aberta, /<table[^>]*>/), /class="tabela-padrao w-full min-w-\[640px\] table-fixed border-collapse"/)
    // Fecha e abre de novo: o guardado, sem buscar outra vez.
    t2.estado.alternarEmails(UM)
    html = await t2.html()
    assert.doesNotMatch(html, /data-emails-abertos/)
    t2.estado.alternarEmails(UM)
    await esperar()
    assert.equal(t2.chamadas.filter((c) => c.endsWith('/10/emails')).length, 1)
    assert.match(await t2.html(), /data-emails-abertos/)
    // Clicar na seta não marca a caixinha.
    assert.equal(t2.estado.marcados.size, 0)
  }

  // ── Várias abertas ao mesmo tempo; lista vazia, 403 e erro; o erro tenta de novo ao reabrir.
  {
    const t = montar({
      [ROTA_LISTA]: { ...LISTA, itens: [UM, DOIS, { ...BASE, id: 12, protocolo: 'US-26-0903', nome: 'Cliente Tres' }, { ...BASE, id: 13, protocolo: 'US-26-0904', nome: 'Cliente Quatro' }], total: 4 },
      'GET /api/garantias/sac/10/emails': { itens: [], total: 0 },
      'GET /api/garantias/sac/11/emails': erro(403, { code: 'sem_acesso_emails' }),
      // O 500 do FastAPI vem em texto puro, sem `detail`.
      'GET /api/garantias/sac/12/emails': [Object.assign(new Error('HTTP 500'), { statusCode: 500, data: 'Internal Server Error' }), EMAILS],
      'GET /api/garantias/sac/13/emails': erro(404, { code: 'sac_nao_encontrado' }),
    })
    await t.montar()
    for (const id of [10, 11, 12, 13]) t.estado.alternarEmails({ ...UM, id })
    await esperar()
    let html = await t.html()
    assert.equal((html.match(/<tr data-emails-abertos>/g) || []).length, 4)
    const aviso = (p) => trecho(abertaDe(html, p), /<td[^>]*data-aviso-emails[^>]*>[^<]*<\/td>/)
    assert.match(aviso('US-26-0901'), /text-muted-foreground" role="status" data-aviso-emails>Nenhum e-mail com este cliente</)
    assert.match(aviso('US-26-0902'), /text-muted-foreground" role="status" data-aviso-emails>Sem acesso aos e-mails deste formulário</)
    assert.match(aviso('US-26-0903'), /text-red-600 dark:text-red-400" role="alert" data-aviso-emails>Não consegui carregar os e-mails: o servidor não respondeu direito \(erro 500\)/)
    assert.match(aviso('US-26-0904'), /role="alert" data-aviso-emails>Caso do SAC não encontrado \(ou de uma conta fora da sua equipe\)\.</)
    t.estado.alternarEmails({ ...UM, id: 12 })
    t.estado.alternarEmails({ ...UM, id: 12 })
    t.estado.alternarEmails({ ...UM, id: 10 })
    t.estado.alternarEmails({ ...UM, id: 10 })
    await esperar()
    html = await t.html()
    assert.equal((abertaDe(html, 'US-26-0903').match(/<tr data-email>/g) || []).length, 3, 'a que deu erro busca de novo')
    assert.equal(t.chamadas.filter((c) => c.endsWith('/12/emails')).length, 2)
    assert.equal(t.chamadas.filter((c) => c.endsWith('/10/emails')).length, 1, 'a vazia fica guardada')
  }

  // ── Atualizar: o guardado sai, as abertas buscam de novo na hora e continuam abertas.
  {
    let versao = 0
    const t = montar({
      [ROTA_LISTA]: LISTA,
      'GET /api/garantias/sac/10/emails': () => ({ itens: [{ ...EMAILS.itens[0], assunto: `versão ${++versao}` }], total: 1 }),
      'GET /api/garantias/sac/11/emails': () => ({ itens: [{ ...EMAILS.itens[1], assunto: `dois ${++versao}` }], total: 1 }),
    })
    await t.montar()
    t.estado.alternarEmails(UM)
    t.estado.alternarEmails(DOIS)
    await esperar()
    t.estado.alternarEmails(DOIS) // fechada: só perde o guardado
    t.chamadas.length = 0
    await t.estado.atualizar()
    await esperar()
    assert.deepEqual(t.chamadas.sort(), ['GET /api/garantias/sac/10/emails', ROTA_LISTA])
    let html = await t.html()
    assert.match(abertaDe(html, UM.protocolo), />versão 3</)
    assert.doesNotMatch(html, /data-formulario="US-26-0902"[\s\S]*?<\/tr>\s*<tr data-emails-abertos>/)
    t.estado.alternarEmails(DOIS)
    await esperar()
    assert.match(abertaDe(await t.html(), DOIS.protocolo), />dois 4</)
    // A barra chama o Atualizar novo; o contador não muda.
    assert.match(tela.descriptor.template.content, /data-acao="atualizar" @click="atualizar"/)
    html = await t.html()
    assert.match(trecho(html, /<span[^>]*data-contador>[^<]*</), />2 formulários</)
    // A resposta velha (pedida antes do Atualizar) não passa por cima da nova.
    const velha = pendente()
    const t2 = montar({ [ROTA_LISTA]: LISTA, 'GET /api/garantias/sac/10/emails': [() => velha.p.then(() => ({ itens: [], total: 0 })), EMAILS] })
    await t2.montar()
    t2.estado.alternarEmails(UM)
    await t2.estado.atualizar()
    await esperar()
    velha.soltar()
    await esperar()
    assert.equal((abertaDe(await t2.html(), UM.protocolo).match(/<tr data-email>/g) || []).length, 3)
  }

  // ── Com o Nome oculto no Layout, a seta vai para a caixinha, à direita dela.
  {
    const t = montar({ [ROTA_LISTA]: LISTA, 'GET /api/garantias/sac/10/emails': EMAILS })
    await t.montar()
    t.estado.colunasOcultas = ['nome']
    t.estado.alternarEmails(UM)
    await esperar()
    const html = await t.html()
    const caixinha = trecho(linhaDe(html, UM.protocolo), /<td[^>]*data-celula-caixinha[\s\S]*?<\/td>/)
    assert.match(caixinha, /<input type="checkbox"[^>]*>\s*<button[^>]*class="inline-flex size-5[^"]*ml-1 align-middle"[^>]*aria-expanded="true"[^>]*data-acao="emails"/)
    assert.doesNotMatch(linhaDe(html, UM.protocolo), /data-celula="nome"/)
    assert.match(abertaDe(html, UM.protocolo), /^<tr data-emails-abertos><td colspan="19" class="p-0">/)
    assert.equal((linhaDe(html, DOIS.protocolo).match(/data-acao="emails"/g) || []).length, 1)
  }

  // ── O Excel não leva os e-mails: só as linhas dos formulários.
  {
    const t = montar({ [ROTA_LISTA]: LISTA, 'GET /api/garantias/sac/10/emails': EMAILS })
    await t.montar()
    t.estado.alternarEmails(UM)
    await esperar()
    t.estado.baixarExcel()
    const csv = await t.baixados[0].text()
    const linhas = csv.replace(/^﻿/, '').trim().split(/\r?\n/)
    assert.equal(linhas.length, 3)
    assert.doesNotMatch(csv, /Meu aparelho|Enviados|sac@exemplo/)
  }
  console.log('atendimento-garantia-emails-m878: ok')
}
principal().catch((e) => { console.error(e); process.exit(1) })
