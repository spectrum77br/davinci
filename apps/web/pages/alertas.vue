<script setup lang="ts">
// Alertas (M-19, 23/11/2026): a lista de cartões virou TABELA no padrão da
// Tabela de Preços, com a barra Buscar | Equipe ▾ | Plataforma ▾ | Contas ▾ |
// Layout ▾. Quem vê o quê é do SERVIDOR (ADM só administrador; equipe só as
// lojas dela + o pessoal); a tela só mostra o que a API devolve. Filtros,
// busca e paginação valem para todos os alertas (não só os mais recentes).
import { Bell, Check, ChevronDown, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import type { AlertItem, FiltrosAlertas, LeituraAlertas, OpcoesAlertas } from '~/composables/useAlerts'
import { usePlataformas } from '~/composables/usePlataformas'

definePageMeta({ middleware: ['permission'], permission: { resource: 'alertas', action: 'view' } })

const { items, total, naoLidos, encontrados, loading, refresh, opcoes, markRead, markAllRead } = useAlerts()
// M-778 (11/12/2026): o nome de cada plataforma vem do cadastro de Plataforma (Cadastros › Contas).
const plataformas = usePlataformas()

const POR_PAGINA = 100

// As caixas da barra vêm do servidor (só o que a pessoa pode ver).
const op = ref<OpcoesAlertas>({ equipes: [], nomes_equipes: {}, plataformas: [], contas: [] })

// Cada filtro guarda o que está DESMARCADO: vazio = tudo marcado (o começo).
const busca = ref('')
const equipesDesmarcadas = ref<string[]>([])
const plataformasDesmarcadas = ref<string[]>([])
const contasDesmarcadas = ref<string[]>([])
const buscaConta = ref('')
const mostrarNaoLidos = ref(true)
const mostrarLidos = ref(true)
const pagina = ref(1)
const erro = ref('')

// Equipe: o Nome do cadastro (M-936, 15/12/2026), pelo código da caixinha; ADM e Pessoal por extenso.
function rotuloEquipeFiltro(valor: string, nomes: Record<string, string> = {}): string {
  if (valor === 'adm') return 'ADM'
  if (valor === 'pessoal') return 'Pessoal'
  return nomes[valor] || '—'
}

// M-778 (11/12/2026): saiu o dicionário fixo (não tinha Netshoes nem Site). O nome que aparece no
// filtro, na coluna e na lista de Contas é o Nome do cadastro; o código continua a chave do filtro.
// O Bling (ERP) não é marketplace e fica com o nome de hoje; código fora do cadastro aparece cru.
function rotuloPlataforma(p: string | null | undefined): string {
  if (!p) return '—'
  if (p === 'bling') return 'Bling'
  return plataformas.nome(p)
}

// M-778: o filtro Plataforma mostra só as que têm alerta (as opções do servidor, sem opção vazia),
// em A–Z pelo nome que aparece; a ordem é feita aqui (a rota de opções continua igual).
function plataformasEmOrdem(codigos: string[]): string[] {
  return codigos
    .filter((c) => !!c)
    .map((c) => ({ c, nome: rotuloPlataforma(c) }))
    .sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR', { sensitivity: 'base' }) || a.c.localeCompare(b.c))
    .map((x) => x.c)
}

// A coluna Equipe da tabela: ADM, Pessoal ou o Nome do cadastro da equipe da loja ("—" sem equipe
// ou com equipe que saiu do cadastro).
function rotuloEquipe(a: Pick<AlertItem, 'escopo' | 'equipe_nome'>): string {
  if (a.escopo === 'adm') return 'ADM'
  if (a.escopo === 'pessoal') return 'Pessoal'
  return a.equipe_nome || '—'
}

// ADM e Pessoal mostram "—" em Plataforma e Conta.
function plataformaDaLinha(a: Pick<AlertItem, 'escopo' | 'plataforma'>): string {
  return a.escopo === 'equipe' ? rotuloPlataforma(a.plataforma) : '—'
}

function contaDaLinha(a: Pick<AlertItem, 'escopo' | 'conta'>): string {
  return a.escopo === 'equipe' && a.conta ? a.conta : '—'
}

// dd/mm hh:mm no horário de Brasília.
function quando(iso: string): string {
  const partes = new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'America/Sao_Paulo',
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date(iso))
  const p = (t: string) => partes.find((x) => x.type === t)?.value ?? ''
  return `${p('day')}/${p('month')} ${p('hour')}:${p('minute')}`
}

