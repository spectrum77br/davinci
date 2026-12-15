// node tests/atendimento-garantia-resposta-m907.cjs — M-907 (Prévia 162, 15/12/2026): a caixa de
// resposta por e-mail no pé da coluna do meio da aba Garantia (`AtendimentoGarantiaResposta.vue`),
// montada DE VERDADE com a prévia do e-mail (`AtendimentoEmailResposta.vue`) e o microfone
// (`useDitado.ts`) de verdade; só a API, o gravador e o `confirm` são falsos. O que garante:
//  - a ordem dos botões, o "Sugerir resposta" apagado com a frase do servidor, o contador 10.000 e o
//    "sai por {de}" da prévia (nunca um endereço fixo);
//  - sem anexo → /responder; com anexo → UM /foto, com todos os arquivos, a legenda e a `nf_chave`;
//  - as travas da prévia apagam o Enviar; as recusas confirmáveis perguntam, como na Caixa;
//  - os tipos e limites do painel; a NF pelo GET …/nf, e a frase do servidor quando não há;
//  - duplo clique, resposta atrasada e troca rápida de caso: nada sai duas vezes nem em outro caso.
// Todos os nomes e endereços daqui são inventados. Nenhum e-mail sai: a API é falsa.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')

const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'https://davinci.invalid/', pretendToBeVisual: true })
for (const n of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'HTMLInputElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'KeyboardEvent', 'localStorage']) {
  globalThis[n] = n === 'window' ? window : window[n]
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (rel) => path.resolve(__dirname, '..', rel)
const transpile = (src) => ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText
const tick = async () => { for (let i = 0; i < 6; i++) { await new Promise((r) => setTimeout(r)); await Vue.nextTick() } }

// ------------------------------------------------ as peças de fora
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i') }) })
const toasts = []
const auto = {
  ...Object.fromEntries(['ref', 'computed', 'reactive', 'watch', 'nextTick', 'onMounted', 'onBeforeUnmount'].map((n) => [n, Vue[n]])),
  useToasts: () => Object.fromEntries(['success', 'error', 'warning', 'info'].map((n) => [n, (titulo, linhas) => toasts.push([n, titulo, ...[linhas ?? []].flat()])])),
  useApi: () => ({ api: (url, op) => servidor(url, op) }),
}
// Montados inteiros; dos outros .vue só o <script> comum (onde ficam os exports).
const MONTADOS = new Set(['~/components/AtendimentoGarantiaResposta.vue', '~/components/AtendimentoEmailResposta.vue'])
const cache = new Map()
function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '@vueuse/core') return { useSpeechRecognition: () => ({ isSupported: Vue.ref(false) }) }
  if (!nome.startsWith('~/')) return require(nome)
  if (cache.has(nome)) return cache.get(nome).exports
  const mod = { exports: {} }
  cache.set(nome, mod)
  const arq = web(nome.endsWith('.vue') ? nome.slice(2) : `${nome.slice(2)}.ts`)
  let fonte = fs.readFileSync(arq, 'utf8')
  if (nome.endsWith('.vue')) {
    const { descriptor, errors } = parse(fonte, { filename: arq })
    assert.deepEqual(errors, [], nome)
    fonte = MONTADOS.has(nome) ? compileScript(descriptor, { id: path.basename(nome), inlineTemplate: true }).content : descriptor.script.content
  }
  const js = transpile(fonte)
  const nomes = Object.keys(auto).filter((n) => !new RegExp(`(?:const|let|function)\\s+${n}\\b`).test(js))
  new Function('require', 'module', 'exports', ...nomes, js)(requerer, mod, mod.exports, ...nomes.map((n) => auto[n]))
  return mod.exports
}
const R = requerer('~/components/AtendimentoGarantiaResposta.vue')
const E = requerer('~/components/AtendimentoEmailResposta.vue')
const { LEGENDA_NF } = requerer('~/components/AtendimentoConversa.vue')

