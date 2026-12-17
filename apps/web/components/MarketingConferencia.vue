<script setup lang="ts">
/**
 * Tabela de Preços › Conferência (nasceu em Marketing, em 06/10/2026): a barra e o
 * conteúdo da aba aberta. As abas (a plataforma e Resumo | Horário | Conferência) são
 * do components/PrecosConferencia.vue. A permissão é a `marketing`.
 *
 *  - Resumo: a tabela é do ConferenciaResumoTabela (M-429); aqui, o andamento da
 *    rodada que está coletando, relido a cada 20 s só com a aba do navegador à vista;
 *  - Horário: o MarketingHorarios (M-428);
 *  - Conferência: as contas com tabela em Contas e quem entra (M-431).
 *
 * 04/12/2026 (M-427): a barra Layout | Excel | Atualizar | "Atualizado em". O
 * Layout escolhe os centros de custo (abre só com o departamento aberto na Tabela
 * de Preços) e o modo de exibição; o Atualizar, por plataforma ou Geral, ficou no
 * lugar do Tipo e do Gerar agora.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Ban, ChevronDown, Download, Loader2, RefreshCw } from 'lucide-vue-next'
import { PopoverClose, PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { apiErrMsg } from '~/lib/apiError'
import {
  ERROS_CONFERENCIA,
  coletaTerminou, contasTxt, ddmm, horaBr, nomeDoCabecalho,
  rotuloStatusColeta, tituloRelatorio, tomStatusColeta,
  type Coleta, type ContaConferencia, type DetalheExecucao, type ExecucaoResumo,
  type Plataforma,
} from '~/lib/conferencia'
import { consultaDoResumo, type ModoResumo, type PlataformaResumo } from '~/lib/conferenciaResumo'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

// Quem monta é o components/PrecosConferencia.vue, que tem as abas:
//  - plataforma: a aba aberta (trocou, a tela troca para a nova);
//  - aba: o que mostrar dela;
//  - departamento: o aberto na Tabela de Preços (o slug do ?dept=);
//  - centros: os botões de departamento dela, A–Z: os centros de custo do Layout
//    (sem /api/segments, a lista fixa da página, sem o segmentId). Quem tem a cerca
//    dos centros de custo (M-984) só tem os dela.
type Centro = { slug: string; nome: string; segmentId: string }
const props = defineProps<{
  plataforma: PlataformaResumo
  aba: 'resumo' | 'horario' | 'conferencia'
  departamento?: string
  centros: Centro[]
}>()

const { api } = useApi()
const toasts = useToasts()
const canEdit = useCan('marketing', 'edit')

// O prefixo continua o da Shopee (o router é um só): o marketplace vai no
// ?plataforma= da lista e das contas.
const BASE = '/api/marketing/conferencia-shopee'
// Enquanto coleta, relê a cada 20 s (contrato da tela).
const INTERVALO_ACOMPANHAMENTO = 20_000

// Classes por extenso pro Tailwind enxergar (lib/ não é varrido).
const PILL_TOM: Record<string, string> = {
  ok: 'pill-success', alerta: 'pill-warning', erro: 'pill-danger', andamento: 'pill-info', neutro: 'pill-muted',
}
const ROTULO_GRUPO: Record<string, string> = { celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }

// Quem coleta em cada marketplace, nas frases da tela: na Shopee é o robô do
// Mac pelo AdsPower; no ML e na Amazon é o servidor, pelas APIs e pelo Bling.
const COLETA_TXT: Record<Plataforma, string> = {
  shopee: 'O robô do Mac abre uma conta por vez.',
  ml: 'O servidor lê uma conta por vez: vendas e Ads pela API do Mercado Livre.',
  amazon: 'O servidor lê uma conta por vez: as vendas e o Ads já lido pelo robô do Mac.',
  tiktok: 'O robô do Mac lê afiliados e Ads, uma conta por vez; depois o servidor soma as vendas.',
}

// ---------- Layout: os centros de custo marcados e o modo de exibição (M-427)
// Valem para as 4 plataformas e as 3 abas; recarregar a página volta ao padrão.
//
// M-1001 (Prévia 179, 17/12/2026): o Resumo e o Excel recebem os centros pelo SLUG (o do botão do
// departamento), que todo mundo tem; o Horário, os centros marcados (casa pelo id da raiz ou pelo
// nome). Antes o filtro era pelo id do /api/segments, que pede a permissão Segmentos: sem ela não
// havia filtro, e quem só tem o Eletro via todos os centros. Quem tem a cerca dos centros de custo
// (o /me, `centros_departamentos`; null = administrador ou todos os centros) recebe a lista só com
// os dela, toda marcada, e manda sempre os marcados (o servidor cerca também, M-1000). Sem cerca e
// com todos marcados, vai sem filtro (todos), como antes. Só o administrador abre no departamento
// aberto (M-427); quem não é (com cerca ou com todos os centros) abre com todos os seus marcados, como
// via hoje (decisão da coordenadora da fila, 17/12/2026).
const auth = useAuthStore()
const comCerca = computed(() => auth.user?.centros_departamentos != null)
const slugsMarcados = ref<string[]>([])
const centrosMarcados = computed(() => props.centros.filter((c) => slugsMarcados.value.includes(c.slug)))
const filtroLigado = computed(() => centrosMarcados.value.length < props.centros.length)
// O que o Resumo, o Horário e o Excel recebem: undefined = todos (sem a prop).
const filtroCentros = computed(() => (comCerca.value || filtroLigado.value ? centrosMarcados.value : undefined))
const slugsDoFiltro = computed(() => filtroCentros.value?.map((c) => c.slug))

function marcarCentros(quais: Centro[]) {
  slugsMarcados.value = quais.map((c) => c.slug)
}
// O administrador: só o departamento aberto na Tabela de Preços (sem ele na lista, todos). Os outros:
// todos os seus centros.
watch([() => props.departamento, () => auth.isAdmin], ([slug, admin]) => {
  const dele = props.centros.filter((c) => c.slug === slug)
  marcarCentros(dele.length && admin ? dele : props.centros)
}, { immediate: true })
// Só o link de uma conta (ou o F5 nela) abre a tela já no Horário: com todos os centros, senão a
// conta do link podia ficar fora da lista e o mapa aberto seria o de outra.
if (props.aba === 'horario') marcarCentros(props.centros)

const MODOS: { chave: ModoResumo; rotulo: string }[] = [
  { chave: 'diario', rotulo: 'Diário' },
  { chave: 'mensal', rotulo: 'Mensal' },
  { chave: 'quinzenal', rotulo: 'Quinzenal' },
  { chave: 'semanal', rotulo: 'Semanal' },
]
const modo = ref<ModoResumo>('semanal')

// A linha do Layout com as opções à vista (uma por vez).
const linhaAberta = ref<'centros' | 'modo' | null>(null)
function abrirLinha(l: 'centros' | 'modo') {
  linhaAberta.value = linhaAberta.value === l ? null : l
}

// ---------- o Resumo ou o Horário aberto, e o texto cinza da barra de cada um

const aberta = ref<{ ler: () => unknown } | null>(null)
const atualizadoEm = ref('')
const contasNoHorario = ref<number | null>(null)

// ---------- a rodada coletando (relê a cada 20 s, só com a aba visível)

const rodada = ref<string | null>(null)
const andamento = ref<DetalheExecucao | null>(null)
const coletas = computed<Coleta[]>(() => andamento.value?.coletas ?? [])

// Só a última leitura pedida vale: a atrasada apagaria a rodada que acabou de começar.
let leituraRodada = 0
/** A rodada que está coletando na plataforma aberta. */
async function acharRodada() {
  const minha = ++leituraRodada
  const p = props.plataforma
  try {
    const r = await api<ExecucaoResumo[]>(`${BASE}/execucoes?limite=30&plataforma=${p}`)
    if (!desmontado && minha === leituraRodada) rodada.value = r.find((e) => e.status === 'coletando')?.id ?? null
  } catch {
    // Só o andamento não aparece: a tabela é lida à parte.
  }
}

