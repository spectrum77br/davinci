<script setup lang="ts">
// M-727 (Prévia 137, 10/12/2026): a tabela de uma aba de Financeiro › Contas (Pagar ou Receber,
// pela prop `tipo`; a página pages/financeiro/contas.vue monta uma por aba). As duas abas são
// iguais; a Receber troca Fornecedor por Cliente (lib/financeiroContas.ts).
//
// - Colunas: caixinha, Centro de custo, Fornecedor/Cliente, Observação, Emissão, Vencimento, Valor e
//   Parcela. A coluna Status (dias) saiu de vez ("o planejamento é feito por data de vencimento");
//   o aviso de 1 dia antes do vencimento continua (worker + bolinha do menu).
// - Barra: Buscar conta… | Centro de custo ▾ | Layout ▾ (caixinha e "Filtrar" em todas as colunas,
//   a peça comum components/LayoutColunasMenu.vue; a Parcela com os tipos Frequência, Parcelamento
//   e Só conta) | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira | "N contas ·
//   N selecionadas" (a peça da M-550). O "Centro de custo ▾" da barra mexe no mesmo filtro da
//   coluna Centro de custo do Layout.
// - Incluir ("Incluir conta a pagar" / "a receber"): Centro de custo, Fornecedor/Cliente (cadastro
//   Financeiro, M-726), Emissão, Vencimento ("1º vencimento" quando repete), Observação e Valor; a
//   "Repetição" (Frequência OU Parcelamento) e, antes de lançar, a lista das contas que serão
//   lançadas (Parcela, Vencimento, Valor), calculada pelo servidor (POST …/previa).
// - Clicar na linha edita aquela conta (a posição na parcela/frequência não muda).
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { caixasLigado, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { gerarXlsx, TIPO_XLSX } from '~/lib/planilhaXlsx'
import {
  ABAS,
  FREQUENCIAS,
  PARCELAS_MAX,
  avisoLibera,
  celula,
  colunasDa,
  corpoDo,
  dataBr,
  formularioDe,
  formularioVazio,
  linhasExcel,
  msgErro,
  mudancasDa,
  nomeArquivoExcel,
  opcoesDaColuna,
  passaBuscaConta,
  passaFiltro,
  totalDa,
  valorBr,
  type ChaveColuna,
  type Conta,
  type Formulario,
  type PreviaItem,
  type TipoConta,
} from '~/lib/financeiroContas'

const props = defineProps<{ tipo: TipoConta }>()
// A página monta uma tabela por aba (key = a aba): o tipo não muda depois de montar.
const tipo = props.tipo
const aba = ABAS[tipo]
const base = `/api/financeiro/contas/${tipo}`

const { api } = useApi()
const isAdmin = useIsAdmin()

// ── As contas ─────────────────────────────────────────────────────────────────────────────────
const contas = ref<Conta[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)
let leitura = 0

async function carregar() {
  const atual = ++leitura
  carregando.value = true
  erro.value = null
  try {
    const lista = await api<Conta[]>(base)
    if (atual === leitura) contas.value = lista
  } catch (e) {
    if (atual === leitura) erro.value = msgErro(e)
  } finally {
    if (atual === leitura) carregando.value = false
  }
}
onMounted(carregar)

// ── Layout ▾: colunas à vista, ordem e Filtrar ────────────────────────────────────────────────
const COLUNAS = colunasDa(tipo)
const ordem = useOrdemColunas(COLUNAS, { chave: `financeiro.contas.${tipo}.colunasOrdem` })
const colunasOrdenadas = ordem.lista
const colunasOcultas = ref<string[]>([])
const CHAVE_OCULTAS = `financeiro.contas.${tipo}.colunasOcultas`
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// O Filtrar guarda as caixas DESMARCADAS de cada coluna (tudo marcado = sem filtro).
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDaColuna(contas.value, c.chave)]),
) as Record<ChaveColuna, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const busca = ref('')
const visiveis = computed(() => contas.value.filter((c) =>
  passaBuscaConta(c, busca.value) && COLUNAS.every((col) => passaFiltro(c, col.chave, filtros[col.chave]))))
