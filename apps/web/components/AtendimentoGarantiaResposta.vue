<script lang="ts">
// A caixa de resposta por e-mail no pé da coluna do meio da aba Garantia (M-907, Prévia 162,
// 15/12/2026). A resposta sai pela conversa do caso, pelos caminhos da Caixa: /responder sem anexo e
// /foto com anexo (todos no mesmo e-mail, com o texto). Quem escreve é sempre uma pessoa: a IA não
// sugere nem manda e-mail. As travas são as da prévia (AtendimentoEmailResposta) e as do servidor.
import { reactive } from 'vue'
import type { Mensagem } from '~/components/AtendimentoPlataforma.vue'

// A mesma frase do servidor (MOTIVO_EMAIL_SO_PESSOA, services/atendimento/constantes.py).
export const MOTIVO_EMAIL_SO_PESSOA =
  'E-mail: a IA não sugere nem manda resposta de e-mail (nem a mensagem automática). Quem responde é uma pessoa, pela caixa de resposta desta conversa.'

// `nfChave`: a NF do botão "NF" (vai no `nf_chave` do /foto, como na Caixa).
export type AnexoDaResposta = { id: number; arquivo: File; previa: string; nfChave?: string }
// O que a pessoa mandou, até saber se saiu: o e-mail que falha volta com o texto e os arquivos.
type Guardado = { texto: string; anexos: AnexoDaResposta[] }
// A resposta que saiu da caixa. `id`: a mensagem na conversa. `antes`: quantos e-mails nossos o caso
// tinha na hora (null = a lista ainda não tinha sido lida). `desde`: quando soubemos que ela saiu.
type Saida = Guardado & { id: string; antes: number | null; estado: 'fila' | 'revisar' | 'enviada'; hora: string; desde: number }
type Caixa = {
  texto: string
  anexos: AnexoDaResposta[]
  enviando: boolean
  // `guardado`: o que falhou e não voltou sozinho, porque a pessoa já escrevia outra coisa.
  erro: { texto: string; motivos: string[]; guardado?: Guardado } | null
  saida: Saida | null
  // A última resposta sem sucesso que a caixa já contou: não conta duas vezes.
  avisada: string | null
}

// Uma caixa por pessoa e conversa, fora do componente: trocar de caso ou voltar à lista não perde o
// que foi escrito, o envio que ainda está no ar continua preso ao caso dele, e quem entra depois no
// mesmo navegador não recebe o rascunho do outro.
const caixas = new Map<string, Caixa>()
export function caixaDaConversa(pessoa: string | number | null | undefined, id: string): Caixa {
  const chave = `${pessoa ?? ''}:${id}`
  let c = caixas.get(chave)
  if (!c) caixas.set(chave, (c = reactive<Caixa>({ texto: '', anexos: [], enviando: false, erro: null, saida: null, avisada: null })))
  return c
}

export const NAO_SAIU = 'O e-mail não saiu'
export const PODE_TER_SAIDO = 'Pode ter saído. Confira no Tuta antes de mandar de novo.'
export const NA_FILA_DO_EMAIL = 'A resposta ficou salva. Esta caixa avisa quando ela sair, ou se não sair.'
// A cópia do enviado chega pelo Mac em até 2 minutos; depois deste tempo a tela para de procurar.
export const PROCURA_A_COPIA_MS = 5 * 60_000
// Só id de mensagem do banco: outro formato o servidor recusa (o mesmo da Caixa).
const RE_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export function ultimaVista(mensagens: { id: string }[] | null | undefined): string | null {
  return [...(mensagens ?? [])].reverse().find((m) => RE_UUID.test(m.id))?.id ?? null
}
// A última fala da loja na conversa, se foi um e-mail que não saiu ou que pode ter saído.
export function semSucesso(mensagens: Mensagem[] | null | undefined): Mensagem | null {
  const ultima = [...(mensagens ?? [])].reverse().find((m) => m.autor === 'loja')
  return ultima?.email?.tipo === 'resposta' && ['falhou', 'revisar'].includes(ultima.status) ? ultima : null
}
// Janela baixa: a prévia "Resposta por e-mail" começa minimizada, para o texto e o Enviar caberem.
export const JANELA_BAIXA = '(max-height: 599px), (max-width: 1023px) and (max-height: 799px)'
let seqAnexo = 0
</script>