let timer: number | undefined
let desmontado = false
async function acompanhar() {
  window.clearTimeout(timer)
  const id = rodada.value
  if (andamento.value?.execucao.id !== id) andamento.value = null
  if (!id || document.visibilityState === 'hidden') return
  try {
    const r = await api<DetalheExecucao>(`${BASE}/execucoes/${encodeURIComponent(id)}`)
    if (desmontado || id !== rodada.value) return
    if (r.execucao.status !== 'coletando') return terminou(r)
    andamento.value = r
  } catch {
    // Falhou uma releitura: a próxima resolve.
    if (desmontado || id !== rodada.value) return
  }
  window.clearTimeout(timer)
  timer = window.setTimeout(acompanhar, INTERVALO_ACOMPANHAMENTO)
}
watch(rodada, acompanhar)

/** A rodada acabou: a aba aberta relê os números (ou a Observação das contas). */
function terminou({ execucao }: DetalheExecucao) {
  rodada.value = null
  if (execucao.status === 'pronto') toasts.success('Conferência pronta')
  void aberta.value?.ler()
  if (contasNaTela.value) void carregarContas()
}

/** A rodada da agenda pode ter começado (ou acabado) enquanto ninguém olhava. */
function verRodada() {
  void (rodada.value ? acompanhar() : acharRodada())
}
/** Voltou para a aba do navegador. */
function voltou() {
  if (document.visibilityState === 'hidden') return
  verRodada()
  if (props.aba === 'resumo') void aberta.value?.ler()
  if (contasNaTela.value) void carregarContas()
}
watch(() => props.aba, (a) => {
  if (a === 'resumo') verRodada()
})
watch(() => props.plataforma, () => {
  rodada.value = null
  void acharRodada()
})
onMounted(() => {
  document.addEventListener('visibilitychange', voltou)
  void acharRodada()
})
onBeforeUnmount(() => {
  desmontado = true
  window.clearTimeout(timer)
  document.removeEventListener('visibilitychange', voltou)
})

