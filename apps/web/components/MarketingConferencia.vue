<script setup lang="ts">
/**
 * Tabela de Preços › Conferência (nasceu em Marketing, em 06/10/2026): a barra e o
 * conteúdo da aba aberta. As abas (a plataforma e Resumo | Horário | Conferência) são
 * do components/PrecosConferencia.vue. A permissão é a `marketing`.
 *
 *  - Resumo: a tabela é do ConferenciaResumoTabela (M-429); aqui, o andamento da
 *    rodada que está coletando, relido a cada 20 s só com a aba do navegador à vista;
 *  - Horário: o MarketingHorarios (M-428);
 *  - Conferência: as contas (quem entra, grupo e nome).
 *
 * 04/12/2026 (M-427): a barra Layout | Excel | Atualizar | "Atualizado em". O
 * Layout escolhe os centros de custo (abre só com o departamento aberto na Tabela
 * de Preços) e o modo de exibição; o Atualizar, por plataforma ou Geral, ficou no
 * lugar do Tipo e do Gerar agora.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Ban, ChevronDown, ChevronRight, Download, Loader2, RefreshCw } from 'lucide-vue-next'
import { PopoverClose, PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { apiErrMsg } from '~/lib/apiError'
import {
  ERROS_CONFERENCIA, GRUPOS_PLANILHA,
  coletaTerminou, contasTxt, ddmm, horaBr, infoPlataforma, nomeDoCabecalho,
  rotuloStatusColeta, tituloRelatorio, tomStatusColeta,
  type Coleta, type ContaConferencia, type DetalheExecucao, type ExecucaoResumo,
  type IntegracaoConferencia, type Plataforma,
} from '~/lib/conferencia'
import { consultaDoResumo, type ModoResumo, type PlataformaResumo } from '~/lib/conferenciaResumo'

// Quem monta é o components/PrecosConferencia.vue, que tem as abas:
//  - plataforma: a aba aberta (trocou, a tela troca para a nova);
//  - aba: o que mostrar dela;
//  - departamento: o aberto na Tabela de Preços (o slug do ?dept=);
//  - centros: os botões de departamento dela, A–Z: os centros de custo do Layout
//    (sem /api/segments, a lista fixa da página, sem o segmentId).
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
  amazon: 'O servidor lê uma conta por vez: só as vendas (o Ads da Amazon ainda aguarda acesso).',
}

// ---------- Layout: os centros de custo marcados e o modo de exibição (M-427)
// Valem para as 4 plataformas e as 3 abas; recarregar a página volta ao padrão.

// O Resumo, o Horário e o Excel filtram pelo id: sem /api/segments não há filtro.
const temIds = computed(() => props.centros.every((c) => c.segmentId))
const slugsMarcados = ref<string[]>([])
const centrosMarcados = computed(() =>
  props.centros.filter((c) => !temIds.value || slugsMarcados.value.includes(c.slug)))
const filtroLigado = computed(() => centrosMarcados.value.length < props.centros.length)
const idsMarcados = computed(() => (temIds.value ? centrosMarcados.value.map((c) => c.segmentId) : undefined))

function marcarCentros(quais: Centro[]) {
  slugsMarcados.value = quais.map((c) => c.slug)
}
// Só o departamento aberto na Tabela de Preços; sem ele na lista, todos.
watch(() => props.departamento, (slug) => {
  const dele = props.centros.filter((c) => c.slug === slug)
  marcarCentros(dele.length ? dele : props.centros)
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
/** A rodada que está coletando na plataforma aberta (o TikTok ainda não tem). */
async function acharRodada() {
  const minha = ++leituraRodada
  const p = props.plataforma
  if (p === 'tiktok') return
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

/** A rodada acabou: a aba aberta relê os números. */
function terminou({ execucao }: DetalheExecucao) {
  rodada.value = null
  if (execucao.status === 'pronto') toasts.success('Conferência pronta')
  void aberta.value?.ler()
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
    const q = consultaDoResumo(props.plataforma, modo.value, idsMarcados.value)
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

// ---------- contas (quem entra, grupo e nome)

const contasAberto = ref(true)
const contas = ref<ContaConferencia[] | null>(null)
const contasCarregando = ref(false)
const contasErro = ref<string | null>(null)
const salvandoConta = ref<string | null>(null)
// Rascunho do nome de cada conta: só vai pro servidor no Enter ou ao sair do campo.
const nomes = ref<Record<string, string>>({})
// ML e Amazon: o mesmo rascunho para o id da loja do Bling.
const lojas = ref<Record<string, string>>({})
// As integrações do DaVinci deste marketplace, para ligar a uma conta (ML/Amazon).
const integracoes = ref<IntegracaoConferencia[] | null>(null)
// Salvamento que falhou (ou foi ignorado): as linhas redesenham e o select e a
// caixinha voltam ao que está salvo — senão mostrariam a escolha que não pegou.
const versaoContas = ref(0)

// M-23 (23/11/2026): as contas por grupo na ordem das colunas da planilha
// (Celular antes de Mala, a ordem alfabética de todas as telas) e, dentro do
// grupo, A–Z. Antes a Mala vinha primeiro.
function posicaoGrupo(g: string): number {
  const i = GRUPOS_PLANILHA.findIndex((x) => x.chave === g)
  return i < 0 ? GRUPOS_PLANILHA.length : i
}
const contasOrdenadas = computed(() => [...(contas.value ?? [])].sort((a, b) =>
  posicaoGrupo(a.grupo) - posicaoGrupo(b.grupo)
  || a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }),
))

