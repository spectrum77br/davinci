<script setup lang="ts">
// Janela do pagamento da DUIMP do lote da Importação — M-275 (02/12/2026): a mesma de antes (saiu
// da página), aberta pelo "Lançar pagamento" do painel do lote ou pela oferta depois de inserir o
// PDF da DUIMP. Lança as contas a pagar em nome de isatrading em N parcelas iguais (o resto dos
// centavos na última), mensais ou semanais a partir do 1º vencimento: POST …/di-pagamento, a rota
// de sempre (quem grava: importacao.edit; administrador). Textos sem "Bling" nem "DI" (pedido).
// O valor é texto (não type=number) para aceitar o formato digitado: "208.500,00"; a linha embaixo
// confere a conta ("R$ 208.500,00 em 3x de R$ 69.500,00"), contra o erro de casa decimal.
// `onAtualizado` e `onRecarregar` são funções (não eventos): a resposta que chega depois de a
// janela fechar ainda chega a quem abriu.
import { computed, onBeforeUnmount, onMounted, reactive } from 'vue'
import { X } from 'lucide-vue-next'
import { isoToday } from '~/lib/date'
import { lerValor, nomeDoLote, type LoteImportacao } from '~/lib/importacaoLote'

const props = defineProps<{
  lote: LoteImportacao
  api?: (path: string, opts?: any) => Promise<any>
  onAtualizado?: (lote: LoteImportacao) => void
  // Lançamento parcial: o servidor gravou o que deu; quem abriu relê os lotes.
  onRecarregar?: () => void
}>()
const emit = defineEmits<{ fechar: [] }>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)
const toasts = useToasts()

const form = reactive({
  valor_total: '',
  parcelas: 1,
  periodo: 'mensal' as 'mensal' | 'semanal',
  primeiro_vencimento: isoToday(),
  saving: false,
})
const nome = computed(() => nomeDoLote(props.lote))
const tituloId = `janela-pagamento-${Math.random().toString(36).slice(2, 9)}`

const reais = (n: number) => n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
function valorLido(): number {
  const n = lerValor(form.valor_total)
  return n == null || Number.isNaN(n) ? Number.NaN : n
}
function formatarValor() {
  const n = valorLido()
  if (!Number.isFinite(n) || n <= 0) return
  form.valor_total = n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
const previa = computed(() => {
  const n = valorLido()
  if (!Number.isFinite(n) || n <= 0) return ''
  const p = form.parcelas > 0 ? form.parcelas : 1
  return `${reais(n)} em ${p}x de ${reais(n / p)}`
})

async function lancar() {
  if (form.saving) return
  const valor = valorLido()
  if (!Number.isFinite(valor) || valor <= 0) {
    toasts.warning('Valor inválido', 'Informe o valor total da DUIMP.')
    return
  }
  if (!form.primeiro_vencimento) {
    toasts.warning('Vencimento inválido', 'Informe o primeiro vencimento.')
    return
  }
  form.saving = true
  try {
    const lote = await chamar(`/api/importacao/lotes/${props.lote.id}/di-pagamento`, {
      method: 'POST',
      body: {
        valor_total: valor,
        parcelas: form.parcelas,
        periodo: form.periodo,
        primeiro_vencimento: form.primeiro_vencimento,
      },
    })
    props.onAtualizado?.(lote)
    toasts.success('Pagamento lançado', `${form.parcelas}x (${form.periodo}) em nome de isatrading.`)
    emit('fechar')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    if (code === 'di_pagamento_ja_lancado') {
      toasts.warning('Já lançado', 'O pagamento desta DUIMP já foi lançado.')
      emit('fechar')
    } else if (code === 'di_sem_numero') {
      toasts.warning('Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote antes de lançar.')
      emit('fechar')
    } else if (code === 'bling_sem_integracao') {
      toasts.error('Sem integração', 'Configure a integração das contas a pagar primeiro.')
    } else if (code === 'di_pagamento_parcial') {
      toasts.error(
        'Lançamento parcial',
        `Parte das parcelas falhou (${e?.data?.detail?.lancadas ?? 0} lançadas). Confira as contas a pagar antes de tentar de novo.`,
      )
      props.onRecarregar?.()
      emit('fechar')
    } else {
      toasts.error('Falha no lançamento', 'Erro ao lançar o pagamento.')
    }
  } finally {
    form.saving = false
  }
}

function aoTecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && !form.saving) emit('fechar')
}
onMounted(() => document.addEventListener('keydown', aoTecla))
onBeforeUnmount(() => document.removeEventListener('keydown', aoTecla))
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4"
      @click.self="!form.saving && emit('fechar')"
    >
      <div
        role="dialog"
        aria-modal="true"
        :aria-labelledby="tituloId"
        class="w-full max-w-md rounded-lg bg-background shadow-xl"
        data-janela-pagamento
      >
        <div class="flex items-center justify-between border-b px-4 py-3">
          <h3 :id="tituloId" class="text-sm font-semibold" data-titulo-janela>Pagamento da DUIMP — {{ nome }}</h3>
          <button type="button" class="text-muted-foreground hover:text-foreground" aria-label="Fechar" :disabled="form.saving" @click="emit('fechar')">
            <X class="size-4" />
          </button>
        </div>
        <div class="space-y-3 p-4 text-sm">
          <p class="text-[11px] text-muted-foreground">
            Lança as contas a pagar em nome de <strong>isatrading</strong>,
            dividindo o valor total nas parcelas escolhidas.
          </p>
          <label class="flex flex-col gap-1">
            <span class="text-[10px] text-muted-foreground">Valor total (R$) *</span>
            <input
              v-model="form.valor_total"
              type="text"
              inputmode="decimal"
              class="h-8 rounded border bg-background px-2 text-right"
              placeholder="208.500,00"
              data-campo="valor_total"
              @blur="formatarValor"
            />
          </label>
          <p v-if="previa" class="-mt-2 text-[11px] text-muted-foreground" data-previa>{{ previa }}</p>
          <div class="grid grid-cols-2 gap-3">
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Parcelas *</span>
              <input v-model.number="form.parcelas" type="number" min="1" max="60" class="h-8 rounded border bg-background px-2 text-right" data-campo="parcelas" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Período *</span>
              <select v-model="form.periodo" class="h-8 rounded border bg-background px-2" data-campo="periodo">
                <option value="mensal">Mensal</option>
                <option value="semanal">Semanal</option>
              </select>
            </label>
          </div>
          <label class="flex flex-col gap-1">
            <span class="text-[10px] text-muted-foreground">Primeiro vencimento *</span>
            <input v-model="form.primeiro_vencimento" type="date" class="h-8 rounded border bg-background px-2" data-campo="primeiro_vencimento" />
          </label>
        </div>
        <div class="flex justify-end gap-2 border-t px-4 py-3">
          <button type="button" class="rounded-md border px-3 py-1 text-sm" :disabled="form.saving" @click="emit('fechar')">Cancelar</button>
          <button
            type="button"
            class="rounded-md bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-50"
            :disabled="form.saving"
            data-acao="lancar"
            @click="lancar"
          >
            {{ form.saving ? 'Lançando…' : 'Lançar pagamento' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
