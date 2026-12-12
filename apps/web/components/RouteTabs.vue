<script setup lang="ts">
// Barra de abas que NAVEGA entre rotas de um grupo unificado (lib/navGroups).
// Mesmo visual das sub-abas da Tabela de Preços. Abas são filtradas pela
// permissão de view do usuário; com 0 ou 1 aba visível a barra some inteira
// (ex.: operador vendo /tarefas não ganha barra "Usuários | Permissões").
// `sub` (17/11/2026) = a segunda barra, a das abas de dentro de uma aba
// (Cadastros › Integrações › Histórico).
// M-241 (02/12/2026): as duas barras (normal e `sub`) no padrão das abas do tema (globals.css:
// .abas-padrao, .aba-padrao e .aba-ativa): botões de 34px, raio 8px, 14px/400, 8px entre eles
// (mais de 8 abas: 4px); a inativa branca com letra preta, a ativa na cor do tema. Saem o fundo
// cinza em volta, o sublinhado e o traço embaixo. Quebram de linha como antes: a normal só a
// partir do `sm` (no celular rola de lado), a `sub` nunca (rola de lado). O ponto vermelho fica.
// `legado` (M-241, 02/12/2026) = o desenho de antes (barra cinza com a ativa branca; na `sub`, a
// barra sublinhada), para as telas que o pedido mandou NÃO mexer e que também usam este
// componente: as 6 do App Uranyx (<RouteTabs :tabs="TABS_APP_URANYX" legado />).
// `mesmoComUma` (M-692, 10/12/2026): a fileira aparece mesmo com uma aba só (as fileiras de grupos e
// de abas de Cadastros, components/CadastrosSubAbas.vue: Conciliação › Centro de custo diz onde a
// pessoa está). Sem ela, como sempre: com 0 ou 1 aba visível, a barra some.
import { computed } from 'vue'
import { allowedTabs, tabPontos, tabRoutes, type RouteTab } from '~/lib/navGroups'

const props = defineProps<{ tabs: RouteTab[]; sub?: boolean; legado?: boolean; mesmoComUma?: boolean }>()
const auth = useAuthStore()
const route = useRoute()
// As mesmas contagens da bolinha do menu lateral (AppSidebar busca a cada 15 s).
const pendentes = {
  tarefas: useState<number>('davinci.pendentes.tarefas', () => 0),
  // M-727: as contas a pagar vencidas ou vencendo (a bolinha do item Contas).
  contas: useState<number>('davinci.pendentes.contas', () => 0),
  // M-789: os insumos vencidos ou vencendo até amanhã (a subaba Insumos de Cadastros › Marketing).
  insumos: useState<number>('davinci.pendentes.insumos', () => 0),
}

const visible = computed(() => allowedTabs(props.tabs, auth.user as any))

function isActive(t: RouteTab) {
  return tabRoutes(t).some((to) => route.path === to || route.path.startsWith(to + '/'))
}

function temPonto(t: RouteTab) {
  return tabPontos(t).some((p) => pendentes[p].value > 0)
}

// A fileira e cada aba: o padrão do tema (globals.css) ou, com `legado`, as classes de antes.
const classeNav = computed(() => props.legado
  ? ['flex max-w-full flex-nowrap overflow-x-auto', props.sub ? 'gap-4 border-b' : 'gap-1 rounded-md bg-muted/40 p-1 sm:w-fit sm:flex-wrap']
  : ['abas-padrao max-w-full flex-nowrap overflow-x-auto', props.sub ? undefined : 'sm:flex-wrap'])

function classeAba(t: RouteTab) {
  if (!props.legado) return ['aba-padrao shrink-0', { 'aba-ativa': isActive(t) }]
  return ['inline-flex shrink-0 items-center gap-1.5 text-sm whitespace-nowrap transition-colors', props.sub
    ? ['-mb-px border-b-2 px-1 py-2.5 sm:py-1.5', isActive(t)
      ? 'border-primary text-foreground font-medium'
      : 'border-transparent text-muted-foreground hover:text-foreground']
    : ['rounded px-3 py-2.5 sm:py-1.5', isActive(t)
      ? 'bg-background shadow-sm'
      : 'text-muted-foreground hover:text-foreground']]
}
</script>

<template>
  <nav
    v-if="visible.length > (props.mesmoComUma ? 0 : 1)"
    :aria-label="props.sub ? 'Seções dentro desta aba' : 'Seções desta área'"
    :class="classeNav"
  >
    <NuxtLink
      v-for="t in visible"
      :key="t.to"
      :to="t.to"
      :class="classeAba(t)"
      :aria-current="isActive(t) ? 'page' : undefined"
    >
      {{ t.label }}
      <span v-if="temPonto(t)" class="inline-block size-2 rounded-full bg-red-500" aria-label="tem pendência" />
    </NuxtLink>
  </nav>
</template>