<script setup lang="ts">
import { CheckCheck, FileText, ImagePlus, Loader2, Mic, Sparkles, TriangleAlert, X } from 'lucide-vue-next'
import { LEGENDA_NF, escolherAnexos, opcoesDeVideo, tituloDaNf } from '~/components/AtendimentoConversa.vue'
import { AVISO_EMAIL_NA_FILA, CODIGOS_CONFIRMAVEIS, LIMITE_RESPOSTA_EMAIL, corpoDoEmail } from '~/components/AtendimentoEmailResposta.vue'
import type { EnvioFoto, Painel } from '~/components/AtendimentoPedido.vue'
import { ERROS, erroDaApi, erroDoBalao, erroEnvioLegivel, statusDoErro, tamanhoDoEnvio, usePollingVisivel, type Flags } from '~/components/AtendimentoPlataforma.vue'
import { useDitado } from '~/composables/useDitado'
import { tamanhoLegivel } from '~/lib/garantias'

const props = defineProps<{
  // A conversa do caso (`conversa_id` do item, M-898): é por ela que a resposta sai.
  conversaId: string
  // O nº de e-mails do caso: mudou, a prévia (De/Para) e a conversa são relidas.
  versao: number
  // Quantos e-mails nossos para o cliente o caso já mostra; null = a lista ainda não foi lida.
  enviados?: number | null
  flags: Flags | null
  canResponder: boolean
  // Mudou (Vincular venda): relê o painel, para a NF da venda aparecer.
  garantiaId: number | null
}>()
const emit = defineEmits<{ (e: 'enviado'): void }>()

const { api } = useApi()
const auth = useAuthStore()
const toasts = useToasts()

const c = computed(() => caixaDaConversa(auth.user?.id, props.conversaId))
const texto = computed({ get: () => c.value.texto, set: (t) => { c.value.texto = t } })
const campo = ref<HTMLTextAreaElement | null>(null)
let montada = true
onBeforeUnmount(() => { montada = false })
const aberta = (id: string) => montada && props.conversaId === id
const rota = (id: string) => `/api/atendimento/conversas/${encodeURIComponent(id)}`

// ─── como vai sair (De, Para, assinatura e travas) ──────────────────────────
const previa = ref<{ revalidar: (soPonte: boolean) => Promise<void> } | null>(null)
const confirmou = ref(false)
const trava = ref<string | null>(null)
const de = ref<string | null>(null)
const dica = computed(() => `Escreva a resposta…${de.value ? ` sai por ${de.value}` : ''} (Ctrl+Enter envia)`)

// ─── o painel da conversa: os limites do anexo e a NF ───────────────────────
const NA_FILA = 'envio_em_andamento'
const envio = ref<EnvioFoto | null>(null)
const lendoPainel = ref(false)
let vez = 0
async function lerPainel() {
  if (!props.canResponder) return
  const v = ++vez
  lendoPainel.value = true
  try {
    const p = await api<Painel>(`${rota(props.conversaId)}/painel`)
    if (v !== vez) return
    envio.value = p?.envio_foto ?? null
    // Fora da fila, o que houve com a resposta está na mensagem dela.
    if (envio.value?.codigo !== NA_FILA) void conferirSaida()
  } catch {
    // Sem o painel, o anexo fica apagado e diz por quê; o texto sai do mesmo jeito.
  } finally {
    if (v === vez) lendoPainel.value = false
  }
}
watch(() => props.conversaId, () => { envio.value = null })
watch(() => [props.conversaId, props.garantiaId, props.versao, props.canResponder], () => { void lerPainel() }, { immediate: true })
// O que passa sozinho (a ponte do e-mail fora do ar, a resposta anterior ainda saindo), como na Caixa.
const PASSAGEIRAS = new Set(['mac_desconectado', NA_FILA])
usePollingVisivel(async () => {
  if (c.value.enviando) return
  agora.value = Date.now()
  // Saiu e a cópia ainda não chegou: procura nos e-mails do caso, por alguns minutos.
  if (procurando.value) emit('enviado')
  await Promise.all([
    previa.value?.revalidar(true),
    !vista.value && props.canResponder ? lerVista() : undefined,
    !lendoPainel.value && (!envio.value || PASSAGEIRAS.has(envio.value.codigo || '') || c.value.saida?.estado === 'fila') ? lerPainel() : undefined,
  ])
}, 15_000)

