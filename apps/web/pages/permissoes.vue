<script setup lang="ts">
import { TABS_CONFIGURACOES, TABS_USUARIOS } from '~/lib/navGroups'
import { ShieldCheck, Users as UsersIcon, ArrowRight } from 'lucide-vue-next'
import { RESOURCE_GROUPS, RESOURCE_LABELS } from '~/composables/useCan'

definePageMeta({ middleware: ['admin'] })

type RoleSummary = { role: string; count: number; tone: string }

const roles: RoleSummary[] = [
  { role: 'admin', count: 2,  tone: 'pill-danger' },
  { role: 'user',  count: 14, tone: 'pill-info' },
]
</script>

<template>
  <div class="space-y-5">
    <RouteTabs :tabs="TABS_CONFIGURACOES" />
    <RouteTabs :tabs="TABS_USUARIOS" sub />
    <PageHeader title="Permissões" description="Visão geral da matriz por recurso. Edite por usuário em Usuários.">
      <template #actions>
        <NuxtLink to="/users">
          <Button size="sm">
            <UsersIcon class="size-4 mr-1.5" /> ir para usuários
          </Button>
        </NuxtLink>
      </template>
    </PageHeader>

    <div class="grid lg:grid-cols-3 gap-4">
      <div v-for="r in roles" :key="r.role" class="rounded-xl border bg-card p-5">
        <div class="flex items-center gap-2 mb-2">
          <ShieldCheck class="size-4 text-muted-foreground" />
          <span class="text-xs uppercase tracking-wider font-medium text-muted-foreground">role</span>
          <span :class="r.tone" class="ml-auto capitalize">{{ r.role }}</span>
        </div>
        <div class="text-3xl font-semibold tabular-nums">{{ r.count }}</div>
        <div class="text-xs text-muted-foreground mt-1">usuários ativos</div>
      </div>

      <div class="rounded-xl border bg-card p-5">
        <div class="text-xs uppercase tracking-wider font-medium text-muted-foreground mb-2">cascade</div>
        <p class="text-sm">
          <code class="kbd">delete</code> liga <code class="kbd">edit</code> e <code class="kbd">view</code>.
          <code class="kbd">edit</code> liga <code class="kbd">view</code>. Admin tem bypass total.
        </p>
      </div>
    </div>

    <!-- M-242 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro e só a
         1ª coluna (Recurso) à esquerda, sem linha vertical; uma moldura só, a de fora (0,75px, raio
         4px). Saiu a .table-card (cabeçalho cinza à esquerda, hover e letra próprios, que venciam
         os comuns); o recuo das células (px-3 py-2.5) vem para cá. Ficam a linha-título de cada
         grupo (cinza, maiúsculas) e o link "editar usuários" na cor do tema. -->
    <div class="rounded border-[0.75px] bg-card overflow-x-auto">
      <table class="tabela-padrao w-full">
        <thead>
          <tr>
            <th class="px-3 py-2.5">Recurso</th>
            <th class="px-3 py-2.5">view</th>
            <th class="px-3 py-2.5">edit</th>
            <th class="px-3 py-2.5">delete</th>
            <th class="px-3 py-2.5">Ações</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="g in RESOURCE_GROUPS" :key="g.label">
            <!-- Linha-título do grupo: como era dentro da .table-card (a regra dela vencia o py-1 e
                 o text-[10px]: recuo py-2.5, 14px e o traço embaixo). -->
            <tr class="bg-muted/40">
              <td colspan="5" class="px-3 py-2.5 text-sm uppercase tracking-[0.12em] font-semibold text-muted-foreground border-b">
                {{ g.label }}
              </td>
            </tr>
            <tr v-for="r in g.resources" :key="r">
              <td class="px-3 py-2.5">{{ RESOURCE_LABELS[r] }}</td>
              <td class="px-3 py-2.5 tabular-nums">14 / 16</td>
              <td class="px-3 py-2.5 tabular-nums">8 / 16</td>
              <td class="px-3 py-2.5 tabular-nums">2 / 16</td>
              <td class="px-3 py-2.5">
                <NuxtLink to="/users" class="text-xs text-primary inline-flex items-center hover:underline">
                  editar usuários <ArrowRight class="size-3 ml-1" />
                </NuxtLink>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>
