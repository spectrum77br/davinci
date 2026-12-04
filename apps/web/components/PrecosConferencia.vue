<script setup lang="ts">
// Tabela de Preços › Conferência (04/12/2026): as abas. Na primeira fileira a
// plataforma, uma por vez (Shopee | Mercado Livre | Amazon | TikTok, a ordem do
// dono, não A–Z); na segunda, o que ver dela (Resumo | Horário | Conferência).
// Trocar a plataforma mantém a segunda. O conteúdo é do MarketingConferencia.vue.
//
// O endereço guarda a plataforma no ?conf= (a Shopee não escreve nada; "ml"
// continua abrindo o Mercado Livre, como nos links do Threema). O relatório do
// link (?execucao=) e a conta do Horário (?horario=) saem quando a plataforma muda.
import { computed, ref } from 'vue'
import { grupoDoDepartamento, PLATAFORMAS, type Plataforma } from '~/lib/conferencia'

// O departamento aberto na Tabela de Preços (o slug do ?dept=) e o nome do botão dele.
const props = defineProps<{ departamento?: string; departamentoNome?: string }>()

// O TikTok ainda não existe no servidor: entra só nesta lista, não no PLATAFORMAS da lib.
type PlataformaDaTela = Plataforma | 'tiktok'
const ABAS_PLATAFORMA: { chave: PlataformaDaTela; rotulo: string }[] = [...PLATAFORMAS, { chave: 'tiktok', rotulo: 'TikTok' }]
type SubAba = 'resumo' | 'horario' | 'conferencia'
const SUB_ABAS: { chave: SubAba; rotulo: string }[] = [
  { chave: 'resumo', rotulo: 'Resumo' },
  { chave: 'horario', rotulo: 'Horário' },
  { chave: 'conferencia', rotulo: 'Conferência' },
]

const route = useRoute()
const router = useRouter()

// Departamento que não é Celular, Eletro nem Mala (centro de custo novo): não tem conferência.
const semConferencia = computed(() => !!props.departamento && !grupoDoDepartamento(props.departamento))

/** A plataforma do ?conf=; sem nada (ou valor estranho), a Shopee. Link com mais de uma ("shopee,ml"): a primeira. */
function plataformaDoLink(): PlataformaDaTela {
  const pedidas = String(route.query.conf ?? '').split(',')
  return ABAS_PLATAFORMA.find((p) => pedidas.includes(p.chave))?.chave ?? 'shopee'
}
const plataforma = ref<PlataformaDaTela>(plataformaDoLink())
// O link com a conta do Horário abre nele.
const subAba = ref<SubAba>(route.query.horario ? 'horario' : 'resumo')

/** Troca a plataforma e o ?conf=, tirando do endereço o que era da outra (`tirar`). */
function abrirPlataforma(p: PlataformaDaTela, tirar = ['execucao', 'horario', 'seg']) {
  if (p === plataforma.value) return
  plataforma.value = p
  const query: Record<string, any> = { ...route.query, conf: p }
  if (p === 'shopee') delete query.conf
  for (const k of tirar) delete query[k]
  void router.replace({ query })
}

function abrirSubAba(s: SubAba) {
  subAba.value = s
  if (s === 'horario' || !route.query.horario) return
  const query = { ...route.query }
  delete query.horario
  void router.replace({ query })
}
</script>

<template>
  <!-- As fileiras a 50px uma da outra (34px + 16px), como as da Tabela de Preços em cima delas -->
  <div class="min-w-0 space-y-4" data-conferencia-precos>
    <div
      v-if="semConferencia"
      class="rounded-md border p-6 text-center text-sm text-muted-foreground" data-sem-conferencia
    >
      A Conferência é de Celular, Eletro e Mala: {{ departamentoNome || 'este departamento' }} não tem conferência.
    </div>
    <template v-else>
      <div class="abas-padrao" data-abas-plataforma>
        <button
          v-for="p in ABAS_PLATAFORMA"
          :key="p.chave"
          type="button"
          class="aba-padrao"
          :class="plataforma === p.chave && 'aba-ativa'"
          @click="abrirPlataforma(p.chave)"
        >
          {{ p.rotulo }}
        </button>
      </div>
      <div class="abas-padrao" data-sub-abas>
        <button
          v-for="s in SUB_ABAS"
          :key="s.chave"
          type="button"
          class="aba-padrao"
          :class="subAba === s.chave && 'aba-ativa'"
          @click="abrirSubAba(s.chave)"
        >
          {{ s.rotulo }}
        </button>
      </div>
      <MarketingConferencia
        :plataforma="plataforma" :aba="subAba" :departamento="departamento"
        @outra-plataforma="(p) => abrirPlataforma(p, [])"
      />
    </template>
  </div>
</template>
