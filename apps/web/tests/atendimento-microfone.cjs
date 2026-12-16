// node tests/atendimento-microfone.cjs — o microfone que escreve (M-891 e M-892, 14/12/2026).
// O dono: "pegar o áudio e transformar ele em escrita, com um botão de microfone". Aqui roda o
// composables/useDitado.ts de verdade (M-907: saiu do AtendimentoConversa.vue) ligado pelo trecho
// do setup da Caixa, com gravador, microfone, relógio e API de mentira:
//  - quando o botão aparece;
//  - Parar: solta o microfone, manda o áudio e o texto entra no cursor, sem trocar nem apagar nada
//    (nem a sugestão intocada); nada é enviado ao comprador;
//  - a caixa presa num envio: o texto espera e entra quando ela soltar;
//  - o limite de 2 minutos, com aviso;
//  - trocar de conversa, a caixa sumir ou desmontar: solta o microfone e nada cai em outra caixa,
//    nem a resposta que chegar depois;
//  - o cursor não sai de outro campo em que a pessoa já escreve (a busca) quando o texto chega;
//  - os avisos de microfone bloqueado, sem microfone e recusa do servidor;
//  - M-892: sem a chave no servidor, o reconhecimento de voz do navegador — com o
//    `useSpeechRecognition` de verdade (@vueuse/core) sobre um navegador de mentira, porque o
//    `isListening` dele cai antes de a última frase chegar.
// O servidor (a rota e a Groq) está em apps/api/tests/test_atendimento_transcrever_m891.py; o botão
// desenhado, em atendimento-nao-precisa-rodape.cjs.
require('./requerer-til.cjs')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { useSpeechRecognition } = require('@vueuse/core')
const { parse } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => parse(fs.readFileSync(path.resolve(__dirname, rel), 'utf8')).descriptor
const setup = ler('../components/AtendimentoConversa.vue').scriptSetup.content
const P = (() => {
  const mod = { exports: {} }
  const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome) }) })
  new Function('require', 'module', 'exports', transpile(ler('../components/AtendimentoPlataforma.vue').script.content))(
    (n) => (n === 'lucide-vue-next' ? icones : require(n)), mod, mod.exports)
  return mod.exports
})()
const tique = () => new Promise((r) => setImmediate(r))

// O trecho da Caixa que liga o microfone às coisas dela; o resto é do composable.
const INI = 'const { ditado, mostraMicrofone, alternarDitado, pararDitado } = useDitado({'
const FIM = '// Reclamação do ML (28/10/2026)'
const a = setup.indexOf(INI)
const b = setup.indexOf(FIM, a + 1)
assert.ok(a > 0 && b > a, 'o microfone fica entre o balão do "Não precisa" e a reclamação do ML')
assert.ok(setup.lastIndexOf('watch(naoPrecisaComBalao,', a) > 0, 'depois do watch(naoPrecisaComBalao)')
assert.match(setup, /import \{ useDitado \} from '~\/composables\/useDitado'/)
assert.doesNotMatch(setup, /useSpeechRecognition|MediaRecorder|LIMITE_DITADO_MS/, 'a Caixa não tem outra cópia do microfone')
const ligacao = transpile(setup.slice(a, b))
const composable = transpile(fs.readFileSync(path.resolve(__dirname, '../composables/useDitado.ts'), 'utf8'))

