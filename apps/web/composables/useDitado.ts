// O MICROFONE QUE ESCREVE (M-891/M-892, 14/12/2026), da Caixa do Atendimento e, desde a M-907
// (15/12/2026), da resposta por e-mail da aba Garantia. Saiu do AtendimentoConversa.vue sem mudar.
//
// O dono: "pegar o áudio e transformar ele em escrita, com um botão de microfone". Grava no
// navegador; ao Parar, o servidor transcreve (POST /api/atendimento/transcrever, que não guarda o
// áudio) e o texto entra onde está o cursor, sem trocar nem apagar nada. Nada é enviado sozinho.
// M-892: sem a chave da Groq, o mesmo botão usa o reconhecimento de voz do navegador (Chrome e
// Edge; o Firefox não tem, e fica sem o botão).
//
// Os watch daqui leem as opções na hora: chamar depois de tudo o que elas usam.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { useSpeechRecognition } from '@vueuse/core'
import { erroDaApi } from '~/components/AtendimentoPlataforma.vue'

export const LIMITE_DITADO_MS = 120_000

export type OpcoesDoDitado = {
  api: ReturnType<typeof useApi>['api']
  toasts: ReturnType<typeof useToasts>
  // Outra conversa: o que foi falado para a anterior vai fora.
  conversaId: () => string | null
  // Os do /resumo (`transcricao_disponivel`: o servidor transcreve); sem eles, sem botão.
  flags: () => Record<string, any> | null | undefined
  // A caixa aceita texto agora (fora o navegador não gravar nem reconhecer voz).
  podeDitar: () => boolean
  // Presa num envio: o texto espera e entra quando ela soltar.
  caixaPresa: () => boolean
  texto: Ref<string>
  caixa: Ref<HTMLTextAreaElement | null>
}

