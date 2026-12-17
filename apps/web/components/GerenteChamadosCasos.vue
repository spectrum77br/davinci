<script setup lang="ts">
import { ChevronDown, ChevronRight, ExternalLink, Loader2, RotateCcw } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

// Pós-venda › Chamados › Gerente › Casos (Marco, 14/12/2026): "ali a disposição pra parte de
// chamados vai ser diferente, porque não vão ser tarefas em si; vai ser um gerente trabalhando nos
// chamados", no mesmo padrão visual. É a lista dos chamados com O QUE O GERENTE DE CHAMADOS
// RESPONDERIA (GET /api/chamados/ia/propostas, tabela chamado_propostas): a ficha anti-loop dele
// (PARE, ESPERE, MUDE, LIVRE), o que faria, o texto exato, a prova e o caminho. Só leitura: nada
// aqui foi enviado. Enquanto a IA de Chamado não for desligada, é ela que responde. Só do
// administrador, como o Gerente inteiro (o servidor confere).

type Proposta = {
  chamado_id: string
  pedido_bling: string | null
  // M-1029 (Prévia 180): o nº do pedido na plataforma (o servidor manda desde a M-1026, e a
  // plataforma pelo código).
  pedido_marketplace?: string | null
  plataforma: string | null
  conta: string | null
  origem: string
  resolvido: boolean
  aberto_em: string
  valor_sugerido: string | number | null
  valor_recuperado: string | number | null
  gerente: string | null
  ficha: string | null
  trava: string | null
  faria: string
  texto: string | null
  prova: string | null
  por_onde: string | null
  diferente: string | null
  se_nao: string | null
  proxima_olhada: string | null
  atualizada_em: string
}
type Resposta = { propostas: Proposta[]; abertos: number; sem_proposta: number }

const { api } = useApi()
const dados = ref<Resposta | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
const filtro = ref<string>('todas')
const aberta = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    dados.value = await api<Resposta>('/api/chamados/ia/propostas')
  } catch (e: any) {
    erro.value = e?.data?.detail?.code === 'admin_only' ? 'Só o administrador vê o Gerente.' : 'Não deu para ler os casos do gerente.'
  } finally {
    carregando.value = false
  }
}
onMounted(carregar)