// Bolinha da gravidade: vermelho erro, laranja aviso, azul informativo.
function corGravidade(s: string): string {
  if (s === 'error') return 'bg-red-500'
  if (s === 'warning') return 'bg-orange-500'
  if (s === 'success') return 'bg-emerald-500'
  return 'bg-blue-500'
}

function nomeGravidade(s: string): string {
  if (s === 'error') return 'Erro'
  if (s === 'warning') return 'Aviso'
  if (s === 'success') return 'Concluído'
  return 'Informativo'
}

// O que está marcado: null = tudo (o filtro não vai para o servidor).
function marcadas(todas: string[], desmarcadas: string[]): string[] | null {
  if (!desmarcadas.length) return null
  return todas.filter((v) => !desmarcadas.includes(v))
}

function leituraAtual(naoLidosOn: boolean, lidosOn: boolean): LeituraAlertas | null {
  if (naoLidosOn && lidosOn) return 'todos'
  if (naoLidosOn) return 'nao_lidos'
  if (lidosOn) return 'lidos'
  return null
}

const filtros = computed<FiltrosAlertas>(() => ({
  q: busca.value,
  equipes: marcadas(op.value.equipes, equipesDesmarcadas.value),
  plataformas: marcadas(op.value.plataformas, plataformasDesmarcadas.value),
  contas: marcadas(op.value.contas.map((c) => c.id), contasDesmarcadas.value),
}))

function rotuloFiltro(nome: string, todas: string[], desmarcadas: string[]): string {
  const n = todas.filter((v) => !desmarcadas.includes(v)).length
  return n < todas.length ? `${nome} (${n})` : nome
}

const rotuloEquipeBotao = computed(() => rotuloFiltro('Equipe', op.value.equipes, equipesDesmarcadas.value))
const rotuloPlataformaBotao = computed(() => rotuloFiltro('Plataforma', op.value.plataformas, plataformasDesmarcadas.value))
const plataformasDoFiltro = computed(() => plataformasEmOrdem(op.value.plataformas))
const rotuloContasBotao = computed(() =>
  rotuloFiltro('Contas', op.value.contas.map((c) => c.id), contasDesmarcadas.value),
)

const contasBuscadas = computed(() => {
  const q = buscaConta.value.trim().toLowerCase()
  if (!q) return op.value.contas
  return op.value.contas.filter((c) => c.nome.toLowerCase().includes(q))
})

function alternar(lista: string[], valor: string, marcar: boolean): string[] {
  return marcar ? lista.filter((v) => v !== valor) : lista.includes(valor) ? lista : [...lista, valor]
}

function marcarEquipes(todas: boolean) {
  equipesDesmarcadas.value = todas ? [] : [...op.value.equipes]
}
function marcarPlataformas(todas: boolean) {
  plataformasDesmarcadas.value = todas ? [] : [...op.value.plataformas]
}
// "Marcar todas" / "Limpar" valem para as contas que a busca mostra.
function marcarContas(todas: boolean) {
  const vistas = contasBuscadas.value.map((c) => c.id)
  contasDesmarcadas.value = todas
    ? contasDesmarcadas.value.filter((id) => !vistas.includes(id))
    : Array.from(new Set([...contasDesmarcadas.value, ...vistas]))
}

const layoutTodos = computed({
  get: () => mostrarNaoLidos.value && mostrarLidos.value,
  set: (v: boolean) => {
    mostrarNaoLidos.value = v
    mostrarLidos.value = v
  },
})

const totalPaginas = computed(() => Math.max(1, Math.ceil(encontrados.value / POR_PAGINA)))

async function carregar() {
  erro.value = ''
  const leitura = leituraAtual(mostrarNaoLidos.value, mostrarLidos.value)
  try {
    await refresh({
      ...filtros.value,
      leitura: leitura ?? 'todos',
      limit: POR_PAGINA,
      offset: (pagina.value - 1) * POR_PAGINA,
    })
    if (!leitura) {
      // Nenhuma caixa do Layout: a lista fica vazia (os números continuam).
      items.value = []
      encontrados.value = 0
    }
  } catch (e: any) {
    erro.value = e?.data?.detail?.message || 'Não deu para carregar os alertas. Tente de novo.'
  }
}

function irParaPagina(n: number) {
  pagina.value = Math.min(Math.max(1, n), totalPaginas.value)
  void carregar()
}

// Filtro mudou: volta para a página 1. A busca espera a pessoa parar de digitar.
let esperaBusca: ReturnType<typeof setTimeout> | null = null
watch(busca, () => {
  if (esperaBusca) clearTimeout(esperaBusca)
  esperaBusca = setTimeout(() => {
    pagina.value = 1
    void carregar()
  }, 300)
})
watch([equipesDesmarcadas, plataformasDesmarcadas, contasDesmarcadas, mostrarNaoLidos, mostrarLidos], () => {
  pagina.value = 1
  void carregar()
})
onScopeDispose(() => {
  if (esperaBusca) clearTimeout(esperaBusca)
})