const filtroCentro = computed(() => caixasLigado(filtros.centro, opcoes.value.centro))
const algumFiltro = computed(() => !!busca.value.trim() || COLUNAS.some((c) => caixasLigado(filtros[c.chave], opcoes.value[c.chave])))

// O "Centro de custo ▾" da barra: as mesmas caixas do Filtrar da coluna.
function marcarCentro(valor: string, sim: boolean) {
  const resto = (filtros.centro ?? []).filter((v) => v !== valor)
  filtros.centro = sim ? resto : [...resto, valor]
}

// ── Selecionar e excluir vários (a peça da M-550) ─────────────────────────────────────────────
// O aviso da M-575 ("Atenção: faturas envolvem dinheiro. Confira serviço, valor e vencimento antes
// de excluir."), com conta no lugar de fatura e Fornecedor/Cliente no lugar de Serviço.
const AVISO_DINHEIRO = `Atenção: contas envolvem dinheiro. Confira ${aba.agente.toLowerCase()}, valor e vencimento antes de excluir.`
const SEM_DESFAZER = 'Não dá para desfazer.'
const nomeDaConta = (c: Conta) =>
  [c.agente || '—', c.parcela_tipo === 'so_conta' ? '' : c.parcela, dataBr(c.vencimento)].filter(Boolean).join(' · ')
const rotaLote = rotaDeLote<Conta>({ api, url: `${base}/excluir-varios`, idDe: (c) => c.id })
const selecao = useSelecaoLote<Conta>({
  itens: visiveis,
  idDe: (c) => c.id,
  nomeDe: nomeDaConta,
  singular: 'conta',
  plural: 'contas',
  genero: 'a', // "24 contas · 0 selecionadas"
  limparAo: [() => busca.value, () => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    lote: rotaLote.lote,
    // A pergunta do "remover" de antes (M-575), com "conta" no lugar de "fatura".
    frase: (l) => (l.length === 1 ? 'Remover esta conta?' : `Remover as ${numeroLote(l.length)} contas selecionadas?`),
    lista: false, // a janela lista as marcadas com Fornecedor/Cliente, Parcela, Valor e Vencimento
  },
  aoTerminar: () => carregar(),
})
const totalJanela = computed(() => totalDa(selecao.janelaItens as Conta[]))
const liberaJanela = computed(() => avisoLibera(selecao.janelaItens as Conta[]))

// O Atualizar também limpa a seleção.
async function atualizar() {
  selecao.limpar()
  await carregar()
}

// ── Excel: as linhas e as colunas como estão na tela ──────────────────────────────────────────
function hojeIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function exportarExcel() {
  if (!visiveis.value.length) return
  const bytes = gerarXlsx(linhasExcel(visiveis.value, colunasVisiveis.value), `Contas ${aba.aba}`)
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type: TIPO_XLSX }))
  const a = document.createElement('a')
  a.href = url
  a.download = nomeArquivoExcel(tipo, hojeIso())
  a.click()
  URL.revokeObjectURL(url)
}

// ── Incluir / editar ──────────────────────────────────────────────────────────────────────────
type Opcao = { id: string; nome: string }
const centros = ref<Opcao[]>([])
const agentes = ref<Opcao[]>([])
const erroCadastros = ref<string | null>(null)
async function carregarCadastros() {
  erroCadastros.value = null
  const [c, a] = await Promise.allSettled([
    api<Opcao[]>('/api/centros-custo'),
    api<Opcao[]>(`/api/financeiro/agentes/${aba.papel}`),
  ])
  if (c.status === 'fulfilled') centros.value = c.value.map((x) => ({ id: x.id, nome: x.nome }))
  if (a.status === 'fulfilled') agentes.value = a.value.map((x) => ({ id: x.id, nome: x.nome }))
  if (c.status === 'rejected' || a.status === 'rejected') erroCadastros.value = 'Não deu para ler os cadastros. Feche e abra de novo.'
}