// A ordem das fichas: o que pede decisão de pessoa primeiro.
const FICHAS: { chave: string; rotulo: string; cls: string; dica: string }[] = [
  { chave: 'PARE', rotulo: 'Pare', cls: 'bg-red-500/15 text-red-700 dark:text-red-300', dica: 'Insistir não adianta: decisão final, canal bloqueado ou pedido repetido demais.' },
  { chave: 'MUDE', rotulo: 'Mude', cls: 'bg-amber-500/15 text-amber-700 dark:text-amber-300', dica: 'O caminho de hoje gira em falso: trocar o canal, a prova ou o argumento.' },
  { chave: 'ESPERE', rotulo: 'Espere', cls: 'bg-sky-500/15 text-sky-700 dark:text-sky-300', dica: 'Há prazo prometido correndo: escrever agora atrapalha.' },
  { chave: 'LIVRE', rotulo: 'Livre', cls: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300', dica: 'Nada impede a próxima jogada.' },
]
const fichaDe = (f: string | null) => FICHAS.find(x => x.chave === f) || null

const propostas = computed(() => dados.value?.propostas ?? [])
const contagem = computed(() => {
  const c: Record<string, number> = {}
  for (const p of propostas.value) c[p.ficha || ''] = (c[p.ficha || ''] || 0) + 1
  return c
})
// Na ordem das fichas (o que pede decisão de pessoa primeiro) e, dentro da ficha, pela próxima olhada mais perto.
const peso = (f: string | null) => { const i = FICHAS.findIndex(x => x.chave === f); return i < 0 ? FICHAS.length : i }
const visiveis = computed(() =>
  (filtro.value === 'todas' ? [...propostas.value] : propostas.value.filter(p => p.ficha === filtro.value)).sort(
    (a, b) => peso(a.ficha) - peso(b.ficha) || (a.proxima_olhada || '9999').localeCompare(b.proxima_olhada || '9999'),
  ),
)
// O servidor manda da leitura mais nova para a mais antiga.
const ultima = computed(() => propostas.value[0]?.atualizada_em ?? null)

function fmtQuando(v: string | null) {
  return v ? new Date(v).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : ''
}
// "2026-12-15" → "15/12" (data pura: sem fuso)
function fmtDia(v: string | null) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v || '')
  return m ? `${m[3]}/${m[2]}` : ''
}
function fmtValor(v: string | number | null) {
  const n = Number(v)
  return v === null || v === '' || !Number.isFinite(n) || n === 0 ? '' : n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
const PLATAFORMAS: Record<string, string> = { ml: 'Mercado Livre', mercadolivre: 'Mercado Livre', shopee: 'Shopee', tiktok: 'TikTok', amazon: 'Amazon', temu: 'Temu', magalu: 'Magalu', shein: 'Shein' }
const nomePlataforma = (p: string | null) => PLATAFORMAS[(p || '').toLowerCase()] || p || ''
// Os campos do detalhe, na ordem em que a pessoa lê.
const DETALHE: { campo: keyof Proposta; rotulo: string }[] = [
  { campo: 'trava', rotulo: 'O que trava' },
  { campo: 'faria', rotulo: 'O que o gerente faria' },
  { campo: 'texto', rotulo: 'Texto que enviaria' },
  { campo: 'prova', rotulo: 'Prova' },
  { campo: 'por_onde', rotulo: 'Por onde' },
  { campo: 'diferente', rotulo: 'Por que é diferente do que já foi' },
  { campo: 'se_nao', rotulo: 'Se a plataforma responder não' },
]
</script>

<template>
  <div class="space-y-3" data-gerente-casos>
    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-500" data-erro>{{ erro }}</div>

    <div class="flex flex-wrap items-center gap-2 text-xs text-muted-foreground" data-barra-casos>
      <div class="flex flex-wrap items-center gap-1" data-filtros-ficha>
        <button
          type="button"
          class="rounded-md border px-2 py-1 text-xs"
          :class="filtro === 'todas' ? 'bg-muted font-medium text-foreground' : 'bg-background'"
          data-ficha="todas"
          @click="filtro = 'todas'"
        >
          Todos {{ propostas.length }}
        </button>
        <button
          v-for="f in FICHAS"
          :key="f.chave"
          type="button"
          class="rounded-md border px-2 py-1 text-xs"
          :class="filtro === f.chave ? 'bg-muted font-medium text-foreground' : 'bg-background'"
          :title="f.dica"
          :data-ficha="f.chave"
          @click="filtro = f.chave"
        >
          {{ f.rotulo }} {{ contagem[f.chave] || 0 }}
        </button>
      </div>
      <span v-if="dados" class="ml-auto" data-resumo-casos>
        {{ dados.abertos - dados.sem_proposta }} de {{ dados.abertos }} chamados abertos lidos pelo gerente<template v-if="ultima"> · última leitura {{ fmtQuando(ultima) }}</template>
      </span>
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="carregar">
        <Loader2 v-if="carregando" class="size-3.5 mr-1 animate-spin" />
        <RotateCcw v-else class="size-3.5 mr-1" /> atualizar
      </button>
    </div>

    <p class="text-xs text-muted-foreground" data-aviso-casos>
      Aqui está o que o Gerente de Chamados responderia em cada caso. Nada desta lista foi enviado às lojas: enquanto a IA de Chamado estiver ligada, é ela que responde.
    </p>

    <div class="rounded-lg border bg-card overflow-auto max-h-[calc(100vh-260px)]">
      <table class="w-full text-sm" data-tabela-casos>
        <thead class="sticky top-0 bg-card text-left text-[11px] uppercase tracking-wider text-muted-foreground">
          <tr class="border-b">
            <th class="w-6 px-2 py-2" />
            <th class="px-2 py-2 font-medium">Pedido</th>
            <th class="px-2 py-2 font-medium">Plataforma</th>
            <th class="px-2 py-2 font-medium">Conta</th>
            <th class="px-2 py-2 font-medium text-right">Valor</th>
            <th class="px-2 py-2 font-medium">Ficha</th>
            <th class="px-2 py-2 font-medium">O que o gerente faria</th>
            <th class="px-2 py-2 font-medium whitespace-nowrap">Próxima olhada</th>
            <th class="px-2 py-2 font-medium">Lido em</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="p in visiveis" :key="p.chamado_id">
            <tr
              class="border-b cursor-pointer hover:bg-muted/40 align-top"
              :class="aberta === p.chamado_id ? 'bg-muted/30' : ''"
              :data-caso="p.pedido_bling || p.chamado_id"
              @click="aberta = aberta === p.chamado_id ? null : p.chamado_id"
            >
              <td class="px-2 py-2 text-muted-foreground">
                <ChevronDown v-if="aberta === p.chamado_id" class="size-4" />
                <ChevronRight v-else class="size-4" />
              </td>
              <td class="px-2 py-2 whitespace-nowrap font-medium">
                <!-- M-1029 (Prévia 180): símbolo da plataforma + nº do pedido na plataforma; sem ele, o nº de hoje. -->
                <NuxtLink
                  v-if="p.pedido_marketplace || p.pedido_bling"
                  :to="{ path: '/chamados', query: { search: p.pedido_marketplace || p.pedido_bling } }"
                  class="inline-flex items-center gap-1 hover:underline"
                  title="Abrir o chamado"
                  data-pedido-caso
                  @click.stop
                >
                  <PlataformaSimbolo v-if="p.pedido_marketplace && p.plataforma" :plataforma="(p.plataforma || '').toLowerCase()" :tamanho="13" />
                  {{ p.pedido_marketplace || p.pedido_bling }} <ExternalLink class="size-3 text-muted-foreground" />
                </NuxtLink>
                <span v-else class="text-muted-foreground">sem pedido</span>
              </td>
              <td class="px-2 py-2 whitespace-nowrap">{{ nomePlataforma(p.plataforma) }}</td>
              <td class="px-2 py-2">{{ p.conta }}</td>
              <td class="px-2 py-2 text-right whitespace-nowrap tabular-nums">{{ fmtValor(p.valor_sugerido) }}</td>
              <td class="px-2 py-2">
                <span v-if="fichaDe(p.ficha)" class="rounded px-1.5 py-0.5 text-[11px] font-medium" :class="fichaDe(p.ficha)!.cls" :title="fichaDe(p.ficha)!.dica">{{ fichaDe(p.ficha)!.rotulo }}</span>
              </td>
              <td class="px-2 py-2 min-w-[280px]">
                <span :class="aberta === p.chamado_id ? '' : 'line-clamp-2'">{{ p.faria }}</span>
              </td>
              <td class="px-2 py-2 whitespace-nowrap">{{ fmtDia(p.proxima_olhada) }}</td>
              <td class="px-2 py-2 whitespace-nowrap text-muted-foreground">{{ fmtQuando(p.atualizada_em) }}</td>
            </tr>
            <tr v-if="aberta === p.chamado_id" class="border-b bg-muted/20" :data-detalhe="p.pedido_bling || p.chamado_id">
              <td />
              <td colspan="8" class="px-2 py-3">
                <dl class="grid gap-x-6 gap-y-2 lg:grid-cols-2">
                  <template v-for="d in DETALHE" :key="d.campo">
                    <div v-if="p[d.campo]" :class="d.campo === 'texto' ? 'lg:col-span-2' : ''">
                      <dt class="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{{ d.rotulo }}</dt>
                      <dd
                        class="mt-0.5 whitespace-pre-wrap text-sm"
                        :class="d.campo === 'texto' ? 'rounded-md border bg-background px-2.5 py-2' : ''"
                        :data-campo="d.campo"
                      >{{ p[d.campo] }}</dd>
                    </div>
                  </template>
                </dl>
                <p v-if="fmtValor(p.valor_recuperado)" class="mt-2 text-xs text-muted-foreground">
                  No DaVinci consta recuperado {{ fmtValor(p.valor_recuperado) }} neste chamado.
                </p>
              </td>
            </tr>
          </template>
          <tr v-if="dados && !visiveis.length">
            <td colspan="9" class="px-3 py-8 text-center text-sm text-muted-foreground" data-casos-vazio>
              {{ propostas.length ? 'Nenhum caso com essa ficha.' : 'O Gerente de Chamados ainda não gravou o que responderia em nenhum chamado aberto.' }}
            </td>
          </tr>
          <tr v-if="!dados && carregando">
            <td colspan="9" class="px-3 py-8 text-center text-sm text-muted-foreground"><Loader2 class="inline size-4 mr-1.5 animate-spin" /> carregando…</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