// ─── a conversa: a última mensagem vista e o que houve com a resposta enviada ──
// `vista` vai no envio (`ultima_vista_id`): se outra pessoa respondeu depois dela, o servidor
// pergunta (`conversa_mudou`). É a da leitura feita junto com os e-mails que a pessoa vê.
const vista = ref<string | null>(null)
const agora = ref(Date.now())
let vezVista = 0
const lerMensagens = async (id: string) => (await api<{ mensagens: Mensagem[] }>(rota(id)))?.mensagens ?? []
async function lerVista() {
  const id = props.conversaId
  const v = ++vezVista
  try {
    const ms = await lerMensagens(id)
    if (v !== vezVista || !aberta(id)) return
    vista.value = ultimaVista(ms)
    // Depois de um F5 a caixa não lembra do envio: a última resposta sem sucesso ainda é avisada.
    const m = c.value.saida ? null : semSucesso(ms)
    if (!m || c.value.avisada === m.id || c.value.erro) return
    c.value.avisada = m.id
    c.value.erro = m.status === 'revisar'
      ? { texto: 'A última resposta deste caso pode ter saído. Confira no Tuta antes de mandar de novo.', motivos: [] }
      : { texto: 'A última resposta deste caso não saiu', motivos: [motivoDe(m)] }
  } catch {
    // Sem a leitura, o envio segue sem a pergunta, e a próxima volta tenta de novo.
  }
}
watch(() => props.conversaId, () => { vista.value = null })
// Antes da lista de e-mails não há o que a pessoa tenha visto.
watch(() => [props.conversaId, props.versao, props.canResponder, props.enviados == null], () => {
  if (props.canResponder && (props.versao || props.enviados != null)) void lerVista()
}, { immediate: true })