function montar({
  flags = { transcricao_disponivel: true }, grava = true, texto = '', cursor = null, erroDoMicrofone = null,
  tipos = ['audio/webm'], canEdit = true, comVoz = false,
} = {}) {
  const props = Vue.reactive({ conversaId: 'c1', ativa: true, canEdit, flags })
  const g = {
    observacao: Vue.ref(false), podeDigitar: Vue.ref(true), modoCaixa: Vue.ref('responder'),
    respondePorOutra: Vue.ref(false), caixaPresa: Vue.ref(false), texto: Vue.ref(texto),
  }
  const campo = {
    selectionStart: cursor ?? texto.length, selectionEnd: cursor ?? texto.length, focos: 0,
    focus() { this.focos++ },
    setSelectionRange(i, f) { this.selectionStart = i; this.selectionEnd = f },
  }
  const avisos = []
  const pedidos = []
  const sons = []
  const gravadores = []
  const relogio = new Map()
  let n = 0
  const aoMontar = []
  const aoDesmontar = []
  class MediaRecorder {
    static isTypeSupported(t) { return tipos.includes(t) }
    constructor(som, opcoes) {
      Object.assign(this, { stream: som, opcoes, mimeType: opcoes.mimeType, state: 'inactive' })
      gravadores.push(this)
    }
    start() { this.state = 'recording' }
    // Como no navegador: o pedaço e o `stop` chegam depois, em outra tarefa.
    stop() {
      assert.notEqual(this.state, 'inactive', 'parar um gravador parado estoura no navegador')
      this.state = 'inactive'
      setImmediate(() => { this.ondataavailable?.({ data: new Blob(this.vazio ? [] : ['som']) }); this.onstop?.() })
    }
  }
  // O reconhecimento do navegador: estoura se ligar ligado; parar (ou abortar) entrega o fim
  // depois, em outra tarefa, com a última frase antes dele.
  const vozes = []
  class SpeechRecognition extends EventTarget {
    constructor() { super(); this.ligada = false; this.fila = []; this.finais = []; vozes.push(this) }
    emitir(tipo, dados = {}) {
      const e = Object.assign(new Event(tipo), dados)
      this[`on${tipo}`]?.(e)
      this.dispatchEvent(e)
    }
    start() {
      if (this.ligada) throw new Error('InvalidStateError')
      this.ligada = true
      this.finais = []
      this.emitir('start')
    }
    ouvir(...frases) {
      const resultIndex = this.finais.length
      this.finais.push(...frases.map(([transcript, isFinal = true]) => Object.assign([{ transcript }], { isFinal })))
      this.emitir('result', { resultIndex, results: this.finais })
    }
    terminar(erro) {
      if (!this.ligada) return
      for (const f of this.fila.splice(0)) this.ouvir(f)
      if (erro) this.emitir('error', { error: erro })
      this.ligada = false
      this.emitir('end')
    }
    stop() { this.paradas = (this.paradas || 0) + 1; if (this.ligada && !this.muda) setImmediate(() => this.terminar()) }
    abort() { this.abortada = true; this.fila = []; if (this.ligada && !this.muda) setImmediate(() => this.terminar('aborted')) }
  }
  const navigator = {
    mediaDevices: {
      getUserMedia: async (pede) => {
        assert.deepEqual(pede, { audio: true })
        if (navigator.espera) await navigator.espera
        if (erroDoMicrofone) throw Object.assign(new Error('x'), { name: erroDoMicrofone })
        const faixa = { parada: false, stop() { this.parada = true } }
        const som = { faixa, getTracks: () => [faixa] }
        sons.push(som)
        return som
      },
    },
  }
  // O que o composable importa e o navegador que ele vê.
  const pecas = {
    vue: { ...Vue, onMounted: (f) => aoMontar.push(f), onBeforeUnmount: (f) => aoDesmontar.push(f) },
    '@vueuse/core': {
      useSpeechRecognition: (o) => {
        assert.deepEqual(o, { lang: 'pt-BR', continuous: true, interimResults: false })
        return useSpeechRecognition({ ...o, window: comVoz ? { webkitSpeechRecognition: SpeechRecognition } : {} })
      },
    },
    '~/components/AtendimentoPlataforma.vue': { erroDaApi: P.erroDaApi },
  }
  const mod = { exports: {} }
  const doNavegador = {
    MediaRecorder: grava ? MediaRecorder : undefined, navigator,
    setTimeout: (f, ms) => { relogio.set(++n, { f, ms }); return n }, clearTimeout: (i) => relogio.delete(i),
  }
  new Function('require', 'module', 'exports', ...Object.keys(doNavegador), composable)(
    (nome) => pecas[nome], mod, mod.exports, ...Object.values(doNavegador))
  // A Caixa liga com o que é dela.
  let r
  const nomes = {
    ...g, props, caixa: Vue.ref(campo),
    toasts: {
      error: (t, l) => avisos.push(['erro', t, l]), warning: (t, l) => avisos.push(['aviso', t, l]),
      info: (t, l) => avisos.push(['info', t, l]), success: (t) => avisos.push(['ok', t]),
    },
    api: (url, opcoes) => new Promise((resolve, reject) => pedidos.push({ url, ...opcoes, responder: resolve, recusar: reject })),
    useDitado: (o) => { r = mod.exports.useDitado(o); return r },
  }
  const escopo = Vue.effectScope()
  const daCaixa = escopo.run(() => new Function(...Object.keys(nomes), `${ligacao}\nreturn { ditado, mostraMicrofone, alternarDitado, pararDitado }`)(...Object.values(nomes)))
  for (const [nome, v] of Object.entries(daCaixa)) assert.equal(v, r[nome], nome)
  for (const f of aoMontar) f()
  return {
    ...r, ...g, props, campo, avisos, pedidos, sons, gravadores, relogio, navigator, voz: vozes[0],
    desmontar: () => { for (const f of aoDesmontar) f(); escopo.stop() },
    async gravar() { r.alternarDitado(); await tique(); await Vue.nextTick() },
    async parar() { r.alternarDitado(); await tique(); await tique() },
    async responder(t) { pedidos.at(-1).responder({ texto: t }); await tique(); await Vue.nextTick() },
  }
}

