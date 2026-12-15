<script setup lang="ts">
// O RESUMO, à direita do caso aberto na aba Garantia (Prévia 162, 15/12/2026). A casca (a linha de
// cima com o X) é da M-903; as abas Pedido | Produto | Formulário | Laudo são da M-905. Fica montado
// com a gaveta fechada e ao trocar de caso: o que se digita é guardado aqui, por caso.
import { X } from 'lucide-vue-next'
import type { Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import type { LeituraDaGarantia } from '~/composables/useGarantiaCaso'

defineProps<{
  caso: Formulario
  // A leitura por caso (ficha, e-mails e laudo), a mesma do meio.
  leitura: LeituraDaGarantia
  podeMexer: boolean
  // "aaaa-mm-dd" em São Paulo, para o `prazo()`.
  hoje: string
}>()
const emit = defineEmits<{
  (e: 'fechar'): void
  // O caso com o Custo novo: o pai troca na lista.
  (e: 'custo-salvo', formulario: Formulario): void
  (e: 'abrir-anexo', url: string, nome: string | null): void
}>()
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <div class="flex shrink-0 items-stretch border-b px-1 py-2">
      <button type="button" class="my-auto ml-auto rounded p-1 hover:bg-muted" title="esconder o resumo" aria-label="esconder o resumo" data-acao="fechar-resumo" @click="emit('fechar')">
        <X class="size-4" />
      </button>
    </div>
    <!-- M-905: as abas -->
    <div class="min-h-0 flex-1 overflow-y-auto" data-garantia-abas />
  </div>
</template>
