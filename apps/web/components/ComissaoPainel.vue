<script setup lang="ts">
// Vendas › Faturamento › Comissão (/pricing/comissao; M-956, Prévia 168, 15/12/2026). Só administrador (a subaba
// nem aparece para os outros e a rota dá 403). Uma linha por equipe de Cadastros › Venda › Equipe, em A–Z:
// Faturamento, Margem (as da aba Faturamento), Comissão (a % do cadastro × o Faturamento), Estorno (os pedidos de 3
// meses antes que saíram do faturamento depois do pagamento) e A pagar. As contas são do servidor (M-955); mês
// lançado mostra a foto do dia do lançamento.
// Pendências: no mês atual, a contagem de AGORA, com a mesma regra e as mesmas leituras da aba Faturamento (os
// cartões vermelhos das contas da equipe: lib/cartaoVermelho.ts); mês fechado, a foto do servidor ("—" sem foto).
// Financeiro: a caixinha marca a equipe; o botão abre a janela e cada equipe vira uma conta em Financeiro › Contas ›
// Pagar, para o Fornecedor dela, com o vencimento escolhido. O servidor confere o valor que a pessoa viu.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ChevronDown, ChevronLeft, ChevronRight, Loader2, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { cartoesPorConta, type ConferenciaCartao, type GradeCartao } from '~/lib/cartaoVermelho'
import { ORDEM_CATEGORIAS } from '~/lib/categorias'
import {
  COLUNAS_COMISSAO, SEM_FORNECEDOR, VAZIO, corpoDoLancamento, dataBr, diaMes, fraseDaRecusa, mesCurto, mesDoEstorno,
  mesMais, opcoesDaColuna, passaFiltro, pctMargem, podeMarcar, porQueNaoMarca, reais, servidorRecusou, textoContas,
  textoDaCelula, textoMargem, textoPct, totalDe,
  type ChaveComissao, type ItemEstorno, type LinhaComissao, type RespostaComissao,
} from '~/lib/comissao'
import { isoToday } from '~/lib/date'
import { passaBusca, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const { api } = useApi()

useAjuda({
  titulo: 'Comissão',
  conteudo: [
    {
      titulo: 'Para que serve',
      itens: ['Calcula a comissão de cada equipe no mês e gera a conta a pagar ao Fornecedor da equipe.'],
    },
    {
      titulo: 'Como ler as colunas',
      itens: [
        { termo: 'Faturamento e Margem', texto: 'os da aba Faturamento, somando as contas da equipe.' },
        { termo: 'Pendências', cartao: true, texto: 'quantos cartões vermelhos as contas da equipe têm na tela Vendas. No mês atual, a contagem de agora; no mês fechado, a do último dia dele. "—" quer dizer sem registro.' },
        { termo: 'Comissão', texto: 'a Comissão (%) da equipe, de Cadastros › Venda › Equipe, vezes o Faturamento.' },
        { termo: 'Estorno', texto: 'a comissão dos pedidos de 3 meses antes que saíram do faturamento depois do pagamento. Clique no valor para ver os pedidos.' },
        { termo: 'A pagar', texto: 'Comissão − Estorno. Pode ficar negativo.' },
        { termo: 'Financeiro', texto: 'a caixinha marca a equipe para lançar; a data mostra quando ela já foi lançada. Mês lançado mostra os números do dia do lançamento.' },
      ],
    },
    {
      titulo: 'Barra',
      itens: [
        { termo: 'Período', texto: 'o mês da comissão. Vale a data da venda.' },
        { termo: 'Layout', texto: 'as colunas, a ordem delas e os filtros.' },
        { termo: 'Financeiro', texto: 'abre a janela com as equipes marcadas; uma conta a pagar por equipe. Excluir a conta em Financeiro › Contas libera o mês.' },
      ],
    },
  ],
})

// ── Período ▾: só mês, sem passar do atual ───────────────────────────────────
const mesAtual = isoToday().slice(0, 7)
const mes = ref(mesAtual)
function mudarMes(passo: number) {
  const novo = mesMais(mes.value, passo)
  if (novo > mesAtual) return
  mes.value = novo
  // Os números do mês anterior não ficam embaixo do nome do novo.
  resposta.value = null
  marcadas.value = []
  aviso.value = ''
  void carregar()
  if (novo === mesAtual && pendenciasEstado.value !== 'ok') void carregarPendencias()
}

// ── os números (servidor) ────────────────────────────────────────────────────
const carregando = ref(true)
const erro = ref('')
const resposta = ref<RespostaComissao | null>(null)
let leitura = 0

async function carregar() {
  const minha = ++leitura
  carregando.value = true
  erro.value = ''
  try {
    const r = await api<RespostaComissao>(`/api/comissao?mes=${mes.value}`)
    if (minha === leitura) resposta.value = r
  } catch (e) {
    if (minha !== leitura) return
    resposta.value = null
    erro.value = fraseDaRecusa(e, 'Não consegui carregar a comissão. Clique em Atualizar.')
  } finally {
    if (minha === leitura) carregando.value = false
  }
}

// ── Pendências de agora (mês atual) ──────────────────────────────────────────
// As leituras da aba Faturamento: de quais contas da Vendas cada loja é (contas_preco) e de que equipe ela é, mais a
// grade e a conferência das três categorias. Equipe sem conta na Vendas: "—", como a loja sem conta lá.
type LojaDoFaturamento = { equipe?: number | null; contas_preco?: string[] }
const pendenciasEstado = ref<'carregando' | 'ok' | 'erro'>('carregando')
const pendenciasDaEquipe = ref<Map<number, number>>(new Map())
let leituraPendencias = 0

async function carregarPendencias() {
  const minha = ++leituraPendencias
  pendenciasEstado.value = 'carregando'
  try {
    const periodo = new URLSearchParams({ start: `${mesAtual}-01T00:00:00`, end: `${mesMais(mesAtual, 1)}-01T00:00:00` })
    const [faturamento, porCategoria] = await Promise.all([
      api<{ itens: LojaDoFaturamento[] }>(`/api/faturamento?${periodo}`),
      Promise.all(ORDEM_CATEGORIAS.map(async (dep) => {
        const [grade, conferencia] = await Promise.all([
          api<GradeCartao>(`/api/pricing/grid?department=${encodeURIComponent(dep)}`),
          api<ConferenciaCartao>(`/api/pricing/conferencia?department=${encodeURIComponent(dep)}`),
        ])
        return cartoesPorConta(grade, conferencia, dep)
      })),
    ])
    if (minha !== leituraPendencias) return
    const porConta = new Map<string, number>()
    for (const mapa of porCategoria) for (const [conta, n] of mapa) porConta.set(conta, (porConta.get(conta) ?? 0) + n)
    const porEquipe = new Map<number, number>()
    for (const loja of faturamento.itens) {
      if (loja.equipe == null) continue
      for (const conta of loja.contas_preco ?? []) {
        const n = porConta.get(conta)
        if (n != null) porEquipe.set(loja.equipe, (porEquipe.get(loja.equipe) ?? 0) + n)
      }
    }
    pendenciasDaEquipe.value = porEquipe
    pendenciasEstado.value = 'ok'
  } catch {
    if (minha !== leituraPendencias) return
    pendenciasDaEquipe.value = new Map()
    pendenciasEstado.value = 'erro'
  }
}
// A contagem de agora entra na linha do mês atual que não trouxe a do servidor.
const contaAgora = (l: LinhaComissao) => mes.value === mesAtual && l.pendencias == null
const linhas = computed<LinhaComissao[]>(() => (resposta.value?.linhas ?? []).map((l) => (
  contaAgora(l) ? { ...l, pendencias: pendenciasDaEquipe.value.get(l.equipe_id) ?? null } : l
)))
const esperaPendencias = computed(() => mes.value === mesAtual && pendenciasEstado.value === 'carregando')
const textoPendencias = (v: number | null) => (v != null ? v.toLocaleString('pt-BR') : esperaPendencias.value ? '…' : VAZIO)
function dicaPendencias(v: number | null): string {
  if (v != null) {
    return mes.value === mesAtual
      ? `${v} cartão(ões) vermelho(s) na tela Vendas (Celular, Eletro e Mala), agora.`
      : `${v} cartão(ões) vermelho(s) na tela Vendas no último dia de ${mesCurto(mes.value)}.`
  }
  if (mes.value !== mesAtual) return `Sem registro das pendências de ${mesCurto(mes.value)}.`
  if (pendenciasEstado.value === 'carregando') return 'carregando…'
  if (pendenciasEstado.value === 'erro') return 'As pendências não carregaram — clique em Atualizar.'
  return 'Nenhuma conta da equipe está na tela Vendas.'
}

async function atualizar() {
  aviso.value = ''
  await Promise.all([carregar(), ...(mes.value === mesAtual ? [carregarPendencias()] : [])])
}
onMounted(atualizar)

// ── Layout ▾: colunas, ordem e "Filtrar" ─────────────────────────────────────
const CHAVE_OCULTAS = 'vendas.comissao.colunasOcultas'
const ocultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS_COMISSAO, { chave: 'vendas.comissao.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunas = computed(() => colunasOrdenadas.value.filter((c) => !ocultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    ocultas.value = guardadas.filter((chave) => COLUNAS_COMISSAO.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(ocultas, (v) => {
    try {
      localStorage.setItem(CHAVE_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})
const DICAS: Record<ChaveComissao, string> = {
  equipe: 'A equipe de Cadastros › Venda › Equipe.',
  faturamento: 'O da aba Faturamento: a soma das contas da equipe no mês.',
  pendencias: 'Cartões vermelhos das contas da equipe na tela Vendas: agora, no mês atual; no último dia, no mês fechado.',
  margem: 'A da aba Faturamento: (sobrou − Ads) ÷ custo das contas da equipe.',
  comissao: 'A Comissão (%) da equipe × o Faturamento.',
  estorno: 'A comissão dos pedidos de 3 meses antes que saíram do faturamento depois do pagamento.',
  a_pagar: 'Comissão − Estorno.',
}

const busca = ref('')
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS_COMISSAO.map((c) => [c.chave, opcoesDaColuna(linhas.value, c.chave)]),
) as Record<ChaveComissao, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => linhas.value.filter((l) => passaBusca([l.nome], busca.value)
  && COLUNAS_COMISSAO.every((c) => passaFiltro(l, c.chave, filtros[c.chave], opcoes.value[c.chave]))))
