<script setup lang="ts">
// App Uranyx › Smart Cooking: o histórico das sincronizações com o fornecedor
// (GET maquina/sincronizacoes): quando começou e terminou, a situação, o
// resumo e o erro. Enquanto a aba acompanha uma sincronização, a lista é a
// que ela lê a cada 3 s.
import { AlertTriangle, CheckCircle2, Loader2 } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import {
  dataHora, linhasResumoSincronizacao, rotulo, seloSincronizacao, SITUACAO_SINCRONIZACAO_LABEL,
  type SincronizacaoMaquina,
} from '~/lib/appUranyx'

withDefaults(defineProps<{
  open: boolean
  lista: SincronizacaoMaquina[]
  carregando?: boolean
  erro?: string | null
  acompanhando?: boolean
}>(), {
  carregando: false,
  erro: null,
  acompanhando: false,
})
const emit = defineEmits<{ (e: 'update:open', v: boolean): void }>()
</script>

<template>
  <AppUranyxGaveta
    :open="open"
    titulo="Sincronizações com o fornecedor"
    :subtitulo="acompanhando ? 'Acompanhando a que está rodando: a lista se atualiza sozinha.' : 'As últimas cópias das receitas do fornecedor.'"
    largura="md"
    @update:open="(v) => emit('update:open', v)"
  >
    <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{{ erro }}</div>
    <p v-if="carregando && !lista.length" class="py-6 text-center text-sm text-muted-foreground">Carregando…</p>
    <p v-else-if="!lista.length && !erro" class="py-6 text-center text-sm text-muted-foreground">Nenhuma sincronização ainda.</p>

    <ul v-else class="space-y-2">
      <li v-for="s in lista" :key="String(s.id)" class="space-y-1 rounded-md border p-2 text-sm">
        <div class="flex flex-wrap items-center gap-2">
          <span v-if="seloSincronizacao(s) === 'andamento'" class="pill-info"><Loader2 class="size-3 animate-spin" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, s.situacao || 'na_fila') }}</span>
          <span v-else-if="seloSincronizacao(s) === 'ok'" class="pill-success"><CheckCircle2 class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, s.situacao || 'ok') }}</span>
          <span v-else-if="seloSincronizacao(s) === 'parcial'" class="pill-warning"><AlertTriangle class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, s.situacao || 'parcial') }}</span>
          <span v-else class="pill-danger"><AlertTriangle class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, s.situacao || 'falhou') }}</span>
          <span class="text-xs text-muted-foreground">nº {{ s.id }}</span>
          <span class="ml-auto text-xs text-muted-foreground">
            {{ dataHora(s.inicio) }}<template v-if="s.fim"> → {{ dataHora(s.fim) }}</template>
          </span>
        </div>
        <ul v-if="linhasResumoSincronizacao(s.resumo).length" class="space-y-0.5 text-xs">
          <li v-for="(l, i) in linhasResumoSincronizacao(s.resumo)" :key="i" :class="{ 'text-amber-700 dark:text-amber-400': l.startsWith('Aviso: ') }">{{ l }}</li>
        </ul>
        <p v-if="s.erro" class="text-xs text-red-700 dark:text-red-300">{{ s.erro }}</p>
      </li>
    </ul>

    <template #rodape>
      <Button variant="ghost" class="ml-auto" @click="emit('update:open', false)">Fechar</Button>
    </template>
  </AppUranyxGaveta>
</template>