// ------------------------------------------------ o servidor falso
const PREVIA = { mail_message_id: 'mm-1', de: 'loja.a@exemplo.test', para: 'cliente@exemplo.test', formulario: false, assunto: 'Re: caso', assinatura: 'Equipe', citacao_cabeca: '', citacao: '', modo: 'real', pode_mexer: true, bloqueios: [], avisos: [], abrir_no_tuta: null }
const ENVIO = { pode: true, motivo: null, codigo: null, tipos: ['application/pdf', 'image/jpeg', 'image/png'], max_bytes: 1000, legenda_obrigatoria: true, legenda_permitida: true, max_anexos: 3, numa_mensagem: true, pdf: 'arquivo', nf_numero: '9596', nf_motivo: null, video: false, video_motivo: 'Por e-mail o vídeo não sai.' }
const NA_FILA = { mensagem: { id: 'm1', status: 'enviando', erro: null } }
const falha = (status, code, detail) => Object.assign(new Error(`HTTP ${status}`), { status, data: code ? { detail: { code, detail } } : null })
const base = (id) => `/api/atendimento/conversas/${id}`
let rotas = {}
let chamadas = []
let presas = []
let prender = () => false
async function servidor(url, op = {}) {
  const chave = `${op.method || 'GET'} ${url}`
  chamadas.push({ chave, body: op.body })
  if (prender(chave)) await new Promise((soltar) => presas.push({ chave, soltar }))
  let v = rotas[chave]
  if (typeof v === 'function') v = v(op)
  if (v instanceof Error) throw v
  if (v === undefined) throw new Error(`rota inesperada: ${chave}`)
  return structuredClone(v)
}
const posts = () => chamadas.filter((x) => x.chave.startsWith('POST'))
const gets = (fim) => chamadas.filter((x) => x.chave.startsWith('GET') && x.chave.endsWith(fim)).length
// O GET …/nf (`$fetch.raw`).
let nf = null
globalThis.$fetch = { raw: async (url, op) => { chamadas.push({ chave: `GET ${url}`, body: undefined }); assert.equal(op.responseType, 'blob'); return nf(url) } }
// O `confirm` do navegador: a fila de respostas da pessoa.
let respostas = []
const perguntas = []
window.confirm = (t) => { perguntas.push(t); assert.ok(respostas.length, `pergunta inesperada: ${t}`); return respostas.shift() }

// ------------------------------------------------ montar
const BOTAO = { props: ['disabled', 'size', 'variant'], setup: (p, { slots }) => () => Vue.h('button', { type: 'button', disabled: p.disabled }, slots.default()) }
let n = 0
async function montar({ flags = { transcricao_disponivel: true }, canResponder = true, versao = 2, garantiaId = null, previa = {}, envio = {}, id = `conv-${++n}`, outras = {} } = {}) {
  chamadas = []; presas = []; prender = () => false; toasts.length = 0; perguntas.length = 0; respostas = []
  rotas = {}
  const daConversa = (i, p = {}, e = {}) => {
    rotas[`GET /api/atendimento/email/conversas/${i}/previa`] = { ...PREVIA, ...p }
    rotas[`GET ${base(i)}/painel`] = { envio_foto: { ...ENVIO, ...e } }
    rotas[`POST ${base(i)}/responder`] = NA_FILA
    rotas[`POST ${base(i)}/foto`] = NA_FILA
  }
  daConversa(id, previa, envio)
  for (const [i, o] of Object.entries(outras)) daConversa(i, o.previa, o.envio)
  const props = Vue.reactive({ conversaId: id, versao, flags, canResponder, garantiaId })
  let enviados = 0
  const raiz = document.createElement('div')
  document.body.append(raiz)
  const app = Vue.createApp({ setup: () => () => Vue.h(R.default, { ...props, onEnviado: () => { enviados++ } }) })
  app.component('Button', BOTAO)
  app.component('AtendimentoEmailResposta', E.default)
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(raiz)
  await tick()
  const q = (s) => raiz.querySelector(s)
  return {
    id, props, raiz, q, enviados: () => enviados, desmontar: () => app.unmount(),
    campo: () => q('[data-resposta-texto]'),
    async escrever(t) { const c = q('[data-resposta-texto]'); c.value = t; c.dispatchEvent(new window.Event('input')); await tick() },
    async clicar(s) { const b = q(s); assert.ok(b, s); b.click(); await tick() },
    async teclar(op) { q('[data-resposta-texto]').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...op })); await tick() },
    async escolher(...arquivos) { const s = q('[data-seletor]'); Object.defineProperty(s, 'files', { value: arquivos, configurable: true }); s.dispatchEvent(new window.Event('change')); await tick() },
    anexos: () => [...raiz.querySelectorAll('[data-anexos] a')].map((a) => a.textContent),
  }
}
const pdf = (nome, tamanho = 10) => new File(['x'.repeat(tamanho)], nome, { type: 'application/pdf' })
const ENVIAR = '[data-enviar-email]'

