<script setup lang="ts">
// A janela Trocar senha, da própria pessoa (M-951, 15/12/2026). A regra (4 números, as fáceis, a
// trava das tentativas) é do servidor, e a frase dele aparece embaixo do campo certo.
//
// A senha ATUAL aceita qualquer letra: a de antes tem 8 ou mais e continua valendo até a pessoa
// trocar. Só as duas novas são presas em 4 números (menos a do administrador, se for a longa).
//
// `obrigatoria` (16/12/2026; Eduardo: "vai aparecer uma telinha para todos os nossos usuarios para
// trocar a senha quando atualizarmos"): a mesma janela, aberta pelo layout para quem ainda tem a
// senha de antes. Não fecha no X, no Esc nem clicando fora: troca ou sai; o administrador tem
// "Agora não". Pede só a senha nova, uma vez (Eduardo, 16/12: "tire o negocio de colocar a senha
// antiga, so coloca a senha nova"). Sem a repetição, os números aparecem enquanto a pessoa digita e
// somem no Salvar, quando o campo volta a ser de senha e o navegador oferece guardar.
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { campoDaSenha, campoDeSenhaNova, faltaNaSenha, fraseMuitasTentativas } from '~/lib/senha'

const props = defineProps<{ obrigatoria?: boolean }>()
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

const cheios = computed(() => !!(form.nova && (props.obrigatoria || (form.atual && form.repetir))))

function digitou(campo: Campo, evento: Event) {
  form[campo] = campo === 'atual' ? (evento.target as HTMLInputElement).value : campoDaSenha(evento, longa.value)
  erros[campo] = ''
  erros.geral = ''
  // As duas novas inteiras e diferentes: avisa já, sem esperar o Salvar.
  if (campo !== 'atual' && !props.obrigatoria) erros.repetir = !faltaNaSenha(form.nova, longa.value) && form.repetir.length >= form.nova.length ? naoBate() : ''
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
  erros.repetir = props.obrigatoria ? '' : naoBate()
  if (erros.nova || erros.repetir) return
  salvando.value = true
  try {
    await api('/api/auth/senha', { method: 'POST', body: props.obrigatoria ? { senha_nova: form.nova } : { senha_atual: form.atual, senha_nova: form.nova } })
    if (auth.user) auth.user.pedir_senha_nova = false
    toast.success('Senha trocada.')
    emit('fechar')
  } catch (e: any) {
    const d = e?.data?.detail
    const campo = props.obrigatoria && d?.code === 'rate_limited' ? 'nova' : CAMPO_DO_ERRO[d?.code]
    if (props.obrigatoria && d?.code === 'falta_senha_atual') erros.geral = 'Sua senha já foi trocada. Atualize a página.'
    else if (props.obrigatoria && d?.code === 'sem_senha') erros.geral = d.mensagem
    else if (campo) erros[campo] = d.code === 'rate_limited' ? fraseMuitasTentativas(d.retry_after) : d.mensagem
    else erros.geral = 'Não consegui trocar a senha. Tente de novo.'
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
  erros.geral = ''
  try {
    await auth.logout()
  } catch {
    erros.geral = 'Não consegui sair. Tente de novo.'
    return
  }
  await navigateTo('/login')
}
function aoTeclar(evento: KeyboardEvent) {
  if (evento.key === 'Escape') fecharSemTrocar()
}
onMounted(() => {
  document.addEventListener('keydown', aoTeclar)
  primeiro.value?.focus()
})
onBeforeUnmount(() => document.removeEventListener('keydown', aoTeclar))

const CAMPO = 'mt-1 h-10 w-full rounded border border-input bg-background px-2 text-sm sm:h-9'
</script>

<template>
  <div class="fixed inset-0 z-[70] flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="trocar-senha-titulo" data-trocar-senha :data-obrigatoria="obrigatoria || undefined" @click.self="fecharSemTrocar">
    <form class="flex max-h-[92vh] w-full max-w-sm flex-col rounded-lg border bg-background text-foreground shadow-lg" novalidate @submit.prevent="salvar">
      <div class="flex items-center justify-between gap-3 border-b px-5 py-4">
        <h2 id="trocar-senha-titulo" class="font-semibold">{{ obrigatoria ? 'Escolha sua senha nova' : 'Trocar senha' }}</h2>
        <button v-if="!obrigatoria" type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>
      <div class="space-y-3 overflow-y-auto px-5 py-4">
        <p v-if="obrigatoria" class="text-sm" data-aviso>
          Agora a senha do DaVinci tem 4 números. Seu usuário continua o mesmo: <strong class="break-words">{{ auth.user?.name }}</strong>.
        </p>
        <!-- O navegador usa o nome para achar a senha guardada. -->
        <input v-if="obrigatoria" type="text" name="username" autocomplete="username" class="sr-only" tabindex="-1" aria-hidden="true" readonly :value="auth.user?.name ?? ''">
        <label v-if="!obrigatoria" class="block text-xs">Senha atual *
          <input ref="primeiro" :value="form.atual" type="password" maxlength="128" autocomplete="current-password" :class="CAMPO" :aria-invalid="!!erros.atual" data-campo="atual" @input="digitou('atual', $event)">
          <span v-if="erros.atual" role="alert" class="mt-1 block text-destructive" data-erro="atual">{{ erros.atual }}</span>
        </label>
        <label class="block text-xs">{{ obrigatoria && !longa ? 'Nova senha (4 números) *' : 'Nova senha *' }}
          <input :ref="(el) => { if (obrigatoria) primeiro = el as HTMLInputElement | null }" v-bind="campoDeSenhaNova(longa)" :value="form.nova" :type="obrigatoria && !salvando ? 'text' : 'password'" autocomplete="new-password" :class="CAMPO" :aria-invalid="!!erros.nova" data-campo="nova" @input="digitou('nova', $event)">
          <span v-if="erros.nova" role="alert" class="mt-1 block text-destructive" data-erro="nova">{{ erros.nova }}</span>
        </label>
        <label v-if="!obrigatoria" class="block text-xs">Repetir nova senha *
          <input v-bind="campoDeSenhaNova(longa)" :value="form.repetir" type="password" autocomplete="new-password" :class="CAMPO" :aria-invalid="!!erros.repetir" data-campo="repetir" @input="digitou('repetir', $event)">
          <span v-if="erros.repetir" role="alert" class="mt-1 block text-destructive" data-erro="repetir">{{ erros.repetir }}</span>
        </label>
      </div>
      <div class="flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <p v-if="erros.geral" role="alert" class="min-w-full text-xs text-destructive" data-erro="geral">{{ erros.geral }}</p>
        <template v-if="obrigatoria">
          <button type="button" class="btn btn-sm mr-auto h-9 py-0 sm:h-8" :disabled="salvando" data-acao="sair" @click="sair">Sair</button>
          <button v-if="auth.isAdmin" type="button" class="btn btn-sm h-9 py-0 sm:h-8" :disabled="salvando" data-acao="agora-nao" @click="fechar">Agora não</button>
        </template>
        <button v-else type="button" class="btn btn-sm h-9 py-0 sm:h-8" :disabled="salvando" data-acao="cancelar" @click="fechar">Cancelar</button>
        <button type="submit" class="btn btn-sm btn-primary h-9 py-0 sm:h-8" :disabled="salvando || !cheios" data-acao="salvar">
          <Loader2 v-if="salvando" class="mr-1 size-3.5 animate-spin" /><Save v-else class="mr-1 size-3.5" /> Salvar
        </button>
      </div>
    </form>
  </div>
</template>
