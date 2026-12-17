<script lang="ts">
// A coluna do MEIO da aba Garantia (M-904, Prévia 162, 15/12/2026), no formato da conversa da Caixa:
//  - o cabeçalho, sem foto: quem é (nome curto, "Garantia", a plataforma e a conta da venda, "E-mail")
//    e, num bloco que não quebra, o protocolo com copiar, o prazo e a situação (respondida / falta
//    responder / fechada). Embaixo, o produto do ESTOQUE (M-897): Descrição · Produto modelo · Cor ·
//    Condição · Custo, com "—" no que falta. Nunca o `produto_modelo` (é do certificado) nem o
//    `custo` (é o do conserto);
//  - à direita: Vincular venda (só sem venda), Imprimir ▾ (o PDF da M-901) e Finalizar/Reabrir;
//  - os e-mails trocados com o cliente (M-899), do mais antigo ao mais novo, cliente à esquerda e SAC
//    à direita. O do formulário vira cartão: o texto dele tem CPF e endereço e não aparece;
//  - no pé, a caixa de resposta (M-907).
// Quem finaliza e abre o anexo é o pai (AtendimentoAbaGarantia). O que se lê do caso vem pronto em
// `leitura` (useGarantiaCaso), a mesma do resumo.
import type { ComponentPublicInstance } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { custoTexto, dataHora, diaEmSP, VAZIO, type EmailTrocado, type Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import { rotuloDia } from '~/components/AtendimentoPlataforma.vue'
import type { PartesDoPdf } from '~/lib/garantiaCaso'

export type CampoDoProduto = { rotulo: string; valor: string }
// A linha 2 do cabeçalho. Sem venda: só o que o cliente escreveu.
export function produtoDoCaso(f: Formulario): CampoDoProduto[] {
  const primeiro = f.garantia_id === null
    ? { rotulo: 'Produto (cliente)', valor: f.produto_cliente }
    : { rotulo: 'Descrição', valor: f.estoque_descricao }
  return [
    primeiro,
    { rotulo: 'Produto modelo', valor: f.estoque_produto_modelo },
    { rotulo: 'Cor', valor: f.estoque_cor },
    { rotulo: 'Condição', valor: f.estoque_condicao },
    { rotulo: 'Custo', valor: custoTexto(f.estoque_custo) },
  ].map((c) => ({ rotulo: c.rotulo, valor: c.valor || VAZIO }))
}
// A situação ao lado do protocolo. Sem a leitura dos e-mails não dá para dizer quem falou por último.
export type SituacaoDoCaso = 'fechada' | 'respondida' | 'falta_responder' | null
export function situacaoDoCaso(finalizado: boolean, emails: EmailTrocado[] | null): SituacaoDoCaso {
  if (finalizado) return 'fechada'
  if (!emails) return null
  // O e-mail trocado com outra pessoa (o técnico) não responde o cliente.
  return emails.filter((e) => !e.de_terceiro).at(-1)?.direcao === 'sent' ? 'respondida' : 'falta_responder'
}
// Em cima do balão. O e-mail que não é do cliente, nem foi para ele, diz "Outro"; no nosso, `para`
// (só vem com o "ver inteiro" aberto) diz para quem foi.
export function rotuloDoEmail(e: Pick<EmailTrocado, 'direcao' | 'de' | 'de_terceiro'>, para: string[] = []): string {
  const de = e.de || VAZIO
  if (e.direcao !== 'sent') return `${e.de_terceiro ? 'Outro' : 'Cliente'} · ${de}`
  if (!e.de_terceiro) return `SAC · ${de}`
  return para.length ? `SAC · ${de} para ${para.join(', ')}` : `SAC · ${de} para outra pessoa`
}
export type LinhaDosEmails = { tipo: 'dia'; chave: string; texto: string } | { tipo: 'email'; chave: string; e: EmailTrocado }
// Os e-mails com o separador de dia (o dia é o de Brasília, como a hora embaixo do balão).
export function linhasDosEmails(emails: EmailTrocado[], hoje: string): LinhaDosEmails[] {
  const meioDia = (dia: string) => `${dia}T12:00:00-03:00`
  const out: LinhaDosEmails[] = []
  let antes: string | null = null
  for (const e of emails) {
    const dia = diaEmSP(e.recebido_em)
    if (dia && dia !== antes) {
      out.push({ tipo: 'dia', chave: `dia-${dia}-${e.id}`, texto: rotuloDia(meioDia(dia), Date.parse(meioDia(hoje))) })
      antes = dia
    }
    out.push({ tipo: 'email', chave: e.id, e })
  }
  return out
}
// Embaixo do balão, como na Caixa: "14/12 14:16".
export function horaDoEmail(instante: string): string {
  const t = dataHora(instante)
  return t === VAZIO ? '' : `${t.slice(0, 5)} ${t.slice(11)}`
}
export const OPCOES_IMPRIMIR: { partes: PartesDoPdf; rotulo: string }[] = [
  { partes: 'historico', rotulo: 'Histórico' },
  { partes: 'laudo', rotulo: 'Laudo' },
  { partes: 'tudo', rotulo: 'Histórico e laudo' },
]
</script>

<script setup lang="ts">
import { ArrowLeft, CheckCheck, ChevronDown, Copy, FileText, Hash, Loader2, Paperclip } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { CARREGANDO_EMAILS, nomeCurto, prazo, rotaDosEmails, SEM_EMAILS } from '~/components/AtendimentoAbaGarantia.vue'
import { avisosDeProtecao, tamanhoLegivel } from '~/components/AtendimentoEmailCartao.vue'
import { laudoPorSalvar, SALVE_PRIMEIRO } from '~/components/AtendimentoGarantiaLaudo.vue'
import { copiar, plataformaInfo, type Flags } from '~/components/AtendimentoPlataforma.vue'
import type { LeituraDaGarantia } from '~/composables/useGarantiaCaso'
import { abrirPdfDoCaso, fraseDoErro, rotaDoCaso } from '~/lib/garantiaCaso'
import { ERROS } from '~/lib/garantias'

const props = defineProps<{
  caso: Formulario
  // A leitura por caso (ficha, e-mails e laudo), a mesma do resumo.
  leitura: LeituraDaGarantia
  podeMexer: boolean
  // "aaaa-mm-dd" em São Paulo, para o `prazo()` e o separador de dia.
  hoje: string
  resumoAberto: boolean
  canResponder: boolean
  flags: Flags | null
  // Finalizar ou reabrir em andamento.
  ocupado: boolean
  // O que não deu certo ao finalizar ou reabrir (embaixo do cabeçalho).
  erro: string | null
}>()
const emit = defineEmits<{
  (e: 'voltar'): void
  (e: 'abrir-resumo'): void
  (e: 'finalizar', valor: boolean): void
  (e: 'abrir-anexo', url: string, nome: string | null): void
  // Vinculou a venda: o pai relê a lista (o caso volta com a venda).
  (e: 'vinculado'): void
}>()

const { api } = useApi()
const auth = useAuthStore()
const toasts = useToasts()

// Cada abertura de caso é uma visita: o que foi pedido na de antes não mexe na tela desta.
let visita = 0

// ── o cabeçalho ──────────────────────────────────────────────────────────────
const semVenda = computed(() => props.caso.garantia_id === null)
const garantia = computed(() => props.leitura.ficha.dados?.garantia ?? null)
const loja = computed(() => {
  if (!garantia.value) return ''
  return [plataformaInfo(garantia.value.plataforma).nome, garantia.value.conta].filter(Boolean).join(' · ')
})
const produto = computed(() => produtoDoCaso(props.caso))
const oPrazo = computed(() => prazo(props.caso, props.hoje))
const emails = computed(() => props.leitura.emails.dados)
const situacao = computed(() => situacaoDoCaso(props.caso.finalizado, emails.value))
async function copiarProtocolo() {
  const p = props.caso.protocolo
  if (await copiar(p)) toasts.success('Protocolo copiado')
  else window.prompt('Protocolo', p)
}
const tituloFinalizar = computed(() => {
  if (!props.podeMexer) return 'Você não tem permissão para mexer na garantia'
  if (semVenda.value) return 'Vincule a venda antes de finalizar'
  return props.caso.finalizado ? 'reabrir a garantia' : 'finalizar a garantia (sai das Abertas)'
})
function finalizar(ev: MouseEvent) {
  // O 2º clique de um duplo clique cairia no botão já trocado (Finalizar → Reabrir) e desfaria.
  if (ev.detail > 1) return
  emit('finalizar', !props.caso.finalizado)
}

// ── Imprimir ─────────────────────────────────────────────────────────────────
const menuImprimir = ref(false)
const imprimindo = ref(false)
const erroPdf = ref<string | null>(null)
const laudo = computed(() => props.leitura.laudo)
const temLaudo = computed(() => laudo.value.dados?.laudo_status === 'salvo')
// O PDF sai do texto gravado: com mudança por salvar na aba Laudo, ele sairia com o texto velho.
const porSalvar = computed(() => laudoPorSalvar(auth.user?.id, props.caso.id))
const imprimeLaudo = computed(() => temLaudo.value && !porSalvar.value)
const motivoSemLaudo = computed(() => {
  if (imprimeLaudo.value) return undefined
  if (porSalvar.value) return SALVE_PRIMEIRO
  if (laudo.value.estado === 'lendo' && !laudo.value.dados) return 'Conferindo o laudo…'
  return laudo.value.erro || ERROS.sem_laudo
})
async function imprimir(partes: PartesDoPdf) {
  menuImprimir.value = false
  if (imprimindo.value) return
  const desta = visita
  imprimindo.value = true
  erroPdf.value = null
  const deuErrado = await abrirPdfDoCaso(api, props.caso, partes)
  if (desta !== visita) return
  imprimindo.value = false
  erroPdf.value = deuErrado
}

// ── Vincular venda: a busca de hoje (pedido, NF, CPF ou nome) ────────────────
// `pedido_marketplace`/`plataforma` (Prévia 180, M-1032): o nº da plataforma e o símbolo na linha.
type Venda = { id: number; cliente_nome: string; nf_numero: string; pedido_bling: string; pedido_marketplace?: string | null; plataforma?: string | null; conta: string | null }
const vincularAberto = ref(false)
const termo = ref('')
const vendas = ref<Venda[]>([])
const buscando = ref(false)
const vinculando = ref(false)
const erroVinculo = ref('')
let busca = 0
function fecharVincular() {
  busca++
  vincularAberto.value = false
  vendas.value = []
  buscando.value = false
  erroVinculo.value = ''
}
function alternarVincular() {
  if (vincularAberto.value) return fecharVincular()
  vincularAberto.value = true
  termo.value = (props.caso.nf_cliente || '').trim()
  if (termo.value) void buscarVenda()
}
async function buscarVenda() {
  const q = termo.value.trim()
  if (!q) return
  const desta = ++busca
  buscando.value = true
  erroVinculo.value = ''
  try {
    const r = await api<Venda[]>('/api/garantias/busca', { method: 'POST', body: { q } })
    if (desta !== busca) return
    vendas.value = r
    if (!r.length) erroVinculo.value = 'Nenhuma venda encontrada.'
  } catch (e: any) {
    if (desta !== busca) return
    vendas.value = []
    erroVinculo.value = fraseDoErro(e, 'Não deu para buscar')
  } finally {
    if (desta === busca) buscando.value = false
  }
}
async function vincular(v: Venda) {
  if (vinculando.value) return
  const { id, protocolo } = props.caso
  if (!window.confirm(`Vincular o SAC ${protocolo} à venda do pedido ${v.pedido_marketplace || v.pedido_bling} (NF ${v.nf_numero})?`)) return
  const desta = visita
  vinculando.value = true
  erroVinculo.value = ''
  try {
    await api(rotaDoCaso(id, 'vincular'), { method: 'POST', body: { garantia_id: v.id } })
    if (desta === visita) fecharVincular()
    emit('vinculado')
  } catch (e: any) {
    if (desta === visita) erroVinculo.value = fraseDoErro(e, 'Não deu para vincular')
  } finally {
    if (desta === visita) vinculando.value = false
  }
}

// ── os e-mails ───────────────────────────────────────────────────────────────
const linhas = computed(() => linhasDosEmails(emails.value ?? [], props.hoje))
const doSac = (e: EmailTrocado) => e.direcao === 'sent'
// Os e-mails nossos que a lista mostra (também para o técnico): a caixa de resposta sabe que a dela chegou.
const enviados = computed(() => emails.value?.filter(doSac) ?? null)
const arquivosDoFormulario = computed(() => [
  ...props.caso.fotos.map((a) => ({ id: a.id, rotulo: a.papel || a.nome || 'foto', url: a.url, nome: a.nome })),
  ...(props.caso.video ? [{ id: props.caso.video.id, rotulo: 'Vídeo', url: props.caso.video.url, nome: props.caso.video.nome }] : []),
])

// "ver inteiro": o e-mail com a citação e o cabeçalho (M-899). Lido uma vez; depois só abre e fecha.
type EmailInteiro = {
  de: string | null
  para: string[]
  cc: string[]
  reply_to: string[]
  assunto: string
  texto: string | null
  links_removidos: number
}
type Inteiro = { aberto: boolean; lendo: boolean; dados: EmailInteiro | null; erro: string | null }
const inteiros = ref<Record<string, Inteiro>>({})
async function alternarInteiro(id: string) {
  const atual = inteiros.value[id]
  if (atual?.lendo) return
  if (atual?.dados) {
    inteiros.value[id] = { ...atual, aberto: !atual.aberto }
    return
  }
  const desta = visita
  inteiros.value[id] = { aberto: false, lendo: true, dados: null, erro: null }
  let novo: Inteiro
  try {
    const dados = await api<EmailInteiro>(`${rotaDosEmails(props.caso.id)}/${encodeURIComponent(id)}`)
    novo = { aberto: true, lendo: false, dados, erro: null }
  } catch (e: any) {
    novo = { aberto: false, lendo: false, dados: null, erro: fraseDoErro(e, 'Não consegui abrir o e-mail inteiro') }
  }
  if (desta === visita) inteiros.value[id] = novo
}
function aberto(id: string): EmailInteiro | null {
  const i = inteiros.value[id]
  return i?.aberto ? i.dados : null
}
function cabecalhoDo(i: EmailInteiro): CampoDoProduto[] {
  return [
    { rotulo: 'De', valor: i.de || VAZIO },
    { rotulo: 'Para', valor: i.para.join(', ') || VAZIO },
    { rotulo: 'Cc', valor: i.cc.join(', ') },
    { rotulo: 'Responder para', valor: i.reply_to.join(', ') },
    { rotulo: 'Assunto', valor: i.assunto || VAZIO },
  ].filter((c) => c.valor)
}

// Abre no fim, como na Caixa. Ao reler (Atualizar, resposta enviada), só desce quem já estava no fim.
const rolagem = ref<HTMLElement | null>(null)
// Em tela baixa o meio também rola (o cabeçalho sai por cima): ele abre com os e-mails e o Enviar à
// vista e fica assim enquanto a resposta cresce. Com o cabeçalho fora, o voltar e o nome flutuam.
const raiz = ref<HTMLElement | null>(null)
const resposta = ref<ComponentPublicInstance | null>(null)
const cabecalhoFora = ref(false)
let raizNoFim = true
function aoRolarRaiz() {
  const el = raiz.value
  if (!el) return
  raizNoFim = el.scrollHeight - el.scrollTop - el.clientHeight < 24
  cabecalhoFora.value = el.scrollTop > 40
}
function raizProFim() {
  if (raiz.value && raizNoFim) raiz.value.scrollTop = raiz.value.scrollHeight
}
useResizeObserver(resposta, raizProFim)
let irProFim = true
function pertoDoFim(): boolean {
  const el = rolagem.value
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 140
}
let ultimoEmail: string | null = null
watch(emails, (agora) => {
  if (!agora) return
  // A releitura que não trouxe e-mail novo não mexe em quem subiu para ler.
  const chegou = (agora.at(-1)?.id ?? null) !== ultimoEmail
  ultimoEmail = agora.at(-1)?.id ?? null
  if (!irProFim && !(chegou && pertoDoFim())) return
  irProFim = false
  void nextTick(() => {
    const el = rolagem.value
    if (el) el.scrollTop = el.scrollHeight
    raizProFim()
  })
}, { immediate: true })

// A caixa de resposta cresce (a prévia do e-mail chega, o texto aumenta): quem estava no fim continua.
let noFim = true
useResizeObserver(rolagem, () => {
  const el = rolagem.value
  if (el && noFim) el.scrollTop = el.scrollHeight
})

// Outro caso: nada do de antes fica na tela.
watch(() => props.caso.id, () => {
  visita++
  irProFim = true
  noFim = true
  raizNoFim = true
  menuImprimir.value = false
  imprimindo.value = false
  erroPdf.value = null
  vinculando.value = false
  inteiros.value = {}
  fecharVincular()
}, { flush: 'sync' })
</script>

<template>
  <!-- Em tela baixa o meio rola inteiro: os e-mails não ficam menores que o mínimo e a caixa de
       resposta continua presa ao pé, com o Enviar à vista. Cabendo tudo, só os e-mails rolam. -->
  <div ref="raiz" class="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto overscroll-contain" data-garantia-caso @scroll.passive="aoRolarRaiz">
    <div v-if="cabecalhoFora" class="sticky top-0 z-20 flex h-0 items-start justify-end lg:hidden">
      <button type="button" class="m-2 inline-flex items-center gap-1 rounded-full border bg-background px-2.5 py-1 text-xs font-medium shadow-md" title="voltar para a lista" data-acao="voltar-flutuante" @click="emit('voltar')"><ArrowLeft class="size-3.5" aria-hidden="true" />{{ nomeCurto(caso.nome) }}</button>
    </div>
    <!-- Os botões flutuam à direita das 2 linhas; o que não couber ao lado desce e usa a largura toda.
         No celular eles ficam embaixo das linhas. -->
    <div class="shrink-0 border-b px-3 py-2">
      <div class="flex flex-col-reverse gap-y-1.5 sm:block sm:after:clear-both sm:after:table" data-cabecalho-caso>
        <div class="flex flex-wrap items-center gap-1 sm:float-right sm:ml-2.5 sm:flex-nowrap" data-acoes-caso>
          <Button
            v-if="semVenda && podeMexer"
            size="sm"
            variant="outline"
            class="h-7 px-2 text-xs"
            title="achar a venda deste formulário"
            :aria-expanded="vincularAberto"
            data-acao="vincular"
            @click="alternarVincular"
          >Vincular venda</Button>
          <PopoverRoot v-model:open="menuImprimir">
            <PopoverTrigger as-child>
              <Button size="sm" variant="outline" class="h-7 px-2 text-xs" :disabled="imprimindo" title="abrir o PDF numa aba nova" data-acao="imprimir">
                <Loader2 v-if="imprimindo" class="mr-1 size-3 animate-spin" />Imprimir<ChevronDown class="ml-0.5 size-3" aria-hidden="true" />
              </Button>
            </PopoverTrigger>
            <PopoverPortal>
              <PopoverContent side="bottom" align="end" :side-offset="2" :collision-padding="8" data-menu-imprimir class="z-[70] w-44 rounded-md border bg-background p-1 shadow-lg">
                <button
                  v-for="o in OPCOES_IMPRIMIR"
                  :key="o.partes"
                  type="button"
                  class="flex w-full items-center rounded px-2 py-1 text-left text-sm hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent"
                  :disabled="o.partes !== 'historico' && !imprimeLaudo"
                  :title="o.partes === 'historico' ? undefined : motivoSemLaudo"
                  :data-imprimir="o.partes"
                  @click="imprimir(o.partes)"
                >{{ o.rotulo }}</button>
              </PopoverContent>
            </PopoverPortal>
          </PopoverRoot>
          <Button
            size="sm"
            variant="outline"
            class="h-7 px-2 text-xs"
            :disabled="!podeMexer || semVenda || ocupado"
            :title="tituloFinalizar"
            data-acao="finalizar"
            @click="finalizar"
          ><Loader2 v-if="ocupado" class="mr-1 size-3 animate-spin" />{{ caso.finalizado ? 'Reabrir' : 'Finalizar' }}</Button>
          <Button v-if="!resumoAberto" size="sm" variant="outline" class="h-7 px-2 text-xs" title="mostrar o resumo" data-acao="abrir-resumo" @click="emit('abrir-resumo')">Resumo</Button>
        </div>
        <div>
          <!-- Da altura dos botões: a 2ª fileira da linha 1 já usa a largura toda. -->
          <div class="text-[13px] leading-6 sm:leading-7" data-linha-caso="1">
            <button type="button" class="-ml-1 mr-1 inline-flex items-center rounded p-1 align-middle hover:bg-muted lg:hidden" title="voltar para a lista" aria-label="voltar para a lista" data-acao="voltar" @click="emit('voltar')">
              <ArrowLeft class="size-4" />
            </button>
            <h2 class="mr-2 inline align-middle text-[15px] font-semibold">{{ nomeCurto(caso.nome) }}</h2>
            <span class="mr-2 inline-block rounded bg-amber-500/15 px-1.5 py-px align-middle text-[11px] font-medium leading-4 text-amber-800 dark:text-amber-300" data-selo-garantia>Garantia</span>
            <span v-if="semVenda" class="mr-2 inline-block align-middle text-red-600 dark:text-red-400" data-loja>venda não reconhecida</span>
            <span v-else-if="garantia" class="mr-2 inline-flex max-w-full items-center gap-1 align-middle" :title="loja" data-loja>
              <AtendimentoIconePlataforma :plataforma="garantia.plataforma" :tamanho="15" decorativo /><span class="truncate">{{ loja || VAZIO }}</span>
            </span>
            <span v-else class="mr-2 inline-block align-middle text-muted-foreground" :title="leitura.ficha.erro || undefined" data-loja>{{ leitura.ficha.estado === 'lendo' ? 'lendo a venda…' : VAZIO }}</span>
            <span class="mr-2 inline-block rounded bg-muted px-1 align-middle text-[10px] leading-4 text-muted-foreground" data-selo-canal>E-mail</span>
            <span class="inline-flex max-w-full items-center gap-1.5 whitespace-nowrap align-middle text-[11px] text-muted-foreground" data-bloco-protocolo>
              <button type="button" class="inline-flex items-center gap-0.5 rounded px-1 font-mono text-xs hover:bg-muted" title="copiar o protocolo" data-acao="copiar-protocolo" @click="copiarProtocolo">
                <Hash class="size-3" aria-hidden="true" />{{ caso.protocolo }}<Copy class="ml-0.5 size-3 opacity-60" aria-hidden="true" />
              </button>
              <span :class="oPrazo.vencido ? 'font-medium text-red-600 dark:text-red-400' : (oPrazo.parado ? 'text-emerald-700 dark:text-emerald-300' : '')" data-prazo>{{ oPrazo.texto }}</span>
              <span v-if="situacao === 'fechada'" class="rounded bg-muted px-1.5 py-px leading-4" data-situacao="fechada">fechada</span>
              <span v-else-if="situacao === 'respondida'" class="inline-flex items-center gap-0.5 text-emerald-700 dark:text-emerald-300" data-situacao="respondida"><CheckCheck class="size-3.5" aria-hidden="true" /> respondida</span>
              <span v-else-if="situacao === 'falta_responder'" class="rounded bg-amber-500/15 px-1.5 py-px leading-4 text-amber-800 dark:text-amber-300" data-situacao="falta_responder">falta responder</span>
            </span>
          </div>
          <div class="text-xs leading-5 text-muted-foreground" data-linha-caso="2">
            <template v-for="(c, i) in produto" :key="c.rotulo"><span v-if="i" aria-hidden="true"> · </span><span :data-produto="c.rotulo">{{ c.rotulo }}: <span class="text-foreground">{{ c.valor }}</span></span></template>
          </div>
        </div>
      </div>
      <p v-if="erro" class="mt-1.5 text-xs text-red-600 dark:text-red-400" role="alert" data-erro-caso>{{ erro }}</p>
      <p v-if="erroPdf" class="mt-1.5 text-xs text-red-600 dark:text-red-400" role="alert" data-erro-pdf>{{ erroPdf }}</p>
      <div v-if="vincularAberto && semVenda" class="mt-2 space-y-1.5 border-t pt-2" data-vincular-aberto>
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs text-muted-foreground">Vincular {{ caso.protocolo }} a uma venda:</span>
          <input v-model="termo" type="text" autocomplete="off" class="h-7 w-60 max-w-full rounded border border-input bg-background px-2 text-sm" placeholder="Pedido, NF, CPF ou nome" aria-label="Buscar venda" @keydown.enter.prevent="buscarVenda" />
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="buscando || !termo.trim()" data-acao="buscar-venda" @click="buscarVenda">Buscar</button>
          <span v-if="erroVinculo" class="text-xs text-red-600 dark:text-red-400" role="alert" data-erro-vinculo>{{ erroVinculo }}</span>
        </div>
        <ul v-if="vendas.length" class="max-h-40 space-y-1 overflow-y-auto">
          <li v-for="v in vendas" :key="v.id" class="flex items-center gap-2 text-sm">
            <span class="min-w-0" data-venda-pedido><template v-if="v.pedido_marketplace && v.plataforma"><PlataformaSimbolo :plataforma="v.plataforma" :tamanho="13" class="mr-1 inline-block align-[-2px]" /><span class="font-mono">{{ v.pedido_marketplace }}</span></template><template v-else>Pedido {{ v.pedido_marketplace || v.pedido_bling }}</template> · NF {{ v.nf_numero }} · {{ v.cliente_nome }}<template v-if="v.conta"> · {{ v.conta }}</template></span>
            <button type="button" class="btn btn-sm h-6 shrink-0 py-0 text-xs" :disabled="vinculando" data-acao="vincular-esta" @click="vincular(v)">Vincular</button>
          </li>
        </ul>
      </div>
    </div>

    <!-- os e-mails, um embaixo do outro -->
    <div ref="rolagem" @scroll.passive="noFim = pertoDoFim()" class="min-h-[200px] flex-1 space-y-3 overflow-y-auto overscroll-contain bg-muted/40 px-3 py-3 dark:bg-muted/20 lg:min-h-[96px] [@media(max-width:1023px)_and_(max-height:799px)]:overscroll-auto" data-garantia-emails>
      <div v-if="!emails && leitura.emails.estado === 'lendo'" class="flex items-center justify-center gap-1.5 py-10 text-sm text-muted-foreground" role="status" data-aviso-emails>
        <Loader2 class="size-4 animate-spin" />{{ CARREGANDO_EMAILS }}
      </div>
      <div v-else-if="!emails && leitura.emails.estado === 'sem_acesso'" class="py-10 text-center text-sm text-muted-foreground" role="status" data-aviso-emails>{{ leitura.emails.erro }}</div>
      <div v-else-if="!emails" class="py-10 text-center text-sm text-red-600 dark:text-red-400" role="alert" data-aviso-emails>
        {{ leitura.emails.erro }}
        <button type="button" class="ml-1 text-xs underline" data-acao="reler-emails" @click="leitura.reler('emails')">tentar de novo</button>
      </div>
      <div v-else-if="!emails.length" class="py-10 text-center text-sm text-muted-foreground" role="status" data-aviso-emails>{{ SEM_EMAILS }}</div>
      <template v-for="l in linhas" :key="l.chave">
        <div v-if="l.tipo === 'dia'" class="flex justify-center py-1" data-dia>
          <span class="rounded-full bg-background px-2.5 py-0.5 text-[10px] font-medium text-muted-foreground shadow-sm">{{ l.texto }}</span>
        </div>
        <!-- o formulário do site: só o aviso e os arquivos (o texto tem CPF e endereço) -->
        <div v-else-if="l.e.formulario" class="flex flex-col items-start" data-email="formulario">
          <div class="max-w-[85%] rounded-lg rounded-tl-sm border border-border/70 bg-background px-3 py-2 md:max-w-[75%]">
            <div class="flex items-center gap-1.5 text-sm font-medium"><FileText class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />Formulário do SAC recebido pelo site</div>
            <div class="mt-0.5 text-xs text-muted-foreground"><span class="font-mono">{{ caso.protocolo }}</span> · {{ dataHora(l.e.recebido_em) }}</div>
            <div class="mt-1 text-xs text-muted-foreground">Os dados estão na aba Formulário</div>
            <div v-if="arquivosDoFormulario.length" class="mt-2 flex flex-wrap gap-1.5">
              <button v-for="a in arquivosDoFormulario" :key="a.id" type="button" class="inline-flex max-w-full items-center gap-1 rounded border bg-background px-2 py-1 text-xs hover:bg-muted" :title="`abrir ${a.nome || a.rotulo}`" data-arquivo @click="emit('abrir-anexo', a.url, a.nome)">
                <Paperclip class="size-3 shrink-0" aria-hidden="true" /><span class="truncate">{{ a.rotulo }}</span>
              </button>
            </div>
          </div>
        </div>
        <div v-else class="flex flex-col" :class="doSac(l.e) ? 'items-end' : 'items-start'" :data-email="doSac(l.e) ? 'sac' : l.e.de_terceiro ? 'outro' : 'cliente'">
          <div class="mb-0.5 max-w-[85%] truncate px-1 text-[11px] text-muted-foreground md:max-w-[75%]" :title="l.e.assunto || undefined" data-de>{{ rotuloDoEmail(l.e, aberto(l.e.id)?.para) }}</div>
          <div class="max-w-[85%] rounded-lg px-3 py-2 md:max-w-[75%]" :class="doSac(l.e) ? 'rounded-tr-sm bg-sky-100 dark:bg-sky-900/45' : 'rounded-tl-sm border border-border/70 bg-background'" data-balao>
            <dl v-if="aberto(l.e.id)" class="mb-1.5 space-y-px border-b border-border/60 pb-1.5 text-[11px] text-muted-foreground" data-cabecalho-email>
              <div v-for="c in cabecalhoDo(aberto(l.e.id)!)" :key="c.rotulo" class="break-words"><dt class="inline">{{ c.rotulo }}: </dt><dd class="inline text-foreground">{{ c.valor }}</dd></div>
              <div v-for="a in avisosDeProtecao(aberto(l.e.id))" :key="a">{{ a }}</div>
            </dl>
            <div v-if="(aberto(l.e.id) ?? l.e).texto" class="whitespace-pre-wrap break-words text-sm leading-relaxed" data-texto>{{ (aberto(l.e.id) ?? l.e).texto }}</div>
            <div v-else class="text-sm italic text-muted-foreground" data-texto>{{ (aberto(l.e.id) ?? l.e).texto === null ? 'Não consegui abrir o texto deste e-mail' : '[sem texto]' }}</div>
            <div v-if="l.e.anexos.length" class="mt-2 flex flex-wrap gap-1.5">
              <button v-for="a in l.e.anexos" :key="a.id" type="button" class="inline-flex max-w-full items-center gap-1 rounded border bg-background px-2 py-1 text-xs hover:bg-muted" :title="`abrir ${a.nome || 'o anexo'}`" data-anexo @click="emit('abrir-anexo', a.url, a.nome)">
                <Paperclip class="size-3 shrink-0" aria-hidden="true" /><span class="truncate">{{ a.nome || 'anexo' }}</span><span v-if="a.tamanho" class="shrink-0 text-muted-foreground">{{ tamanhoLegivel(a.tamanho) }}</span>
              </button>
            </div>
          </div>
          <div class="mt-0.5 flex items-center gap-2 px-1 text-[10px] text-muted-foreground">
            <span class="tabular-nums" :title="dataHora(l.e.recebido_em)" data-hora>{{ horaDoEmail(l.e.recebido_em) }}</span>
            <button type="button" class="inline-flex items-center gap-1 underline hover:text-foreground" :disabled="inteiros[l.e.id]?.lendo" :aria-expanded="!!aberto(l.e.id)" data-acao="ver-inteiro" @click="alternarInteiro(l.e.id)">
              <Loader2 v-if="inteiros[l.e.id]?.lendo" class="size-3 animate-spin" />{{ aberto(l.e.id) ? 'ver menos' : 'ver inteiro' }}
            </button>
            <span v-if="inteiros[l.e.id]?.erro" class="text-red-600 dark:text-red-400" role="alert" data-erro-inteiro>{{ inteiros[l.e.id]!.erro }}</span>
          </div>
        </div>
      </template>
    </div>

    <AtendimentoGarantiaResposta
      ref="resposta"
      v-if="canResponder && caso.conversa_id"
      :key="caso.conversa_id"
      :conversa-id="caso.conversa_id"
      :versao="emails?.length ?? 0"
      :enviados="enviados?.length ?? null"
      :ultimo-enviado="enviados?.at(-1)?.recebido_em ?? null"
      :rotulo="`${caso.protocolo} · ${nomeCurto(caso.nome)}`"
      :flags="flags"
      :can-responder="canResponder"
      :garantia-id="caso.garantia_id"
      @enviado="leitura.reler('emails', true)"
    />
  </div>
</template>
