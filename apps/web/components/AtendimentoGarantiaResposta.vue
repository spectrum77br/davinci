<script setup lang="ts">
// A caixa de resposta por e-mail no pé da coluna do meio da aba Garantia (Prévia 162, 15/12/2026).
// O encaixe é da M-903; o conteúdo, da M-907. Só aparece com `canResponder` e a conversa do caso.
import type { Flags } from '~/components/AtendimentoPlataforma.vue'

defineProps<{
  // A conversa do caso (`conversa_id` do item, M-898): é por ela que a resposta sai.
  conversaId: string
  // O nº de e-mails do caso: mudou, a prévia (De/Para) é relida.
  versao: number
  flags: Flags | null
  canResponder: boolean
  // Mudou (Vincular venda): relê o painel, para a NF da venda aparecer.
  garantiaId: number | null
}>()
defineEmits<{ (e: 'enviado'): void }>()
</script>

<template>
  <div class="shrink-0" data-garantia-resposta />
</template>