;(async () => {
  // ───────────────────────── quando o botão aparece
  {
    const m = montar()
    assert.equal(m.mostraMicrofone.value, true)
    for (const [muda, volta, porque] of [
      [() => { m.modoCaixa.value = 'nota' }, () => { m.modoCaixa.value = 'responder' }, 'na Nota'],
      [() => { m.podeDigitar.value = false }, () => { m.podeDigitar.value = true }, 'com a resposta desabilitada'],
      [() => { m.observacao.value = true }, () => { m.observacao.value = false }, 'na observação'],
      [() => { m.respondePorOutra.value = true }, () => { m.respondePorOutra.value = false }, 'na aba de outra conversa'],
      [() => { m.props.ativa = false }, () => { m.props.ativa = true }, 'com a conversa escondida'],
    ]) {
      muda()
      assert.equal(m.mostraMicrofone.value, false, `some ${porque}`)
      volta()
      assert.equal(m.mostraMicrofone.value, true)
    }
    m.caixaPresa.value = true
    assert.equal(m.mostraMicrofone.value, true, 'no envio fica (apagado)')
    await m.gravar()
    assert.equal(m.ditado.value, 'parado', 'com a caixa presa não começa')
    assert.equal(montar({ canEdit: false }).mostraMicrofone.value, false, 'quem só lê não tem')
    assert.equal(montar({ grava: false }).mostraMicrofone.value, false, 'navegador que não grava')
    assert.equal(montar({ flags: null }).mostraMicrofone.value, false, 'antes do /resumo')
    assert.equal(montar({ flags: {} }).mostraMicrofone.value, false, 'API antiga')
  }

  // ───────────────────────── grava, Parar, e o texto entra no cursor
  {
    const m = montar({ texto: 'Olá, Ana.Obrigado!', cursor: 9 })
    await m.gravar()
    assert.equal(m.ditado.value, 'gravando')
    assert.equal(m.gravadores[0].opcoes.audioBitsPerSecond, 32000)
    assert.equal(m.sons[0].faixa.parada, false)
    assert.equal(m.texto.value, 'Olá, Ana.Obrigado!', 'nada entra enquanto fala')
    m.alternarDitado()
    assert.equal(m.ditado.value, 'transcrevendo')
    assert.equal(m.sons[0].faixa.parada, true, 'o Parar solta o microfone na hora')
    await tique(); await tique()
    assert.equal(m.pedidos.length, 1)
    assert.equal(m.pedidos[0].url, '/api/atendimento/transcrever')
    assert.equal(m.pedidos[0].method, 'POST')
    const arquivo = m.pedidos[0].body.get('audio')
    assert.equal(arquivo.name, 'ditado.webm')
    assert.ok(arquivo.size > 0)
    assert.deepEqual([...m.pedidos[0].body.keys()], ['audio'], 'só o áudio: nada do cliente nem da conversa')
    // Um clique a mais enquanto transcreve não começa outra gravação.
    await m.gravar()
    assert.equal(m.gravadores.length, 1)
    await m.responder(' Seu pedido saiu hoje. ')
    assert.equal(m.texto.value, 'Olá, Ana. Seu pedido saiu hoje. Obrigado!')
    assert.equal(m.ditado.value, 'parado')
    assert.equal(m.campo.focos, 1)
    assert.equal(m.campo.selectionEnd, 'Olá, Ana. Seu pedido saiu hoje. '.length, 'o cursor fica depois do que entrou')
    assert.equal(m.pedidos.length, 1, 'nada é enviado sozinho')
    assert.equal(m.relogio.size, 0, 'o relógio dos 2 minutos foi desligado')
    assert.deepEqual(m.avisos, [])
  }
  // Com um trecho selecionado: entra depois dele, sem trocar.
  {
    const m = montar({ texto: 'A entrega é amanhã' })
    m.campo.selectionStart = 2
    m.campo.selectionEnd = 9
    await m.gravar(); await m.parar(); await m.responder('do pedido')
    assert.equal(m.texto.value, 'A entrega do pedido é amanhã')
  }
  // Na frente de pontuação não sobra espaço; caixa vazia entra limpo.
  {
    const m = montar({ texto: 'Bom dia, tudo bem?', cursor: 7 })
    await m.gravar(); await m.parar(); await m.responder('Ana')
    assert.equal(m.texto.value, 'Bom dia Ana, tudo bem?')
    const v = montar()
    await v.gravar(); await v.parar(); await v.responder('Bom dia!')
    assert.equal(v.texto.value, 'Bom dia!')
  }
  // O texto chega depois do Parar. Se a pessoa já escreve em outro campo, o texto entra na resposta
  // e o cursor fica onde está (senão o resto iria para a resposta, e o Enter a enviaria ao cliente).
  for (const [onde, seletor, pula] of [
    ['na busca', 'input', false], ['noutra caixa de texto', 'textarea', false], ['numa lista', 'select', false],
    ['num editor', '[contenteditable]', false], ['no botão Parar', 'button', true], ['em lugar nenhum', 'body', true],
    ['na própria resposta', null, true],
  ]) {
    for (const comVoz of [false, true]) {
      const m = montar({ flags: { transcricao_disponivel: !comVoz }, comVoz, texto: 'Olá.' })
      m.campo.matches = () => true
      m.campo.ownerDocument = { activeElement: seletor ? { matches: (s) => s.split(',').some((x) => x.trim() === seletor) } : m.campo }
      await m.gravar()
      if (comVoz) m.voz.ouvir(['Saiu hoje.'])
      await m.parar()
      if (!comVoz) await m.responder('Saiu hoje.')
      await Vue.nextTick()
      assert.equal(m.texto.value, 'Olá. Saiu hoje.', `o texto entra com o cursor ${onde}`)
      assert.equal(m.campo.focos, pula ? 1 : 0, `o cursor ${onde}`)
      assert.equal(m.ditado.value, 'parado')
    }
  }
  // O Safari grava mp4: o nome do arquivo acompanha.
  {
    const m = montar({ tipos: ['audio/mp4'] })
    await m.gravar(); await m.parar()
    assert.equal(m.pedidos[0].body.get('audio').name, 'ditado.mp4')
  }

  // ───────────────────────── a caixa presa num envio
  {
    const m = montar({ texto: 'indo' })
    await m.gravar(); await m.parar()
    m.caixaPresa.value = true
    await m.responder('Mais uma coisa.')
    assert.equal(m.texto.value, 'indo', 'com a caixa presa nada entra')
    assert.equal(m.ditado.value, 'transcrevendo')
    // O envio saiu: a caixa esvazia e solta.
    m.texto.value = ''
    m.campo.selectionEnd = 0
    m.caixaPresa.value = false
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(m.texto.value, 'Mais uma coisa.')
    assert.equal(m.ditado.value, 'parado')
  }

  // ───────────────────────── 2 minutos
  {
    const m = montar()
    await m.gravar()
    assert.deepEqual([...m.relogio.values()].map((x) => x.ms), [120000])
    ;[...m.relogio.values()][0].f()
    await tique(); await tique()
    assert.match(m.avisos[0][1], /parou nos 2 minutos/)
    assert.equal(m.sons[0].faixa.parada, true)
    await m.responder('o que eu disse')
    assert.equal(m.texto.value, 'o que eu disse', 'o que foi falado entra igual')
  }
  // O microfone caiu sozinho (desligou o fone): vale o que foi gravado.
  {
    const m = montar()
    await m.gravar()
    m.gravadores[0].stop()
    await tique(); await tique()
    assert.equal(m.ditado.value, 'transcrevendo')
    await m.responder('até aqui')
    assert.equal(m.texto.value, 'até aqui')
    assert.equal(m.relogio.size, 0)
  }

  // ───────────────────────── descarte: nada cai em outra conversa
  const descartes = [
    ['trocar de conversa', (m) => { m.props.conversaId = 'c2'; m.texto.value = 'texto da outra' }, 'texto da outra'],
    ['ir para a Nota', (m) => { m.modoCaixa.value = 'nota' }, ''],
    ['abrir um e-mail na Caixa', (m) => { m.props.ativa = false }, ''],
    ['desmontar', (m) => m.desmontar(), ''],
  ]
  for (const [nome, faz, fica] of descartes) {
    const m = montar()
    await m.gravar()
    faz(m)
    await Vue.nextTick(); await tique(); await tique()
    assert.equal(m.sons[0].faixa.parada, true, `${nome}: solta o microfone`)
    assert.equal(m.ditado.value, 'parado', nome)
    assert.equal(m.pedidos.length, 0, `${nome}: o áudio nem vai ao servidor`)
    assert.equal(m.texto.value, fica, nome)
    assert.equal(m.relogio.size, 0, nome)
    assert.deepEqual(m.avisos, [], nome)
    // E com o áudio já no servidor: a resposta (ou o erro) que chega depois não faz nada.
    for (const fim of ['responder', 'recusar']) {
      const d = montar()
      await d.gravar(); await d.parar()
      faz(d)
      await Vue.nextTick()
      assert.equal(d.ditado.value, 'parado', nome)
      d.pedidos[0][fim](fim === 'responder' ? { texto: 'da conversa anterior' } : { status: 500 })
      await tique(); await Vue.nextTick()
      assert.equal(d.texto.value, fica, `${nome}: a resposta atrasada não entra`)
      assert.equal(d.campo.focos, 0, nome)
      assert.deepEqual(d.avisos, [], nome)
    }
  }
  // O texto que esperava a caixa soltar também vai fora.
  {
    const m = montar()
    await m.gravar(); await m.parar()
    m.caixaPresa.value = true
    await m.responder('da conversa anterior')
    m.props.conversaId = 'c2'
    m.caixaPresa.value = false
    await Vue.nextTick(); await Vue.nextTick()
    assert.equal(m.texto.value, '')
  }
  // Trocou de conversa com a pergunta do navegador na tela: o microfone liberado tarde é solto.
  {
    const m = montar()
    let libera
    m.navigator.espera = new Promise((r) => { libera = r })
    await m.gravar()
    m.alternarDitado()
    m.props.conversaId = 'c2'
    await Vue.nextTick()
    libera()
    await tique(); await tique()
    assert.equal(m.sons.length, 1, 'o clique repetido não pede de novo')
    assert.equal(m.sons[0].faixa.parada, true)
    assert.equal(m.gravadores.length, 0)
    assert.equal(m.ditado.value, 'parado')
    m.navigator.espera = null
    await m.gravar()
    assert.equal(m.ditado.value, 'gravando', 'na conversa nova o microfone funciona')
  }

  // ───────────────────────── avisos
  for (const [erro, titulo, linha] of [
    ['NotAllowedError', /microfone está bloqueado/, /cadeado/],
    ['NotFoundError', /Não achei um microfone/, /Ligue um microfone/],
    ['NotReadableError', /Não consegui usar o microfone/, /outro programa/],
  ]) {
    const m = montar({ erroDoMicrofone: erro, texto: 'fica' })
    await m.gravar(); await tique()
    assert.equal(m.avisos.length, 1, erro)
    assert.match(m.avisos[0][1], titulo)
    assert.match(m.avisos[0][2], linha)
    assert.equal(m.ditado.value, 'parado')
    assert.equal(m.texto.value, 'fica')
  }
  {
    const m = montar({ texto: 'fica' })
    await m.gravar(); await m.parar()
    m.pedidos[0].recusar({ status: 422, data: { detail: { code: 'audio_sem_fala', detail: 'Não ouvi fala no áudio.' } } })
    await tique()
    assert.deepEqual(m.avisos, [['erro', 'Não ouvi fala no áudio.', []]], 'a frase do servidor')
    assert.equal(m.ditado.value, 'parado')
    assert.equal(m.texto.value, 'fica')
    await m.gravar(); await m.parar()
    m.pedidos[1].recusar({})
    await tique()
    assert.equal(m.avisos[1][1], 'Não consegui transcrever o áudio')
  }
  // Nada gravado: nem vai ao servidor.
  {
    const m = montar()
    await m.gravar()
    m.gravadores[0].vazio = true
    await m.parar()
    assert.equal(m.pedidos.length, 0)
    assert.equal(m.avisos[0][1], 'Não ouvi fala no áudio.')
    assert.equal(m.ditado.value, 'parado')
  }

  // ═════════════════════════ M-892: a voz do navegador, sem a chave no servidor
  // ───────────────────────── qual dos dois
  for (const [flags, grava, comVoz, modo] of [
    [null, true, true, null],
    [{ transcricao_disponivel: true }, true, true, 'servidor'],
    [{ transcricao_disponivel: true }, true, false, 'servidor'],
    [{ transcricao_disponivel: true }, false, true, null],
    [{ transcricao_disponivel: false }, true, true, 'navegador'],
    [{ transcricao_disponivel: false }, false, true, 'navegador'],
    [{ transcricao_disponivel: false }, true, false, null],
    [{}, true, true, 'navegador'],
  ]) {
    const m = montar({ flags, grava, comVoz })
    const caso = JSON.stringify({ flags, grava, comVoz })
    assert.equal(m.modoDitado.value, modo, caso)
    assert.equal(m.mostraMicrofone.value, modo !== null, caso)
  }
  const semChave = { flags: { transcricao_disponivel: false }, comVoz: true }

  // ───────────────────────── fala, Parar, e as frases entram no cursor
  {
    const m = montar({ ...semChave, texto: 'Olá, Ana. Obrigado!', cursor: 9 })
    await m.gravar()
    assert.equal(m.ditado.value, 'gravando')
    assert.equal(m.voz.ligada, true)
    assert.equal(m.gravadores.length, 0, 'não grava o áudio')
    assert.deepEqual([...m.relogio.values()].map((x) => x.ms), [120000], 'o mesmo limite')
    m.voz.ouvir(['seu pedido'])
    m.voz.ouvir([' saiu', false])
    assert.equal(m.texto.value, 'Olá, Ana. Obrigado!', 'nada entra enquanto fala')
    // A última frase só chega depois do Parar.
    m.voz.finais.pop()
    m.voz.fila = [[' saiu hoje']]
    m.alternarDitado()
    await Vue.nextTick()
    assert.equal(m.ditado.value, 'transcrevendo', 'espera a última frase')
    assert.equal(m.texto.value, 'Olá, Ana. Obrigado!')
    await tique(); await tique(); await Vue.nextTick()
    assert.equal(m.texto.value, 'Olá, Ana. seu pedido saiu hoje Obrigado!')
    assert.equal(m.ditado.value, 'parado')
    assert.equal(m.campo.focos, 1)
    assert.equal(m.pedidos.length, 0, 'nada vai ao servidor, nada é enviado')
    assert.equal(m.relogio.size, 0)
    assert.deepEqual(m.avisos, [])
    // De novo, na mesma conversa: só o que for dito agora.
    await m.gravar()
    m.voz.ouvir(['até logo'])
    await m.parar()
    assert.equal(m.texto.value, 'Olá, Ana. seu pedido saiu hoje até logo Obrigado!')
  }
  // O navegador repete um trecho já entregue: entra uma vez.
  {
    const m = montar(semChave)
    await m.gravar()
    m.voz.ouvir(['bom dia'])
    m.voz.emitir('result', { resultIndex: 0, results: m.voz.finais })
    await m.parar()
    assert.equal(m.texto.value, 'bom dia')
  }
  // Parou sozinho (pausa longa): entra o que ouviu.
  {
    const m = montar(semChave)
    await m.gravar()
    m.voz.ouvir(['um momento'])
    m.voz.terminar()
    assert.equal(m.texto.value, 'um momento')
    assert.equal(m.ditado.value, 'parado')
    assert.equal(m.relogio.size, 0)
  }
  // 2 minutos, e nada ouvido.
  {
    const m = montar(semChave)
    await m.gravar()
    ;[...m.relogio.values()][0].f()
    await tique(); await tique()
    assert.match(m.avisos[0][1], /parou nos 2 minutos/)
    assert.equal(m.voz.ligada, false)
    assert.equal(m.avisos[1][1], 'Não ouvi fala no áudio.')
    assert.equal(m.ditado.value, 'parado')
  }

  // ───────────────────────── descarte
  for (const [nome, faz, fica] of descartes) {
    for (const parado of [false, true]) {
      const m = montar(semChave)
      await m.gravar()
      m.voz.ouvir(['da conversa anterior'])
      if (parado) {
        m.alternarDitado()
        assert.equal(m.ditado.value, 'transcrevendo')
      }
      faz(m)
      await Vue.nextTick()
      assert.equal(m.ditado.value, 'parado', nome)
      assert.equal(m.voz.abortada, true, `${nome}: o navegador para de ouvir`)
      await tique(); await tique(); await Vue.nextTick()
      assert.equal(m.voz.ligada, false, nome)
      assert.equal(m.texto.value, fica, `${nome}: nada entra`)
      assert.equal(m.campo.focos, 0, nome)
      assert.equal(m.relogio.size, 0, nome)
      assert.deepEqual(m.avisos, [], nome)
    }
  }
  // Na conversa nova, o microfone volta a funcionar (o navegador já largou a anterior).
  {
    const m = montar(semChave)
    await m.gravar()
    m.voz.ouvir(['da anterior'])
    m.props.conversaId = 'c2'
    await Vue.nextTick(); await tique(); await tique()
    await m.gravar()
    m.voz.ouvir(['da nova'])
    await m.parar()
    assert.equal(m.texto.value, 'da nova')
  }

  // O navegador não avisa que parou (sem o `end`): em 10 s a tela o larga, calada, e o microfone
  // volta a ligar sem o F5. Trocar de novo de conversa não adia nem repete a espera.
  for (const parado of [false, true]) {
    const m = montar(semChave)
    await m.gravar()
    m.voz.ouvir(['da anterior'])
    m.voz.muda = true
    if (parado) await m.parar()
    m.props.conversaId = 'c2'
    await Vue.nextTick(); await tique()
    m.props.conversaId = 'c3'
    await Vue.nextTick(); await tique()
    assert.equal(m.ditado.value, 'parado')
    assert.deepEqual([...m.relogio.values()].map((x) => x.ms), [10000], 'uma espera só')
    const [[id, espera]] = [...m.relogio]
    m.relogio.delete(id)
    espera.f()
    assert.deepEqual(m.avisos, [], 'descartado: nenhum aviso')
    assert.equal(m.texto.value, '', 'e nada entra')
    Object.assign(m.voz, { muda: false, ligada: false })
    await m.gravar()
    assert.equal(m.ditado.value, 'gravando', 'o microfone liga de novo')
    m.voz.ouvir(['da nova'])
    await m.parar()
    assert.equal(m.texto.value, 'da nova')
    assert.equal(m.relogio.size, 0)
  }

  // ───────────────────────── erros do navegador
  for (const [erro, aviso] of [
    ['not-allowed', /microfone está bloqueado/], ['service-not-allowed', /microfone está bloqueado/],
    ['audio-capture', /Não achei um microfone/], ['no-speech', /^Não ouvi fala no áudio\.$/],
    ['network', /^O reconhecimento de voz deste navegador não respondeu\.$/],
    ['language-not-supported', /^O reconhecimento de voz deste navegador não respondeu\.$/],
  ]) {
    const m = montar({ ...semChave, texto: 'fica' })
    await m.gravar()
    m.voz.terminar(erro)
    await Vue.nextTick()
    assert.equal(m.avisos.length, 1, erro)
    assert.match(m.avisos[0][1], aviso)
    assert.equal(m.ditado.value, 'parado', erro)
    assert.equal(m.texto.value, 'fica', erro)
    assert.equal(m.relogio.size, 0, erro)
  }
  // Caiu no meio: avisa, e o que já tinha ouvido entra.
  {
    const m = montar(semChave)
    await m.gravar()
    m.voz.ouvir(['metade'])
    m.voz.terminar('network')
    assert.match(m.avisos[0][1], /não respondeu/)
    assert.equal(m.texto.value, 'metade')
    assert.equal(m.ditado.value, 'parado')
  }
  // O navegador não respondeu ao Parar: em 10 s a tela desiste, sem ficar presa.
  {
    const m = montar(semChave)
    await m.gravar()
    m.voz.muda = true
    await m.parar()
    assert.equal(m.ditado.value, 'transcrevendo')
    assert.deepEqual([...m.relogio.values()].map((x) => x.ms), [10000])
    ;[...m.relogio.values()][0].f()
    assert.equal(m.ditado.value, 'parado')
    assert.match(m.avisos[0][1], /não respondeu/)
  }

  console.log('ok — atendimento-microfone')
})().catch((e) => { console.error(e); process.exit(1) })
