<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { podeVerGerente } from '~/lib/gerentes'

// Abas (M-796, 11/12/2026, regra do dono para toda tela com Gerente): Gerente primeiro, e é nele
// que a tela abre; as demais em A–Z: Gerente | Criativos | Desempenho | Lives | Roteiros.
//
// 08/10/2026: as abas Mercado Livre e Shopee (os painéis de Ads: tabelas de
// 7/30 dias, gráfico Evolução, agenda automática, Oferta Relâmpago, alertas de
// crédito, executor local e "rodar ciclo agora") saíram a pedido do dono. Só o
// heatmap de horários ficou, dentro da Conferência, embaixo do relatório do
// mesmo marketplace (components/MarketingHorarios.vue).
//
// 04/12/2026 (pedido do Marco): a Conferência saiu daqui e virou a sub-aba
// "Conferência" da Tabela de Preços (/pricing/conferencia, por departamento),
// com os Horários junto. A permissão dela continua `marketing` (view). Os
// endereços antigos (?aba=conferencia, ?aba=ml, ?aba=shopee — o link do aviso
// do Threema é ?aba=conferencia&execucao=<id>) levam para lá pelo middleware
// abaixo, e quem só tem `marketing` também (aqui não sobrou aba para ele).
//
// Permissões: "marketing_criativos" = abas Criativos, Roteiros e Desempenho.
// A aba Roteiros pendura no MESMO recurso de Criativos (migration 0299):
// recurso novo nasceria False pra todo mundo menos admin, e não existe
// migration de backfill de permissão neste repositório. A aba Lives
// (03/11/2026, gravação das lives da Shopee/TikTok) também fica em Criativos.
const canCriativos = useCan('marketing_criativos', 'view')
// 03/12/2026: `marketing_lives` abre SÓ a aba Lives (londres, marrocos e israel
// cadastram as lives da equipe sem ver Criativos/Roteiros/Desempenho). Quem
// tem Criativos continua vendo a aba Lives como antes.
const canLivesSo = useCan('marketing_lives', 'view')
const canLives = computed(() => canCriativos.value || canLivesSo.value)
// M-722 (10/12/2026, Prévia 134): a aba "Gerente" (Tarefas e Resumo; 1ª aba desde a M-796), com a lista
// PRÓPRIA da Marketing (area = 'marketing'). M-823 (Eduardo 12/12/2026): só o administrador vê (lib/gerentes.ts);
// quem não é abre na 1ª aba que vê (os Criativos ou as Lives). Incluir, editar e excluir, só o administrador.
const auth = useAuthStore()
const canGerente = computed(() => podeVerGerente(auth.user, 'marketing'))
const route = useRoute()
const router = useRouter()

type Aba = 'criativos' | 'roteiros' | 'desempenho' | 'lives' | 'gerente'
// ?aba= abre a aba direto. Aba que a pessoa não pode ver cai no padrão.
function abaDaUrl(): Aba | null {
  const q = String(route.query.aba || '')
  if ((q === 'criativos' || q === 'roteiros' || q === 'desempenho') && canCriativos.value) return q
  if (q === 'lives' && canLives.value) return 'lives'
  if (q === 'gerente' && canGerente.value) return 'gerente'
  return null
}
// M-796: abre no Gerente (quem abre os Criativos); senão na 1ª aba que a pessoa vê, na ordem da
// fileira: quem só tem a permissão de Lives cai direto nela. ?aba= inválido ou antigo cai aqui.
function abaPadrao(): Aba {
  if (canGerente.value) return 'gerente'
  if (canCriativos.value) return 'criativos'
  return 'lives'
}
const aba = ref<Aba>(abaDaUrl() ?? abaPadrao())
// M-722: a sub-aba do Gerente no endereço (?aba=gerente&gerente=tarefas|resumo|chamados; o link do sino abre o
// Resumo). Fora do Gerente o ?gerente= sai. M-823: + Chamados.
const gerenteAba = ref<'tarefas' | 'resumo' | 'chamados'>(
  route.query.gerente === 'resumo' || route.query.gerente === 'chamados' ? route.query.gerente : 'tarefas',
)

const focoRoteiro = ref<string | null>(null)
const roteirosEl = ref<{ abrir: (id: string) => void } | null>(null)

function abrirRoteiro(id: string) {
  focoRoteiro.value = id
  aba.value = 'roteiros'
  // Se a aba já estiver montada, o componente não remonta: fala com ele.
  void nextTick(() => roteirosEl.value?.abrir(id))
}

onMounted(async () => {
  if (!canCriativos.value && !canLives.value) await navigateTo('/403')
})

// A aba vai pra URL (?aba=), pra dar F5 e mandar link.
watch([aba, gerenteAba], ([a, g]) => {
  const query: Record<string, any> = { ...route.query, aba: a }
  if (a === 'gerente') query.gerente = g
  else delete query.gerente
  void router.replace({ query })
})