async function carregarContas() {
  const p = props.plataforma
  if (p === 'tiktok') {
    contas.value = []
    return
  }
  contasCarregando.value = true
  contasErro.value = null
  if (p !== 'shopee') void carregarIntegracoes(p)
  try {
    const r = await api<ContaConferencia[]>(`${BASE}/contas?plataforma=${p}`)
    if (p !== props.plataforma) return
    // Conta sem cadastro na conferência vem sem id (M-423): não dá para editar aqui, fica fora até a M-431.
    contas.value = (Array.isArray(r) ? r : []).filter((c) => c.id)
    nomes.value = Object.fromEntries(contas.value.map((c) => [c.id, c.nome]))
    lojas.value = Object.fromEntries(contas.value.map((c) => [c.id, c.bling_loja_id ?? '']))
  } catch (e: any) {
    if (p === props.plataforma) contasErro.value = apiErrMsg(e, ERROS_CONFERENCIA)
  } finally {
    if (p === props.plataforma) contasCarregando.value = false
  }
}
async function carregarIntegracoes(p: Plataforma) {
  try {
    const r = await api<IntegracaoConferencia[]>(`${BASE}/contas/integracoes?plataforma=${p}`)
    if (p === props.plataforma) integracoes.value = Array.isArray(r) ? r : []
  } catch {
    // Sem a lista, a tela mostra só o nome da integração ligada (sem o select).
  }
}
const contasNaTela = computed(() => props.aba === 'conferencia' && contasAberto.value && canEdit.value)
watch(contasNaTela, (naTela) => {
  if (naTela && !contas.value && !contasCarregando.value) void carregarContas()
}, { immediate: true })
// Cada marketplace tem as suas contas: trocou, as do outro saem (e as deste
// entram, se a lista estiver na tela).
watch(() => props.plataforma, () => {
  contas.value = null
  nomes.value = {}
  lojas.value = {}
  integracoes.value = null
  contasErro.value = null
  contasCarregando.value = false
  if (contasNaTela.value) void carregarContas()
})
// No ML e na Amazon a conta vem de uma integração do DaVinci (não de um perfil
// do AdsPower): é ela que a tabela mostra.
const contasPorIntegracao = computed(() => props.plataforma === 'ml' || props.plataforma === 'amazon')
/**
 * Conta do ML/Amazon sem a integração do DaVinci ou sem a loja do Bling não tem
 * de onde ler (Ads / vendas): não dá pra colocar na conferência.
 */