// O motivo do servidor, sem repetir o "O e-mail não saiu" do título.
const motivoDe = (m: Mensagem) => erroDoBalao(m).replace(/^O e-mail não saiu: ./, (x) => x.slice(-1).toLocaleUpperCase('pt-BR'))
// O e-mail que falhou volta para a caixa. O que a pessoa já escreveu de novo fica em cima.
function devolver(cx: Caixa, g: Guardado) {
  cx.texto = cx.texto.trim() ? `${cx.texto.trimEnd()}\n\n${g.texto}` : g.texto
  const cabem = Math.max(0, (envio.value?.max_anexos ?? Infinity) - cx.anexos.length)
  cx.anexos.push(...g.anexos.slice(0, cabem))
  soltar(g.anexos.slice(cabem))
}
function soltar(anexos: AnexoDaResposta[]) {
  for (const a of anexos) URL.revokeObjectURL(a.previa)
}
function trazerDeVolta() {
  const g = c.value.erro?.guardado
  if (!g || c.value.enviando) return
  c.value.erro = null
  devolver(c.value, g)
}
function fecharErro(cx: Caixa) {
  soltar(cx.erro?.guardado?.anexos ?? [])
  cx.erro = null
}
function fecharAviso(cx: Caixa) {
  soltar(cx.saida?.anexos ?? [])
  cx.saida = null
}
async function conferirSaida() {
  const id = props.conversaId
  const minha = c.value
  const s = minha.saida
  if (!s || s.estado === 'enviada') return
  let m: Mensagem | undefined
  try {
    m = (await lerMensagens(id)).find((x) => x.id === s.id)
  } catch {
    return
  }
  if (!m || minha.saida?.id !== s.id || m.status === 'enviando') return
  const saiuDaFila = minha.saida.estado === 'fila'
  if (m.status === 'falhou') {
    const guardado = { texto: s.texto, anexos: s.anexos }
    const vazia = !minha.texto.trim() && !minha.anexos.length
    minha.saida = null
    minha.avisada = m.id
    fecharErro(minha)
    minha.erro = { texto: NAO_SAIU, motivos: [motivoDe(m)], ...(vazia ? {} : { guardado }) }
    if (vazia) devolver(minha, guardado)
  } else if (m.status === 'revisar') {
    minha.avisada = m.id
    minha.saida.estado = 'revisar'
  } else {
    soltar(s.anexos)
    Object.assign(minha.saida, { anexos: [], estado: 'enviada', hora: horaDe(m.enviada_em), desde: Date.now() })
    agora.value = Date.now()
  }
  if (!aberta(id)) return
  if (m.status !== 'falhou') emit('enviado')
  // As travas da prévia ainda são as de quando havia uma resposta na fila.
  if (saiuDaFila) void previa.value?.revalidar(false)
}
function horaDe(instante: string | null): string {
  const d = new Date(instante || Date.now())
  return new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' }).format(d)
}
// A resposta apareceu nos e-mails do caso: o aviso dá lugar a ela.
watch(() => [props.enviados, c.value.saida?.estado], () => {
  const s = c.value.saida
  if (!s || props.enviados == null) return
  if (s.antes === null) s.antes = props.enviados
  else if (s.estado === 'enviada' && props.enviados > s.antes) c.value.saida = null
}, { immediate: true })
const procurando = computed(() => c.value.saida?.estado === 'enviada' && agora.value - c.value.saida.desde < PROCURA_A_COPIA_MS)
const avisoDaSaida = computed(() => {
  const s = c.value.saida
  if (s?.estado === 'revisar') return PODE_TER_SAIDO
  if (s?.estado !== 'enviada') return ''
  return `O e-mail saiu às ${s.hora}. ${procurando.value ? 'Ele aparece aqui na conversa em instantes.' : 'A cópia ainda não chegou: clique em Atualizar daqui a pouco.'}`
})
// O aviso é o último do miolo, que rola: ele aparece sem a pessoa procurar.
const miolo = ref<HTMLElement | null>(null)
watch(() => [c.value.erro, avisoDaSaida.value], ([erro, aviso]) => {
  if (erro || aviso) void nextTick(() => { if (miolo.value) miolo.value.scrollTop = miolo.value.scrollHeight })
}, { immediate: true })

// ─── anexos ─────────────────────────────────────────────────────────────────
const semAnexo = computed(() => {
  const ef = envio.value
  if (!ef) return lendoPainel.value ? 'Conferindo se o anexo pode sair…' : 'Não consegui conferir se o anexo pode sair agora.'
  if (trava.value) return trava.value
  if (ef.pode || CODIGOS_CONFIRMAVEIS.has(ef.codigo || '')) return ''
  return ERROS[ef.codigo || ''] || ef.motivo || 'O anexo não pode sair por aqui agora.'
})
const maximo = computed(() => envio.value?.max_anexos || 1)
const cheio = computed(() => c.value.anexos.length >= maximo.value)
const temNf = computed(() => c.value.anexos.some((a) => a.nfChave))
const tituloAnexar = computed(() => {
  if (semAnexo.value) return semAnexo.value
  if (cheio.value) return `já há ${maximo.value} ${maximo.value > 1 ? 'anexos' : 'anexo'} (o máximo) — envie ou tire um`
  return `anexar foto (JPG ou PNG) ou PDF para mandar ao cliente — até ${maximo.value}, no mesmo e-mail`
})
const seletor = ref<HTMLInputElement | null>(null)
function anexar(cx: Caixa, arquivo: File, nfChave?: string) {
  cx.anexos.push({ id: ++seqAnexo, arquivo, previa: URL.createObjectURL(arquivo), nfChave })
}
function aoEscolher(ev: Event) {
  const alvo = ev.target as HTMLInputElement
  const novos = Array.from(alvo.files || [])
  alvo.value = ''
  const ef = envio.value
  if (!novos.length || !ef || semAnexo.value || c.value.enviando) return
  const { aceitos, recusas } = escolherAnexos(c.value.anexos, novos, { max: maximo.value, maxBytes: ef.max_bytes, tipos: ef.tipos, video: opcoesDeVideo(ef) })
  if (recusas.length) toasts.error(recusas.length === 1 ? recusas[0] : 'Alguns arquivos não entraram', recusas.length === 1 ? undefined : recusas)
  for (const f of aceitos) anexar(c.value, f)
}
function tirar(cx: Caixa, a: AnexoDaResposta) {
  URL.revokeObjectURL(a.previa)
  cx.anexos = cx.anexos.filter((x) => x.id !== a.id)
}