;(async () => {
  // ───────────────────────── o desenho
  {
    globalThis.MediaRecorder = class {}
    Object.defineProperty(globalThis.navigator, 'mediaDevices', { value: { getUserMedia() {} }, configurable: true })
    const m = await montar()
    const blocos = [...m.q('[data-garantia-resposta]').children]
    const botoes = (el) => [...el.querySelectorAll('button')].map((b) => b.textContent.trim() || b.title)
    assert.match(blocos[0].textContent, /^Responder/)
    assert.deepEqual(botoes(blocos[0]), ['Anexar', 'NF'])
    assert.ok(blocos[1].matches('[data-email-previa]'), 'De/Para e travas entre a linha de cima e o texto')
    assert.ok(blocos[2].matches('[data-resposta-texto]'))
    assert.deepEqual(botoes(blocos.at(-1)), ['Sugerir resposta', 'Microfone', 'Enviar'])
    assert.equal(m.q('[data-contador]').textContent, '0/10.000')
    assert.ok(m.q('[data-contador]').compareDocumentPosition(m.q('[data-microfone]')) & 4, 'o contador antes do microfone')
    assert.doesNotMatch(m.raiz.textContent, /Nota interna/)

    const sugerir = m.q('[data-sugerir]')
    const py = fs.readFileSync(web('../api/app/services/atendimento/constantes.py'), 'utf8')
    const frase = [...py.match(/^MOTIVO_EMAIL_SO_PESSOA = \(([\s\S]*?)^\)/m)[1].matchAll(/"([^"]*)"/g)].map((x) => x[1]).join('')
    assert.equal(sugerir.disabled, true)
    assert.equal(sugerir.title, frase, 'a mesma frase do servidor')

    assert.equal(m.campo().placeholder, 'Escreva a resposta… sai por loja.a@exemplo.test (Ctrl+Enter envia)')
    assert.doesNotMatch(fs.readFileSync(web('components/AtendimentoGarantiaResposta.vue'), 'utf8'), /sac@/i, 'nenhum endereço fixo')
    // A caixa vazia não envia.
    assert.equal(m.q(ENVIAR).disabled, true)
    await m.teclar({ ctrlKey: true })
    assert.equal(posts().length, 0)
    m.desmontar()
    // Sem o /resumo, sem microfone; sem poder responder, nada na tela nem no servidor.
    const s = await montar({ flags: null })
    assert.equal(s.q('[data-microfone]'), null)
    s.desmontar()
    const v = await montar({ canResponder: false })
    assert.equal(v.raiz.textContent, '')
    assert.deepEqual(chamadas, [])
    v.desmontar()
  }

  // ───────────────────────── antes da prévia: sem endereço e sem enviar
  {
    const m = await montar()
    prender = (c) => c.endsWith('/previa')
    m.props.conversaId = m.id + 'b'
    rotas[`GET /api/atendimento/email/conversas/${m.id}b/previa`] = { ...PREVIA, de: 'loja.b@exemplo.test' }
    rotas[`GET ${base(m.id + 'b')}/painel`] = { envio_foto: ENVIO }
    await tick()
    await m.escrever('Olá')
    assert.equal(m.campo().placeholder, 'Escreva a resposta… (Ctrl+Enter envia)', 'o endereço do outro caso não fica')
    assert.equal(m.q(ENVIAR).disabled, true)
    assert.match(m.q(ENVIAR).title, /ainda não carregou/)
    presas[0].soltar(); await tick()
    assert.match(m.campo().placeholder, /sai por loja\.b@/)
    assert.equal(m.q(ENVIAR).disabled, false)
    m.desmontar()
  }

  // ───────────────────────── sem anexo → /responder
  {
    const m = await montar()
    await m.escrever('  Olá, recebemos.  ')
    assert.equal(m.q('[data-contador]').textContent, '15/10.000')
    await m.teclar({})
    assert.equal(posts().length, 0, 'o Enter só quebra a linha')
    prender = (c) => c.startsWith('POST')
    m.q(ENVIAR).click(); m.q(ENVIAR).click()
    await m.teclar({ ctrlKey: true })
    assert.deepEqual(posts(), [{ chave: `POST ${base(m.id)}/responder`, body: { texto: 'Olá, recebemos.' } }], 'duplo clique manda uma vez')
    assert.equal(m.campo().disabled, true)
    const previas = gets('/previa')
    presas[0].soltar(); await tick()
    assert.equal(m.campo().value, '')
    assert.equal(m.campo().disabled, false)
    assert.equal(m.enviados(), 1)
    assert.deepEqual(toasts, [['info', E.AVISO_EMAIL_NA_FILA.titulo, E.AVISO_EMAIL_NA_FILA.texto]])
    assert.equal(gets('/previa'), previas + 1, 'as travas são relidas')
    for (const tecla of [{ ctrlKey: true }, { metaKey: true }]) {
      prender = () => false
      const antes = posts().length
      await m.escrever('de novo')
      await m.teclar(tecla)
      assert.equal(posts().length, antes + 1, JSON.stringify(tecla))
    }
    // Passou do limite: apagado, com o porquê.
    await m.escrever('x'.repeat(10_001))
    assert.equal(m.q('[data-contador]').textContent, '10.001/10.000')
    assert.equal(m.q(ENVIAR).disabled, true)
    assert.match(m.q(ENVIAR).title, /10\.000/)
    m.desmontar()
  }

  // ───────────────────────── as travas da prévia
  {
    const m = await montar({ previa: { bloqueios: [{ codigo: 'suspeito', texto: 'O Tuta marcou como suspeito.', confirmavel: false }] } })
    await m.escrever('Olá')
    assert.equal(m.q(ENVIAR).disabled, true)
    assert.equal(m.q(ENVIAR).title, 'O Tuta marcou como suspeito.')
    assert.equal(m.q('[data-anexar]').disabled, true)
    assert.equal(m.q('[data-anexar]').title, 'O Tuta marcou como suspeito.')
    await m.teclar({ ctrlKey: true })
    assert.equal(posts().length, 0)
    m.desmontar()
    // A confirmável: a caixinha "enviar mesmo assim" da prévia libera.
    const c = await montar({ previa: { bloqueios: [{ codigo: E.CODIGO_NAO_RESPONDE, texto: 'O endereço é "não responder".', confirmavel: true }] } })
    await c.escrever('Olá')
    assert.equal(c.q(ENVIAR).disabled, true)
    c.q('[data-email-nao-responde] input').click(); await tick()
    await c.clicar(ENVIAR)
    assert.deepEqual(posts()[0].body, { texto: 'Olá', confirmar_nao_responde: true })
    c.desmontar()
  }

  // ───────────────────────── as recusas que se confirmam perguntam, como na Caixa
  for (const [code, campo] of [[E.CODIGO_JA_RESPONDIDO, 'confirmar_nao_responde'], [E.CODIGO_PARA_FORA_DO_CHAMADO, 'confirmar_nao_responde'], ['conversa_mudou', 'confirmar']]) {
    for (const comAnexo of [false, true]) {
      const m = await montar()
      const rota = `POST ${base(m.id)}/${comAnexo ? 'foto' : 'responder'}`
      const valor = (op) => (comAnexo ? op.body.get(campo) === 'true' : op.body[campo] === true)
      rotas[rota] = (op) => (valor(op) ? NA_FILA : falha(409, code, 'a frase do servidor'))
      await m.escrever('Olá')
      if (comAnexo) await m.escolher(pdf('a.pdf'))
      respostas = [false]
      await m.clicar(ENVIAR)
      assert.equal(perguntas.length, 1)
      assert.match(perguntas[0], /Mandar o e-mail mesmo assim\?$/)
      assert.equal(posts().length, 1, 'disse não: nada mais sai')
      assert.equal(m.campo().value, 'Olá')
      assert.equal(m.anexos().length, comAnexo ? 1 : 0)
      assert.equal(m.enviados(), 0)
      respostas = [true]
      await m.clicar(ENVIAR)
      assert.equal(posts().length, 3)
      assert.equal(m.campo().value, '')
      assert.deepEqual(m.anexos(), [])
      assert.equal(m.enviados(), 1)
      m.desmontar()
    }
  }

  // ───────────────────────── o que não saiu fica na caixa, com a frase
  {
    const m = await montar()
    for (const [resposta, frase, relidos] of [
      [falha(409, 'envio_em_andamento', 'Há uma resposta sendo enviada.'), /Já tem uma resposta saindo/, 0],
      [falha(409, 'caixa_sem_envio', 'A frase que só o servidor sabe.'), /A frase que só o servidor sabe/, 0],
      [falha(502), /pode ter saído/, 1],
      [falha(0), /pode ter saído/, 2],
      [{ mensagem: { id: 'x', status: 'falhou', erro: 'sem caixa' } }, /NÃO saiu/, 2],
    ]) {
      rotas[`POST ${base(m.id)}/responder`] = resposta
      await m.escrever('Olá')
      await m.clicar(ENVIAR)
      assert.match(m.q('[data-erro-resposta]').textContent, frase)
      assert.equal(m.campo().value, 'Olá')
      assert.equal(m.campo().disabled, false)
      assert.equal(m.enviados(), relidos)
    }
    assert.equal(perguntas.length, 0)
    m.desmontar()
  }

  // ───────────────────────── com anexo → UM /foto, com o texto junto
  {
    const m = await montar()
    assert.equal(m.q('[data-seletor]').accept, ENVIO.tipos.join(','))
    assert.equal(m.q('[data-seletor]').multiple, true)
    await m.escolher(pdf('a.pdf'), new File(['x'], 'b.txt', { type: 'text/plain' }), new File(['x'], 'c.mp4', { type: 'video/mp4' }), pdf('grande.pdf', 1001))
    assert.deepEqual(m.anexos(), ['a.pdf'])
    const aviso = toasts.at(-1).join(' | ')
    for (const r of [/b\.txt: só dá para mandar foto/, /c\.mp4: Por e-mail o vídeo não sai/, /grande\.pdf: passa de/]) assert.match(aviso, r)
    await m.escolher(new File(['y'], 'foto.png', { type: 'image/png' }), pdf('d.pdf'), pdf('e.pdf'))
    assert.deepEqual(m.anexos(), ['a.pdf', 'foto.png', 'd.pdf'], 'o teto do painel')
    assert.equal(m.q('[data-anexar]').disabled, true)
    assert.match(m.q('[data-anexar]').title, /já há 3 anexos/)
    await m.clicar('[aria-label="tirar d.pdf"]')
    assert.equal(m.q('[data-anexar]').disabled, false)
    // Sem texto não sai.
    await m.clicar(ENVIAR)
    assert.equal(posts().length, 0)
    assert.equal(toasts.at(-1)[1], 'Nesta plataforma o anexo vai junto de um texto')
    await m.escrever('Segue o que pediu.')
    prender = (c) => c.startsWith('POST')
    m.q(ENVIAR).click(); m.q(ENVIAR).click(); await tick()
    assert.equal(posts().length, 1)
    assert.equal(posts()[0].chave, `POST ${base(m.id)}/foto`)
    const fd = posts()[0].body
    assert.deepEqual(fd.getAll('arquivo').map((f) => f.name), ['a.pdf', 'foto.png'])
    assert.equal(fd.get('legenda'), 'Segue o que pediu.')
    assert.deepEqual([...new Set(fd.keys())], ['arquivo', 'legenda'])
    presas[0].soltar(); await tick()
    assert.deepEqual(m.anexos(), [])
    assert.equal(m.campo().value, '')
    assert.equal(m.enviados(), 1)
    m.desmontar()
  }

  // ───────────────────────── sem poder anexar: apagado com o motivo, e o texto sai
  for (const [envio, frase] of [
    [{ pode: false, codigo: 'foto_nao_suportada_x', motivo: 'A frase do painel.' }, /A frase do painel/],
    [{ pode: false, codigo: 'envio_em_andamento', motivo: 'x' }, /Já tem uma resposta saindo/],
  ]) {
    const m = await montar({ envio })
    assert.equal(m.q('[data-anexar]').disabled, true)
    assert.match(m.q('[data-anexar]').title, frase)
    await m.clicar('[data-anexar-nf]')
    assert.equal(toasts.at(-1)[0], 'warning')
    assert.match(toasts.at(-1)[2], frase)
    assert.equal(gets('/nf'), 0)
    await m.escrever('Olá')
    await m.clicar(ENVIAR)
    assert.match(posts()[0].chave, /\/responder$/)
    m.desmontar()
  }
  {
    const m = await montar({ envio: { pode: false, codigo: E.CODIGO_JA_RESPONDIDO, motivo: 'já respondido' } })
    assert.equal(m.q('[data-anexar]').disabled, false, 'a confirmável pergunta no envio')
    m.desmontar()
  }

  // ───────────────────────── a NF
  {
    const m = await montar()
    nf = async () => ({ _data: new Blob(['%PDF'], { type: 'application/pdf' }), headers: new Headers({ 'x-nf-numero': '9597', 'x-nf-chave': '3526' }) })
    assert.match(m.q('[data-anexar-nf]').title, /NF nº 9596/)
    m.q('[data-anexar-nf]').click(); m.q('[data-anexar-nf]').click(); await tick()
    assert.equal(gets(`${m.id}/nf`), 1, 'duplo clique busca uma vez')
    assert.deepEqual(m.anexos(), ['NF_9597.pdf'], 'o número é o da NF que veio')
    assert.equal(m.campo().value, LEGENDA_NF, 'a frase da Caixa, só com a caixa vazia')
    assert.equal(m.q('[data-anexar-nf]').disabled, true)
    await m.escolher(pdf('a.pdf'))
    await m.clicar(ENVIAR)
    const fd = posts()[0].body
    assert.equal(fd.get('nf_chave'), '3526')
    assert.deepEqual(fd.getAll('arquivo').map((f) => f.name), ['NF_9597.pdf', 'a.pdf'])
    // O texto da pessoa fica.
    await m.escrever('Meu texto')
    await m.clicar('[data-anexar-nf]')
    assert.equal(m.campo().value, 'Meu texto')
    m.desmontar()

    const s = await montar({ envio: { nf_numero: null, nf_motivo: 'Este caso ainda não tem venda vinculada.' } })
    await s.clicar('[data-anexar-nf]')
    assert.deepEqual(toasts, [['warning', 'A NF deste pedido não está no DaVinci', 'Este caso ainda não tem venda vinculada.']])
    assert.equal(gets('/nf'), 0)
    // Vinculou a venda: relê o painel e a NF aparece.
    const antes = gets('/painel')
    rotas[`GET ${base(s.id)}/painel`] = { envio_foto: ENVIO }
    s.props.garantiaId = 501; await tick()
    assert.equal(gets('/painel'), antes + 1)
    nf = async () => { throw Object.assign(new Error('409'), { status: 409, data: new Blob([JSON.stringify({ detail: { code: 'nf_x', detail: 'O CPF do formulário não é o da NF.' } })]) }) }
    await s.clicar('[data-anexar-nf]')
    assert.deepEqual(toasts.at(-1), ['error', 'O CPF do formulário não é o da NF.'], 'a recusa com a frase do servidor')
    assert.deepEqual(s.anexos(), [])
    s.desmontar()
  }

  // ───────────────────────── troca rápida de caso, com a resposta atrasada
  {
    const m = await montar({ id: 'caso-a', outras: { 'caso-b': { previa: { de: 'loja.b@exemplo.test' }, envio: { nf_numero: null, nf_motivo: 'só do B' } } } })
    prender = (c) => c === `POST ${base('caso-a')}/responder`
    await m.escrever('para A')
    m.q(ENVIAR).click(); await tick()
    m.props.conversaId = 'caso-b'; await tick()
    assert.equal(m.campo().value, '', 'o texto do A não aparece no B')
    assert.equal(m.campo().disabled, false, 'o envio do A não prende o B')
    await m.escrever('para B')
    presas[0].soltar(); await tick()
    assert.equal(m.campo().value, 'para B', 'a resposta atrasada do A não limpa o B')
    assert.equal(m.enviados(), 0)
    assert.equal(toasts.at(-1)[1], E.AVISO_EMAIL_NA_FILA.titulo)
    await m.clicar(ENVIAR)
    assert.deepEqual(posts().map((x) => [x.chave, x.body.texto]), [[`POST ${base('caso-a')}/responder`, 'para A'], [`POST ${base('caso-b')}/responder`, 'para B']])
    // O erro do A aparece no A, com o texto dele.
    prender = (c) => c === `POST ${base('caso-a')}/responder`
    m.props.conversaId = 'caso-a'; await tick()
    assert.equal(m.campo().value, '')
    await m.escrever('A de novo')
    rotas[`POST ${base('caso-a')}/responder`] = falha(409, E.CODIGO_JA_RESPONDIDO, 'x')
    presas = []
    m.q(ENVIAR).click(); await tick()
    m.props.conversaId = 'caso-b'; await tick()
    presas[0].soltar(); await tick()
    assert.equal(perguntas.length, 0, 'não pergunta por cima de outro caso')
    assert.equal(m.q('[data-erro-resposta]'), null)
    assert.equal(toasts.at(-1)[0], 'error')
    m.props.conversaId = 'caso-a'; await tick()
    assert.ok(m.q('[data-erro-resposta]'))
    assert.equal(m.campo().value, 'A de novo')
    // O painel atrasado do A não vale para o B.
    prender = (c) => c === `GET ${base('caso-a')}/painel`
    presas = []
    m.props.versao++; await tick()
    m.props.conversaId = 'caso-b'; await tick()
    presas[0].soltar(); await tick()
    assert.equal(m.q('[data-anexar-nf]').title, 'só do B')
    // A NF que chega depois da troca não entra em caixa nenhuma.
    prender = () => false
    m.props.conversaId = 'caso-a'; await tick()
    let soltar
    nf = () => new Promise((r) => { soltar = () => r({ _data: new Blob(['%PDF']), headers: new Headers({ 'x-nf-chave': '1' }) }) })
    await m.clicar('[data-anexar-nf]')
    m.props.conversaId = 'caso-b'; await tick()
    soltar(); await tick()
    assert.deepEqual(m.anexos(), [])
    m.props.conversaId = 'caso-a'; await tick()
    assert.deepEqual(m.anexos(), [])
    m.props.conversaId = 'caso-b'; await tick()
    // Fechar o caso e voltar: o que estava escrito continua.
    await m.escrever('meio escrito')
    m.desmontar()
    const de_volta = await montar({ id: 'caso-b' })
    assert.equal(de_volta.campo().value, 'meio escrito')
    de_volta.desmontar()
  }

  // ───────────────────────── fechou o caso com o envio no ar: ao voltar, ele continua preso e sai uma vez
  {
    const m = await montar({ id: 'caso-c' })
    await m.escrever('uma vez só')
    prender = (c) => c.startsWith('POST')
    m.q(ENVIAR).click(); await tick()
    const [preso] = presas
    m.desmontar()
    const volta = await montar({ id: 'caso-c' })
    assert.equal(volta.campo().disabled, true)
    assert.equal(volta.q(ENVIAR).disabled, true)
    preso.soltar(); await tick()
    assert.equal(volta.campo().value, '')
    assert.equal(volta.campo().disabled, false)
    volta.desmontar()
  }

  // ───────────────────────── mais um e-mail no caso: a prévia é relida
  {
    const m = await montar()
    rotas[`GET /api/atendimento/email/conversas/${m.id}/previa`] = { ...PREVIA, de: 'loja.c@exemplo.test' }
    m.props.versao = 3; await tick()
    assert.match(m.campo().placeholder, /sai por loja\.c@/)
    m.desmontar()
  }

  // ───────────────────────── a cada 15 s: o que passa sozinho volta sem clicar em nada
  {
    const { setInterval: relogio } = globalThis
    const { now } = Date
    const tiques = []
    globalThis.setInterval = (f, ms) => { tiques.push([f, ms]); return 0 }
    const m = await montar({ previa: { bloqueios: [{ codigo: 'mac_desconectado', texto: 'A ponte está fora do ar.', confirmavel: false }] }, envio: { pode: false, codigo: 'mac_desconectado', motivo: 'x' } })
    globalThis.setInterval = relogio
    assert.deepEqual(tiques.map((x) => x[1]), [15_000])
    const passar = async () => { const t = Date.now() + 16_000; Date.now = () => t; tiques[0][0](); await tick() }
    rotas[`GET /api/atendimento/email/conversas/${m.id}/previa`] = PREVIA
    rotas[`GET ${base(m.id)}/painel`] = { envio_foto: ENVIO }
    await passar()
    assert.equal(m.q('[data-anexar]').disabled, false)
    const antes = chamadas.length
    await passar()
    assert.equal(chamadas.length, antes, 'sem nada travado, não pede de novo')
    // Enviou: enquanto o e-mail está na fila, confere; saiu dela, relê os e-mails do caso uma vez.
    await m.escrever('Olá')
    rotas[`GET ${base(m.id)}/painel`] = { envio_foto: { ...ENVIO, pode: false, codigo: 'envio_em_andamento', motivo: 'na fila' } }
    await m.clicar(ENVIAR)
    assert.equal(m.enviados(), 1)
    await passar()
    assert.equal(m.enviados(), 1)
    rotas[`GET ${base(m.id)}/painel`] = { envio_foto: ENVIO }
    await passar(); await passar()
    assert.equal(m.enviados(), 2)
    Date.now = now
    m.desmontar()
  }

  // ───────────────────────── o microfone escreve na caixa e não envia
  {
    globalThis.MediaRecorder = class {
      static isTypeSupported() { return true }
      constructor(stream) { Object.assign(this, { stream, state: 'inactive', mimeType: 'audio/webm' }) }
      start() { this.state = 'recording' }
      stop() { this.state = 'inactive'; this.ondataavailable({ data: new Blob(['som']) }); this.onstop() }
    }
    Object.defineProperty(globalThis.navigator, 'mediaDevices', { value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) }, configurable: true })
    const m = await montar()
    rotas['POST /api/atendimento/transcrever'] = { texto: 'fala ditada' }
    await m.escrever('Olá,')
    await m.clicar('[data-microfone]')
    assert.equal(m.q('[data-microfone]').title, 'Parar')
    await m.clicar('[data-microfone]')
    assert.equal(m.campo().value, 'Olá, fala ditada')
    assert.deepEqual(posts().map((x) => x.chave), ['POST /api/atendimento/transcrever'])
    m.desmontar()
  }

  // ───────────────────────── a Caixa não muda: ela não usa o `v-model:de`
  for (const arq of ['AtendimentoConversa.vue', 'AtendimentoAbaResposta.vue', 'GarantiaHistorico.vue']) {
    assert.doesNotMatch(fs.readFileSync(web(`components/${arq}`), 'utf8'), /v-model:de=/, arq)
  }
  console.log('ok — atendimento-garantia-resposta-m907')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
