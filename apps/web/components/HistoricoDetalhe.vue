<script setup lang="ts">
// A gaveta de um registro do Histórico (M-967: saiu da tela de Integrações › Histórico para a tela nova
// usar a mesma): o Antes e o Depois de cada campo, "O que a tela enviou", a página, o endereço e o IP.
// `id` = o registro aberto (null = fechada); quem manda é a tela, que ouve o `fechar`.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { corVerbo, diaEHora, oQue, vezesTotal, type Detalhe } from '~/lib/historico'

const props = defineProps<{ id: number | null }>()
const emit = defineEmits<{ (e: 'fechar'): void }>()

const { api } = useApi()
const detalhe = ref<Detalhe | null>(null)
const erro = ref('')

// Fechar ou trocar de registro enquanto carrega descarta a resposta que chegar depois.
let seq = 0
async function abrir(id: number | null) {
  const meu = ++seq
  detalhe.value = null
  erro.value = ''
  if (id === null) return
  try {
    const d = await api<Detalhe>(`/api/historico/${id}`)
    if (meu === seq) detalhe.value = d
  } catch {
    if (meu === seq) erro.value = 'Não deu para abrir esse registro.'
  }
}
watch(() => props.id, abrir, { immediate: true })

const corpoTexto = computed(() => {
  const c = detalhe.value?.corpo
  if (c === null || c === undefined) return ''
  return JSON.stringify(c, (_k, v) => (v && typeof v === 'object' && v._oculto ? '(oculta)' : v), 2)
})

function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && props.id !== null) emit('fechar')
}
onMounted(() => window.addEventListener('keydown', aoTeclar))
onBeforeUnmount(() => window.removeEventListener('keydown', aoTeclar))
</script>

<template>
  <Teleport to="body">
    <div v-if="id !== null" class="fixed inset-0 z-50 flex justify-end bg-black/30" data-gaveta="historico" @click.self="emit('fechar')">
      <div class="h-full w-full max-w-2xl overflow-y-auto bg-background p-5 shadow-xl" role="dialog" aria-modal="true" aria-label="Detalhe do registro">
        <div class="mb-4 flex items-start gap-2">
          <div class="min-w-0">
            <h2 class="text-lg font-semibold">{{ detalhe ? oQue(detalhe) : erro ? 'Registro' : 'Abrindo…' }}</h2>
            <p v-if="erro" class="mt-1 text-sm text-destructive" role="alert">{{ erro }}</p>
            <p v-if="detalhe" class="text-sm text-muted-foreground">
              {{ detalhe.ator || '—' }}<span v-if="detalhe.via === 'claude'"> (via Claude)</span><span v-else-if="detalhe.via === 'gerente'"> (IA)</span>
              · {{ diaEHora(detalhe.criado_em) }} · {{ detalhe.tela || '—' }}
            </p>
            <p v-if="detalhe?.motivo" class="mt-1 text-sm" data-motivo>Motivo: {{ detalhe.motivo }}</p>
            <p v-if="detalhe && detalhe.status >= 400" class="mt-1 text-sm text-amber-700">
              {{ detalhe.alteracoes.length ? 'A ação terminou com erro, mas as mudanças abaixo chegaram a ser gravadas.' : 'A ação terminou com erro.' }}
            </p>
          </div>
          <button type="button" class="ml-auto rounded p-1 hover:bg-muted" title="Fechar" @click="emit('fechar')"><X class="size-5" /></button>
        </div>

        <template v-if="detalhe">
          <p v-if="detalhe.alteracoes.length === 0" class="mb-4 rounded-md border bg-muted/30 px-3 py-2 text-sm">
            Esta ação não mudou nenhum cadastro do DaVinci ({{ detalhe.acao || 'sem alteração registrada' }}<span v-if="detalhe.itens">: {{ detalhe.itens }}</span>).
          </p>
          <div v-for="a in detalhe.alteracoes" :key="a.id" class="mb-4 rounded-md border">
            <div class="flex flex-wrap items-center gap-2 border-b bg-muted/30 px-3 py-2 text-sm">
              <span :class="corVerbo(a.operacao)">{{ a.verbo }}</span>
              <span class="font-medium">{{ a.entidade }}</span>
              <span v-if="a.item" class="text-muted-foreground">{{ a.item }}</span>
              <span v-if="a.vezes > 1" class="text-xs text-muted-foreground">({{ a.vezes }}×)</span>
            </div>
            <p v-if="a.operacao === 'X'" class="px-3 py-2 text-sm text-muted-foreground">{{ a.item }}</p>
            <table v-else class="w-full text-sm">
              <thead>
                <tr class="text-xs text-muted-foreground">
                  <th class="px-3 py-1 text-left font-normal">Campo</th>
                  <th v-if="a.operacao !== 'I'" class="px-3 py-1 text-left font-normal">Antes</th>
                  <th v-if="a.operacao !== 'D'" class="px-3 py-1 text-left font-normal">Depois</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in a.campos" :key="c.campo" class="border-t">
                  <td class="px-3 py-1.5 text-muted-foreground whitespace-nowrap">{{ c.nome }}</td>
                  <td v-if="a.operacao !== 'I'" class="px-3 py-1.5 break-all">{{ c.antes }}</td>
                  <td v-if="a.operacao !== 'D'" class="px-3 py-1.5 break-all font-medium">{{ c.depois }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="detalhe.n_alteracoes > vezesTotal(detalhe)" class="mb-4 text-sm text-muted-foreground">
            E mais {{ detalhe.n_alteracoes - vezesTotal(detalhe) }} alterações nesta mesma ação.
          </p>

          <details v-if="corpoTexto" class="mb-3 rounded-md border px-3 py-2 text-sm">
            <summary class="cursor-pointer text-muted-foreground">O que a tela enviou (senhas já escondidas)</summary>
            <pre class="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-all text-xs">{{ corpoTexto }}</pre>
          </details>
          <p class="text-xs text-muted-foreground">
            Página: {{ detalhe.pagina || '—' }} · endereço: {{ detalhe.metodo }} {{ detalhe.caminho }}
            <span v-if="detalhe.ip"> · IP: {{ detalhe.ip }}</span>
          </p>
        </template>
      </div>
    </div>
  </Teleport>
</template>