const concluidas = computed(() => coletas.value.filter((c) => coletaTerminou(c.status)).length)
const pctConcluidas = computed(() =>
  coletas.value.length ? Math.round((concluidas.value / coletas.value.length) * 100) : 0,
)
const prazosTxt = computed(() => {
  const e = andamento.value?.execucao
  if (!e) return ''
  const frases: string[] = []
  if (e.esperar_afiliados_ate && e.afiliados_ate) {
    frases.push(`Espera os afiliados de ${ddmm(e.afiliados_ate)} até ${horaBr(e.esperar_afiliados_ate)}.`)
  }
  if (e.corte && e.prazo) {
    frases.push(`Conta nova só começa até ${horaBr(e.corte)}; o que faltar às ${horaBr(e.prazo)} fica de fora.`)
  } else if (e.corte) {
    frases.push(`Conta nova só começa até ${horaBr(e.corte)}.`)
  }
  return frases.join(' ')
})
function detalheColeta(c: Coleta): string {
  const partes: string[] = []
  if (c.erro) partes.push(c.erro)
  if (c.tentativas > 1) partes.push(`${c.tentativas}ª tentativa`)
  if (c.adiamentos > 0) {
    // adiamentos_perfil: só os de perfil em uso; o resto foi espera dos afiliados.
    const perfil = c.adiamentos_perfil ?? 0
    const motivo = perfil >= c.adiamentos ? 'perfil em uso'
      : perfil > 0 ? `${perfil}× perfil em uso, ${c.adiamentos - perfil}× esperando os afiliados`
        : 'esperando os afiliados'
    partes.push(`adiada ${c.adiamentos}× (${motivo})`)
  }
  if (c.concluido_em && coletaTerminou(c.status)) partes.push(`às ${horaBr(c.concluido_em)}`)
  return partes.join(' · ')
}

// ---------- Atualizar (M-424): uma plataforma ou Geral, com o Tipo decidido pelo servidor

const OPCOES_ATUALIZAR = [
  { chave: 'amazon', rotulo: 'Amazon' },
  { chave: 'geral', rotulo: 'Geral' },
  { chave: 'ml', rotulo: 'Mercado Livre' },
  { chave: 'shopee', rotulo: 'Shopee' },
  { chave: 'tiktok', rotulo: 'TikTok' },
]
const AVISO_DA_SITUACAO = { iniciada: 'success', ja_atualizando: 'warning', sem_leitura: 'warning', erro: 'error' } as const
const atualizando = ref(false)

