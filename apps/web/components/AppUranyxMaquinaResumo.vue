<script setup lang="ts">
// App Uranyx › Smart Cooking: o resumo no topo da aba (GET maquina/resumo).
// Receitas por idioma, a última sincronização com o fornecedor (ou a que a
// tela está acompanhando), as rotas da máquina que o NOSSO servidor já
// responde (IOT_ROTAS_LOCAIS; vazia = tudo vai ao fornecedor, e as edições
// daqui ainda não chegam à máquina) e as máquinas vistas nos últimos 7 dias.
// Contrato 2: por idioma, também as em teste e as nossas; e o aviso quando as
// listas de receita estão ligadas mas `recipe/categories` não (a máquina só vê
// receita nossa com as duas, seção 7.0).
import { AlertTriangle, CheckCircle2, Cpu, History, Loader2, Server } from 'lucide-vue-next'
import {
  dataHora, IDIOMA_MAQUINA_LABEL, linhasResumoSincronizacao, ROTA_CATEGORIAS_MAQUINA, rotulo, seloSincronizacao,
  SITUACAO_SINCRONIZACAO_LABEL, type ResumoMaquina, type SincronizacaoMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  resumo: ResumoMaquina | null
  carregando?: boolean
  erro?: string | null
  sincronizacao: SincronizacaoMaquina | null
  acompanhando?: boolean
  erroSync?: string | null
}>(), {
  carregando: false,
  erro: null,
  acompanhando: false,
  erroSync: null,
})
const emit = defineEmits<{ (e: 'historico'): void }>()

// Acompanhando e o histórico ainda sem a linha nova: já conta como rodando.
const selo = computed(() => (props.acompanhando && !props.sincronizacao ? 'andamento' : seloSincronizacao(props.sincronizacao)))
const linhasSync = computed(() => linhasResumoSincronizacao(props.sincronizacao?.resumo))

// As rotas de receita andam juntas (recipe, recipes, recipe/detail, recipe/collect):
// sem elas ligadas, a máquina recebe as receitas do fornecedor, não as daqui.
const receitasLigadas = computed(() => (props.resumo?.rotas_locais ?? []).some((r) => r === 'recipe' || r === 'recipes'))
const categoriasLigadas = computed(() => (props.resumo?.rotas_locais ?? []).includes(ROTA_CATEGORIAS_MAQUINA))
// Colunas do contrato 2 só quando há o que mostrar (API do app de antes: tudo 0).
const temEmTeste = computed(() => (props.resumo?.idiomas ?? []).some((i) => i.em_teste > 0))
const temNossas = computed(() => (props.resumo?.idiomas ?? []).some((i) => i.locais > 0))

const MAQUINAS_NA_TELA = 6
const maquinas = computed(() => (props.resumo?.maquinas_7d ?? []).slice(0, MAQUINAS_NA_TELA))
</script>