const total = computed(() => totalDe(visiveis.value))
const contador = computed(() => `${visiveis.value.length} ${visiveis.value.length === 1 ? 'equipe' : 'equipes'}`)

// ── a caixinha do Financeiro ─────────────────────────────────────────────────
// Vale a equipe marcada que está à vista e ainda pode ser lançada.
const marcadas = ref<number[]>([])
const paraLancar = computed(() => visiveis.value.filter((l) => podeMarcar(l) && marcadas.value.includes(l.equipe_id)))
function marcar(l: LinhaComissao, sim: boolean) {
  const resto = marcadas.value.filter((id) => id !== l.equipe_id)
  marcadas.value = sim ? [...resto, l.equipe_id] : resto
}
const aviso = ref('')

// ── a janela do Financeiro ───────────────────────────────────────────────────
const janela = ref<{ mes: string; equipes: number[] } | null>(null)
const vencimento = ref('')
const lancando = ref(false)
const erroJanela = ref('')
// As linhas como estão agora: a recusa relê os números e a janela acompanha.
const linhasDaJanela = computed(() => (janela.value
  ? linhas.value.filter((l) => podeMarcar(l) && janela.value!.equipes.includes(l.equipe_id))
  : []))
const comFornecedor = computed(() => linhasDaJanela.value.filter((l) => l.fornecedor))
const totalDaJanela = computed(() => totalDe(comFornecedor.value))
const mesEstorno = (l?: LinhaComissao) => mesCurto(l?.estorno_mes || mesDoEstorno(janela.value?.mes ?? mes.value))

