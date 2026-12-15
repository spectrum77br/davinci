<script setup lang="ts">
// A coluna do MEIO da aba Garantia (Prévia 162, 15/12/2026): o caso escolhido na lista. A casca é da
// M-903 (o voltar do celular, o nome e o "Resumo"); o cabeçalho e os e-mails são da M-904 e a caixa
// de resposta, no pé, da M-907. Quem finaliza, abre o anexo e guarda o erro é o pai
// (AtendimentoAbaGarantia): aqui só os avisos dele.
import { ArrowLeft } from 'lucide-vue-next'
import { nomeCurto, type Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import type { Flags } from '~/components/AtendimentoPlataforma.vue'
import type { LeituraDaGarantia } from '~/composables/useGarantiaCaso'

defineProps<{
  caso: Formulario
  // A leitura por caso (ficha, e-mails e laudo), a mesma do resumo.
  leitura: LeituraDaGarantia
  podeMexer: boolean
  // "aaaa-mm-dd" em São Paulo, para o `prazo()`.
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
</script>

<template>
  <div class="flex min-h-0 min-w-0 flex-1 flex-col" data-garantia-caso>
    <div class="shrink-0 border-b px-3 py-2">
      <div class="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <button type="button" class="-ml-1 rounded p-1 hover:bg-muted lg:hidden" title="voltar para a lista" aria-label="voltar para a lista" data-acao="voltar" @click="emit('voltar')">
          <ArrowLeft class="size-4" />
        </button>
        <h2 class="min-w-0 flex-1 truncate text-[15px] font-semibold leading-6">{{ nomeCurto(caso.nome) }}</h2>
        <Button v-if="!resumoAberto" size="sm" variant="outline" class="h-7 px-2 text-xs" title="mostrar o resumo" data-acao="abrir-resumo" @click="emit('abrir-resumo')">Resumo</Button>
      </div>
      <p v-if="erro" class="mt-1.5 text-xs text-red-600 dark:text-red-400" role="alert" data-erro-caso>{{ erro }}</p>
    </div>
    <!-- M-904: os e-mails -->
    <div class="min-h-0 flex-1 overflow-y-auto" data-garantia-emails />
    <AtendimentoGarantiaResposta
      v-if="canResponder && caso.conversa_id"
      :conversa-id="caso.conversa_id"
      :versao="leitura.emails.dados?.length ?? 0"
      :flags="flags"
      :can-responder="canResponder"
      :garantia-id="caso.garantia_id"
      @enviado="leitura.reler('emails')"
    />
  </div>
</template>