async function onMarkRead(id: string) {
  await markRead(id)
}

async function onMarkAllRead() {
  await markAllRead(filtros.value)
  await carregar()
}

try {
  op.value = await opcoes()
} catch {
  // Sem as opções a barra fica sem caixas; a lista carrega igual.
}
await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-417 (03/12/2026): o topo de Cadastros (components/IntegracoesTopo.vue). Quem não vê a aba
         Integrações (abriu pelo sino) segue com o título e a frase. -->
    <IntegracoesTopo titulo="Alertas" frase="Eventos que pedem atenção — anúncio com falha, banido ou em revisão, avisos do sistema e tarefas.">
      <!-- Barra (M-19): no padrão da Tabela de Preços — campo e botões com 28px
           (h-7), popovers com caixas e "Marcar todas · Limpar".
           M-241 (02/12/2026): nos 3 popovers, caixinhas (accent-primary) e os links
           "Marcar todas · Limpar" (text-primary) na cor do tema, como em Cadastros. -->
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm">
          <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <input
            v-model="busca"
            placeholder="Buscar por SKU, conta ou aviso…"
            class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
            data-campo="alertas-busca"
          />
        </div>

        <!-- Equipe ▾: ADM, as equipes (o Nome do cadastro, em A–Z) e Pessoal — só o que a pessoa pode ver. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="equipe" title="Escolher as equipes que a lista mostra">
              {{ rotuloEquipeBotao }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="marcarEquipes(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarEquipes(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label v-for="v in op.equipes" :key="v" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!equipesDesmarcadas.includes(v)"
                    :data-equipe="v"
                    @change="equipesDesmarcadas = alternar(equipesDesmarcadas, v, ($event.target as HTMLInputElement).checked)"
                  />
                  {{ rotuloEquipeFiltro(v, op.nomes_equipes) }}
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>

        <!-- Plataforma ▾ (M-778: nomes do cadastro de Plataforma, em A–Z pelo nome; grava o código) -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="plataforma" title="Escolher as plataformas que a lista mostra">
              {{ rotuloPlataformaBotao }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label v-for="p in plataformasDoFiltro" :key="p" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!plataformasDesmarcadas.includes(p)"
                    :data-plataforma="p"
                    @change="plataformasDesmarcadas = alternar(plataformasDesmarcadas, p, ($event.target as HTMLInputElement).checked)"
                  />
                  {{ rotuloPlataforma(p) }}
                </label>
                <p v-if="!plataformasDoFiltro.length" class="px-1 py-1 text-[11px] text-muted-foreground">Nenhum alerta de anúncio.</p>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>

        <!-- Contas ▾: quem é de equipe só vê as contas da equipe (servidor). -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-filtro="contas" title="Escolher as contas que a lista mostra">
              {{ rotuloContasBotao }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
              <div class="relative px-1 pb-1">
                <Search class="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                <input v-model="buscaConta" placeholder="Buscar conta…" class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background" data-campo="contas-busca" />
              </div>
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="marcarContas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarContas(false)">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label v-for="c in contasBuscadas" :key="c.id" class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="!contasDesmarcadas.includes(c.id)"
                    :data-conta="c.id"
                    @change="contasDesmarcadas = alternar(contasDesmarcadas, c.id, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ c.nome }}</span>
                  <span class="ml-auto shrink-0 text-[11px] text-muted-foreground">{{ rotuloPlataforma(c.plataforma) }}</span>
                </label>
                <p v-if="!contasBuscadas.length" class="px-1 py-1 text-[11px] text-muted-foreground">
                  {{ buscaConta.trim() ? 'Nenhuma conta encontrada.' : 'Nenhuma conta com alerta.' }}
                </p>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>

        <!-- Layout ▾: Todos, Não lidos, Lidos. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout" title="Mostrar os não lidos, os lidos ou todos">
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" class="z-[70] w-48 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg">
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input v-model="layoutTodos" type="checkbox" class="size-4 accent-primary" data-campo="layout-todos" />
                Todos
              </label>
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input v-model="mostrarNaoLidos" type="checkbox" class="size-4 accent-primary" data-campo="layout-nao-lidos" />
                Não lidos
              </label>
              <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                <input v-model="mostrarLidos" type="checkbox" class="size-4 accent-primary" data-campo="layout-lidos" />
                Lidos
              </label>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
      </template>
      <template #acoes>
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="naoLidos === 0 || loading" data-acao="marcar-lidos" @click="onMarkAllRead">
          marcar todos lidos
        </button>
      </template>
      <template #contador>
        <span class="text-xs text-muted-foreground whitespace-nowrap" data-contagem>
          {{ naoLidos.toLocaleString('pt-BR') }} não lidos · {{ total.toLocaleString('pt-BR') }} total
        </span>
      </template>
    </IntegracoesTopo>

    <p v-if="erro" class="text-sm text-red-600">{{ erro }}</p>

    <!-- Tabela (M-19): cabeçalho com 24px, linhas de 34px, moldura com rolagem.
         M-241 (02/12/2026): no padrão do tema (.tabela-padrao, globals.css): cabeçalho e linha com
         o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro (o Quando também:
         é data) e à esquerda só o Aviso e o Detalhe (textos compridos), só o traço horizontal;
         uma moldura só, a de fora (0,75px, raio 4px). O Aviso não lido segue em negrito. M-417: a
         partir de 1024px rola por dentro, até o pé da tela. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))]">
      <table class="tabela-padrao w-full text-xs border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-6 w-6 px-2 py-0" aria-label="Gravidade" />
            <th class="h-6 px-2 py-0 whitespace-nowrap">Quando</th>
            <th class="h-6 px-2 py-0">Equipe</th>
            <th class="h-6 px-2 py-0">Plataforma</th>
            <th class="h-6 px-2 py-0">Conta</th>
            <th class="h-6 px-2 py-0">Tipo</th>
            <th class="h-6 px-2 py-0 text-left">Aviso</th>
            <th class="h-6 px-2 py-0 text-left">Detalhe</th>
            <th class="h-6 w-8 px-2 py-0" aria-label="Marcar lido" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in items" :key="a.id" class="h-[34px]" data-linha-alerta>
            <td class="px-2 text-center">
              <span class="inline-block size-2 rounded-full" :class="corGravidade(a.severity)" :title="nomeGravidade(a.severity)" />
            </td>
            <td class="px-2 whitespace-nowrap tabular-nums">{{ quando(a.created_at) }}</td>
            <td class="px-2 text-center whitespace-nowrap">{{ rotuloEquipe(a) }}</td>
            <td class="px-2 text-center whitespace-nowrap">{{ plataformaDaLinha(a) }}</td>
            <td class="px-2 whitespace-nowrap max-w-[160px] truncate" :title="contaDaLinha(a)">{{ contaDaLinha(a) }}</td>
            <td class="px-2 whitespace-nowrap">{{ a.tipo || '—' }}</td>
            <td class="px-2 max-w-[320px] truncate text-left" :class="!a.read_at && 'font-semibold'" :title="a.title">{{ a.title }}</td>
            <td class="px-2 max-w-[420px] truncate text-left" :title="a.message || ''">{{ a.message || '—' }}</td>
            <td class="px-2 text-center">
              <button
                v-if="!a.read_at"
                type="button"
                class="inline-grid size-6 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
                title="Marcar lido"
                aria-label="Marcar lido"
                @click="onMarkRead(a.id)"
              >
                <Check class="size-3.5" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <EmptyState
        v-if="!loading && items.length === 0"
        :icon="Bell"
        title="Nada por aqui"
        description="Nenhum alerta corresponde aos filtros."
      />
    </div>

    <div v-if="encontrados > POR_PAGINA" class="flex flex-wrap sm:flex-nowrap justify-between items-center gap-y-2 text-sm">
      <div class="flex flex-wrap sm:flex-nowrap gap-1 items-center">
        <Button size="sm" variant="outline" :disabled="pagina <= 1" title="Primeira página" @click="irParaPagina(1)">«</Button>
        <Button size="sm" variant="outline" :disabled="pagina <= 1" title="Página anterior" @click="irParaPagina(pagina - 1)">‹</Button>
        <span class="px-2 py-1">página {{ pagina }} de {{ totalPaginas }}</span>
        <Button size="sm" variant="outline" :disabled="pagina >= totalPaginas" title="Próxima página" @click="irParaPagina(pagina + 1)">›</Button>
        <Button size="sm" variant="outline" :disabled="pagina >= totalPaginas" title="Última página" @click="irParaPagina(totalPaginas)">»</Button>
      </div>
      <span class="text-xs text-muted-foreground">
        mostrando {{ (pagina - 1) * POR_PAGINA + 1 }}-{{ Math.min(pagina * POR_PAGINA, encontrados) }} de {{ encontrados.toLocaleString('pt-BR') }} alertas
      </span>
    </div>
  </div>
</template>