<template>
  <section class="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
    <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 md:col-span-2 xl:col-span-4 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
      {{ erro }}
    </div>

    <!-- Receitas por idioma -->
    <div class="space-y-2 rounded-xl border bg-card p-4">
      <h2 class="text-sm font-semibold">Receitas por idioma</h2>
      <p v-if="!resumo" class="text-xs text-muted-foreground">{{ carregando ? 'carregando…' : '—' }}</p>
      <table v-else class="w-full text-xs">
        <thead>
          <tr class="text-muted-foreground">
            <th class="py-0.5 text-left font-normal">Idioma</th>
            <th class="py-0.5 text-right font-normal">Receitas</th>
            <th class="py-0.5 text-right font-normal">Publicadas</th>
            <th class="py-0.5 text-right font-normal">Editadas</th>
            <th v-if="temEmTeste" class="py-0.5 text-right font-normal" title="Só as máquinas de teste recebem">Em teste</th>
            <th v-if="temNossas" class="py-0.5 text-right font-normal" title="Receitas criadas aqui">Nossas</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="i in resumo.idiomas" :key="i.idioma" :title="IDIOMA_MAQUINA_LABEL[i.idioma] ?? i.idioma">
            <td class="py-0.5 font-mono">{{ i.idioma }}</td>
            <td class="py-0.5 text-right tabular-nums">{{ i.receitas }}</td>
            <td class="py-0.5 text-right tabular-nums">{{ i.publicadas }}</td>
            <td class="py-0.5 text-right tabular-nums">{{ i.editadas }}</td>
            <td v-if="temEmTeste" class="py-0.5 text-right tabular-nums">{{ i.em_teste }}</td>
            <td v-if="temNossas" class="py-0.5 text-right tabular-nums">{{ i.locais }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="resumo" class="text-xs text-muted-foreground">
        {{ resumo.categorias }} {{ resumo.categorias === 1 ? 'categoria' : 'categorias' }}. Sem pt-BR, a máquina mostra o pt-PT.
      </p>
    </div>

    <!-- Sincronização com o fornecedor -->
    <div class="space-y-2 rounded-xl border bg-card p-4">
      <div class="flex flex-wrap items-center gap-2">
        <h2 class="text-sm font-semibold">Sincronização com o fornecedor</h2>
        <span v-if="selo === 'andamento'" class="pill-info"><Loader2 class="size-3 animate-spin" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, sincronizacao?.situacao || 'na_fila') }}</span>
        <span v-else-if="selo === 'ok'" class="pill-success"><CheckCircle2 class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, sincronizacao?.situacao || 'ok') }}</span>
        <span v-else-if="selo === 'parcial'" class="pill-warning" title="Terminou, mas parte ficou como estava: veja os avisos"><AlertTriangle class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, sincronizacao?.situacao || 'parcial') }}</span>
        <span v-else-if="selo === 'falhou'" class="pill-danger"><AlertTriangle class="size-3" /> {{ rotulo(SITUACAO_SINCRONIZACAO_LABEL, sincronizacao?.situacao || 'falhou') }}</span>
        <span v-else-if="resumo" class="pill-muted">ainda não rodou</span>
      </div>
      <p v-if="sincronizacao" class="text-xs text-muted-foreground">
        começou {{ dataHora(sincronizacao.inicio) }}<template v-if="sincronizacao.fim"> · terminou {{ dataHora(sincronizacao.fim) }}</template>
      </p>
      <p v-else-if="!resumo && carregando" class="text-xs text-muted-foreground">carregando…</p>
      <ul v-if="linhasSync.length" class="space-y-0.5 text-xs">
        <li v-for="(l, i) in linhasSync" :key="i" :class="{ 'text-amber-700 dark:text-amber-400': l.startsWith('Aviso: ') }">{{ l }}</li>
      </ul>
      <p v-if="sincronizacao?.erro" class="rounded-md border border-red-300 bg-red-50 px-2 py-1 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
        {{ sincronizacao.erro }}
      </p>
      <p v-if="erroSync" class="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
        {{ erroSync }}
      </p>
      <p v-if="acompanhando" class="text-xs text-muted-foreground">Acompanhando: a lista se atualiza quando terminar.</p>
      <button type="button" class="inline-flex items-center gap-1 text-xs text-muted-foreground underline" @click="emit('historico')">
        <History class="size-3" /> ver histórico
      </button>
    </div>

    <!-- Servidor IoT -->
    <div class="space-y-2 rounded-xl border bg-card p-4">
      <h2 class="flex items-center gap-1.5 text-sm font-semibold"><Server class="size-4" /> Servidor IoT</h2>
      <p v-if="resumo?.url_publica" class="break-all font-mono text-xs">{{ resumo.url_publica }}</p>
      <template v-if="resumo">
        <p class="text-xs text-muted-foreground">Rotas que o nosso servidor responde:</p>
        <div v-if="resumo.rotas_locais.length" class="flex flex-wrap gap-1">
          <code v-for="r in resumo.rotas_locais" :key="r" class="pill-success font-mono">{{ r }}</code>
        </div>
        <p v-else class="text-xs">Nenhuma: tudo vai ao fornecedor.</p>
        <p v-if="!receitasLigadas" class="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
          As rotas de receita ainda não estão ligadas: a máquina recebe as receitas do fornecedor, e o que se edita aqui só
          chega nela quando forem ligadas (IOT_ROTAS_LOCAIS na API do app).
        </p>
        <p v-else-if="!categoriasLigadas" class="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
          As listas de receita estão ligadas, mas <code>recipe/categories</code> não: a máquina não sabe que as listas
          mudaram e as receitas nossas não aparecem nela. Ligue as duas juntas.
        </p>
      </template>
      <p v-else class="text-xs text-muted-foreground">{{ carregando ? 'carregando…' : '—' }}</p>
    </div>

    <!-- Máquinas vistas -->
    <div class="space-y-2 rounded-xl border bg-card p-4">
      <h2 class="flex items-center gap-1.5 text-sm font-semibold">
        <Cpu class="size-4" /> Máquinas nos últimos 7 dias
        <span v-if="resumo" class="pill-muted tabular-nums">{{ resumo.maquinas_7d.length }}</span>
      </h2>
      <p v-if="resumo && !resumo.maquinas_7d.length" class="text-xs text-muted-foreground">
        Nenhuma máquina chamou o nosso servidor nos últimos 7 dias.
      </p>
      <ul v-else-if="resumo" class="divide-y text-xs">
        <li v-for="m in maquinas" :key="m.device_id" class="flex flex-wrap items-center justify-between gap-x-2 py-1">
          <code class="font-mono">{{ m.device_id }}</code>
          <span class="text-muted-foreground">{{ dataHora(m.ultima_chamada) }} · {{ m.chamadas }} {{ m.chamadas === 1 ? 'chamada' : 'chamadas' }}</span>
        </li>
      </ul>
      <p v-if="resumo && resumo.maquinas_7d.length > MAQUINAS_NA_TELA" class="text-xs text-muted-foreground">
        e mais {{ resumo.maquinas_7d.length - MAQUINAS_NA_TELA }}.
      </p>
      <p v-if="!resumo" class="text-xs text-muted-foreground">{{ carregando ? 'carregando…' : '—' }}</p>
    </div>
  </section>
</template>
