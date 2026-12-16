// node tests/atendimento-garantia-resposta-m907.cjs — M-907 (Prévia 162, 15/12/2026): a caixa de
// resposta por e-mail no pé da coluna do meio da aba Garantia (`AtendimentoGarantiaResposta.vue`),
// montada DE VERDADE com a prévia do e-mail (`AtendimentoEmailResposta.vue`) e o microfone
// (`useDitado.ts`) de verdade; só a API, o gravador e o `confirm` são falsos. O que garante:
//  - a ordem dos botões, o "Sugerir resposta" apagado com a frase do servidor, o contador 10.000 e o
//    "sai por {de}" da prévia (nunca um endereço fixo);
//  - sem anexo → /responder; com anexo → UM /foto, com todos os arquivos, a legenda e a `nf_chave`;
//  - as travas da prévia apagam o Enviar; as recusas confirmáveis perguntam, como na Caixa;
//  - os tipos e limites do painel; a NF pelo GET …/nf, e a frase do servidor quando não há;
//  - duplo clique, resposta atrasada e troca rápida de caso: nada sai duas vezes nem em outro caso;
//  - o que houve com a resposta depois da fila: falhou (volta com o texto e os arquivos), pode ter
//    saído, saiu (procura a cópia por 5 minutos), também ao reabrir o caso e depois de um F5;
//  - a última mensagem vista vai no envio, e a do próprio envio nunca vira "outra pessoa respondeu";
//  - o rascunho é de quem escreveu, e o Enviar fica fora do miolo que rola.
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
const pessoa = Vue.reactive({ id: 'pessoa-1' })
const auto = {
  useAuthStore: () => ({ user: pessoa }),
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
const L = requerer('~/lib/garantiaResposta')
const { LEGENDA_NF } = requerer('~/components/AtendimentoConversa.vue')

// ------------------------------------------------ o servidor falso
const PREVIA = { mail_message_id: 'mm-1', de: 'loja.a@exemplo.test', para: 'cliente@exemplo.test', formulario: false, assunto: 'Re: caso', assinatura: 'Equipe', citacao_cabeca: '', citacao: '', modo: 'real', pode_mexer: true, bloqueios: [], avisos: [], abrir_no_tuta: null }
const ENVIO = { pode: true, motivo: null, codigo: null, tipos: ['application/pdf', 'image/jpeg', 'image/png'], max_bytes: 1000, legenda_obrigatoria: true, legenda_permitida: true, max_anexos: 3, numa_mensagem: true, pdf: 'arquivo', nf_numero: '9596', nf_motivo: null, video: false, video_motivo: 'Por e-mail o vídeo não sai.' }
const NA_FILA = { mensagem: { id: 'm1', status: 'enviando', erro: null } }
const uuid = (i) => `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`
const fala = (i, o = {}) => ({ id: typeof i === 'number' ? uuid(i) : i, autor: 'cliente', status: 'recebida', erro: null, enviada_em: '2026-12-15T13:00:00Z', email: { tipo: 'recebido' }, ...o })
const nossa = (i, status, o = {}) => fala(i, { autor: 'loja', status, email: { tipo: 'resposta' }, ...o })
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
async function montar({ flags = { transcricao_disponivel: true }, canResponder = true, versao = 2, garantiaId = null, previa = {}, envio = {}, id = `conv-${++n}`, outras = {}, enviados = null, rotulo = '', mais = {} } = {}) {
  chamadas = []; presas = []; prender = () => false; toasts.length = 0; perguntas.length = 0; respostas = []
  rotas = {}
  const daConversa = (i, p = {}, e = {}) => {
    rotas[`GET /api/atendimento/email/conversas/${i}/previa`] = { ...PREVIA, ...p }
    rotas[`GET ${base(i)}/painel`] = { envio_foto: { ...ENVIO, ...e } }
    rotas[`GET ${base(i)}`] = { mensagens: [] }
    rotas[`POST ${base(i)}/responder`] = NA_FILA
    rotas[`POST ${base(i)}/foto`] = NA_FILA
  }
  daConversa(id, previa, envio)
  for (const [i, o] of Object.entries(outras)) daConversa(i, o.previa, o.envio)
  Object.assign(rotas, mais)
  const props = Vue.reactive({ conversaId: id, versao, flags, canResponder, garantiaId, enviados, ultimoEnviado: null, rotulo })
  let pedidos = 0
  const raiz = document.createElement('div')
  document.body.append(raiz)
  const app = Vue.createApp({ setup: () => () => Vue.h(R.default, { ...props, onEnviado: () => { pedidos++ } }) })
  app.component('Button', BOTAO)
  app.component('AtendimentoEmailResposta', E.default)
  app.config.warnHandler = (m) => { throw new Error(m) }
  app.mount(raiz)
  await tick()
  const q = (s) => raiz.querySelector(s)
  return {
    id, props, raiz, q, enviados: () => pedidos, desmontar: () => app.unmount(),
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
    const miolo = m.q('[data-resposta-miolo]')
    const blocos = [...miolo.children, ...[...m.q('[data-garantia-resposta]').children].filter((x) => x !== miolo)]
    const botoes = (el) => [...el.querySelectorAll('button')].map((b) => b.textContent.trim() || b.title)
    assert.match(blocos[0].textContent, /^Responder/)
    assert.deepEqual(botoes(blocos[0]), ['Anexar', 'NF'])
    assert.ok(blocos[1].matches('[data-email-previa]'), 'De/Para e travas entre a linha de cima e o texto')
    assert.ok(blocos[2].matches('[data-resposta-texto]'))
    assert.deepEqual(botoes(blocos.at(-1)), ['Sugerir resposta', 'Microfone', 'Enviar'])
    // Só o miolo rola: o Enviar e o microfone ficam fora dele, e a caixa fica presa ao pé do meio.
    assert.match(miolo.className, /\boverflow-y-auto\b/)
    assert.equal(miolo.contains(m.q(ENVIAR)) || miolo.contains(m.q('[data-microfone]')), false)
    assert.match(m.q('[data-garantia-resposta]').className, /\bsticky bottom-0\b.*max-h-\[calc\(100%-200px\)\]/)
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
    rotas[`GET ${base(m.id + 'b')}`] = { mensagens: [] }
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
    assert.deepEqual(toasts, [['info', E.AVISO_EMAIL_NA_FILA.titulo, L.NA_FILA_DO_EMAIL]])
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
      const releu = code === 'conversa_mudou' ? 1 : 0
      assert.equal(m.enviados(), releu, 'a resposta da outra pessoa entra na conversa')
      respostas = [true]
      await m.clicar(ENVIAR)
      assert.equal(posts().length, 3)
      assert.equal(m.campo().value, '')
      assert.deepEqual(m.anexos(), [])
      assert.equal(m.enviados(), releu + 1)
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
    const id = `conv-${++n}`
    const m = await montar({ id, mais: { [`GET ${base(id)}`]: { mensagens: [fala(1)] } }, previa: { bloqueios: [{ codigo: 'mac_desconectado', texto: 'A ponte está fora do ar.', confirmavel: false }] }, envio: { pode: false, codigo: 'mac_desconectado', motivo: 'x' } })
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
    // Enviou: enquanto o e-mail está na fila, confere; saiu dela, relê os e-mails do caso.
    await m.escrever('Olá')
    rotas[`GET ${base(m.id)}/painel`] = { envio_foto: { ...ENVIO, pode: false, codigo: 'envio_em_andamento', motivo: 'na fila' } }
    await m.clicar(ENVIAR)
    assert.equal(m.enviados(), 1)
    await passar()
    assert.equal(m.enviados(), 1)
    rotas[`GET ${base(m.id)}/painel`] = { envio_foto: ENVIO }
    rotas[`GET ${base(id)}`] = { mensagens: [fala(1), nossa('m1', 'enviada')] }
    await passar()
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

  // ───────────────────────── depois da fila: o que houve com a resposta
  const comRelogio = async (fazer) => {
    const { setInterval: relogio } = globalThis
    const { now } = Date
    let volta
    globalThis.setInterval = (f, ms) => { if (ms === 15_000) volta = f; return 0 }
    const passar = async (s = 16) => { const t = Date.now() + s * 1000; Date.now = () => t; volta(); await tick() }
    try { await fazer(passar) } finally { globalThis.setInterval = relogio; Date.now = now }
  }
  const NA_FILA_PAINEL = { envio_foto: { ...ENVIO, pode: false, codigo: 'envio_em_andamento', motivo: 'na fila' } }
  // Escreve, anexa e envia; devolve como a mensagem fica na conversa e tira a resposta da fila.
  async function enviarPelaFila(op = {}) {
    const m = await montar({ enviados: 1, ...op })
    rotas[`GET ${base(m.id)}`] = { mensagens: [fala(1)] }
    await m.escrever('Segue o laudo.')
    await m.escolher(pdf('laudo.pdf'))
    rotas[`GET ${base(m.id)}/painel`] = NA_FILA_PAINEL
    rotas[`GET ${base(m.id)}`] = { mensagens: [fala(1), nossa('m1', 'enviando')] }
    await m.clicar(ENVIAR)
    assert.equal(m.campo().value, '')
    assert.deepEqual(m.anexos(), [])
    const ficou = (status, o) => { rotas[`GET ${base(m.id)}/painel`] = { envio_foto: ENVIO }; rotas[`GET ${base(m.id)}`] = { mensagens: [fala(1), nossa('m1', status, o)] } }
    return { m, ficou }
  }
  const SEM_CAIXA = { erro: 'mail:falhou — o Mac não conseguiu enviar' }
  // Não saiu: o aviso vermelho com o motivo, e o texto e o arquivo de volta, prontos para sair.
  await comRelogio(async (passar) => {
    const { m, ficou } = await enviarPelaFila()
    await passar()
    assert.equal(m.q('[data-erro-resposta]'), null, 'na fila, nada a dizer')
    const previas = gets('/previa')
    ficou('falhou', SEM_CAIXA)
    await passar()
    assert.match(m.q('[data-erro-resposta]').textContent, /^O e-mail não saiu\s*O Mac não conseguiu enviar\./)
    assert.match(m.q('[data-erro-resposta]').className, /text-red-700/)
    assert.equal(m.campo().value, 'Segue o laudo.')
    assert.deepEqual(m.anexos(), ['laudo.pdf'])
    assert.equal(gets('/previa'), previas + 1, 'as travas de quando havia fila são relidas')
    const conversas = gets(base(m.id))
    await passar()
    assert.equal(gets(base(m.id)), conversas, 'contou uma vez e parou')
    rotas[`GET ${base(m.id)}`] = { mensagens: [fala(1), nossa('m1', 'enviando')] }
    await m.clicar(ENVIAR)
    assert.deepEqual(posts().at(-1).body.getAll('arquivo').map((f) => f.name), ['laudo.pdf'], 'o arquivo ainda sai')
    assert.equal(m.q('[data-erro-resposta]'), null)
    m.desmontar()
  })
  // A pessoa já escrevia outra coisa: nada passa por cima, e o que falhou volta quando ela pedir.
  await comRelogio(async (passar) => {
    const { m, ficou } = await enviarPelaFila()
    await m.escrever('Outro texto')
    ficou('falhou', SEM_CAIXA)
    await passar()
    assert.equal(m.campo().value, 'Outro texto')
    assert.deepEqual(m.anexos(), [])
    // Enviar o que está escrito (sai, é recusado ou a pessoa desiste) não apaga o que falhou.
    rotas[`POST ${base(m.id)}/responder`] = falha(409, 'loja_sem_email', 'A loja está sem e-mail.')
    await m.clicar(ENVIAR)
    assert.ok(m.q('[data-devolvido]'), 'recusado: continua guardado')
    rotas[`POST ${base(m.id)}/responder`] = { mensagem: { id: 'm2', status: 'enviando', erro: null } }
    rotas[`GET ${base(m.id)}`] = { mensagens: [fala(1), nossa('m1', 'falhou'), nossa('m2', 'enviada')] }
    await m.clicar(ENVIAR)
    assert.equal(m.campo().value, '')
    assert.ok(m.q('[data-devolvido]'), 'saiu: o outro continua guardado')
    // No X, pergunta antes de apagar.
    respostas = [false]
    await m.clicar('[aria-label="apagar o texto que não saiu"]')
    assert.ok(m.q('[data-devolvido]'))
    await m.escrever('Outro texto')
    await m.clicar('[data-trazer-de-volta]')
    assert.equal(m.q('[data-devolvido]'), null)
    assert.equal(m.campo().value, 'Outro texto\n\nSegue o laudo.')
    assert.deepEqual(m.anexos(), ['laudo.pdf'])
    assert.equal(m.q('[data-erro-resposta]'), null)
    m.desmontar()
  })
  // Pode ter saído: âmbar, sem devolver o texto (para não sair duas vezes). Marcado na Caixa, resolve.
  await comRelogio(async (passar) => {
    const { m, ficou } = await enviarPelaFila()
    ficou('revisar')
    await passar()
    assert.match(m.q('[data-aviso-saida="revisar"]').textContent.trim(), /^O e-mail pode ter saído\. Confira no Tuta e diga aqui:\s*Saiu\s*Não saiu$/)
    assert.equal(m.q('[data-aviso-saida] [aria-label="fechar o aviso"]'), null, 'só sai quando alguém disser')
    assert.equal(m.campo().value, '')
    assert.equal(m.q('[data-erro-resposta]'), null, 'um aviso só')
    m.desmontar()
    const volta = await montar({ id: m.id, enviados: 1, mais: { [`GET ${base(m.id)}`]: { mensagens: [fala(1), nossa('m1', 'falhou', { erro: null })] } } })
    assert.match(volta.q('[data-erro-resposta]').textContent, /O e-mail não saiu/)
    assert.equal(volta.campo().value, 'Segue o laudo.')
    volta.desmontar()
  })
  // Diz ali mesmo se saiu (a rota da Caixa). Não saiu: pergunta antes, e o texto e o arquivo voltam.
  for (const saiu of [true, false]) {
    await comRelogio(async (passar) => {
      const { m, ficou } = await enviarPelaFila()
      ficou('revisar')
      await passar()
      const rota = 'POST /api/atendimento/mensagens/m1/conferir'
      rotas[rota] = () => { ficou(saiu ? 'enviada' : 'falhou', { erro: null }); return {} }
      if (!saiu) {
        respostas = [false]
        await m.clicar('[data-nao-saiu]')
        assert.equal(chamadas.filter((x) => x.chave === rota).length, 0, 'disse não na pergunta')
        respostas = [true]
      }
      await m.clicar(saiu ? '[data-saiu]' : '[data-nao-saiu]')
      assert.deepEqual(chamadas.filter((x) => x.chave === rota).map((x) => x.body), [{ saiu }])
      assert.equal(m.q('[data-aviso-saida="revisar"]'), null)
      assert.equal(!!m.q('[data-aviso-saida="enviada"]'), saiu)
      assert.equal(m.campo().value, saiu ? '' : 'Segue o laudo.')
      assert.deepEqual(m.anexos(), saiu ? [] : ['laudo.pdf'])
      m.desmontar()
    })
  }
  // Passou para outro caso com a resposta na fila: a aba confere as outras caixas e avisa uma vez.
  await comRelogio(async () => {
    const { m, ficou } = await enviarPelaFila({ rotulo: 'US-26-0101 · Ana B.' })
    m.desmontar()
    const avisos = []
    const ler = async (id) => structuredClone(rotas[`GET ${base(id)}`].mensagens)
    const conferir = (menos, pessoaId = 'pessoa-1') => L.conferirOutrasCaixas(ler, pessoaId, menos, (rotulo, x) => avisos.push([rotulo, x.status]))
    await conferir('outro')
    ficou('falhou', SEM_CAIXA)
    await conferir(m.id)
    await conferir('outro', 'pessoa-2')
    assert.deepEqual(avisos, [], 'na fila, no caso aberto ou de outra pessoa: nada')
    assert.equal(L.seloDaResposta('pessoa-1', m.id), '')
    await conferir('outro'); await conferir('outro')
    assert.deepEqual(avisos, [['US-26-0101 · Ana B.', 'falhou']])
    assert.equal(L.seloDaResposta('pessoa-1', m.id), 'e-mail não saiu')
    assert.equal(L.seloDaResposta('pessoa-2', m.id), '')
    const volta = await montar({ id: m.id, enviados: 1 })
    assert.equal(volta.campo().value, 'Segue o laudo.')
    assert.deepEqual(volta.anexos(), ['laudo.pdf'])
    volta.desmontar()
  })
  // A resposta de um colega: na fila, saindo e sem a cópia, a tela diz, relê e não a conta como vista.
  await comRelogio(async (passar) => {
    const id = `conv-${++n}`
    const saiuAs = () => new Date(Date.now()).toISOString()
    const beto = (status, o = {}) => ({ mensagens: [fala(1), nossa(7, status, { autor_nome: 'Beto', ...o })] })
    const m = await montar({ id, enviados: 0, mais: { [`GET ${base(id)}/painel`]: NA_FILA_PAINEL, [`GET ${base(id)}`]: beto('enviando', { enviada_em: null }) } })
    const alheio = () => m.q('[data-aviso-alheio]')?.textContent.trim() ?? null
    assert.equal(alheio(), 'Beto respondeu: o e-mail está saindo.')
    const ate = m.enviados()
    rotas[`GET ${base(id)}/painel`] = { envio_foto: ENVIO }
    rotas[`GET ${base(id)}`] = beto('enviada', { enviada_em: saiuAs() })
    await passar(); await passar()
    assert.match(alheio(), /^Beto respondeu às \d\d:\d\d\. O e-mail aparece aqui em instantes\.$/)
    assert.ok(m.enviados() >= ate + 2, 'relê os e-mails até a cópia chegar')
    rotas[`POST ${base(id)}/responder`] = (op) => (op.body.confirmar ? NA_FILA : falha(409, 'conversa_mudou', 'Beto respondeu às 14:10.'))
    await m.escrever('Oi')
    respostas = [false]
    await m.clicar(ENVIAR)
    assert.equal(posts().at(-1).body.ultima_vista_id, uuid(1), 'a do Beto não foi vista')
    Object.assign(m.props, { versao: 3, enviados: 1, ultimoEnviado: saiuAs() }); await tick()
    assert.equal(alheio(), null, 'apareceu na conversa')
    await m.clicar(ENVIAR)
    assert.equal(posts().at(-1).body.ultima_vista_id, uuid(7))
    m.desmontar()
    // Se a do colega falha, avisa.
    const outro = `conv-${++n}`
    const o = await montar({ id: outro, enviados: 0, mais: { [`GET ${base(outro)}/painel`]: NA_FILA_PAINEL, [`GET ${base(outro)}`]: beto('enviando', { enviada_em: null }) } })
    rotas[`GET ${base(outro)}/painel`] = { envio_foto: ENVIO }
    rotas[`GET ${base(outro)}`] = beto('falhou', SEM_CAIXA)
    await passar()
    assert.match(o.q('[data-erro-resposta]').textContent, /A última resposta deste caso não saiu/)
    o.desmontar()
  })
  // Saiu: avisa e procura a cópia nos e-mails do caso a cada volta, até ela aparecer.
  await comRelogio(async (passar) => {
    const { m, ficou } = await enviarPelaFila()
    const ate = m.enviados()
    ficou('enviada', { enviada_em: '2026-12-15T17:16:00Z' })
    await passar()
    const aviso = () => m.q('[data-aviso-saida="enviada"]')?.textContent.trim() ?? null
    assert.equal(aviso(), 'O e-mail saiu às 14:16. Ele aparece aqui na conversa em instantes.')
    assert.equal(m.enviados(), ate + 1)
    await passar(); await passar()
    assert.equal(m.enviados(), ate + 3, 'continua procurando')
    m.props.versao = 3; await tick()
    assert.ok(aviso(), 'um e-mail do cliente não é a resposta')
    m.props.enviados = 2; await tick()
    assert.equal(aviso(), null, 'apareceu: o aviso dá lugar a ela')
    await passar()
    assert.equal(m.enviados(), ate + 3)
    m.desmontar()
  })
  // Sem a cópia em 5 minutos, para; fechou o caso, para na hora.
  await comRelogio(async (passar) => {
    const { m, ficou } = await enviarPelaFila()
    ficou('enviada')
    await passar()
    await passar(290)
    const ate = m.enviados()
    await passar(20)
    assert.match(m.q('[data-aviso-saida]').textContent, /A cópia ainda não chegou: clique em Atualizar daqui a pouco\./)
    const parou = m.enviados()
    assert.ok(parou - ate <= 1)
    await passar(); await passar()
    assert.equal(m.enviados(), parou)
    m.desmontar()
  })
  // Saiu da fila com o caso fechado: ao reabrir, a caixa conta.
  {
    const { m } = await enviarPelaFila()
    m.desmontar()
    const volta = await montar({ id: m.id, enviados: 1, mais: { [`GET ${base(m.id)}`]: { mensagens: [fala(1), nossa('m1', 'falhou', SEM_CAIXA)] } } })
    assert.match(volta.q('[data-erro-resposta]').textContent, /O Mac não conseguiu enviar/)
    assert.equal(volta.campo().value, 'Segue o laudo.')
    assert.deepEqual(volta.anexos(), ['laudo.pdf'])
    volta.desmontar()
  }
  // Depois de um F5 a caixa não lembra do envio: avisa da última resposta sem sucesso, uma vez.
  for (const [mensagens, frase] of [
    [[fala(1), nossa(2, 'falhou', SEM_CAIXA), fala(3)], /^A última resposta deste caso não saiu\s*O Mac não conseguiu enviar/],
    [[nossa(2, 'falhou', SEM_CAIXA), nossa(3, 'enviada')], null],
    [[fala(1), nossa(2, 'enviando')], null],
  ]) {
    const id = `conv-${++n}`
    const m = await montar({ id, mais: { [`GET ${base(id)}`]: { mensagens } } })
    if (!frase) assert.equal(m.q('[data-erro-resposta]'), null)
    else {
      assert.match(m.q('[data-erro-resposta]').textContent.trim(), frase)
      assert.equal(m.campo().value, '', 'o texto pode ser de um colega')
      await m.clicar('[aria-label="fechar o aviso"]')
      m.props.versao++; await tick()
      assert.equal(m.q('[data-erro-resposta]'), null)
    }
    m.desmontar()
  }

  // A que pode ter saído também volta depois do F5, com o texto para quem disser que não saiu.
  {
    const id = `conv-${++n}`
    const m = await montar({ id, mais: { [`GET ${base(id)}`]: { mensagens: [fala(1), nossa(2, 'revisar', { texto: 'O que eu mandei' })] } } })
    assert.ok(m.q('[data-aviso-saida="revisar"]'))
    rotas[`POST /api/atendimento/mensagens/${uuid(2)}/conferir`] = () => { rotas[`GET ${base(id)}`] = { mensagens: [fala(1), nossa(2, 'falhou', { erro: null })] }; return {} }
    respostas = [true]
    await m.clicar('[data-nao-saiu]')
    assert.equal(m.campo().value, 'O que eu mandei')
    m.desmontar()
  }

  // ───────────────────────── a última mensagem vista vai no envio
  {
    const id = `conv-${++n}`
    const m = await montar({ id, mais: { [`GET ${base(id)}`]: { mensagens: [fala(1), fala(2), fala('sem-uuid')] } } })
    // O colega respondeu depois da leitura: o servidor pergunta, e a pessoa decide.
    const recusa = (viu) => (viu === uuid(2) ? falha(409, 'conversa_mudou', 'Fulano respondeu às 14:10 enquanto você escrevia.') : { mensagem: { id: uuid(9), status: 'enviando', erro: null } })
    rotas[`POST ${base(id)}/responder`] = (op) => recusa(op.body.ultima_vista_id)
    rotas[`POST ${base(id)}/foto`] = (op) => recusa(op.body.get('ultima_vista_id'))
    await m.escrever('Olá')
    respostas = [false]
    await m.clicar(ENVIAR)
    assert.deepEqual(posts()[0].body, { texto: 'Olá', ultima_vista_id: uuid(2) })
    assert.equal(perguntas.length, 1)
    assert.equal(m.campo().value, 'Olá')
    await m.escolher(pdf('a.pdf'), pdf('b.pdf'))
    respostas = [false]
    await m.clicar(ENVIAR)
    assert.equal(posts()[1].body.get('ultima_vista_id'), uuid(2))
    // Mais um e-mail no caso: a conversa é relida junto. Vários anexos vão num e-mail só, sem pergunta.
    rotas[`GET ${base(id)}`] = { mensagens: [fala(1), fala(2), nossa(5, 'enviada')] }
    m.props.versao++; await tick()
    // A leitura que começou antes do envio e chega depois não volta atrás.
    prender = (c) => c === `GET ${base(id)}`
    presas = []
    m.props.versao++; await tick()
    await m.clicar(ENVIAR)
    assert.equal(posts().length, 3)
    assert.equal(posts()[2].body.get('ultima_vista_id'), uuid(5))
    assert.equal(posts()[2].body.getAll('arquivo').length, 2)
    prender = () => false
    for (const p of presas) p.soltar()
    await tick()
    // A próxima parte da própria resposta: nada de "outra pessoa respondeu".
    await m.escrever('Mais uma coisa')
    await m.clicar(ENVIAR)
    assert.equal(posts()[3].body.ultima_vista_id, uuid(9))
    assert.equal(perguntas.length, 2)
    m.desmontar()
  }

  // ───────────────────────── outra pessoa no mesmo navegador não recebe o rascunho
  {
    const m = await montar()
    await m.escrever('rascunho da primeira')
    await m.escolher(pdf('a.pdf'))
    m.desmontar()
    pessoa.id = 'pessoa-2'
    const outra = await montar({ id: m.id })
    assert.equal(outra.campo().value, '')
    assert.deepEqual(outra.anexos(), [])
    outra.desmontar()
    pessoa.id = 'pessoa-1'
    const volta = await montar({ id: m.id })
    assert.equal(volta.campo().value, 'rascunho da primeira')
    assert.deepEqual(volta.anexos(), ['a.pdf'])
    volta.desmontar()
  }

  // ───────────────────────── em janela baixa a prévia começa minimizada, sem mexer na escolha lembrada
  {
    const perguntou = []
    window.matchMedia = (q) => { perguntou.push(q); return { matches: true } }
    window.localStorage.setItem(E.RESPOSTA_ABERTA_KEY, '1')
    const m = await montar()
    const aberta = () => m.q('[data-email-previa-alternar]').getAttribute('aria-expanded')
    assert.deepEqual(perguntou, [R.JANELA_BAIXA])
    assert.equal(aberta(), 'false')
    await m.clicar('[data-email-previa-alternar]')
    assert.equal(aberta(), 'true')
    await m.clicar('[data-email-previa-alternar]')
    assert.equal(window.localStorage.getItem(E.RESPOSTA_ABERTA_KEY), '1')
    m.desmontar()
    window.matchMedia = () => ({ matches: false })
    const alta = await montar()
    assert.equal(alta.q('[data-email-previa-alternar]').getAttribute('aria-expanded'), 'true')
    alta.desmontar()
    delete window.matchMedia
  }

  // ───────────────────────── a Caixa não muda: ela não usa o `v-model:de`
  for (const arq of ['AtendimentoConversa.vue', 'AtendimentoAbaResposta.vue', 'GarantiaHistorico.vue']) {
    assert.doesNotMatch(fs.readFileSync(web(`components/${arq}`), 'utf8'), /v-model:de=|minimizada-em=/, arq)
  }
  console.log('ok — atendimento-garantia-resposta-m907')
  process.exit(0)
})().catch((e) => { console.error(e); process.exit(1) })