async function atualizar(qual: string) {
  if (atualizando.value) return
  atualizando.value = true
  try {
    // Uma linha por plataforma pedida, com a mensagem pronta.
    const linhas = await api<{ situacao: keyof typeof AVISO_DA_SITUACAO; mensagem: string }[]>(
      `${BASE}/atualizar`, { method: 'POST', body: { plataforma: qual } },
    )
    for (const l of linhas) toasts[AVISO_DA_SITUACAO[l.situacao]](l.mensagem)
    // A rodada nova da plataforma aberta aparece no andamento.
    await acharRodada()
    void aberta.value?.ler()
  } catch (e: any) {
    toasts.error('Não consegui atualizar', apiErrMsg(e, ERROS_CONFERENCIA))
  } finally {
    atualizando.value = false
  }
}

// ---------- a rodada coletando: cancelar

const cancelando = ref(false)

async function cancelar() {
  const id = rodada.value
  if (!id || cancelando.value) return
  if (!window.confirm('Cancelar esta conferência? As contas que ainda não foram coletadas ficam de fora e não sai relatório.')) return
  cancelando.value = true
  try {
    await api(`${BASE}/execucoes/${encodeURIComponent(id)}/cancelar`, { method: 'POST' })
    toasts.success('Conferência cancelada')
    await acharRodada()
  } catch (err: any) {
    toasts.error('Não consegui cancelar', apiErrMsg(err, ERROS_CONFERENCIA))
  } finally {
    cancelando.value = false
  }
}

// ---------- Excel: a tabela do Resumo como está na tela (M-430)

const baixando = ref(false)

// Com responseType 'blob', o erro da API também chega como Blob: lê o JSON dele.
async function lerErroDeArquivo(e: any): Promise<any> {
  if (typeof Blob === 'undefined' || !(e?.data instanceof Blob)) return e
  let data: any = null
  try {
    data = JSON.parse(await e.data.text())
  } catch {
    // corpo que não é JSON (proxy fora do ar, por exemplo): fica a mensagem padrão
  }
  return { data, message: e?.message, status: e?.status, statusCode: e?.statusCode }
}

function salvarBlob(arquivo: Blob, nome: string) {
  const href = URL.createObjectURL(arquivo)
  const a = document.createElement('a')
  a.href = href
  a.download = nome
  document.body.appendChild(a)
  a.click()
  a.remove()
  // Revogar na hora corta o download em alguns navegadores.
  window.setTimeout(() => URL.revokeObjectURL(href), 60_000)
}

async function baixarExcel() {
  baixando.value = true
  let nome = 'conferencia.xlsx'
  try {
    const q = consultaDoResumo(props.plataforma, modo.value, slugsDoFiltro.value)
    const arquivo = await api<Blob>(`${BASE}/resumo.xlsx?${q}`, {
      responseType: 'blob',
      onResponse({ response }: { response: Response }) {
        nome = nomeDoCabecalho(response.headers.get('Content-Disposition')) || nome
      },
    })
    salvarBlob(arquivo, nome)
  } catch (e: any) {
    toasts.error('Não deu para baixar o Excel', apiErrMsg(await lerErroDeArquivo(e), ERROS_CONFERENCIA))
  } finally {
    baixando.value = false
  }
}

// ---------- Conferência: as contas com tabela em Contas (M-431)

// As colunas, na ordem de fábrica (a do "Ordem original"). M-480 (04/12/2026): arrastando a linha no
// Layout (peça comum, M-470), elas mudam de lugar. A ordem fica só na memória, como as caixinhas, que
// não mexem nela.
const COLUNAS = ['Conta', 'Centro de custo', 'Conferência', 'Perfil', 'Observação']
// A largura e o lado de cada uma. No celular a Observação não fica parada: cobriria as outras.
const CLASSE_COLUNA: Record<string, string> = {
  Conta: 'w-[240px] text-left max-sm:w-[130px]',
  'Centro de custo': 'w-[200px] text-center',
  Conferência: 'w-[160px] text-center',
  Perfil: 'w-[200px] text-center',
  Observação: 'text-center max-sm:static',
}
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: null, chaveDe: (c) => c })
const colunas = ref([...COLUNAS])
// O cabeçalho e as linhas andam por esta lista.
const colunasNaTela = computed(() => colunasOrdenadas.value.filter((c) => colunas.value.includes(c)))

