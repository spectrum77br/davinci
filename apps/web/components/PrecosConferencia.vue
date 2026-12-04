<script setup lang="ts">
// Tabela de Preços › Conferência (04/12/2026, Marco): a Conferência saiu do
// Marketing e mostra só o departamento aberto (Celular, Eletro ou Mala).
//
// A plataforma se escolhe por caixinha, no filtro "Plataforma ▾" (no molde dos
// filtros do Estoque e das Tarefas: caixas de marcar, "Marcar todas · Limpar"),
// no lugar da fileira de botões Shopee | Mercado Livre | Amazon. Cada plataforma
// marcada mostra o relatório dela (components/MarketingConferencia.vue), um
// embaixo do outro, na ordem de sempre. O botão do filtro fica na barra do
// primeiro relatório, ao lado do Tipo ("semana fechada"), não numa fileira
// própria (components/PrecosConferenciaPlataformas.vue); sem nenhuma marcada,
// fica sozinho em cima do aviso.
//
// O endereço guarda as marcadas no ?conf= (só a Shopee, a de sempre, não escreve
// nada; "ml" continua abrindo o Mercado Livre, como nos links do Threema). O
// relatório (?execucao=) e a conta dos Horários (?horario=) só ficam no endereço
// com uma plataforma só na tela.
import { computed, ref } from 'vue'
import {
  grupoDoDepartamento, linkDasPlataformas, plataformasDoLink, plataformasEmOrdem, type Plataforma,
} from '~/lib/conferencia'

// O departamento aberto na Tabela de Preços (o slug do ?dept=) e o nome do botão dele.
const props = defineProps<{ departamento?: string; departamentoNome?: string }>()

const route = useRoute()
const router = useRouter()

// Departamento que não é Celular, Eletro nem Mala (centro de custo novo): não tem conferência.
const semConferencia = computed(() => !!props.departamento && !grupoDoDepartamento(props.departamento))

const marcadas = ref<Plataforma[]>(plataformasDoLink(route.query.conf))
const variasMarcadas = computed(() => marcadas.value.length > 1)
// O menu do filtro aberto: fica aqui porque o botão muda de barra quando o
// primeiro relatório da tela passa a ser o de outra plataforma.
const filtroAberto = ref(false)

/**
 * Troca as marcadas e o ?conf=. Na escolha da pessoa saem do endereço o
 * relatório e a conta dos Horários (?execucao=, ?horario=, ?seg=): eram da
 * plataforma que estava sozinha na tela. `manterRelatorio`: o link trouxe um
 * relatório de outra plataforma, que continua aberto.
 */
function aplicar(novas: Plataforma[], manterRelatorio = false) {
  marcadas.value = plataformasEmOrdem(novas)
  const query: Record<string, any> = { ...route.query }
  const conf = linkDasPlataformas(marcadas.value)
  if (conf) query.conf = conf
  else delete query.conf
  if (!manterRelatorio) {
    delete query.execucao
    delete query.horario
    delete query.seg
  }
  void router.replace({ query })
}

/** Link (do Threema) de um relatório de outra plataforma: o filtro passa a marcar a dele. */
function adotar(p: Plataforma) {
  aplicar([p], true)
}
</script>

<template>
  <div class="min-w-0 space-y-5" data-conferencia-precos>
    <div
      v-if="semConferencia"
      class="rounded-md border p-6 text-center text-sm text-muted-foreground" data-sem-conferencia
    >
      A Conferência é de Celular, Eletro e Mala: {{ departamentoNome || 'este departamento' }} não tem conferência.
    </div>
    <template v-else>
      <!-- sem plataforma marcada: o filtro sozinho e o aviso -->
      <template v-if="!marcadas.length">
        <div class="flex flex-wrap items-center gap-2">
          <PrecosConferenciaPlataformas v-model:aberto="filtroAberto" :marcadas="marcadas" @mudar="aplicar" />
        </div>
        <div class="rounded-md border p-6 text-center text-sm text-muted-foreground" data-sem-plataforma>
          Marque uma plataforma para ver a conferência.
        </div>
      </template>

      <!-- um bloco por plataforma marcada; do segundo em diante, uma linha separa.
           O filtro "Plataforma ▾" vai na barra do primeiro, ao lado do Tipo. -->
      <div
        v-for="(p, i) in marcadas"
        :key="p"
        :class="i > 0 && 'border-t pt-5'"
        :data-conferencia-da="p"
      >
        <MarketingConferencia
          :plataforma-fixa="p"
          :departamento="departamento"
          :sem-link="variasMarcadas"
          :com-titulo="variasMarcadas"
          @outra-plataforma="adotar"
        >
          <template v-if="i === 0" #filtro>
            <PrecosConferenciaPlataformas v-model:aberto="filtroAberto" :marcadas="marcadas" @mudar="aplicar" />
          </template>
        </MarketingConferencia>
      </div>
    </template>
  </div>
</template>