function semVinculo(c: ContaConferencia): boolean {
  return contasPorIntegracao.value && (!c.integration_id || !c.bling_loja_id)
}
/** Outra conta da lista já usa essa integração (o servidor recusa com integracao_em_uso). */
function usadaPor(integracaoId: string, contaId: string): string | null {
  return (contas.value ?? []).find((x) => x.id !== contaId && x.integration_id === integracaoId)?.nome ?? null
}

type CamposConta = Partial<Pick<ContaConferencia, 'nome' | 'grupo' | 'ativo' | 'integration_id' | 'bling_loja_id'>>
async function salvarConta(c: ContaConferencia, campos: CamposConta) {
  if (salvandoConta.value) {
    versaoContas.value++
    return
  }
  salvandoConta.value = c.id
  try {
    const r = await api<ContaConferencia>(`${BASE}/contas/${encodeURIComponent(c.id)}`, { method: 'PUT', body: campos })
    const nova: ContaConferencia = r && typeof r === 'object' && 'id' in r ? r : { ...c, ...campos }
    // Trocou de plataforma enquanto salvava: a lista da outra ainda não foi lida e continua assim.
    if (contas.value) contas.value = contas.value.map((x) => (x.id === c.id ? nova : x))
    nomes.value = { ...nomes.value, [c.id]: nova.nome }
    lojas.value = { ...lojas.value, [c.id]: nova.bling_loja_id ?? '' }
    toasts.success('Conta salva', `${nova.nome}: vale a partir da próxima conferência.`)
  } catch (e: any) {
    nomes.value = { ...nomes.value, [c.id]: c.nome }
    lojas.value = { ...lojas.value, [c.id]: c.bling_loja_id ?? '' }
    versaoContas.value++
    toasts.error('Não consegui salvar a conta', apiErrMsg(e, ERROS_CONFERENCIA))
  } finally {
    salvandoConta.value = null
  }
}
/** Integração escolhida no select ('' = desligar). */
function salvarIntegracao(c: ContaConferencia, id: string) {
  const nova = id || null
  if (nova !== (c.integration_id ?? null)) void salvarConta(c, { integration_id: nova })
}
/** Loja do Bling: só número (o servidor recusa o resto); vazio desliga. */
function salvarLoja(c: ContaConferencia) {
  const v = (lojas.value[c.id] ?? '').trim()
  if (v && !/^\d{1,20}$/.test(v)) {
    lojas.value = { ...lojas.value, [c.id]: c.bling_loja_id ?? '' }
    toasts.error('Id da loja inválido', 'O id da loja é só número (ex.: 204438129).')
    return
  }
  if (v !== (c.bling_loja_id ?? '')) void salvarConta(c, { bling_loja_id: v || null })
}
function salvarNome(c: ContaConferencia) {
  const n = (nomes.value[c.id] ?? '').trim()
  if (!n) {
    nomes.value = { ...nomes.value, [c.id]: c.nome }
    return
  }
  if (n !== c.nome) void salvarConta(c, { nome: n })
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
            <div class="flex h-6 items-center justify-between gap-2 rounded px-1 hover:bg-muted/50">
              Centro de custo
              <button
                v-if="temIds" type="button"
                class="text-[11px] text-primary hover:underline" :class="filtroLigado ? 'font-bold' : 'font-medium'"
                :aria-expanded="linhaAberta === 'centros'"
                @click="abrirLinha('centros')"
              >
                {{ filtroLigado ? 'Filtro ligado' : 'Filtrar' }}
              </button>
            </div>
            <div v-if="linhaAberta === 'centros'" class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1">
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
    </div>

    <template v-if="aba === 'resumo'">
      <!-- andamento da coleta -->
      <section v-if="andamento && plataforma !== 'tiktok'" class="space-y-3 rounded-xl border bg-card p-4">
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
        ref="aberta" :plataforma="plataforma" :modo="modo" :centros="idsMarcados"
        @atualizado="atualizadoEm = $event"
      />
    </template>

    <!-- HORÁRIO: as contas e o mapa dos anúncios de cada uma -->
    <MarketingHorarios
      v-else-if="aba === 'horario'"
      ref="aberta" :plataforma="plataforma" :centros="idsMarcados"
      @contas="contasNoHorario = $event"
    />

    <!-- CONFERÊNCIA: as contas, quem entra, em que grupo e com que nome (só quem edita) -->
    <p v-else-if="!canEdit" class="rounded-md border p-6 text-center text-sm text-muted-foreground">
      Só quem edita o Marketing vê as contas da conferência.
    </p>
    <section v-else class="rounded-xl border bg-card">
      <button
        class="flex w-full flex-wrap items-center gap-x-2 gap-y-0.5 px-4 py-3 text-left text-sm font-semibold"
        :aria-expanded="contasAberto"
        @click="contasAberto = !contasAberto"
      >
        <ChevronRight class="size-4 shrink-0 transition-transform" :class="contasAberto && 'rotate-90'" />
        Contas da conferência
        <span class="text-xs font-normal text-muted-foreground">{{ plataforma === 'tiktok' ? 'TikTok' : infoPlataforma(plataforma).rotulo }} · quem entra, em que grupo e com que nome</span>
      </button>
      <div v-if="contasAberto" class="space-y-2 border-t p-4">
        <p class="text-xs text-muted-foreground">
          Vale a partir da próxima conferência — relatório já gerado não muda. Eletro não é conta: sai dos produtos de
          eletro das contas de Celular.
          <template v-if="contasPorIntegracao">
            Cada conta {{ infoPlataforma(plataforma).da }} lê o Ads da integração do DaVinci e as vendas da loja; sem as duas
            ligadas, a conta não entra.
          </template>
        </p>
        <div v-if="contasCarregando && !contas" class="space-y-2" aria-busy="true">
          <div v-for="i in 4" :key="i" class="h-9 animate-pulse rounded-md bg-muted/40" />
        </div>
        <div
          v-else-if="contasErro && !contas"
          class="flex flex-wrap items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
        >
          <span>Não consegui carregar as contas ({{ contasErro }}).</span>
          <button class="btn btn-xs" @click="carregarContas">Tentar de novo</button>
        </div>
        <div v-else-if="contas" class="overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao apoio w-full" :class="contasPorIntegracao ? 'min-w-[760px]' : 'min-w-[640px]'">
            <thead>
              <tr>
                <th>Nome no relatório</th>
                <th>Grupo</th>
                <th>Entra na conferência</th>
                <template v-if="contasPorIntegracao">
                  <th>Integração no DaVinci</th>
                  <th>Loja</th>
                </template>
                <template v-else>
                  <th>Perfil AdsPower</th>
                  <th>Conta no DaVinci</th>
                </template>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!contasOrdenadas.length">
                <td colspan="5" class="py-4 text-center text-muted-foreground">{{ plataforma === 'tiktok' ? '—' : 'Nenhuma conta cadastrada.' }}</td>
              </tr>
              <tr v-for="c in contasOrdenadas" :key="`${c.id}:${versaoContas}`" :class="!c.ativo && 'text-muted-foreground'">
                <td>
                  <input
                    v-model="nomes[c.id]"
                    class="campo-celula h-8 w-40 px-2 text-left"
                    maxlength="60"
                    aria-label="Nome no relatório"
                    :disabled="salvandoConta === c.id"
                    @keydown.enter="($event.target as HTMLInputElement).blur()"
                    @change="salvarNome(c)"
                  >
                </td>
                <td>
                  <select
                    :value="c.grupo"
                    class="campo-celula h-8 px-2"
                    aria-label="Grupo"
                    :disabled="salvandoConta === c.id"
                    @change="(e) => salvarConta(c, { grupo: (e.target as HTMLSelectElement).value as 'mala' | 'celular' })"
                  >
                    <option value="celular">Celular</option>
                    <option value="mala">Mala</option>
                  </select>
                </td>
                <td>
                  <label
                    class="inline-flex items-center gap-1.5"
                    :class="semVinculo(c) && !c.ativo ? 'cursor-not-allowed' : 'cursor-pointer'"
                    :title="semVinculo(c) && !c.ativo ? 'Falta ligar a integração do DaVinci e a loja: sem elas não tem de onde ler os números' : undefined"
                  >
                    <input
                      type="checkbox" class="size-4 accent-primary"
                      :checked="c.ativo"
                      :disabled="salvandoConta === c.id || (semVinculo(c) && !c.ativo)"
                      @change="salvarConta(c, { ativo: !c.ativo })"
                    >
                    {{ c.ativo ? 'sim' : 'não' }}
                    <Loader2 v-if="salvandoConta === c.id" class="size-3 animate-spin" />
                  </label>
                </td>
                <template v-if="contasPorIntegracao">
                  <td class="max-w-[18rem]">
                    <!-- a lista das integrações deste marketplace; sem ela (falhou), só o nome -->
                    <select
                      v-if="integracoes"
                      :value="c.integration_id ?? ''"
                      class="campo-celula h-8 w-56 max-w-full px-2"
                      aria-label="Integração no DaVinci"
                      :disabled="salvandoConta === c.id"
                      @change="(e) => salvarIntegracao(c, (e.target as HTMLSelectElement).value)"
                    >
                      <option value="">— sem integração —</option>
                      <option v-if="c.integration_id && !integracoes.some((i) => i.id === c.integration_id)" :value="c.integration_id">
                        {{ c.integracao_nome || 'integração ligada' }}
                      </option>
                      <option v-for="i in integracoes" :key="i.id" :value="i.id" :disabled="!!usadaPor(i.id, c.id)">
                        {{ i.nome }}{{ i.arquivada ? ' (arquivada)' : '' }}{{ usadaPor(i.id, c.id) ? ` — já em ${usadaPor(i.id, c.id)}` : '' }}
                      </option>
                    </select>
                    <template v-else>
                      <span v-if="c.integration_id" class="text-foreground">{{ c.integracao_nome || 'integração ligada' }}</span>
                      <span v-else class="pill-muted">sem integração</span>
                    </template>
                    <span v-if="c.integracao_arquivada" class="pill-warning ml-1">arquivada</span>
                    <span v-if="c.observacao" class="mt-0.5 block whitespace-normal text-[11px] text-muted-foreground" :title="c.observacao">
                      {{ c.observacao }}
                    </span>
                  </td>
                  <td>
                    <input
                      v-model="lojas[c.id]"
                      class="campo-celula h-8 w-28 px-2"
                      inputmode="numeric" maxlength="20" placeholder="id da loja"
                      aria-label="Id da loja"
                      :disabled="salvandoConta === c.id"
                      @keydown.enter="($event.target as HTMLInputElement).blur()"
                      @change="salvarLoja(c)"
                    >
                  </td>
                </template>
                <template v-else>
                  <td class="whitespace-nowrap">{{ c.adspower_user_id || '—' }}</td>
                  <td>{{ c.conta_key || '—' }}</td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ── tabelas de apoio (lojas coletando, contas): só o recuo das células ── */
.apoio > thead > tr > th { padding: 0.45rem 0.6rem; }
.apoio > tbody > tr > td { padding: 0.4rem 0.6rem; }

/* campo dentro da tabela (contas): texto simples, sem seta, caixinha só no foco */
.campo-celula {
  appearance: none;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 0.375rem;
  color: inherit;
  font-size: 12px;
  text-align: center;
  text-align-last: center;
}
.campo-celula.text-left { text-align-last: left; }
.campo-celula:focus {
  background: #fff;
  border-color: hsl(var(--ring));
  outline: none;
}
</style>
