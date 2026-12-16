<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const route = useRoute()
const auth = useAuthStore()
// Os iframes guardam dados carregados. Uma troca de usuário ou nível de acesso descarta os quadros.
const erpSessionKey = computed(() => [
  auth.user?.id, auth.user?.status, auth.user?.role, auth.user?.erp, auth.user?.erp_produtos, auth.user?.erp_movimentacao,
  auth.user?.erp_pedidos, auth.user?.erp_pedidos_estoque, JSON.stringify(auth.user?.permissions), JSON.stringify(auth.user?.colunas),
  JSON.stringify(auth.user?.stock_tags), JSON.stringify(auth.user?.sales_teams),
].join('|'))
// A página em "tela cheia" (useTelaCheia): sem menu, sem barra do topo, sem respiro.
const telaCheia = useTelaCheia()
// Tema do menu (M-236, 02/12/2026): no Noite, `dark` só na raiz do menu lateral e da barra de
// cima, já no HTML do servidor (cookie do tema, sem piscar). O <html>, o conteúdo, o fundo em
// volta e as janelas continuam claros.
const { noite } = useTema()
// 16/12/2026: quem ainda tem a senha de antes dos 4 números escolhe a nova ao abrir o site. O
// "Agora não" (só do administrador) vale até ele abrir de novo.
const senhaAdiada = ref(false)
const pedirSenha = computed(() => auth.user?.status === 'active' && auth.user.pedir_senha_nova === true && !senhaAdiada.value)
const collapsed = ref(false)
const mobileMenuOpen = ref(false)
const isMobile = ref(false)
let mobileViewport: MediaQueryList | undefined
let restoreScroll: (() => void) | undefined

function toggle() {
  collapsed.value = !collapsed.value
  if (import.meta.client) {
    try {
      localStorage.setItem('sidebar:collapsed', collapsed.value ? '1' : '0')
    } catch {
      // Keep the preference for this visit when storage is unavailable.
    }
  }
}
function closeMobileMenu() {
  mobileMenuOpen.value = false
}
function syncViewport() {
  isMobile.value = mobileViewport?.matches ?? false
  if (!isMobile.value) closeMobileMenu()
}

onMounted(() => {
  // Use the same initial state as SSR; apply browser preferences after hydration.
  try {
    collapsed.value = localStorage.getItem('sidebar:collapsed') === '1'
  } catch {
    // Private browsing can disable storage; navigation still works.
  }
  mobileViewport = window.matchMedia('(max-width: 1023px)')
  syncViewport()
  mobileViewport.addEventListener('change', syncViewport)
})

watch(() => route.fullPath, closeMobileMenu)
watch(mobileMenuOpen, (open) => {
  restoreScroll?.()
  restoreScroll = undefined
  if (!open || !import.meta.client) return

  // Fixing the body also prevents the page behind the drawer from scrolling
  // on iOS. Restore the exact position and existing inline styles on close.
  const body = document.body
  const scrollY = window.scrollY
  const previous = {
    position: body.style.position,
    top: body.style.top,
    left: body.style.left,
    right: body.style.right,
    overflow: body.style.overflow,
  }
  Object.assign(body.style, {
    position: 'fixed', top: `-${scrollY}px`, left: '0', right: '0', overflow: 'hidden',
  })
  restoreScroll = () => {
    Object.assign(body.style, previous)
    window.scrollTo({ top: scrollY, behavior: 'instant' })
  }
})

onBeforeUnmount(() => {
  mobileViewport?.removeEventListener('change', syncViewport)
  restoreScroll?.()
})
</script>

<template>
  <div class="app-shell min-h-screen min-h-dvh flex bg-background text-foreground">
    <div
      v-if="mobileMenuOpen"
      class="fixed inset-0 z-40 bg-black/45 backdrop-blur-[2px] lg:hidden"
      aria-hidden="true"
      @click="closeMobileMenu"
    />
    <AppSidebar
      v-show="!telaCheia"
      :class="{ dark: noite }"
      :inert="pedirSenha || undefined"
      :collapsed="collapsed"
      :mobile="isMobile"
      :mobile-open="mobileMenuOpen"
      @toggle="toggle"
      @close="closeMobileMenu"
    />
    <div :inert="mobileMenuOpen || pedirSenha || undefined" class="flex-1 min-w-0 flex flex-col">
      <AppTopbar v-show="!telaCheia" :class="{ dark: noite }" :mobile-menu-open="mobileMenuOpen" @toggle-menu="mobileMenuOpen = !mobileMenuOpen" />
      <!-- Ajuda da tela (M-18): o painel que o "?" da barra do topo abre. -->
      <AppAjudaPainel v-if="!telaCheia" />
      <main class="app-main flex-1 min-w-0" :class="telaCheia ? 'app-main--tela-cheia' : 'px-3 py-4 sm:px-4 lg:px-6 lg:py-6'">
        <slot />
        <ClientOnly><ErpTelas :key="erpSessionKey" /></ClientOnly>
      </main>
    </div>
    <ClientOnly><AppTrocarSenha v-if="pedirSenha" obrigatoria @fechar="senhaAdiada = true" /></ClientOnly>
  </div>
</template>

<style scoped>
.app-main {
  padding-bottom: max(1rem, env(safe-area-inset-bottom));
}
@media (max-width: 1023px) {
  .app-main {
    --content-gutter: 0.75rem;
    padding-left: max(var(--content-gutter), env(safe-area-inset-left));
    padding-right: max(var(--content-gutter), env(safe-area-inset-right));
  }
}
@media (min-width: 640px) and (max-width: 1023px) {
  .app-main { --content-gutter: 1rem; }
}
@media (max-width: 1023px) and (max-height: 500px) and (orientation: landscape) {
  .app-main { padding-top: 0.5rem; }
}
@media (min-width: 1024px) {
  .app-main { padding-bottom: 1.5rem; }
}
.app-main.app-main--tela-cheia { padding: 0; }
</style>