const janela = ref(false)
const editando = ref<Conta | null>(null)
const form = reactive<Formulario>(formularioVazio())
let antes: Formulario = formularioVazio()
const erroJanela = ref<string | null>(null)
const salvando = ref(false)

function abrir(c: Conta | null) {
  if (!isAdmin.value) return
  editando.value = c
  Object.assign(form, c ? formularioDe(c) : formularioVazio())
  antes = { ...form }
  erroJanela.value = null
  esquecerPrevia()
  janela.value = true
  void carregarCadastros()
}
function fechar() {
  if (salvando.value) return
  janela.value = false
  editando.value = null
  esquecerPrevia()
}
// Frequência e Parcelamento: um de cada vez (marcar um desmarca o outro).
function marcarRepeticao(r: 'frequencia' | 'parcelamento', sim: boolean) {
  form.repeticao = sim ? r : 'nenhuma'
}
const rotuloVencimento = computed(() => (form.repeticao === 'nenhuma' || editando.value ? 'Vencimento' : '1º vencimento'))

// A lista que será lançada, do servidor (as mesmas regras do lançar). Atualiza 300 ms depois de
// a pessoa parar de digitar; sem Fornecedor/Cliente ou vencimento, diz o que falta. `previaDe` =
// o formulário daquela lista: o Lançar só vale quando ela é a do formulário de agora (a pessoa
// sempre vê o que vai lançar; resposta velha, de antes de reabrir ou de mudar, não entra).
const previa = ref<PreviaItem[]>([])
const previaAviso = ref<string | null>(null)
const previaCarregando = ref(false)
const previaDe = ref<string | null>(null)
// A prévia que o servidor recusou ou que não chegou (erro, rede): o Lançar não grava às cegas,
// vira "Tentar de novo" e só pede a lista outra vez.
const previaFalhou = ref(false)
let previaN = 0
let relogio: ReturnType<typeof setTimeout> | undefined
const formAgora = computed(() => JSON.stringify(form))
const previaEmDia = computed(() => previaDe.value === formAgora.value && !previaCarregando.value)
watch(
  () => (janela.value && !editando.value ? formAgora.value : null),
  (v) => {
    clearTimeout(relogio)
    if (v != null) relogio = setTimeout(atualizarPrevia, 300)
  },
)
function esquecerPrevia() {
  clearTimeout(relogio)
  previaN++
  previa.value = []
  previaAviso.value = null
  previaCarregando.value = false
  previaDe.value = null
  previaFalhou.value = false
}
async function atualizarPrevia() {
  clearTimeout(relogio)
  const n = ++previaN
  const de = formAgora.value
  const r = corpoDo(form, tipo)
  if ('erro' in r) {
    previa.value = []
    previaAviso.value = r.erro
    previaCarregando.value = false
    previaDe.value = de
    previaFalhou.value = false
    return
  }
  previaCarregando.value = true
  try {
    const lista = await api<PreviaItem[]>(`${base}/previa`, { method: 'POST', body: r.corpo })
    if (n === previaN) {
      previa.value = lista
      previaAviso.value = null
      previaDe.value = de
      previaFalhou.value = false
    }
  } catch (e) {
    if (n === previaN) {
      previa.value = []
      previaAviso.value = msgErro(e)
      previaDe.value = de
      previaFalhou.value = true
    }
  } finally {
    if (n === previaN) previaCarregando.value = false
  }
}
const totalPrevia = computed(() => totalDa(previa.value))