const contas = ref<ContaConferencia[] | null>(null)
const contasErro = ref<string | null>(null)
// As contas com a caixinha na fila de gravação: travadas até o servidor responder.
const marcando = ref<string[]>([])
// A conta com o nome aberto para editar, o texto do campo e o nome com que ele abriu.
const editando = ref<string | null>(null)
const nomeNovo = ref('')
let nomeAberto = ''
// Salvamento que falhou: a caixinha redesenha e volta ao que está salvo — senão mostraria a
// escolha que não pegou.
const versaoContas = ref(0)

const comparar = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
// Com a cerca (M-1001), só as dos centros dela mesmo com todos marcados (o servidor já manda só elas).
const contasVisiveis = computed(() => (contas.value ?? [])
  .filter((c) => !filtroCentros.value
    || c.centros_custo.some((nome) => filtroCentros.value?.some((m) => comparar(m.nome, nome) === 0))))
const contador = computed(() =>
  `${contasTxt(contasVisiveis.value.length)} · ${contasVisiveis.value.filter((c) => c.ativo).length} na conferência`)

// Uma gravação por vez: a mudança feita enquanto outra grava espera a vez dela.
let fila: Promise<void> = Promise.resolve()
// Só a última leitura pedida vale.
let leituraContas = 0
async function carregarContas() {
  const minha = ++leituraContas
  contasErro.value = null
  try {
    // Lida no meio das gravações, a lista traria as caixinhas de antes delas.
    await fila
    const r = await api<ContaConferencia[]>(`${BASE}/contas?plataforma=${props.plataforma}&sem_cadastro=true`)
    if (minha !== leituraContas) return
    // Lista já na tela: só a Observação muda. Linha que anda fecha o nome que está sendo digitado, e a
    // caixinha marcada durante a leitura voltaria.
    contas.value = contas.value?.map((c) => ({
      ...c, observacao_coleta: (r.find((x) => chaveConta(x) === chaveConta(c)) ?? c).observacao_coleta,
    })) ?? r.sort((a, b) => comparar(a.nome, b.nome))
  } catch (e: any) {
    if (minha === leituraContas) contasErro.value = apiErrMsg(e, ERROS_CONFERENCIA)
  }
}
const contasNaTela = computed(() => props.aba === 'conferencia' && canEdit.value)
// Abriu a aba ou trocou a plataforma: a lista é lida de novo.
watch([contasNaTela, () => props.plataforma], () => {
  contas.value = null
  if (contasNaTela.value) void carregarContas()
}, { immediate: true })

// A conta de Contas que ainda não tem cadastro na conferência vem sem id.
const chaveConta = (c: ContaConferencia) => c.id ?? c.store_info_id ?? c.nome

type CamposConta = Partial<Pick<ContaConferencia, 'nome' | 'ativo'>>
function salvarConta(c: ContaConferencia, campos: CamposConta) {
  fila = fila.then(() => gravarConta(c, campos))
  return fila
}
async function gravarConta(c: ContaConferencia, campos: CamposConta) {
  try {
    const r = c.id
      ? await api<ContaConferencia>(`${BASE}/contas/${encodeURIComponent(c.id)}`, { method: 'PUT', body: campos })
      // Sem cadastro: marcar cria.
      : await api<ContaConferencia>(`${BASE}/contas`, {
          method: 'POST', body: { plataforma: c.plataforma, store_info_id: c.store_info_id },
        })
    // Trocou de plataforma enquanto salvava: a lista da outra ainda não foi lida e continua assim.
    if (contas.value) contas.value = contas.value.map((x) => (chaveConta(x) === chaveConta(c) ? r : x))
    toasts.success('Conta salva', `${r.nome}: vale a partir da próxima conferência.`)
  } catch (e: any) {
    versaoContas.value++
    toasts.error('Não consegui salvar a conta', apiErrMsg(e, ERROS_CONFERENCIA))
  }
}
async function marcar(c: ContaConferencia) {
  const chave = chaveConta(c)
  marcando.value.push(chave)
  await salvarConta(c, { ativo: !c.ativo })
  marcando.value = marcando.value.filter((x) => x !== chave)
}
function abrirNome(c: ContaConferencia) {
  editando.value = c.id
  nomeNovo.value = nomeAberto = c.nome
}
const focar = ({ el }: { el: any }) => el.focus()
function salvarNome(c: ContaConferencia) {
  // Esc: o campo já fechou, e o navegador ainda avisa que ele perdeu o foco.
  if (editando.value !== c.id) return
  editando.value = null
  const nome = nomeNovo.value.trim()
  if (nome && nome !== nomeAberto) void salvarConta(c, { nome })
}
</script>

