<script setup lang="ts">
// A janela Trocar senha, da própria pessoa (M-951, 15/12/2026). A regra (4 números, as fáceis, a
// trava das tentativas) é do servidor, e a frase dele aparece embaixo do campo certo.
//
// A senha ATUAL aceita qualquer letra: a de antes tem 8 ou mais e continua valendo até a pessoa
// trocar. Só as duas novas são presas em 4 números (menos a do administrador, se for a longa).
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { campoDaSenha, campoDeSenhaNova, faltaNaSenha, fraseMuitasTentativas } from '~/lib/senha'

const emit = defineEmits<{ (e: 'fechar'): void }>()

const { api } = useApi()
const toast = useToasts()
const auth = useAuthStore()
const longa = computed(() => !!auth.user?.senha_longa)

type Campo = 'atual' | 'nova' | 'repetir'
const form = reactive<Record<Campo, string>>({ atual: '', nova: '', repetir: '' })
const erros = reactive<Record<Campo | 'geral', string>>({ atual: '', nova: '', repetir: '', geral: '' })
const salvando = ref(false)
const primeiro = ref<HTMLInputElement | null>(null)

const cheios = computed(() => !!(form.atual && form.nova && form.repetir))

function digitou(campo: Campo, evento: Event) {
  form[campo] = campo === 'atual' ? (evento.target as HTMLInputElement).value : campoDaSenha(evento, longa.value)
  erros[campo] = ''
  erros.geral = ''
  // As duas novas inteiras e diferentes: avisa já, sem esperar o Salvar.
  if (campo !== 'atual') erros.repetir = !faltaNaSenha(form.nova, longa.value) && form.repetir.length >= form.nova.length ? naoBate() : ''
}
function naoBate() {
  return form.nova === form.repetir ? '' : 'As duas senhas não batem'
}

const CAMPO_DO_ERRO: Record<string, Campo> = {
  senha_atual_errada: 'atual', sem_senha: 'atual', rate_limited: 'atual', senha_4_digitos: 'nova', senha_curta: 'nova', senha_obvia: 'nova', senha_igual: 'nova',
}

async function salvar() {
  if (salvando.value || !cheios.value) return
  erros.atual = ''
  erros.geral = ''
  erros.nova = faltaNaSenha(form.nova, longa.value)
  erros.repetir = naoBate()
  if (erros.nova || erros.repetir) return
  salvando.value = true
  try {
    await api('/api/auth/senha', { method: 'POST', body: { senha_atual: form.atual, senha_nova: form.nova } })
    toast.success('Senha trocada.')
    emit('fechar')
  } catch (e: any) {
    const d = e?.data?.detail
    const campo = CAMPO_DO_ERRO[d?.code]
    if (campo) erros[campo] = d.code === 'rate_limited' ? fraseMuitasTentativas(d.retry_after) : d.mensagem
    else erros.geral = 'Não consegui trocar a senha. Tente de novo.'
  } finally {
    salvando.value = false
  }
}

function fechar() {
  if (!salvando.value) emit('fechar')
}
function aoTeclar(evento: KeyboardEvent) {
  if (evento.key === 'Escape') fechar()
}
onMounted(() => {
  document.addEventListener('keydown', aoTeclar)
  primeiro.value?.focus()
})
onBeforeUnmount(() => document.removeEventListener('keydown', aoTeclar))

const CAMPO = 'mt-1 h-10 w-full rounded border border-input bg-background px-2 text-sm sm:h-9'
</script>

<template>
  <div class="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="trocar-senha-titulo" data-trocar-senha @click.self="fechar">
    <form class="flex max-h-[92vh] w-full max-w-sm flex-col rounded-lg border bg-background text-foreground shadow-lg" novalidate @submit.prevent="salvar">
      <div class="flex items-center justify-between gap-3 border-b px-5 py-4">
        <h2 id="trocar-senha-titulo" class="font-semibold">Trocar senha</h2>
        <button type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>
      <div class="space-y-3 overflow-y-auto px-5 py-4">
        <label class="block text-xs">Senha atual *
          <input ref="primeiro" :value="form.atual" type="password" maxlength="128" autocomplete="current-password" :class="CAMPO" :aria-invalid="!!erros.atual" data-campo="atual" @input="digitou('atual', $event)">
          <span v-if="erros.atual" role="alert" class="mt-1 block text-destructive" data-erro="atual">{{ erros.atual }}</span>
        </label>
        <label class="block text-xs">Nova senha *
          <input v-bind="campoDeSenhaNova(longa)" :value="form.nova" type="password" autocomplete="new-password" :class="CAMPO" :aria-invalid="!!erros.nova" data-campo="nova" @input="digitou('nova', $event)">
          <span v-if="erros.nova" role="alert" class="mt-1 block text-destructive" data-erro="nova">{{ erros.nova }}</span>
        </label>
        <label class="block text-xs">Repetir nova senha *
          <input v-bind="campoDeSenhaNova(longa)" :value="form.repetir" type="password" autocomplete="new-password" :class="CAMPO" :aria-invalid="!!erros.repetir" data-campo="repetir" @input="digitou('repetir', $event)">
          <span v-if="erros.repetir" role="alert" class="mt-1 block text-destructive" data-erro="repetir">{{ erros.repetir }}</span>
        </label>
      </div>
      <div class="flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <p v-if="erros.geral" role="alert" class="min-w-full text-xs text-destructive" data-erro="geral">{{ erros.geral }}</p>
        <button type="button" class="btn btn-sm h-9 py-0 sm:h-8" :disabled="salvando" data-acao="cancelar" @click="fechar">Cancelar</button>
        <button type="submit" class="btn btn-sm btn-primary h-9 py-0 sm:h-8" :disabled="salvando || !cheios" data-acao="salvar">
          <Loader2 v-if="salvando" class="mr-1 size-3.5 animate-spin" /><Save v-else class="mr-1 size-3.5" /> Salvar
        </button>
      </div>
    </form>
  </div>
</template>
