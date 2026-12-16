<script setup lang="ts">
// A conta de quem está logado, no canto direito da barra de cima (M-951, 15/12/2026): a inicial, o
// nome e o papel são UM botão, que abre o menu Sair | Trocar senha. Só o nome, nunca o e-mail.
// Abaixo de 1024 px fica só a inicial. O menu sai para o <body>, como o do Tema: fica claro também
// no Noite (o `dark` é só da barra). Clicar fora (também no quadro do ERP) e Esc fecham.
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, KeyRound, LogOut } from 'lucide-vue-next'

const auth = useAuthStore()
const toast = useToasts()
const nome = computed(() => (auth.user?.name || '').trim() || '—')
const inicial = computed(() => [...nome.value][0]!.toUpperCase())

const aberto = ref(false)
const trocando = ref(false)
const botao = ref<HTMLElement | null>(null)
const menu = ref<HTMLElement | null>(null)
const posicao = ref({ top: 0, right: 0 })

// 6px abaixo do botão, alinhado pela direita dele.
function posicionar() {
  const r = botao.value?.getBoundingClientRect()
  if (r) posicao.value = { top: Math.round(r.bottom + 6), right: Math.round(Math.max(8, document.documentElement.clientWidth - r.right)) }
}
async function abrir() {
  posicionar()
  aberto.value = true
  await nextTick()
  itens()[0]?.focus()
}
function fechar() {
  aberto.value = false
}
function alternar() {
  if (aberto.value) fechar()
  else void abrir()
}
function itens(): HTMLElement[] {
  return [...(menu.value?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])]
}

async function sair() {
  fechar()
  try {
    await auth.logout()
  } catch {
    // Num computador dividido, sem o aviso a pessoa acha que saiu.
    toast.error('Não consegui sair. Tente de novo.')
    return
  }
  await navigateTo('/login')
}
function trocarSenha() {
  fechar()
  trocando.value = true
}
function fecharJanela() {
  trocando.value = false
  botao.value?.focus()
}

function aoApertarFora(evento: Event) {
  const alvo = evento.target as Node | null
  if (alvo && (menu.value?.contains(alvo) || botao.value?.contains(alvo))) return
  fechar()
}
function aoTeclar(evento: KeyboardEvent) {
  if (evento.key === 'Escape') {
    fechar()
    botao.value?.focus()
  } else if (evento.key === 'ArrowDown' || evento.key === 'ArrowUp') {
    evento.preventDefault()
    const lista = itens()
    const onde = lista.indexOf(document.activeElement as HTMLElement)
    lista[(onde + (evento.key === 'ArrowDown' ? 1 : lista.length - 1)) % lista.length]?.focus()
  } else if (evento.key === 'Tab') {
    fechar()
  }
}
// Clique dentro do quadro do ERP não chega a esta página: o que chega é a janela perdendo o foco.
function aoPerderFoco() {
  window.setTimeout(() => {
    if (document.activeElement?.tagName === 'IFRAME') fechar()
  }, 0)
}
function escutar(sim: boolean) {
  const f = sim ? 'addEventListener' : 'removeEventListener'
  document[f]('pointerdown', aoApertarFora, true)
  document[f]('keydown', aoTeclar as EventListener)
  window[f]('blur', aoPerderFoco)
  window[f]('resize', posicionar)
}
watch(aberto, escutar)
onBeforeUnmount(() => {
  if (aberto.value) escutar(false)
})
</script>

<template>
  <button
    v-if="auth.user"
    ref="botao"
    type="button"
    class="flex h-11 min-w-11 items-center justify-center gap-2 rounded-lg px-1.5 text-left hover:bg-muted lg:px-2"
    :class="aberto && 'bg-muted'"
    :aria-label="`Sua conta: ${nome}`"
    :title="nome"
    aria-haspopup="menu"
    aria-controls="davinci-conta"
    :aria-expanded="aberto"
    data-conta-botao
    @click="alternar"
  >
    <!-- Inicial na cor do tema (M-236): fundo --primary, letra --tema-texto (clara no Noite). O
         fundo fica nos 10% de antes, não nos 12% do pedido: em Azul e Dia nada muda (M-235). -->
    <span class="size-8 shrink-0 rounded-full bg-primary/10 text-primary grid place-items-center text-[12px] font-semibold" data-conta-inicial>{{ inicial }}</span>
    <span class="hidden lg:block leading-tight">
      <span class="block text-[13px] font-medium" data-conta-nome>{{ nome }}</span>
      <span class="block text-[11px] text-muted-foreground">{{ auth.user.role }}</span>
    </span>
    <ChevronDown class="hidden size-4 shrink-0 text-muted-foreground sm:block" aria-hidden="true" />
  </button>
  <Teleport to="body">
    <div
      v-if="aberto"
      id="davinci-conta"
      ref="menu"
      class="fixed z-[60] w-44 rounded-lg border bg-background p-1 text-sm text-foreground shadow-lg"
      role="menu"
      aria-label="Sua conta"
      :style="{ top: `${posicao.top}px`, right: `${posicao.right}px` }"
    >
      <button type="button" role="menuitem" class="flex h-10 w-full items-center gap-2 rounded px-2 text-left hover:bg-muted focus-visible:bg-muted focus-visible:outline-none lg:h-8" data-conta-sair @click="sair">
        <LogOut class="size-4 text-muted-foreground" /> Sair
      </button>
      <button type="button" role="menuitem" class="flex h-10 w-full items-center gap-2 rounded px-2 text-left hover:bg-muted focus-visible:bg-muted focus-visible:outline-none lg:h-8" data-conta-trocar-senha @click="trocarSenha">
        <KeyRound class="size-4 text-muted-foreground" /> Trocar senha
      </button>
    </div>
    <AppTrocarSenha v-if="trocando" @fechar="fecharJanela" />
  </Teleport>
</template>
