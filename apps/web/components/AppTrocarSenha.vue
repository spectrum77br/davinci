<script setup lang="ts">
// A janela Trocar senha, da própria pessoa (M-951, 15/12/2026). Pede só a senha nova: a atual e a
// repetição saíram (Eduardo, 16/12/2026: "tire o negocio de colocar a senha antiga, so coloca a
// senha nova"). Sem a repetição, os números aparecem enquanto a pessoa digita e somem no Salvar,
// quando o campo volta a ser de senha e o navegador oferece guardar. A regra (M-978: letras e
// números, pelo menos 2 de cada; as fracas; o próprio nome) é do servidor, e a frase dele aparece
// embaixo do campo; antes do Salvar, a tela só confere o que o lib/senha espelha.
//
// `obrigatoria` (16/12/2026; Eduardo: "vai aparecer uma telinha para todos os nossos usuarios para
// trocar a senha quando atualizarmos"): a mesma janela, aberta pelo layout para quem ainda tem a
// senha de antes. Não fecha no X, no Esc nem clicando fora: troca ou sai. O "Agora não" do
// administrador saiu na M-978 (16/12/2026: todos trocam, administrador também). Trocou numa aba, a
// telinha some das outras: elas perguntam ao servidor na hora do aviso (localStorage) e quando a
// pessoa volta para elas (trocou em outro aparelho).
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { CAMPO_DA_SENHA_NOVA, DICA_DA_SENHA, campoDaSenha, faltaNaSenha } from '~/lib/senha'

const props = defineProps<{ obrigatoria?: boolean }>()
const emit = defineEmits<{ (e: 'fechar'): void }>()

const { api } = useApi()
const toast = useToasts()
const auth = useAuthStore()

const nova = ref('')
const erro = ref('')
const erroGeral = ref('')
const salvando = ref(false)
const campo = ref<HTMLInputElement | null>(null)

function digitou(evento: Event) {
  nova.value = campoDaSenha(evento)
  erro.value = ''
  erroGeral.value = ''
}

async function salvar() {
  if (salvando.value || !nova.value) return
  erroGeral.value = ''
  erro.value = faltaNaSenha(nova.value)
  if (erro.value) return
  salvando.value = true
  try {
    await api('/api/auth/senha', { method: 'POST', body: { senha_nova: nova.value } })
    if (auth.user) auth.user.pedir_senha_nova = false
    try { window.localStorage.setItem(AVISO, String(Date.now())) } catch { /* sem localStorage: as outras conferem ao voltar */ }
    toast.success('Senha trocada.')
    emit('fechar')
  } catch (e: any) {
    const frase = e?.data?.detail?.mensagem
    if (typeof frase === 'string' && frase) erro.value = frase
    else erroGeral.value = 'Não consegui trocar a senha. Tente de novo.'
  } finally {
    salvando.value = false
  }
}

function fechar() {
  if (!salvando.value) emit('fechar')
}
function fecharSemTrocar() {
  if (!props.obrigatoria) fechar()
}
async function sair() {
  erroGeral.value = ''
  try {
    await auth.logout()
  } catch {
    erroGeral.value = 'Não consegui sair. Tente de novo.'
    return
  }
  await navigateTo('/login')
}
function aoTeclar(evento: KeyboardEvent) {
  if (evento.key === 'Escape') fecharSemTrocar()
}
onMounted(() => {
  document.addEventListener('keydown', aoTeclar)
  campo.value?.focus()
})
onBeforeUnmount(() => document.removeEventListener('keydown', aoTeclar))

const AVISO = 'davinci:senha-trocada'
async function conferir() {
  if (salvando.value) return
  try {
    const eu = await api<{ id: string; pedir_senha_nova?: boolean } | null>('/api/auth/me')
    if (auth.user && eu?.id === auth.user.id && eu.pedir_senha_nova === false) auth.user.pedir_senha_nova = false
  } catch { /* sem resposta: a telinha fica, e confere de novo na próxima volta */ }
}
function aoVoltar() {
  if (document.visibilityState === 'visible') conferir()
}
function aoAvisar(evento: StorageEvent) {
  if (evento.key === AVISO) conferir()
}
onMounted(() => {
  if (!props.obrigatoria) return
  window.addEventListener('storage', aoAvisar)
  window.addEventListener('focus', aoVoltar)
  document.addEventListener('visibilitychange', aoVoltar)
})
onBeforeUnmount(() => {
  window.removeEventListener('storage', aoAvisar)
  window.removeEventListener('focus', aoVoltar)
  document.removeEventListener('visibilitychange', aoVoltar)
})

const CAMPO = 'mt-1 h-10 w-full rounded border border-input bg-background px-2 text-sm sm:h-9'
</script>

<template>
  <div class="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="trocar-senha-titulo" data-trocar-senha :data-obrigatoria="obrigatoria || undefined" @click.self="fecharSemTrocar">
    <form class="flex max-h-[92vh] w-full max-w-sm flex-col rounded-lg border bg-background text-foreground shadow-lg" novalidate @submit.prevent="salvar">
      <div class="flex items-center justify-between gap-3 border-b px-5 py-4">
        <h2 id="trocar-senha-titulo" class="font-semibold">{{ obrigatoria ? 'Escolha sua senha nova' : 'Trocar senha' }}</h2>
        <button v-if="!obrigatoria" type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>
      <!-- O navegador usa o nome para achar a senha guardada. -->
      <input type="text" name="username" autocomplete="username" class="sr-only" tabindex="-1" aria-hidden="true" readonly :value="auth.user?.name ?? ''">
      <div class="space-y-3 overflow-y-auto px-5 py-4">
        <p v-if="obrigatoria" class="text-sm" data-aviso>
          Agora a senha do DaVinci tem letras e números. Seu usuário continua o mesmo: <strong class="break-words">{{ auth.user?.name }}</strong>.
        </p>
        <label class="block text-xs">Nova senha (letras e números) *
          <input ref="campo" v-bind="CAMPO_DA_SENHA_NOVA" :value="nova" :type="salvando ? 'password' : 'text'" autocomplete="new-password" :class="CAMPO" :aria-invalid="!!erro" data-campo="nova" @input="digitou">
          <span v-if="erro" role="alert" class="mt-1 block text-destructive" data-erro="nova">{{ erro }}</span>
          <span v-else class="mt-1 block text-muted-foreground" data-dica="nova">{{ DICA_DA_SENHA }}</span>
        </label>
      </div>
      <div class="flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <p v-if="erroGeral" role="alert" class="min-w-full text-xs text-destructive" data-erro="geral">{{ erroGeral }}</p>
        <template v-if="obrigatoria">
          <button type="button" class="btn btn-sm mr-auto h-9 py-0 sm:h-8" :disabled="salvando" data-acao="sair" @click="sair">Sair</button>
        </template>
        <button v-else type="button" class="btn btn-sm h-9 py-0 sm:h-8" :disabled="salvando" data-acao="cancelar" @click="fechar">Cancelar</button>
        <button type="submit" class="btn btn-sm btn-primary h-9 py-0 sm:h-8" :disabled="salvando || !nova" data-acao="salvar">
          <Loader2 v-if="salvando" class="mr-1 size-3.5 animate-spin" /><Save v-else class="mr-1 size-3.5" /> Salvar
        </button>
      </div>
    </form>
  </div>
</template>
