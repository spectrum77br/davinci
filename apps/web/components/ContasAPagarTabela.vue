<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { lerValor } from '~/lib/imobilizado'
import { useLayoutContas } from '~/composables/useLayoutContas'
import { Plus, RefreshCw, X } from 'lucide-vue-next'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

const { api, bloquear } = useFinanceiroContasApi()
const isAdmin = useIsAdmin()

type Fatura = {
  id: string
  servico: string
  detalhes: string | null
  plano: string | null
  valor: string | number | null
  data_vencimento: string
  created_by: string | null
  created_at: string
  updated_at: string
}

const rows = ref<Fatura[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

async function refresh() {
  loading.value = true
  error.value = null
  try {
    rows.value = await api<Fatura[]>('/api/faturas')
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

onMounted(refresh)

// ---- Create modal ----
const showNew = ref(false)
type CamposFatura = { servico: string; detalhes: string; plano: string; valor: string; data_vencimento: string }

const draft = ref<CamposFatura>({
  servico: '',
  detalhes: '',
  plano: '',
  valor: '',
  data_vencimento: '',
})
const creating = ref(false)
const createErr = ref<string | null>(null)

function openNew() {
  draft.value = { servico: '', detalhes: '', plano: '', valor: '', data_vencimento: '' }
  createErr.value = null
  showNew.value = true
}

function dadosFatura(campos: CamposFatura): { dados: Pick<Fatura, keyof CamposFatura> } | { erro: string } {
  if (!campos.servico.trim() || !campos.data_vencimento) {
    return { erro: 'Preencha serviço e data de vencimento.' }
  }
  let valor: number | null = null
  if (campos.valor.trim()) {
    const quantia = lerValor(campos.valor, true)
    if ('erro' in quantia) return quantia
    valor = Number(quantia.valor)
    if (Math.abs(valor) > 9_999_999_999.99) {
      return { erro: 'O valor máximo é R$ 9.999.999.999,99.' }
    }
  }
  return { dados: {
    servico: campos.servico.trim(),
    detalhes: campos.detalhes.trim() || null,
    plano: campos.plano.trim() || null,
    valor,
    data_vencimento: campos.data_vencimento,
  } }
}

async function createFatura() {
  if (creating.value) return
  const resultado = dadosFatura(draft.value)
  if ('erro' in resultado) {
    createErr.value = resultado.erro
    return
  }
  creating.value = true
  createErr.value = null
  try {
    await api('/api/faturas', {
      method: 'POST',
      body: resultado.dados,
    })
    showNew.value = false
    await refresh()
  } catch (e: any) {
    createErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    creating.value = false
  }
}

// ---- Edit modal ----
const editing = ref<Fatura | null>(null)
const editDraft = ref<CamposFatura>({
  servico: '',
  detalhes: '',
  plano: '',
  valor: '',
  data_vencimento: '',
})
const saving = ref(false)
const editErr = ref<string | null>(null)

function camposDaFatura(f: Fatura): CamposFatura {
  return {
    servico: f.servico,
    // Mostra um item por linha no textarea (converte dados legados " / ").
    detalhes: splitDetalhes(f.detalhes).join('\n'),
    plano: f.plano || '',
    valor: f.valor != null ? String(f.valor) : '',
    data_vencimento: f.data_vencimento,
  }
}

function openEdit(f: Fatura) {
  editing.value = f
  editDraft.value = camposDaFatura(f)
  editErr.value = null
}

async function saveEdit() {
  if (!editing.value || saving.value) return
  const resultado = dadosFatura(editDraft.value)
  if ('erro' in resultado) {
    editErr.value = resultado.erro
    return
  }
  const anterior = camposDaFatura(editing.value)
  const campos = Object.keys(anterior) as (keyof CamposFatura)[]
  const alteracoes = Object.fromEntries(
    campos.filter(campo => editDraft.value[campo] !== anterior[campo])
      .map(campo => [campo, resultado.dados[campo]]),
  )
  saving.value = true
  editErr.value = null
  try {
    await api(`/api/faturas/${editing.value.id}`, {
      method: 'PATCH',
      body: alteracoes,
    })
    editing.value = null
    await refresh()
  } catch (e: any) {
    editErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    saving.value = false
  }
}

function fmtDate(s: string | null) {
  if (!s) return '—'
  const [y, m, d] = s.split('-').map((n) => Number(n))
  if (!y || !m || !d) return s
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}

function fmtValor(v: string | number | null) {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (Number.isNaN(n)) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// Quebra os detalhes em itens (um por linha) — aceita quebra de linha ou " / "
// pra ficar com cara de planilha, cada item na sua linha.
function splitDetalhes(s: string | null): string[] {
  if (!s) return []
  return s
    .split(/\r?\n|\s*\/\s*/)
    .map((x) => x.trim())
    .filter(Boolean)
}

// Dias até o vencimento (negativo = já venceu). Compara datas locais.
function daysUntil(s: string): number {
  const [y, m, d] = s.split('-').map((n) => Number(n))
  const venc = new Date(y, m - 1, d)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  venc.setHours(0, 0, 0, 0)
  return Math.round((venc.getTime() - today.getTime()) / 86_400_000)
}

// Ordem alfabética por serviço (case-insensitive, pt-BR, numérica) —
// mantém a lista organizada independente da ordem que o backend devolve.
const sortedRows = computed(() =>
  [...rows.value].sort((a, b) => {
    const s = (a.servico || '').localeCompare(b.servico || '', 'pt-BR', { sensitivity: 'base', numeric: true })
    if (s !== 0) return s
    return (a.detalhes || '').localeCompare(b.detalhes || '', 'pt-BR', { sensitivity: 'base', numeric: true })
  }),
)

// ===========================================================================
// M-575: as marcadas e a lixeira (a peça da M-550)
// ===========================================================================
// O aviso da janela (do pedido do dono, letra por letra).
const AVISO_DINHEIRO = 'Atenção: faturas envolvem dinheiro. Confira serviço, valor e vencimento antes de excluir.'
// O DELETE de hoje apaga a fatura de vez (não há lixeira nem como voltar).
const SEM_DESFAZER = 'Não dá para desfazer.'
// A pergunta do "remover" de hoje ("Remover esta fatura?"); com várias, no plural.
const perguntaRemover = (n: number) => (n === 1 ? 'Remover esta fatura?' : `Remover as ${numeroLote(n)} faturas selecionadas?`)
// O nome da fatura nas recusas e na caixinha: o mesmo serviço aparece em várias linhas, então vai
// com o 1º item dos detalhes e o vencimento ("hostinguer · hadken.com · 31/12/2030"). O mesmo do
// servidor (routers/faturas.nome_da_fatura).
const nomeDaFatura = (f: Fatura) => [f.servico, splitDetalhes(f.detalhes)[0], fmtDate(f.data_vencimento)].filter(Boolean).join(' · ')

const rotaFaturas = rotaDeLote<Fatura>({ api, url: '/api/faturas/excluir-varios', idDe: (f) => f.id })
const selecao = useSelecaoLote<Fatura>({
  itens: sortedRows,
  idDe: (f) => f.id,
  nomeDe: nomeDaFatura,
  singular: 'fatura',
  plural: 'faturas',
  genero: 'a', // "24 faturas · 0 selecionadas", "2 excluídas"
  total: () => rows.value.length, // o total da lista
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    lote: rotaFaturas.lote,
    frase: (l) => perguntaRemover(l.length),
    lista: false, // a janela lista as marcadas com Serviço, Detalhes, Valor e Vencimento (abaixo)
  },
  aoTerminar: () => refresh(),
})

// O total das marcadas na janela, em centavos (sem valor = zero), e quantas estão sem valor.
function totalDa(lista: Fatura[]): { reais: string; semValor: number } {
  let centavos = 0
  let semValor = 0
  for (const f of lista) {
    const n = f.valor == null || f.valor === '' ? NaN : Number(f.valor)
    if (Number.isNaN(n)) semValor++
    else centavos += Math.round(n * 100)
  }
  const reais = (centavos / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return { reais: `R$ ${reais}`, semValor }
}

const totalJanela = computed(() => totalDa(selecao.janelaItens as Fatura[]))

// O recarregar de hoje; agora também limpa a seleção.
async function recarregar() {
  selecao.limpar()
  await refresh()
}

type Status = { label: string; cls: string }
function statusOf(f: Fatura): Status {
  const dd = daysUntil(f.data_vencimento)
  if (dd < 0) return { label: `vencida há ${-dd}d`, cls: 'border-red-500 text-red-500' }
  if (dd === 0) return { label: 'vence hoje', cls: 'border-red-500 text-red-500' }
  if (dd === 1) return { label: 'vence amanhã', cls: 'border-amber-500 text-amber-500' }
  if (dd <= 7) return { label: `${dd} dias`, cls: 'border-amber-500 text-amber-500' }
  return { label: `${dd} dias`, cls: 'border-emerald-500 text-emerald-500' }
}

const layout = useLayoutContas([
  { chave: 'servico', rotulo: 'Serviço', esquerda: true, texto: (f: Fatura) => f.servico },
  { chave: 'detalhes', rotulo: 'Detalhes', esquerda: true },
  { chave: 'plano', rotulo: 'Plano', texto: (f: Fatura) => f.plano || '—' },
  { chave: 'valor', rotulo: 'Valor', texto: (f: Fatura) => fmtValor(f.valor) },
  { chave: 'vencimento', rotulo: 'Vencimento', texto: (f: Fatura) => fmtDate(f.data_vencimento) },
  { chave: 'status', rotulo: 'Status' },
], 'financeiro.contasAPagar')
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Contas a pagar</h1>
    <div class="flex flex-wrap items-center gap-2">
      <FinanceiroLayoutColunas :layout="layout" />
      <Button size="sm" variant="ghost" :disabled="loading" data-acao="recarregar" @click="recarregar">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <button v-if="isAdmin" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="openNew">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
      <FinanceiroBloquear @click="bloquear" />
      <SelecaoLoteBarra :selecao="selecao">
        <template #janela="{ itens }">
          <div class="max-h-48 overflow-y-auto rounded border" data-faturas-janela>
            <table class="w-full text-xs">
              <thead class="sticky top-0 bg-background">
                <tr class="border-b text-left text-muted-foreground">
                  <th class="px-2 py-1 font-medium">Serviço</th>
                  <th class="px-2 py-1 font-medium">Detalhes</th>
                  <th class="px-2 py-1 text-right font-medium">Valor</th>
                  <th class="px-2 py-1 font-medium">Vencimento</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="f in itens" :key="f.id" class="border-b last:border-b-0 align-top">
                  <td class="px-2 py-1 break-words">{{ f.servico }}</td>
                  <td class="px-2 py-1 break-words">{{ splitDetalhes(f.detalhes).join(', ') || '—' }}</td>
                  <td class="px-2 py-1 text-right whitespace-nowrap">{{ fmtValor(f.valor) }}</td>
                  <td class="px-2 py-1 whitespace-nowrap">{{ fmtDate(f.data_vencimento) }}</td>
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
          <p class="text-xs text-muted-foreground" data-aviso="sem-desfazer">{{ SEM_DESFAZER }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <p class="text-sm text-muted-foreground">
      Assinaturas e planos recorrentes. Você recebe um alerta na tela 1 dia antes do vencimento.
      Ao renovar, edite a data de vencimento pro próximo ciclo.
    </p>

    <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>

    <!-- M-575: o fim da lixeira — "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"></th>
            <th v-for="coluna in layout.visiveis" :key="coluna.chave" class="px-3 py-2 whitespace-nowrap" :class="{ 'text-left': coluna.esquerda }" v-bind="layout.cabecalho(coluna.chave)">{{ coluna.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="f in sortedRows"
            :key="f.id"
            class="cursor-pointer"
            @click="openEdit(f)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="f" />
            </td>
            <td v-for="coluna in layout.visiveis" :key="coluna.chave" class="px-3 py-2 whitespace-nowrap" :class="{ 'text-left': coluna.esquerda }">
              <template v-if="coluna.chave === 'detalhes'">
                <div v-for="(detalhe, i) in splitDetalhes(f.detalhes)" :key="i" class="leading-relaxed">{{ detalhe }}</div>
                <template v-if="!splitDetalhes(f.detalhes).length">—</template>
              </template>
              <span v-else-if="coluna.chave === 'status'" class="text-xs px-2 py-0.5 rounded border" :class="statusOf(f).cls">{{ statusOf(f).label }}</span>
              <template v-else>{{ coluna.texto?.(f) }}</template>
            </td>
          </tr>
          <tr v-if="!loading && rows.length === 0">
            <td :colspan="layout.visiveis.length + 1" class="px-3 py-6 text-center text-muted-foreground">nenhuma fatura</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="md:hidden space-y-2">
      <div
        v-for="f in sortedRows"
        :key="f.id"
        class="relative border rounded-md p-3 pl-8 hover:bg-muted/20 cursor-pointer"
        :data-cartao="f.id"
        @click="openEdit(f)"
      >
        <SelecaoLoteCaixa :selecao="selecao" :item="f" canto />
        <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs" data-cartao-miolo>
          <div v-for="coluna in layout.visiveis" :key="coluna.chave" :data-campo="coluna.chave" class="break-words" :class="{ 'col-span-2': coluna.esquerda }">
            <span class="mr-1 text-muted-foreground">{{ coluna.rotulo }}:</span>
            <template v-if="coluna.chave === 'detalhes'">
              <div v-for="(detalhe, i) in splitDetalhes(f.detalhes)" :key="i">{{ detalhe }}</div>
              <template v-if="!splitDetalhes(f.detalhes).length">—</template>
            </template>
            <span v-else-if="coluna.chave === 'status'" class="text-[10px] px-1.5 py-0.5 rounded border" :class="statusOf(f).cls">{{ statusOf(f).label }}</span>
            <span v-else :class="{ 'font-medium': coluna.chave === 'servico' }">{{ coluna.texto?.(f) }}</span>
          </div>
        </div>
      </div>
      <div v-if="!loading && rows.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
        nenhuma fatura
      </div>
    </div>

    <!-- Create modal -->
    <div v-if="showNew" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showNew = false">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Nova fatura</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showNew = false">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <div>
            <Label>Serviço *</Label>
            <Input v-model="draft.servico" placeholder="ex: Hostinguer" />
          </div>
          <div>
            <Label>Detalhes</Label>
            <textarea
              v-model="draft.detalhes"
              rows="3"
              placeholder="um por linha, ex:&#10;hadken.com&#10;gestaoestoque.com"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
            />
          </div>
          <div>
            <Label>Plano</Label>
            <Input v-model="draft.plano" placeholder="ex: Plano 12 meses" />
          </div>
          <div>
            <Label>Valor</Label>
            <Input v-model="draft.valor" inputmode="decimal" placeholder="ex: 300,00" />
          </div>
          <div>
            <Label>Data de vencimento *</Label>
            <Input v-model="draft.data_vencimento" type="date" />
          </div>
        </div>
        <div v-if="createErr" class="text-sm text-red-500">erro: {{ createErr }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="creating" @click="showNew = false">cancelar</Button>
          <Button :disabled="creating" @click="createFatura">
            {{ creating ? 'criando…' : 'Criar' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Edit modal -->
    <div v-if="editing" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="editing = null">
      <div class="bg-background border rounded-lg w-full max-w-md p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Editar fatura</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="editing = null">
            <X class="size-4" />
          </Button>
        </div>
        <div class="space-y-3">
          <div>
            <Label>Serviço</Label>
            <Input v-model="editDraft.servico" />
          </div>
          <div>
            <Label>Detalhes</Label>
            <textarea
              v-model="editDraft.detalhes"
              rows="3"
              placeholder="um por linha, ex:&#10;hadken.com&#10;gestaoestoque.com"
              class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
            />
          </div>
          <div>
            <Label>Plano</Label>
            <Input v-model="editDraft.plano" />
          </div>
          <div>
            <Label>Valor</Label>
            <Input v-model="editDraft.valor" inputmode="decimal" />
          </div>
          <div>
            <Label>Data de vencimento</Label>
            <Input v-model="editDraft.data_vencimento" type="date" />
          </div>
        </div>
        <div v-if="editErr" class="text-sm text-red-500">erro: {{ editErr }}</div>
        <!-- M-575: o "remover" saiu daqui (excluir só pela lixeira da barra). -->
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="editing = null">cancelar</Button>
          <Button :disabled="saving" @click="saveEdit">
            {{ saving ? 'salvando…' : 'Salvar' }}
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