function abrirFinanceiro() {
  if (!paraLancar.value.length || carregando.value) return
  vencimento.value = ''
  erroJanela.value = ''
  aviso.value = ''
  janela.value = { mes: mes.value, equipes: paraLancar.value.map((l) => l.equipe_id) }
}
function fecharFinanceiro() {
  if (!lancando.value) janela.value = null
}

// Um envio = uma chave. Repetir o MESMO envio depois de a rede cair leva a mesma chave (o servidor não lança de
// novo); mudou o que vai, ou o servidor recusou (nada foi lançado), a chave é outra.
let chave = ''
let enviado = ''
function chaveDo(corpo: string): string {
  if (!chave || corpo !== enviado) {
    const c = globalThis.crypto as Crypto | undefined
    chave = c?.randomUUID ? c.randomUUID() : `c-${Date.now()}-${Math.random().toString(36).slice(2)}`
    enviado = corpo
  }
  return chave
}

async function lancar() {
  if (!janela.value || lancando.value || carregando.value || !vencimento.value || !comFornecedor.value.length) return
  const corpo = corpoDoLancamento(janela.value.mes, comFornecedor.value, vencimento.value)
  lancando.value = true
  erroJanela.value = ''
  try {
    await api('/api/comissao/financeiro/lancar', {
      method: 'POST', body: corpo, headers: { 'Idempotency-Key': chaveDo(JSON.stringify(corpo)) },
    })
    chave = ''
    janela.value = null
    marcadas.value = []
    const n = corpo.equipes.length
    aviso.value = `${textoContas(n)} a pagar ${n === 1 ? 'lançada' : 'lançadas'} em Financeiro › Contas › Pagar.`
    void carregar()
  } catch (e) {
    const recusou = servidorRecusou(e)
    if (recusou) chave = ''
    erroJanela.value = fraseDaRecusa(e, recusou
      ? 'O servidor recusou o lançamento. Nada foi lançado.'
      : 'Sem resposta do servidor. Clique em Lançar de novo: se as contas já entraram, elas não se repetem.')
    // Os números (ou quem já foi lançado) podem ter mudado: a tabela e a janela mostram os de agora.
    if (recusou) void carregar()
  } finally {
    lancando.value = false
  }
}

