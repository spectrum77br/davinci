<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'

definePageMeta({ middleware: ['erp'] })
const auth = useAuthStore()
const route = useRoute()
const host = useRequestURL().hostname.toLowerCase()
const portalEstoque = host === 'gestaoestoque.com' || host === 'www.gestaoestoque.com'
const tabelaComercial = computed(() => auth.user?.erp === true && !portalEstoque)
const tabelaOperacional = computed(() => auth.user?.erp_pedidos_estoque === true)
const somenteConsulta = computed(() => !portalEstoque && !tabelaComercial.value && !tabelaOperacional.value &&
  auth.user?.erp_pedidos === true && auth.user?.permissions?.controle_estoque?.view !== true)
const temTabela = computed(() => tabelaComercial.value || tabelaOperacional.value)
const podeOperar = computed(() => auth.user?.role === 'admin' || auth.user?.permissions?.controle_estoque?.view === true)
const Operacao = defineAsyncComponent(() => import('./controle-estoque.vue'))
const escopo = computed(() => [
  auth.user?.id, JSON.stringify(auth.user?.stock_tags), JSON.stringify(auth.user?.sales_teams), JSON.stringify(auth.user?.video_trava_tags),
  auth.user?.erp_pedidos_estoque, JSON.stringify(auth.user?.permissions), JSON.stringify(auth.user?.colunas),
].join('|'))
const podeVerSaldos = computed(() => tabelaComercial.value || (tabelaOperacional.value && Boolean(auth.user?.stock_tags?.length)))
const abaAtual = computed(() => {
  if (!temTabela.value || route.query.aba === 'operacao') return 'operacao'
  if (route.query.aba === 'estoque' && podeVerSaldos.value) return 'estoque'
  return 'pedidos'
})
const abas = computed(() => [
  ...(temTabela.value ? [{ chave: 'pedidos', nome: 'Pedidos', destino: '/erp-pedidos' }] : []),
  ...(podeVerSaldos.value ? [{ chave: 'estoque', nome: 'Estoque', destino: '/erp-pedidos?aba=estoque' }] : []),
  { chave: 'operacao', nome: 'Operação', destino: '/erp-pedidos?aba=operacao&subaba=pedidos' },
])
</script>

<template>
  <section v-if="auth.user?.status === 'active' && !somenteConsulta" :key="escopo" class="space-y-3">
    <h1 class="text-xl font-semibold tracking-tight">Pedidos</h1>
    <nav v-if="abas.length > 1" aria-label="Áreas de Pedidos" class="flex flex-wrap gap-2">
      <NuxtLink v-for="aba in abas" :key="aba.chave" :to="aba.destino"
        :aria-current="abaAtual === aba.chave ? 'page' : undefined"
        class="rounded-md border px-3 py-1.5 text-sm font-medium"
        :class="abaAtual === aba.chave ? 'border-primary bg-primary text-primary-foreground' : 'hover:bg-muted'">
        {{ aba.nome }}
      </NuxtLink>
    </nav>
    <PedidosEstoque v-if="abaAtual === 'pedidos' && tabelaOperacional" :usuario-id="auth.user.id" />
    <PedidosEstoqueCatalogo v-else-if="abaAtual === 'estoque'" />
    <Operacao v-else-if="abaAtual === 'operacao' && podeOperar" :key="route.fullPath" />
  </section>
  <div v-else />
</template>