definePageMeta({
  // 04/12/2026: a Conferência mora em /pricing/conferencia. Os endereços dela
  // daqui levam para lá, com o que o link trazia (o relatório ?execucao=, o
  // marketplace ?conf= e a conta dos Horários ?horario=):
  //  - ?aba=conferencia (o link do aviso do Threema) e os mais antigos ?aba=ml
  //    (Conferência do Mercado Livre) e ?aba=shopee (da Shopee);
  //  - /marketing sem aba (ou com uma que a pessoa não vê) para quem só tem a
  //    permissão `marketing`: aqui não sobrou aba para ele, a tela dele é lá.
  // Quem não tem `marketing` e abre um link velho da Conferência fica aqui, na
  // aba padrão dele (lá o middleware o devolveria).
  middleware: [
    (to) => {
      const u = useAuthStore().user
      const admin = u?.role === 'admin'
      const tem = (r: string) => admin || (u?.permissions as any)?.[r]?.view === true
      if (!u || !tem('marketing')) return
      const velha = String(to.query.aba || '')
      const daConferencia = velha === 'conferencia' || velha === 'ml' || velha === 'shopee'
      const temAbaAqui = tem('marketing_criativos') || tem('marketing_lives')
      if (!daConferencia && temAbaAqui) return
      const query: Record<string, any> = { ...to.query }
      delete query.aba
      // O segmento dos Horários agora é o departamento (?dept=).
      delete query.seg
      if (velha === 'ml') query.conf = 'ml'
      else if (velha === 'shopee') delete query.conf
      return navigateTo({ path: '/pricing/conferencia', query, hash: to.hash }, { replace: true })
    },
  ],
})
</script>

<template>
  <div class="space-y-4">
    <!-- M-394 (03/12/2026): o enquadramento da Tabela de Preços (pages/pricing/[tab].vue):
         raiz space-y-4 e o título pelo PageHeader (22px/600, linha 27,5px, −0,55px, 20px até
         as abas), sem símbolo. As abas só com o nome; 16px delas até o conteúdo da aba. -->
    <PageHeader title="Marketing" />

    <!-- Abas: cada uma aparece conforme a permissão (marketing_criativos / marketing_lives). -->
    <!-- 02/12/2026 (M-239): abas no padrão do tema (.abas-padrao/.aba-padrao/.aba-ativa,
         globals.css): botões de 34px, a ativa na cor do tema, sem o fundo cinza em volta. -->
    <div v-if="canCriativos || canLives" class="flex max-w-full">
      <div class="abas-padrao">
        <!-- A Conferência (o relatório semanal Celular · Eletro · Mala) saiu daqui em
             04/12/2026: é a sub-aba "Conferência" da Tabela de Preços. -->
        <!-- M-722: Gerente (Tarefas e Resumo); quem abre os Criativos. M-796: a 1ª aba, e as
             demais em A–Z. -->
        <button v-if="canGerente"
          class="aba-padrao"
          :class="aba === 'gerente' && 'aba-ativa'"
          data-aba-gerente
          @click="aba = 'gerente'">
          Gerente
        </button>
        <button v-if="canCriativos"
          class="aba-padrao"
          :class="aba === 'criativos' && 'aba-ativa'"
          @click="aba = 'criativos'">
          Criativos
        </button>
        <!-- Desempenho: o que os vídeos JÁ PUBLICADOS renderam. Pendura na
             mesma permissão de Criativos — quem vê o que foi publicado vê o
             que rendeu. -->
        <button v-if="canCriativos"
          class="aba-padrao"
          :class="aba === 'desempenho' && 'aba-ativa'"
          @click="aba = 'desempenho'">
          Desempenho
        </button>
        <!-- Lives: o cadastro das lives que o robô do Mac grava. Aparece também
             pra quem só tem `marketing_lives` (03/12/2026). -->
        <button v-if="canLives"
          class="aba-padrao"
          :class="aba === 'lives' && 'aba-ativa'"
          @click="aba = 'lives'">
          Lives
        </button>
        <button v-if="canCriativos"
          class="aba-padrao"
          :class="aba === 'roteiros' && 'aba-ativa'"
          @click="aba = 'roteiros'">
          Roteiros
        </button>
      </div>
    </div>

    <MarketingCriativos
      v-if="aba === 'criativos' && canCriativos"
      @abrir-roteiro="abrirRoteiro"
    />
    <MarketingRoteiros
      v-else-if="aba === 'roteiros' && canCriativos"
      ref="roteirosEl"
      :foco="focoRoteiro"
    />
    <MarketingDesempenho v-else-if="aba === 'desempenho' && canCriativos" />
    <MarketingLives v-else-if="aba === 'lives' && canLives" />
    <GerenteArea v-else-if="aba === 'gerente' && canGerente" v-model:aba="gerenteAba" area="marketing" />
  </div>
</template>
