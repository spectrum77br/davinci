<script setup lang="ts">
// "Quem pode ver" do Histórico (M-968: saiu da tela de Integrações › Histórico para a barra de Cadastros ›
// Usuários › Histórico). A lista é dos administradores e só quem gerencia a muda (`pode_gerenciar` do
// GET /api/historico); quem não é administrador vê o Histórico pelo grupo. Cada caixinha grava na hora.
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { UserCheck, X } from 'lucide-vue-next'

type Pessoa = { id: string; nome: string; liberado: boolean; pode_gerenciar: boolean; situacao: string | null }

const emit = defineEmits<{ (e: 'fechar'): void }>()
const { api } = useApi()

const pessoas = ref<Pessoa[]>([])
const erro = ref('')
const salvando = ref<string | null>(null)

async function mudar(p: Pessoa, ev: Event) {
  const caixa = ev.target as HTMLInputElement
  const liberado = caixa.checked
  salvando.value = p.id
  erro.value = ''
  try {
    await api(`/api/historico/acesso/${p.id}`, { method: 'PUT', body: { liberado } })
    p.liberado = liberado
  } catch {
    erro.value = `Não deu para ${liberado ? 'liberar' : 'tirar'} ${p.nome}.`
    caixa.checked = p.liberado // a caixa volta a mostrar o que está valendo
  } finally {
    salvando.value = null
  }
}

function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('fechar')
}
onMounted(async () => {
  window.addEventListener('keydown', aoTeclar)
  try {
    pessoas.value = await api<Pessoa[]>('/api/historico/acesso')
  } catch {
    erro.value = 'Não deu para carregar a lista.'
  }
})
onBeforeUnmount(() => window.removeEventListener('keydown', aoTeclar))
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-janela="quem-pode-ver" @click.self="emit('fechar')">
      <div class="max-h-[calc(100vh-32px)] w-full max-w-md overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl" role="dialog" aria-modal="true" aria-label="Quem pode ver o Histórico">
        <div class="mb-3 flex items-center gap-2">
          <UserCheck class="size-4" />
          <h3 class="text-sm font-semibold">Quem pode ver o Histórico</h3>
          <button type="button" class="ml-auto rounded p-1 hover:bg-muted" title="Fechar" @click="emit('fechar')"><X class="h-4 w-4" /></button>
        </div>
        <p class="mb-3 text-xs text-muted-foreground">
          Vale para os administradores: quem não está marcado não vê o Histórico nem os Envios do Threema.
          Quem não é administrador vê o Histórico pelo grupo (Cadastros › Usuários › Grupos).
        </p>
        <div v-if="erro" class="mb-3 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive" role="alert">{{ erro }}</div>
        <ul class="divide-y rounded-md border">
          <li v-for="p in pessoas" :key="p.id" class="flex items-center gap-3 px-3 py-2 text-sm">
            <input
              :id="`acesso-${p.id}`"
              type="checkbox"
              class="size-4 accent-primary"
              :checked="p.liberado"
              :disabled="p.pode_gerenciar || salvando === p.id || (!p.liberado && !!p.situacao)"
              @change="mudar(p, $event)"
            />
            <label :for="`acesso-${p.id}`" class="flex-1 cursor-pointer">
              {{ p.nome }}
              <span v-if="p.situacao" class="ml-1 text-xs text-amber-700">({{ p.situacao }}: desmarque para tirar)</span>
            </label>
            <span v-if="p.pode_gerenciar" class="text-xs text-muted-foreground">você (quem libera)</span>
          </li>
        </ul>
        <p class="mt-3 text-xs text-muted-foreground">Liberar ou tirar alguém também fica registrado no Histórico.</p>
      </div>
    </div>
  </Teleport>
</template>