// A NF do caso: o mesmo caminho da Caixa. Quem acha a NF é o servidor (M-906).
const lendoNf = ref(false)
async function anexarNf() {
  const ef = envio.value
  if (lendoNf.value || c.value.enviando) return
  if (!ef) return toasts.warning(lendoPainel.value ? 'Ainda conferindo a conversa' : 'Não consegui conferir a conversa agora', 'Tente de novo em instantes.')
  if (semAnexo.value) return toasts.warning('A NF não sai pelo DaVinci nesta conversa', semAnexo.value)
  if (!ef.nf_numero && ef.nf_motivo) return toasts.warning('A NF deste pedido não está no DaVinci', ef.nf_motivo)
  const id = props.conversaId
  const minha = c.value
  lendoNf.value = true
  try {
    // `.raw`: o número e a chave vêm da NF que o servidor escolheu AGORA.
    const r = await $fetch.raw<Blob>(`${rota(id)}/nf`, { credentials: 'include', responseType: 'blob' })
    if (!aberta(id) || cheio.value || temNf.value || !r._data) return
    const numero = r.headers.get('x-nf-numero') || ef.nf_numero
    anexar(minha, new File([r._data], numero ? `NF_${numero}.pdf` : 'NF.pdf', { type: 'application/pdf' }), r.headers.get('x-nf-chave') || undefined)
    if (!minha.texto.trim()) minha.texto = LEGENDA_NF
  } catch (e: any) {
    // O erro veio como Blob (responseType): lê o JSON para a frase do servidor.
    let dados = e?.data
    if (dados instanceof Blob) {
      try { dados = JSON.parse(await dados.text()) } catch { dados = null }
    }
    const er = erroDaApi({ data: dados, status: statusDoErro(e) }, 'Não consegui buscar a NF do pedido')
    toasts.error(er.texto, er.motivos)
  } finally {
    lendoNf.value = false
  }
}

// ─── enviar ─────────────────────────────────────────────────────────────────
const tamanho = computed(() => tamanhoDoEnvio(texto.value, 'site'))
const acima = computed(() => tamanho.value > LIMITE_RESPOSTA_EMAIL)
const semEnvio = computed(() => {
  if (trava.value === null) return 'a prévia do e-mail ainda não carregou'
  if (trava.value) return trava.value
  if (c.value.anexos.length && semAnexo.value) return semAnexo.value
  return acima.value ? `o texto passa de ${LIMITE_RESPOSTA_EMAIL.toLocaleString('pt-BR')} caracteres` : ''
})
const podeEnviar = computed(() => !semEnvio.value && !c.value.enviando && (!!tamanho.value || !!c.value.anexos.length))

