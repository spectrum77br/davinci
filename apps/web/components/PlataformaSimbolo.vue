<script setup lang="ts">
// M-783 (Prévia 144, 11/12/2026): o símbolo da plataforma como o cadastro manda — a imagem enviada em
// Cadastros › Contas › Plataforma (coluna Símbolo) ou, sem imagem, o desenho de hoje
// (AtendimentoIconePlataforma: ML, Shopee, Amazon, AliExpress, Temu, TikTok, Magalu, Carrefour,
// Netshoes, Site; plataforma sem desenho = a bolinha cinza com a inicial). Usado na frente do nome da
// plataforma em Cadastros › Contas (título do grupo, M-782) e no próprio cadastro. As outras telas
// (Atendimento, Pedidos…) continuam com o desenho.
//   <PlataformaSimbolo plataforma="ml" :tamanho="16" decorativo />
//   <PlataformaSimbolo :plataforma="p.codigo" :simbolo="p.simbolo" :tamanho="22" />  // o endereço já em mãos
import { computed } from 'vue'
import { codigoDaPlataforma, usePlataformas } from '~/composables/usePlataformas'

const props = withDefaults(defineProps<{
  plataforma: string | null | undefined
  // O endereço da imagem, quando quem chama já tem (o cadastro). Sem ele, vem da lista do cadastro.
  simbolo?: string
  tamanho?: number
  decorativo?: boolean
}>(), { simbolo: undefined, tamanho: 16, decorativo: false })

const plataformas = usePlataformas()
const codigo = computed(() => codigoDaPlataforma(props.plataforma))
const endereco = computed(() => (props.simbolo !== undefined ? props.simbolo : plataformas.simbolo(codigo.value)) || '')
const nome = computed(() => plataformas.nome(codigo.value))
</script>

<template>
  <img
    v-if="endereco"
    :src="endereco"
    :width="tamanho"
    :height="tamanho"
    :alt="decorativo ? '' : nome"
    :aria-hidden="decorativo ? 'true' : undefined"
    class="inline-block shrink-0 object-contain"
    :style="{ width: `${tamanho}px`, height: `${tamanho}px` }"
    data-simbolo="imagem"
  />
  <AtendimentoIconePlataforma v-else :plataforma="codigo" :tamanho="tamanho" :decorativo="decorativo" data-simbolo="desenho" />
</template>