<template>
  <div class="min-w-0 space-y-3">
    <!-- a barra das 4 plataformas e das 3 abas (M-427), no desenho da barra da Tabela de Preços -->
    <div class="flex flex-wrap items-center gap-2" data-barra-conferencia>
      <PopoverRoot @update:open="linhaAberta = null">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="filtroLigado && 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground'"
            data-acao="layout"
          >
            Layout
            <ChevronDown class="ml-1 size-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom" align="start" :side-offset="4" :collision-padding="8"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
            data-menu-layout
          >
            <div v-if="aba === 'conferencia'" class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1">
              <button type="button" class="text-primary hover:underline" @click="colunas = [...COLUNAS]">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="colunas = []">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="ordemOriginal()">Ordem original</button>
            </div>
            <!-- M-480: na Conferência, as colunas na ordem da tabela, cada uma num bloco que se arrasta
                 (a caixa aberta dos centros vai junto). No Resumo e no Horário, só o Centro de custo, parado. -->
            <div
              v-for="col in aba === 'conferencia' ? colunasOrdenadas : ['Centro de custo']"
              :key="col"
              :class="aba === 'conferencia' && classeDaColuna(col)"
              :style="estiloDaColuna(col)"
              :data-ordem-item="aba === 'conferencia' ? col : undefined"
            >
              <div
                class="flex h-6 items-center justify-between gap-2 rounded px-1 hover:bg-muted/50"
                :class="aba === 'conferencia' && 'ordem-linha'"
                @pointerdown="aba === 'conferencia' && pegarColuna(col, $event)"
              >
                <template v-if="aba === 'conferencia'">
                  <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true" />
                  <label class="flex h-full flex-1 cursor-pointer items-center gap-2">
                    <input v-model="colunas" type="checkbox" class="size-4 shrink-0 accent-primary" :value="col">
                    {{ col }}
                  </label>
                </template>
                <template v-else>{{ col }}</template>
                <button
                  v-if="col === 'Centro de custo'" type="button"
                  class="text-[11px] text-primary hover:underline" :class="filtroLigado ? 'font-bold' : 'font-medium'"
                  :aria-expanded="linhaAberta === 'centros'"
                  @click="abrirLinha('centros')"
                >
                  {{ filtroLigado ? 'Filtro ligado' : 'Filtrar' }}
                </button>
              </div>
              <div v-if="col === 'Centro de custo' && linhaAberta === 'centros'" class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1">
                <div class="flex h-6 items-center gap-2">
                  <button type="button" class="text-primary hover:underline" @click="marcarCentros(centros)">Marcar todas</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" @click="marcarCentros([])">Limpar</button>
                </div>
                <label v-for="c in centros" :key="c.slug" class="flex h-6 cursor-pointer items-center gap-2">
                  <input v-model="slugsMarcados" type="checkbox" class="size-4 shrink-0 accent-primary" :value="c.slug">
                  <span class="truncate">{{ c.nome }}</span>
                </label>
              </div>
            </div>
            <template v-if="aba === 'resumo'">
              <div class="flex h-6 items-center justify-between gap-2 rounded px-1 hover:bg-muted/50">
                Modo de exibição
                <button
                  type="button" class="text-[11px] font-bold text-primary hover:underline"
                  :aria-expanded="linhaAberta === 'modo'"
                  @click="abrirLinha('modo')"
                >
                  {{ MODOS.find((m) => m.chave === modo)?.rotulo }}
                </button>
              </div>
              <div v-if="linhaAberta === 'modo'" class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1">
                <!-- escolha única: clicar na marcada não desmarca -->
                <label v-for="m in MODOS" :key="m.chave" class="flex h-6 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox" class="size-4 shrink-0 accent-primary" :checked="modo === m.chave"
                    @change="modo = m.chave; ($event.target as HTMLInputElement).checked = true"
                  >
                  {{ m.rotulo }}
                </label>
              </div>
            </template>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <button
        v-if="aba === 'resumo'"
        type="button" class="btn btn-sm h-7 py-0" :disabled="baixando"
        @click="baixarExcel"
      >
        <Loader2 v-if="baixando" class="mr-1 size-4 animate-spin" />
        <Download v-else class="mr-1 size-4" />
        Excel
      </button>

      <PopoverRoot v-if="canEdit">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="atualizando" data-acao="atualizar">
            <Loader2 v-if="atualizando" class="mr-1 size-4 animate-spin" />
            <RefreshCw v-else class="mr-1 size-4" />
            Atualizar
            <ChevronDown class="ml-1 size-3" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom" align="start" :side-offset="4" :collision-padding="8"
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg"
            data-menu-atualizar
          >
            <!-- no celular, 40px como os outros botões do site: o toque já começa a coleta -->
            <PopoverClose
              v-for="o in OPCOES_ATUALIZAR" :key="o.chave"
              class="flex h-6 w-full items-center rounded px-1 hover:bg-muted/50 max-lg:h-10"
              @click="atualizar(o.chave)"
            >
              {{ o.rotulo }}
            </PopoverClose>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>

      <span v-if="aba === 'resumo'" class="text-xs text-muted-foreground" data-atualizado-em>{{ atualizadoEm }}</span>
      <span v-else-if="aba === 'horario' && contasNoHorario != null" class="text-xs text-muted-foreground">{{ contasTxt(contasNoHorario) }}</span>
      <span v-else-if="aba === 'conferencia' && contas" class="text-xs text-muted-foreground">{{ contador }}</span>
    </div>

    <template v-if="aba === 'resumo'">
      <!-- andamento da coleta -->
      <section v-if="andamento" class="space-y-3 rounded-xl border bg-card p-4">
        <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
          <h3 class="text-sm font-semibold">Coletando as contas</h3>
          <span class="text-xs text-muted-foreground">
            {{ concluidas }} de {{ coletas.length }} concluídas · {{ tituloRelatorio(andamento.execucao.semanas, plataforma) }}
          </span>
          <span class="text-xs text-muted-foreground">· atualiza sozinho a cada 20 s</span>
          <button
            v-if="canEdit"
            type="button" class="btn btn-sm ml-auto h-7 py-0 text-red-600 dark:text-red-400"
            :disabled="cancelando" @click="cancelar"
          >
            <Loader2 v-if="cancelando" class="mr-1 size-3.5 animate-spin" />
            <Ban v-else class="mr-1 size-3.5" />
            Cancelar
          </button>
        </div>
        <p class="text-xs text-muted-foreground">{{ COLETA_TXT[plataforma] }} {{ prazosTxt }}</p>
        <div class="h-1.5 overflow-hidden rounded-full bg-muted">
          <div class="h-full rounded-full bg-primary transition-all" :style="{ width: `${pctConcluidas}%` }" />
        </div>
        <!-- 02/12/2026 (M-239): tabela no padrão do tema (.tabela-padrao) com UMA moldura, a de fora.
             Baixa (rola por dentro): fica aberta a coleta inteira, sem empurrar o Resumo -->
        <div class="max-h-52 overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao apoio w-full min-w-[560px]">
            <thead>
              <tr>
                <th>Conta</th>
                <th>Grupo</th>
                <th>Situação</th>
                <th>Detalhe</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!coletas.length">
                <td colspan="4" class="py-4 text-center text-muted-foreground">Nenhuma conta nesta conferência.</td>
              </tr>
              <tr v-for="c in coletas" :key="c.id">
                <td>{{ c.nome }}</td>
                <td>{{ ROTULO_GRUPO[c.grupo] ?? c.grupo }}</td>
                <td>
                  <span :class="PILL_TOM[tomStatusColeta(c.status)]">
                    <Loader2 v-if="c.status === 'coletando'" class="size-3 animate-spin" />
                    {{ rotuloStatusColeta(c.status, plataforma) }}
                  </span>
                </td>
                <td class="max-w-[24rem] text-left">
                  <span class="line-clamp-2 break-words" :title="detalheColeta(c)">{{ detalheColeta(c) || '—' }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <ConferenciaResumoTabela
        ref="aberta" :plataforma="plataforma" :modo="modo" :centros="slugsDoFiltro"
        @atualizado="atualizadoEm = $event"
      />
    </template>

    <!-- HORÁRIO: as contas e o mapa dos anúncios de cada uma -->
    <MarketingHorarios
      v-else-if="aba === 'horario'"
      ref="aberta" :plataforma="plataforma" :centros="filtroCentros"
      @contas="contasNoHorario = $event"
    />

    <!-- CONFERÊNCIA: as contas e quem entra (só quem edita) -->
    <p v-else-if="!canEdit" class="rounded-md border p-6 text-center text-sm text-muted-foreground">
      Só quem edita o Marketing vê as contas da conferência.
    </p>
    <div
      v-else-if="contasErro && !contas"
      class="flex flex-wrap items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
    >
      <span>Não consegui carregar as contas ({{ contasErro }}).</span>
      <button class="btn btn-xs" @click="carregarContas">Tentar de novo</button>
    </div>
    <div v-else-if="!contas" class="space-y-2" aria-busy="true">
      <div v-for="i in 4" :key="i" class="h-9 animate-pulse rounded-md bg-muted/40" />
    </div>
    <p v-else-if="!colunas.length" class="text-sm text-muted-foreground">Nenhuma coluna marcada no Layout.</p>
    <!-- rola por dentro, com o cabeçalho parado: vai até perto do fim da janela. Parada em 1º, a Observação
         não fica com a largura das escondidas: cobriria as outras (as 5 à vista seguem com 1100px). -->
    <div v-else class="max-h-[max(320px,calc(100vh-406px))] overflow-auto rounded border-[0.75px]">
      <table class="tabela-padrao w-full table-fixed" :class="colunas.includes('Observação') && 'min-w-[1100px]'" aria-label="Contas da conferência"
        :style="colunasNaTela[0] === 'Observação' && { minWidth: `${100 + 200 * colunasNaTela.length}px` }"
      >
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- a 1ª coluna à vista (aqui e nas linhas) fica parada ao rolar para o lado -->
            <th v-for="(col, i) in colunasNaTela" :key="col" class="px-2 py-2" :class="[CLASSE_COLUNA[col], i === 0 && 'sticky left-0']" v-bind="cabecalhoDaColuna(col)">{{ col }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!contasVisiveis.length">
            <td :colspan="colunas.length" class="h-[34px] text-center">—</td>
          </tr>
          <tr v-for="c in contasVisiveis" :key="chaveConta(c)" class="h-[34px]">
            <td v-for="(col, i) in colunasNaTela" :key="col" class="px-2 py-1" :class="[CLASSE_COLUNA[col], i === 0 && 'sticky left-0 bg-background']">
              <template v-if="col === 'Conta'">
                <!-- sem cadastro não tem nome para trocar -->
                <template v-if="!c.id">{{ c.nome }}</template>
                <input
                  v-else-if="editando === c.id" v-model="nomeNovo"
                  class="w-full rounded bg-background px-1 outline-none ring-1 ring-ring"
                  maxlength="60" aria-label="Conta"
                  @vue:mounted="focar"
                  @keydown.enter="($event.target as HTMLInputElement).blur()"
                  @keydown.esc="editando = null"
                  @blur="salvarNome(c)"
                >
                <button v-else type="button" class="block w-full truncate text-left" @click="abrirNome(c)">{{ c.nome }}</button>
              </template>
              <template v-else-if="col === 'Centro de custo'">{{ c.centros_custo.join(', ') || '—' }}</template>
              <input
                v-else-if="col === 'Conferência'"
                :key="versaoContas"
                type="checkbox" class="size-4 align-middle accent-primary" :aria-label="`${c.nome} na conferência`"
                :checked="c.ativo" :disabled="marcando.includes(chaveConta(c)) || !(c.id || c.store_info_id)"
                @change="marcar(c)"
              >
              <template v-else-if="col === 'Perfil'">{{ c.adspower_user_id || '—' }}</template>
              <template v-else-if="col === 'Observação'">{{ c.observacao_coleta || '—' }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
/* ── tabela de apoio (lojas coletando): só o recuo das células ── */
.apoio > thead > tr > th { padding: 0.45rem 0.6rem; }
.apoio > tbody > tr > td { padding: 0.4rem 0.6rem; }
</style>
