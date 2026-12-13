<script setup lang="ts">
// ── Ouvidoria › Jurídico (11/11/2026) ───────────────────────────────────────
// Os processos judiciais num lugar só — os casos da Denúncia que foram ao advogado, os
// chamados encaminhados ao jurídico e os incluídos à mão. Tela: components/JuridicoPainel.vue.
// Permissão: a mesma da Denúncia (quem já acompanhava o jurídico dos casos).
//
// M-825 (Harry/Eduardo 12/12/2026): as abas "Gerente | Processos" (.abas-padrao, como a Marketing), só para o
// administrador (o Gerente inteiro é só dele, M-823; lib/gerentes.ts, podeVerGerente). O Gerente vem primeiro e a
// tela abre nele (M-796): o PageHeader "Jurídico" + o GerenteArea da área 'juridico' (Tarefas | Resumo | Chamados).
// Processos = o JuridicoPainel de sempre (o título dele segue; sem PageHeader nessa aba). Endereço:
// ?aba=gerente|processos&gerente=tarefas|resumo|chamados (o F5 e o sino do Resumo voltam ao lugar).
// Quem não é administrador não vê a fileira e abre direto a Processos, igual a antes; o ?aba=gerente digitado cai na
// Processos.
import { computed, ref, watch } from 'vue'
import { podeVerGerente } from '~/lib/gerentes'

definePageMeta({ middleware: ['permission'], permission: { resource: 'denuncia', action: 'view' } })

type Aba = 'gerente' | 'processos'
type SubAba = 'tarefas' | 'resumo' | 'chamados'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const veGerente = computed(() => podeVerGerente(auth.user, 'juridico'))

const subAbaDe = (g: unknown): SubAba => (g === 'resumo' || g === 'chamados' ? g : 'tarefas')
// A aba que abre: a do ?aba= (se a pessoa a vê); senão, o Gerente para quem o vê e a Processos para os demais.
function abaDaUrl(): Aba {
  if (!veGerente.value) return 'processos'
  return route.query.aba === 'processos' ? 'processos' : 'gerente'
}
const aba = ref<Aba>(abaDaUrl())
const gerenteAba = ref<SubAba>(subAbaDe(route.query.gerente))
// A aba na tela: o Gerente só para quem o vê (o /me pode mudar com a página aberta).
const abaNaTela = computed<Aba>(() => (aba.value === 'gerente' && veGerente.value ? 'gerente' : 'processos'))

// A aba vai para o endereço (?aba=, e o ?gerente= com o Gerente aberto), para dar F5 e mandar link. Só para quem vê
// o Gerente: para os demais, o endereço fica como chegou (igual a antes).
watch([abaNaTela, gerenteAba], ([a, g]) => {
  if (!veGerente.value) return
  const query: Record<string, any> = { ...route.query, aba: a }
  if (a === 'gerente') query.gerente = g
  else delete query.gerente
  if (query.aba === route.query.aba && query.gerente === route.query.gerente) return
  void router.replace({ query })
})
// O endereço muda com a página aberta (o sino do Resumo do Jurídico): abre a aba e a sub-aba pedidas.
watch(() => [route.query.aba, route.query.gerente], ([a, g]) => {
  if (!veGerente.value) return
  if (a === 'processos') aba.value = 'processos'
  else if (a === 'gerente') {
    aba.value = 'gerente'
    gerenteAba.value = subAbaDe(g)
  }
})
</script>

<template>
  <div class="space-y-4" data-pagina-juridico>
    <PageHeader v-if="abaNaTela === 'gerente'" title="Jurídico" />
    <!-- M-825: a fileira só para quem vê o Gerente (o administrador). -->
    <div v-if="veGerente" class="flex max-w-full">
      <div class="abas-padrao" data-abas-juridico>
        <button
          type="button"
          class="aba-padrao"
          :class="abaNaTela === 'gerente' && 'aba-ativa'"
          data-aba-gerente
          @click="aba = 'gerente'"
        >
          Gerente
        </button>
        <button
          type="button"
          class="aba-padrao"
          :class="abaNaTela === 'processos' && 'aba-ativa'"
          data-aba-processos
          @click="aba = 'processos'"
        >
          Processos
        </button>
      </div>
    </div>
    <GerenteArea v-if="abaNaTela === 'gerente'" v-model:aba="gerenteAba" area="juridico" />
    <JuridicoPainel v-else />
  </div>
</template>