function mandar(id: string, t: string, anexos: AnexoDaResposta[], confirmouAgora: boolean, mudou: boolean) {
  const extras = { ...corpoDoEmail(null, confirmouAgora), ...(vista.value ? { ultima_vista_id: vista.value } : {}) }
  if (!anexos.length) return api<{ mensagem: Mensagem }>(`${rota(id)}/responder`, { method: 'POST', body: { texto: t, ...extras, ...(mudou ? { confirmar: true } : {}) } })
  const fd = new FormData()
  for (const a of anexos) fd.append('arquivo', a.arquivo, a.arquivo.name)
  const nf = anexos.find((a) => a.nfChave)
  if (nf?.nfChave) fd.append('nf_chave', nf.nfChave)
  fd.append('legenda', t)
  if (extras.ultima_vista_id) fd.append('ultima_vista_id', extras.ultima_vista_id)
  if (mudou) fd.append('confirmar', 'true')
  if (extras.confirmar_nao_responde) fd.append('confirmar_nao_responde', 'true')
  return api<{ mensagem: Mensagem }>(`${rota(id)}/foto`, { method: 'POST', body: fd })
}
async function enviar() {
  if (!podeEnviar.value) return
  const id = props.conversaId
  const minha = c.value
  const t = minha.texto.trim()
  const anexos = [...minha.anexos]
  if (!t) return toasts.error('Nesta plataforma o anexo vai junto de um texto', 'Escreva uma frase para acompanhar o anexo.')
  let confirmouAgora = confirmou.value
  let mudou = false
  // Saiu ou pode ter saído: os e-mails do caso são relidos.
  let reler = false
  const falhou = (er: { texto: string; motivos: string[] }) => {
    minha.erro = er
    if (!aberta(id)) toasts.error('A resposta da Garantia não saiu', [er.texto, ...er.motivos])
  }
  const antes = props.enviados ?? null
  minha.enviando = true
  fecharErro(minha)
  try {
    let m: Mensagem | null = null
    for (;;) {
      try {
        m = (await mandar(id, t, anexos, confirmouAgora, mudou))?.mensagem ?? null
        break
      } catch (e: any) {
        // As recusas que a pessoa pode passar confirmando: pergunta, como na Caixa.
        const code = e?.data?.detail?.code
        const pergunta = code === 'conversa_mudou' ? !mudou : CODIGOS_CONFIRMAVEIS.has(code) && !confirmouAgora
        if (!pergunta || !aberta(id)) throw e
        // Outra pessoa respondeu: com o sim ou com o não, a resposta dela entra na conversa.
        if (code === 'conversa_mudou') reler = true
        const er = erroDaApi(e, 'Não consegui enviar')
        if (!window.confirm([er.texto, er.motivos.join('\n'), 'Mandar o e-mail mesmo assim?'].filter(Boolean).join('\n\n'))) return
        if (code === 'conversa_mudou') mudou = true
        else confirmouAgora = true
      }
    }
    // A próxima resposta parte desta: a do próprio envio nunca é "outra pessoa respondeu".
    if (m && aberta(id) && RE_UUID.test(m.id)) {
      vezVista++
      vista.value = m.id
    }
    if (m?.status === 'falhou') {
      minha.avisada = m.id
      return falhou({ texto: 'O e-mail NÃO saiu. O texto continua na caixa.', motivos: [erroEnvioLegivel(m.erro)] })
    }
    reler = true
    minha.texto = ''
    const foram = new Set(anexos.map((a) => a.id))
    minha.anexos = minha.anexos.filter((a) => !foram.has(a.id))
    soltar(minha.saida?.anexos ?? [])
    // Ainda não saiu: o texto e os arquivos ficam guardados até o recibo do Mac.
    minha.saida = m ? { id: m.id, texto: t, anexos, antes, estado: 'fila', hora: '', desde: 0 } : null
    if (aberta(id)) confirmou.value = false
    toasts.info(AVISO_EMAIL_NA_FILA.titulo, NA_FILA_DO_EMAIL)
  } catch (e: any) {
    const st = statusDoErro(e)
    // Sem resposta que diga o que houve: pode ter saído.
    reler = !e?.data?.detail?.code && (!st || st >= 500)
    falhou(reler
      ? { texto: 'Não deu para confirmar o envio — pode ter saído.', motivos: ['Confira os e-mails do caso antes de mandar de novo.'] }
      : erroDaApi(e, 'Não consegui enviar'))
  } finally {
    minha.enviando = false
    if (aberta(id)) {
      if (reler) emit('enviado')
      void previa.value?.revalidar(false)
      void lerPainel()
    }
  }
}

// ─── microfone (o mesmo da Caixa) ───────────────────────────────────────────
const { ditado, mostraMicrofone, alternarDitado } = useDitado({
  api,
  toasts,
  conversaId: () => props.conversaId,
  flags: () => props.flags,
  podeDitar: () => props.canResponder,
  caixaPresa: () => c.value.enviando,
  texto,
  caixa: campo,
})
// O botão apagado continua dizendo o porquê no mouse.
const APAGADO = 'disabled:pointer-events-auto disabled:cursor-not-allowed'
</script>