// ── a janela do Estorno: os pedidos que caíram ───────────────────────────────
const estorno = ref<{ linha: LinhaComissao; itens: ItemEstorno[] | null; erro: string } | null>(null)
async function abrirEstorno(l: LinhaComissao) {
  const aberta = { linha: l, itens: null as ItemEstorno[] | null, erro: '' }
  estorno.value = aberta
  const minha = estorno.value
  try {
    const r = await api<{ itens: ItemEstorno[] }>(`/api/comissao/estorno?equipe_id=${l.equipe_id}&mes=${mes.value}`)
    minha.itens = r.itens
  } catch (e) {
    minha.erro = fraseDaRecusa(e, 'Não consegui carregar os pedidos. Feche e clique no valor de novo.')
  }
}
</script>

<template>
  <div class="min-w-0 space-y-3" data-comissao>
    <div class="flex flex-wrap items-center gap-2" data-comissao-barra>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          placeholder="Buscar por equipe..."
          aria-label="Buscar por equipe"
          autocomplete="off"
          class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          data-campo="comissao-busca"
        />
      </div>
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" data-filtro="periodo" title="Escolher o mês" :disabled="lancando">
            Período: {{ mesCurto(mes) }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-periodo
            class="z-[70] max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center justify-center gap-1">
              <button type="button" class="grid h-7 w-7 place-items-center rounded border hover:bg-muted" aria-label="Mês anterior" data-acao="mes-anterior" @click="mudarMes(-1)">
                <ChevronLeft class="h-4 w-4" />
              </button>
              <span class="min-w-[84px] text-center text-sm font-medium" data-mes>{{ mesCurto(mes) }}</span>
              <button type="button" class="grid h-7 w-7 place-items-center rounded border hover:bg-muted disabled:opacity-40" aria-label="Próximo mês" data-acao="mes-seguinte" :disabled="mes >= mesAtual" @click="mudarMes(1)">
                <ChevronRight class="h-4 w-4" />
              </button>
            </div>
            <p class="mt-2 border-t px-1 pt-1 text-[11px] text-muted-foreground">Vale a data da venda. Esc ou clicar fora fecha.</p>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <LayoutColunasMenu v-model:ocultas="ocultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
      <button
        type="button"
        class="btn btn-sm h-7 py-0 bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground"
        data-acao="atualizar"
        :disabled="carregando"
        title="Relê os números"
        @click="atualizar"
      >
        <Loader2 v-if="carregando" class="h-4 w-4 mr-1 animate-spin" />
        <RefreshCw v-else class="h-4 w-4 mr-1" />
        Atualizar
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        data-acao="financeiro"
        :disabled="!paraLancar.length || carregando"
        :title="paraLancar.length ? 'Gerar as contas a pagar das equipes marcadas' : 'Marque na coluna Financeiro as equipes para lançar'"
        @click="abrirFinanceiro"
      >
        Financeiro<template v-if="paraLancar.length"> ({{ paraLancar.length }})</template>
      </button>
      <span class="ml-auto text-xs text-muted-foreground" data-contador>{{ contador }}</span>
    </div>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert" data-erro>{{ erro }}</div>
    <div v-if="aviso" class="rounded border border-primary/40 bg-primary/10 px-3 py-2 text-sm" role="status" data-aviso>{{ aviso }}</div>

    <!-- A mesma tabela da aba Faturamento (.tabela-padrao, uma moldura só, cabeçalho e Total fixos). -->
    <div class="border rounded overflow-auto max-h-[calc(100vh-290px)]" :aria-busy="carregando" data-comissao-tabela>
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 bg-muted z-10">
          <tr>
            <th
              v-for="c in colunas"
              :key="c.chave"
              class="px-2 py-2 text-[11px] font-semibold leading-[14px]"
              :class="c.chave === 'equipe' ? 'text-left min-w-[140px]' : 'text-center min-w-[100px]'"
              :data-coluna="c.chave"
              :title="DICAS[c.chave]"
              v-bind="cabecalhoDaColuna(c.chave)"
            >
              {{ c.rotulo }}
            </th>
            <th class="text-center px-2 py-2 text-[11px] font-semibold leading-[14px] w-24" data-coluna="financeiro" title="Marque as equipes para lançar; a data mostra quando já foi lançada.">Financeiro</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !resposta">
            <td :colspan="colunas.length + 1" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!erro && !visiveis.length">
            <td :colspan="colunas.length + 1" class="text-center py-6 text-xs text-muted-foreground">
              {{ linhas.length ? 'Nenhuma equipe corresponde aos filtros.' : 'Nenhuma equipe no cadastro.' }}
            </td>
          </tr>
          <tr v-for="l in visiveis" :key="l.equipe_id" class="h-[33px]" :data-linha-comissao="l.equipe_id">
            <td
              v-for="c in colunas"
              :key="c.chave"
              class="px-2 py-1 text-xs"
              :class="c.chave === 'equipe' ? 'text-left' : 'text-center tabular-nums'"
              :data-celula="c.chave"
            >
              <span v-if="c.chave === 'pendencias'" class="inline-grid grid-cols-[7px_2.4em] items-center gap-x-[6px]" :title="dicaPendencias(l.pendencias)">
                <span v-if="(l.pendencias ?? 0) > 0" class="block h-[10px] w-[7px] rotate-12 rounded-[1px] bg-red-600 shadow-sm" aria-hidden="true" data-cartao />
                <span v-else aria-hidden="true" />
                <span class="text-left">{{ textoPendencias(l.pendencias) }}</span>
              </span>
              <span v-else-if="c.chave === 'margem'" :class="(pctMargem(l.margem) ?? 0) < 0 ? 'text-destructive' : ''">{{ textoMargem(l.margem) }}</span>
              <span
                v-else-if="c.chave === 'comissao'"
                :title="l.pct == null ? porQueNaoMarca(l) : `${textoPct(l.pct)} de ${reais(l.faturamento)}`"
              >{{ reais(l.comissao) }}</span>
              <button
                v-else-if="c.chave === 'estorno' && l.estorno"
                type="button"
                class="text-primary hover:underline"
                data-acao="estorno"
                :title="`Ver os pedidos de ${mesEstorno(l)} que saíram do faturamento`"
                @click="abrirEstorno(l)"
              >{{ reais(l.estorno) }}</button>
              <span v-else-if="c.chave === 'a_pagar'" :class="(l.a_pagar ?? 0) < 0 ? 'text-destructive' : ''">{{ reais(l.a_pagar) }}</span>
              <template v-else>{{ textoDaCelula(l, c.chave) }}</template>
            </td>
            <td class="px-2 py-1 text-xs text-center tabular-nums" data-celula="financeiro">
              <span v-if="l.pago" :title="`Lançado em ${dataBr(l.pago.em)}`">{{ diaMes(l.pago.em) }}</span>
              <input
                v-else
                type="checkbox"
                class="size-4 align-middle accent-primary"
                :aria-label="`Lançar a comissão da ${l.nome}`"
                :checked="podeMarcar(l) && marcadas.includes(l.equipe_id)"
                :disabled="!podeMarcar(l)"
                :title="podeMarcar(l) ? undefined : porQueNaoMarca(l)"
                @change="marcar(l, ($event.target as HTMLInputElement).checked)"
              />
            </td>
          </tr>
        </tbody>
        <tfoot v-if="visiveis.length" class="sticky bottom-0 z-10 bg-background" data-total>
          <tr class="h-[33px] font-semibold">
            <td
              v-for="c in colunas"
              :key="c.chave"
              class="px-2 py-1 text-xs"
              :class="c.chave === 'equipe' ? 'text-left' : 'text-center tabular-nums'"
              :data-celula="c.chave"
            >
              <template v-if="c.chave === 'equipe'">Total</template>
              <span v-else-if="c.chave === 'pendencias'" class="inline-grid grid-cols-[7px_2.4em] items-center gap-x-[6px]">
                <span v-if="(total.pendencias ?? 0) > 0" class="block h-[10px] w-[7px] rotate-12 rounded-[1px] bg-red-600 shadow-sm" aria-hidden="true" data-cartao />
                <span v-else aria-hidden="true" />
                <span class="text-left">{{ textoPendencias(total.pendencias) }}</span>
              </span>
              <template v-else-if="c.chave === 'estorno'">{{ total.estorno ? reais(total.estorno) : VAZIO }}</template>
              <template v-else-if="c.chave !== 'margem'">{{ reais(total[c.chave]) }}</template>
            </td>
            <td class="px-2 py-1"></td>
          </tr>
        </tfoot>
      </table>
    </div>

    <NfseDialog
      :open="!!janela"
      :titulo="`Financeiro · Comissão ${mesCurto(janela?.mes ?? mes)}`"
      descricao="Uma conta a pagar por equipe, em Financeiro › Contas › Pagar."
      tamanho="xl"
      :fechavel="!lancando"
      foco-inicial="[data-campo=vencimento]"
      @update:open="fecharFinanceiro"
    >
      <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert" data-erro-janela>{{ erroJanela }}</div>
      <div class="border rounded overflow-x-auto" data-janela-comissao>
        <table class="tabela-padrao w-full text-sm border-collapse">
          <thead>
            <tr>
              <th class="text-left px-2 py-2">Equipe</th>
              <th class="text-left px-2 py-2">Fornecedor</th>
              <th class="px-2 py-2">Faturamento</th>
              <th class="px-2 py-2">%</th>
              <th class="px-2 py-2">Comissão</th>
              <th class="px-2 py-2">Estorno {{ mesEstorno(linhasDaJanela[0]) }}</th>
              <th class="px-2 py-2">Valor da conta</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in linhasDaJanela" :key="l.equipe_id" class="h-[33px]" :data-linha-janela="l.equipe_id">
              <td class="px-2 py-1 text-left whitespace-nowrap">{{ l.nome }}</td>
              <td class="px-2 py-1 text-left">
                <template v-if="l.fornecedor">{{ l.fornecedor.nome }}</template>
                <span v-else class="text-destructive" data-sem-fornecedor>{{ SEM_FORNECEDOR }}</span>
              </td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ reais(l.faturamento) }}</td>
              <td class="px-2 py-1 tabular-nums">{{ textoPct(l.pct) }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ reais(l.comissao) }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ l.estorno ? reais(l.estorno) : VAZIO }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ l.fornecedor ? reais(l.a_pagar) : VAZIO }}</td>
            </tr>
            <tr v-if="!linhasDaJanela.length">
              <td colspan="7" class="py-6 text-center text-xs text-muted-foreground">
                {{ carregando ? 'carregando…' : 'Nenhuma equipe para lançar.' }}
              </td>
            </tr>
          </tbody>
          <tfoot v-if="comFornecedor.length">
            <tr class="h-[33px] font-semibold">
              <td class="px-2 py-1 text-left">Total</td>
              <td class="px-2 py-1"></td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ reais(totalDaJanela.faturamento) }}</td>
              <td class="px-2 py-1"></td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ reais(totalDaJanela.comissao) }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ totalDaJanela.estorno ? reais(totalDaJanela.estorno) : VAZIO }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap" data-total-janela>{{ reais(totalDaJanela.a_pagar) }}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <label class="block text-xs text-muted-foreground">
        Vencimento *
        <input v-model="vencimento" type="date" required :disabled="lancando" class="mt-1 block h-8 w-44 rounded border bg-background px-2 text-sm text-foreground" data-campo="vencimento" />
      </label>
      <template #rodape>
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="lancando" data-acao="cancelar-lancamento" @click="fecharFinanceiro">Cancelar</button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="lancando || carregando || !vencimento || !comFornecedor.length" data-acao="lancar" @click="lancar">
          <Loader2 v-if="lancando" class="h-3.5 w-3.5 mr-1 animate-spin" />
          Lançar {{ textoContas(comFornecedor.length) }}
        </button>
      </template>
    </NfseDialog>

    <NfseDialog
      :open="!!estorno"
      :titulo="estorno ? `Estorno ${mesEstorno(estorno.linha)} · ${estorno.linha.nome}` : 'Estorno'"
      descricao="Os pedidos que saíram do faturamento depois do pagamento da comissão."
      tamanho="lg"
      @update:open="estorno = null"
    >
      <div v-if="estorno?.erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert" data-erro-estorno>{{ estorno.erro }}</div>
      <div v-else class="border rounded overflow-x-auto" data-janela-estorno>
        <table class="tabela-padrao w-full text-sm border-collapse">
          <thead>
            <tr>
              <th class="text-left px-2 py-2">Número</th>
              <th class="px-2 py-2">Loja</th>
              <th class="px-2 py-2">Total no pagamento</th>
              <th class="px-2 py-2">Situação hoje</th>
              <th class="px-2 py-2">Data da devolução</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!estorno?.itens?.length">
              <td colspan="5" class="py-6 text-center text-xs text-muted-foreground">{{ estorno?.itens ? 'Nenhum pedido.' : 'carregando…' }}</td>
            </tr>
            <tr v-for="(p, i) in estorno?.itens ?? []" :key="i" class="h-[33px]">
              <td class="px-2 py-1 text-left tabular-nums">{{ p.numero || VAZIO }}</td>
              <td class="px-2 py-1">{{ p.loja || VAZIO }}</td>
              <td class="px-2 py-1 tabular-nums whitespace-nowrap">{{ reais(p.total) }}</td>
              <td class="px-2 py-1">{{ p.situacao || VAZIO }}</td>
              <td class="px-2 py-1 tabular-nums">{{ dataBr(p.aguardando_devolucao_data) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </NfseDialog>
  </div>
</template>
