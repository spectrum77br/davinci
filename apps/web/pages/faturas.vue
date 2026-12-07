<script setup lang="ts">
// Configurações › Faturas: as assinaturas e planos recorrentes (só administrador).
// M-575 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como
// Estoque › Produtos, pela peça comum da M-550 (composables/useSelecaoLote.ts; como usar:
// components/SelecaoLote.LEIAME.md). Caixinha na 1ª coluna (cabeçalho vazio) e no canto de cima
// à esquerda do cartão (vista estreita): só marca, não abre a janela. Clicar no resto da linha ou
// do cartão abre o "Editar fatura" de hoje, sem o "remover" (excluir só pela lixeira). Na barra:
// recarregar | + Incluir (branco, no lugar do "Nova fatura" da direita: a mesma janela "Nova
// fatura") e, à direita, Selecionar todos | lixeira | "24 faturas · 0 selecionadas" ×. Incluir e
// excluir = administrador, como hoje (a página e o menu já são só dele). Tela de risco (dinheiro):
// a janela "Excluir selecionadas" lista as marcadas com Serviço, Detalhes, Valor e Vencimento, o
// total em R$ (sem valor = zero; "N sem valor"), o aviso em destaque e a pergunta do "remover" de
// hoje no plural; sem detalhe do servidor, o Excluir liga ao abrir. A rota é POST
// /api/faturas/excluir-varios: cada fatura pelo "remover" de hoje (apaga de vez: "Não dá para
// desfazer."); as recusadas seguem marcadas, com o motivo. A seleção não fica guardada: o
// recarregar limpa.
import { computed, ref } from 'vue'
import { TABS_CONFIGURACOES } from '~/lib/navGroups'
import { Plus, RefreshCw, X } from 'lucide-vue-next'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  middleware: ['admin'],
})

const { api } = useApi()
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

await refresh()