async function salvar() {
  if (salvando.value) return
  // Incluir com a lista de outro formulário (Enter logo depois de digitar) ou com a lista que
  // falhou: pede a lista de novo e espera a pessoa conferir e lançar; nunca grava sem ela.
  if (!editando.value && (!previaEmDia.value || previaFalhou.value)) {
    if (!previaCarregando.value) await atualizarPrevia()
    erroJanela.value = previaFalhou.value ? previaAviso.value : null
    return
  }
  const r = corpoDo(form, tipo)
  if ('erro' in r) {
    erroJanela.value = r.erro
    return
  }
  salvando.value = true
  erroJanela.value = null
  try {
    if (editando.value) {
      const m = mudancasDa(antes, form, r.corpo)
      if (Object.keys(m).length) await api(`${base}/${editando.value.id}`, { method: 'PATCH', body: m })
    } else {
      await api(base, { method: 'POST', body: r.corpo })
    }
    salvando.value = false
    fechar()
    await carregar()
  } catch (e) {
    erroJanela.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center gap-2" data-barra-contas>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          placeholder="Buscar conta…"
          class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          data-campo="busca-contas"
        />
      </div>
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': filtroCentro }"
            data-filtro-centro
          >
            Centro de custo
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-centro
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="filtros.centro = []">Marcar todos</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="filtros.centro = opcoes.centro.map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in opcoes.centro"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!(filtros.centro ?? []).includes(o.valor)"
                  @change="marcarCentro(o.valor, ($event.target as HTMLInputElement).checked)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
              <p v-if="!opcoes.centro.length" class="px-1 py-1 text-xs text-muted-foreground">Nenhuma conta na lista.</p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <LayoutColunasMenu
        v-model:ocultas="colunasOcultas"
        :colunas="colunasOrdenadas"
        :filtros="filtros"
        :opcoes="opcoes"
        :ordem="ordem"
        @filtrar="filtrar"
      />
      <button class="btn btn-sm h-7 py-0" :disabled="!visiveis.length" data-acao="excel" @click="exportarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <button class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
        <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="!isAdmin"
        :title="isAdmin ? undefined : 'Só administrador'"
        data-acao="incluir"
        @click="abrir(null)"
      >
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <SelecaoLoteBarra :selecao="selecao" class="ml-auto">
        <template #janela="{ itens }">
          <div class="max-h-48 overflow-y-auto rounded border" data-contas-janela>
            <table class="w-full text-xs">
              <thead class="sticky top-0 bg-background">
                <tr class="border-b text-left text-muted-foreground">
                  <th class="px-2 py-1 font-medium">{{ aba.agente }}</th>
                  <th class="px-2 py-1 font-medium">Parcela</th>
                  <th class="px-2 py-1 text-right font-medium">Valor</th>
                  <th class="px-2 py-1 font-medium">Vencimento</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in itens" :key="c.id" class="border-b last:border-b-0 align-top">
                  <td class="px-2 py-1 break-words">{{ c.agente || '—' }}</td>
                  <td class="px-2 py-1 break-words">{{ c.parcela }}</td>
                  <td class="px-2 py-1 text-right whitespace-nowrap">{{ valorBr(c.valor) || '—' }}</td>
                  <td class="px-2 py-1 whitespace-nowrap">{{ dataBr(c.vencimento) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="text-xs" data-texto="total">
            Total: <span class="font-semibold">{{ totalJanela.reais }}</span>
            <span v-if="totalJanela.semValor" class="text-muted-foreground"> · {{ numeroLote(totalJanela.semValor) }} sem valor</span>
          </p>
          <p
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="dinheiro"
          >{{ AVISO_DINHEIRO }}</p>
          <p
            v-if="liberaJanela"
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive"
            data-aviso="libera"
          >{{ liberaJanela }}</p>
          <p class="text-xs text-muted-foreground" data-aviso="sem-desfazer">{{ SEM_DESFAZER }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <SelecaoLoteResultado :selecao="selecao" />

    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse" :data-tabela-contas="tipo">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"></th>
            <th v-for="coluna in colunasVisiveis" :key="coluna.chave" class="px-3 py-2 whitespace-nowrap" :class="{ 'text-left': coluna.esquerda }" v-bind="ordem.cabecalho(coluna.chave)">{{ coluna.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !contas.length">
            <td :colspan="colunasVisiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground" data-vazio>
              {{ algumFiltro ? 'Nenhuma conta com este filtro.' : 'Nenhuma conta.' }}
            </td>
          </tr>
          <tr
            v-for="c in visiveis"
            :key="c.id"
            :class="{ 'cursor-pointer': isAdmin }"
            :data-conta="c.id"
            @click="abrir(c)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="c" />
            </td>
            <td
              v-for="coluna in colunasVisiveis"
              :key="coluna.chave"
              class="px-3 py-2"
              :class="coluna.esquerda ? 'text-left' : 'whitespace-nowrap'"
              :data-coluna="coluna.chave"
            >
              <span v-if="coluna.chave === 'observacao'" class="whitespace-pre-line">{{ celula(c, 'observacao') }}</span>
              <template v-else>{{ celula(c, coluna.chave) }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Celular: um cartão por conta, com as mesmas colunas do Layout. -->
    <div class="md:hidden space-y-2">
      <div
        v-for="c in visiveis"
        :key="c.id"
        class="relative border rounded-md p-3 pl-8 hover:bg-muted/20"
        :class="{ 'cursor-pointer': isAdmin }"
        :data-cartao="c.id"
        @click="abrir(c)"
      >
        <SelecaoLoteCaixa :selecao="selecao" :item="c" canto />
        <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs" data-cartao-miolo>
          <div v-for="coluna in colunasVisiveis" :key="coluna.chave" :data-campo="coluna.chave" class="break-words" :class="{ 'col-span-2': coluna.esquerda }">
            <span class="mr-1 text-muted-foreground">{{ coluna.rotulo }}:</span>
            <span class="whitespace-pre-line">{{ celula(c, coluna.chave) }}</span>
          </div>
        </div>
      </div>
      <div v-if="!carregando && !visiveis.length" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
        {{ algumFiltro ? 'Nenhuma conta com este filtro.' : 'Nenhuma conta.' }}
      </div>
    </div>

    <!-- Incluir / editar -->
    <div
      v-if="janela"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="conta"
      @click.self="fechar"
    >
      <form class="w-full max-w-lg max-h-[calc(100vh-32px)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3" @submit.prevent="salvar">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ editando ? aba.editar : aba.incluir }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-erro-janela>
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <p v-if="erroCadastros" class="text-xs text-destructive">{{ erroCadastros }}</p>

        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            Centro de custo
            <select v-model="form.centro_custo_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="centro_custo_id">
              <option value="">—</option>
              <option v-for="c in centros" :key="c.id" :value="c.id">{{ c.nome }}</option>
            </select>
          </label>
          <label class="block text-xs text-muted-foreground">
            {{ aba.agente }} *
            <select v-model="form.agente_id" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="agente_id">
              <option value="">—</option>
              <option v-for="a in agentes" :key="a.id" :value="a.id">{{ a.nome }}</option>
            </select>
          </label>
        </div>
        <p v-if="!erroCadastros && !agentes.length" class="text-xs text-muted-foreground" data-aviso="sem-agente">
          Nenhum {{ aba.agente.toLowerCase() }} cadastrado. Cadastre em
          <NuxtLink :to="aba.cadastro" class="text-primary hover:underline">Cadastros › Financeiro › {{ aba.agente }}</NuxtLink>.
        </p>
        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            Emissão
            <input v-model="form.emissao" type="date" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="emissao" />
          </label>
          <label class="block text-xs text-muted-foreground">
            {{ rotuloVencimento }} *
            <input v-model="form.vencimento" type="date" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="vencimento" />
          </label>
        </div>
        <label class="block text-xs text-muted-foreground">
          Observação
          <textarea v-model="form.observacao" rows="3" maxlength="2000" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground resize-y" data-campo="observacao" />
        </label>
        <label class="block text-xs text-muted-foreground">
          Valor
          <input v-model="form.valor" type="text" inputmode="decimal" placeholder="ex: 1.500,00" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="valor" />
        </label>

        <!-- Editar: a posição fica como está. -->
        <p v-if="editando" class="text-xs text-muted-foreground" data-texto="parcela">
          Parcela: <span class="text-foreground">{{ editando.parcela }}</span>
        </p>

        <!-- Repetição: Frequência OU Parcelamento (só no Incluir). -->
        <fieldset v-else class="rounded border px-3 py-2 space-y-2" data-repeticao>
          <legend class="px-1 text-xs text-muted-foreground">Repetição</legend>
          <div class="flex gap-4 text-sm">
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" class="size-4 accent-primary" :checked="form.repeticao === 'frequencia'" data-repeticao-opcao="frequencia" @change="marcarRepeticao('frequencia', ($event.target as HTMLInputElement).checked)" />
              Frequência
            </label>
            <label class="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" class="size-4 accent-primary" :checked="form.repeticao === 'parcelamento'" data-repeticao-opcao="parcelamento" @change="marcarRepeticao('parcelamento', ($event.target as HTMLInputElement).checked)" />
              Parcelamento
            </label>
          </div>
          <p v-if="form.repeticao === 'nenhuma'" class="text-xs text-muted-foreground">Sem marcar nenhuma: só uma conta, com Parcela “—”.</p>
          <label v-if="form.repeticao === 'frequencia'" class="block text-xs text-muted-foreground">
            Frequência (lança sempre 1 ano)
            <select v-model="form.frequencia" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="frequencia">
              <option v-for="f in FREQUENCIAS" :key="f.valor" :value="f.valor">{{ f.rotulo }} — {{ f.contas }} conta{{ f.contas === 1 ? '' : 's' }}</option>
            </select>
          </label>
          <div v-if="form.repeticao === 'parcelamento'" class="grid grid-cols-2 gap-2">
            <label class="block text-xs text-muted-foreground">
              Nº de parcelas
              <input v-model="form.parcelas" type="number" min="2" :max="PARCELAS_MAX" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="parcelas" />
            </label>
            <label class="block text-xs text-muted-foreground">
              Intervalo
              <select class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="intervalo">
                <option value="mensal" selected>Mensal</option>
              </select>
            </label>
            <fieldset class="col-span-2 text-xs text-muted-foreground">
              <legend>O valor é</legend>
              <div class="mt-1 flex gap-4 text-sm text-foreground">
                <label class="flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.valor_e" type="radio" value="total" class="accent-primary" data-valor-e="total" />
                  Total (divide nas parcelas)
                </label>
                <label class="flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.valor_e" type="radio" value="parcela" class="accent-primary" data-valor-e="parcela" />
                  De cada parcela
                </label>
              </div>
            </fieldset>
          </div>
        </fieldset>

        <!-- A lista que será lançada (do servidor), antes de lançar. -->
        <div v-if="!editando" class="space-y-1" data-previa>
          <p class="text-xs text-muted-foreground">
            Contas que serão lançadas
            <template v-if="previa.length">: <span class="text-foreground font-medium">{{ previa.length }}</span> · total {{ totalPrevia.reais }}</template>
            <Loader2 v-if="previaCarregando" class="inline h-3 w-3 animate-spin ml-1" />
          </p>
          <p v-if="previaAviso" class="text-xs text-muted-foreground" data-previa-aviso>{{ previaAviso }}</p>
          <div v-else-if="previa.length" class="max-h-48 overflow-y-auto rounded border">
            <table class="w-full text-xs">
              <thead class="sticky top-0 bg-background">
                <tr class="border-b text-left text-muted-foreground">
                  <th class="px-2 py-1 font-medium">Parcela</th>
                  <th class="px-2 py-1 font-medium">Vencimento</th>
                  <th class="px-2 py-1 text-right font-medium">Valor</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(p, i) in previa" :key="i" class="border-b last:border-b-0">
                  <td class="px-2 py-1">{{ p.parcela }}</td>
                  <td class="px-2 py-1 whitespace-nowrap">{{ dataBr(p.vencimento) }}</td>
                  <td class="px-2 py-1 text-right whitespace-nowrap">{{ valorBr(p.valor) || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="flex justify-end gap-2 pt-1">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="fechar">Cancelar</button>
          <button type="submit" class="btn btn-sm btn-primary h-7 py-0" :disabled="salvando || (!editando && !previaEmDia)" data-acao="salvar">
            <Loader2 v-if="salvando" class="h-3.5 w-3.5 mr-1 animate-spin" />
            {{ editando ? 'Salvar' : previaFalhou ? 'Tentar de novo' : previa.length > 1 ? `Lançar ${previa.length} contas` : 'Lançar' }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>
