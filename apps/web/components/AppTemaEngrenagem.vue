<script setup lang="ts">
// Engrenagem "Tema" da barra de cima (M-236, pedido do dono de 02/12/2026: "deixe as sugestoes
// como escolha ao lado do sino como o botao de engragem e deixe a opçao de alterar o tema").
// Fica no lugar do sol/lua, logo à esquerda do sino. Abre o menu com as 6 cores (A–Z) e o
// "Tema do menu" (Dia/Noite): sempre uma marcada em cada grupo; marcar outra troca na hora e
// grava na conta (useTema().trocar; se falhar, avisa e a marcação volta). Clicar fora (também
// no quadro do Produtos 2 e do Pedidos 2) e Esc fecham; escolher uma opção não fecha.
// O menu sai para o <body>: fica claro também no Noite (o `dark` é só da barra e do menu).
import { onBeforeUnmount, ref, watch } from 'vue'
import { Settings } from 'lucide-vue-next'
import { TEMA_CORES, TEMA_MENUS } from '~/composables/useTema'

const { cor, menu, trocar } = useTema()
const aberto = ref(false)
const botao = ref<HTMLElement | null>(null)
const painel = ref<HTMLElement | null>(null)
const posicao = ref({ top: 0, left: 0 })
// O menu tem 256px; 8px de folga da borda da janela.
const LARGURA = 256
const FOLGA = 8

// 6px abaixo do botão, alinhado pela esquerda dele, sem sair da tela.
function posicionar() {
  const r = botao.value?.getBoundingClientRect()
  if (!r) return
  const maximo = window.innerWidth - LARGURA - FOLGA
  posicao.value = { top: Math.round(r.bottom + 6), left: Math.round(Math.max(FOLGA, Math.min(r.left, maximo))) }
}
function abrir() {
  posicionar()
  aberto.value = true
}
function fechar() {
  aberto.value = false
}
function alternar() {
  if (aberto.value) fechar()
  else abrir()
}

function aoApertarFora(evento: Event) {
  const alvo = evento.target as Node | null
  if (alvo && (painel.value?.contains(alvo) || botao.value?.contains(alvo))) return
  fechar()
}
function aoTeclar(evento: KeyboardEvent) {
  if (evento.key !== 'Escape') return
  fechar()
  botao.value?.focus()
}
// Clique no quadro do ERP (Produtos 2, Pedidos 2): fica dentro do iframe e não chega a esta
// página; o que chega é a janela perdendo o foco para o quadro.
function aoPerderFoco() {
  window.setTimeout(() => {
    if (document.activeElement?.tagName === 'IFRAME') fechar()
  }, 0)
}
function escutar() {
  document.addEventListener('pointerdown', aoApertarFora, true)
  document.addEventListener('keydown', aoTeclar)
  window.addEventListener('blur', aoPerderFoco)
  window.addEventListener('resize', posicionar)
}
function pararDeEscutar() {
  document.removeEventListener('pointerdown', aoApertarFora, true)
  document.removeEventListener('keydown', aoTeclar)
  window.removeEventListener('blur', aoPerderFoco)
  window.removeEventListener('resize', posicionar)
}
watch(aberto, (sim) => {
  if (!import.meta.client) return
  if (sim) escutar()
  else pararDeEscutar()
})
onBeforeUnmount(() => {
  if (aberto.value) pararDeEscutar()
})

// Caixinha: sempre uma marcada. Clicar na marcada não desmarca; marcar outra troca.
function marcar(campo: 'cor' | 'menu', id: string, evento: Event) {
  const caixa = evento.target as HTMLInputElement
  trocar(campo, id)
  caixa.checked = (campo === 'cor' ? cor.value : menu.value) === id
}
</script>

<template>
  <button
    ref="botao"
    type="button"
    class="rounded-lg h-11 w-11 lg:h-9 lg:w-9 grid place-items-center hover:text-foreground hover:bg-muted"
    :class="aberto ? 'text-foreground bg-muted' : 'text-muted-foreground'"
    aria-label="Tema"
    title="Tema"
    aria-haspopup="dialog"
    aria-controls="davinci-tema"
    :aria-expanded="aberto"
    data-tema-botao
    @click="alternar"
  >
    <Settings class="size-[18px]" />
  </button>
  <Teleport to="body">
    <div
      v-if="aberto"
      id="davinci-tema"
      ref="painel"
      class="tema-menu"
      role="dialog"
      aria-label="Tema"
      :style="{ top: `${posicao.top}px`, left: `${posicao.left}px` }"
    >
      <div role="group" aria-labelledby="davinci-tema-cores">
        <p id="davinci-tema-cores" class="tema-titulo">CORES</p>
        <p class="tema-dica">Escolha uma.</p>
        <label v-for="c in TEMA_CORES" :key="c.id" class="tema-opcao">
          <input
            type="checkbox"
            class="tema-caixa"
            :checked="cor === c.id"
            :data-cor="c.id"
            @change="marcar('cor', c.id, $event)"
          >
          <span class="tema-nome">{{ c.nome }}</span>
          <span class="tema-amostra" :data-tema="c.id" aria-hidden="true">
            <span class="tema-amostra-aba" />
            <span class="tema-amostra-cabecalho" />
          </span>
        </label>
      </div>
      <hr class="tema-traco">
      <div role="group" aria-labelledby="davinci-tema-menu">
        <p id="davinci-tema-menu" class="tema-titulo">TEMA DO MENU</p>
        <p class="tema-dica">Escolha uma.</p>
        <label v-for="m in TEMA_MENUS" :key="m.id" class="tema-opcao">
          <input
            type="checkbox"
            class="tema-caixa"
            :checked="menu === m.id"
            :data-menu="m.id"
            @change="marcar('menu', m.id, $event)"
          >
          <span class="tema-nome">{{ m.nome }}</span>
        </label>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* Foto g1 da M-236: branco, 256px, recuo 8px, raio 8px, borda 0,75px, sombra. Sempre claro. */
.tema-menu {
  position: fixed;
  z-index: 60;
  width: 256px;
  max-height: calc(100vh - 16px);
  overflow-y: auto;
  padding: 8px;
  border-radius: 8px;
  border: 0.75px solid rgb(229, 231, 235);
  background-color: #fff;
  color: rgb(15, 23, 41);
  box-shadow: 0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1);
}
.tema-titulo {
  font-size: 11px;
  font-weight: 700;
  line-height: 16px;
  color: rgb(107, 114, 128);
  text-transform: uppercase;
}
.tema-dica {
  margin-bottom: 4px;
  font-size: 12px;
  line-height: 16px;
  color: rgb(107, 114, 128);
}
.tema-opcao {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 24px;
  cursor: pointer;
}
/* Caixinha de 16px na cor do tema escolhido. */
.tema-caixa {
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: hsl(var(--primary));
  cursor: pointer;
}
.tema-nome {
  font-size: 12px;
  font-weight: 400;
  line-height: 16px;
}
/* Amostra fixa da cor da linha (o `data-tema` da própria amostra): cor da aba e do cabeçalho. */
.tema-amostra {
  display: flex;
  margin-left: auto;
  border-radius: 3px;
  overflow: hidden;
}
.tema-amostra-aba,
.tema-amostra-cabecalho {
  width: 18px;
  height: 12px;
}
.tema-amostra-aba {
  background-color: hsl(var(--primary));
}
.tema-amostra-cabecalho {
  background-color: hsl(var(--tema-cabecalho));
}
.tema-traco {
  margin: 8px 0;
  border: 0;
  border-top: 1px solid rgb(229, 231, 235);
}
</style>