// ---- Create modal ----
const showNew = ref(false)
const draft = ref<{ servico: string; detalhes: string; plano: string; valor: string; data_vencimento: string }>({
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

async function createFatura() {
  if (!draft.value.servico.trim() || !draft.value.data_vencimento) {
    createErr.value = 'preencha serviço e data de vencimento'
    return
  }
  creating.value = true
  createErr.value = null
  try {
    await api('/api/faturas', {
      method: 'POST',
      body: {
        servico: draft.value.servico.trim(),
        detalhes: draft.value.detalhes.trim() || null,
        plano: draft.value.plano.trim() || null,
        valor: draft.value.valor.trim() ? Number(draft.value.valor.replace(',', '.')) : null,
        data_vencimento: draft.value.data_vencimento,
      },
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
const editDraft = ref<{ servico: string; detalhes: string; plano: string; valor: string; data_vencimento: string }>({
  servico: '',
  detalhes: '',
  plano: '',
  valor: '',
  data_vencimento: '',
})
const saving = ref(false)
const editErr = ref<string | null>(null)

function openEdit(f: Fatura) {
  editing.value = f
  editDraft.value = {
    servico: f.servico,
    // Mostra um item por linha no textarea (converte dados legados " / ").
    detalhes: splitDetalhes(f.detalhes).join('\n'),
    plano: f.plano || '',
    valor: f.valor != null ? String(f.valor) : '',
    data_vencimento: f.data_vencimento,
  }
  editErr.value = null
}

async function saveEdit() {
  if (!editing.value) return
  saving.value = true
  editErr.value = null
  try {
    await api(`/api/faturas/${editing.value.id}`, {
      method: 'PATCH',
      body: {
        servico: editDraft.value.servico.trim(),
        detalhes: editDraft.value.detalhes.trim() || null,
        plano: editDraft.value.plano.trim() || null,
        valor: editDraft.value.valor.trim() ? Number(editDraft.value.valor.replace(',', '.')) : null,
        data_vencimento: editDraft.value.data_vencimento,
      },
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
</script>

<template>
  <div class="space-y-4">
    <RouteTabs :tabs="TABS_CONFIGURACOES" />
    <!-- M-575: à esquerda, recarregar | + Incluir (branco, no tamanho da barra do molde: abre a
         janela "Nova fatura" de hoje; o "Nova fatura" da direita saiu); à direita, a peça da
         M-550: Selecionar todos | lixeira | "24 faturas · 0 selecionadas" ×. Na janela da
         lixeira, depois da pergunta do "remover" de hoje: as marcadas com Serviço, Detalhes,
         Valor e Vencimento, o total em R$, o aviso do dinheiro e "Não dá para desfazer." -->
    <div class="flex flex-wrap items-center gap-3">
      <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Faturas</h1>
      <Button size="sm" variant="ghost" :disabled="loading" data-acao="recarregar" @click="recarregar">
        <RefreshCw class="size-4 mr-1" /> recarregar
      </Button>
      <button v-if="isAdmin" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="openNew">
        <Plus class="size-4 mr-1" /> Incluir
      </button>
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

    <!-- Desktop table
         M-242 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas (Valor sem mono, Serviço
         sem negrito), tudo no centro; à esquerda a 1ª coluna (Serviço) e a lista de Detalhes
         (uma linha por item, cabeçalho também); o cabeçalho não quebra linha, como hoje (o
         whitespace-nowrap vai em cada th: a classe comum põe white-space: normal direto no th);
         sem linha vertical
         (saiu a grade [&_th]:border/[&_td]:border): só o traço horizontal e uma moldura, a de fora
         (0,75px, raio 4px). Saíram também o fundo cinza e o alinhamento do cabeçalho, o traço e o
         hover da linha e o cinza das células, que venciam os comuns. Ficam os selos de Status e o
         "nenhuma fatura".
         M-575: na frente, a caixinha de seleção (cabeçalho vazio; o clique nela só marca); o
         Serviço deixou de ser a 1ª coluna, então continua à esquerda pelo text-left. -->
    <div class="hidden md:block rounded border-[0.75px] overflow-x-auto">
      <table class="tabela-padrao w-full text-sm min-w-[700px] border-collapse">
        <thead>
          <tr>
            <th class="px-2 py-2 w-8 whitespace-nowrap" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Serviço</th>
            <th class="px-3 py-2 whitespace-nowrap text-left">Detalhes</th>
            <th class="px-3 py-2 whitespace-nowrap">Plano</th>
            <th class="px-3 py-2 whitespace-nowrap">Valor</th>
            <th class="px-3 py-2 whitespace-nowrap">Vencimento</th>
            <th class="px-3 py-2 whitespace-nowrap">Status</th>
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
            <td class="px-3 py-2 whitespace-nowrap text-left">{{ f.servico }}</td>
            <td class="px-3 py-2 text-left align-top">
              <template v-if="splitDetalhes(f.detalhes).length">
                <div v-for="(d, i) in splitDetalhes(f.detalhes)" :key="i" class="whitespace-nowrap leading-relaxed">{{ d }}</div>
              </template>
              <template v-else>—</template>
            </td>
            <td class="px-3 py-2">{{ f.plano || '—' }}</td>
            <td class="px-3 py-2 whitespace-nowrap">{{ fmtValor(f.valor) }}</td>
            <td class="px-3 py-2 whitespace-nowrap">{{ fmtDate(f.data_vencimento) }}</td>
            <td class="px-3 py-2 whitespace-nowrap">
              <span class="text-xs px-2 py-0.5 rounded border" :class="statusOf(f).cls">{{ statusOf(f).label }}</span>
            </td>
          </tr>
          <tr v-if="!loading && rows.length === 0">
            <td colspan="7" class="px-3 py-6 text-center text-muted-foreground">nenhuma fatura</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Mobile cards. M-575: a caixinha no canto de cima à esquerda do cartão (só marca); clicar
         no resto do cartão abre o "Editar fatura". O conteúdo de hoje vai num miolo com o
         space-y-2: no cartão, a caixinha (1º filho, absoluta) faria o space-y (Tailwind 3: margem
         em cima de quem vem depois do 1º) empurrar o cabeçalho do cartão 8px para baixo. -->
    <div class="md:hidden space-y-2">
      <div
        v-for="f in sortedRows"
        :key="f.id"
        class="relative border rounded-md p-3 pl-8 hover:bg-muted/20 cursor-pointer"
        :data-cartao="f.id"
        @click="openEdit(f)"
      >
        <SelecaoLoteCaixa :selecao="selecao" :item="f" canto />
        <div class="space-y-2" data-cartao-miolo>
          <div class="flex items-start gap-2">
            <div class="flex-1 min-w-0">
              <div class="font-medium truncate">{{ f.servico }}</div>
              <div class="text-xs text-muted-foreground truncate">{{ f.plano || '—' }}</div>
            </div>
            <span class="text-[10px] px-1.5 py-0.5 rounded border shrink-0" :class="statusOf(f).cls">{{ statusOf(f).label }}</span>
          </div>
          <div v-if="splitDetalhes(f.detalhes).length" class="text-xs">
            <div class="text-muted-foreground">Detalhes:</div>
            <div v-for="(d, i) in splitDetalhes(f.detalhes)" :key="i" class="break-words">{{ d }}</div>
          </div>
          <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <div><span class="text-muted-foreground">Vencimento:</span> {{ fmtDate(f.data_vencimento) }}</div>
            <div><span class="text-muted-foreground">Valor:</span> {{ fmtValor(f.valor) }}</div>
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