<template>
  <!-- Tem teto de altura: só o miolo rola, e a linha do Enviar fica sempre à vista, presa ao pé do meio. -->
  <div v-if="canResponder" class="sticky bottom-0 z-10 flex max-h-[calc(100%-200px)] min-h-[148px] shrink-0 flex-col border-t bg-card py-2 lg:max-h-none lg:shrink" data-garantia-resposta>
    <div ref="miolo" class="min-h-0 space-y-1.5 overflow-y-auto px-3" data-resposta-miolo>
      <div class="flex items-center gap-1 text-xs">
        <span class="rounded-md bg-muted px-2 py-1 font-medium">Responder</span>
        <input ref="seletor" type="file" :accept="envio?.tipos?.join(',')" :multiple="maximo > 1" class="hidden" aria-hidden="true" tabindex="-1" data-seletor @change="aoEscolher" />
        <Button size="sm" variant="outline" class="ml-auto h-7 px-2 text-xs" :class="APAGADO" :disabled="!!semAnexo || c.enviando || cheio" :title="tituloAnexar" data-anexar @click="seletor?.click()">
          <ImagePlus class="mr-1 size-3.5" aria-hidden="true" />Anexar
        </Button>
        <Button size="sm" variant="outline" class="h-7 px-2 text-xs" :class="APAGADO" :disabled="lendoNf || c.enviando || cheio || temNf" :title="temNf ? 'a NF já está anexada' : tituloDaNf(envio, semAnexo)" aria-label="anexar a NF deste pedido" data-anexar-nf @click="anexarNf">
          <Loader2 v-if="lendoNf" class="mr-1 size-3.5 animate-spin" aria-hidden="true" /><FileText v-else class="mr-1 size-3.5" aria-hidden="true" />NF
        </Button>
      </div>

      <AtendimentoEmailResposta
        ref="previa"
        v-model:confirmou-nao-responde="confirmou"
        v-model:trava="trava"
        v-model:de="de"
        :conversa-id="conversaId"
        :mail-message-id="null"
        :versao="versao"
        :minimizada-em="JANELA_BAIXA"
      />

      <textarea
        ref="campo"
        v-model="texto"
        rows="3"
        :disabled="c.enviando"
        class="block max-h-[30vh] min-h-[76px] w-full [@media(max-width:1023px)_and_(max-height:799px)]:min-h-[58px] resize-y rounded-md border bg-background px-2.5 py-2 text-sm [field-sizing:content] focus:outline-none focus:ring-1 focus:ring-primary disabled:cursor-not-allowed disabled:opacity-60"
        :placeholder="dica"
        aria-label="resposta por e-mail ao cliente"
        data-resposta-texto
        @keydown.ctrl.enter.prevent="enviar"
        @keydown.meta.enter.prevent="enviar"
      />

      <ul v-if="c.anexos.length" class="flex flex-wrap gap-1.5 text-xs" aria-label="anexos da resposta" data-anexos>
        <li v-for="a in c.anexos" :key="a.id" class="inline-flex max-w-full items-center gap-1 rounded border bg-muted/40 py-0.5 pl-1.5 pr-0.5">
          <a :href="a.previa" target="_blank" rel="noopener" class="truncate underline" title="abrir para conferir">{{ a.arquivo.name }}</a>
          <span class="shrink-0 text-muted-foreground">{{ tamanhoLegivel(a.arquivo.size) }}</span>
          <button type="button" class="rounded p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-50" :disabled="c.enviando" :aria-label="`tirar ${a.arquivo.name}`" title="tirar este anexo (nada foi enviado)" @click="tirar(c, a)"><X class="size-3" /></button>
        </li>
      </ul>

      <div v-if="c.erro" class="flex items-start gap-2 rounded-md border border-red-500/40 bg-red-500/10 px-2.5 py-1.5 text-xs text-red-700 dark:text-red-300" role="alert" data-erro-resposta>
        <div class="flex-1">
          <span class="font-medium">{{ c.erro.texto }}</span>
          <ul v-if="c.erro.motivos.length" class="mt-0.5 list-inside list-disc">
            <li v-for="(m, i) in c.erro.motivos" :key="i">{{ m }}</li>
          </ul>
          <button v-if="c.erro.guardado" type="button" class="mt-0.5 underline underline-offset-2" title="junta embaixo do que está escrito" data-trazer-de-volta @click="trazerDeVolta">trazer o texto que não saiu</button>
        </div>
        <button type="button" class="shrink-0 opacity-70 hover:opacity-100" title="fechar" aria-label="fechar o aviso" @click="fecharErro(c)"><X class="size-3.5" /></button>
      </div>
      <div v-if="avisoDaSaida" class="flex items-start gap-2 rounded-md border px-2.5 py-1.5 text-xs" :class="c.saida?.estado === 'revisar' ? 'border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-200' : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300'" role="status" :data-aviso-saida="c.saida?.estado">
        <TriangleAlert v-if="c.saida?.estado === 'revisar'" class="mt-px size-3.5 shrink-0" aria-hidden="true" /><CheckCheck v-else class="mt-px size-3.5 shrink-0" aria-hidden="true" />
        <span class="flex-1">{{ avisoDaSaida }}</span>
        <button v-if="!procurando" type="button" class="shrink-0 opacity-70 hover:opacity-100" title="fechar" aria-label="fechar o aviso" @click="fecharAviso(c)"><X class="size-3.5" /></button>
      </div>
    </div>

    <div class="flex shrink-0 flex-wrap items-center gap-1.5 px-3 pt-1.5" data-resposta-pe>
      <Button size="sm" variant="outline" class="h-8 px-2 text-xs" :class="APAGADO" disabled :title="MOTIVO_EMAIL_SO_PESSOA" data-sugerir>
        <Sparkles class="mr-1 size-3.5" aria-hidden="true" />Sugerir resposta
      </Button>
      <div class="ml-auto flex items-center gap-1.5">
        <span class="text-[11px] tabular-nums" :class="acima ? 'font-semibold text-red-600 dark:text-red-400' : 'text-muted-foreground'" data-contador>{{ tamanho.toLocaleString('pt-BR') }}/{{ LIMITE_RESPOSTA_EMAIL.toLocaleString('pt-BR') }}</span>
        <Button
          v-if="mostraMicrofone"
          size="sm"
          variant="outline"
          :class="ditado === 'parado' ? 'h-8 w-8 p-0' : ditado === 'gravando' ? 'h-8 border-red-500/40 bg-red-500/10 px-2 text-xs text-red-700 hover:bg-red-500/20 hover:text-red-700 dark:text-red-300 dark:hover:text-red-300' : 'h-8 px-2 text-xs'"
          :disabled="(ditado === 'parado' && c.enviando) || ditado === 'transcrevendo'"
          :title="ditado === 'parado' ? 'Microfone' : ditado === 'gravando' ? 'Parar' : 'Transcrevendo…'"
          :aria-label="ditado === 'parado' ? 'Microfone' : ditado === 'gravando' ? 'Parar' : 'Transcrevendo…'"
          data-microfone
          @click="alternarDitado()"
        >
          <Mic v-if="ditado === 'parado'" class="size-4" aria-hidden="true" />
          <template v-else-if="ditado === 'gravando'"><span class="mr-1 size-2 animate-pulse rounded-full bg-red-600" aria-hidden="true" /><Mic class="mr-1 size-3.5" aria-hidden="true" />Parar</template>
          <template v-else><Loader2 class="size-3.5 animate-spin sm:mr-1" aria-hidden="true" /><span class="hidden sm:inline">Transcrevendo…</span></template>
        </Button>
        <Button size="sm" class="h-8" :class="APAGADO" :disabled="!podeEnviar" :title="semEnvio || 'enviar por e-mail (Ctrl+Enter)'" data-enviar-email @click="enviar">
          <Loader2 v-if="c.enviando" class="mr-1.5 size-4 animate-spin" />Enviar
        </Button>
      </div>
    </div>
  </div>
</template>