export function useDitado(o: OpcoesDoDitado) {
  const { api, toasts, texto, caixa } = o
  const ditado = ref<'parado' | 'gravando' | 'transcrevendo'>('parado')
  // Só no navegador (e só em https): no servidor não há como saber.
  const navegadorGrava = ref(false)
  onMounted(() => {
    navegadorGrava.value = typeof MediaRecorder !== 'undefined' && !!navigator.mediaDevices?.getUserMedia
  })
  const voz = useSpeechRecognition({ lang: 'pt-BR', continuous: true, interimResults: false })
  // Só depois do /resumo dizer se o servidor transcreve (`flags`).
  const modoDitado = computed<'servidor' | 'navegador' | null>(() => {
    const flags = o.flags()
    if (!flags) return null
    if (flags.transcricao_disponivel === true) return navegadorGrava.value ? 'servidor' : null
    return voz.isSupported.value ? 'navegador' : null
  })
  const mostraMicrofone = computed(() => o.podeDitar() && modoDitado.value !== null)
  // Muda a cada gravação e a cada descarte: o que chegar de uma vez anterior
  // (o microfone liberado tarde, a resposta do servidor) não entra em caixa nenhuma.
  let vezDoDitado = 0
  let pedindoMicrofone = false
  let gravador: MediaRecorder | null = null
  let fimDoDitado: ReturnType<typeof setTimeout> | null = null
  // O texto que chegou com a caixa presa num envio: entra quando ela soltar.
  let ditadoNaEspera: string | null = null

  function avisarMicrofone(erro: string) {
    if (erro === 'NotAllowedError' || erro === 'SecurityError') toasts.error('O microfone está bloqueado', 'Libere o microfone no cadeado, ao lado do endereço do site, e clique de novo.')
    else if (erro === 'NotFoundError' || erro === 'OverconstrainedError') toasts.error('Não achei um microfone', 'Ligue um microfone neste aparelho e clique de novo.')
    else toasts.error('Não consegui usar o microfone', 'Veja se outro programa está usando o microfone e clique de novo.')
  }
  function soltarMicrofone(som: MediaStream) {
    for (const faixa of som.getTracks()) faixa.stop()
  }
  function contarLimiteDoDitado() {
    fimDoDitado = setTimeout(() => {
      toasts.info('O microfone parou nos 2 minutos', 'O que você falou entra na caixa. Para continuar, clique no microfone de novo.')
      pararDitado()
    }, LIMITE_DITADO_MS)
  }
  async function gravarDitado() {
    const vez = ++vezDoDitado
    pedindoMicrofone = true
    let som: MediaStream
    try {
      som = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (e: any) {
      if (vez !== vezDoDitado) return
      pedindoMicrofone = false
      avisarMicrofone(e?.name || '')
      return
    }
    if (vez !== vezDoDitado) return soltarMicrofone(som)
    pedindoMicrofone = false
    try {
      // Chrome/Edge/Firefox gravam webm; o Safari, mp4.
      const tipo = ['audio/webm', 'audio/mp4', 'audio/ogg'].find((x) => MediaRecorder.isTypeSupported(x))
      const g = new MediaRecorder(som, { ...(tipo ? { mimeType: tipo } : {}), audioBitsPerSecond: 32_000 })
      const pedacos: Blob[] = []
      g.ondataavailable = (e) => { if (e.data?.size) pedacos.push(e.data) }
      // Também quando o microfone cai sozinho: vale o que foi gravado.
      g.onstop = () => {
        soltarMicrofone(som)
        if (vez !== vezDoDitado) return
        gravador = null
        void transcreverDitado(vez, new Blob(pedacos, { type: g.mimeType || tipo || 'audio/webm' }))
      }
      g.start()
      gravador = g
    } catch {
      soltarMicrofone(som)
      avisarMicrofone('')
      return
    }
    ditado.value = 'gravando'
    contarLimiteDoDitado()
  }
  async function transcreverDitado(vez: number, som: Blob) {
    if (fimDoDitado) clearTimeout(fimDoDitado)
    ditado.value = 'transcrevendo'
    if (!som.size) return porDitado('')
    const fd = new FormData()
    fd.append('audio', som, `ditado.${/mp4/.test(som.type) ? 'mp4' : /ogg/.test(som.type) ? 'ogg' : 'webm'}`)
    try {
      const r = await api<{ texto: string }>('/api/atendimento/transcrever', { method: 'POST', body: fd })
      if (vez === vezDoDitado) porDitado(r?.texto || '')
    } catch (e: any) {
      if (vez !== vezDoDitado) return
      ditado.value = 'parado'
      const er = erroDaApi(e, 'Não consegui transcrever o áudio')
      toasts.error(er.texto, er.motivos)
    }
  }
  // ── o reconhecimento de voz do navegador (M-892) ──
  // `vezDaVoz`: a vez que ele está ouvindo; 0 = livre. Só fica livre no evento
  // `end`, e ligar antes disso dá erro no navegador.
  let vezDaVoz = 0
  // O navegador que não avisa que parou (sem o `end`) é largado em 10 s.
  let esperaDaVoz: ReturnType<typeof setTimeout> | null = null
  let partesDaVoz: string[] = []
  let erroDaVoz = ''
  function ouvirNoNavegador() {
    if (vezDaVoz) return
    vezDaVoz = ++vezDoDitado
    partesDaVoz = []
    erroDaVoz = ''
    voz.start()
    ditado.value = 'gravando'
    contarLimiteDoDitado()
  }
  // Pela posição: o mesmo trecho entregue de novo não entra duas vezes.
  function aoOuvirVoz(e: any) {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) partesDaVoz[i] = e.results[i][0].transcript.trim()
    }
  }
  // O fim é o evento `end`, e não o `voz.isListening`: o `voz.stop()` põe o
  // `isListening` em falso na hora, e a última frase ainda está para chegar. O
  // `end` vem depois dela, e também quando o navegador para sozinho ou dá erro.
  function aoPararVoz() {
    const vez = vezDaVoz
    vezDaVoz = 0
    if (esperaDaVoz) clearTimeout(esperaDaVoz)
    esperaDaVoz = null
    if (vez !== vezDoDitado) return
    if (fimDoDitado) clearTimeout(fimDoDitado)
    const fala = partesDaVoz.filter(Boolean).join(' ')
    if (erroDaVoz === 'not-allowed' || erroDaVoz === 'service-not-allowed') avisarMicrofone('NotAllowedError')
    else if (erroDaVoz === 'audio-capture') avisarMicrofone('NotFoundError')
    else if (erroDaVoz && erroDaVoz !== 'no-speech') toasts.error('O reconhecimento de voz deste navegador não respondeu.')
    else return porDitado(fala)
    // Deu erro no meio: o que já tinha sido ouvido não se perde.
    if (fala) porDitado(fala)
    else ditado.value = 'parado'
  }
  onMounted(() => {
    voz.recognition?.addEventListener('result', aoOuvirVoz)
    voz.recognition?.addEventListener('error', (e: any) => { erroDaVoz = e.error })
    voz.recognition?.addEventListener('end', aoPararVoz)
  })
  // O texto ditado entra no cursor. Com um trecho selecionado, entra depois dele.
  function porDitado(t: string) {
    const fala = t.trim()
    if (fala && o.caixaPresa()) {
      ditadoNaEspera = fala
      return
    }
    ditadoNaEspera = null
    ditado.value = 'parado'
    if (!fala) {
      toasts.warning('Não ouvi fala no áudio.')
      return
    }
    const onde = caixa.value?.selectionEnd ?? texto.value.length
    const antes = texto.value.slice(0, onde)
    const depois = texto.value.slice(onde)
    // Só o espaço que falta para não colar na palavra vizinha.
    const parte = `${/\S$/.test(antes) ? ' ' : ''}${fala}${/^[^\s.,;:!?)]/.test(depois) ? ' ' : ''}`
    texto.value = antes + parte + depois
    nextTick(() => {
      // O texto chega depois do Parar: se a pessoa já escreve em outro campo (a busca),
      // o cursor fica lá — senão o resto iria para a resposta, e o Enter a enviaria.
      const foco = caixa.value?.ownerDocument?.activeElement
      if (foco && foco !== caixa.value && foco.matches('input, textarea, select, [contenteditable]')) return
      caixa.value?.focus()
      caixa.value?.setSelectionRange(onde + parte.length, onde + parte.length)
    })
  }
  // `descartar`: o que foi falado vai fora (trocou de conversa, a caixa sumiu).
  function pararDitado(descartar = false) {
    if (!descartar && ditado.value !== 'gravando') return
    if (fimDoDitado) clearTimeout(fimDoDitado)
    fimDoDitado = null
    if (descartar) {
      vezDoDitado++
      pedindoMicrofone = false
      ditadoNaEspera = null
    }
    ditado.value = descartar ? 'parado' : 'transcrevendo'
    if (vezDaVoz) {
      voz.stop()
      // Descartado, o navegador para de ouvir já (ao desmontar, o `voz.stop()`
      // sozinho não chega a ele). No Parar, espera a última frase até 10 s. Nos
      // dois, sem o `end` nesses 10 s, o microfone fica livre de novo.
      if (descartar) voz.recognition?.abort()
      esperaDaVoz ??= setTimeout(() => {
        voz.recognition?.abort()
        erroDaVoz = erroDaVoz || 'aborted'
        aoPararVoz()
      }, 10_000)
    }
    const g = gravador
    gravador = null
    if (!g) return
    if (g.state !== 'inactive') g.stop()
    soltarMicrofone(g.stream)
  }
  function alternarDitado() {
    if (ditado.value === 'gravando') return pararDitado()
    if (ditado.value !== 'parado' || pedindoMicrofone || o.caixaPresa()) return
    return modoDitado.value === 'navegador' ? ouvirNoNavegador() : gravarDitado()
  }
  watch(o.conversaId, () => pararDitado(true))
  watch(mostraMicrofone, (v) => { if (!v) pararDitado(true) })
  watch(o.caixaPresa, (v) => { if (!v && ditadoNaEspera) porDitado(ditadoNaEspera) })
  onBeforeUnmount(() => pararDitado(true))

  return { ditado, modoDitado, mostraMicrofone, alternarDitado, pararDitado }
}
