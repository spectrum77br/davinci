<script setup lang="ts">
// A baixa da conta a pagar (15/12/2026, Eduardo: "depois que for feito o pix como damos baixa?"), aberta pelo botão
// Pago da linha em Financeiro › Contas › Pagar. Mostra para quem, quanto, o PIX (ou banco, agência e conta) com o
// copiar e o motivo que a equipe escreveu no reembolso; embaixo, o dia do pagamento. A conta que já foi paga abre a
// mesma janela, com quem deu a baixa e o Desfazer. Quem grava é a tabela (components/ContasTabela.vue).
import { ref, watch } from 'vue'
import { AlertCircle, Loader2, X } from 'lucide-vue-next'
import { dataBr, rotuloDoPagamento, textoDoPagamento, valorBr, type Conta } from '~/lib/financeiroContas'

const props = defineProps<{ conta: Conta; hoje: string; gravando: boolean; erro: string | null }>()
const emit = defineEmits<{ fechar: []; pagar: [dia: string]; desfazer: [] }>()

const dia = ref(props.hoje)
watch(() => props.conta.id, () => { dia.value = props.hoje })
const fechar = () => { if (!props.gravando) emit('fechar') }
function confirmar() {
  if (props.gravando) return
  if (props.conta.pago_em) emit('desfazer')
  else if (dia.value) emit('pagar', dia.value)
}
</script>

<template>
  <div
    class="fixed inset-0 z-50 !mt-0 flex items-center justify-center bg-black/40 p-4"
    data-janela="pago"
    @click.self="fechar"
    @keydown.esc="fechar"
  >
    <form
      class="w-full max-w-md max-h-[calc(100vh-32px)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3"
      role="dialog"
      aria-modal="true"
      @submit.prevent="confirmar"
    >
      <div class="flex items-center justify-between">
        <h3 class="font-semibold text-sm">{{ conta.pago_em ? 'Conta paga' : 'Marcar como paga' }}</h3>
        <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
      </div>
      <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-erro-pago>
        <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erro }}
      </div>

      <dl class="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm">
        <dt class="text-muted-foreground">Fornecedor</dt>
        <dd class="break-words" data-dado="agente">{{ conta.agente || '—' }}</dd>
        <dt class="text-muted-foreground">Valor</dt>
        <dd class="font-semibold tabular-nums" data-dado="valor">{{ valorBr(conta.valor) ? `R$ ${valorBr(conta.valor)}` : '—' }}</dd>
        <dt class="text-muted-foreground">{{ conta.pagamento ? rotuloDoPagamento(conta.pagamento) : 'PIX / conta' }}</dt>
        <dd data-dado="pagamento">
          <span v-if="textoDoPagamento(conta.pagamento)" class="flex items-start gap-1">
            <span class="min-w-0 font-medium [overflow-wrap:anywhere]">{{ textoDoPagamento(conta.pagamento) }}</span>
            <CopiarTexto :texto="textoDoPagamento(conta.pagamento)" :rotulo="conta.pagamento?.forma === 'pix' ? 'Copiar a chave PIX' : 'Copiar os dados da conta'" />
          </span>
          <span v-else class="text-muted-foreground">
            Não está no cadastro. Complete em
            <NuxtLink to="/cadastros/financeiro-fornecedor" class="text-primary hover:underline">Cadastros › Financeiro › Fornecedor</NuxtLink>.
          </span>
        </dd>
        <dt class="text-muted-foreground">Vencimento</dt>
        <dd>{{ dataBr(conta.vencimento) }}</dd>
        <template v-if="conta.observacao">
          <dt class="text-muted-foreground">Observação</dt>
          <dd class="whitespace-pre-line break-words">{{ conta.observacao }}</dd>
        </template>
        <template v-if="conta.motivo">
          <dt class="text-muted-foreground">Motivo</dt>
          <dd class="whitespace-pre-line break-words" data-dado="motivo">{{ conta.motivo }}</dd>
        </template>
        <template v-if="conta.pago_em">
          <dt class="text-muted-foreground">Paga em</dt>
          <dd data-dado="pago">{{ dataBr(conta.pago_em) }}{{ conta.pago_por ? ` · ${conta.pago_por}` : '' }}</dd>
        </template>
      </dl>

      <label v-if="!conta.pago_em" class="block text-xs text-muted-foreground">
        Pago em *
        <input v-model="dia" type="date" required min="2000-01-01" :max="hoje" class="mt-1 w-full h-8 text-sm border rounded px-2 bg-background text-foreground" data-campo="pago_em" />
      </label>
      <p class="text-xs text-muted-foreground" data-texto="explica">
        {{ conta.pago_em
          ? 'Desfazer devolve a conta para Em aberto. Nenhum dinheiro volta: é só a marca.'
          : 'A conta sai de Em aberto e vai para Pagas. O PIX é feito no banco: aqui fica só a marca.' }}
      </p>

      <div class="flex justify-end gap-2 pt-1">
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="gravando" @click="fechar">{{ conta.pago_em ? 'Fechar' : 'Cancelar' }}</button>
        <button type="submit" class="btn btn-sm h-7 py-0" :class="{ 'btn-primary': !conta.pago_em }" :disabled="gravando || (!conta.pago_em && !dia)" :data-acao="conta.pago_em ? 'desfazer-pago' : 'confirmar-pago'">
          <Loader2 v-if="gravando" class="h-3.5 w-3.5 mr-1 animate-spin" />
          {{ conta.pago_em ? 'Desfazer o Pago' : 'Marcar como paga' }}
        </button>
      </div>
    </form>
  </div>
</template>
